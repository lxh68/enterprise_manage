"""Ticket signing contract tests.

Temporarily stubs ``controlled.authority`` only while importing the signing
module, then restores the real module so the full test suite is not polluted.
Exercises the pure signing + TTL functions.
"""
import base64
import hashlib
import hmac
import json
import os
import sys
import types
import unittest

_SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

_original_authority = sys.modules.get('controlled.authority')
_stub = types.ModuleType('controlled.authority')


def _reject(code, message):
    raise RuntimeError('%s: %s' % (code, message))


_stub.reject = _reject
sys.modules['controlled.authority'] = _stub
try:
    from controlled.opportunity_ticket import _b64url, _load_ttl, sign_ticket  # noqa: E402
finally:
    if _original_authority is None:
        sys.modules.pop('controlled.authority', None)
    else:
        sys.modules['controlled.authority'] = _original_authority


def _decode(part):
    return json.loads(base64.urlsafe_b64decode(part + '=' * (-len(part) % 4)).decode('utf-8'))


class TicketSigningTests(unittest.TestCase):
    SECRET = b'x' * 48

    def test_three_segments_and_header(self):
        ticket = sign_ticket({'username': 'EAD1', 'display_name': '夏祥和', 'region': ''},
                             self.SECRET, now=1700000000)
        header, payload, signature = ticket.split('.')
        self.assertEqual(_decode(header), {'alg': 'HS256', 'typ': 'JWT'})
        self.assertEqual(ticket.split('.')[1], payload)
        self.assertTrue(signature)

    def test_sub_is_lowercased(self):
        ticket = sign_ticket({'username': 'EAD1', 'display_name': '夏祥和', 'region': ''},
                             self.SECRET, now=1700000000)
        self.assertEqual(_decode(ticket.split('.')[1])['sub'], 'ead1')

    def test_payload_fields(self):
        ticket = sign_ticket({'username': 'brown', 'display_name': 'Brown', 'region': '亚洲区'},
                             self.SECRET, now=1700000000, ttl=300)
        payload = _decode(ticket.split('.')[1])
        self.assertEqual(payload['iss'], 'kulontool')
        self.assertEqual(payload['aud'], 'opportunity')
        self.assertEqual(payload['name'], 'Brown')
        self.assertEqual(payload['region'], '亚洲区')
        self.assertEqual(payload['exp'], payload['iat'] + 300)
        self.assertTrue(payload['jti'])

    def test_verifies_with_same_secret(self):
        ticket = sign_ticket({'username': 'brown'}, self.SECRET, now=1700000000)
        header, payload, signature = ticket.split('.')
        expected = _b64url(hmac.new(self.SECRET, (header + '.' + payload).encode('ascii'),
                                    hashlib.sha256).digest())
        self.assertEqual(signature, expected)

    def test_rejects_wrong_secret(self):
        ticket = sign_ticket({'username': 'brown'}, self.SECRET, now=1700000000)
        header, payload, signature = ticket.split('.')
        wrong = _b64url(hmac.new(b'z' * 48, (header + '.' + payload).encode('ascii'),
                                 hashlib.sha256).digest())
        self.assertNotEqual(signature, wrong)

    def test_ttl_controls_expiry(self):
        ticket = sign_ticket({'username': 'brown'}, self.SECRET, now=1700000000, ttl=31536000)
        payload = _decode(ticket.split('.')[1])
        self.assertEqual(payload['exp'] - payload['iat'], 31536000)


class TtlLoadTests(unittest.TestCase):
    def test_default_is_300(self):
        os.environ.pop('KULON_TICKET_TTL', None)
        self.assertEqual(_load_ttl(), 300)

    def test_configured_value(self):
        os.environ['KULON_TICKET_TTL'] = '86400'
        self.assertEqual(_load_ttl(), 86400)

    def test_invalid_falls_back(self):
        os.environ['KULON_TICKET_TTL'] = 'abc'
        self.assertEqual(_load_ttl(), 300)


if __name__ == '__main__':
    unittest.main()
