"""Server-private, company-wide contact-email index for duplicate detection.

Fumamx only serves CONTACT_MODULE rows for one parent customer at a time, so a
company-wide contact-email index cannot be fetched with a single request. This
module warms a disk-backed index in small background steps. The dedup check
reads only an in-memory snapshot: no request ever waits on a CRM call.

Scope: CRM customer/contact records only. No account, department, permission,
owner binding or salesperson allocation data is read, written or inferred here.
"""
import json
import logging
import os
import re
import threading
import time
from pathlib import Path

LOG = logging.getLogger(__name__)
EMAIL_RE = re.compile(r"[\w.%+\-]+@[\w.\-]+\.[A-Za-z]{2,}")
PUBLIC_MAIL = frozenset({'gmail.com', 'outlook.com', 'hotmail.com', 'yahoo.com',
                         'qq.com', '163.com', 'live.com'})

_INDEXES = {}
_INDEX_LOCK = threading.Lock()


def _usable(address):
    if not address or '@' not in address:
        return False
    return address.rsplit('@', 1)[1] not in PUBLIC_MAIL


class ContactEmailIndex:
    """Incrementally built {customer_key_id -> contact emails} snapshot.

    ``emails()`` is the only method used on the request path. ``refresh_step()``
    is driven by the existing overnight scheduler loop; it is rate-limited and
    always swallows CRM failures so a broken index can never break a request.
    """

    def __init__(self, path, client_factory, *, batch=60, min_interval=15.0,
                 ttl=6 * 3600, max_customers=20000, clock=time.monotonic):
        self.path = Path(path)
        self.client_factory = client_factory
        self.batch = batch
        self.min_interval = min_interval
        self.ttl = ttl
        self.max_customers = max_customers
        self.clock = clock
        self.lock = threading.RLock()
        self.customers = {}          # key_id -> {'emails': [...], 'ok': bool, 'ts': float}
        self.keys = []               # company-wide customer ids, refreshed once per ttl
        self.keys_ts = 0.0
        self.last_step = 0.0
        self.last_full = 0.0
        self.complete = False
        self._load()

    # -- persistence ----------------------------------------------------
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            return
        if data.get('version') != 1 or not isinstance(data.get('customers'), dict):
            return
        for key, row in data['customers'].items():
            if (isinstance(key, str) and isinstance(row, dict)
                    and isinstance(row.get('emails'), list)):
                self.customers[key] = {
                    'emails': [str(e) for e in row['emails']][:200],
                    'ok': bool(row.get('ok')),
                    'ts': float(row.get('ts') or 0),
                }
        stored_keys = data.get('keys')
        if isinstance(stored_keys, list):
            self.keys = [str(k) for k in stored_keys if isinstance(k, str)][:self.max_customers]
        self.keys_ts = float(data.get('keys_ts') or 0)
        self.last_full = float(data.get('last_full') or 0)
        self.complete = bool(data.get('complete'))

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {'version': 1, 'last_full': self.last_full, 'complete': self.complete,
                   'keys': self.keys, 'keys_ts': self.keys_ts, 'customers': self.customers}
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        os.replace(temporary, self.path)

    # -- read side: no network, no disk, no shared-state mutation -------
    def emails(self):
        """Return (frozenset_of_company_wide_contact_emails, complete_bool).

        ``complete`` is False until every known customer has been read without
        error. Callers must not treat an incomplete index as proof of no match.
        """
        with self.lock:
            found = {e for row in self.customers.values() for e in row['emails'] if _usable(e)}
            return frozenset(found), bool(self.complete)

    # -- background warm-up --------------------------------------------
    def refresh_step(self):
        """Advance the index by at most one small batch. Safe to call often."""
        with self.lock:
            now = self.clock()
            if now - self.last_step < self.min_interval:
                return False
            self.last_step = now
            expired = self.last_full + self.ttl < now
            if self.complete and not expired:
                return False
            if expired:
                self.customers.clear()
                self.keys.clear()
                self.keys_ts = 0.0
                self.complete = False
            try:
                client = self.client_factory()
                if not self.keys or now - self.keys_ts > self.ttl:
                    rows, message = client.list_customers()
                    if rows is None or not isinstance(rows, list) or message != 'ok':
                        return False
                    keys = [str(row.get('customer_key_id') or '').strip()
                            for row in rows[:self.max_customers] if isinstance(row, dict)]
                    self.keys = [key for key in keys if key]
                    self.keys_ts = now
                pending = [key for key in self.keys if key not in self.customers][:self.batch]
                for key in pending:
                    try:
                        contacts, status = client.list_customer_contacts(key)
                        if contacts is None or status != 'ok':
                            self.customers[key] = {'emails': [], 'ok': False, 'ts': now}
                            continue
                        found = []
                        for contact in contacts:
                            if not isinstance(contact, dict):
                                continue
                            for field in ('email', 'mobile', 'tel', 'whatsapp'):
                                for address in EMAIL_RE.findall(str(contact.get(field) or '').lower()):
                                    if _usable(address) and address not in found:
                                        found.append(address)
                        self.customers[key] = {'emails': found, 'ok': True, 'ts': now}
                    except Exception:
                        LOG.warning('Contact email index: customer read failed', exc_info=True)
                        self.customers[key] = {'emails': [], 'ok': False, 'ts': now}
                self.complete = (bool(self.keys)
                                 and all(key in self.customers for key in self.keys)
                                 and all(self.customers[key]['ok'] for key in self.keys))
                if self.complete:
                    self.last_full = now
                self._save()
                return True
            except Exception:
                LOG.warning('Contact email index: company-wide refresh failed', exc_info=True)
                return False


def shared_index(data_dir):
    """One index per data root, so every backend instance sees the same snapshot."""
    root = Path(data_dir)
    key = str(root.resolve()) if root.exists() else str(root)
    with _INDEX_LOCK:
        index = _INDEXES.get(key)
        if index is None:
            def factory():
                from utils.fumamx_client import FumamxClient
                from controlled import service_credentials
                return FumamxClient(service_credentials.settings())
            index = ContactEmailIndex(root / 'state' / 'contact_email_index.json', factory)
            _INDEXES[key] = index
        return index
