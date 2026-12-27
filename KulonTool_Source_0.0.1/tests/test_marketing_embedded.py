"""Embedded UI contracts, using an isolated fake service and temporary report directory."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen, Request

from modules.marketing.native_bridge import NativeMarketingBridge
from modules.marketing.desktop import create_asset_server, ASSETS
from modules.marketing.profiles import DEFAULT_PROFILE
from modules.marketing.rules import RULE_VERSION


class Client:
    token, username = 'fixture-token', 'fixture-user'
    user = {'username': username, 'region': '欧洲区', 'role': 'employee'}

    def __init__(self):
        analysis = {'rules_version': RULE_VERSION, 'fit': '符合画像', 'facts': ['官网事实'],
                    'inferences': ['潜在需求'], 'evidence': '官网引用',
                    'strategy': {'reason': '技术沟通', 'models': [], 'template': '工业电源'},
                    'registry_check': {'status': 'clear'},
                    'decision': {'grade': '优先推荐', 'judgments': [
                        {'id': 'countries', 'status': '符合', 'matched_codes': ['DE']}]}}
        self.snapshot = {'profiles': {DEFAULT_PROFILE['name']: deepcopy(DEFAULT_PROFILE)},
                         'leads': {'a': {'id': 'a', 'name': '测试企业', 'country': '德国',
                            'url': 'https://example.test', 'website': 'example.test', 'score': 86,
                            'profile': deepcopy(DEFAULT_PROFILE), 'reviewed': True, 'analysis': analysis}},
                         'model': 'deepseek-v4-pro', 'started': '', 'channel_stats': {}}
        self.calls, self.operation = [], ''

    def call(self, action, data):
        self.calls.append((action, deepcopy(data)))
        name = action.removeprefix('marketing.')
        if name == 'snapshot':
            return {**deepcopy(self.snapshot), 'cursor': None, 'total': len(self.snapshot['leads'])}
        if name == 'save_profile':
            self.snapshot['profiles'][data['profile']['name']] = data['profile']
            return {'saved': True}
        if name == 'delete':
            removed = self.snapshot['leads'].pop(data['id'])
            self.snapshot.setdefault('deleted', []).append(removed['id'])
            return {'deleted': True}
        if name == 'star':
            self.snapshot['leads'][data['id']]['starred'] = data['starred']
            return {'id': data['id'], 'starred': data['starred']}
        if name in ('discover', 'analyze', 'review', 'draft', 'apollo_company', 'apollo', 'apollo_email'):
            self.operation = name
            return {'job_id': 'job1'}
        if name == 'job':
            if self.operation == 'apollo':
                self.snapshot['leads']['a']['apollo'] = {
                    'domain': 'example.test', 'contacts': [
                        {'id': 'p1', 'name': 'Test Buyer', 'title': 'Buyer', 'status': 'available'}]}
                return {'status': 'done', 'result': {'count': 1}}
            if self.operation == 'apollo_email':
                self.snapshot['leads']['a']['apollo']['contacts'][0].update(
                    status='matched', email='buyer@example.test')
                return {'status': 'done', 'result': {'status': 'matched'}}
            return {'status': 'done', 'result': {'subject': '测试草稿', 'body': '测试正文'}}
        return []


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.client, self.mail = Client(), []
        self.bridge = NativeMarketingBridge(self.client, lambda: self.temp.name,
            open_email=lambda draft, identity: self.mail.append((draft, identity)))
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.bridge.close)

    def rpc(self, action, **data):
        result = self.bridge.invoke({'action': action, 'data': data})
        self.assertTrue(result['ok'], result)
        return result['result']

    def test_bootstrap_preserves_report_and_eligibility(self):
        result = self.rpc('bootstrap')
        self.assertTrue(result['rows'][0]['can_market'])
        self.assertTrue(Path(result['report_path']).is_file())
        self.assertIn('DE', result['default_profile']['countries'])
        self.assertNotIn('US', result['default_profile']['countries'])
        self.assertNotIn('token', result)

    def test_company_research_is_available_to_unanalyzed_customers(self):
        self.client.snapshot['leads']['a'].update(analysis=None, score=40)
        self.rpc('bootstrap')
        job = self.rpc('apollo_company', id='a')
        self.assertIn(('marketing.apollo_company', {'id': 'a'}), self.client.calls)
        self.assertEqual(self.rpc('job', job_id=job['job_id'])['status'], 'done')

    def test_apollo_is_a_manual_job_and_preserves_analysis(self):
        self.client.snapshot.update(apollo_available=True, apollo_minimum_score=75)
        before = self.rpc('bootstrap')
        self.assertEqual(before['apollo_minimum_score'], 75)
        self.assertNotIn('apollo', before['rows'][0])
        self.assertFalse(any(call == 'marketing.apollo' for call, _ in self.client.calls))

        job = self.rpc('apollo', id='a')
        result = self.rpc('job', job_id=job['job_id'])
        row, = result['snapshot']['rows']
        contact, = row['apollo']['contacts']
        self.assertNotIn('email', contact)
        self.assertFalse(any(call == 'marketing.apollo_email' for call, _ in self.client.calls))
        email_job = self.rpc('apollo_email', id='a', person_id=contact['id'])
        email_result = self.rpc('job', job_id=email_job['job_id'])
        self.assertEqual(email_result['snapshot']['rows'][0]['apollo']['contacts'][0]['email'], 'buyer@example.test')
        self.assertEqual(row['analysis'], before['rows'][0]['analysis'])
        self.assertNotIn('draft_key', result)

    def test_draft_handoff_is_native_and_once_only(self):
        self.rpc('bootstrap')
        self.rpc('draft', id='a')
        result = self.rpc('job', job_id='job1')
        self.assertEqual(self.rpc('job', job_id='job1')['draft_key'], result['draft_key'])
        self.rpc('open_email', draft_key=result['draft_key'])
        self.assertEqual(self.mail[0][0]['subject'], '测试草稿')
        self.assertEqual(self.mail[0][1], self.bridge.identity)
        self.assertFalse(self.bridge.invoke({'action': 'open_email', 'data': {'draft_key': result['draft_key']}})['ok'])

    def test_selected_template_is_forwarded_without_changing_the_recommendation(self):
        result=self.rpc('bootstrap')
        self.assertTrue(result['templates'])
        self.rpc('draft',id='a',template_id='enclosed-power')
        self.assertEqual(self.client.calls[-1][1]['template_id'],'enclosed-power')

    def test_stale_analysis_opens_the_draft_instead_of_blocking_it(self):
        self.client.snapshot['leads']['a']['analysis']['rules_version'] = 'old'
        self.rpc('bootstrap')
        result = self.bridge.invoke({'action': 'draft', 'data': {'id': 'a'}})
        # Only a missing analysis blocks; an outdated rule result is a warning.
        self.assertTrue(result['ok'], result)
        self.assertIn('marketing.draft', [a for a, _ in self.client.calls])

    def test_failed_job_applies_saved_rejection_snapshot(self):
        from unittest.mock import patch
        self.rpc('bootstrap')
        self.rpc('review',id='a')
        snapshot=deepcopy(self.client.snapshot)
        snapshot['leads']['a']['reviewed']=False
        snapshot['leads']['a']['analysis']['registry_check']={'status':'unavailable','reason':'读取超时'}
        self.client.snapshot = snapshot
        original = self.client.call
        with patch.object(self.client,'call',side_effect=lambda action,data: {'status':'error','message':'读取超时'}
                          if action == 'marketing.job' else original(action,data)):
            result=self.rpc('job',job_id='job1')
        self.assertEqual(result['status'],'error')
        self.assertFalse(result['snapshot']['rows'][0]['can_market'])

    def test_session_change_and_extra_parameters_are_rejected(self):
        self.rpc('bootstrap')
        result = self.bridge.invoke({'action': 'discover', 'data': {'profile': {}, 'settings': {}, 'owner': 'other'}})
        self.assertFalse(result['ok'])
        self.client.token = 'new-token'
        self.assertFalse(self.bridge.invoke({'action': 'refresh', 'data': {}})['ok'])

    def test_remote_failures_surface_the_curated_message(self):
        # RemoteError messages are curated user-facing text; the desktop must
        # show them instead of one generic line that hid the real cause.
        from unittest.mock import Mock
        from controlled.client import RemoteError
        self.rpc('bootstrap')
        self.client.call = Mock(side_effect=RemoteError(
            'unavailable', '无法访问受控数据服务；未回退共享文件，请检查服务状态'))
        result = self.bridge.invoke({'action': 'refresh', 'data': {}})
        self.assertFalse(result['ok'])
        self.assertIn('无法访问受控数据服务', result['error']['message'])

    def test_save_profile_and_unowned_job(self):
        self.rpc('bootstrap')
        profile = deepcopy(DEFAULT_PROFILE)
        profile['name'] = '另一画像'
        self.assertIn(profile['name'], self.rpc('save_profile', profile=profile, original_name=None)['profiles'])
        self.assertFalse(self.bridge.invoke({'action': 'job', 'data': {'job_id': 'other'}})['ok'])

    def test_delete_requires_analyzed_customer_and_updates_snapshot(self):
        self.client.snapshot['leads']['pending'] = {
            'id': 'pending', 'name': '待分析企业', 'country': '德国',
            'url': 'https://pending.test', 'website': 'pending.test', 'score': 0,
            'profile': deepcopy(DEFAULT_PROFILE)}
        self.rpc('bootstrap')
        blocked = self.bridge.invoke({'action': 'delete', 'data': {'id': 'pending'}})
        self.assertFalse(blocked['ok'])
        self.assertIn('仅可删除已分析的客户', blocked['error']['message'])
        updated = self.rpc('delete', id='a')
        self.assertEqual([row['id'] for row in updated['rows']], ['pending'])

    def test_star_is_persisted_and_shown_in_candidate_row(self):
        self.rpc('bootstrap')
        self.assertTrue(self.rpc('star', id='a', starred=True)['starred'])
        self.assertTrue(self.rpc('refresh')['rows'][0]['starred'])
        self.assertFalse(self.rpc('star', id='a', starred=False)['starred'])

    def test_large_candidate_list_is_sent_in_ui_pages(self):
        self.rpc('bootstrap')
        original = self.bridge.service.leads['a']
        self.bridge.service.leads = {
            str(index): {**deepcopy(original), 'id': str(index), 'large_note': 'x' * 1_000_000}
            for index in range(15)
        }
        first = self.bridge.paged_snapshot()
        rows = list(first['rows'])
        self.assertIsNotNone(first['page_cursor'])
        self.assertLess(len(json.dumps(first).encode()), 10 * 1024 * 1024)
        cursor = first['page_cursor']
        while cursor:
            page = self.rpc('page', cursor=cursor)
            self.assertLess(len(json.dumps(page).encode()), 10 * 1024 * 1024)
            rows.extend(page['rows'])
            cursor = page['page_cursor']
        self.assertEqual(len(rows), 15)


class AssetTests(unittest.TestCase):
    def test_private_module_serves_only_the_shared_card_assets(self):
        from modules.private_development.desktop import create_asset_server as private_server
        server=private_server()
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            root=f'http://127.0.0.1:{server.server_port}/private/web/'
            for asset in ('customer-card.js','customer-card.css','template-picker.js'):
                with urlopen(root+asset) as response:
                    expected=Path(__file__).parents[1]/'modules/marketing/web'/asset
                    self.assertEqual(response.read(),expected.read_bytes())
            with self.assertRaises(HTTPError):urlopen(root+'../marketing/native_bridge.py')
        finally:
            server.shutdown();server.server_close();thread.join()

    def test_all_assets_are_local_and_routes_restricted(self):
        server = create_asset_server()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            root = f'http://127.0.0.1:{server.server_port}'
            for asset in ASSETS:
                with urlopen(root + '/marketing/web/' + asset) as response:
                    self.assertEqual(response.status, 200)
                    self.assertIn("connect-src 'none'", response.headers['Content-Security-Policy'])
                    self.assertGreater(len(response.read()), 10)
            for path in ['/marketing/web/../native_bridge.py', '/private/web/', '/marketing/web/view.html']:
                with self.assertRaises(HTTPError):
                    urlopen(root + path)
            with self.assertRaises(HTTPError):
                urlopen(Request(root + '/marketing/web/', headers={'Host': 'example.test'}))
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main()
