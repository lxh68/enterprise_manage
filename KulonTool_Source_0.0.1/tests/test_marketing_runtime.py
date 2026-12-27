"""Formal adapters and workstation ledger; no real APIs or production records."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from controlled.authority import ServiceError
from controlled.marketing_service import MarketingBackend
from modules.marketing.local_report import LocalCustomerReport, HEADERS
from modules.marketing.profiles import DEFAULT_PROFILE
from modules.marketing.providers import Credentials
from modules.marketing.customer_policy import CompanyRegistry
from modules.marketing.remote import RemoteMarketingService
from controlled.client import Client
from openpyxl import load_workbook


class FakeAuthority:
    def __init__(self, directory):
        self.data, self.lock = Path(directory), threading.RLock()
        self.users = {name: {'username': name, 'role': 'salesperson', 'region': '欧洲区', 'enabled': True,
            'permissions': ['tab.marketing']} for name in ('one', 'two')}

    def _account(self, token):
        if token not in self.users:
            raise ServiceError('unauthorized', 'Login required')
        return deepcopy(self.users[token])


class MarketingRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_ledger_upserts_keeps_history_and_uses_current_selected_directory(self):
        directory = [self.root/'selected']
        report = LocalCustomerReport('one', lambda: directory[0])
        lead = {'id': 'company-1', 'name': '=HYPERLINK("https://bad.example")', 'score': 12}
        path = report.sync([lead, lead], '欧洲区')
        lead['score'] = 40
        self.assertEqual(report.sync([lead]), path)
        report.sync([{'id': 'company-2', 'name': 'Second'}])
        book = load_workbook(path)
        try:
            self.assertEqual(book.active.max_row, 3)
            self.assertEqual(book.active['B2'].data_type, 's')
            self.assertEqual(book.active['H2'].value, 40)
            self.assertEqual([c.value for c in book.active[1]], HEADERS)
        finally:
            book.close()
        directory[0] = self.root/'changed'
        new_path = report.sync([lead])
        self.assertEqual(new_path.parent, directory[0])
        self.assertTrue(path.exists())
        self.assertNotEqual(LocalCustomerReport('two', lambda: directory[0]).sync([]), new_path)

    def test_ledger_locked_target_keeps_previous_workbook(self):
        report = LocalCustomerReport('one', lambda: self.root)
        path = report.sync([{'id': 'first', 'name': 'Original'}])
        before = path.read_bytes()
        with patch('modules.marketing.local_report.os.replace', side_effect=PermissionError):
            with self.assertRaisesRegex(ValueError, '被占用'):
                report.sync([{'id': 'second', 'name': 'New'}])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.root.glob('.kulon-marketing-*')), [])

    def test_ledger_no_output_directory_does_not_fall_back_to_desktop(self):
        with self.assertRaises(ValueError):
            LocalCustomerReport('one', lambda: '').sync([])

    def backend(self):
        return MarketingBackend(FakeAuthority(self.root/'private'),
            credentials=Credentials('https://invalid.example', 'fixture', 'fixture'),
            registry_factory=lambda: CompanyRegistry(lambda: ([], True)))

    def test_server_ignores_claimed_identity_and_keeps_accounts_separate(self):
        backend = self.backend()
        backend.handle('marketing.save_profile', {'profile': DEFAULT_PROFILE, 'original_name': DEFAULT_PROFILE['name'], 'username': 'two'}, 'one')
        self.assertEqual(len(backend.service('one').profiles), 1)
        self.assertEqual(len(backend.service('two').profiles), 1)
        backend.authority.users['two']['permissions'] = []
        with self.assertRaises(ServiceError):
            backend.handle('marketing.snapshot', {}, 'two')
        with self.assertRaises(ServiceError):
            backend.handle('marketing.snapshot', {'username': 'one'}, 'invalid')

    def test_overnight_switch_is_per_account_and_limited_to_the_international_department(self):
        backend = self.backend()
        backend.authority.users['one']['department_name'] = '国际商务部'
        backend.authority.users['two']['department_name'] = '市场部'
        status = backend.handle('marketing.auto_status', {}, 'one')
        self.assertTrue(status['eligible'])
        self.assertTrue(status['enabled'])
        self.assertEqual(status['limit'], 30)
        self.assertFalse(backend.handle('marketing.auto_toggle', {'enabled': False}, 'one')['enabled'])
        self.assertFalse(backend.handle('marketing.auto_status', {}, 'one')['enabled'])
        with self.assertRaises(ServiceError):
            backend.handle('marketing.auto_toggle', {'enabled': True}, 'two')
        self.assertFalse(backend.handle('marketing.auto_status', {}, 'two')['eligible'])
        self.assertTrue(backend.handle('marketing.auto_toggle', {'enabled': True}, 'one')['enabled'])

    def test_server_job_is_private_and_exports_only_authenticated_snapshot(self):
        backend = self.backend()
        client = Client('http://127.0.0.1', transport=lambda op, body, token: backend.handle(op, body, token))
        client.token, client.username, client.user = 'one', 'one', backend.account('one')
        remote = RemoteMarketingService(client, lambda: self.root/'employee-output')
        self.assertTrue(remote.report_path.exists())
        backend.jobs['private-job'] = {'owner': 'one', 'status': 'done', 'result': None, 'service': None}
        with self.assertRaises(ServiceError):
            backend.handle('marketing.job', {'job_id': 'private-job'}, 'two')
        with self.assertRaises(ServiceError):
            backend.handle('marketing.analyze', {'id': 'not-owned'}, 'one')
        self.assertNotIn('credentials', str(backend.handle('marketing.snapshot', {}, 'one')))

    def test_apollo_company_job_scopes_and_reuses_saved_results(self):
        backend = self.backend()
        service = backend.service('one')
        task = service.store.create_task(DEFAULT_PROFILE, [], {})
        service.store.add_lead(task['id'], task['profile_id'], 60, {
            'id': 'company', 'name': 'Example', 'website': 'example.test', 'url': 'https://example.test',
            'profile': DEFAULT_PROFILE, 'score': 40})
        with patch('modules.marketing.apollo.load_key', return_value='fixture'), patch(
                'modules.marketing.apollo.requests.get') as http:
            http.return_value.status_code = 200
            http.return_value.json.return_value = {'organization': {'industry': 'lighting'}}
            with self.assertRaises(ServiceError):
                backend.handle('marketing.apollo_company', {'id': 'company'}, 'two')
            for _ in range(2):
                job = backend.handle('marketing.apollo_company', {'id': 'company'}, 'one')
                deadline = time.monotonic() + 5
                while True:
                    result = backend.handle('marketing.job', job, 'one')
                    if result['status'] != 'running' or time.monotonic() >= deadline:
                        break
                    time.sleep(0.01)
                self.assertEqual(result['status'], 'done', result.get('message'))
                report = result['snapshot']['leads']['company']['apollo_company']
                self.assertEqual(report['fields']['行业'], 'lighting')
            http.assert_called_once()

    def test_large_account_snapshot_is_paged_and_star_is_account_scoped(self):
        backend = self.backend()
        service = backend.service('one')
        task = service.store.create_task(DEFAULT_PROFILE, [], {})
        for index in range(24):
            service.store.add_lead(task['id'], task['profile_id'], 60, {
                'id': f'lead-{index}', 'name': f'Company {index}',
                'url': f'https://company-{index}.example', 'website': f'company-{index}.example',
                'profile': DEFAULT_PROFILE, 'pages': 'x' * 1_100_000,
            })
        first = backend.handle('marketing.snapshot', {'paged': True}, 'one')
        self.assertIsNotNone(first['cursor'])
        with self.assertRaises(ServiceError):
            backend.handle('marketing.snapshot', {'cursor': first['cursor']}, 'two')
        seen = dict(first['leads'])
        page = first
        while page['cursor']:
            page = backend.handle('marketing.snapshot', {'cursor': page['cursor']}, 'one')
            self.assertLess(len(json.dumps(page).encode()), 24 * 1024 * 1024)
            seen.update(page['leads'])
        self.assertEqual(len(seen), 24)
        self.assertEqual(first['total'], 24)
        with self.assertRaises(ServiceError):
            backend.handle('marketing.star', {'id': 'lead-0', 'starred': True}, 'two')
        self.assertTrue(backend.handle('marketing.star', {'id': 'lead-0', 'starred': True}, 'one')['starred'])
        self.assertTrue(backend.handle('marketing.snapshot', {}, 'one')['leads']['lead-0']['starred'])

    def test_server_job_returns_immediately_and_observes_role_revocation(self):
        backend = self.backend()
        gate = threading.Event()
        def discover(service, *args, **kwargs):
            gate.wait(3)
            return []
        with patch('modules.marketing.service.AcquisitionService.discover', discover):
            started = backend.handle('marketing.discover', {'profile': DEFAULT_PROFILE, 'settings': {}}, 'one')
            self.assertEqual(backend.handle('marketing.job', started, 'one')['status'], 'running')
            backend.authority.users['one']['permissions'] = []
            gate.set()
            for _ in range(100):
                if backend.jobs[started['job_id']]['status'] != 'running':
                    break
                time.sleep(.01)
        self.assertEqual(backend.jobs[started['job_id']]['status'], 'error')

    def test_failed_review_job_returns_saved_failure_snapshot(self):
        backend = self.backend()
        with patch('modules.marketing.service.AcquisitionService.confirm_candidate', side_effect=ValueError('测试核实失败')):
            service=backend.service('one')
            task=service.store.create_task(DEFAULT_PROFILE,[],{})
            service.store.add_lead(task['id'],task['profile_id'],60,
                {'id':'fixture','name':'Fixture','profile':DEFAULT_PROFILE,
                 'url':'https://fixture.example','website':'fixture.example'})
            started=backend.handle('marketing.review',{'id':'fixture'},'one')
            for _ in range(100):
                result=backend.handle('marketing.job',started,'one')
                if result['status']!='running': break
                time.sleep(.01)
        self.assertEqual(result['status'],'error')
        self.assertIn('snapshot',result)
        self.assertIn('fixture',result['snapshot']['leads'])

    def test_delete_analyzed_lead_removes_from_server_and_workstation_ledger(self):
        backend = self.backend()
        service = backend.service('one')
        task = service.store.create_task(DEFAULT_PROFILE, [], {})
        lead = {'id': 'fixture', 'name': 'Fixture', 'profile': DEFAULT_PROFILE,
                'url': 'https://fixture.example', 'website': 'fixture.example',
                'analysis': {'decision': {'grade': '待核实', 'judgments': []}, 'rules_version': 'v'}}
        service.store.add_lead(task['id'], task['profile_id'], 60, lead)
        client = Client('http://127.0.0.1', transport=lambda op, body, token: backend.handle(op, body, token))
        client.token, client.username, client.user = 'one', 'one', backend.account('one')
        remote = RemoteMarketingService(client, lambda: self.root/'employee-output')
        self.assertIn('fixture', remote.leads)
        snapshot = backend.handle('marketing.delete', {'id': 'fixture'}, 'one')
        remote.apply(snapshot)
        self.assertNotIn('fixture', remote.leads)
        book = load_workbook(remote.report_path)
        try:
            self.assertEqual(book.active.max_row, 1)
        finally:
            book.close()


if __name__ == '__main__':
    unittest.main()
