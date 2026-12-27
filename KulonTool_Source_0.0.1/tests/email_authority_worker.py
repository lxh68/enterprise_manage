"""Run only in the temporary service environment supplied by test_email_controlled.py."""
import copy
import json
import os
import time
import unittest
from unittest.mock import patch

assert os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'service'
assert os.environ.get('KULONTOOL_DATA_DIR') and os.environ.get('KULONTOOL_BUSINESS_ROOT')
from controlled.authority import Authority, ServiceError
from controlled.email_service import EmailService
from controlled.client import Client
from controlled.departments import empty_policy, validate
from core.permissions import get_default_salesperson_permissions
from modules.email.catalog import CatalogSnapshot
from modules.email.native_bridge import NativeEmailBridge
from modules.email.vendor.registry import SIGNATURE_EMAILS


class ControlledEmailTests(unittest.TestCase):
    def test_server_composition_uses_real_catalog_and_verified_signature_bindings(self):
        from controlled.email_setup import create_email_service
        service = create_email_service()
        snapshot = service.catalog_provider()
        self.assertEqual(snapshot.search(limit=1)['total'], 4713)
        udp = snapshot.search(query='UDP-200-', limit=10)['products']
        self.assertEqual({p['model'] for p in udp}, {'UDP-200-4.2', 'UDP-200-4.6', 'UDP-200-5'})
        self.assertTrue(all(p['price'] is None for p in udp))
        self.assertEqual(snapshot.version, '57dd681163177f3f1d4a5837f883e5301ea0e3be597fada1f1c909bb58f9f0c8')
        self.assertEqual(service.signature_bindings()['eric'],
                         {'compiler_key': 'Eric', 'verified_email': 'Eric@kulon.com'})
        self.authority.email_service = service
        self.user['assigned_operators'] = ['brown']
        self.operators[:] = [{'username': 'brown', 'email': 'Brown@kulon.com'}]
        result = self.call('email.bootstrap')
        self.assertEqual([s['id'] for s in result['signatures']], ['brown'])
        self.assertNotIn('测试', result['notice'])

    def setUp(self):
        self.user = {'username': 'synthetic-employee', 'enabled': True, 'role': 'salesperson',
                     'password_hash': 'synthetic-hash', 'permissions': ['tab.email'],
                     'assigned_operators': ['op-self'], 'department_managed': True,
                     'department_enabled': True, 'department_revision': 'r1'}
        self.operators = [{'username': 'op-self', 'email': SIGNATURE_EMAILS['Brown']},
                          {'username': 'op-other', 'email': SIGNATURE_EMAILS['Charles']}]
        self.bindings = {'op-self': {'compiler_key': 'Brown', 'verified_email': SIGNATURE_EMAILS['Brown']},
                         'op-other': {'compiler_key': 'Charles', 'verified_email': SIGNATURE_EMAILS['Charles']}}
        rows = [{'brand': brand, 'model': 'SYNTHETIC-24', 'currency': 'USD', 'price': None,
                 'source': {'id': 'fixture', 'date': '2026-10-28', 'version': 'v1'}} for brand in ('MEANWELL', 'OTHER')]
        self.snapshot = CatalogSnapshot(json.dumps({'contract_version': 'catalog-v1', 'products': rows}).encode())
        self.service = EmailService(lambda: self.snapshot, lambda: self.bindings)
        self.authority = Authority(local_documents=True, department_access=True, email_service=self.service)
        self.token = 'synthetic-session'
        self.authority.sessions[self.token] = {'name': self.user['username'], 'hash': self.user['password_hash'],
                                               'expires': time.monotonic() + 100, 'department_revision': 'r1'}
        self.users_patch = patch('core.auth.load_users', side_effect=lambda: [copy.deepcopy(self.user)])
        self.operators_patch = patch('core.auth.load_operators', side_effect=lambda: copy.deepcopy(self.operators))
        self.departments_patch = patch.object(self.authority.departments, 'apply', side_effect=lambda user: user)
        for mocker in (self.users_patch, self.operators_patch, self.departments_patch):
            mocker.start()
            self.addCleanup(mocker.stop)

    def call(self, operation, body=None):
        return self.authority.handle(operation, body or {}, self.token)

    def payload(self, format='preview', salesperson='op-self'):
        return {'contract_version': 'email-v1', 'catalog_version': self.snapshot.version,
                'template_id': 'classic-brand', 'salesperson_id': salesperson,
                'products': [{'brand': 'MEANWELL', 'model': 'SYNTHETIC-24'}], 'content': {}, 'format': format}

    def test_bootstrap_respects_assignments_and_never_defaults_to_first_signature(self):
        result = self.call('email.bootstrap')
        self.assertEqual([s['id'] for s in result['signatures']], ['op-self'])
        self.assertEqual(result['selected_signature_id'], '')
        self.assertNotIn('token', result)
        self.assertEqual(self.call('email.prepare', self.payload())['salespersonKey'], 'Brown')

    def test_native_bridge_uses_the_existing_client_and_authority_session_end_to_end(self):
        client = Client('http://127.0.0.1', transport=lambda op, body, token: self.authority.handle(op, body, token))
        client.token, client.username = self.token, self.user['username']
        bridge = NativeEmailBridge(client)
        bootstrap = bridge.bootstrap()
        self.assertTrue(bootstrap['ok'])
        self.assertNotIn(self.token, str(bootstrap))
        self.assertEqual(bridge.products({'q': 'SYNTHETIC'})['result']['total'], 1)
        self.assertEqual(bridge.prepare(self.payload())['result']['salespersonKey'], 'Brown')
        client.logout()
        self.assertEqual(bridge.prepare(self.payload())['error']['code'], 'SESSION_EXPIRED')

    def test_foreign_signature_and_missing_or_stale_email_mapping_fail(self):
        with self.assertRaises(ServiceError):
            self.call('email.prepare', self.payload(salesperson='op-other'))
        self.operators[0]['email'] = 'changed@example.invalid'
        self.assertEqual(self.call('email.bootstrap')['signatures'], [])
        with self.assertRaises(ServiceError):
            self.call('email.prepare', self.payload())

    def test_export_requires_additional_permission_and_unknown_template_fails(self):
        with self.assertRaises(ServiceError):
            self.call('email.prepare', self.payload(format='eml'))
        self.user['permissions'].append('email.export')
        self.assertEqual(self.call('email.prepare', self.payload(format='eml'))['templateId'], 'classic-brand')
        request = self.payload()
        request['template_id'] = 'unknown'
        with self.assertRaises(ServiceError):
            self.call('email.prepare', request)

    def test_real_authority_logout_disabled_account_and_department_revision(self):
        self.user['enabled'] = False
        with self.assertRaises(ServiceError):
            self.call('email.products')
        self.user['enabled'] = True
        self.authority.sessions[self.token] = {'name': self.user['username'], 'hash': self.user['password_hash'],
                                               'expires': time.monotonic() + 100, 'department_revision': 'r1'}
        self.user['department_revision'] = 'r2'
        with self.assertRaises(ServiceError) as caught:
            self.call('email.bootstrap')
        self.assertEqual(caught.exception.code, 'permissions_changed')
        self.user['department_revision'] = 'r1'
        self.call('logout')
        with self.assertRaises(ServiceError):
            self.call('email.bootstrap')

    def test_permissions_are_rechecked_after_catalog_io_without_holding_business_lock(self):
        def load():
            self.assertFalse(self.authority.lock._is_owned())
            self.user['permissions'] = []
            return self.snapshot
        self.service.catalog_provider = load
        with self.assertRaises(ServiceError):
            self.call('email.products')

    def test_other_brands_remain_distinct_and_catalog_version_is_required(self):
        result = self.call('email.products')
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['products'][0]['brand'], 'MEANWELL')
        request = self.payload()
        request['catalog_version'] = 'stale'
        with self.assertRaises(ServiceError):
            self.call('email.prepare', request)
        request = self.payload()
        request['products'][0]['price'] = 1
        with self.assertRaises(ServiceError):
            self.call('email.prepare', request)

    def test_protocol_body_limit_is_bytes_and_does_not_enter_the_catalog(self):
        def forbidden_load():
            self.fail('oversized request must not load catalog')
        self.service.catalog_provider = forbidden_load
        with self.assertRaises(ServiceError):
            self.call('email.prepare', {'content': '中' * 800000})

    def test_admin_can_select_mapped_identities_and_default_service_stays_disabled(self):
        self.user['role'] = 'admin'
        self.assertEqual(len(self.call('email.bootstrap')['signatures']), 2)
        self.assertEqual(self.call('email.prepare', self.payload(salesperson='op-other'))['salespersonKey'], 'Charles')
        authority = Authority(local_documents=True, department_access=True)
        with self.assertRaises(ServiceError) as caught:
            authority.handle('email.bootstrap', {})
        self.assertEqual(caught.exception.code, 'configuration')

    def test_new_permissions_are_valid_but_not_granted_to_default_sales(self):
        policy = empty_policy()
        validate(policy)
        self.assertNotIn('tab.email', policy['departments'][0]['permissions'])
        self.assertNotIn('tab.email', get_default_salesperson_permissions())
        policy['departments'][1]['permissions'] = ['tab.email', 'email.export']
        validate(policy)


if __name__ == '__main__':
    unittest.main(verbosity=2)
