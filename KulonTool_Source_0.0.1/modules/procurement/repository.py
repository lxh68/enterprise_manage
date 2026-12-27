"""Module-owned connection to the service's business SQLite database."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from threading import Lock

from .migrations import MIGRATIONS
from .models import SUPPLIER_FIELDS


class SupplierConflict(ValueError):
    """The supplier changed since the caller last read it."""


def _timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class BusinessRepository:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / 'kulon_business.sqlite3'
        self._migration_lock = Lock()
        self._schema_version = None

    @contextmanager
    def connect(self, *, write=False, read_only=False):
        if read_only and write:
            raise ValueError('A read-only transaction cannot request a write lock')
        location = self.path.resolve().as_uri() + '?mode=ro' if read_only else self.path
        connection = sqlite3.connect(location, timeout=10, uri=read_only)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute('PRAGMA foreign_keys=ON')
            connection.execute('PRAGMA busy_timeout=5000')
            if write:
                connection.execute('BEGIN IMMEDIATE')
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def schema_version(self):
        with self._migration_lock:
            if self._schema_version is None:
                with self.connect(write=True) as db:
                    db.execute('CREATE TABLE IF NOT EXISTS procurement_schema_migrations '
                               '(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)')
                    applied = {row[0] for row in db.execute('SELECT version FROM procurement_schema_migrations')}
                    if applied - MIGRATIONS.keys() - {0}:
                        raise RuntimeError('Procurement database schema is newer than this service')
                    for version, statements in sorted(MIGRATIONS.items()):
                        if version in applied:
                            continue
                        for statement in statements:
                            db.execute(statement)
                        db.execute('INSERT INTO procurement_schema_migrations (version, applied_at) VALUES (?, ?)',
                                   (version, _timestamp()))
                self._schema_version = max(MIGRATIONS, default=0)
            return self._schema_version

    def list_suppliers(self, query, offset, limit):
        self.schema_version()
        where = ''
        params = ()
        if query:
            matches = ' OR '.join(f'instr(lower({column}), lower(?)) > 0' for column in SUPPLIER_FIELDS)
            where = ' WHERE ' + matches
            params = (query,) * len(SUPPLIER_FIELDS)
        with self.connect() as db:
            db.execute('BEGIN')
            total = db.execute('SELECT COUNT(*) FROM procurement_suppliers' + where, params).fetchone()[0]
            rows = db.execute(
                'SELECT * FROM procurement_suppliers' + where + ' ORDER BY name COLLATE NOCASE, id LIMIT ? OFFSET ?',
                (*params, limit, offset),
            )
            return {'items': [dict(row) for row in rows], 'total': total}

    def save_supplier(self, supplier_id, fields, username, version):
        self.schema_version()
        values = tuple(fields[key] for key in SUPPLIER_FIELDS)
        now = _timestamp()
        with self.connect(write=True) as db:
            current = db.execute('SELECT * FROM procurement_suppliers WHERE id = ?', (supplier_id,)).fetchone()
            if version == 0 and current is None:
                db.execute(
                    'INSERT INTO procurement_suppliers (id, name, tax_id, address, contact, phone, '
                    'created_at, created_by, updated_at, updated_by, version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)',
                    (supplier_id, *values, now, username, now, username),
                )
            elif (current is not None and current['version'] == version + 1 and current['updated_by'] == username
                  and all(current[key] == value for key, value in fields.items())):
                return dict(current)
            elif current is None or version == 0 or current['version'] != version:
                raise SupplierConflict('供应商记录已变更，请刷新后重试')
            else:
                db.execute(
                    'UPDATE procurement_suppliers SET name = ?, tax_id = ?, address = ?, contact = ?, phone = ?, '
                    'updated_at = ?, updated_by = ?, version = version + 1 WHERE id = ?',
                    (*values, now, username, supplier_id),
                )
            return dict(db.execute('SELECT * FROM procurement_suppliers WHERE id = ?', (supplier_id,)).fetchone())

    def list_quotes(self, product_code):
        self.schema_version()
        with self.connect() as db:
            return {'items': [dict(row) for row in db.execute('''
                SELECT q.supplier_id, s.name AS supplier, q.available, q.unit_price_minor / 100.0 AS unit_price,
                       q.currency, q.arrival_date, q.updated_at
                FROM procurement_supplier_quotes q JOIN procurement_suppliers s ON s.id = q.supplier_id
                WHERE q.product_code = ? ORDER BY s.name COLLATE NOCASE, q.supplier_id
            ''', (product_code,))]}

    def save_quote(self, code, supplier_id, available, price, currency, arrival, username):
        self.schema_version()
        with self.connect(write=True) as db:
            if not db.execute('SELECT 1 FROM procurement_suppliers WHERE id = ?', (supplier_id,)).fetchone():
                raise ValueError('供应商不存在，请重新选择')
            db.execute('''
                INSERT INTO procurement_supplier_quotes
                    (product_code, supplier_id, available, unit_price_minor, currency, arrival_date, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(product_code, supplier_id) DO UPDATE SET available = excluded.available,
                    unit_price_minor = excluded.unit_price_minor, currency = excluded.currency,
                    arrival_date = excluded.arrival_date, updated_by = excluded.updated_by, updated_at = excluded.updated_at
            ''', (code, supplier_id, available, price, currency, arrival, username, _timestamp()))
        return {'saved': True}
