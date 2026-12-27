# -*- coding: utf-8 -*-
"""Regression tests for the business-rule changes approved on 2026-11-19.

Scope: CRM duplicate exclusion + contact email index, private-domain
eligibility, website confirmation wording, deploy safety + rejection logging,
region-scoped auto persona, local PI import, and batch lead deletion.
No test writes to permissions, account data, bindings or the CRM.
"""
import importlib.util
import json
import random
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from controlled.contact_email_index import ContactEmailIndex
from controlled.marketing_service import MarketingBackend
from core.local_quotation_import import _customer_table_fields, _field
from modules.marketing import auto_acquisition as auto_policy
from modules.marketing.customer_policy import CompanyRegistry
from modules.marketing.native_bridge import NativeMarketingBridge
from modules.marketing.profiles import REGION_COUNTRIES, normalize_profile
from modules.private_development import due_diligence
from modules.private_development import policy as pd_policy

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    'deploy_release', ROOT / 'tools' / 'deploy' / 'deploy_release.py')
deploy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(deploy)

RULES = {'blocked_states': [], 'blocked_stages': [], 'active_states': [],
         'active_stages': [], 'eligible_states': [], 'recent_days': 90}


def customer_row(**changes):
    row = {'delState': '0', 'custState': '3', 'custStage': '16',
           'labels': {'custState': '成交', 'custStage': '洽谈客户'},
           'marketing_value': '', 'quotationCreateDate': '', 'orderCreateDate': '',
           'businessCreateDate': ''}
    row.update(changes)
    return row


class FakeCRM:
    def __init__(self, keys, fail_key=None, address=None):
        self.keys, self.fail_key, self.address = keys, fail_key, address
        self.calls = 0

    def list_customers(self):
        return [{'customer_key_id': key} for key in self.keys], 'ok'

    def list_customer_contacts(self, key):
        self.calls += 1
        if key == self.fail_key:
            raise OSError('upstream read failed')
        return [{'email': self.address or ('buyer-%s@fixture.example' % key)}], 'ok'


class ContactEmailIndexTests(unittest.TestCase):
    def test_incremental_warmup_is_complete_and_persisted(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'state' / 'index.json'
            crm = FakeCRM(['k1', 'k2', 'k3'])
            index = ContactEmailIndex(path, lambda: crm, batch=2, min_interval=0,
                                      clock=lambda: 1000.0)
            self.assertEqual(index.emails(), (frozenset(), False))
            self.assertTrue(index.refresh_step())
            self.assertEqual(crm.calls, 2)
            self.assertFalse(index.emails()[1])
            self.assertTrue(index.refresh_step())
            emails, complete = index.emails()
            self.assertTrue(complete)
            self.assertIn('buyer-k1@fixture.example', emails)
            self.assertIn('buyer-k3@fixture.example', emails)
            # A fresh instance reads the persisted snapshot without CRM calls.
            reloaded = ContactEmailIndex(path, lambda: crm, batch=2, min_interval=0,
                                         clock=lambda: 1000.0)
            self.assertEqual(reloaded.emails()[0], emails)

    def test_failed_customer_keeps_index_incomplete(self):
        with tempfile.TemporaryDirectory() as folder:
            crm = FakeCRM(['k1', 'k2', 'k3'], fail_key='k2')
            index = ContactEmailIndex(Path(folder) / 'i.json', lambda: crm,
                                      batch=3, min_interval=0, clock=lambda: 1000.0)
            index.refresh_step()
            emails, complete = index.emails()
            self.assertFalse(complete)          # never claim full coverage
            self.assertIn('buyer-k1@fixture.example', emails)

    def test_public_mail_domains_are_not_indexed(self):
        with tempfile.TemporaryDirectory() as folder:
            crm = FakeCRM(['k1'], address='someone@gmail.com')
            index = ContactEmailIndex(Path(folder) / 'i.json', lambda: crm,
                                      batch=3, min_interval=0, clock=lambda: 1000.0)
            index.refresh_step()
            self.assertEqual(index.emails()[0], frozenset())

    def test_emails_never_expose_customer_records(self):
        with tempfile.TemporaryDirectory() as folder:
            crm = FakeCRM(['private-owner-id'], address='buyer@fixture.example')
            index = ContactEmailIndex(Path(folder) / 'i.json', lambda: crm,
                                      batch=3, min_interval=0, clock=lambda: 1000.0)
            index.refresh_step()
            self.assertEqual(index.emails()[0], frozenset({'buyer@fixture.example'}))
            self.assertNotIn('private-owner-id', str(index.emails()[0]))


class RegistryTests(unittest.TestCase):
    def test_contact_email_match_excludes_lead(self):
        registry = CompanyRegistry(
            lambda: ([], True),
            contact_email_provider=lambda: ({'buyer@fixture.example'}, True))
        result = registry.check({'name': 'Different Name', 'url': 'https://new.example',
                                 'pages': [{'emails': ['buyer@fixture.example']}]})
        self.assertEqual(result['status'], 'possible')
        self.assertTrue(result['excluded'])
        self.assertIn('已自动排除', result['reason'])
        self.assertEqual(next(c for c in result['checks']
                              if c['id'] == 'registry_contact_email')['status'], 'blocked')

    def test_incomplete_contact_index_is_skipped_not_treated_as_no_match(self):
        registry = CompanyRegistry(
            lambda: ([], True), contact_email_provider=lambda: (set(), False))
        result = registry.check({'name': 'X', 'pages': [{'emails': ['buyer@x.example']}]})
        self.assertFalse(result['contact_index_complete'])
        self.assertIn('索引尚未读取完整', result['reason'])
        self.assertEqual(next(c for c in result['checks']
                              if c['id'] == 'registry_contact_email')['status'], 'skipped')

    def test_broken_contact_provider_degrades_without_clearing_silently(self):
        def broken():
            raise OSError('cache unreadable')
        registry = CompanyRegistry(lambda: ([], True), contact_email_provider=broken)
        result = registry.check({'name': 'X'})
        self.assertEqual(result['status'], 'clear')
        self.assertFalse(result['contact_index_complete'])

    def test_unavailable_snapshot_is_never_excluded(self):
        registry = CompanyRegistry(lambda: (None, False),
                                   contact_email_provider=lambda: (set(), True))
        result = registry.check({'name': 'X'})
        self.assertEqual(result['status'], 'unavailable')
        self.assertFalse(result['excluded'])


class PrivateEligibilityTests(unittest.TestCase):
    def test_dealt_customer_with_stale_stage_is_eligible_and_flagged(self):
        result = pd_policy.eligibility(customer_row(), RULES)
        self.assertEqual(result['status'], 'eligible')
        self.assertTrue(result['stage_out_of_sync'])
        self.assertIn('不写回孚盟', result['reason'])

    def test_unrecognized_state_with_active_stage_is_still_trading(self):
        result = pd_policy.eligibility(
            customer_row(custState='99', labels={'custState': '未知', 'custStage': '洽谈客户'}),
            RULES)
        self.assertEqual(result['status'], 'active')
        self.assertEqual(result['kind'], 'trading')

    def test_blocked_and_excluded_are_classified_for_the_warning(self):
        blocked = pd_policy.eligibility(customer_row(delState='0', marketing_value='no'),
                                        RULES, marketing_field={'values': {'do_not_contact': 'no'}})
        self.assertEqual((blocked['status'], blocked['kind']), ('blocked', 'blocked'))
        excluded = pd_policy.eligibility(customer_row(delState='1'), RULES)
        self.assertEqual((excluded['status'], excluded['kind']), ('excluded', 'excluded'))


class WebsiteConfirmationTests(unittest.TestCase):
    def test_identity_summary_conclusion_is_removed(self):
        review = due_diligence.build_review(
            {'custName': 'Fixture Company', 'web': ''}, [], [], [], [], [],
            website={'status': 'not_found', 'host': '', 'url': ''})
        self.assertEqual(review['identity']['summary'], '')
        self.assertEqual(review['identity']['status'], 'needs_confirmation')

    def test_exempt_states_have_no_identity_note_but_stay_conservative(self):
        from modules.private_development.research import CustomerResearch
        # Constant-level contract: the two states are exempt from the note,
        # while page-restricted / candidate states keep it.
        self.assertEqual(
            CustomerResearch.NO_CONFIRM_WEBSITE_STATUSES,
            frozenset(('crm_address_invalid', 'not_found')))
        self.assertEqual(
            CustomerResearch.MANUAL_WEBSITE_STATUSES,
            frozenset(('crm_read_restricted', 'candidate_review')))


class AutoProfileTests(unittest.TestCase):
    def test_profile_is_scoped_to_account_region_including_singapore(self):
        pool = {code for code, _ in REGION_COUNTRIES['oceania_east']}
        self.assertIn('SG', pool)
        for seed in range(25):
            profile = auto_policy.random_profile(random.Random(seed), region='东澳区')
            self.assertEqual(profile['regions'], ['oceania_east'])
            self.assertTrue(set(profile['countries']) <= pool)
            normalize_profile(profile)

    def test_blank_region_is_not_eligible(self):
        base = {'username': 'X', 'role': 'salesperson', 'enabled': True,
                'must_change_password': False, 'department_name': '国际商务部'}
        self.assertTrue(auto_policy.eligible(dict(base, region='东澳区')))
        for blank in ('', '   ', None):
            self.assertFalse(auto_policy.eligible(dict(base, region=blank)))

    def test_unknown_region_keeps_legacy_random_behaviour(self):
        profile = auto_policy.random_profile(random.Random(7), region='未配置区')
        normalize_profile(profile)
        self.assertEqual(len(profile['regions']), 1)


class LocalQuotationImportTests(unittest.TestCase):
    def test_customer_table_fields_ignore_seller_card(self):
        tables = [
            [['Quote No', 'Q-1', 'Quote Date', '2026/1/1'],
             ['Purchaser', 'Arqtech Pte Ltd', 'Attn', 'Grace'],
             ['Address', '1 Fusionopolis Way, Singapore', 'Tel', '+65 6123 4567'],
             ['E-mail', 'grace@customlicht.com.sg', 'WhatsApp', '+65 8888']],
            [['Model', 'Qty', 'Unit Price'], ['XLG-320-H', '2', '10']],
            [['WhatsApp', '+65 1111 seller', 'E-mail', 'seller@kulon.com']],
        ]
        fields = _customer_table_fields(tables)
        self.assertEqual(fields['company_name'], 'Arqtech Pte Ltd')
        self.assertEqual(fields['address_detail'], '1 Fusionopolis Way, Singapore')
        self.assertEqual(fields['attn'], 'Grace')
        self.assertEqual(fields['tel'], '+65 6123 4567')
        self.assertEqual(fields['email'], 'grace@customlicht.com.sg')
        self.assertEqual(fields['whatsapp'], '+65 8888')
        self.assertNotIn('seller@', str(fields))

    def test_shared_row_labels_do_not_leak_into_values(self):
        self.assertEqual(_field(['Attn: Grace               E-mail: grace@x.example'], 'Attn'),
                         'Grace')
        self.assertEqual(_field(['Purchaser: Acme Ltd        Quote Date: 2026/1/1'], 'Purchaser'),
                         'Acme Ltd')


class BatchDeleteTests(unittest.TestCase):
    def setUp(self):
        self.service = SimpleNamespace(
            leads={'a': {'analysis': {'decision': {'grade': '优先推荐'}}},
                   'b': {'analysis': {'decision': {'grade': '一般推荐'}}}},
            profiles={}, model='m', started='', store=SimpleNamespace())
        self.service.delete_lead = self.service.leads.pop
        self.service.channel_stats = lambda: {}
        self.backend = MarketingBackend(object())
        self.backend.account = lambda token: {'username': 'EAD1', 'role': 'salesperson'}
        self.backend.service = lambda token: self.service

    def test_action_is_in_the_native_bridge_allowlist(self):
        self.assertEqual(NativeMarketingBridge.ACTIONS['delete_batch'], {'ids'})

    def test_batch_delete_reuses_the_single_delete_routine(self):
        snapshot = self.backend.handle('marketing.delete_batch', {'ids': ['a', 'b']}, 'token')
        self.assertEqual(snapshot['leads'], {})
        self.assertEqual(self.service.leads, {})

    def test_batch_delete_rejects_unknown_or_invalid_ids(self):
        for payload in ({'ids': []}, {'ids': ['a', 'a']}, {'ids': ['not-mine']},
                        {'ids': ['a'] * 51}, {'ids': 'a'}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.backend.handle('marketing.delete_batch', payload, 'token')


class DeployScriptTests(unittest.TestCase):
    def test_generated_shell_is_safe_and_never_renames_a_release(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'controlled').mkdir()
            (root / 'controlled' / 'a.py').write_text('x = 1\n', encoding='utf-8')
            plan = deploy.build_plan('3.0.59-test', ['controlled/a.py'], root)
            script = deploy.render_shell(plan)
            self.assertTrue(deploy.assert_shell_safety(script))
            self.assertIn('TARGET_EXISTS', script)
            self.assertIn('cp -a "$BASE" "$NEW"', script)
            self.assertIn('ln -sfnT', script)
            self.assertIn('systemctl restart', script)
            self.assertIn('RESTART_FAILED', script)
            self.assertNotIn('mv "$NEW"', script)
            self.assertIn('HASH_MISMATCH', script)
            self.assertIn('TREE_OK', script)
            self.assertEqual(plan['files']['controlled/a.py']['size'],
                             len((root / 'controlled' / 'a.py').read_bytes()))

    def test_safety_check_rejects_a_release_rename(self):
        bad = ('TARGET_EXISTS\nBASE_INVALID\nsystemctl restart svc\nRESTART_FAILED\n'
               'ln -sfnT a b\n'
               'mv /opt/kulontool-isolated/releases/old '
               '/opt/kulontool-isolated/releases/new')
        with self.assertRaises(ValueError):
            deploy.assert_shell_safety(bad)

    def test_name_and_path_validation(self):
        for bad in ('../etc', '/abs', 'a b', '..', "o'brien"):
            with self.subTest(name=bad), self.assertRaises(ValueError):
                deploy.validate_name(bad)
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                deploy.validate_files(['../../etc/passwd'], folder)


if __name__ == '__main__':
    unittest.main()
