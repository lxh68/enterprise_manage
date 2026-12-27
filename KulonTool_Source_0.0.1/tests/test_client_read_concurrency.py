"""Slow independent reads must not freeze every desktop tab or leak across logins."""
import threading
import unittest

from controlled.client import Client, RemoteError


class ClientReadConcurrencyTests(unittest.TestCase):
    def test_slow_catalog_read_does_not_block_notification_read(self):
        entered, release = threading.Event(), threading.Event()

        def transport(operation, body, token):
            if operation == 'catalog.menu':
                entered.set()
                self.assertTrue(release.wait(2))
            return {'operation': operation, 'token': token}

        client = Client('http://127.0.0.1', transport=transport)
        client.token = 'session-a'
        result = []
        worker = threading.Thread(target=lambda: result.append(client.call('catalog.menu')))
        worker.start()
        self.assertTrue(entered.wait(1))
        try:
            self.assertEqual(client.call('bug.notifications')['operation'], 'bug.notifications')
        finally:
            release.set()
            worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result[0]['token'], 'session-a')

    def test_read_result_is_rejected_after_session_switch(self):
        entered, release = threading.Event(), threading.Event()

        def transport(operation, body, token):
            entered.set()
            self.assertTrue(release.wait(2))
            return {'token': token}

        client = Client('http://127.0.0.1', transport=transport)
        client.token = 'session-a'
        errors = []

        def read():
            try:
                client.call('email.bootstrap')
            except RemoteError as error:
                errors.append(error.code)

        worker = threading.Thread(target=read)
        worker.start()
        self.assertTrue(entered.wait(1))
        with client.lock:
            client.token = 'session-b'
        release.set()
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, ['unauthorized'])


if __name__ == '__main__':
    unittest.main()
