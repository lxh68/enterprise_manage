"""Logistics migrations and storage on the shared business SQLite connection."""
from datetime import datetime, timezone
import json
from threading import Lock
from uuid import uuid4

from modules.procurement.repository import BusinessRepository


MIGRATIONS = {
    1: (
        """CREATE TABLE logistics_channels (
            id TEXT PRIMARY KEY, details TEXT NOT NULL, enabled INTEGER NOT NULL,
            revision INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            updated_by TEXT NOT NULL)""",
        """CREATE TABLE logistics_inquiries (
            id TEXT PRIMARY KEY, number TEXT UNIQUE NOT NULL, round INTEGER NOT NULL CHECK(round IN (1, 2)),
            owner TEXT NOT NULL, owner_id TEXT NOT NULL, status TEXT NOT NULL, requirement TEXT NOT NULL,
            revision INTEGER NOT NULL, demand_id TEXT UNIQUE REFERENCES logistics_dispatch_demands(id),
            baseline_version TEXT REFERENCES logistics_quote_versions(id),
            selected_quote TEXT REFERENCES logistics_quotations(id), created_at TEXT NOT NULL,
            submitted_at TEXT NOT NULL DEFAULT '')""",
        'CREATE INDEX logistics_inquiry_owner ON logistics_inquiries(owner_id, status, submitted_at)',
        """CREATE TABLE logistics_dispatch_demands (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, owner_id TEXT NOT NULL,
            baseline_inquiry TEXT, baseline_version TEXT, requirement TEXT NOT NULL,
            confirmed INTEGER NOT NULL, active INTEGER NOT NULL, revision INTEGER NOT NULL,
            updated_at TEXT NOT NULL)""",
        """CREATE TABLE logistics_dispatch_orders (
            demand_id TEXT NOT NULL REFERENCES logistics_dispatch_demands(id), order_id TEXT NOT NULL,
            order_number TEXT NOT NULL, customer_id TEXT NOT NULL, ready INTEGER NOT NULL, active INTEGER NOT NULL,
            PRIMARY KEY(demand_id, order_id))""",
        'CREATE UNIQUE INDEX logistics_active_order ON logistics_dispatch_orders(order_id) WHERE active = 1',
        """CREATE TABLE logistics_inquiry_orders (
            inquiry_id TEXT NOT NULL REFERENCES logistics_inquiries(id), order_id TEXT NOT NULL,
            PRIMARY KEY(inquiry_id, order_id))""",
        """CREATE TABLE logistics_quotations (
            id TEXT PRIMARY KEY, inquiry_id TEXT NOT NULL REFERENCES logistics_inquiries(id),
            supersedes TEXT UNIQUE REFERENCES logistics_quotations(id), channel TEXT NOT NULL,
            terms TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL)""",
        'CREATE INDEX logistics_quotes_inquiry ON logistics_quotations(inquiry_id)',
        """CREATE TABLE logistics_quote_versions (
            id TEXT PRIMARY KEY, inquiry_id TEXT NOT NULL REFERENCES logistics_inquiries(id),
            version INTEGER NOT NULL, quote_id TEXT NOT NULL REFERENCES logistics_quotations(id),
            solution TEXT NOT NULL, calculation TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL,
            UNIQUE(inquiry_id, version))""",
        """CREATE TABLE logistics_customer_confirmations (
            id TEXT PRIMARY KEY, version_id TEXT NOT NULL REFERENCES logistics_quote_versions(id),
            outcome TEXT NOT NULL, note TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL,
            request_id TEXT, UNIQUE(version_id, request_id))""",
        """CREATE UNIQUE INDEX logistics_accepted_version ON logistics_customer_confirmations(version_id)
            WHERE outcome = 'accepted'""",
        'CREATE INDEX logistics_confirmation_version ON logistics_customer_confirmations(version_id)',
        """CREATE TABLE logistics_attachments (
            id TEXT PRIMARY KEY, inquiry_id TEXT NOT NULL REFERENCES logistics_inquiries(id),
            kind TEXT NOT NULL, target_id TEXT NOT NULL, filename TEXT NOT NULL, mime TEXT NOT NULL,
            content BLOB NOT NULL, active INTEGER NOT NULL DEFAULT 1, actor TEXT NOT NULL, created_at TEXT NOT NULL)""",
        'CREATE INDEX logistics_attachment_target ON logistics_attachments(inquiry_id, kind, target_id)',
        """CREATE TABLE logistics_inquiry_logs (
            id INTEGER PRIMARY KEY, inquiry_id TEXT NOT NULL REFERENCES logistics_inquiries(id),
            action TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL,
            internal INTEGER NOT NULL DEFAULT 0, reference TEXT NOT NULL DEFAULT '')""",
        'CREATE INDEX logistics_logs_inquiry ON logistics_inquiry_logs(inquiry_id, id)',
    ),
    3: (
        """CREATE TABLE logistics_shipments (
            order_no TEXT PRIMARY KEY REFERENCES procurement_sales_sources(order_no),
            method TEXT NOT NULL, origin TEXT NOT NULL, location TEXT NOT NULL, carrier TEXT NOT NULL,
            version_id TEXT REFERENCES logistics_quote_versions(id), stage TEXT NOT NULL,
            revision INTEGER NOT NULL, actor TEXT NOT NULL, planned_at TEXT NOT NULL,
            handed_at TEXT NOT NULL DEFAULT '', handed_by TEXT NOT NULL DEFAULT '',
            contact TEXT NOT NULL DEFAULT '', items TEXT NOT NULL DEFAULT '[]')""",
        """CREATE TABLE logistics_waybills (
            id TEXT PRIMARY KEY, order_no TEXT NOT NULL REFERENCES logistics_shipments(order_no),
            number TEXT NOT NULL COLLATE NOCASE, status TEXT NOT NULL, revision INTEGER NOT NULL,
            UNIQUE(order_no, number))""",
        """CREATE TABLE logistics_waybill_events (
            id INTEGER PRIMARY KEY, waybill_id TEXT NOT NULL REFERENCES logistics_waybills(id),
            status TEXT NOT NULL, note TEXT NOT NULL, recipient TEXT NOT NULL,
            actor TEXT NOT NULL, created_at TEXT NOT NULL)""",
        'CREATE INDEX logistics_waybill_history ON logistics_waybill_events(waybill_id, id)',
    ),
    4: (
        "ALTER TABLE logistics_shipments ADD COLUMN cargo_note TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE logistics_shipments ADD COLUMN expected_at TEXT NOT NULL DEFAULT ''",
        """CREATE TABLE logistics_shipment_files (
            id TEXT PRIMARY KEY, order_no TEXT NOT NULL REFERENCES logistics_shipments(order_no),
            kind TEXT NOT NULL CHECK(kind IN ('photo','document')), filename TEXT NOT NULL,
            mime TEXT NOT NULL, content BLOB NOT NULL)""",
        "CREATE INDEX logistics_shipment_file_order ON logistics_shipment_files(order_no)",
    ),
    7: (
        """CREATE TABLE logistics_cargo_confirmations (
            id TEXT PRIMARY KEY, order_no TEXT NOT NULL REFERENCES procurement_sales_sources(order_no),
            origin TEXT NOT NULL, location TEXT NOT NULL, items TEXT NOT NULL,
            confirmed_at TEXT NOT NULL, confirmed_by TEXT NOT NULL,
            salesperson TEXT NOT NULL, message_key TEXT NOT NULL UNIQUE, text TEXT NOT NULL,
            status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', attempt REAL NOT NULL DEFAULT 0,
            message_id TEXT NOT NULL DEFAULT '')""",
        "CREATE INDEX logistics_cargo_order ON logistics_cargo_confirmations(order_no)",
    ),
    6: (
        "ALTER TABLE logistics_shipments ADD COLUMN freight_inquiry TEXT REFERENCES logistics_inquiries(id)",
    ),
    5: (
        "ALTER TABLE logistics_shipments ADD COLUMN legacy_method TEXT",
        """UPDATE logistics_shipments SET legacy_method=method, method=CASE method
               WHEN 'forwarder' THEN 'company_arranged'
               WHEN 'customer_pickup' THEN 'customer_pickup'
               ELSE 'pending' END""",
    ),
    2: (
        """CREATE TABLE logistics_feedback_notifications (
            version_id TEXT PRIMARY KEY REFERENCES logistics_quote_versions(id), owner_id TEXT NOT NULL,
            text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', error TEXT NOT NULL DEFAULT '',
            message_id TEXT NOT NULL DEFAULT '', attempt REAL NOT NULL DEFAULT 0)""",
    ),
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def identifier():
    return uuid4().hex


def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def audit(db, inquiry, action, actor, *, internal=False, reference=''):
    db.execute('''INSERT INTO logistics_inquiry_logs
        (inquiry_id, action, actor, created_at, internal, reference) VALUES (?, ?, ?, ?, ?, ?)''',
        (inquiry, action, actor, now(), internal, reference))


class LogisticsRepository(BusinessRepository):
    def __init__(self, data_dir):
        super().__init__(data_dir)
        self._logistics_lock = Lock()
        self._logistics_version = None

    def migrate(self):
        with self._logistics_lock:
            if self._logistics_version is not None:
                return self._logistics_version
            with self.connect(write=True) as db:
                db.execute('''CREATE TABLE IF NOT EXISTS logistics_schema_migrations
                    (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)''')
                applied = {row[0] for row in db.execute('SELECT version FROM logistics_schema_migrations')}
                if applied - MIGRATIONS.keys():
                    raise RuntimeError('Logistics database schema is newer than this service')
                for version, statements in sorted(MIGRATIONS.items()):
                    if version not in applied:
                        for statement in statements:
                            db.execute(statement)
                        db.execute('INSERT INTO logistics_schema_migrations VALUES (?, ?)', (version, now()))
            self._logistics_version = max(MIGRATIONS)
            return self._logistics_version
