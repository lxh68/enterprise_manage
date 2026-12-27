import copy
import http.client
import tempfile
from pathlib import Path
import threading
import types
import unittest
from unittest.mock import patch

from modules.email.native_bridge import NativeEmailBridge
from modules.email.desktop import EmailDesktopModule, create_asset_server, download_destination
from modules.email.domain import EmailError


class ClientFixture:
    def __init__(self):
        self.token = 'synthetic-private-session'
        self.username = 'synthetic-employee'
        self.calls = []
        self.handler = None

    def call(self, operation, body=None):
        self.calls.append((operation, copy.deepcopy(body)))
        if self.handler:
            return self.handler(operation, body)
        if operation == 'email.bootstrap':
            return {'contract_version': 'email-v1', 'catalog_version': 'synthetic-v1', 'signatures': [],
                    'selected_signature_id': '', 'categories': [], 'templates': ['classic-brand'],
                    'export_available': True, 'token': self.token}
        return {'templateId': 'classic-brand', 'salespersonKey': 'Brown', 'products': []}


class NativeEmailBridgeTests(unittest.TestCase):
    def test_bootstrap_uses_existing_client_and_drops_private_fields(self):
        client = ClientFixture()
        bridge = NativeEmailBridge(client, theme='dark')
        result = bridge.bootstrap()
        self.assertTrue(result['ok'])
        self.assertNotIn(client.token, str(result))
        self.assertEqual(result['result']['theme'], 'dark')
        self.assertTrue(result['result']['copy_available'])
        self.assertFalse(result['result']['export_available'])
        self.assertEqual(client.calls, [('email.bootstrap', None)])
        self.assertEqual(set(bridge.actions()), {'email_bootstrap', 'email_products', 'email_prepare', 'email_export',
                                                 'email_track_output', 'email_open_mailto', 'email_save_draft'})

    def test_email_draft_survives_view_reload_but_not_session_change(self):
        client = ClientFixture()
        bridge = NativeEmailBridge(client)
        draft = {'template_id': 'classic-brand', 'salesperson_id': 'brown', 'products': [],
                 'content': {'subject': 'Edited subject', 'client': {'company': 'Synthetic Ltd'}}}
        self.assertTrue(bridge.save_draft({'revision': 1, 'draft': draft})['ok'])
        self.assertEqual(bridge.bootstrap()['result']['draft'], draft)
        older = dict(draft, content={'subject': 'Old content'})
        self.assertTrue(bridge.save_draft({'revision': 0, 'draft': older})['ok'])
        self.assertEqual(bridge.bootstrap()['result']['draft']['content']['subject'], 'Edited subject')
        client.token = 'different-session'
        self.assertEqual(bridge.bootstrap()['error']['code'], 'SESSION_EXPIRED')
        bridge.close()
        self.assertIsNone(bridge._draft)

    def test_open_mailto_only_accepts_allow_listed_recipients_and_forwards_once(self):
        opened = []
        client = ClientFixture()
        bridge = NativeEmailBridge(client, mailto_opener=opened.append)
        good = 'mailto:Brown@kulon.com?subject=Quotation%20request'
        self.assertTrue(bridge.open_mailto({'url': good})['ok'])
        self.assertEqual(opened, [good])
        # Unknown recipients, foreign protocols and injection attempts are refused without calling the host.
        for bad in ('mailto:attacker@example.com?subject=x', 'file:///C:/Windows/win.ini',
                    'MAILTO:Brown@kulon.com\r\nBcc:evil@example.com', 'mailto:', 'https://kulon.com',
                    'mailto:Brown@kulon.com?subject=' + 'a' * 2000, 42):
            with self.subTest(bad=bad):
                result = bridge.open_mailto({'url': bad})
                self.assertFalse(result['ok'], bad)
                self.assertIn(result['error']['code'], ('VALIDATION', 'FORBIDDEN'))
        self.assertEqual(opened, [good])

    def test_open_mailto_requires_a_host_opener(self):
        client = ClientFixture()
        bridge = NativeEmailBridge(client)
        result = bridge.open_mailto({'url': 'mailto:sales@kulon.com'})
        self.assertFalse(result['ok'])
        self.assertEqual(result['error']['code'], 'FEATURE_UNAVAILABLE')

    def test_download_counts_only_after_success_callback(self):
        from unittest.mock import Mock
        client = ClientFixture()
        client.report_analytics_event = Mock()
        bridge = NativeEmailBridge(client)
        request = {'contract_version': 'email-v1', 'catalog_version': 'catalog-1',
                   'template_id': 'classic-brand', 'salesperson_id': 'monica',
                   'format': 'png', 'products': [], 'content': {}}
        url = 'blob:http://127.0.0.1:12345/download'
        payload = {'request': request, 'url': url, 'event_id': '5fed244e-dce3-4e29-9fd3-12e48157bcee'}
        self.assertTrue(bridge.track_output(payload)['ok'])
        client.report_analytics_event.assert_not_called()
        bridge.download_complete(types.SimpleNamespace(url=url), False)
        client.report_analytics_event.assert_not_called()
        self.assertTrue(bridge.track_output(payload)['ok'])
        bridge.download_complete(types.SimpleNamespace(url=url), True)
        bridge.download_complete(types.SimpleNamespace(url=url), True)
        client.report_analytics_event.assert_called_once_with(
            'email', 'png', {'request': request}, event_id=payload['event_id'], username=client.username,
        )

    def test_old_window_cannot_use_a_new_login_or_return_an_old_result(self):
        client = ClientFixture()
        bridge = NativeEmailBridge(client)
        client.token = 'new-synthetic-session'
        self.assertEqual(bridge.bootstrap()['error']['code'], 'SESSION_EXPIRED')
        self.assertEqual(client.calls, [])
        bridge = NativeEmailBridge(client)
        def work(*_args):
            client.token = ''
            return {'sensitive_result': 'must not reach page'}
        client.handler = work
        result = bridge.prepare({'format': 'preview'})
        self.assertEqual(result['error']['code'], 'SESSION_EXPIRED')
        self.assertNotIn('sensitive_result', str(result))

    def test_close_discards_in_flight_response_without_blocking(self):
        client = ClientFixture()
        entered, release = threading.Event(), threading.Event()
        def work(*_args):
            entered.set()
            release.wait(3)
            return {'late': True}
        client.handler = work
        bridge, results = NativeEmailBridge(client), []
        thread = threading.Thread(target=lambda: results.append(bridge.prepare({'format': 'preview'})))
        thread.start()
        self.assertTrue(entered.wait(2))
        bridge.close()
        release.set()
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results[0]['error']['code'], 'CLOSED')

    def test_errors_never_reflect_raw_transport_messages(self):
        client = ClientFixture()
        def work(*_args):
            raise OSError('synthetic-private-session /private/path')
        client.handler = work
        result = NativeEmailBridge(client).bootstrap()
        self.assertEqual(result['error']['code'], 'UNAVAILABLE')
        self.assertNotIn('/private/path', str(result))

    def test_products_only_translate_fixed_fields(self):
        client = ClientFixture()
        bridge = NativeEmailBridge(client)
        self.assertTrue(bridge.products({'q': 'SYNTHETIC', 'offset': '0', 'limit': '10', 'imageOnly': 'false'})['ok'])
        self.assertEqual(client.calls[-1], ('email.products', {'query': 'SYNTHETIC', 'category': '', 'image_only': False, 'offset': 0, 'limit': 10}))
        count = len(client.calls)
        for request in ({'url': 'file:///private'}, {'offset': '-1'}, {'imageOnly': 'anything'}):
            self.assertFalse(bridge.products(request)['ok'])
        self.assertEqual(len(client.calls), count)

    def test_export_requires_a_renderer_and_revalidates_after_rendering(self):
        client = ClientFixture()
        self.assertEqual(NativeEmailBridge(client).export({'format': 'eml'})['error']['code'], 'FEATURE_UNAVAILABLE')
        rendered = {'kind': 'eml', 'contentType': 'message/rfc822', 'body': 'Synthetic MIME only', 'subject': 'Test'}
        bridge = NativeEmailBridge(client, lambda data, fmt: copy.deepcopy(rendered))
        self.assertTrue(bridge.export({'format': 'eml'})['ok'])
        self.assertEqual([op for op, _ in client.calls], ['email.prepare', 'email.prepare'])
        counter = 0
        def changes(*_args):
            nonlocal counter
            counter += 1
            return {'revision': counter}
        client.handler = changes
        self.assertEqual(bridge.export({'format': 'eml'})['error']['code'], 'CATALOG_CONFLICT')

    def test_oversize_and_unknown_formats_do_not_call_client(self):
        client = ClientFixture()
        bridge = NativeEmailBridge(client)
        self.assertFalse(bridge.prepare({'format': 'preview', 'content': '中' * 800000})['ok'])
        self.assertFalse(bridge.prepare({'format': 'eml'})['ok'])
        self.assertEqual(client.calls, [])

    def test_export_limit_accounts_for_serialized_rpc_body(self):
        bridge = NativeEmailBridge(ClientFixture(), lambda *_args: {
            'kind': 'eml', 'contentType': 'message/rfc822', 'body': '"' * (5 * 1024 * 1024), 'subject': 'Test'})
        self.assertEqual(bridge.export({'format': 'eml'})['error']['code'], 'EXPORT_TOO_LARGE')


class DesktopContainerTests(unittest.TestCase):
    def test_static_listener_has_no_identity_or_data_api(self):
        server = create_asset_server()
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
        thread.start()
        try:
            for path, expected in [('/email/web/?transport=native', 200), ('/api/email/v1/bootstrap', 404),
                                   ('/email/native_bridge.py', 404), ('/email/vendor/core/email-export.js', 404),
                                   ('/email/web/bridge.js', 200)]:
                connection = http.client.HTTPConnection('127.0.0.1', server.server_port)
                connection.request('GET', path)
                response = connection.getresponse()
                self.assertEqual(response.status, expected)
                if expected == 200:
                    self.assertIn("connect-src 'none'", response.getheader('Content-Security-Policy'))
                response.read()
                connection.close()
        finally:
            server.shutdown()
            thread.join(2)
            server.server_close()
        self.assertFalse(thread.is_alive())

    def test_unapproved_runtime_never_imports_or_starts_a_view(self):
        with self.assertRaises(EmailError):
            EmailDesktopModule(None, ClientFixture(), Path('.'))

    def test_factory_registers_only_worker_actions_and_closes_owned_resources(self):
        class Parent:
            def bind(self, *args, **kwargs): return 'binding'
            def unbind(self, *args): pass
        class Session:
            def __init__(self, **kwargs): self.closed = False
            def close(self): self.closed = True
        class View:
            def __init__(self, parent, **kwargs): self.options, self.methods, self.destroyed = kwargs, {}, False
            def expose(self, fn, **kwargs): self.methods[kwargs['name']] = kwargs
            def when_failed(self, callback): self.failed = callback
            def destroy(self): self.destroyed = True
        module = types.SimpleNamespace(WebSession=Session, WebView=View)
        with tempfile.TemporaryDirectory() as tmp, patch.dict('sys.modules', {'tkwry': module}), patch('modules.email.desktop.version', return_value='0.1.9'):
            desktop = EmailDesktopModule(Parent(), ClientFixture(), Path(tmp), allow_experimental_runtime=True)
            view, session, worker = desktop._view, desktop._session, desktop._thread
            self.assertEqual(len(view.methods), 7)
            self.assertTrue(all(v['run_in'] == 'worker' for v in view.methods.values()))
            self.assertTrue(view.options['bridge_allow'](desktop._entry_url))
            self.assertFalse(view.options['bridge_allow']('https://untrusted.example'))
            self.assertFalse(view.options['open_external'])
            desktop.close()
            desktop.close()
            self.assertTrue(view.destroyed and session.closed)
            self.assertFalse(worker.is_alive())
            self.assertEqual(desktop._bridge.bootstrap()['error']['code'], 'CLOSED')

    def test_only_blob_email_downloads_can_reach_the_configured_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / 'output'
            self.assertFalse(download_destination('file:///private', 'a.eml', 'http://127.0.0.1:1', directory))
            self.assertFalse(download_destination('blob:http://127.0.0.1:2/x', 'a.png', 'http://127.0.0.1:1', directory))
            target = Path(download_destination('blob:http://127.0.0.1:1/x', '../test.eml', 'http://127.0.0.1:1', directory))
            self.assertEqual(target.parent, directory.resolve())
