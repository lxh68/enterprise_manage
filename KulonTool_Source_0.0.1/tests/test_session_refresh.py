import unittest

from controlled.client import Client, RemoteError


class SessionRefreshTests(unittest.TestCase):
    def test_refresh_retains_login_and_updates_effective_user_without_credentials(self):
        calls = []
        def transport(operation, body, token):
            calls.append((operation, body, token))
            return {'user': {'username': 'synthetic', 'permissions': ['tab.email']}}
        client = Client('http://127.0.0.1', transport=transport)
        client.token, client.username = 'existing-session', 'synthetic'
        client.revisions['products'] = 'stale'
        user = client.refresh_access()
        self.assertEqual(calls, [('session.refresh', {}, 'existing-session')])
        self.assertEqual(client.token, 'existing-session')
        self.assertEqual(client.revisions, {})
        user['permissions'].clear()
        self.assertEqual(client.user['permissions'], ['tab.email'])

    def test_failed_or_foreign_identity_refresh_keeps_current_ui_identity(self):
        for result in ({}, {'user': {'username': 'other'}}):
            client = Client('http://127.0.0.1', transport=lambda *_: result)
            client.token, client.username = 'existing-session', 'synthetic'
            client.user = {'username': 'synthetic'}
            client.revisions['products'] = 'old'
            with self.assertRaises(RemoteError):
                client.refresh_access()
            self.assertEqual(client.user, {'username': 'synthetic'})
            self.assertEqual(client.revisions, {'products': 'old'})
