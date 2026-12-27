"""Native bridge scope, session, handoff and local asset boundaries; no live APIs."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock
from urllib.request import urlopen, Request
from urllib.error import HTTPError

from controlled.client import RemoteError
from modules.private_development.native_bridge import NativePrivateBridge
from modules.private_development.desktop import create_asset_server, ASSETS, ROOT
from modules.private_development.filters import validate_filters


class Client:
    token, username = 'fixture-token', 'fixture-user'

    def __init__(self):
        self.calls=[]
        self.filters=validate_filters()

    def call(self, operation, data):
        self.calls.append((operation,deepcopy(data)))
        action=operation.split('.')[-1]
        if action=='filters':return {'filters':deepcopy(self.filters),'region_scope':{'region':'欧洲区','countries':['DE']}}
        if action=='save_filters':self.filters=deepcopy(data['filters']);return self.call('private_development.filters',{})
        if action=='customers':return {'bound':False,'rows':[],'total':0}
        if action=='draft':return {'job_id':'draft-job'}
        if action=='job':return {'status':'done','result':{'company':'Fixture Co','content':{'intro':'Trusted server draft'}}}
        return {}


class NativePrivateTests(unittest.TestCase):
    def setUp(self):
        self.client=Client();self.opened=Mock()
        self.bridge=NativePrivateBridge(self.client,{'username':'fixture-user','role':'salesperson'},open_email=self.opened)

    def invoke(self,action,data=None):
        return self.bridge.invoke({'action':action,'data':data or {}})

    def test_bootstrap_does_not_expose_token(self):
        response=self.invoke('bootstrap');self.assertTrue(response['ok'])
        self.assertNotIn('fixture-token',json.dumps(response));self.assertIn('countries',response['result']['options'])

    def test_busy_response_preserves_only_safe_error_details(self):
        self.client.call = Mock(side_effect=RemoteError('busy', 'internal details'))
        response = self.invoke('job', {'job_id': 'fixture-job'})
        self.assertFalse(response['ok'])
        self.assertEqual(response['error']['code'], 'busy')
        self.assertNotIn('internal details', response['error']['message'])

    def test_transport_and_remote_failures_surface_the_curated_message(self):
        # RemoteError messages are curated user-facing text (无法访问受控数据服务、
        # 服务器证书校验失败、服务端 reject 文案). The desktop must show them
        # instead of one generic '操作暂未完成' that hid the real cause.
        self.client.call = Mock(side_effect=RemoteError(
            'unavailable', '无法访问受控数据服务；未回退共享文件，请检查服务状态'))
        response = self.invoke('customers', {'offset': 0, 'limit': 100})
        self.assertFalse(response['ok'])
        self.assertIn('无法访问受控数据服务', response['error']['message'])

    def test_confirmation_reports_that_saved_analysis_is_stale(self):
        self.client.call = Mock(side_effect=RemoteError('private_analysis_required', 'internal details'))
        for action in ('confirm', 'draft'):
            response = self.invoke(action, {'customer_id': 'fixture'})
            self.assertFalse(response['ok'])
            self.assertIn('请重新分析', response['error']['message'])
            self.assertNotIn('internal details', response['error']['message'])

    def test_selected_builtin_template_is_forwarded_with_private_draft(self):
        response=self.invoke('draft',{'customer_id':'fixture','campaign':{'objective':'first_contact','dimensions':['website'],'collect_contacts':True},
                                      'confirmed':True,'confirmation':'已核实','template_id':'enclosed-power'})
        self.assertTrue(response['ok'])
        self.assertEqual(self.client.calls[-1][1]['template_id'],'enclosed-power')
        self.assertTrue(self.invoke('bootstrap')['result']['templates'])

    def test_customer_request_cannot_widen_owner_or_region(self):
        self.assertFalse(self.invoke('customers',{'ownerCtId':['other']})['ok'])
        self.assertFalse(self.invoke('customers',{'filters':validate_filters()})['ok'])
        self.assertTrue(self.invoke('customers',{'offset':0,'limit':100})['ok'])
        body=self.client.calls[-1][1]
        self.assertEqual(body['view'],'matched');self.assertEqual(body['status'],'')
        self.assertNotIn('ownerCtId',body)

    def test_clear_resets_only_filters(self):
        self.client.filters['contact']='email'
        result=self.invoke('clear_filters')['result']
        self.assertEqual(result['filters'],validate_filters())
        self.assertEqual(result['region_scope']['countries'],['DE'])
        self.assertEqual(self.client.calls[0][0],'private_development.save_filters')

    def test_saved_portrait_is_used_for_customer_refresh_then_clear_restores_all(self):
        chosen=validate_filters()
        chosen['fields']={'industries':['industrial_automation']}
        self.assertTrue(self.invoke('save_filters',{'filters':chosen})['ok'])
        self.assertTrue(self.invoke('customers',{'offset':0,'limit':100})['ok'])
        self.assertEqual(self.client.calls[-1][1]['filters'],chosen)
        self.assertTrue(self.invoke('clear_filters')['ok'])
        self.assertTrue(self.invoke('customers',{'offset':0,'limit':100})['ok'])
        self.assertEqual(self.client.calls[-1][1]['filters'],validate_filters())

    def test_customer_directions_derived_from_scoped_server_rows(self):
        original=self.client.call
        def with_rows(operation,data):
            if operation.endswith('.customers'):
                return {'rows':[{'id':'one','lastTrackInfo':'从未跟进'},
                                {'id':'two','labels':{'custState':'成交'}}],'bound':False}
            return original(operation,data)
        self.client.call=with_rows
        rows=self.invoke('customers')['result']['rows']
        self.assertEqual(rows[0]['campaign_recommendation']['objective'],'first_contact')
        self.assertEqual(rows[1]['campaign_recommendation']['objective'],'reorder')

    def test_changed_identity_before_and_during_call_rejected(self):
        self.client.username='other';self.assertFalse(self.invoke('bootstrap')['ok'])
        self.assertFalse(self.client.calls)
        self.client.username='fixture-user';original=self.client.call
        def switch(*args):
            result=original(*args);self.client.token='other-token';return result
        self.client.call=switch
        self.assertFalse(self.invoke('bootstrap')['ok'])

    def test_close_revokes_handoffs(self):
        self.bridge.drafts['key']={'company':'Fixture'};self.bridge.close()
        self.assertFalse(self.invoke('open_email',{'draft_key':'key'})['ok']);self.opened.assert_not_called()

    def test_opaque_handoff_uses_server_draft_once(self):
        self.assertFalse(self.invoke('open_email',{'draft_key':'forged'})['ok'])
        self.assertTrue(self.invoke('draft',{'customer_id':'one','campaign':{},'confirmed':True,'confirmation':'fixture'})['ok'])
        result=self.invoke('job',{'job_id':'draft-job'})['result']['result']
        key=result['draft_key'];self.assertTrue(self.invoke('open_email',{'draft_key':key})['ok'])
        self.assertEqual(self.opened.call_args.args[0]['content']['intro'],'Trusted server draft')
        self.assertFalse(self.invoke('open_email',{'draft_key':key})['ok'])

    def test_failed_handoff_keeps_draft_for_retry(self):
        self.bridge.drafts['key'] = {'company': 'Fixture Co', 'content': {'intro': 'Saved body'}}
        original = self.client.call
        def fail_auth(operation, data):
            if operation == 'private_development.filters':
                raise RemoteError('unavailable', '连接暂时中断')
            return original(operation, data)
        self.client.call = fail_auth
        self.assertFalse(self.invoke('open_email', {'draft_key': 'key'})['ok'])
        self.assertIn('key', self.bridge.drafts)
        self.opened.assert_not_called()
        self.client.call = original
        self.assertTrue(self.invoke('open_email', {'draft_key': 'key'})['ok'])
        self.assertNotIn('key', self.bridge.drafts)

    def test_fixed_actions_and_admin_boundary(self):
        for action in ('delete','detail','config','catalog','save_config'):
            self.assertFalse(self.invoke(action)['ok'])
        self.assertFalse(self.client.calls)

    def test_invalid_payload_and_exception_redaction(self):
        self.assertFalse(self.bridge.invoke([])['ok'])
        self.assertFalse(self.invoke('bootstrap',{'token':'forged'})['ok'])
        self.assertFalse(self.invoke('customers',{'offset':float('nan')})['ok'])
        self.assertFalse(self.invoke('draft',{'confirmation':'x'*140000})['ok'])
        self.client.call=Mock(side_effect=RuntimeError('secret-token'))
        self.assertNotIn('secret-token',json.dumps(self.invoke('bootstrap')))

    def test_assets_pinned_complete_and_no_cdn(self):
        for name in ASSETS:
            asset_root=ROOT.parents[1]/'marketing'/'web' if name in ('customer-card.js','customer-card.css','template-picker.js') else ROOT
            self.assertTrue((asset_root/name).is_file(),name)
        manifest=json.loads((ROOT/'vendor/manifest.json').read_text())
        for package in manifest['packages']:
            self.assertEqual(package['license'],'MIT')
            for file in package['files']:
                self.assertEqual(hashlib.sha256((ROOT/'vendor'/file['file']).read_bytes()).hexdigest(),file['sha256'])
        index=(ROOT/'index.html').read_text(encoding='utf-8')
        self.assertNotIn('https://',index)
        self.assertNotIn('vue.global',index)
        self.assertNotIn('v-html',(ROOT/'view.html').read_text(encoding='utf-8'))

    def test_static_server_host_and_csp(self):
        server=create_asset_server();thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        origin=f'http://127.0.0.1:{server.server_port}'
        try:
            with urlopen(origin+'/private/web/') as response:
                csp=response.headers['Content-Security-Policy']
                self.assertIn("connect-src 'none'",csp);self.assertNotIn('unsafe-eval',csp)
            for path in ('/private/web/../native_bridge.py','/private/web/view.html','/private/web/vendor/manifest.json'):
                with self.assertRaises(HTTPError):urlopen(origin+path)
            with self.assertRaises(HTTPError):urlopen(Request(origin+'/private/web/',headers={'Host':'example.invalid'}))
        finally:server.shutdown();server.server_close();thread.join(2)


    def test_website_status_survives_the_action_whitelist(self):
        """The web UI always sends website_status; it must not hit 此操作未开放."""
        payload = {'customer_id': 'fixture', 'campaign': {'objective': 'x', 'dimensions': ['website']},
                   'confirmed': True, 'confirmation': '已核实无进行中交易',
                   'status_confirmed': True, 'website_confirmed': True,
                   'website_status': 'candidate_review', 'confirmation_id': 'fixture-id'}
        for action in ('confirm', 'draft'):
            data = dict(payload)
            if action == 'draft':
                data['template_id'] = 'classic-brand'
            response = self.invoke(action, data)
            self.assertTrue(response.get('ok'), f'{action}: {response}')


if __name__=='__main__':unittest.main()
