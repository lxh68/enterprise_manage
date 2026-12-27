"""Synthetic account tests, invoked only with temporary service directories."""
from copy import deepcopy
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch

assert os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'service'
assert os.environ.get('KULONTOOL_DATA_DIR') and os.environ.get('KULONTOOL_BUSINESS_ROOT')

from core import auth
from core.permissions import PermissionChecker
from controlled.departments import DepartmentStore, empty_policy
from controlled.authority import Authority, ServiceError
from utils import json_storage as storage


class ScopeProfileTests(unittest.TestCase):
    def setUp(self):
        self.accounts = [{'username': 'synthetic-market', 'role': 'salesperson', 'region': '',
                          'permissions': ['tab.quote'], 'assigned_operators': [], 'enabled': True}]
        self.saved = []
        def save(rows):
            self.saved.append(deepcopy(rows))
            self.accounts = deepcopy(rows)
            return True
        self.loader = patch('core.auth.load_users', side_effect=lambda: deepcopy(self.accounts))
        self.writer = patch('core.auth.save_users', side_effect=save)
        self.loader.start()
        self.writer.start()
        self.addCleanup(self.loader.stop)
        self.addCleanup(self.writer.stop)

    def test_explicit_grant_survives_department_policy_and_can_be_revoked(self):
        self.assertTrue(auth.update_user_profile('synthetic-market', client_view_all=True)[0])
        data = Path(os.environ['KULONTOOL_DATA_DIR'])
        data.mkdir(parents=True, exist_ok=True)
        policy = empty_policy()
        policy['assignments']['synthetic-market'] = 'marketing'
        self.assertTrue(storage.save_json_data(data / 'departments.json', policy))
        store = DepartmentStore(data)
        scoped = store.apply(self.accounts[0])
        self.assertTrue(PermissionChecker(scoped).can_see_all_regions())
        self.assertFalse(PermissionChecker(scoped).can_view_all_business_documents())
        self.assertFalse(PermissionChecker(scoped).can('tab.quote'))
        self.assertTrue(auth.update_user_profile('synthetic-market', client_view_all=False)[0])
        self.assertFalse(PermissionChecker(store.apply(self.accounts[0])).can_see_all_regions())
        self.assertEqual(self.accounts[0]['permissions'], ['tab.quote'])

    def test_blank_region_edit_does_not_grant_all_and_omitted_scope_preserves_existing(self):
        self.assertTrue(auth.update_user_profile('synthetic-market', region='')[0])
        self.assertNotIn('client.view_all', self.accounts[0]['permissions'])
        self.assertTrue(auth.update_user_profile('synthetic-market', client_view_all=True)[0])
        self.assertTrue(auth.update_user_profile('synthetic-market', display_name='Synthetic')[0])
        self.assertIn('client.view_all', self.accounts[0]['permissions'])

    def test_invalid_scope_fails_without_saving(self):
        self.assertFalse(auth.update_user_profile('synthetic-market', client_view_all='true')[0])
        self.assertEqual(self.saved, [])

    def test_controlled_profile_scope_change_requires_an_administrator(self):
        self.accounts[0]['password_hash'] = 'synthetic-employee-hash'
        self.accounts.append({'username': 'synthetic-admin', 'role': 'admin', 'enabled': True,
                              'password_hash': 'synthetic-admin-hash', 'permissions': ['*']})
        authority = Authority(local_documents=True)
        for account in self.accounts:
            authority.sessions[account['username']] = {'name': account['username'],
                'hash': account['password_hash'], 'expires': time.monotonic() + 60}
        body = {'args': ['synthetic-market'], 'kwargs': {'client_view_all': True}}
        with self.assertRaises(ServiceError) as error:
            authority.handle('auth.update_user_profile', body, 'synthetic-market')
        self.assertEqual(error.exception.code, 'forbidden')
        self.assertEqual(self.saved, [])
        self.assertTrue(authority.handle('auth.update_user_profile', body, 'synthetic-admin')[0])
        self.assertIn('client.view_all', self.accounts[0]['permissions'])


if __name__ == '__main__':
    unittest.main()
