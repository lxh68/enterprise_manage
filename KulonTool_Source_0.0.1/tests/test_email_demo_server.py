import http.client
import json
import sys
import threading
import unittest

from modules.email.demo_server import create_server
from modules.email.domain import EmailRequest, EmailError


class EmailDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(sys.executable)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def request(self, route, payload=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        options = {'Content-Type': 'application/json', 'X-Kulon-Demo': '1', **(headers or {})}
        connection.request('POST' if payload is not None else 'GET', route,
                           json.dumps(payload) if payload is not None else None, options)
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return result

    def payload(self):
        return {'contract_version': 'email-v1', 'catalog_version': 'synthetic-v1', 'template_id': 'classic-brand',
                'salesperson_id': 'demo-only', 'products': [{'brand': 'MEANWELL', 'model': 'RSP-500-48'}],
                'content': {}, 'format': 'preview'}

    def test_bootstrap_clearly_identifies_synthetic_environment(self):
        status, _, body = self.request('/api/email/v1/bootstrap')
        self.assertEqual(status, 200)
        self.assertIn('未连接生产', json.loads(body)['notice'])

    def test_prepare_uses_catalog_not_client_price(self):
        status, _, body = self.request('/api/email/v1/prepare', self.payload())
        self.assertEqual(status, 200)
        self.assertIsNone(json.loads(body)['products'][0]['price'])
        payload = self.payload()
        payload['products'][0]['price'] = 1
        self.assertEqual(self.request('/api/email/v1/prepare', payload)[0], 400)

    def test_host_origin_and_request_header_are_checked(self):
        self.assertEqual(self.request('/api/email/v1/bootstrap', headers={'Host': 'untrusted.example'})[0], 403)
        self.assertEqual(self.request('/api/email/v1/prepare', self.payload(), {'Origin': 'https://untrusted.example'})[0], 403)
        self.assertEqual(self.request('/api/email/v1/prepare', self.payload(), {'X-Kulon-Demo': ''})[0], 403)

    def test_static_allowlist_does_not_expose_source_or_configuration(self):
        for route in ('/email/vendor/core/ai-engine.js', '/email/demo_server.py', '/email/vendor/registry.py',
                      '/api/ai/config', '/data/products.json', '/__shutdown', '/email/web/../demo_server.py'):
            with self.subTest(route=route):
                self.assertEqual(self.request(route)[0], 404)
        status, headers, body = self.request('/email/web/')
        self.assertEqual(status, 200)
        self.assertIn('Content-Security-Policy', headers)
        self.assertNotIn(b'ai-settings-modal', body)
        self.assertIn(b'sandbox="allow-same-origin"', body)

    def test_highlights_are_bounded_marketing_overrides(self):
        payload = self.payload()
        payload['products'][0]['highlights_override'] = ['Custom application note']
        self.assertEqual(self.request('/api/email/v1/prepare', payload)[0], 200)
        payload['products'][0]['highlights_override'] *= 7
        with self.assertRaises(EmailError):
            EmailRequest.from_payload(payload)
