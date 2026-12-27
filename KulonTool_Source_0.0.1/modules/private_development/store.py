"""Per-account research and append-only marketing events; never removes CRM customers."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import uuid
from contextlib import contextmanager

from .due_diligence import host


def signature(customer):
    facts = {k: v for k, v in customer.items() if k not in ('eligibility', 'marketing_value', 'marketing_label')}
    return hashlib.sha256(json.dumps(facts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def research_inputs(customer):
    labels = customer.get('labels', {})
    email = customer.get('mailAddress', '')
    return {
        'name': customer.get('custName', '').strip().casefold(),
        'country': (labels.get('countryId') or customer.get('countryId', '')).strip().casefold(),
        'industry': (labels.get('industry') or customer.get('industry', '')).strip().casefold(),
        'products': customer.get('productRange', '').strip().casefold(),
        'website': host(customer.get('web', '')) or customer.get('web', '').strip().casefold(),
        'email_domain': email.rpartition('@')[2].strip().casefold() if '@' in email else '',
    }


def research_matches(previous, customer, analysis):
    current = research_inputs(customer)
    identity = analysis.get('due_diligence', {}).get('identity', {})
    # A newly supplied CRM URL can corroborate a site already verified in this analysis.
    if (not previous['website'] and identity.get('status') == 'consistent_clues'
            and current['website'] == identity.get('website_host')):
        current['website'] = ''
    return previous == current


class ResearchStore:
    def __init__(self, root, username):
        identity = hashlib.sha256(username.casefold().encode()).hexdigest()
        self.path = Path(root)/'private_development'/identity/'research.sqlite3'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS preferences (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS research (customer_id TEXT PRIMARY KEY, owner_id TEXT, signature TEXT, payload TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, customer_id TEXT, owner_id TEXT, created_at TEXT, status TEXT, payload TEXT, remote_id TEXT)')
            if 'customer_sync' not in {r[1] for r in db.execute('PRAGMA table_info(events)')}:
                db.execute("ALTER TABLE events ADD COLUMN customer_sync TEXT NOT NULL DEFAULT 'pending_configuration'")

    @contextmanager
    def connect(self):
        database = sqlite3.connect(self.path, timeout=10)
        try:
            with database:
                yield database
        finally:
            database.close()

    def save_analysis(self, customer, result):
        payload = dict(result, _research_inputs=research_inputs(customer))
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO research VALUES (?,?,?,?)',
                       (customer['id'], customer['ownerCtId'], signature(customer), json.dumps(payload, ensure_ascii=False)))

    def filter_preferences(self, value=None):
        from modules.private_development.filters import validate_filters
        if value is not None:
            value = validate_filters(value)
            with self.connect() as db:
                db.execute('INSERT OR REPLACE INTO preferences VALUES (1,?)', (json.dumps(value, ensure_ascii=False),))
            return value
        with self.connect() as db:
            row = db.execute('SELECT payload FROM preferences WHERE id=1').fetchone()
        return validate_filters(json.loads(row[0]) if row else None)

    def analysis(self, customer):
        with self.connect() as db:
            row = db.execute('SELECT signature, payload FROM research WHERE customer_id=? AND owner_id=?',
                             (customer['id'], customer['ownerCtId'])).fetchone()
        if row is None:
            return None
        result = json.loads(row[1])
        inputs = result.pop('_research_inputs', None)
        matches = research_matches(inputs, customer, result) if inputs is not None else row[0] == signature(customer)
        return result if matches else None

    def create_event(self, customer, draft, confirmation):
        identity = uuid.uuid4().hex
        payload = {'draft': draft, 'confirmation': confirmation, 'sent': False,
                   'type': 'marketing_draft_generated'}
        with self.connect() as db:
            db.execute('INSERT INTO events (id,customer_id,owner_id,created_at,status,payload,remote_id) VALUES (?,?,?,?,?,?,?)', (identity, customer['id'], customer['ownerCtId'],
                datetime.now(timezone.utc).isoformat(), 'pending_configuration', json.dumps(payload, ensure_ascii=False), ''))
        return identity

    def events(self, customer):
        with self.connect() as db:
            rows = db.execute('SELECT id,created_at,status,remote_id,customer_sync FROM events WHERE customer_id=? AND owner_id=? ORDER BY created_at DESC LIMIT 30',
                              (customer['id'], customer['ownerCtId'])).fetchall()
        return [{'id': r[0], 'created_at': r[1], 'status': r[2], 'remote_id': r[3], 'customer_sync': r[4],
                 'marketing_status': 'draft_generated', 'sent': False} for r in rows]

    def event(self, customer, identity):
        with self.connect() as db:
            row = db.execute('SELECT payload,status,customer_sync FROM events WHERE id=? AND customer_id=? AND owner_id=?',
                             (identity, customer['id'], customer['ownerCtId'])).fetchone()
        if not row:
            raise ValueError('营销记录不存在或已不属于当前账号')
        return dict(json.loads(row[0]), status=row[1], customer_sync=row[2])

    def customer_status_sync(self, identity, status):
        with self.connect() as db:
            db.execute('UPDATE events SET customer_sync=? WHERE id=?', (status, identity))

    def event_status(self, identity, status, remote_id=''):
        with self.connect() as db:
            db.execute('UPDATE events SET status=?,remote_id=? WHERE id=?', (status, remote_id, identity))
