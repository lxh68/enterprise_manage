"""Signed single-use ticket for the embedded opportunity system.

The ticket is a JWT-compatible HMAC-SHA256 token. It carries only identity
(username / display name / region); role and team are resolved by the
opportunity system itself, never by KulonTool. No credentials ever leave here.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from controlled.authority import reject


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def _load_secret():
    """Shared signing secret. Environment variable first, optional file fallback."""
    secret = os.environ.get('KULON_TICKET_SECRET', '')
    if not secret:
        path = os.environ.get('KULON_TICKET_SECRET_FILE', '')
        if path:
            try:
                with open(path, 'rb') as handle:
                    secret = handle.read().decode('utf-8').strip()
            except OSError:
                secret = ''
    return secret.encode('utf-8')


def _load_ttl():
    """Ticket lifetime in seconds. Environment-tunable for joint testing."""
    raw = os.environ.get('KULON_TICKET_TTL', '300')
    try:
        ttl = int(raw)
    except (TypeError, ValueError):
        ttl = 300
    return ttl if ttl > 0 else 300


def sign_ticket(account, secret, now=None, ttl=300):
    """Build a JWT-compatible HS256 ticket for one KulonTool account."""
    now = int(now if now is not None else time.time())
    header = {'alg': 'HS256', 'typ': 'JWT'}
    payload = {
        'iss': 'kulontool',
        'aud': 'opportunity',
        'sub': str(account.get('username') or '').casefold(),
        'name': str(account.get('display_name') or ''),
        'region': str(account.get('region') or ''),
        'iat': now,
        'exp': now + ttl,
        'jti': secrets.token_urlsafe(24),
    }
    encoder = lambda obj: json.dumps(obj, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    signing = _b64url(encoder(header)) + '.' + _b64url(encoder(payload))
    signature = hmac.new(secret, signing.encode('ascii'), hashlib.sha256).digest()
    return signing + '.' + _b64url(signature)


class OpportunityBackend:
    """Server-side opportunity ticket issuance; identity comes from the login token."""

    def __init__(self, authority):
        self.authority = authority

    def handle(self, operation, body, token):
        if operation != 'opportunity.ticket':
            reject('invalid', '不支持的商机操作')
        if body:
            reject('invalid', '换票不接受任何参数')
        secret = _load_secret()
        if len(secret) < 32:
            reject('configuration', '票据共享密钥未配置，请联系维护人员')
        account = self.authority._account(token)
        if account.get('must_change_password'):
            reject('password_change_required', '请先修改密码后使用商机系统')
        return {'ticket': sign_ticket(account, secret, ttl=_load_ttl())}
