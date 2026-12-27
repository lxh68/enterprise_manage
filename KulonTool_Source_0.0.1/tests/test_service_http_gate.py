"""HTTP gate behavior: read-only private-development listings must not be blocked
by an in-flight business save, while writes still queue on the global gate."""
import http.client
import json
import threading
import unittest

from controlled.service_http import CONCURRENT_READ_OPERATIONS, make_service_server


class FakeAuthority:
    """Records calls; no real storage or permissions needed for transport tests."""

    def __init__(self):
        self.lock = threading.RLock()
        self.calls = []

    def handle(self, operation, body, token):
        self.calls.append(operation)
        return {'operation': operation}


def post(port, operation, body=None):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    try:
        payload = json.dumps({'operation': operation, 'body': body or {}})
        connection.request('POST', '/v1/call', body=payload,
                           headers={'Content-Type': 'application/json', 'Content-Length': str(len(payload))})
        response = connection.getresponse()
        return response.status, json.loads(response.read().decode('utf-8'))
    finally:
        connection.close()


class ServiceHTTPGateTests(unittest.TestCase):
    def test_default_operation_wait_is_eight_seconds(self):
        authority = FakeAuthority()
        with make_service_server(authority, port=0) as server:
            self.assertEqual(server.operation_wait, 8)

    def test_read_operations_bypass_the_gate_while_writes_wait(self):
        authority = FakeAuthority()
        with make_service_server(authority, port=0, operation_wait=0.2) as server:
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
            thread.start()
            try:
                # Simulate a long business save holding the global writer gate.
                self.assertTrue(server.operation_gate.acquire(timeout=1))
                try:
                    for operation in CONCURRENT_READ_OPERATIONS:
                        status, body = post(port, operation)
                        self.assertEqual(status, 200, operation)
                        self.assertTrue(body['ok'], operation)
                    # Shared-document mutations must still wait for the writer.
                    for operation in ('read', 'catalog.save', 'products.save', 'private_development.save_config'):
                        status, body = post(port, operation)
                        self.assertEqual((status, body['code']), (503, 'busy'), operation)
                finally:
                    server.operation_gate.release()
                # With the gate free, the write operation goes through.
                status, body = post(port, 'read')
                self.assertEqual(status, 200)
                self.assertEqual(authority.calls.count('read'), 1)
                self.assertEqual(len(authority.calls), len(CONCURRENT_READ_OPERATIONS) + 1)
            finally:
                server.shutdown()
                thread.join(timeout=5)

    def test_full_writer_queue_keeps_connections_available_for_navigation(self):
        authority = FakeAuthority()
        with make_service_server(authority, port=0, max_connections=4) as server:
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
            thread.start()
            self.assertTrue(server.writer_waiters.acquire(blocking=False))
            self.assertTrue(server.writer_waiters.acquire(blocking=False))
            try:
                status, body = post(port, 'catalog.menu')
                self.assertEqual((status, body['ok']), (200, True))
                status, body = post(port, 'read')
                self.assertEqual((status, body['code']), (503, 'busy'))
                self.assertEqual(authority.calls, ['catalog.menu'])
            finally:
                server.writer_waiters.release()
                server.writer_waiters.release()
                server.shutdown()
                thread.join(timeout=5)

    def test_slow_private_fetch_does_not_block_catalog_navigation(self):
        entered, release = threading.Event(), threading.Event()

        class SlowAuthority(FakeAuthority):
            def handle(self, operation, body, token):
                if operation == 'private_development.detail':
                    entered.set()
                    if not release.wait(2):
                        raise RuntimeError('test fetch never released')
                return super().handle(operation, body, token)

        authority = SlowAuthority()
        with make_service_server(authority, port=0, max_connections=4, operation_wait=0.2) as server:
            port = server.server_address[1]
            listener = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
            listener.start()
            result = []
            slow = threading.Thread(target=lambda: result.append(post(port, 'private_development.detail')))
            slow.start()
            try:
                self.assertTrue(entered.wait(1))
                status, body = post(port, 'catalog.menu')
                self.assertEqual((status, body['ok']), (200, True))
            finally:
                release.set()
                slow.join(timeout=3)
                server.shutdown()
                listener.join(timeout=5)
            self.assertFalse(slow.is_alive())
            self.assertEqual(result[0][0], 200)

    def test_business_value_errors_keep_their_message_but_unknown_errors_stay_generic(self):
        class FailingAuthority(FakeAuthority):
            def handle(self, operation, body, token):
                self.calls.append(operation)
                if operation == 'value':
                    raise ValueError('孚盟客户读取失败：无法连接孚盟 API')
                if operation == 'boom':
                    raise RuntimeError('secret internal traceback detail')
                return {'operation': operation}

        authority = FailingAuthority()
        with make_service_server(authority, port=0, operation_wait=0.2) as server:
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
            thread.start()
            try:
                # Curated business ValueErrors reach the desktop with their message,
                # so incidents show their real cause instead of one generic line.
                status, body = post(port, 'value')
                self.assertEqual(status, 400)
                self.assertFalse(body['ok'])
                self.assertEqual(body['code'], 'invalid')
                self.assertIn('孚盟客户读取失败', body['message'])
                # Unknown exceptions stay generic to the caller.
                status, body = post(port, 'boom')
                self.assertEqual(status, 400)
                self.assertFalse(body['ok'])
                self.assertNotIn('secret internal', body['message'])
                self.assertEqual(body['message'], '请求失败；请检查服务状态')
            finally:
                server.shutdown()
                thread.join(timeout=5)


if __name__ == '__main__':
    unittest.main()
