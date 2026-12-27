# -*- coding: utf-8 -*-
"""Unified work data collection, historical backfill, and analytics query engine.

Server-only module. Never imported by the desktop client package.
Database path defaults to `<DATA_DIR>/work_analytics.sqlite3`
(`/var/lib/kulontool-isolated/data/work_analytics.sqlite3` in isolated deployment).
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import threading
import uuid
from typing import Any, Iterable, Mapping

from core import auth
from core.document_access import document_number, number_key
from core.permissions import CIPL_GENERATE, EMAIL_EXPORT, TAB_EMAIL, PermissionChecker
from controlled.policy import source_revision
from utils import json_storage as storage
from utils.customer_identity import fuma_customer_id

SHANGHAI_TZ = timezone(timedelta(hours=8))
EMAIL_COMPLETION_SOURCE = 'email_client_completion'
EMAIL_COMPLETION_SQL = f"source_ref = '{EMAIL_COMPLETION_SOURCE}'"
FORMAL_EVENT_SQL = f"(module <> 'email' OR {EMAIL_COMPLETION_SQL})"

VALID_MODULES = ('quotation', 'pi', 'cipl', 'acquisition', 'private_dev', 'email')
MODULE_ALIASES = {
    'quotation': 'quotation',
    'quotations': 'quotation',
    'quote': 'quotation',
    'pi': 'pi',
    'order': 'pi',
    'orders': 'pi',
    'cipl': 'cipl',
    'ci_pl': 'cipl',
    'ci&pl': 'cipl',
    'acquisition': 'acquisition',
    'marketing': 'acquisition',
    'new_customer': 'acquisition',
    'private_dev': 'private_dev',
    'private_development': 'private_dev',
    'private': 'private_dev',
    'email': 'email',
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS work_events (
    event_id TEXT PRIMARY KEY,
    module TEXT NOT NULL,
    action TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    employee_name TEXT NOT NULL DEFAULT '',
    operator_id TEXT NOT NULL DEFAULT '',
    department_id TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '',
    record_id TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL DEFAULT 'realtime',
    source_ref TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL DEFAULT '',
    event_date TEXT NOT NULL DEFAULT 'unknown',
    recorded_at TEXT NOT NULL,
    is_backfill INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_work_events_emp_date ON work_events(employee_id, event_date);
CREATE INDEX IF NOT EXISTS idx_work_events_mod_date ON work_events(module, event_date);
CREATE INDEX IF NOT EXISTS idx_work_events_record ON work_events(record_id);

CREATE TABLE IF NOT EXISTS document_records (
    record_id TEXT PRIMARY KEY,
    doc_type TEXT NOT NULL,
    doc_no TEXT NOT NULL,
    doc_id TEXT NOT NULL DEFAULT '',
    employee_id TEXT NOT NULL,
    employee_name TEXT NOT NULL DEFAULT '',
    operator_name TEXT NOT NULL DEFAULT '',
    customer_id TEXT NOT NULL DEFAULT '',
    bill_code TEXT NOT NULL DEFAULT '',
    customer_name TEXT NOT NULL DEFAULT '',
    customer_country TEXT NOT NULL DEFAULT '',
    currency TEXT NOT NULL DEFAULT '',
    total_amount REAL,
    models_json TEXT NOT NULL DEFAULT '[]',
    model_count INTEGER NOT NULL DEFAULT 0,
    item_count INTEGER NOT NULL DEFAULT 0,
    total_qty REAL,
    status TEXT NOT NULL DEFAULT '',
    related_quote_no TEXT NOT NULL DEFAULT '',
    related_quotation_id TEXT NOT NULL DEFAULT '',
    source_pi_ids_json TEXT NOT NULL DEFAULT '[]',
    source_invoice_nos_json TEXT NOT NULL DEFAULT '[]',
    revision_hash TEXT NOT NULL DEFAULT '',
    version_count INTEGER NOT NULL DEFAULT 1,
    doc_date TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    record_date TEXT NOT NULL DEFAULT 'unknown',
    source_type TEXT NOT NULL DEFAULT 'realtime',
    source_ref TEXT NOT NULL DEFAULT '',
    is_backfill INTEGER NOT NULL DEFAULT 0,
    extra_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_doc_records_emp_type_date ON document_records(employee_id, doc_type, record_date);
CREATE INDEX IF NOT EXISTS idx_doc_records_doc_no ON document_records(doc_type, doc_no);

CREATE TABLE IF NOT EXISTS acquisition_records (
    record_id TEXT PRIMARY KEY,
    lead_id TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    employee_name TEXT NOT NULL DEFAULT '',
    domain TEXT NOT NULL DEFAULT '',
    company_name TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    profile_id TEXT NOT NULL DEFAULT '',
    profile_name TEXT NOT NULL DEFAULT '',
    task_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    grade TEXT NOT NULL DEFAULT '',
    completeness INTEGER,
    analyzed INTEGER NOT NULL DEFAULT 0,
    reviewed INTEGER NOT NULL DEFAULT 0,
    verification_allowed INTEGER,
    draft_generated INTEGER NOT NULL DEFAULT 0,
    template_id TEXT NOT NULL DEFAULT '',
    analysis_model TEXT NOT NULL DEFAULT '',
    is_deleted INTEGER NOT NULL DEFAULT 0,
    discovered_at TEXT NOT NULL DEFAULT '',
    analyzed_at TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT NOT NULL DEFAULT '',
    drafted_at TEXT NOT NULL DEFAULT '',
    deleted_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    record_date TEXT NOT NULL DEFAULT 'unknown',
    source_type TEXT NOT NULL DEFAULT 'realtime',
    source_ref TEXT NOT NULL DEFAULT '',
    is_backfill INTEGER NOT NULL DEFAULT 0,
    extra_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_acq_records_emp_date ON acquisition_records(employee_id, record_date);

CREATE TABLE IF NOT EXISTS private_dev_records (
    record_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    owner_id TEXT NOT NULL DEFAULT '',
    employee_id TEXT NOT NULL,
    employee_name TEXT NOT NULL DEFAULT '',
    company_name TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    analyzed INTEGER NOT NULL DEFAULT 0,
    manual_confirmed INTEGER NOT NULL DEFAULT 0,
    status_confirmed INTEGER NOT NULL DEFAULT 0,
    website_confirmed INTEGER NOT NULL DEFAULT 0,
    draft_count INTEGER NOT NULL DEFAULT 0,
    followup_count INTEGER NOT NULL DEFAULT 0,
    synced_followup_count INTEGER NOT NULL DEFAULT 0,
    last_followup_status TEXT NOT NULL DEFAULT '',
    last_customer_sync TEXT NOT NULL DEFAULT '',
    template_id TEXT NOT NULL DEFAULT '',
    analyzed_at TEXT NOT NULL DEFAULT '',
    last_confirmed_at TEXT NOT NULL DEFAULT '',
    last_drafted_at TEXT NOT NULL DEFAULT '',
    last_synced_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    record_date TEXT NOT NULL DEFAULT 'unknown',
    source_type TEXT NOT NULL DEFAULT 'realtime',
    source_ref TEXT NOT NULL DEFAULT '',
    is_backfill INTEGER NOT NULL DEFAULT 0,
    extra_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_priv_records_emp_date ON private_dev_records(employee_id, record_date);

CREATE TABLE IF NOT EXISTS email_records (
    record_id TEXT PRIMARY KEY,
    work_signature TEXT UNIQUE NOT NULL,
    employee_id TEXT NOT NULL,
    employee_name TEXT NOT NULL DEFAULT '',
    salesperson_id TEXT NOT NULL DEFAULT '',
    salesperson_key TEXT NOT NULL DEFAULT '',
    template_id TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    customer_company TEXT NOT NULL DEFAULT '',
    customer_contact TEXT NOT NULL DEFAULT '',
    customer_market TEXT NOT NULL DEFAULT '',
    models_json TEXT NOT NULL DEFAULT '[]',
    model_count INTEGER NOT NULL DEFAULT 0,
    html_copy_count INTEGER NOT NULL DEFAULT 0,
    eml_export_count INTEGER NOT NULL DEFAULT 0,
    png_export_count INTEGER NOT NULL DEFAULT 0,
    total_output_count INTEGER NOT NULL DEFAULT 0,
    first_output_format TEXT NOT NULL DEFAULT '',
    last_output_format TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    record_date TEXT NOT NULL DEFAULT 'unknown',
    source_type TEXT NOT NULL DEFAULT 'realtime',
    source_ref TEXT NOT NULL DEFAULT '',
    is_backfill INTEGER NOT NULL DEFAULT 0,
    extra_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_email_records_emp_date ON email_records(employee_id, record_date);

CREATE TABLE IF NOT EXISTS employee_daily_stats (
    stat_date TEXT NOT NULL,
    employee_id TEXT NOT NULL,
    employee_name TEXT NOT NULL DEFAULT '',
    department_id TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '',
    quotation_record_count INTEGER NOT NULL DEFAULT 0,
    quotation_create_events INTEGER NOT NULL DEFAULT 0,
    quotation_update_events INTEGER NOT NULL DEFAULT 0,
    quotation_total_amount REAL NOT NULL DEFAULT 0.0,
    quotation_customer_count INTEGER NOT NULL DEFAULT 0,
    quotation_model_count INTEGER NOT NULL DEFAULT 0,
    pi_record_count INTEGER NOT NULL DEFAULT 0,
    pi_create_events INTEGER NOT NULL DEFAULT 0,
    pi_update_events INTEGER NOT NULL DEFAULT 0,
    pi_from_quote_count INTEGER NOT NULL DEFAULT 0,
    pi_total_amount REAL NOT NULL DEFAULT 0.0,
    cipl_record_count INTEGER NOT NULL DEFAULT 0,
    cipl_generate_events INTEGER NOT NULL DEFAULT 0,
    cipl_source_pi_count INTEGER NOT NULL DEFAULT 0,
    acq_discovered_count INTEGER NOT NULL DEFAULT 0,
    acq_analyzed_count INTEGER NOT NULL DEFAULT 0,
    acq_reviewed_count INTEGER NOT NULL DEFAULT 0,
    acq_draft_count INTEGER NOT NULL DEFAULT 0,
    acq_event_count INTEGER NOT NULL DEFAULT 0,
    priv_analyzed_count INTEGER NOT NULL DEFAULT 0,
    priv_confirmed_count INTEGER NOT NULL DEFAULT 0,
    priv_draft_count INTEGER NOT NULL DEFAULT 0,
    priv_followup_count INTEGER NOT NULL DEFAULT 0,
    priv_synced_count INTEGER NOT NULL DEFAULT 0,
    priv_event_count INTEGER NOT NULL DEFAULT 0,
    email_work_count INTEGER NOT NULL DEFAULT 0,
    email_html_copy_events INTEGER NOT NULL DEFAULT 0,
    email_eml_export_events INTEGER NOT NULL DEFAULT 0,
    email_png_export_events INTEGER NOT NULL DEFAULT 0,
    email_event_count INTEGER NOT NULL DEFAULT 0,
    total_record_count INTEGER NOT NULL DEFAULT 0,
    total_event_count INTEGER NOT NULL DEFAULT 0,
    backfill_record_count INTEGER NOT NULL DEFAULT 0,
    realtime_record_count INTEGER NOT NULL DEFAULT 0,
    whatsapp_summary_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (stat_date, employee_id)
);

CREATE INDEX IF NOT EXISTS idx_emp_daily_stats_emp ON employee_daily_stats(employee_id, stat_date);

CREATE TABLE IF NOT EXISTS analytics_sync_state (
    sync_key TEXT PRIMARY KEY,
    source_type TEXT NOT NULL,
    source_path TEXT NOT NULL DEFAULT '',
    source_hash TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    source_count INTEGER NOT NULL DEFAULT 0,
    imported_count INTEGER NOT NULL DEFAULT 0,
    updated_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    reconciliation_json TEXT NOT NULL DEFAULT '{}',
    last_synced_at TEXT NOT NULL,
    error_message TEXT NOT NULL DEFAULT ''
);
"""


def now_iso() -> str:
    return datetime.now(SHANGHAI_TZ).isoformat(timespec='seconds')


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def sha256_hex(value: Any) -> str:
    if isinstance(value, bytes):
        return hashlib.sha256(value).hexdigest()
    if not isinstance(value, str):
        value = canonical_json(value)
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _clean_text(value: Any, limit: int = 500) -> str:
    text = str(value or '').strip()
    return text[:limit]


def _parse_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    text = str(value).strip().replace(',', '')
    for prefix in ('US$', 'HK$', 'A$', 'C$', 'S$', '$', '€', '£', '¥', '￥', 'USD', 'EUR', 'GBP', 'CNY', 'RMB'):
        text = text.replace(prefix, '')
    text = text.strip()
    if not text:
        return None
    try:
        num = float(text)
        return num if math.isfinite(num) else None
    except ValueError:
        return None


def normalize_date(value: Any) -> str:
    """Extract YYYY-MM-DD from known timestamp/date formats, or return 'unknown'."""
    text = str(value or '').strip()
    if not text:
        return 'unknown'
    if re.match(r'^\d{4}-\d{2}-\d{2}', text):
        candidate = text[:10]
        try:
            datetime.strptime(candidate, '%Y-%m-%d')
            return candidate
        except ValueError:
            pass
    try:
        dt = datetime.fromisoformat(text.replace('Z', '+00:00'))
        if dt.tzinfo is not None:
            dt = dt.astimezone(SHANGHAI_TZ)
        return dt.strftime('%Y-%m-%d')
    except ValueError:
        pass
    for fmt in ('%Y/%m/%d', '%Y.%m.%d', '%d-%b-%Y', '%d-%b-%y', '%d/%m/%Y', '%Y-%m-%d %H:%M', '%Y-%m-%d %H:%M:%S'):
        try:
            return datetime.strptime(text[:20].strip(), fmt).strftime('%Y-%m-%d')
        except ValueError:
            continue
    return 'unknown'


def extract_date_from_doc_no(doc_no: str) -> str:
    """ DO NOT fabricate dates from document numbers for historical backfill.
    Kept only as explicit helper if needed; historical backfill keeps missing dates as 'unknown'.
    """
    return 'unknown'


def _extract_models(products: Any) -> tuple[list[str], int, float | None]:
    if not isinstance(products, list):
        return [], 0, None
    models = []
    seen = set()
    item_count = 0
    total_qty = 0.0
    has_qty = False
    for item in products:
        if not isinstance(item, Mapping):
            continue
        model = _clean_text(item.get('model') or item.get('name'), 200)
        if not model:
            continue
        item_count += 1
        key = model.upper()
        if key not in seen:
            seen.add(key)
            models.append(model)
        qty = _parse_float(item.get('qty'))
        if qty is not None:
            total_qty += qty
            has_qty = True
    return models, item_count, (round(total_qty, 4) if has_qty else None)


def _quotation_total_amount(row: Mapping[str, Any]) -> float | None:
    direct = _parse_float(row.get('total_amount_with_shipping') or row.get('total_amount'))
    if direct is not None:
        return round(direct, 2)
    products = row.get('products')
    if not isinstance(products, list) or not products:
        return None
    total = 0.0
    found = False
    for p in products:
        if not isinstance(p, Mapping):
            continue
        line = _parse_float(p.get('amount') or p.get('total_price') or p.get('line_amount'))
        if line is None:
            qty = _parse_float(p.get('qty'))
            price = _parse_float(p.get('unit_price'))
            if qty is not None and price is not None:
                line = qty * price
        if line is not None:
            total += line
            found = True
    for fee_field in ('shipping_costs', 'co_bl_fee'):
        fee = _parse_float(row.get(fee_field))
        if fee is not None:
            total += fee
    return round(total, 2) if found else None


def _order_total_amount(row: Mapping[str, Any]) -> float | None:
    fees = row.get('fees') if isinstance(row.get('fees'), Mapping) else {}
    direct = _parse_float(fees.get('total_amount') if 'total_amount' in fees else fees.get('total_price'))
    if direct is not None:
        return round(direct, 2)
    products = row.get('products')
    if not isinstance(products, list) or not products:
        return None
    total = 0.0
    found = False
    for p in products:
        if not isinstance(p, Mapping):
            continue
        line = _parse_float(p.get('line_amount') if 'line_amount' in p else p.get('total_price'))
        if line is None:
            qty = _parse_float(p.get('qty'))
            price = _parse_float(p.get('unit_price'))
            if qty is not None and price is not None:
                line = qty * price
        if line is not None:
            total += line
            found = True
    for fee_key in ('bank_fee', 'freight', 'freight_fee', 'co_bl_fee'):
        fee = _parse_float(fees.get(fee_key))
        if fee is not None and fee_key != 'freight_fee' or (fee_key == 'freight_fee' and 'freight' not in fees and fee is not None):
            total += fee
    return round(total, 2) if found else None


class WorkAnalyticsService:
    """Server-side analytics engine with fault isolation, compensation spool, backfill, and HTTP query handlers."""

    def __init__(self, authority: Any, db_path: str | Path | None = None):
        self.authority = authority
        self.data_dir = Path(authority.data).resolve()
        env_db = os.environ.get('KULONTOOL_ANALYTICS_DB', '').strip()
        if db_path is not None:
            self.db_path = Path(db_path).resolve()
        elif env_db:
            self.db_path = Path(env_db).resolve()
        else:
            self.db_path = self.data_dir / 'work_analytics.sqlite3'
        self.spool_dir = self.data_dir.parent / 'state' / 'analytics-spool'
        self._lock = threading.RLock()
        self._initialized = False
        self._backfilled_once = False
        # Simulate failure hook for testing resilience and compensation recovery
        self.simulate_db_failure = False
        try:
            self._ensure_schema()
        except Exception:
            pass

    @contextmanager
    def connect(self):
        if self.simulate_db_failure:
            raise sqlite3.OperationalError('Simulated analytics database unavailability')
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute('PRAGMA journal_mode=WAL;')
            conn.execute('PRAGMA busy_timeout=5000;')
            conn.execute('PRAGMA synchronous=NORMAL;')
            conn.execute('PRAGMA foreign_keys=ON;')
            with conn:
                yield conn
        finally:
            conn.close()

    def _ensure_schema(self):
        if self._initialized and self.db_path.is_file():
            return
        with self._lock:
            with self.connect() as conn:
                conn.executescript(SCHEMA_SQL)
                columns = {row['name'] for row in conn.execute('PRAGMA table_info(document_records)')}
                if 'bill_code' not in columns:
                    conn.execute("ALTER TABLE document_records ADD COLUMN bill_code TEXT NOT NULL DEFAULT ''")
            self._initialized = True

    def _customer_bill_codes(self) -> dict[str, str]:
        """Map stable customer UUID to the plain Fumamx bill_code.

        The isolated server has no local ``clients.json`` master: customer
        numbers live in the archived quotation/PI documents. Read every
        available source so backfill works on developer installs and on the
        live service alike.
        """
        mapping: dict[str, str] = {}

        def add(customer_id: Any, bill_code: Any) -> None:
            code = _clean_text(bill_code or '', 120)
            if not code:
                return
            direct = _clean_text(customer_id or '', 120).casefold()
            if direct:
                mapping.setdefault(direct, code)
            derived = fuma_customer_id(bill_code=code)
            if derived:
                mapping.setdefault(derived.casefold(), code)

        # 1) Optional local customer master (developer / legacy installs).
        master = self.data_dir / 'clients.json'
        if master.is_file():
            try:
                document = json.loads(master.read_text(encoding='utf-8-sig'))
            except (OSError, ValueError):
                document = None
            rows = document if isinstance(document, list) else (
                document.get('clients', []) if isinstance(document, Mapping) else [])
            if isinstance(rows, list):
                for customer in rows:
                    if isinstance(customer, Mapping):
                        add(customer.get('customer_id') or customer.get('id'),
                            customer.get('bill_code'))

        # 2) Server-side document archives: the authoritative source on the
        #    live host. quotations.json -> {quotations: [{client: {...}}]}
        #    order.json -> {orders: [{buyer: {...}}]}
        for filename, collection, field in (
                ('quotations.json', 'quotations', 'client'),
                ('order.json', 'orders', 'buyer')):
            archive = self.data_dir / filename
            if not archive.is_file():
                continue
            try:
                document = json.loads(archive.read_text(encoding='utf-8-sig'))
            except (OSError, ValueError):
                continue
            if isinstance(document, Mapping):
                rows = document.get(collection, [])
            elif isinstance(document, list):
                rows = document
            else:
                rows = []
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, Mapping):
                    continue
                customer = row.get(field)
                if isinstance(customer, Mapping):
                    add(customer.get('customer_id'), customer.get('bill_code'))
        return mapping

    def _resolve_bill_code(self, customer: Mapping[str, Any], customer_id: str) -> str:
        explicit = _clean_text(customer.get('bill_code') or '', 120)
        if explicit:
            return explicit
        return self._customer_bill_codes().get(customer_id.casefold(), '')

    def backfill_bill_codes(self) -> dict[str, int]:
        """Fill only empty bill_code values; safe to rerun.

        Uses clients.json when present and the quotation/PI archives otherwise,
        so it also works on the isolated server where no client master exists.
        """
        mapping = self._customer_bill_codes()
        updated = 0
        with self._lock:
            with self.connect() as conn:
                for row in conn.execute("SELECT record_id, customer_id, bill_code FROM document_records WHERE doc_type IN ('quotation', 'pi')"):
                    if row['bill_code']:
                        continue
                    bill_code = mapping.get(_clean_text(row['customer_id'], 120).casefold(), '')
                    if bill_code:
                        conn.execute('UPDATE document_records SET bill_code = ? WHERE record_id = ?', (bill_code, row['record_id']))
                        updated += 1
        return {'updated': updated}

    # ------------------------------------------------------------------
    # Identity & Permission Helpers
    # ------------------------------------------------------------------
    def _employee_directory(self) -> dict[str, dict[str, Any]]:
        """Map lowercase username -> employee profile with department and region."""
        directory: dict[str, dict[str, Any]] = {}
        try:
            users = auth.load_users()
        except Exception:
            users = []
        for u in users:
            if not isinstance(u, Mapping) or not u.get('username'):
                continue
            eff = dict(u)
            if getattr(self.authority, 'department_access', False):
                try:
                    eff = self.authority.departments.apply(eff)
                except Exception:
                    pass
            uname = str(eff['username']).strip().casefold()
            directory[uname] = {
                'employee_id': uname,
                'username': str(eff['username']).strip(),
                'employee_name': _clean_text(eff.get('display_name') or eff['username'], 120),
                'role': _clean_text(eff.get('role') or 'salesperson', 32),
                'enabled': bool(eff.get('enabled', True)),
                'department_id': _clean_text(eff.get('department_id') or '', 64),
                'department_name': _clean_text(eff.get('department_name') or '', 64),
                'region': _clean_text(eff.get('region') or '', 64),
                'email': _clean_text(eff.get('email') or '', 120),
            }
        try:
            operators = auth.load_operators()
        except Exception:
            operators = []
        for op in operators:
            if not isinstance(op, Mapping) or not op.get('username'):
                continue
            uname = str(op['username']).strip().casefold()
            if uname not in directory:
                directory[uname] = {
                    'employee_id': uname,
                    'username': str(op['username']).strip(),
                    'employee_name': _clean_text(op.get('display_name') or op['username'], 120),
                    'role': 'operator',
                    'enabled': True,
                    'department_id': 'sales',
                    'department_name': '业务部',
                    'region': _clean_text(op.get('region') or '', 64),
                    'email': _clean_text(op.get('email') or '', 120),
                }
            else:
                if not directory[uname]['region'] and op.get('region'):
                    directory[uname]['region'] = _clean_text(op.get('region'), 64)
                if not directory[uname]['employee_name'] and op.get('display_name'):
                    directory[uname]['employee_name'] = _clean_text(op.get('display_name'), 120)
        return directory

    def _hash_to_employee_map(self, directory: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
        if directory is None:
            directory = self._employee_directory()
        mapping: dict[str, dict[str, Any]] = {}
        for uname, info in directory.items():
            digest = hashlib.sha256(uname.encode('utf-8')).hexdigest()
            mapping[digest] = info
        # Also check private_development.json bindings for any additional usernames
        priv_file = self.data_dir / 'private_development.json'
        if priv_file.is_file():
            try:
                doc = json.loads(priv_file.read_text(encoding='utf-8'))
                for uname in (doc.get('bindings') or {}):
                    key = str(uname).strip().casefold()
                    if key:
                        digest = hashlib.sha256(key.encode('utf-8')).hexdigest()
                        mapping.setdefault(digest, directory.get(key) or {
                            'employee_id': key,
                            'username': key,
                            'employee_name': key,
                            'role': 'salesperson',
                            'enabled': True,
                            'department_id': '',
                            'department_name': '',
                            'region': '',
                            'email': '',
                        })
            except Exception:
                pass
        return mapping

    def _resolve_employee(self, username_or_user: Any, fallback_name: str = '') -> dict[str, str]:
        directory = self._employee_directory()
        if isinstance(username_or_user, Mapping):
            raw_uname = str(username_or_user.get('username') or username_or_user.get('employee_id') or '').strip()
            fallback_name = fallback_name or str(username_or_user.get('display_name') or username_or_user.get('employee_name') or '').strip()
            dept_id = str(username_or_user.get('department_id') or '').strip()
            region = str(username_or_user.get('region') or '').strip()
        else:
            raw_uname = str(username_or_user or '').strip()
            dept_id = ''
            region = ''
        uname = raw_uname.casefold() if raw_uname else 'unknown'
        info = directory.get(uname)
        if info:
            return {
                'employee_id': uname,
                'employee_name': info.get('employee_name') or fallback_name or raw_uname or uname,
                'department_id': info.get('department_id') or dept_id,
                'region': info.get('region') or region,
            }
        return {
            'employee_id': uname,
            'employee_name': _clean_text(fallback_name or raw_uname or uname, 120),
            'department_id': _clean_text(dept_id, 64),
            'region': _clean_text(region, 64),
        }

    # ------------------------------------------------------------------
    # Compensation Spool (Fault Tolerance)
    # ------------------------------------------------------------------
    def _spool_operation(self, op_type: str, payload: dict[str, Any]) -> bool:
        try:
            self.spool_dir.mkdir(parents=True, exist_ok=True)
            spool_id = f"{int(datetime.now(SHANGHAI_TZ).timestamp() * 1000)}_{uuid.uuid4().hex[:12]}"
            envelope = {
                'spool_id': spool_id,
                'op_type': op_type,
                'created_at': now_iso(),
                'payload': payload,
            }
            target = self.spool_dir / f"{spool_id}.json"
            temp = self.spool_dir / f".tmp_{spool_id}.json"
            with temp.open('w', encoding='utf-8') as stream:
                stream.write(canonical_json(envelope))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, target)
            return True
        except Exception:
            return False

    def pending_spool_count(self) -> int:
        try:
            if not self.spool_dir.is_dir():
                return 0
            return sum(1 for p in self.spool_dir.glob('*.json') if not p.name.startswith('.'))
        except Exception:
            return 0

    def flush_spool(self) -> dict[str, int]:
        """Replay spooled operations when the analytics database is available."""
        replayed = 0
        failed = 0
        if not self.spool_dir.is_dir() or self.simulate_db_failure:
            return {'replayed': 0, 'pending': self.pending_spool_count()}
        files = sorted(p for p in self.spool_dir.glob('*.json') if not p.name.startswith('.'))
        if not files:
            return {'replayed': 0, 'pending': 0}
        with self._lock:
            for path in files:
                try:
                    envelope = json.loads(path.read_text(encoding='utf-8'))
                    op_type = envelope.get('op_type')
                    payload = envelope.get('payload') or {}
                    self._apply_operation_direct(op_type, payload, recompute=False)
                    path.unlink(missing_ok=True)
                    replayed += 1
                except Exception:
                    failed += 1
            if replayed > 0:
                try:
                    with self.connect() as conn:
                        self._recompute_daily_stats_conn(conn)
                        conn.execute(
                            """INSERT OR REPLACE INTO analytics_sync_state
                               (sync_key, source_type, source_path, source_hash, status,
                                source_count, imported_count, updated_count, skipped_count,
                                reconciliation_json, last_synced_at, error_message)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                'compensation:spool',
                                'spool',
                                str(self.spool_dir),
                                '',
                                'ok' if failed == 0 else 'partial',
                                replayed + failed,
                                replayed,
                                0,
                                failed,
                                canonical_json({'replayed': replayed, 'pending': failed}),
                                now_iso(),
                                '',
                            ),
                        )
                except Exception:
                    pass
        return {'replayed': replayed, 'pending': failed}

    def _execute_safe(self, op_type: str, payload: dict[str, Any]) -> bool:
        """Execute an analytics write safely; spool on failure without raising to caller."""
        try:
            self.flush_spool()
            with self._lock:
                self._apply_operation_direct(op_type, payload, recompute=True)
            return True
        except Exception:
            return self._spool_operation(op_type, payload)

    # ------------------------------------------------------------------
    # Core Ingestion & Upsert Logic
    # ------------------------------------------------------------------
    def _insert_event_conn(self, conn: sqlite3.Connection, event: Mapping[str, Any]) -> bool:
        """Idempotently insert into work_events. Returns True if newly inserted, False if duplicate."""
        event_id = _clean_text(event.get('event_id'), 128)
        if not event_id:
            return False
        emp = self._resolve_employee(
            {
                'username': event.get('employee_id'),
                'display_name': event.get('employee_name'),
                'department_id': event.get('department_id'),
                'region': event.get('region'),
            }
        )
        occurred_at = _clean_text(event.get('occurred_at'), 64)
        event_date = _clean_text(event.get('event_date'), 32)
        if not event_date or event_date == 'unknown':
            event_date = normalize_date(occurred_at)
        recorded_at = _clean_text(event.get('recorded_at') or now_iso(), 64)
        is_backfill = 1 if event.get('is_backfill') else 0
        source_type = _clean_text(event.get('source_type') or ('backfill' if is_backfill else 'realtime'), 32)
        payload_raw = event.get('payload')
        if isinstance(payload_raw, str):
            payload_json = payload_raw
        else:
            payload_json = canonical_json(payload_raw or {})
        cursor = conn.execute(
            """INSERT OR IGNORE INTO work_events (
                   event_id, module, action, employee_id, employee_name,
                   operator_id, department_id, region, record_id,
                   source_type, source_ref, occurred_at, event_date,
                   recorded_at, is_backfill, payload_json
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_id,
                _clean_text(event.get('module'), 32),
                _clean_text(event.get('action'), 64),
                emp['employee_id'],
                emp['employee_name'],
                _clean_text(event.get('operator_id') or emp['employee_id'], 64),
                emp['department_id'],
                emp['region'],
                _clean_text(event.get('record_id'), 160),
                source_type,
                _clean_text(event.get('source_ref'), 256),
                occurred_at,
                event_date,
                recorded_at,
                is_backfill,
                payload_json,
            ),
        )
        return cursor.rowcount > 0

    def _apply_operation_direct(self, op_type: str, payload: dict[str, Any], *, recompute: bool = True) -> dict[str, Any]:
        self._ensure_schema()
        with self.connect() as conn:
            if op_type == 'quotation_save':
                res = self._apply_quotation_save_conn(conn, payload)
            elif op_type == 'pi_save':
                res = self._apply_pi_save_conn(conn, payload)
            elif op_type == 'cipl_generate':
                res = self._apply_cipl_generate_conn(conn, payload)
            elif op_type == 'acquisition_action':
                res = self._apply_acquisition_action_conn(conn, payload)
            elif op_type == 'private_dev_action':
                res = self._apply_private_dev_action_conn(conn, payload)
            elif op_type == 'email_action':
                res = self._apply_email_action_conn(conn, payload)
            elif op_type == 'client_events':
                res = self._apply_client_events_conn(conn, payload)
            elif op_type == 'whatsapp_summary':
                res = self._apply_whatsapp_summary_conn(conn, payload)
            else:
                raise ValueError(f'Unsupported analytics operation: {op_type}')
            if recompute:
                self._recompute_daily_stats_conn(conn)
            return res

    # ------------------------------------------------------------------
    # Module 1: Quotation
    # ------------------------------------------------------------------
    def _build_quotation_record(
        self,
        row: Mapping[str, Any],
        *,
        employee_fallback: Any = None,
        source_type: str = 'realtime',
        source_ref: str = 'quotations.json',
        is_backfill: bool = False,
        recorded_ts: str = '',
    ) -> dict[str, Any] | None:
        doc_no = document_number(dict(row), 'quotations')
        if not doc_no:
            return None
        norm_key = number_key(doc_no, 'quotations')
        record_id = f'quotation:{norm_key}'
        emp = self._resolve_employee(
            row.get('created_by') or employee_fallback or 'unknown',
            fallback_name=str(row.get('created_by_name') or ''),
        )
        client = row.get('client') if isinstance(row.get('client'), Mapping) else {}
        customer_id = _clean_text(client.get('customer_id') or client.get('bill_code') or '', 120)
        bill_code = self._resolve_bill_code(client, customer_id)
        customer_name = _clean_text(
            client.get('company_name') or row.get('purchaser') or '',
            240,
        )
        customer_country = _clean_text(client.get('address_country') or '', 120)
        currency = _clean_text(row.get('currency_code') or 'USD', 16).upper()
        total_amount = _quotation_total_amount(row)
        models, item_count, total_qty = _extract_models(row.get('products'))
        rev_hash = source_revision(dict(row))
        doc_date_raw = _clean_text(row.get('quote_date') or '', 32)
        doc_date = normalize_date(doc_date_raw)
        created_at = _clean_text(row.get('created_at') or '', 64)
        if not is_backfill and not created_at:
            created_at = recorded_ts or now_iso()
        updated_at = '' if is_backfill else (recorded_ts or now_iso())
        record_date = normalize_date(created_at)
        if record_date == 'unknown' and doc_date != 'unknown':
            record_date = doc_date
        return {
            'record_id': record_id,
            'doc_type': 'quotation',
            'doc_no': doc_no,
            'doc_id': _clean_text(row.get('quotation_id') or f'QUOTATION_{doc_no}', 120),
            'employee_id': emp['employee_id'],
            'employee_name': emp['employee_name'],
            'operator_name': _clean_text(row.get('operator_name') or row.get('kulon_attn') or row.get('served_by') or '', 120),
            'customer_id': customer_id,
            'bill_code': bill_code,
            'customer_name': customer_name,
            'customer_country': customer_country,
            'currency': currency,
            'total_amount': total_amount,
            'models': models,
            'models_json': canonical_json(models),
            'model_count': len(models),
            'item_count': item_count,
            'total_qty': total_qty,
            'status': _clean_text(row.get('status') or 'pending', 32),
            'related_quote_no': '',
            'related_quotation_id': '',
            'source_pi_ids_json': '[]',
            'source_invoice_nos_json': '[]',
            'revision_hash': rev_hash,
            'doc_date': '' if doc_date == 'unknown' else doc_date,
            'created_at': created_at,
            'updated_at': updated_at,
            'record_date': record_date,
            'source_type': source_type,
            'source_ref': source_ref,
            'is_backfill': 1 if is_backfill else 0,
            'extra_json': canonical_json({
                'price_term': _clean_text(row.get('price_term'), 64),
                'delivery_method': _clean_text(row.get('delivery_method'), 64),
                'currency_symbol': _clean_text(row.get('currency_symbol'), 16),
                'quote_date_raw': doc_date_raw,
            }),
        }

    def _upsert_document_record_conn(
        self,
        conn: sqlite3.Connection,
        rec: Mapping[str, Any],
        *,
        increment_version: bool = False,
    ) -> tuple[str, bool]:
        """Upsert into document_records. Returns (status: 'inserted'|'updated'|'unchanged', changed)."""
        rec = dict(rec)
        rec.setdefault('bill_code', '')
        existing = conn.execute(
            'SELECT * FROM document_records WHERE record_id = ?',
            (rec['record_id'],),
        ).fetchone()
        if existing is not None and not rec.get('bill_code'):
            rec['bill_code'] = existing['bill_code'] or self._resolve_bill_code({}, rec.get('customer_id', ''))
        if existing is None:
            conn.execute(
                """INSERT INTO document_records (
                       record_id, doc_type, doc_no, doc_id, employee_id, employee_name,
                       operator_name, customer_id, bill_code, customer_name, customer_country,
                       currency, total_amount, models_json, model_count, item_count,
                       total_qty, status, related_quote_no, related_quotation_id,
                       source_pi_ids_json, source_invoice_nos_json, revision_hash,
                       version_count, doc_date, created_at, updated_at, record_date,
                       source_type, source_ref, is_backfill, extra_json
                   ) VALUES (
                       """ + ', '.join(['?'] * 32) + """
                   )""",
                (
                    rec['record_id'], rec['doc_type'], rec['doc_no'], rec['doc_id'],
                    rec['employee_id'], rec['employee_name'], rec['operator_name'],
                    rec['customer_id'], rec['bill_code'], rec['customer_name'], rec['customer_country'],
                    rec['currency'], rec['total_amount'], rec['models_json'],
                    rec['model_count'], rec['item_count'], rec['total_qty'],
                    rec['status'], rec['related_quote_no'], rec['related_quotation_id'],
                    rec['source_pi_ids_json'], rec['source_invoice_nos_json'],
                    rec['revision_hash'], 1, rec['doc_date'], rec['created_at'],
                    rec['updated_at'], rec['record_date'], rec['source_type'],
                    rec['source_ref'], rec['is_backfill'], rec['extra_json'],
                ),
            )
            return 'inserted', True

        same_rev = (
            existing['revision_hash'] == rec['revision_hash']
            and existing['status'] == rec['status']
            and existing['total_amount'] == rec['total_amount']
            and existing['customer_id'] == rec['customer_id']
            and existing['bill_code'] == rec['bill_code']
            and existing['customer_name'] == rec['customer_name']
            and existing['models_json'] == rec['models_json']
        )
        if same_rev and not increment_version:
            return 'unchanged', False

        # Preserve earliest non-empty created_at and realtime flag
        created_at = existing['created_at'] or rec['created_at']
        record_date = existing['record_date'] if existing['record_date'] != 'unknown' else rec['record_date']
        is_backfill = 0 if (existing['is_backfill'] == 0 or rec['is_backfill'] == 0) else 1
        source_type = existing['source_type'] if existing['is_backfill'] == 0 and rec['is_backfill'] == 1 else rec['source_type']
        version_count = existing['version_count'] + (1 if (increment_version and not same_rev) else 0)
        updated_at = rec['updated_at'] or existing['updated_at']

        conn.execute(
            """UPDATE document_records SET
                   doc_no = ?, doc_id = ?, employee_id = ?, employee_name = ?,
                   operator_name = ?, customer_id = ?, bill_code = ?, customer_name = ?, customer_country = ?,
                   currency = ?, total_amount = ?, models_json = ?, model_count = ?,
                   item_count = ?, total_qty = ?, status = ?, related_quote_no = ?,
                   related_quotation_id = ?, source_pi_ids_json = ?, source_invoice_nos_json = ?,
                   revision_hash = ?, version_count = ?, doc_date = ?, created_at = ?,
                   updated_at = ?, record_date = ?, source_type = ?, source_ref = ?,
                   is_backfill = ?, extra_json = ?
               WHERE record_id = ?""",
            (
                rec['doc_no'], rec['doc_id'], rec['employee_id'], rec['employee_name'],
                rec['operator_name'], rec['customer_id'], rec['bill_code'], rec['customer_name'], rec['customer_country'],
                rec['currency'], rec['total_amount'], rec['models_json'], rec['model_count'],
                rec['item_count'], rec['total_qty'], rec['status'], rec['related_quote_no'],
                rec['related_quotation_id'], rec['source_pi_ids_json'], rec['source_invoice_nos_json'],
                rec['revision_hash'], version_count, rec['doc_date'] or existing['doc_date'],
                created_at, updated_at, record_date, source_type, rec['source_ref'],
                is_backfill, rec['extra_json'], rec['record_id'],
            ),
        )
        return ('updated' if not same_rev else 'unchanged'), (not same_rev)

    def _apply_quotation_save_conn(self, conn: sqlite3.Connection, payload: Mapping[str, Any]) -> dict[str, Any]:
        row = payload.get('after') or {}
        before = payload.get('before')
        user = payload.get('user') or {}
        ts = payload.get('occurred_at') or now_iso()
        rec = self._build_quotation_record(
            row,
            employee_fallback=user,
            source_type=payload.get('source_type') or 'realtime',
            source_ref='quotations.json',
            is_backfill=False,
            recorded_ts=ts,
        )
        if not rec:
            return {'recorded': False}
        if before is None:
            action = 'create'
        elif before.get('status') != 'converted' and row.get('status') == 'converted':
            action = 'convert_to_pi'
        else:
            action = 'update'
        event_id = payload.get('event_id') or sha256_hex([
            'quotation', action, rec['record_id'], rec['revision_hash'], rec['status'],
            payload.get('operation_id') or ts[:19],
        ])
        inserted = self._insert_event_conn(conn, {
            'event_id': event_id,
            'module': 'quotation',
            'action': action,
            'employee_id': rec['employee_id'],
            'employee_name': rec['employee_name'],
            'operator_id': rec['operator_name'] or rec['employee_id'],
            'record_id': rec['record_id'],
            'source_type': 'realtime',
            'source_ref': 'quotations.json',
            'occurred_at': ts,
            'event_date': normalize_date(ts),
            'recorded_at': ts,
            'is_backfill': 0,
            'payload': {
                'quote_no': rec['doc_no'],
                'quotation_id': rec['doc_id'],
                'customer_id': rec['customer_id'],
                'customer_name': rec['customer_name'],
                'currency': rec['currency'],
                'total_amount': rec['total_amount'],
                'models': rec['models'],
                'status': rec['status'],
                'revision_hash': rec['revision_hash'],
            },
        })
        self._upsert_document_record_conn(conn, rec, increment_version=(inserted and action != 'create'))
        return {'recorded': inserted, 'event_id': event_id, 'record_id': rec['record_id']}

    # ------------------------------------------------------------------
    # Module 2: PI
    # ------------------------------------------------------------------
    def _build_pi_record(
        self,
        row: Mapping[str, Any],
        *,
        employee_fallback: Any = None,
        source_type: str = 'realtime',
        source_ref: str = 'order.json',
        is_backfill: bool = False,
        recorded_ts: str = '',
    ) -> dict[str, Any] | None:
        doc_no = document_number(dict(row), 'orders')
        if not doc_no:
            return None
        norm_key = number_key(doc_no, 'orders')
        order_id = _clean_text(row.get('order_id') or row.get('pi_id') or f'PI_{doc_no}', 120)
        is_cipl_order = order_id.upper().startswith('CIPL_') or bool(row.get('merged_invoice_nos'))
        doc_type = 'cipl' if is_cipl_order else 'pi'
        record_id = f'{doc_type}:{norm_key}'

        emp = self._resolve_employee(
            row.get('created_by') or employee_fallback or 'unknown',
            fallback_name=str(row.get('created_by_name') or ''),
        )
        buyer = row.get('buyer') if isinstance(row.get('buyer'), Mapping) else {}
        invoice = row.get('invoice') if isinstance(row.get('invoice'), Mapping) else {}
        bank = row.get('bank') if isinstance(row.get('bank'), Mapping) else {}
        customer_id = _clean_text(buyer.get('customer_id') or buyer.get('bill_code') or '', 120)
        bill_code = self._resolve_bill_code(buyer, customer_id)
        customer_name = _clean_text(buyer.get('company_name') or '', 240)
        customer_country = _clean_text(buyer.get('address_country') or '', 120)
        currency = _clean_text(row.get('currency_code') or bank.get('currency_code') or 'USD', 16).upper()
        total_amount = _order_total_amount(row)
        models, item_count, total_qty = _extract_models(row.get('products'))
        rev_hash = source_revision(dict(row))

        from_quote_no = _clean_text(invoice.get('from_quote_no') or '', 120)
        quotation_id = _clean_text(invoice.get('quotation_id') or '', 120)
        offering_date_raw = _clean_text(invoice.get('offering_date') or '', 32)
        doc_date = normalize_date(offering_date_raw)
        created_at = _clean_text(row.get('created_at') or '', 64)
        if not is_backfill and not created_at:
            created_at = recorded_ts or now_iso()
        updated_at = '' if is_backfill else (recorded_ts or now_iso())
        record_date = normalize_date(created_at)
        if record_date == 'unknown' and doc_date != 'unknown':
            record_date = doc_date

        source_pi_ids = [str(x).strip() for x in (row.get('source_pi_ids') or row.get('covered_pi_ids') or []) if str(x).strip()]
        source_inv_nos = [str(x).strip() for x in (row.get('merged_invoice_nos') or row.get('source_invoice_nos') or row.get('covered_invoice_nos') or []) if str(x).strip()]

        return {
            'record_id': record_id,
            'doc_type': doc_type,
            'doc_no': doc_no,
            'doc_id': order_id,
            'employee_id': emp['employee_id'],
            'employee_name': emp['employee_name'],
            'operator_name': _clean_text(invoice.get('kulon_attn') or '', 120),
            'customer_id': customer_id,
            'bill_code': bill_code,
            'customer_name': customer_name,
            'customer_country': customer_country,
            'currency': currency,
            'total_amount': total_amount,
            'models': models,
            'models_json': canonical_json(models),
            'model_count': len(models),
            'item_count': item_count,
            'total_qty': total_qty,
            'status': _clean_text(row.get('status') or ('converted_from_quote' if from_quote_no else 'active'), 32),
            'related_quote_no': from_quote_no,
            'related_quotation_id': quotation_id,
            'source_pi_ids_json': canonical_json(source_pi_ids),
            'source_invoice_nos_json': canonical_json(source_inv_nos),
            'revision_hash': rev_hash,
            'doc_date': '' if doc_date == 'unknown' else doc_date,
            'created_at': created_at,
            'updated_at': updated_at,
            'record_date': record_date,
            'source_type': source_type,
            'source_ref': source_ref,
            'is_backfill': 1 if is_backfill else 0,
            'extra_json': canonical_json({
                'po_no': _clean_text(invoice.get('po_no'), 120),
                'offering_date_raw': offering_date_raw,
                'has_quote_link': bool(from_quote_no or quotation_id),
            }),
        }

    def _apply_pi_save_conn(self, conn: sqlite3.Connection, payload: Mapping[str, Any]) -> dict[str, Any]:
        row = payload.get('after') or {}
        before = payload.get('before')
        user = payload.get('user') or {}
        ts = payload.get('occurred_at') or now_iso()
        rec = self._build_pi_record(
            row,
            employee_fallback=user,
            source_type=payload.get('source_type') or 'realtime',
            source_ref='order.json',
            is_backfill=False,
            recorded_ts=ts,
        )
        if not rec:
            return {'recorded': False}
        action = 'create' if before is None else 'update'
        event_id = payload.get('event_id') or sha256_hex([
            rec['doc_type'], action, rec['record_id'], rec['revision_hash'],
            payload.get('operation_id') or ts[:19],
        ])
        inserted = self._insert_event_conn(conn, {
            'event_id': event_id,
            'module': rec['doc_type'],
            'action': action,
            'employee_id': rec['employee_id'],
            'employee_name': rec['employee_name'],
            'operator_id': rec['operator_name'] or rec['employee_id'],
            'record_id': rec['record_id'],
            'source_type': 'realtime',
            'source_ref': 'order.json',
            'occurred_at': ts,
            'event_date': normalize_date(ts),
            'recorded_at': ts,
            'is_backfill': 0,
            'payload': {
                'invoice_no': rec['doc_no'],
                'pi_id': rec['doc_id'],
                'customer_id': rec['customer_id'],
                'customer_name': rec['customer_name'],
                'currency': rec['currency'],
                'total_amount': rec['total_amount'],
                'models': rec['models'],
                'related_quote_no': rec['related_quote_no'],
                'related_quotation_id': rec['related_quotation_id'],
                'revision_hash': rec['revision_hash'],
            },
        })
        self._upsert_document_record_conn(conn, rec, increment_version=(inserted and action == 'update'))
        return {'recorded': inserted, 'event_id': event_id, 'record_id': rec['record_id']}

    # ------------------------------------------------------------------
    # Module 3: CI&PL
    # ------------------------------------------------------------------
    def _apply_cipl_generate_conn(self, conn: sqlite3.Connection, payload: Mapping[str, Any]) -> dict[str, Any]:
        user = payload.get('user') or {}
        emp = self._resolve_employee(user, fallback_name=str(payload.get('employee_name') or ''))
        invoice_no = _clean_text(payload.get('invoice_no') or payload.get('primary') or '', 120)
        if not invoice_no:
            return {'recorded': False}
        norm_key = number_key(invoice_no, 'orders')
        record_id = f'cipl:{norm_key}'
        ts = _clean_text(payload.get('occurred_at') or now_iso(), 64)
        source_type = _clean_text(payload.get('source_type') or 'client_report', 32)
        source_ref = _clean_text(payload.get('source_ref') or 'cipl_generate', 120)
        is_backfill = 1 if payload.get('is_backfill') else 0
        operation_id = _clean_text(payload.get('operation_id'), 128)
        archive_status = payload.get('archive_status')
        archive_location = payload.get('archive_location')
        archive_only = payload.get('action') == 'archive'
        if archive_only or archive_status:
            if not operation_id or archive_status not in ('succeeded', 'failed') or archive_location not in ('local', 'server'):
                return {'recorded': False}
            archived = self._insert_event_conn(conn, {
                'event_id': sha256_hex(['cipl:archive-result', emp['employee_id'], record_id, operation_id, archive_location]),
                'module': 'cipl', 'action': 'archive',
                'employee_id': emp['employee_id'], 'employee_name': emp['employee_name'],
                'record_id': record_id, 'source_type': source_type, 'source_ref': source_ref,
                'occurred_at': ts, 'event_date': normalize_date(ts), 'recorded_at': now_iso(),
                'payload': {'invoice_no': invoice_no, 'operation_id': operation_id,
                            'archive_status': archive_status, 'archive_location': archive_location,
                            'archive_id': _clean_text(payload.get('archive_id'), 64)},
            })
            if archive_only:
                return {'recorded': archived}

        source_pi_ids = [str(x).strip() for x in (payload.get('source_pi_ids') or []) if str(x).strip()]
        source_inv_nos = [str(x).strip() for x in (payload.get('source_invoice_nos') or payload.get('merged_invoice_nos') or [invoice_no]) if str(x).strip()]
        models = [str(x).strip() for x in (payload.get('models') or []) if str(x).strip()]
        total_amount = _parse_float(payload.get('total_amount'))
        total_qty = _parse_float(payload.get('total_qty'))
        item_count = int(payload.get('item_count') or len(models) or 0)
        customer_id = _clean_text(payload.get('customer_id') or '', 120)
        customer_name = _clean_text(payload.get('customer_name') or '', 240)
        currency = _clean_text(payload.get('currency') or 'USD', 16).upper()

        rev_hash = sha256_hex({
            'invoice_no': invoice_no,
            'source_pi_ids': source_pi_ids,
            'source_invoice_nos': source_inv_nos,
            'models': models,
            'total_amount': total_amount,
            'total_qty': total_qty,
        })
        rec = {
            'record_id': record_id,
            'doc_type': 'cipl',
            'doc_no': invoice_no,
            'doc_id': _clean_text(payload.get('order_id') or f'CIPL_{invoice_no}', 120),
            'employee_id': emp['employee_id'],
            'employee_name': emp['employee_name'],
            'operator_name': _clean_text(payload.get('operator_name') or emp['employee_name'], 120),
            'customer_id': customer_id,
            'customer_name': customer_name,
            'customer_country': _clean_text(payload.get('customer_country') or payload.get('destination') or '', 120),
            'currency': currency,
            'total_amount': total_amount,
            'models': models,
            'models_json': canonical_json(models),
            'model_count': len(models),
            'item_count': item_count,
            'total_qty': total_qty,
            'status': 'generated',
            'related_quote_no': _clean_text(payload.get('related_quote_no') or '', 120),
            'related_quotation_id': '',
            'source_pi_ids_json': canonical_json(source_pi_ids),
            'source_invoice_nos_json': canonical_json(source_inv_nos),
            'revision_hash': rev_hash,
            'doc_date': '' if normalize_date(payload.get('doc_date')) == 'unknown' else normalize_date(payload.get('doc_date')),
            'created_at': '' if is_backfill and not payload.get('occurred_at') else ts,
            'updated_at': '' if is_backfill else ts,
            'record_date': normalize_date(payload.get('occurred_at') if is_backfill else ts),
            'source_type': source_type,
            'source_ref': source_ref,
            'is_backfill': is_backfill,
            'extra_json': canonical_json({
                'cartons': _parse_float(payload.get('cartons')),
                'gw': _parse_float(payload.get('gw')),
                'nw': _parse_float(payload.get('nw')),
                'volume': _parse_float(payload.get('volume')),
                'shipping_method': _clean_text(payload.get('shipping_method'), 64),
                'destination': _clean_text(payload.get('destination'), 120),
                'archive_id': _clean_text(payload.get('archive_id'), 64),
            }),
        }
        event_id = _clean_text(payload.get('event_id'), 128) or sha256_hex([
            'cipl:generate', emp['employee_id'], record_id, rev_hash,
            payload.get('operation_id') or (ts[:19] if not is_backfill else 'backfill'),
        ])
        legacy_id = event_id
        if operation_id:
            event_id = sha256_hex(['cipl:generate', emp['employee_id'], record_id, operation_id])
        if legacy_id != event_id and conn.execute(
            'SELECT 1 FROM work_events WHERE event_id = ?', (legacy_id,),
        ).fetchone():
            return {'recorded': False, 'event_id': legacy_id, 'record_id': record_id}
        inserted = self._insert_event_conn(conn, {
            'event_id': event_id,
            'module': 'cipl',
            'action': 'generate',
            'employee_id': emp['employee_id'],
            'employee_name': emp['employee_name'],
            'operator_id': rec['operator_name'] or emp['employee_id'],
            'record_id': record_id,
            'source_type': source_type,
            'source_ref': source_ref,
            'occurred_at': rec['created_at'],
            'event_date': rec['record_date'],
            'recorded_at': now_iso(),
            'is_backfill': is_backfill,
            'payload': {
                'invoice_no': invoice_no,
                'order_id': rec['doc_id'],
                'source_pi_ids': source_pi_ids,
                'source_invoice_nos': source_inv_nos,
                'customer_id': customer_id,
                'customer_name': customer_name,
                'currency': currency,
                'total_amount': total_amount,
                'models': models,
                'shipping_method': _clean_text(payload.get('shipping_method'), 64),
                'destination': _clean_text(payload.get('destination'), 120),
            },
        })
        if inserted:
            self._upsert_document_record_conn(conn, rec, increment_version=True)
        return {'recorded': inserted, 'event_id': event_id, 'record_id': record_id}

    # ------------------------------------------------------------------
    # Module 4: New Customer Acquisition (Marketing)
    # ------------------------------------------------------------------
    def _build_acquisition_record(
        self,
        lead: Mapping[str, Any],
        emp: Mapping[str, str],
        *,
        is_deleted: bool = False,
        source_type: str = 'realtime',
        source_ref: str = 'acquisition.sqlite3',
        is_backfill: bool = False,
    ) -> dict[str, Any] | None:
        lead_id = _clean_text(lead.get('id'), 120)
        domain = _clean_text(lead.get('website') or lead.get('domain'), 240)
        if not lead_id and domain:
            lead_id = hashlib.sha256(domain.encode('utf-8')).hexdigest()[:24]
        if not lead_id:
            return None
        record_id = f"acq:{emp['employee_id']}:{lead_id}"
        analysis = lead.get('analysis') if isinstance(lead.get('analysis'), Mapping) else {}
        decision = analysis.get('decision') if isinstance(analysis.get('decision'), Mapping) else {}
        strategy = analysis.get('strategy') if isinstance(analysis.get('strategy'), Mapping) else {}
        verification = lead.get('verification') if isinstance(lead.get('verification'), Mapping) else {}
        draft_obj = lead.get('draft') if isinstance(lead.get('draft'), Mapping) else {}
        draft_content = draft_obj.get('content') if isinstance(draft_obj.get('content'), Mapping) else {}
        profile = lead.get('profile') if isinstance(lead.get('profile'), Mapping) else {}

        discovered_at = _clean_text(lead.get('created_at') or '', 64)
        analyzed_at = _clean_text(analysis.get('analyzed_at') or '', 64)
        reviewed_at = _clean_text(lead.get('reviewed_at') or verification.get('checked_at') or '', 64)
        drafted_at = _clean_text(draft_obj.get('created_at') or '', 64)
        deleted_at = _clean_text(lead.get('deleted_at') or '', 64)

        has_analysis = 1 if (analysis and (decision or analyzed_at or lead.get('status') == '已分析')) else 0
        has_review = 1 if bool(lead.get('reviewed')) else 0
        has_draft = 1 if bool(draft_obj and (draft_content or drafted_at)) else 0
        ver_allowed = (1 if verification.get('allowed') is True else 0 if verification.get('allowed') is False else None) if verification else None
        completeness = decision.get('completeness')
        if not isinstance(completeness, int) or isinstance(completeness, bool):
            completeness = None

        template_id = _clean_text(
            draft_content.get('template_id') or strategy.get('template_id') or '',
            64,
        )
        primary_ts = discovered_at or analyzed_at or reviewed_at or drafted_at or deleted_at
        record_date = normalize_date(primary_ts)
        updated_at = drafted_at or reviewed_at or analyzed_at or deleted_at or discovered_at or ('' if is_backfill else now_iso())

        return {
            'record_id': record_id,
            'lead_id': lead_id,
            'employee_id': emp['employee_id'],
            'employee_name': emp['employee_name'],
            'domain': domain,
            'company_name': _clean_text(lead.get('name') or domain, 240),
            'country': _clean_text(lead.get('country') or '', 120),
            'profile_id': _clean_text(lead.get('profile_id') or '', 64),
            'profile_name': _clean_text(profile.get('name') or '', 120),
            'task_id': _clean_text(lead.get('task_id') or '', 64),
            'status': '已删除' if is_deleted else _clean_text(lead.get('status') or ('已分析' if has_analysis else '待分析'), 32),
            'grade': _clean_text(decision.get('grade') or '', 32),
            'completeness': completeness,
            'analyzed': has_analysis,
            'reviewed': has_review,
            'verification_allowed': ver_allowed,
            'draft_generated': has_draft,
            'template_id': template_id,
            'analysis_model': _clean_text(analysis.get('model') or lead.get('analysis_model') or '', 64),
            'is_deleted': 1 if is_deleted else 0,
            'discovered_at': discovered_at,
            'analyzed_at': analyzed_at,
            'reviewed_at': reviewed_at,
            'drafted_at': drafted_at,
            'deleted_at': deleted_at,
            'updated_at': updated_at,
            'record_date': record_date,
            'source_type': source_type,
            'source_ref': source_ref,
            'is_backfill': 1 if is_backfill else 0,
            'extra_json': canonical_json({
                'customer_type': _clean_text(lead.get('customer_type'), 64),
                'industry': _clean_text(lead.get('industry'), 120),
                'registry_status': _clean_text(decision.get('registry_status') or lead.get('duplicate'), 160),
            }),
        }

    def _upsert_acquisition_record_conn(self, conn: sqlite3.Connection, rec: Mapping[str, Any]) -> tuple[str, bool]:
        existing = conn.execute(
            'SELECT * FROM acquisition_records WHERE record_id = ?',
            (rec['record_id'],),
        ).fetchone()
        if existing is None:
            conn.execute(
                """INSERT INTO acquisition_records (
                       record_id, lead_id, employee_id, employee_name, domain,
                       company_name, country, profile_id, profile_name, task_id,
                       status, grade, completeness, analyzed, reviewed,
                       verification_allowed, draft_generated, template_id, analysis_model,
                       is_deleted, discovered_at, analyzed_at, reviewed_at, drafted_at,
                       deleted_at, updated_at, record_date, source_type, source_ref,
                       is_backfill, extra_json
                   ) VALUES (
                       ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                   )""",
                (
                    rec['record_id'], rec['lead_id'], rec['employee_id'], rec['employee_name'],
                    rec['domain'], rec['company_name'], rec['country'], rec['profile_id'],
                    rec['profile_name'], rec['task_id'], rec['status'], rec['grade'],
                    rec['completeness'], rec['analyzed'], rec['reviewed'],
                    rec['verification_allowed'], rec['draft_generated'], rec['template_id'],
                    rec['analysis_model'], rec['is_deleted'], rec['discovered_at'],
                    rec['analyzed_at'], rec['reviewed_at'], rec['drafted_at'],
                    rec['deleted_at'], rec['updated_at'], rec['record_date'],
                    rec['source_type'], rec['source_ref'], rec['is_backfill'], rec['extra_json'],
                ),
            )
            return 'inserted', True

        # Merge monotonic progress flags so a tombstone never erases historical analysis/review/draft facts
        analyzed = max(existing['analyzed'], rec['analyzed'])
        reviewed = max(existing['reviewed'], rec['reviewed'])
        draft_generated = max(existing['draft_generated'], rec['draft_generated'])
        is_deleted = max(existing['is_deleted'], rec['is_deleted'])
        discovered_at = existing['discovered_at'] or rec['discovered_at']
        analyzed_at = rec['analyzed_at'] or existing['analyzed_at']
        reviewed_at = rec['reviewed_at'] or existing['reviewed_at']
        drafted_at = rec['drafted_at'] or existing['drafted_at']
        deleted_at = rec['deleted_at'] or existing['deleted_at']
        record_date = existing['record_date'] if existing['record_date'] != 'unknown' else rec['record_date']
        is_backfill = 0 if (existing['is_backfill'] == 0 or rec['is_backfill'] == 0) else 1
        source_type = existing['source_type'] if existing['is_backfill'] == 0 and rec['is_backfill'] == 1 else rec['source_type']

        changed = any([
            existing['analyzed'] != analyzed,
            existing['reviewed'] != reviewed,
            existing['draft_generated'] != draft_generated,
            existing['is_deleted'] != is_deleted,
            existing['status'] != rec['status'],
            existing['grade'] != (rec['grade'] or existing['grade']),
            existing['analyzed_at'] != analyzed_at,
            existing['reviewed_at'] != reviewed_at,
            existing['drafted_at'] != drafted_at,
        ])
        if not changed:
            return 'unchanged', False

        conn.execute(
            """UPDATE acquisition_records SET
                   domain = ?, company_name = ?, country = ?, profile_id = ?,
                   profile_name = ?, task_id = ?, status = ?, grade = ?,
                   completeness = ?, analyzed = ?, reviewed = ?, verification_allowed = ?,
                   draft_generated = ?, template_id = ?, analysis_model = ?, is_deleted = ?,
                   discovered_at = ?, analyzed_at = ?, reviewed_at = ?, drafted_at = ?,
                   deleted_at = ?, updated_at = ?, record_date = ?, source_type = ?,
                   source_ref = ?, is_backfill = ?, extra_json = ?
               WHERE record_id = ?""",
            (
                rec['domain'] or existing['domain'],
                rec['company_name'] or existing['company_name'],
                rec['country'] or existing['country'],
                rec['profile_id'] or existing['profile_id'],
                rec['profile_name'] or existing['profile_name'],
                rec['task_id'] or existing['task_id'],
                rec['status'] or existing['status'],
                rec['grade'] or existing['grade'],
                rec['completeness'] if rec['completeness'] is not None else existing['completeness'],
                analyzed,
                reviewed,
                rec['verification_allowed'] if rec['verification_allowed'] is not None else existing['verification_allowed'],
                draft_generated,
                rec['template_id'] or existing['template_id'],
                rec['analysis_model'] or existing['analysis_model'],
                is_deleted,
                discovered_at,
                analyzed_at,
                reviewed_at,
                drafted_at,
                deleted_at,
                rec['updated_at'] or existing['updated_at'],
                record_date,
                source_type,
                rec['source_ref'],
                is_backfill,
                rec['extra_json'],
                rec['record_id'],
            ),
        )
        return 'updated', True

    def _apply_acquisition_action_conn(self, conn: sqlite3.Connection, payload: Mapping[str, Any]) -> dict[str, Any]:
        user = payload.get('user') or {}
        emp = self._resolve_employee(user)
        action = _clean_text(payload.get('action'), 32)
        lead = payload.get('lead') or {}
        ts = _clean_text(payload.get('occurred_at') or now_iso(), 64)
        rec = self._build_acquisition_record(
            lead,
            emp,
            is_deleted=(action == 'delete'),
            source_type=payload.get('source_type') or 'realtime',
            source_ref=payload.get('source_ref') or 'marketing_service',
            is_backfill=False,
        )
        if not rec:
            return {'recorded': False}
        action_ts = {
            'discover': rec['discovered_at'] or ts,
            'analyze': rec['analyzed_at'] or ts,
            'review': rec['reviewed_at'] or ts,
            'draft': rec['drafted_at'] or ts,
        }.get(action, ts)
        event_id = _clean_text(payload.get('event_id'), 128) or sha256_hex([
            'acquisition', action, rec['record_id'], action_ts,
        ])
        inserted = self._insert_event_conn(conn, {
            'event_id': event_id,
            'module': 'acquisition',
            'action': action,
            'employee_id': emp['employee_id'],
            'employee_name': emp['employee_name'],
            'operator_id': emp['employee_id'],
            'record_id': rec['record_id'],
            'source_type': 'realtime',
            'source_ref': payload.get('source_ref') or 'marketing_service',
            'occurred_at': action_ts,
            'event_date': normalize_date(action_ts),
            'recorded_at': ts,
            'is_backfill': 0,
            'payload': {
                'lead_id': rec['lead_id'],
                'domain': rec['domain'],
                'company_name': rec['company_name'],
                'country': rec['country'],
                'grade': rec['grade'],
                'template_id': rec['template_id'],
            },
        })
        self._upsert_acquisition_record_conn(conn, rec)
        return {'recorded': inserted, 'event_id': event_id, 'record_id': rec['record_id']}

    # ------------------------------------------------------------------
    # Module 5: Private Domain Development
    # ------------------------------------------------------------------
    def _upsert_private_dev_record_conn(self, conn: sqlite3.Connection, rec: Mapping[str, Any]) -> tuple[str, bool]:
        existing = conn.execute(
            'SELECT * FROM private_dev_records WHERE record_id = ?',
            (rec['record_id'],),
        ).fetchone()
        if existing is None:
            conn.execute(
                """INSERT INTO private_dev_records (
                       record_id, customer_id, owner_id, employee_id, employee_name,
                       company_name, country, analyzed, manual_confirmed,
                       status_confirmed, website_confirmed, draft_count,
                       followup_count, synced_followup_count, last_followup_status,
                       last_customer_sync, template_id, analyzed_at, last_confirmed_at,
                       last_drafted_at, last_synced_at, updated_at, record_date,
                       source_type, source_ref, is_backfill, extra_json
                   ) VALUES (
                       ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                   )""",
                (
                    rec['record_id'], rec['customer_id'], rec['owner_id'],
                    rec['employee_id'], rec['employee_name'], rec['company_name'],
                    rec['country'], rec['analyzed'], rec['manual_confirmed'],
                    rec['status_confirmed'], rec['website_confirmed'], rec['draft_count'],
                    rec['followup_count'], rec['synced_followup_count'],
                    rec['last_followup_status'], rec['last_customer_sync'],
                    rec['template_id'], rec['analyzed_at'], rec['last_confirmed_at'],
                    rec['last_drafted_at'], rec['last_synced_at'], rec['updated_at'],
                    rec['record_date'], rec['source_type'], rec['source_ref'],
                    rec['is_backfill'], rec['extra_json'],
                ),
            )
            return 'inserted', True

        analyzed = max(existing['analyzed'], rec['analyzed'])
        manual_confirmed = max(existing['manual_confirmed'], rec['manual_confirmed'])
        status_confirmed = max(existing['status_confirmed'], rec['status_confirmed'])
        website_confirmed = max(existing['website_confirmed'], rec['website_confirmed'])
        draft_count = max(existing['draft_count'], rec['draft_count'])
        followup_count = max(existing['followup_count'], rec['followup_count'])
        synced_followup_count = max(existing['synced_followup_count'], rec['synced_followup_count'])
        analyzed_at = rec['analyzed_at'] or existing['analyzed_at']
        last_confirmed_at = rec['last_confirmed_at'] or existing['last_confirmed_at']
        last_drafted_at = rec['last_drafted_at'] or existing['last_drafted_at']
        last_synced_at = rec['last_synced_at'] or existing['last_synced_at']
        record_date = existing['record_date'] if existing['record_date'] != 'unknown' else rec['record_date']
        is_backfill = 0 if (existing['is_backfill'] == 0 or rec['is_backfill'] == 0) else 1
        source_type = existing['source_type'] if existing['is_backfill'] == 0 and rec['is_backfill'] == 1 else rec['source_type']

        changed = any([
            existing['analyzed'] != analyzed,
            existing['manual_confirmed'] != manual_confirmed,
            existing['status_confirmed'] != status_confirmed,
            existing['website_confirmed'] != website_confirmed,
            existing['last_confirmed_at'] != last_confirmed_at,
            existing['draft_count'] != draft_count,
            existing['followup_count'] != followup_count,
            existing['synced_followup_count'] != synced_followup_count,
            existing['last_followup_status'] != (rec['last_followup_status'] or existing['last_followup_status']),
            existing['analyzed_at'] != analyzed_at,
            existing['last_drafted_at'] != last_drafted_at,
        ])
        if not changed:
            return 'unchanged', False

        conn.execute(
            """UPDATE private_dev_records SET
                   owner_id = ?, company_name = ?, country = ?, analyzed = ?,
                   manual_confirmed = ?, status_confirmed = ?, website_confirmed = ?,
                   draft_count = ?, followup_count = ?, synced_followup_count = ?,
                   last_followup_status = ?, last_customer_sync = ?, template_id = ?,
                   analyzed_at = ?, last_confirmed_at = ?, last_drafted_at = ?,
                   last_synced_at = ?, updated_at = ?, record_date = ?,
                   source_type = ?, source_ref = ?, is_backfill = ?, extra_json = ?
               WHERE record_id = ?""",
            (
                rec['owner_id'] or existing['owner_id'],
                rec['company_name'] or existing['company_name'],
                rec['country'] or existing['country'],
                analyzed,
                manual_confirmed,
                status_confirmed,
                website_confirmed,
                draft_count,
                followup_count,
                synced_followup_count,
                rec['last_followup_status'] or existing['last_followup_status'],
                rec['last_customer_sync'] or existing['last_customer_sync'],
                rec['template_id'] or existing['template_id'],
                analyzed_at,
                last_confirmed_at,
                last_drafted_at,
                last_synced_at,
                rec['updated_at'] or existing['updated_at'],
                record_date,
                source_type,
                rec['source_ref'],
                is_backfill,
                rec['extra_json'],
                rec['record_id'],
            ),
        )
        return 'updated', True

    def _apply_private_dev_action_conn(self, conn: sqlite3.Connection, payload: Mapping[str, Any]) -> dict[str, Any]:
        user = payload.get('user') or {}
        emp = self._resolve_employee(user)
        action = _clean_text(payload.get('action'), 32)
        customer = payload.get('customer') if isinstance(payload.get('customer'), Mapping) else {}
        customer_id = _clean_text(customer.get('id') or payload.get('customer_id'), 120)
        if not customer_id:
            return {'recorded': False}
        owner_id = _clean_text(customer.get('ownerCtId') or payload.get('owner_id'), 64)
        record_id = f"priv:{emp['employee_id']}:{customer_id}"
        ts = _clean_text(payload.get('occurred_at') or now_iso(), 64)
        result = payload.get('result') if isinstance(payload.get('result'), Mapping) else {}
        manual_ver = result.get('manual_verification') if isinstance(result.get('manual_verification'), Mapping) else {}
        strategy = result.get('strategy') if isinstance(result.get('strategy'), Mapping) else {}

        existing = conn.execute('SELECT * FROM private_dev_records WHERE record_id = ?', (record_id,)).fetchone()
        prev_drafts = existing['draft_count'] if existing else 0
        prev_followups = existing['followup_count'] if existing else 0
        prev_synced = existing['synced_followup_count'] if existing else 0

        company_name = _clean_text(customer.get('custName') or result.get('company') or (existing['company_name'] if existing else ''), 240)
        country = _clean_text(customer.get('countryRegion') or result.get('country') or (existing['country'] if existing else ''), 120)
        template_id = _clean_text(result.get('template_id') or strategy.get('template_id') or '', 64)

        events_inserted = []
        if action == 'analyze':
            analyzed_at = _clean_text(result.get('analyzed_at') or ts, 64)
            ev_id = _clean_text(payload.get('event_id'), 128) or sha256_hex(['private_dev:analyze', record_id, analyzed_at])
            if self._insert_event_conn(conn, {
                'event_id': ev_id,
                'module': 'private_dev',
                'action': 'analyze',
                'employee_id': emp['employee_id'],
                'employee_name': emp['employee_name'],
                'operator_id': owner_id or emp['employee_id'],
                'record_id': record_id,
                'source_type': 'realtime',
                'source_ref': 'private_development',
                'occurred_at': analyzed_at,
                'event_date': normalize_date(analyzed_at),
                'recorded_at': ts,
                'is_backfill': 0,
                'payload': {
                    'customer_id': customer_id,
                    'owner_id': owner_id,
                    'company_name': company_name,
                    'country': country,
                    'template_id': template_id,
                },
            }):
                events_inserted.append(ev_id)
            rec = {
                'record_id': record_id,
                'customer_id': customer_id,
                'owner_id': owner_id,
                'employee_id': emp['employee_id'],
                'employee_name': emp['employee_name'],
                'company_name': company_name,
                'country': country,
                'analyzed': 1,
                'manual_confirmed': existing['manual_confirmed'] if existing else 0,
                'status_confirmed': existing['status_confirmed'] if existing else 0,
                'website_confirmed': existing['website_confirmed'] if existing else 0,
                'draft_count': prev_drafts,
                'followup_count': prev_followups,
                'synced_followup_count': prev_synced,
                'last_followup_status': existing['last_followup_status'] if existing else '',
                'last_customer_sync': existing['last_customer_sync'] if existing else '',
                'template_id': template_id,
                'analyzed_at': analyzed_at,
                'last_confirmed_at': existing['last_confirmed_at'] if existing else '',
                'last_drafted_at': existing['last_drafted_at'] if existing else '',
                'last_synced_at': existing['last_synced_at'] if existing else '',
                'updated_at': ts,
                'record_date': normalize_date(analyzed_at),
                'source_type': 'realtime',
                'source_ref': 'private_development',
                'is_backfill': 0,
                'extra_json': canonical_json({'owner_id': owner_id}),
            }
            self._upsert_private_dev_record_conn(conn, rec)
        elif action in ('confirm', 'draft'):
            store_event_id = _clean_text(result.get('event_id') or payload.get('store_event_id') or uuid.uuid4().hex, 64)
            sync_status = _clean_text(result.get('sync_status') or result.get('followup_status') or 'pending', 32)
            # 1) Manual confirmation event
            confirmation_id = _clean_text(payload.get('event_id'), 64) or store_event_id
            ev_confirm = sha256_hex(['private_dev:confirm', record_id, confirmation_id])
            if self._insert_event_conn(conn, {
                'event_id': ev_confirm,
                'module': 'private_dev',
                'action': 'confirm',
                'employee_id': emp['employee_id'],
                'employee_name': emp['employee_name'],
                'operator_id': owner_id or emp['employee_id'],
                'record_id': record_id,
                'source_type': 'realtime',
                'source_ref': 'private_development',
                'occurred_at': ts,
                'event_date': normalize_date(ts),
                'recorded_at': ts,
                'is_backfill': 0,
                'payload': {
                    'customer_id': customer_id,
                    'owner_id': owner_id,
                    'company_name': company_name,
                    'status_confirmed': bool(manual_ver.get('status_confirmed')),
                    'website_confirmed': bool(manual_ver.get('website_confirmed')),
                    'confirmation_id': confirmation_id,
                    'store_event_id': store_event_id if action == 'draft' else '',
                },
            }):
                events_inserted.append(ev_confirm)
            if action == 'confirm':
                if events_inserted:
                    rec = dict(existing) if existing else {
                        'record_id': record_id, 'customer_id': customer_id, 'owner_id': owner_id,
                        'employee_id': emp['employee_id'], 'employee_name': emp['employee_name'],
                        'company_name': company_name, 'country': country, 'analyzed': 1,
                        'draft_count': 0, 'followup_count': 0, 'synced_followup_count': 0,
                        'last_followup_status': '', 'last_customer_sync': '', 'template_id': '',
                        'analyzed_at': '', 'last_drafted_at': '', 'last_synced_at': '',
                        'record_date': normalize_date(ts), 'extra_json': '{}',
                    }
                    rec.update(manual_confirmed=1, status_confirmed=int(bool(manual_ver.get('status_confirmed'))),
                               website_confirmed=int(bool(manual_ver.get('website_confirmed'))),
                               last_confirmed_at=ts, updated_at=ts, source_type='realtime',
                               source_ref='private_development', is_backfill=0)
                    self._upsert_private_dev_record_conn(conn, rec)
                return {'recorded': bool(events_inserted), 'event_ids': events_inserted}
            # 2) Draft generated event
            ev_draft = sha256_hex(['private_dev:draft', record_id, store_event_id])
            draft_new = self._insert_event_conn(conn, {
                'event_id': ev_draft,
                'module': 'private_dev',
                'action': 'draft',
                'employee_id': emp['employee_id'],
                'employee_name': emp['employee_name'],
                'operator_id': owner_id or emp['employee_id'],
                'record_id': record_id,
                'source_type': 'realtime',
                'source_ref': 'private_development',
                'occurred_at': ts,
                'event_date': normalize_date(ts),
                'recorded_at': ts,
                'is_backfill': 0,
                'payload': {
                    'customer_id': customer_id,
                    'owner_id': owner_id,
                    'company_name': company_name,
                    'template_id': template_id,
                    'store_event_id': store_event_id,
                },
            })
            if draft_new:
                events_inserted.append(ev_draft)
            # 3) Confirmed follow-up operation event
            ev_followup = sha256_hex(['private_dev:followup_sync', record_id, store_event_id, sync_status])
            followup_new = self._insert_event_conn(conn, {
                'event_id': ev_followup,
                'module': 'private_dev',
                'action': 'followup_sync',
                'employee_id': emp['employee_id'],
                'employee_name': emp['employee_name'],
                'operator_id': owner_id or emp['employee_id'],
                'record_id': record_id,
                'source_type': 'realtime',
                'source_ref': 'private_development',
                'occurred_at': ts,
                'event_date': normalize_date(ts),
                'recorded_at': ts,
                'is_backfill': 0,
                'payload': {
                    'customer_id': customer_id,
                    'owner_id': owner_id,
                    'company_name': company_name,
                    'store_event_id': store_event_id,
                    'sync_status': sync_status,
                },
            })
            if followup_new:
                events_inserted.append(ev_followup)
            rec = {
                'record_id': record_id,
                'customer_id': customer_id,
                'owner_id': owner_id,
                'employee_id': emp['employee_id'],
                'employee_name': emp['employee_name'],
                'company_name': company_name,
                'country': country,
                'analyzed': 1,
                'manual_confirmed': 1,
                'status_confirmed': 1 if manual_ver.get('status_confirmed') else 0,
                'website_confirmed': 1 if manual_ver.get('website_confirmed') else 0,
                'draft_count': prev_drafts + (1 if draft_new else 0),
                'followup_count': prev_followups + (1 if draft_new else 0),
                'synced_followup_count': prev_synced + (1 if (followup_new and sync_status == 'synced') else 0),
                'last_followup_status': sync_status,
                'last_customer_sync': _clean_text(result.get('customer_sync') or '', 32),
                'template_id': template_id,
                'analyzed_at': existing['analyzed_at'] if existing else '',
                'last_confirmed_at': ts if ev_confirm in events_inserted or not existing else existing['last_confirmed_at'],
                'last_drafted_at': ts,
                'last_synced_at': ts if sync_status == 'synced' else (existing['last_synced_at'] if existing else ''),
                'updated_at': ts,
                'record_date': normalize_date(ts),
                'source_type': 'realtime',
                'source_ref': 'private_development',
                'is_backfill': 0,
                'extra_json': canonical_json({'last_event_id': store_event_id}),
            }
            self._upsert_private_dev_record_conn(conn, rec)
        elif action == 'sync':
            store_event_id = _clean_text(payload.get('store_event_id') or '', 64)
            sync_status = _clean_text(result.get('followup_status') or result.get('status') or 'pending', 32)
            ev_followup = _clean_text(payload.get('event_id'), 128) or sha256_hex([
                'private_dev:followup_sync', record_id, store_event_id, sync_status, ts[:16],
            ])
            followup_new = self._insert_event_conn(conn, {
                'event_id': ev_followup,
                'module': 'private_dev',
                'action': 'followup_sync',
                'employee_id': emp['employee_id'],
                'employee_name': emp['employee_name'],
                'operator_id': owner_id or emp['employee_id'],
                'record_id': record_id,
                'source_type': 'realtime',
                'source_ref': 'private_development',
                'occurred_at': ts,
                'event_date': normalize_date(ts),
                'recorded_at': ts,
                'is_backfill': 0,
                'payload': {
                    'customer_id': customer_id,
                    'owner_id': owner_id,
                    'company_name': company_name,
                    'store_event_id': store_event_id,
                    'sync_status': sync_status,
                },
            })
            if followup_new:
                events_inserted.append(ev_followup)
            was_already_synced = (existing and existing['last_followup_status'] == 'synced')
            rec = {
                'record_id': record_id,
                'customer_id': customer_id,
                'owner_id': owner_id,
                'employee_id': emp['employee_id'],
                'employee_name': emp['employee_name'],
                'company_name': company_name,
                'country': country,
                'analyzed': existing['analyzed'] if existing else 1,
                'manual_confirmed': existing['manual_confirmed'] if existing else 1,
                'status_confirmed': existing['status_confirmed'] if existing else 0,
                'website_confirmed': existing['website_confirmed'] if existing else 0,
                'draft_count': max(1, prev_drafts),
                'followup_count': max(1, prev_followups),
                'synced_followup_count': prev_synced + (1 if (followup_new and sync_status == 'synced' and not was_already_synced) else 0),
                'last_followup_status': sync_status,
                'last_customer_sync': existing['last_customer_sync'] if existing else '',
                'template_id': existing['template_id'] if existing else '',
                'analyzed_at': existing['analyzed_at'] if existing else '',
                'last_confirmed_at': existing['last_confirmed_at'] if existing else '',
                'last_drafted_at': existing['last_drafted_at'] if existing else '',
                'last_synced_at': ts if sync_status == 'synced' else (existing['last_synced_at'] if existing else ''),
                'updated_at': ts,
                'record_date': normalize_date(ts),
                'source_type': 'realtime',
                'source_ref': 'private_development',
                'is_backfill': 0,
                'extra_json': canonical_json({'last_event_id': store_event_id}),
            }
            self._upsert_private_dev_record_conn(conn, rec)
        return {'recorded': bool(events_inserted), 'event_ids': events_inserted, 'record_id': record_id}

    # ------------------------------------------------------------------
    # Module 6: Email Generator
    # ------------------------------------------------------------------
    def _apply_email_action_conn(self, conn: sqlite3.Connection, payload: Mapping[str, Any]) -> dict[str, Any]:
        fmt = _clean_text(payload.get('format') or payload.get('action') or '', 32).lower()
        # Real-time page previews and input changes are NEVER counted as formal outputs.
        if fmt in ('', 'preview', 'bootstrap', 'products'):
            return {'recorded': False, 'ignored_preview': True}
        action_map = {
            'html': 'html_copy',
            'html_copy': 'html_copy',
            'copy_html': 'html_copy',
            'copy_rich': 'html_copy',
            'eml': 'eml_export',
            'eml_export': 'eml_export',
            'png': 'png_export',
            'png_export': 'png_export',
        }
        action = action_map.get(fmt)
        if not action or payload.get('source_type') != 'client_report':
            return {'recorded': False}

        user = payload.get('user') or {}
        emp = self._resolve_employee(user)
        req = payload.get('request') if isinstance(payload.get('request'), Mapping) else {}
        prepared = payload.get('prepared') if isinstance(payload.get('prepared'), Mapping) else {}
        ts = _clean_text(payload.get('occurred_at') or now_iso(), 64)
        source_type = _clean_text(payload.get('source_type') or 'realtime', 32)

        salesperson_id = _clean_text(req.get('salesperson_id') or payload.get('salesperson_id') or emp['employee_id'], 64).casefold()
        salesperson_key = _clean_text(prepared.get('salespersonKey') or payload.get('salesperson_key') or '', 64)
        template_id = _clean_text(req.get('template_id') or prepared.get('templateId') or payload.get('template_id') or '', 64)
        content = req.get('content') if isinstance(req.get('content'), Mapping) else {}
        client_info = content.get('client') if isinstance(content.get('client'), Mapping) else (prepared.get('client') if isinstance(prepared.get('client'), Mapping) else {})

        subject = _clean_text(content.get('subject') or prepared.get('subject') or payload.get('subject') or '', 500)
        customer_company = _clean_text(client_info.get('company') or payload.get('customer_company') or '', 240)
        customer_contact = _clean_text(client_info.get('contact') or payload.get('customer_contact') or '', 120)
        customer_market = _clean_text(client_info.get('market') or payload.get('customer_market') or '', 120)

        raw_products = req.get('products') or prepared.get('products') or payload.get('products') or []
        models = []
        product_sig = []
        if isinstance(raw_products, list):
            for p in raw_products:
                if isinstance(p, Mapping):
                    m = _clean_text(p.get('model'), 120)
                    if m:
                        models.append(m)
                        product_sig.append({
                            'brand': _clean_text(p.get('brand'), 64),
                            'model': m,
                            'price': str(p.get('unit_price_override') if 'unit_price_override' in p else p.get('price', '')),
                            'desc': _clean_text(p.get('description_override') or p.get('descriptionOverride') or '', 200),
                        })
                elif isinstance(p, str) and p.strip():
                    models.append(p.strip())
                    product_sig.append({'model': p.strip()})

        body_sig = {k: _clean_text(content.get(k) or prepared.get(k) or '', 500)
                    for k in ('subject', 'intro', 'fit_reason', 'closing', 'next_step', 'hero_title', 'cta_url')}
        # Keep legacy prepare-based record counters separate from confirmed outputs.
        work_signature = sha256_hex({
            'source': EMAIL_COMPLETION_SOURCE,
            'employee_id': emp['employee_id'],
            'salesperson_id': salesperson_id,
            'template_id': template_id,
            'company': customer_company,
            'contact': customer_contact,
            'market': customer_market,
            'products': product_sig,
            'body': body_sig,
        })
        record_id = f'email:{work_signature}'

        explicit_event_id = _clean_text(payload.get('event_id'), 128)
        if not explicit_event_id:
            return {'recorded': False}
        event_id = sha256_hex(['email', emp['employee_id'], action, explicit_event_id])

        inserted = self._insert_event_conn(conn, {
            'event_id': event_id,
            'module': 'email',
            'action': action,
            'employee_id': emp['employee_id'],
            'employee_name': emp['employee_name'],
            'operator_id': salesperson_id or emp['employee_id'],
            'record_id': record_id,
            'source_type': source_type,
            'source_ref': EMAIL_COMPLETION_SOURCE,
            'occurred_at': ts,
            'event_date': normalize_date(ts),
            'recorded_at': ts,
            'is_backfill': 0,
            'payload': {
                'work_signature': work_signature,
                'template_id': template_id,
                'salesperson_id': salesperson_id,
                'subject': subject,
                'customer_company': customer_company,
                'customer_market': customer_market,
                'models': models,
                'action': action,
            },
        })

        existing = conn.execute('SELECT * FROM email_records WHERE record_id = ?', (record_id,)).fetchone()
        inc_html = 1 if (inserted and action == 'html_copy') else 0
        inc_eml = 1 if (inserted and action == 'eml_export') else 0
        inc_png = 1 if (inserted and action == 'png_export') else 0
        inc_total = inc_html + inc_eml + inc_png

        if existing is None and inserted:
            conn.execute(
                """INSERT INTO email_records (
                       record_id, work_signature, employee_id, employee_name,
                       salesperson_id, salesperson_key, template_id, subject,
                       customer_company, customer_contact, customer_market,
                       models_json, model_count, html_copy_count, eml_export_count,
                       png_export_count, total_output_count, first_output_format,
                       last_output_format, created_at, updated_at, record_date,
                       source_type, source_ref, is_backfill, extra_json
                   ) VALUES (
                       ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                   )""",
                (
                    record_id, work_signature, emp['employee_id'], emp['employee_name'],
                    salesperson_id, salesperson_key, template_id, subject,
                    customer_company, customer_contact, customer_market,
                    canonical_json(models), len(models),
                    max(1 if action == 'html_copy' else 0, inc_html),
                    max(1 if action == 'eml_export' else 0, inc_eml),
                    max(1 if action == 'png_export' else 0, inc_png),
                    max(1, inc_total),
                    action, action, ts, ts, normalize_date(ts),
                    source_type, EMAIL_COMPLETION_SOURCE, 0,
                    canonical_json({'compatibility_mode': bool(content.get('compatibility_mode'))}),
                ),
            )
        elif inserted:
            conn.execute(
                """UPDATE email_records SET
                       html_copy_count = html_copy_count + ?,
                       eml_export_count = eml_export_count + ?,
                       png_export_count = png_export_count + ?,
                       total_output_count = total_output_count + ?,
                       last_output_format = ?,
                       updated_at = ?
                   WHERE record_id = ?""",
                (inc_html, inc_eml, inc_png, inc_total, action, ts, record_id),
            )
        return {'recorded': inserted, 'event_id': event_id, 'record_id': record_id, 'work_signature': work_signature}

    # ------------------------------------------------------------------
    # Client Lightweight Event Reporting & WhatsApp Reserved Hook
    # ------------------------------------------------------------------
    def _apply_client_events_conn(self, conn: sqlite3.Connection, payload: Mapping[str, Any]) -> dict[str, Any]:
        user = payload.get('user') or {}
        events = payload.get('events') or []
        if not isinstance(events, list) or len(events) > 100:
            raise ValueError('上报事件列表格式或数量无效')
        accepted = []
        duplicates = []
        for item in events:
            if not isinstance(item, Mapping):
                continue
            mod = MODULE_ALIASES.get(str(item.get('module') or '').strip().lower(), '')
            action = _clean_text(item.get('action'), 64).lower()
            ev_id = _clean_text(item.get('event_id'), 128)
            if not mod or not action or not ev_id or len(ev_id) < 8:
                continue
            # Never trust client-reported employee identity; bind strictly to authenticated session user
            data = dict(item.get('data') if isinstance(item.get('data'), Mapping) else item)
            data['user'] = user
            data['event_id'] = ev_id
            data['source_type'] = 'client_report'
            data['occurred_at'] = _clean_text(item.get('occurred_at') or now_iso(), 64)
            if mod == 'cipl' and action in ('generate', 'archive'):
                if not PermissionChecker(user).can(CIPL_GENERATE):
                    duplicates.append(ev_id)
                    continue
                data.update(action=action, archive_id='', archive_location='local',
                            archive_status=data.get('archive_status') if action == 'archive' else '')
                res = self._apply_cipl_generate_conn(conn, data)
            elif mod == 'email':
                checker = PermissionChecker(user)
                if not (checker.can(TAB_EMAIL) and checker.can(EMAIL_EXPORT)):
                    duplicates.append(ev_id)
                    continue
                data['format'] = action
                res = self._apply_email_action_conn(conn, data)
            elif mod == 'quotation':
                res = self._apply_quotation_save_conn(conn, data)
            elif mod == 'pi':
                res = self._apply_pi_save_conn(conn, data)
            elif mod == 'acquisition':
                data['action'] = action
                res = self._apply_acquisition_action_conn(conn, data)
            elif mod == 'private_dev':
                data['action'] = action
                res = self._apply_private_dev_action_conn(conn, data)
            else:
                continue
            if res.get('recorded'):
                accepted.append(ev_id)
            else:
                duplicates.append(ev_id)
        return {'accepted': accepted, 'duplicates': duplicates, 'accepted_count': len(accepted), 'duplicate_count': len(duplicates)}

    def _apply_whatsapp_summary_conn(self, conn: sqlite3.Connection, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Reserved summary ingestion capability for WhatsApp stats.
        Strictly rejects raw chat text messages to comply with Constraint 6.
        """
        summary = payload.get('summary') if isinstance(payload.get('summary'), Mapping) else {}
        forbidden_keys = {'messages', 'raw_text', 'chat_log', 'content', 'body', 'transcript'}
        if any(k in summary for k in forbidden_keys):
            raise ValueError('分析库禁止写入 WhatsApp 聊天原文，仅允许汇总统计指标')
        emp = self._resolve_employee(payload.get('employee_id') or payload.get('user'))
        stat_date = normalize_date(payload.get('stat_date') or now_iso())
        safe_summary = {
            k: int(v) for k, v in summary.items()
            if k in ('contact_count', 'inbound_count', 'outbound_count', 'replied_customer_count', 'active_session_count')
            and isinstance(v, int) and not isinstance(v, bool) and v >= 0
        }
        conn.execute(
            """INSERT INTO employee_daily_stats (stat_date, employee_id, employee_name, department_id, region, whatsapp_summary_json, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(stat_date, employee_id) DO UPDATE SET
                   whatsapp_summary_json = excluded.whatsapp_summary_json,
                   updated_at = excluded.updated_at""",
            (stat_date, emp['employee_id'], emp['employee_name'], emp['department_id'], emp['region'], canonical_json(safe_summary), now_iso()),
        )
        return {'updated': True, 'employee_id': emp['employee_id'], 'stat_date': stat_date, 'whatsapp_summary': safe_summary}

    # ------------------------------------------------------------------
    # Public Server-side Capture Hooks (Never raise to business callers)
    # ------------------------------------------------------------------
    def record_document_write(
        self,
        user: Mapping[str, Any],
        kind: str,
        indexed_before: Mapping[str, Mapping[str, Any]],
        replacement_rows: Iterable[Mapping[str, Any]],
        *,
        operation_id: str = '',
    ) -> None:
        if kind not in ('quotations', 'orders'):
            return
        try:
            ts = now_iso()
            for row in replacement_rows:
                if not isinstance(row, Mapping):
                    continue
                doc_no = document_number(dict(row), kind)
                if not doc_no:
                    continue
                identity = number_key(doc_no, kind)
                before = indexed_before.get(identity)
                if before is not None:
                    # Skip unchanged rows in a full collection snapshot save
                    if (
                        source_revision(dict(before)) == source_revision(dict(row))
                        and before.get('status') == row.get('status')
                    ):
                        continue
                op_type = 'quotation_save' if kind == 'quotations' else 'pi_save'
                self._execute_safe(op_type, {
                    'user': dict(user),
                    'before': dict(before) if before is not None else None,
                    'after': dict(row),
                    'occurred_at': ts,
                    'operation_id': operation_id,
                    'source_type': 'realtime',
                })
        except Exception:
            pass

    def record_cipl_archive(
        self,
        user: Mapping[str, Any],
        orders: list[Mapping[str, Any]],
        primary_key: str,
        archive_id: str,
        operation_id: str = '',
    ) -> None:
        try:
            if not orders:
                return
            primary_order = next(
                (r for r in orders if number_key(document_number(dict(r), 'orders'), 'orders') == primary_key),
                orders[0],
            )
            invoice_no = document_number(dict(primary_order), 'orders')
            buyer = primary_order.get('buyer') if isinstance(primary_order.get('buyer'), Mapping) else {}
            bank = primary_order.get('bank') if isinstance(primary_order.get('bank'), Mapping) else {}
            source_pi_ids = []
            source_inv_nos = []
            all_models = []
            seen_models = set()
            total_amount = 0.0
            has_amount = False
            total_qty = 0.0
            item_count = 0
            for o in orders:
                inv = document_number(dict(o), 'orders')
                if inv and inv not in source_inv_nos:
                    source_inv_nos.append(inv)
                pid = _clean_text(o.get('pi_id') or o.get('order_id') or (f'PI_{inv}' if inv else ''), 120)
                if pid and pid not in source_pi_ids:
                    source_pi_ids.append(pid)
                amt = _order_total_amount(o)
                if amt is not None:
                    total_amount += amt
                    has_amount = True
                models, icount, oqty = _extract_models(o.get('products'))
                item_count += icount
                if oqty is not None:
                    total_qty += oqty
                for m in models:
                    if m.upper() not in seen_models:
                        seen_models.add(m.upper())
                        all_models.append(m)
            self._execute_safe('cipl_generate', {
                'user': dict(user),
                'event_id': sha256_hex(['cipl:archive', archive_id]),
                'operation_id': operation_id,
                'archive_id': archive_id,
                'archive_status': 'succeeded' if operation_id else '',
                'archive_location': 'server',
                'invoice_no': invoice_no,
                'order_id': f'CIPL_{invoice_no}',
                'source_pi_ids': source_pi_ids,
                'source_invoice_nos': source_inv_nos,
                'customer_id': _clean_text(buyer.get('customer_id') or buyer.get('bill_code') or '', 120),
                'customer_name': _clean_text(buyer.get('company_name') or '', 240),
                'currency': _clean_text(primary_order.get('currency_code') or bank.get('currency_code') or 'USD', 16),
                'total_amount': round(total_amount, 2) if has_amount else None,
                'models': all_models,
                'item_count': item_count,
                'total_qty': round(total_qty, 4) if total_qty > 0 else None,
                'occurred_at': now_iso(),
                'source_type': 'realtime',
                'source_ref': 'cipl_archives.json',
            })
        except Exception:
            pass

    def record_acquisition_action(
        self,
        user: Mapping[str, Any],
        action: str,
        lead: Mapping[str, Any],
        *,
        event_id: str = '',
    ) -> None:
        try:
            self._execute_safe('acquisition_action', {
                'user': dict(user),
                'action': action,
                'lead': deepcopy(dict(lead)),
                'event_id': event_id,
                'occurred_at': now_iso(),
                'source_type': 'realtime',
                'source_ref': 'marketing_service',
            })
        except Exception:
            pass

    def record_private_dev_action(
        self,
        user: Mapping[str, Any],
        action: str,
        customer: Mapping[str, Any],
        result: Mapping[str, Any] | None = None,
        *,
        store_event_id: str = '',
        event_id: str = '',
    ) -> bool:
        try:
            return self._execute_safe('private_dev_action', {
                'user': dict(user),
                'action': action,
                'customer': deepcopy(dict(customer)),
                'result': deepcopy(dict(result or {})),
                'store_event_id': store_event_id,
                'event_id': event_id,
                'occurred_at': now_iso(),
                'source_type': 'realtime',
                'source_ref': 'private_development',
            })
        except Exception:
            return False

    def report_client_events(self, user: Mapping[str, Any], body: Mapping[str, Any]) -> dict[str, Any]:
        events = body.get('events')
        if not isinstance(events, list):
            if isinstance(body.get('event'), Mapping):
                events = [body['event']]
            elif 'module' in body and 'action' in body and 'event_id' in body:
                events = [body]
            else:
                raise ValueError('缺少有效的 events 列表')
        if len(events) > 100:
            raise ValueError('单次上报事件数量不能超过 100 条')
        payload = {'user': dict(user), 'events': deepcopy(events)}
        try:
            self.flush_spool()
            with self._lock:
                return self._apply_operation_direct('client_events', payload, recompute=True)
        except sqlite3.Error:
            if not self._spool_operation('client_events', payload):
                from controlled.authority import reject
                reject('storage', '统计事件未能保存，请重试')
            ev_ids = [str(e.get('event_id')) for e in events if isinstance(e, Mapping) and e.get('event_id')]
            return {
                'accepted': ev_ids,
                'duplicates': [],
                'accepted_count': len(ev_ids),
                'duplicate_count': 0,
                'spooled': True,
            }

    # ------------------------------------------------------------------
    # Historical Data Backfill & Reconciliation
    # ------------------------------------------------------------------
    def ensure_backfilled(self) -> None:
        if self._backfilled_once:
            return
        try:
            self.backfill_all()
            self._backfilled_once = True
        except Exception:
            pass

    def backfill_all(self) -> dict[str, Any]:
        """Idempotently backfill historical records from existing JSON and per-account SQLite files.

        Never modifies original files. Distinguishes historical backfill from realtime capture.
        Keeps missing fields as unknown/empty without fabricating historical events.
        Returns before/after reconciliation metrics per source and overall.
        """
        self._ensure_schema()
        self.flush_spool()
        directory = self._employee_directory()
        hash_map = self._hash_to_employee_map(directory)
        sources_report: dict[str, Any] = {}

        with self._lock:
            with self.connect() as conn:
                before_totals = self._table_counts_conn(conn)

                # 1. Backfill quotations.json
                q_path = self.data_dir / 'quotations.json'
                sources_report['quotations'] = self._backfill_quotations_conn(conn, q_path)

                # 2. Backfill order.json (PI & any CIPL merged records)
                o_path = self.data_dir / 'order.json'
                sources_report['orders'] = self._backfill_orders_conn(conn, o_path)

                # 3. Backfill cipl_archives.json
                c_path = self.data_dir / 'cipl_archives.json'
                sources_report['cipl_archives'] = self._backfill_cipl_archives_conn(conn, c_path, o_path)

                # 4. Backfill per-account marketing/<hash>/acquisition.sqlite3
                sources_report['acquisition'] = self._backfill_acquisition_dbs_conn(conn, hash_map)

                # 5. Backfill per-account private_development/<hash>/research.sqlite3
                sources_report['private_dev'] = self._backfill_private_dev_dbs_conn(conn, hash_map)

                # Recompute daily aggregations
                self._recompute_daily_stats_conn(conn)

                after_totals = self._table_counts_conn(conn)
                summary = {
                    'synced_at': now_iso(),
                    'before_totals': before_totals,
                    'after_totals': after_totals,
                    'sources': sources_report,
                    'reconciled': all(s.get('reconciled', True) for s in sources_report.values()),
                }
                conn.execute(
                    """INSERT OR REPLACE INTO analytics_sync_state (
                           sync_key, source_type, source_path, source_hash, status,
                           source_count, imported_count, updated_count, skipped_count,
                           reconciliation_json, last_synced_at, error_message
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        'last_full_backfill',
                        'all',
                        str(self.data_dir),
                        '',
                        'ok' if summary['reconciled'] else 'warning',
                        sum(s.get('source_count', 0) for s in sources_report.values()),
                        sum(s.get('inserted_count', 0) for s in sources_report.values()),
                        sum(s.get('updated_count', 0) for s in sources_report.values()),
                        sum(s.get('skipped_count', 0) for s in sources_report.values()),
                        canonical_json(summary),
                        summary['synced_at'],
                        '',
                    ),
                )
            self._backfilled_once = True
            return summary

    def _table_counts_conn(self, conn: sqlite3.Connection) -> dict[str, int]:
        return {
            'work_events': conn.execute('SELECT COUNT(*) FROM work_events').fetchone()[0],
            'work_events_backfill': conn.execute('SELECT COUNT(*) FROM work_events WHERE is_backfill = 1').fetchone()[0],
            'work_events_realtime': conn.execute('SELECT COUNT(*) FROM work_events WHERE is_backfill = 0').fetchone()[0],
            'document_records': conn.execute('SELECT COUNT(*) FROM document_records').fetchone()[0],
            'quotation_records': conn.execute("SELECT COUNT(*) FROM document_records WHERE doc_type = 'quotation'").fetchone()[0],
            'pi_records': conn.execute("SELECT COUNT(*) FROM document_records WHERE doc_type = 'pi'").fetchone()[0],
            'cipl_records': conn.execute("SELECT COUNT(*) FROM document_records WHERE doc_type = 'cipl'").fetchone()[0],
            'acquisition_records': conn.execute('SELECT COUNT(*) FROM acquisition_records').fetchone()[0],
            'private_dev_records': conn.execute('SELECT COUNT(*) FROM private_dev_records').fetchone()[0],
            'email_records': conn.execute('SELECT COUNT(*) FROM email_records').fetchone()[0],
            'employee_daily_stats': conn.execute('SELECT COUNT(*) FROM employee_daily_stats').fetchone()[0],
        }

    def _backfill_quotations_conn(self, conn: sqlite3.Connection, path: Path) -> dict[str, Any]:
        before_count = conn.execute("SELECT COUNT(*) FROM document_records WHERE doc_type = 'quotation'").fetchone()[0]
        if not path.is_file():
            return {
                'exists': False, 'source_count': 0, 'before_count': before_count,
                'inserted_count': 0, 'updated_count': 0, 'unchanged_count': 0, 'skipped_count': 0,
                'after_count': before_count, 'reconciled': True,
            }
        raw_bytes = path.read_bytes()
        file_hash = sha256_hex(raw_bytes)
        data = json.loads(raw_bytes.decode('utf-8'))
        rows = data.get('quotations') if isinstance(data, Mapping) and isinstance(data.get('quotations'), list) else []
        inserted = updated = unchanged = skipped = 0
        seen_keys = set()
        for row in rows:
            if not isinstance(row, Mapping):
                skipped += 1
                continue
            rec = self._build_quotation_record(
                row, source_type='backfill', source_ref='quotations.json', is_backfill=True
            )
            if not rec or rec['record_id'] in seen_keys:
                skipped += 1
                continue
            seen_keys.add(rec['record_id'])
            status, _ = self._upsert_document_record_conn(conn, rec, increment_version=False)
            if status == 'inserted':
                inserted += 1
            elif status == 'updated':
                updated += 1
            else:
                unchanged += 1
        after_count = conn.execute("SELECT COUNT(*) FROM document_records WHERE doc_type = 'quotation'").fetchone()[0]
        report = {
            'exists': True,
            'source_path': 'quotations.json',
            'source_hash': file_hash,
            'source_count': len(rows),
            'valid_unique_source_count': len(seen_keys),
            'before_count': before_count,
            'inserted_count': inserted,
            'updated_count': updated,
            'unchanged_count': unchanged,
            'skipped_count': skipped,
            'after_count': after_count,
            'reconciled': after_count >= len(seen_keys),
        }
        conn.execute(
            """INSERT OR REPLACE INTO analytics_sync_state VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ('backfill:quotations.json', 'json', 'quotations.json', file_hash, 'ok',
             len(rows), inserted, updated, skipped, canonical_json(report), now_iso(), ''),
        )
        return report

    def _backfill_orders_conn(self, conn: sqlite3.Connection, path: Path) -> dict[str, Any]:
        before_count = conn.execute("SELECT COUNT(*) FROM document_records WHERE doc_type IN ('pi', 'cipl')").fetchone()[0]
        if not path.is_file():
            return {
                'exists': False, 'source_count': 0, 'before_count': before_count,
                'inserted_count': 0, 'updated_count': 0, 'unchanged_count': 0, 'skipped_count': 0,
                'after_count': before_count, 'reconciled': True,
            }
        raw_bytes = path.read_bytes()
        file_hash = sha256_hex(raw_bytes)
        data = json.loads(raw_bytes.decode('utf-8'))
        rows = data.get('orders') if isinstance(data, Mapping) and isinstance(data.get('orders'), list) else []
        inserted = updated = unchanged = skipped = 0
        seen_keys = set()
        for row in rows:
            if not isinstance(row, Mapping):
                skipped += 1
                continue
            rec = self._build_pi_record(
                row, source_type='backfill', source_ref='order.json', is_backfill=True
            )
            if not rec or rec['record_id'] in seen_keys:
                skipped += 1
                continue
            seen_keys.add(rec['record_id'])
            status, _ = self._upsert_document_record_conn(conn, rec, increment_version=False)
            if status == 'inserted':
                inserted += 1
            elif status == 'updated':
                updated += 1
            else:
                unchanged += 1
        after_count = conn.execute("SELECT COUNT(*) FROM document_records WHERE doc_type IN ('pi', 'cipl')").fetchone()[0]
        report = {
            'exists': True,
            'source_path': 'order.json',
            'source_hash': file_hash,
            'source_count': len(rows),
            'valid_unique_source_count': len(seen_keys),
            'before_count': before_count,
            'inserted_count': inserted,
            'updated_count': updated,
            'unchanged_count': unchanged,
            'skipped_count': skipped,
            'after_count': after_count,
            'reconciled': after_count >= len(seen_keys),
        }
        conn.execute(
            """INSERT OR REPLACE INTO analytics_sync_state VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ('backfill:order.json', 'json', 'order.json', file_hash, 'ok',
             len(rows), inserted, updated, skipped, canonical_json(report), now_iso(), ''),
        )
        return report

    def _backfill_cipl_archives_conn(self, conn: sqlite3.Connection, path: Path, orders_path: Path) -> dict[str, Any]:
        before_count = conn.execute("SELECT COUNT(*) FROM document_records WHERE doc_type = 'cipl'").fetchone()[0]
        if not path.is_file():
            return {
                'exists': False, 'source_count': 0, 'before_count': before_count,
                'inserted_count': 0, 'updated_count': 0, 'unchanged_count': 0, 'skipped_count': 0,
                'after_count': before_count, 'reconciled': True,
            }
        raw_bytes = path.read_bytes()
        file_hash = sha256_hex(raw_bytes)
        data = json.loads(raw_bytes.decode('utf-8'))
        archives = data.get('archives') if isinstance(data, Mapping) and isinstance(data.get('archives'), list) else []
        order_lookup: dict[str, Mapping[str, Any]] = {}
        if orders_path.is_file():
            try:
                odata = json.loads(orders_path.read_text(encoding='utf-8'))
                for o in (odata.get('orders') or []):
                    if isinstance(o, Mapping):
                        no = document_number(dict(o), 'orders')
                        if no:
                            order_lookup[number_key(no, 'orders')] = o
            except Exception:
                pass
        inserted = updated = unchanged = skipped = 0
        seen_keys = set()
        for row in archives:
            if not isinstance(row, Mapping) or not row.get('primary'):
                skipped += 1
                continue
            primary_key = str(row['primary']).strip()
            record_id = f'cipl:{primary_key}'
            if record_id in seen_keys:
                skipped += 1
                continue
            seen_keys.add(record_id)
            emp = self._resolve_employee(row.get('created_by') or 'unknown')
            sources = row.get('sources') if isinstance(row.get('sources'), list) else []
            source_inv_nos = []
            source_pi_ids = []
            models = []
            seen_m = set()
            total_amount = 0.0
            has_amount = False
            customer_id = ''
            customer_name = ''
            currency = 'USD'
            primary_doc_no = primary_key
            for s in sources:
                if not isinstance(s, Mapping) or not s.get('number'):
                    continue
                s_num = str(s['number'])
                matched_order = order_lookup.get(s_num)
                if matched_order:
                    real_no = document_number(dict(matched_order), 'orders') or s_num
                    if s_num == primary_key:
                        primary_doc_no = real_no
                    source_inv_nos.append(real_no)
                    source_pi_ids.append(_clean_text(matched_order.get('pi_id') or matched_order.get('order_id') or f'PI_{real_no}', 120))
                    buyer = matched_order.get('buyer') if isinstance(matched_order.get('buyer'), Mapping) else {}
                    customer_id = customer_id or _clean_text(buyer.get('customer_id') or buyer.get('bill_code') or '', 120)
                    customer_name = customer_name or _clean_text(buyer.get('company_name') or '', 240)
                    bank = matched_order.get('bank') if isinstance(matched_order.get('bank'), Mapping) else {}
                    currency = _clean_text(matched_order.get('currency_code') or bank.get('currency_code') or currency, 16).upper()
                    amt = _order_total_amount(matched_order)
                    if amt is not None:
                        total_amount += amt
                        has_amount = True
                    ms, _, _ = _extract_models(matched_order.get('products'))
                    for m in ms:
                        if m.upper() not in seen_m:
                            seen_m.add(m.upper())
                            models.append(m)
                else:
                    source_inv_nos.append(s_num)
            rec = {
                'record_id': record_id,
                'doc_type': 'cipl',
                'doc_no': primary_doc_no,
                'doc_id': f'CIPL_{primary_doc_no}',
                'employee_id': emp['employee_id'],
                'employee_name': emp['employee_name'],
                'operator_name': emp['employee_name'],
                'customer_id': customer_id,
                'customer_name': customer_name,
                'customer_country': '',
                'currency': currency,
                'total_amount': round(total_amount, 2) if has_amount else None,
                'models': models,
                'models_json': canonical_json(models),
                'model_count': len(models),
                'item_count': len(models),
                'total_qty': None,
                'status': 'archived',
                'related_quote_no': '',
                'related_quotation_id': '',
                'source_pi_ids_json': canonical_json(source_pi_ids),
                'source_invoice_nos_json': canonical_json(source_inv_nos),
                'revision_hash': _clean_text(row.get('sha256') or row.get('request_hash') or primary_key, 64),
                'doc_date': '',
                'created_at': '',
                'updated_at': '',
                'record_date': 'unknown',
                'source_type': 'backfill',
                'source_ref': 'cipl_archives.json',
                'is_backfill': 1,
                'extra_json': canonical_json({'archive_id': row.get('id', '')}),
            }
            status, _ = self._upsert_document_record_conn(conn, rec, increment_version=False)
            if status == 'inserted':
                inserted += 1
            elif status == 'updated':
                updated += 1
            else:
                unchanged += 1
        after_count = conn.execute("SELECT COUNT(*) FROM document_records WHERE doc_type = 'cipl'").fetchone()[0]
        report = {
            'exists': True,
            'source_path': 'cipl_archives.json',
            'source_hash': file_hash,
            'source_count': len(archives),
            'valid_unique_source_count': len(seen_keys),
            'before_count': before_count,
            'inserted_count': inserted,
            'updated_count': updated,
            'unchanged_count': unchanged,
            'skipped_count': skipped,
            'after_count': after_count,
            'reconciled': after_count >= len(seen_keys),
        }
        conn.execute(
            """INSERT OR REPLACE INTO analytics_sync_state VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ('backfill:cipl_archives.json', 'json', 'cipl_archives.json', file_hash, 'ok',
             len(archives), inserted, updated, skipped, canonical_json(report), now_iso(), ''),
        )
        return report

    def _backfill_acquisition_dbs_conn(self, conn: sqlite3.Connection, hash_map: Mapping[str, dict[str, Any]]) -> dict[str, Any]:
        before_count = conn.execute('SELECT COUNT(*) FROM acquisition_records').fetchone()[0]
        mkt_root = self.data_dir / 'marketing'
        if not mkt_root.is_dir():
            return {
                'exists': False, 'db_count': 0, 'source_count': 0, 'before_count': before_count,
                'inserted_count': 0, 'updated_count': 0, 'unchanged_count': 0, 'skipped_count': 0,
                'after_count': before_count, 'reconciled': True,
            }
        inserted = updated = unchanged = skipped = source_total = db_count = 0
        for db_file in sorted(mkt_root.glob('*/acquisition.sqlite3')):
            db_count += 1
            account_hash = db_file.parent.name.casefold()
            emp_info = hash_map.get(account_hash) or {
                'employee_id': f'unknown_{account_hash[:12]}',
                'employee_name': f'未映射账号({account_hash[:8]})',
                'department_id': '',
                'region': '',
            }
            rel_ref = f'marketing/{account_hash[:12]}/acquisition.sqlite3'
            uri = db_file.resolve().as_uri() + '?mode=ro'
            try:
                src_db = sqlite3.connect(uri, uri=True, timeout=5.0)
                src_db.row_factory = sqlite3.Row
            except Exception:
                skipped += 1
                continue
            try:
                tables = {r[0] for r in src_db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                seen_ids = set()
                if 'leads' in tables:
                    for row in src_db.execute('SELECT id, domain, data FROM leads'):
                        source_total += 1
                        try:
                            lead = json.loads(row['data'])
                            lead.setdefault('id', row['id'])
                            lead.setdefault('website', row['domain'])
                        except Exception:
                            skipped += 1
                            continue
                        rec = self._build_acquisition_record(
                            lead, emp_info, is_deleted=False,
                            source_type='backfill', source_ref=rel_ref, is_backfill=True,
                        )
                        if not rec or rec['record_id'] in seen_ids:
                            skipped += 1
                            continue
                        seen_ids.add(rec['record_id'])
                        st, _ = self._upsert_acquisition_record_conn(conn, rec)
                        if st == 'inserted':
                            inserted += 1
                        elif st == 'updated':
                            updated += 1
                        else:
                            unchanged += 1
                if 'deleted_leads' in tables:
                    for row in src_db.execute('SELECT id, domain, data FROM deleted_leads'):
                        if f"acq:{emp_info['employee_id']}:{row['id']}" in seen_ids:
                            continue
                        source_total += 1
                        try:
                            lead = json.loads(row['data'])
                            lead.setdefault('id', row['id'])
                            lead.setdefault('website', row['domain'])
                        except Exception:
                            skipped += 1
                            continue
                        rec = self._build_acquisition_record(
                            lead, emp_info, is_deleted=True,
                            source_type='backfill', source_ref=rel_ref, is_backfill=True,
                        )
                        if not rec:
                            skipped += 1
                            continue
                        seen_ids.add(rec['record_id'])
                        st, _ = self._upsert_acquisition_record_conn(conn, rec)
                        if st == 'inserted':
                            inserted += 1
                        elif st == 'updated':
                            updated += 1
                        else:
                            unchanged += 1
            finally:
                src_db.close()

        after_count = conn.execute('SELECT COUNT(*) FROM acquisition_records').fetchone()[0]
        report = {
            'exists': True,
            'db_count': db_count,
            'source_count': source_total,
            'before_count': before_count,
            'inserted_count': inserted,
            'updated_count': updated,
            'unchanged_count': unchanged,
            'skipped_count': skipped,
            'after_count': after_count,
            'reconciled': after_count >= (source_total - skipped),
        }
        conn.execute(
            """INSERT OR REPLACE INTO analytics_sync_state VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ('backfill:marketing', 'sqlite', 'marketing/*/acquisition.sqlite3', '', 'ok',
             source_total, inserted, updated, skipped, canonical_json(report), now_iso(), ''),
        )
        return report

    def _backfill_private_dev_dbs_conn(self, conn: sqlite3.Connection, hash_map: Mapping[str, dict[str, Any]]) -> dict[str, Any]:
        before_count = conn.execute('SELECT COUNT(*) FROM private_dev_records').fetchone()[0]
        priv_root = self.data_dir / 'private_development'
        if not priv_root.is_dir():
            return {
                'exists': False, 'db_count': 0, 'source_count': 0, 'before_count': before_count,
                'inserted_count': 0, 'updated_count': 0, 'unchanged_count': 0, 'skipped_count': 0,
                'after_count': before_count, 'reconciled': True,
            }
        inserted = updated = unchanged = skipped = source_total = db_count = backfilled_events = 0
        for db_file in sorted(priv_root.glob('*/research.sqlite3')):
            db_count += 1
            account_hash = db_file.parent.name.casefold()
            emp_info = hash_map.get(account_hash) or {
                'employee_id': f'unknown_{account_hash[:12]}',
                'employee_name': f'未映射账号({account_hash[:8]})',
                'department_id': '',
                'region': '',
            }
            rel_ref = f'private_development/{account_hash[:12]}/research.sqlite3'
            uri = db_file.resolve().as_uri() + '?mode=ro'
            try:
                src_db = sqlite3.connect(uri, uri=True, timeout=5.0)
                src_db.row_factory = sqlite3.Row
            except Exception:
                skipped += 1
                continue
            try:
                tables = {r[0] for r in src_db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                by_customer: dict[str, dict[str, Any]] = {}
                if 'research' in tables:
                    for row in src_db.execute('SELECT customer_id, owner_id, signature, payload FROM research'):
                        cid = _clean_text(row['customer_id'], 120)
                        if not cid:
                            continue
                        try:
                            payload = json.loads(row['payload'] or '{}')
                        except Exception:
                            payload = {}
                        strategy = payload.get('strategy') if isinstance(payload.get('strategy'), Mapping) else {}
                        by_customer[cid] = {
                            'customer_id': cid,
                            'owner_id': _clean_text(row['owner_id'], 64),
                            'analyzed': 1,
                            'analyzed_at': _clean_text(payload.get('analyzed_at') or '', 64),
                            'template_id': _clean_text(strategy.get('template_id') or '', 64),
                            'company_name': '',
                            'country': '',
                            'events': [],
                        }
                if 'events' in tables:
                    cols = {r[1] for r in src_db.execute('PRAGMA table_info(events)')}
                    has_cust_sync = 'customer_sync' in cols
                    query = (
                        'SELECT id, customer_id, owner_id, created_at, status, payload, remote_id, customer_sync FROM events ORDER BY created_at ASC'
                        if has_cust_sync else
                        "SELECT id, customer_id, owner_id, created_at, status, payload, remote_id, '' AS customer_sync FROM events ORDER BY created_at ASC"
                    )
                    for row in src_db.execute(query):
                        cid = _clean_text(row['customer_id'], 120)
                        if not cid:
                            continue
                        try:
                            epayload = json.loads(row['payload'] or '{}')
                        except Exception:
                            epayload = {}
                        entry = by_customer.setdefault(cid, {
                            'customer_id': cid,
                            'owner_id': _clean_text(row['owner_id'], 64),
                            'analyzed': 0,
                            'analyzed_at': '',
                            'template_id': '',
                            'company_name': '',
                            'country': '',
                            'events': [],
                        })
                        entry['events'].append({
                            'id': _clean_text(row['id'], 64),
                            'created_at': _clean_text(row['created_at'], 64),
                            'status': _clean_text(row['status'], 32),
                            'remote_id': _clean_text(row['remote_id'], 64),
                            'customer_sync': _clean_text(row['customer_sync'], 32),
                            'payload': epayload,
                        })
                for cid, info in by_customer.items():
                    source_total += 1
                    record_id = f"priv:{emp_info['employee_id']}:{cid}"
                    events_list = info['events']
                    draft_count = len(events_list)
                    synced_count = sum(1 for e in events_list if e['status'] == 'synced')
                    manual_confirmed = 0
                    status_confirmed = 0
                    website_confirmed = 0
                    last_confirmed_at = ''
                    last_drafted_at = ''
                    last_synced_at = ''
                    last_followup_status = ''
                    last_customer_sync = ''
                    company_name = info['company_name']
                    country = info['country']
                    template_id = info['template_id']

                    for ev in events_list:
                        ep = ev['payload'] if isinstance(ev['payload'], Mapping) else {}
                        draft_data = ep.get('draft') if isinstance(ep.get('draft'), Mapping) else {}
                        mver = draft_data.get('manual_verification') if isinstance(draft_data.get('manual_verification'), Mapping) else {}
                        company_name = _clean_text(draft_data.get('company') or company_name, 240)
                        country = _clean_text(draft_data.get('country') or country, 120)
                        template_id = _clean_text(draft_data.get('template_id') or template_id, 64)
                        ev_ts = ev['created_at']
                        last_drafted_at = ev_ts or last_drafted_at
                        last_followup_status = ev['status'] or last_followup_status
                        last_customer_sync = ev['customer_sync'] or last_customer_sync
                        if ep.get('confirmation'):
                            manual_confirmed = 1
                            last_confirmed_at = ev_ts or last_confirmed_at
                        if mver.get('status_confirmed'):
                            status_confirmed = 1
                        if mver.get('website_confirmed'):
                            website_confirmed = 1
                        if ev['status'] == 'synced':
                            last_synced_at = ev_ts or last_synced_at
                        # Backfill actual persisted event row from events table
                        if ev['id']:
                            ev_key = sha256_hex(['backfill:private_dev:event', record_id, ev['id']])
                            if self._insert_event_conn(conn, {
                                'event_id': ev_key,
                                'module': 'private_dev',
                                'action': 'draft',
                                'employee_id': emp_info['employee_id'],
                                'employee_name': emp_info['employee_name'],
                                'operator_id': info['owner_id'] or emp_info['employee_id'],
                                'record_id': record_id,
                                'source_type': 'backfill',
                                'source_ref': rel_ref,
                                'occurred_at': ev_ts,
                                'event_date': normalize_date(ev_ts),
                                'recorded_at': now_iso(),
                                'is_backfill': 1,
                                'payload': {
                                    'customer_id': cid,
                                    'owner_id': info['owner_id'],
                                    'company_name': company_name,
                                    'store_event_id': ev['id'],
                                    'status': ev['status'],
                                    'template_id': template_id,
                                },
                            }):
                                backfilled_events += 1

                    primary_ts = info['analyzed_at'] or last_drafted_at or last_confirmed_at
                    rec = {
                        'record_id': record_id,
                        'customer_id': cid,
                        'owner_id': info['owner_id'],
                        'employee_id': emp_info['employee_id'],
                        'employee_name': emp_info['employee_name'],
                        'company_name': company_name,
                        'country': country,
                        'analyzed': info['analyzed'],
                        'manual_confirmed': manual_confirmed,
                        'status_confirmed': status_confirmed,
                        'website_confirmed': website_confirmed,
                        'draft_count': draft_count,
                        'followup_count': draft_count,
                        'synced_followup_count': synced_count,
                        'last_followup_status': last_followup_status,
                        'last_customer_sync': last_customer_sync,
                        'template_id': template_id,
                        'analyzed_at': info['analyzed_at'],
                        'last_confirmed_at': last_confirmed_at,
                        'last_drafted_at': last_drafted_at,
                        'last_synced_at': last_synced_at,
                        'updated_at': last_drafted_at or info['analyzed_at'],
                        'record_date': normalize_date(primary_ts),
                        'source_type': 'backfill',
                        'source_ref': rel_ref,
                        'is_backfill': 1,
                        'extra_json': canonical_json({'backfilled_events': draft_count}),
                    }
                    st, _ = self._upsert_private_dev_record_conn(conn, rec)
                    if st == 'inserted':
                        inserted += 1
                    elif st == 'updated':
                        updated += 1
                    else:
                        unchanged += 1
            finally:
                src_db.close()

        after_count = conn.execute('SELECT COUNT(*) FROM private_dev_records').fetchone()[0]
        report = {
            'exists': True,
            'db_count': db_count,
            'source_count': source_total,
            'before_count': before_count,
            'inserted_count': inserted,
            'updated_count': updated,
            'unchanged_count': unchanged,
            'skipped_count': skipped,
            'backfilled_events_count': backfilled_events,
            'after_count': after_count,
            'reconciled': after_count >= (source_total - skipped),
        }
        conn.execute(
            """INSERT OR REPLACE INTO analytics_sync_state VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ('backfill:private_dev', 'sqlite', 'private_development/*/research.sqlite3', '', 'ok',
             source_total, inserted, updated, skipped, canonical_json(report), now_iso(), ''),
        )
        return report

    # ------------------------------------------------------------------
    # Daily Stats Recomputation Engine
    # ------------------------------------------------------------------
    def recompute_daily_stats(self) -> None:
        with self._lock:
            with self.connect() as conn:
                self._recompute_daily_stats_conn(conn)

    def _recompute_daily_stats_conn(self, conn: sqlite3.Connection) -> None:
        """Recompute employee_daily_stats deterministically from domain tables and work_events."""
        directory = self._employee_directory()
        # Preserve any existing whatsapp_summary_json
        preserved_wa: dict[tuple[str, str], str] = {}
        for row in conn.execute("SELECT stat_date, employee_id, whatsapp_summary_json FROM employee_daily_stats WHERE whatsapp_summary_json != '{}'"):
            preserved_wa[(row['stat_date'], row['employee_id'])] = row['whatsapp_summary_json']

        buckets: dict[tuple[str, str], dict[str, Any]] = {}

        def bucket(stat_date: str, employee_id: str, fallback_name: str = '') -> dict[str, Any]:
            d = stat_date or 'unknown'
            e = (employee_id or 'unknown').strip().casefold()
            key = (d, e)
            if key not in buckets:
                info = directory.get(e) or {}
                buckets[key] = {
                    'stat_date': d,
                    'employee_id': e,
                    'employee_name': info.get('employee_name') or fallback_name or e,
                    'department_id': info.get('department_id') or '',
                    'region': info.get('region') or '',
                    'quotation_record_count': 0,
                    'quotation_create_events': 0,
                    'quotation_update_events': 0,
                    'quotation_total_amount': 0.0,
                    '_quote_customers': set(),
                    '_quote_models': set(),
                    'pi_record_count': 0,
                    'pi_create_events': 0,
                    'pi_update_events': 0,
                    'pi_from_quote_count': 0,
                    'pi_total_amount': 0.0,
                    'cipl_record_count': 0,
                    'cipl_generate_events': 0,
                    '_cipl_source_pis': set(),
                    'acq_discovered_count': 0,
                    'acq_analyzed_count': 0,
                    'acq_reviewed_count': 0,
                    'acq_draft_count': 0,
                    'acq_event_count': 0,
                    'priv_analyzed_count': 0,
                    'priv_confirmed_count': 0,
                    'priv_draft_count': 0,
                    'priv_followup_count': 0,
                    'priv_synced_count': 0,
                    'priv_event_count': 0,
                    'email_work_count': 0,
                    'email_html_copy_events': 0,
                    'email_eml_export_events': 0,
                    'email_png_export_events': 0,
                    'email_event_count': 0,
                    'total_record_count': 0,
                    'total_event_count': 0,
                    'backfill_record_count': 0,
                    'realtime_record_count': 0,
                }
            elif fallback_name and buckets[key]['employee_name'] == e:
                buckets[key]['employee_name'] = fallback_name
            return buckets[key]

        # 1. Aggregate document_records
        for r in conn.execute('SELECT * FROM document_records'):
            b = bucket(r['record_date'], r['employee_id'], r['employee_name'])
            dtype = r['doc_type']
            b['total_record_count'] += 1
            if r['is_backfill']:
                b['backfill_record_count'] += 1
            else:
                b['realtime_record_count'] += 1
            if dtype == 'quotation':
                b['quotation_record_count'] += 1
                if r['total_amount'] is not None:
                    b['quotation_total_amount'] = round(b['quotation_total_amount'] + float(r['total_amount']), 2)
                cust_key = (r['customer_id'] or r['customer_name'] or '').strip().casefold()
                if cust_key:
                    b['_quote_customers'].add(cust_key)
                try:
                    for m in json.loads(r['models_json'] or '[]'):
                        if m:
                            b['_quote_models'].add(str(m).strip().upper())
                except Exception:
                    pass
            elif dtype == 'pi':
                b['pi_record_count'] += 1
                if r['total_amount'] is not None:
                    b['pi_total_amount'] = round(b['pi_total_amount'] + float(r['total_amount']), 2)
                if r['related_quote_no'] or r['related_quotation_id']:
                    b['pi_from_quote_count'] += 1
            elif dtype == 'cipl':
                b['cipl_record_count'] += 1
                try:
                    src_pis = json.loads(r['source_pi_ids_json'] or '[]')
                    src_invs = json.loads(r['source_invoice_nos_json'] or '[]')
                    for item in (src_pis or src_invs):
                        if item:
                            b['_cipl_source_pis'].add(str(item).strip().casefold())
                except Exception:
                    pass

        # 2. Aggregate acquisition_records
        for r in conn.execute('SELECT * FROM acquisition_records'):
            # Use specific stage dates when available so daily stats reflect the day each stage occurred
            disc_date = normalize_date(r['discovered_at']) if r['discovered_at'] else r['record_date']
            b_disc = bucket(disc_date, r['employee_id'], r['employee_name'])
            b_disc['acq_discovered_count'] += 1
            b_disc['total_record_count'] += 1
            if r['is_backfill']:
                b_disc['backfill_record_count'] += 1
            else:
                b_disc['realtime_record_count'] += 1

            if r['analyzed']:
                ana_date = normalize_date(r['analyzed_at']) if r['analyzed_at'] else disc_date
                bucket(ana_date, r['employee_id'], r['employee_name'])['acq_analyzed_count'] += 1
            if r['reviewed']:
                rev_date = normalize_date(r['reviewed_at']) if r['reviewed_at'] else disc_date
                bucket(rev_date, r['employee_id'], r['employee_name'])['acq_reviewed_count'] += 1
            if r['draft_generated']:
                drf_date = normalize_date(r['drafted_at']) if r['drafted_at'] else disc_date
                bucket(drf_date, r['employee_id'], r['employee_name'])['acq_draft_count'] += 1

        # 3. Aggregate private_dev_records
        for r in conn.execute('SELECT * FROM private_dev_records'):
            base_date = r['record_date']
            b_base = bucket(base_date, r['employee_id'], r['employee_name'])
            b_base['total_record_count'] += 1
            if r['is_backfill']:
                b_base['backfill_record_count'] += 1
            else:
                b_base['realtime_record_count'] += 1
            if r['analyzed']:
                ana_date = normalize_date(r['analyzed_at']) if r['analyzed_at'] else base_date
                bucket(ana_date, r['employee_id'], r['employee_name'])['priv_analyzed_count'] += 1
            if r['manual_confirmed']:
                conf_date = normalize_date(r['last_confirmed_at']) if r['last_confirmed_at'] else base_date
                bucket(conf_date, r['employee_id'], r['employee_name'])['priv_confirmed_count'] += 1
            if r['draft_count'] > 0:
                drf_date = normalize_date(r['last_drafted_at']) if r['last_drafted_at'] else base_date
                b_drf = bucket(drf_date, r['employee_id'], r['employee_name'])
                b_drf['priv_draft_count'] += int(r['draft_count'])
                b_drf['priv_followup_count'] += int(r['followup_count'])
                b_drf['priv_synced_count'] += int(r['synced_followup_count'])

        # 4. Aggregate email_records
        for r in conn.execute(f'SELECT * FROM email_records WHERE {EMAIL_COMPLETION_SQL}'):
            b = bucket(r['record_date'], r['employee_id'], r['employee_name'])
            b['email_work_count'] += 1
            b['total_record_count'] += 1
            if r['is_backfill']:
                b['backfill_record_count'] += 1
            else:
                b['realtime_record_count'] += 1

        # 5. Aggregate work_events
        for ev in conn.execute(f'SELECT * FROM work_events WHERE {FORMAL_EVENT_SQL}'):
            b = bucket(ev['event_date'], ev['employee_id'], ev['employee_name'])
            mod = ev['module']
            act = ev['action']
            b['total_event_count'] += 1
            if mod == 'quotation':
                if act == 'create':
                    b['quotation_create_events'] += 1
                elif act in ('update', 'convert_to_pi'):
                    b['quotation_update_events'] += 1
            elif mod == 'pi':
                if act == 'create':
                    b['pi_create_events'] += 1
                elif act == 'update':
                    b['pi_update_events'] += 1
            elif mod == 'cipl':
                if act == 'generate':
                    b['cipl_generate_events'] += 1
            elif mod == 'acquisition':
                b['acq_event_count'] += 1
            elif mod == 'private_dev':
                b['priv_event_count'] += 1
            elif mod == 'email':
                b['email_event_count'] += 1
                if act == 'html_copy':
                    b['email_html_copy_events'] += 1
                elif act == 'eml_export':
                    b['email_eml_export_events'] += 1
                elif act == 'png_export':
                    b['email_png_export_events'] += 1

        # Preserve any standalone whatsapp_summary_json rows
        for (stat_date, emp_id) in preserved_wa:
            bucket(stat_date, emp_id)

        conn.execute('DELETE FROM employee_daily_stats')
        ts = now_iso()
        for key, b in sorted(buckets.items()):
            wa_json = preserved_wa.get(key, '{}')
            conn.execute(
                """INSERT INTO employee_daily_stats (
                       stat_date, employee_id, employee_name, department_id, region,
                       quotation_record_count, quotation_create_events, quotation_update_events,
                       quotation_total_amount, quotation_customer_count, quotation_model_count,
                       pi_record_count, pi_create_events, pi_update_events,
                       pi_from_quote_count, pi_total_amount,
                       cipl_record_count, cipl_generate_events, cipl_source_pi_count,
                       acq_discovered_count, acq_analyzed_count, acq_reviewed_count,
                       acq_draft_count, acq_event_count,
                       priv_analyzed_count, priv_confirmed_count, priv_draft_count,
                       priv_followup_count, priv_synced_count, priv_event_count,
                       email_work_count, email_html_copy_events, email_eml_export_events,
                       email_png_export_events, email_event_count,
                       total_record_count, total_event_count,
                       backfill_record_count, realtime_record_count,
                       whatsapp_summary_json, updated_at
                   ) VALUES (
                       ?, ?, ?, ?, ?,
                       ?, ?, ?, ?, ?, ?,
                       ?, ?, ?, ?, ?,
                       ?, ?, ?,
                       ?, ?, ?, ?, ?,
                       ?, ?, ?, ?, ?, ?,
                       ?, ?, ?, ?, ?,
                       ?, ?, ?, ?, ?, ?
                   )""",
                (
                    b['stat_date'], b['employee_id'], b['employee_name'], b['department_id'], b['region'],
                    b['quotation_record_count'], b['quotation_create_events'], b['quotation_update_events'],
                    round(b['quotation_total_amount'], 2), len(b['_quote_customers']), len(b['_quote_models']),
                    b['pi_record_count'], b['pi_create_events'], b['pi_update_events'],
                    b['pi_from_quote_count'], round(b['pi_total_amount'], 2),
                    b['cipl_record_count'], b['cipl_generate_events'], len(b['_cipl_source_pis']),
                    b['acq_discovered_count'], b['acq_analyzed_count'], b['acq_reviewed_count'],
                    b['acq_draft_count'], b['acq_event_count'],
                    b['priv_analyzed_count'], b['priv_confirmed_count'], b['priv_draft_count'],
                    b['priv_followup_count'], b['priv_synced_count'], b['priv_event_count'],
                    b['email_work_count'], b['email_html_copy_events'], b['email_eml_export_events'],
                    b['email_png_export_events'], b['email_event_count'],
                    b['total_record_count'], b['total_event_count'],
                    b['backfill_record_count'], b['realtime_record_count'],
                    wa_json, ts,
                ),
            )

    # ------------------------------------------------------------------
    # HTTP Query & Authorization Engine
    # ------------------------------------------------------------------
    def authenticate_and_authorize(
        self,
        token: str,
        params: Mapping[str, str],
        *,
        target_employee_id: str | None = None,
    ) -> tuple[dict[str, Any], list[str] | None]:
        """Validate session token via Authority and return (user, scoped_employee_ids).

        If user is admin and no employee filter is passed, scoped_employee_ids is None (all).
        If user is non-admin, enforces self-only scope and rejects cross-employee access with 403.
        """
        from controlled.authority import reject
        with self.authority.lock:
            user = self.authority._account(token)
            if user.get('must_change_password'):
                reject('password_change_required', '请先修改密码')
            user = deepcopy(user)

        is_admin = user.get('role') == 'admin'
        own_id = str(user.get('username') or '').strip().casefold()

        if target_employee_id is not None:
            target_norm = str(target_employee_id).strip().casefold()
            if not target_norm:
                reject('invalid', '员工标识不能为空')
            if not is_admin and target_norm != own_id:
                reject('forbidden', '无权查看其他员工的工作统计数据')
            return user, [target_norm]

        raw_emp = str(params.get('employee_id') or params.get('employee_ids') or '').strip()
        requested = [x.strip().casefold() for x in raw_emp.split(',') if x.strip()] if raw_emp else []

        if not is_admin:
            if any(emp != own_id for emp in requested):
                reject('forbidden', '无权筛选其他员工的工作统计数据')
            return user, [own_id]

        # Admin optional filters by department_id or region
        dept_filter = str(params.get('department_id') or '').strip().casefold()
        region_filter = str(params.get('region') or '').strip()
        if dept_filter or region_filter:
            directory = self._employee_directory()
            matched = [
                eid for eid, info in directory.items()
                if (not dept_filter or info.get('department_id', '').casefold() == dept_filter)
                and (not region_filter or info.get('region', '') == region_filter)
            ]
            if requested:
                matched_set = set(matched)
                return user, [e for e in requested if e in matched_set]
            return user, matched

        return user, (requested if requested else None)

    @staticmethod
    def _parse_pagination(params: Mapping[str, str]) -> tuple[int, int, int]:
        from controlled.authority import reject
        try:
            page_size = int(params.get('page_size') or params.get('limit') or 20)
            page = int(params.get('page') or 1)
            raw_offset = params.get('offset')
            offset = int(raw_offset) if raw_offset is not None and str(raw_offset).strip() != '' else (page - 1) * page_size
        except ValueError:
            reject('invalid', '分页参数必须为整数')
        if not 1 <= page_size <= 200 or page < 1 or offset < 0:
            reject('invalid', '分页参数超出有效范围')
        return page, page_size, offset

    @staticmethod
    def _parse_date_filters(params: Mapping[str, str]) -> tuple[str, str, bool]:
        from controlled.authority import reject
        exact_date = str(params.get('date') or '').strip()
        month = str(params.get('month') or '').strip()
        start_date = str(params.get('start_date') or '').strip()
        end_date = str(params.get('end_date') or '').strip()

        if exact_date:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', exact_date):
                reject('invalid', 'date 参数格式须为 YYYY-MM-DD')
            start_date = end_date = exact_date
        elif month:
            if not re.fullmatch(r'\d{4}-\d{2}', month):
                reject('invalid', 'month 参数格式须为 YYYY-MM')
            start_date = f'{month}-01'
            end_date = f'{month}-31'
        else:
            if start_date and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', start_date):
                reject('invalid', 'start_date 参数格式须为 YYYY-MM-DD')
            if end_date and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', end_date):
                reject('invalid', 'end_date 参数格式须为 YYYY-MM-DD')
            if start_date and end_date and start_date > end_date:
                reject('invalid', 'start_date 不能晚于 end_date')

        has_range = bool(start_date or end_date)
        inc_raw = str(params.get('include_unknown_date') or '').strip().lower()
        if inc_raw in ('true', '1', 'yes'):
            include_unknown = True
        elif inc_raw in ('false', '0', 'no'):
            include_unknown = False
        else:
            include_unknown = not has_range
        return start_date, end_date, include_unknown

    @staticmethod
    def _parse_modules(params: Mapping[str, str], explicit_module: str | None = None) -> list[str]:
        from controlled.authority import reject
        raw = explicit_module if explicit_module is not None else str(params.get('module') or '').strip()
        if not raw:
            return list(VALID_MODULES)
        result = []
        for part in raw.split(','):
            key = part.strip().lower()
            if not key:
                continue
            mapped = MODULE_ALIASES.get(key)
            if not mapped:
                reject('invalid', f'不支持的业务模块: {part}')
            if mapped not in result:
                result.append(mapped)
        return result or list(VALID_MODULES)

    @staticmethod
    def _build_date_where(col: str, start_date: str, end_date: str, include_unknown: bool) -> tuple[str, list[Any]]:
        clauses = []
        args: list[Any] = []
        if start_date and end_date:
            if include_unknown:
                clauses.append(f"(({col} >= ? AND {col} <= ? AND {col} != 'unknown') OR {col} = 'unknown')")
            else:
                clauses.append(f"({col} >= ? AND {col} <= ? AND {col} != 'unknown')")
            args.extend([start_date, end_date])
        elif start_date:
            if include_unknown:
                clauses.append(f"(({col} >= ? AND {col} != 'unknown') OR {col} = 'unknown')")
            else:
                clauses.append(f"({col} >= ? AND {col} != 'unknown')")
            args.append(start_date)
        elif end_date:
            if include_unknown:
                clauses.append(f"(({col} <= ? AND {col} != 'unknown') OR {col} = 'unknown')")
            else:
                clauses.append(f"({col} <= ? AND {col} != 'unknown')")
            args.append(end_date)
        elif not include_unknown:
            clauses.append(f"{col} != 'unknown'")
        return (' AND '.join(clauses) if clauses else '1=1'), args

    @staticmethod
    def _build_emp_where(col: str, scoped_employees: list[str] | None) -> tuple[str, list[Any]]:
        if scoped_employees is None:
            return '1=1', []
        if not scoped_employees:
            return '1=0', []
        placeholders = ','.join('?' for _ in scoped_employees)
        return f'{col} IN ({placeholders})', list(scoped_employees)

    @staticmethod
    def _build_source_where(params: Mapping[str, str]) -> tuple[str, list[Any]]:
        from controlled.authority import reject
        clauses = []
        args: list[Any] = []
        src = str(params.get('source_type') or '').strip().lower()
        if src and src != 'all':
            if src not in ('realtime', 'client_report', 'backfill'):
                reject('invalid', 'source_type 参数无效')
            clauses.append('source_type = ?')
            args.append(src)
        bf = str(params.get('is_backfill') or '').strip().lower()
        if bf in ('0', 'false'):
            clauses.append('is_backfill = 0')
        elif bf in ('1', 'true'):
            clauses.append('is_backfill = 1')
        elif bf:
            reject('invalid', 'is_backfill 参数无效')
        return (' AND '.join(clauses) if clauses else '1=1'), args

    def _aggregate_summary_conn(
        self,
        conn: sqlite3.Connection,
        scoped_employees: list[str] | None,
        params: Mapping[str, str],
    ) -> dict[str, Any]:
        start_date, end_date, include_unknown = self._parse_date_filters(params)
        selected_modules = set(self._parse_modules(params))
        emp_sql, emp_args = self._build_emp_where('employee_id', scoped_employees)
        src_sql, src_args = self._build_source_where(params)

        doc_date_sql, doc_date_args = self._build_date_where('record_date', start_date, end_date, include_unknown)
        ev_date_sql, ev_date_args = self._build_date_where('event_date', start_date, end_date, include_unknown)

        # 1. Quotation outcomes & events
        quotation_outcomes = {
            'record_count': 0, 'converted_count': 0, 'total_amount': 0.0,
            'unique_customer_count': 0, 'unique_model_count': 0,
            'backfill_count': 0, 'realtime_count': 0,
        }
        if 'quotation' in selected_modules:
            q_rows = conn.execute(
                f"SELECT * FROM document_records WHERE doc_type = 'quotation' AND {emp_sql} AND {doc_date_sql} AND {src_sql}",
                [*emp_args, *doc_date_args, *src_args],
            ).fetchall()
            q_custs, q_models = set(), set()
            for r in q_rows:
                quotation_outcomes['record_count'] += 1
                if r['status'] == 'converted':
                    quotation_outcomes['converted_count'] += 1
                if r['total_amount'] is not None:
                    quotation_outcomes['total_amount'] = round(quotation_outcomes['total_amount'] + float(r['total_amount']), 2)
                if r['is_backfill']:
                    quotation_outcomes['backfill_count'] += 1
                else:
                    quotation_outcomes['realtime_count'] += 1
                ck = (r['customer_id'] or r['customer_name'] or '').strip().casefold()
                if ck:
                    q_custs.add(ck)
                for m in json.loads(r['models_json'] or '[]'):
                    if m:
                        q_models.add(str(m).strip().upper())
            quotation_outcomes['unique_customer_count'] = len(q_custs)
            quotation_outcomes['unique_model_count'] = len(q_models)

        # 2. PI outcomes
        pi_outcomes = {
            'record_count': 0, 'from_quote_count': 0, 'total_amount': 0.0,
            'unique_customer_count': 0, 'unique_model_count': 0,
            'backfill_count': 0, 'realtime_count': 0,
        }
        if 'pi' in selected_modules:
            p_rows = conn.execute(
                f"SELECT * FROM document_records WHERE doc_type = 'pi' AND {emp_sql} AND {doc_date_sql} AND {src_sql}",
                [*emp_args, *doc_date_args, *src_args],
            ).fetchall()
            p_custs, p_models = set(), set()
            for r in p_rows:
                pi_outcomes['record_count'] += 1
                if r['related_quote_no'] or r['related_quotation_id']:
                    pi_outcomes['from_quote_count'] += 1
                if r['total_amount'] is not None:
                    pi_outcomes['total_amount'] = round(pi_outcomes['total_amount'] + float(r['total_amount']), 2)
                if r['is_backfill']:
                    pi_outcomes['backfill_count'] += 1
                else:
                    pi_outcomes['realtime_count'] += 1
                ck = (r['customer_id'] or r['customer_name'] or '').strip().casefold()
                if ck:
                    p_custs.add(ck)
                for m in json.loads(r['models_json'] or '[]'):
                    if m:
                        p_models.add(str(m).strip().upper())
            pi_outcomes['unique_customer_count'] = len(p_custs)
            pi_outcomes['unique_model_count'] = len(p_models)

        # 3. CI&PL outcomes
        cipl_outcomes = {
            'record_count': 0, 'covered_source_pi_count': 0, 'total_amount': 0.0,
            'backfill_count': 0, 'realtime_count': 0,
        }
        if 'cipl' in selected_modules:
            c_rows = conn.execute(
                f"SELECT * FROM document_records WHERE doc_type = 'cipl' AND {emp_sql} AND {doc_date_sql} AND {src_sql}",
                [*emp_args, *doc_date_args, *src_args],
            ).fetchall()
            src_pis = set()
            for r in c_rows:
                cipl_outcomes['record_count'] += 1
                if r['total_amount'] is not None:
                    cipl_outcomes['total_amount'] = round(cipl_outcomes['total_amount'] + float(r['total_amount']), 2)
                if r['is_backfill']:
                    cipl_outcomes['backfill_count'] += 1
                else:
                    cipl_outcomes['realtime_count'] += 1
                for item in (json.loads(r['source_pi_ids_json'] or '[]') or json.loads(r['source_invoice_nos_json'] or '[]')):
                    if item:
                        src_pis.add(str(item).strip().casefold())
            cipl_outcomes['covered_source_pi_count'] = len(src_pis)

        # 4. Acquisition outcomes
        acq_outcomes = {
            'discovered_count': 0, 'analyzed_count': 0, 'reviewed_count': 0,
            'draft_count': 0, 'backfill_count': 0, 'realtime_count': 0,
        }
        if 'acquisition' in selected_modules:
            a_rows = conn.execute(
                f"SELECT * FROM acquisition_records WHERE {emp_sql} AND {doc_date_sql} AND {src_sql}",
                [*emp_args, *doc_date_args, *src_args],
            ).fetchall()
            for r in a_rows:
                acq_outcomes['discovered_count'] += 1
                if r['analyzed']:
                    acq_outcomes['analyzed_count'] += 1
                if r['reviewed']:
                    acq_outcomes['reviewed_count'] += 1
                if r['draft_generated']:
                    acq_outcomes['draft_count'] += 1
                if r['is_backfill']:
                    acq_outcomes['backfill_count'] += 1
                else:
                    acq_outcomes['realtime_count'] += 1

        # 5. Private dev outcomes
        priv_outcomes = {
            'customer_count': 0, 'analyzed_count': 0, 'confirmed_count': 0,
            'draft_count': 0, 'followup_count': 0, 'synced_followup_count': 0,
            'backfill_count': 0, 'realtime_count': 0,
        }
        if 'private_dev' in selected_modules:
            pr_rows = conn.execute(
                f"SELECT * FROM private_dev_records WHERE {emp_sql} AND {doc_date_sql} AND {src_sql}",
                [*emp_args, *doc_date_args, *src_args],
            ).fetchall()
            for r in pr_rows:
                priv_outcomes['customer_count'] += 1
                if r['analyzed']:
                    priv_outcomes['analyzed_count'] += 1
                if r['manual_confirmed']:
                    priv_outcomes['confirmed_count'] += 1
                priv_outcomes['draft_count'] += int(r['draft_count'])
                priv_outcomes['followup_count'] += int(r['followup_count'])
                priv_outcomes['synced_followup_count'] += int(r['synced_followup_count'])
                if r['is_backfill']:
                    priv_outcomes['backfill_count'] += 1
                else:
                    priv_outcomes['realtime_count'] += 1

        # 6. Email outcomes
        email_outcomes = {
            'independent_work_count': 0, 'html_copy_total': 0,
            'eml_export_total': 0, 'png_export_total': 0,
            'total_output_count': 0, 'backfill_count': 0, 'realtime_count': 0,
        }
        if 'email' in selected_modules:
            em_rows = conn.execute(
                f"SELECT * FROM email_records WHERE {EMAIL_COMPLETION_SQL} AND {emp_sql} AND {doc_date_sql} AND {src_sql}",
                [*emp_args, *doc_date_args, *src_args],
            ).fetchall()
            for r in em_rows:
                email_outcomes['independent_work_count'] += 1
                email_outcomes['html_copy_total'] += int(r['html_copy_count'])
                email_outcomes['eml_export_total'] += int(r['eml_export_count'])
                email_outcomes['png_export_total'] += int(r['png_export_count'])
                email_outcomes['total_output_count'] += int(r['total_output_count'])
                if r['is_backfill']:
                    email_outcomes['backfill_count'] += 1
                else:
                    email_outcomes['realtime_count'] += 1

        # 7. Operation events breakdown from work_events
        mod_placeholders = ','.join('?' for _ in selected_modules)
        ev_rows = conn.execute(
            f"SELECT module, action, is_backfill, COUNT(*) AS cnt FROM work_events "
            f"WHERE module IN ({mod_placeholders}) AND {emp_sql} AND {ev_date_sql} AND {src_sql} AND {FORMAL_EVENT_SQL} "
            f"GROUP BY module, action, is_backfill",
            [*sorted(selected_modules), *emp_args, *ev_date_args, *src_args],
        ).fetchall()
        events_by_module: dict[str, dict[str, Any]] = {
            m: {'total_events': 0, 'realtime_events': 0, 'backfill_events': 0, 'actions': {}}
            for m in VALID_MODULES if m in selected_modules
        }
        total_events = 0
        realtime_events = 0
        backfill_events = 0
        for r in ev_rows:
            mod = r['module']
            act = r['action']
            cnt = int(r['cnt'])
            bf = int(r['is_backfill'])
            total_events += cnt
            if bf:
                backfill_events += cnt
            else:
                realtime_events += cnt
            if mod in events_by_module:
                events_by_module[mod]['total_events'] += cnt
                if bf:
                    events_by_module[mod]['backfill_events'] += cnt
                else:
                    events_by_module[mod]['realtime_events'] += cnt
                events_by_module[mod]['actions'][act] = events_by_module[mod]['actions'].get(act, 0) + cnt

        total_independent_outcomes = (
            quotation_outcomes['record_count']
            + pi_outcomes['record_count']
            + cipl_outcomes['record_count']
            + acq_outcomes['discovered_count']
            + priv_outcomes['customer_count']
            + email_outcomes['independent_work_count']
        )
        backfill_outcomes = (
            quotation_outcomes['backfill_count']
            + pi_outcomes['backfill_count']
            + cipl_outcomes['backfill_count']
            + acq_outcomes['backfill_count']
            + priv_outcomes['backfill_count']
            + email_outcomes['backfill_count']
        )
        realtime_outcomes = total_independent_outcomes - backfill_outcomes

        return {
            'filters': {
                'start_date': start_date,
                'end_date': end_date,
                'include_unknown_date': include_unknown,
                'modules': sorted(selected_modules),
                'employee_scope': scoped_employees if scoped_employees is not None else 'all',
                'source_type': params.get('source_type') or 'all',
            },
            'totals': {
                'independent_outcome_count': total_independent_outcomes,
                'realtime_outcome_count': realtime_outcomes,
                'backfill_outcome_count': backfill_outcomes,
                'operation_event_count': total_events,
                'realtime_event_count': realtime_events,
                'backfill_event_count': backfill_events,
            },
            'modules': {
                'quotation': {
                    'independent_outcomes': quotation_outcomes,
                    'operation_events': events_by_module.get('quotation', {'total_events': 0, 'realtime_events': 0, 'backfill_events': 0, 'actions': {}}),
                },
                'pi': {
                    'independent_outcomes': pi_outcomes,
                    'operation_events': events_by_module.get('pi', {'total_events': 0, 'realtime_events': 0, 'backfill_events': 0, 'actions': {}}),
                },
                'cipl': {
                    'independent_outcomes': cipl_outcomes,
                    'operation_events': events_by_module.get('cipl', {'total_events': 0, 'realtime_events': 0, 'backfill_events': 0, 'actions': {}}),
                },
                'acquisition': {
                    'independent_outcomes': acq_outcomes,
                    'operation_events': events_by_module.get('acquisition', {'total_events': 0, 'realtime_events': 0, 'backfill_events': 0, 'actions': {}}),
                },
                'private_dev': {
                    'independent_outcomes': priv_outcomes,
                    'operation_events': events_by_module.get('private_dev', {'total_events': 0, 'realtime_events': 0, 'backfill_events': 0, 'actions': {}}),
                },
                'email': {
                    'independent_outcomes': email_outcomes,
                    'operation_events': events_by_module.get('email', {'total_events': 0, 'realtime_events': 0, 'backfill_events': 0, 'actions': {}}),
                },
            },
        }

    # ------------------------------------------------------------------
    # Route 1: GET /api/work-analytics/summary
    # ------------------------------------------------------------------
    def query_summary(self, token: str, params: Mapping[str, str]) -> dict[str, Any]:
        _, scoped_employees = self.authenticate_and_authorize(token, params)
        self.ensure_backfilled()
        self.flush_spool()
        with self._lock:
            with self.connect() as conn:
                return self._aggregate_summary_conn(conn, scoped_employees, params)

    # ------------------------------------------------------------------
    # Route 2: GET /api/work-analytics/employees
    # ------------------------------------------------------------------
    def query_employees(self, token: str, params: Mapping[str, str]) -> dict[str, Any]:
        _, scoped_employees = self.authenticate_and_authorize(token, params)
        page, page_size, offset = self._parse_pagination(params)
        start_date, end_date, include_unknown = self._parse_date_filters(params)
        self.ensure_backfilled()
        self.flush_spool()

        directory = self._employee_directory()
        date_sql, date_args = self._build_date_where('stat_date', start_date, end_date, include_unknown)
        emp_sql, emp_args = self._build_emp_where('employee_id', scoped_employees)

        with self._lock:
            with self.connect() as conn:
                rows = conn.execute(
                    f"""SELECT
                            employee_id,
                            MAX(employee_name) AS employee_name,
                            MAX(department_id) AS department_id,
                            MAX(region) AS region,
                            SUM(quotation_record_count) AS quotation_record_count,
                            SUM(quotation_create_events + quotation_update_events) AS quotation_event_count,
                            ROUND(SUM(quotation_total_amount), 2) AS quotation_total_amount,
                            SUM(pi_record_count) AS pi_record_count,
                            SUM(pi_create_events + pi_update_events) AS pi_event_count,
                            SUM(pi_from_quote_count) AS pi_from_quote_count,
                            ROUND(SUM(pi_total_amount), 2) AS pi_total_amount,
                            SUM(cipl_record_count) AS cipl_record_count,
                            SUM(cipl_generate_events) AS cipl_event_count,
                            SUM(acq_discovered_count) AS acq_discovered_count,
                            SUM(acq_analyzed_count) AS acq_analyzed_count,
                            SUM(acq_reviewed_count) AS acq_reviewed_count,
                            SUM(acq_draft_count) AS acq_draft_count,
                            SUM(acq_event_count) AS acq_event_count,
                            SUM(priv_analyzed_count) AS priv_analyzed_count,
                            SUM(priv_confirmed_count) AS priv_confirmed_count,
                            SUM(priv_draft_count) AS priv_draft_count,
                            SUM(priv_followup_count) AS priv_followup_count,
                            SUM(priv_synced_count) AS priv_synced_count,
                            SUM(priv_event_count) AS priv_event_count,
                            SUM(email_work_count) AS email_work_count,
                            SUM(email_html_copy_events) AS email_html_copy_events,
                            SUM(email_eml_export_events) AS email_eml_export_events,
                            SUM(email_png_export_events) AS email_png_export_events,
                            SUM(email_event_count) AS email_event_count,
                            SUM(total_record_count) AS total_record_count,
                            SUM(total_event_count) AS total_event_count,
                            SUM(backfill_record_count) AS backfill_record_count,
                            SUM(realtime_record_count) AS realtime_record_count
                        FROM employee_daily_stats
                        WHERE {emp_sql} AND {date_sql}
                        GROUP BY employee_id""",
                    [*emp_args, *date_args],
                ).fetchall()

        by_emp = {r['employee_id']: dict(r) for r in rows}
        candidate_ids = set(by_emp.keys()) | set(directory.keys())
        if scoped_employees is not None:
            candidate_ids &= set(scoped_employees)

        items = []
        for eid in candidate_ids:
            info = directory.get(eid) or {}
            stat = by_emp.get(eid) or {}
            items.append({
                'employee_id': eid,
                'employee_name': info.get('employee_name') or stat.get('employee_name') or eid,
                'role': info.get('role') or 'salesperson',
                'enabled': info.get('enabled', True),
                'department_id': info.get('department_id') or stat.get('department_id') or '',
                'department_name': info.get('department_name') or '',
                'region': info.get('region') or stat.get('region') or '',
                'independent_outcome_count': int(stat.get('total_record_count') or 0),
                'operation_event_count': int(stat.get('total_event_count') or 0),
                'realtime_outcome_count': int(stat.get('realtime_record_count') or 0),
                'backfill_outcome_count': int(stat.get('backfill_record_count') or 0),
                'quotation_record_count': int(stat.get('quotation_record_count') or 0),
                'quotation_event_count': int(stat.get('quotation_event_count') or 0),
                'quotation_total_amount': float(stat.get('quotation_total_amount') or 0.0),
                'pi_record_count': int(stat.get('pi_record_count') or 0),
                'pi_event_count': int(stat.get('pi_event_count') or 0),
                'pi_from_quote_count': int(stat.get('pi_from_quote_count') or 0),
                'pi_total_amount': float(stat.get('pi_total_amount') or 0.0),
                'cipl_record_count': int(stat.get('cipl_record_count') or 0),
                'cipl_event_count': int(stat.get('cipl_event_count') or 0),
                'acq_discovered_count': int(stat.get('acq_discovered_count') or 0),
                'acq_analyzed_count': int(stat.get('acq_analyzed_count') or 0),
                'acq_reviewed_count': int(stat.get('acq_reviewed_count') or 0),
                'acq_draft_count': int(stat.get('acq_draft_count') or 0),
                'acq_event_count': int(stat.get('acq_event_count') or 0),
                'priv_analyzed_count': int(stat.get('priv_analyzed_count') or 0),
                'priv_confirmed_count': int(stat.get('priv_confirmed_count') or 0),
                'priv_draft_count': int(stat.get('priv_draft_count') or 0),
                'priv_followup_count': int(stat.get('priv_followup_count') or 0),
                'priv_synced_count': int(stat.get('priv_synced_count') or 0),
                'priv_event_count': int(stat.get('priv_event_count') or 0),
                'email_work_count': int(stat.get('email_work_count') or 0),
                'email_html_copy_events': int(stat.get('email_html_copy_events') or 0),
                'email_eml_export_events': int(stat.get('email_eml_export_events') or 0),
                'email_png_export_events': int(stat.get('email_png_export_events') or 0),
                'email_event_count': int(stat.get('email_event_count') or 0),
            })

        sort_by = str(params.get('sort_by') or 'independent_outcome_count').strip()
        sort_order = str(params.get('sort_order') or 'desc').strip().lower()
        allowed_sort = {
            'employee_id', 'employee_name', 'independent_outcome_count', 'operation_event_count',
            'quotation_record_count', 'quotation_total_amount', 'pi_record_count', 'pi_total_amount',
            'cipl_record_count', 'acq_discovered_count', 'priv_draft_count', 'email_work_count',
        }
        if sort_by not in allowed_sort:
            sort_by = 'independent_outcome_count'
        reverse = sort_order != 'asc'
        items.sort(key=lambda x: (x.get(sort_by, 0), x['employee_id']), reverse=reverse)

        total = len(items)
        return {
            'items': items[offset:offset + page_size],
            'pagination': {'page': page, 'page_size': page_size, 'offset': offset, 'total': total},
        }

    # ------------------------------------------------------------------
    # Route 3: GET /api/work-analytics/employees/{id}/summary
    # ------------------------------------------------------------------
    def query_employee_summary(self, token: str, employee_id: str, params: Mapping[str, str]) -> dict[str, Any]:
        _, scoped = self.authenticate_and_authorize(token, params, target_employee_id=employee_id)
        target_id = scoped[0]
        self.ensure_backfilled()
        self.flush_spool()
        emp_profile = self._resolve_employee(target_id)
        start_date, end_date, include_unknown = self._parse_date_filters(params)
        date_sql, date_args = self._build_date_where('stat_date', start_date, end_date, include_unknown)

        with self._lock:
            with self.connect() as conn:
                summary = self._aggregate_summary_conn(conn, [target_id], params)
                daily_rows = conn.execute(
                    f"""SELECT * FROM employee_daily_stats
                        WHERE employee_id = ? AND {date_sql}
                        ORDER BY CASE WHEN stat_date = 'unknown' THEN 1 ELSE 0 END, stat_date DESC""",
                    [target_id, *date_args],
                ).fetchall()
                monthly_map: dict[str, dict[str, Any]] = {}
                daily_list = []
                for r in daily_rows:
                    row_dict = dict(r)
                    row_dict['whatsapp_summary'] = json.loads(row_dict.pop('whatsapp_summary_json', '{}') or '{}')
                    daily_list.append(row_dict)
                    m_key = r['stat_date'][:7] if r['stat_date'] != 'unknown' and len(r['stat_date']) >= 7 else 'unknown'
                    m_bucket = monthly_map.setdefault(m_key, {
                        'month': m_key,
                        'independent_outcome_count': 0,
                        'operation_event_count': 0,
                        'quotation_record_count': 0,
                        'quotation_total_amount': 0.0,
                        'pi_record_count': 0,
                        'pi_total_amount': 0.0,
                        'cipl_record_count': 0,
                        'acq_discovered_count': 0,
                        'acq_draft_count': 0,
                        'priv_analyzed_count': 0,
                        'priv_draft_count': 0,
                        'email_work_count': 0,
                        'email_event_count': 0,
                    })
                    m_bucket['independent_outcome_count'] += int(r['total_record_count'])
                    m_bucket['operation_event_count'] += int(r['total_event_count'])
                    m_bucket['quotation_record_count'] += int(r['quotation_record_count'])
                    m_bucket['quotation_total_amount'] = round(m_bucket['quotation_total_amount'] + float(r['quotation_total_amount']), 2)
                    m_bucket['pi_record_count'] += int(r['pi_record_count'])
                    m_bucket['pi_total_amount'] = round(m_bucket['pi_total_amount'] + float(r['pi_total_amount']), 2)
                    m_bucket['cipl_record_count'] += int(r['cipl_record_count'])
                    m_bucket['acq_discovered_count'] += int(r['acq_discovered_count'])
                    m_bucket['acq_draft_count'] += int(r['acq_draft_count'])
                    m_bucket['priv_analyzed_count'] += int(r['priv_analyzed_count'])
                    m_bucket['priv_draft_count'] += int(r['priv_draft_count'])
                    m_bucket['email_work_count'] += int(r['email_work_count'])
                    m_bucket['email_event_count'] += int(r['email_event_count'])

        return {
            'employee': emp_profile,
            'summary': summary,
            'daily_breakdown': daily_list,
            'monthly_breakdown': list(monthly_map.values()),
        }

    # ------------------------------------------------------------------
    # Route 4: GET /api/work-analytics/employees/{id}/activities
    # ------------------------------------------------------------------
    def query_employee_activities(self, token: str, employee_id: str, params: Mapping[str, str]) -> dict[str, Any]:
        _, scoped = self.authenticate_and_authorize(token, params, target_employee_id=employee_id)
        target_id = scoped[0]
        page, page_size, offset = self._parse_pagination(params)
        start_date, end_date, include_unknown = self._parse_date_filters(params)
        selected_modules = self._parse_modules(params)
        action_filter = str(params.get('action') or '').strip().lower()
        src_sql, src_args = self._build_source_where(params)
        date_sql, date_args = self._build_date_where('event_date', start_date, end_date, include_unknown)

        mod_placeholders = ','.join('?' for _ in selected_modules)
        where_parts = ['employee_id = ?', f'module IN ({mod_placeholders})', date_sql, src_sql, FORMAL_EVENT_SQL]
        where_args: list[Any] = [target_id, *selected_modules, *date_args, *src_args]
        if action_filter:
            where_parts.append('action = ?')
            where_args.append(action_filter)

        where_clause = ' AND '.join(where_parts)
        sort_order = 'ASC' if str(params.get('sort_order') or 'desc').strip().lower() == 'asc' else 'DESC'

        self.ensure_backfilled()
        self.flush_spool()
        with self._lock:
            with self.connect() as conn:
                total = conn.execute(f'SELECT COUNT(*) FROM work_events WHERE {where_clause}', where_args).fetchone()[0]
                rows = conn.execute(
                    f"""SELECT * FROM work_events
                        WHERE {where_clause}
                        ORDER BY occurred_at {sort_order}, recorded_at {sort_order}, event_id {sort_order}
                        LIMIT ? OFFSET ?""",
                    [*where_args, page_size, offset],
                ).fetchall()

        items = []
        for r in rows:
            item = dict(r)
            try:
                item['payload'] = json.loads(item.pop('payload_json', '{}') or '{}')
            except Exception:
                item['payload'] = {}
            items.append(item)

        return {
            'employee_id': target_id,
            'items': items,
            'pagination': {'page': page, 'page_size': page_size, 'offset': offset, 'total': total},
        }

    # ------------------------------------------------------------------
    # Route 5: GET /api/work-analytics/modules/{module}/records
    # ------------------------------------------------------------------
    def query_module_records(self, token: str, module_name: str, params: Mapping[str, str]) -> dict[str, Any]:
        _, scoped_employees = self.authenticate_and_authorize(token, params)
        canonical_mod = self._parse_modules(params, explicit_module=module_name)[0]
        page, page_size, offset = self._parse_pagination(params)
        start_date, end_date, include_unknown = self._parse_date_filters(params)
        emp_sql, emp_args = self._build_emp_where('employee_id', scoped_employees)
        src_sql, src_args = self._build_source_where(params)
        date_sql, date_args = self._build_date_where('record_date', start_date, end_date, include_unknown)
        sort_order = 'ASC' if str(params.get('sort_order') or 'desc').strip().lower() == 'asc' else 'DESC'

        self.ensure_backfilled()
        self.flush_spool()

        with self._lock:
            with self.connect() as conn:
                if canonical_mod in ('quotation', 'pi', 'cipl'):
                    where_clause = f'doc_type = ? AND {emp_sql} AND {date_sql} AND {src_sql}'
                    where_args = [canonical_mod, *emp_args, *date_args, *src_args]
                    sort_col = 'total_amount' if params.get('sort_by') == 'total_amount' else 'record_date'
                    total = conn.execute(f'SELECT COUNT(*) FROM document_records WHERE {where_clause}', where_args).fetchone()[0]
                    rows = conn.execute(
                        f'SELECT * FROM document_records WHERE {where_clause} ORDER BY {sort_col} {sort_order}, record_id {sort_order} LIMIT ? OFFSET ?',
                        [*where_args, page_size, offset],
                    ).fetchall()
                    items = []
                    for r in rows:
                        d = dict(r)
                        d['models'] = json.loads(d.pop('models_json', '[]') or '[]')
                        d['source_pi_ids'] = json.loads(d.pop('source_pi_ids_json', '[]') or '[]')
                        d['source_invoice_nos'] = json.loads(d.pop('source_invoice_nos_json', '[]') or '[]')
                        d['extra'] = json.loads(d.pop('extra_json', '{}') or '{}')
                        items.append(d)
                elif canonical_mod == 'acquisition':
                    where_clause = f'{emp_sql} AND {date_sql} AND {src_sql}'
                    where_args = [*emp_args, *date_args, *src_args]
                    total = conn.execute(f'SELECT COUNT(*) FROM acquisition_records WHERE {where_clause}', where_args).fetchone()[0]
                    rows = conn.execute(
                        f'SELECT * FROM acquisition_records WHERE {where_clause} ORDER BY record_date {sort_order}, record_id {sort_order} LIMIT ? OFFSET ?',
                        [*where_args, page_size, offset],
                    ).fetchall()
                    items = []
                    for r in rows:
                        d = dict(r)
                        d['extra'] = json.loads(d.pop('extra_json', '{}') or '{}')
                        items.append(d)
                elif canonical_mod == 'private_dev':
                    where_clause = f'{emp_sql} AND {date_sql} AND {src_sql}'
                    where_args = [*emp_args, *date_args, *src_args]
                    total = conn.execute(f'SELECT COUNT(*) FROM private_dev_records WHERE {where_clause}', where_args).fetchone()[0]
                    rows = conn.execute(
                        f'SELECT * FROM private_dev_records WHERE {where_clause} ORDER BY record_date {sort_order}, record_id {sort_order} LIMIT ? OFFSET ?',
                        [*where_args, page_size, offset],
                    ).fetchall()
                    items = []
                    for r in rows:
                        d = dict(r)
                        d['extra'] = json.loads(d.pop('extra_json', '{}') or '{}')
                        items.append(d)
                else:  # email
                    where_clause = f'{EMAIL_COMPLETION_SQL} AND {emp_sql} AND {date_sql} AND {src_sql}'
                    where_args = [*emp_args, *date_args, *src_args]
                    total = conn.execute(f'SELECT COUNT(*) FROM email_records WHERE {where_clause}', where_args).fetchone()[0]
                    rows = conn.execute(
                        f'SELECT * FROM email_records WHERE {where_clause} ORDER BY record_date {sort_order}, record_id {sort_order} LIMIT ? OFFSET ?',
                        [*where_args, page_size, offset],
                    ).fetchall()
                    items = []
                    for r in rows:
                        d = dict(r)
                        d['models'] = json.loads(d.pop('models_json', '[]') or '[]')
                        d['extra'] = json.loads(d.pop('extra_json', '{}') or '{}')
                        items.append(d)

        return {
            'module': canonical_mod,
            'items': items,
            'pagination': {'page': page, 'page_size': page_size, 'offset': offset, 'total': total},
        }

    # ------------------------------------------------------------------
    # Route 6: GET /api/work-analytics/trends
    # ------------------------------------------------------------------
    def query_trends(self, token: str, params: Mapping[str, str]) -> dict[str, Any]:
        from controlled.authority import reject
        _, scoped_employees = self.authenticate_and_authorize(token, params)
        granularity = str(params.get('granularity') or 'day').strip().lower()
        if granularity not in ('day', 'month'):
            reject('invalid', 'granularity 参数仅支持 day 或 month')
        start_date, end_date, include_unknown = self._parse_date_filters(params)
        emp_sql, emp_args = self._build_emp_where('employee_id', scoped_employees)
        date_sql, date_args = self._build_date_where('stat_date', start_date, end_date, include_unknown)
        sort_order = 'DESC' if str(params.get('sort_order') or 'asc').strip().lower() == 'desc' else 'ASC'

        period_expr = "CASE WHEN stat_date = 'unknown' THEN 'unknown' ELSE substr(stat_date, 1, 7) END" if granularity == 'month' else 'stat_date'

        self.ensure_backfilled()
        self.flush_spool()
        with self._lock:
            with self.connect() as conn:
                rows = conn.execute(
                    f"""SELECT
                            {period_expr} AS period,
                            COUNT(DISTINCT employee_id) AS active_employee_count,
                            SUM(quotation_record_count) AS quotation_record_count,
                            SUM(quotation_create_events + quotation_update_events) AS quotation_event_count,
                            ROUND(SUM(quotation_total_amount), 2) AS quotation_total_amount,
                            SUM(pi_record_count) AS pi_record_count,
                            SUM(pi_create_events + pi_update_events) AS pi_event_count,
                            ROUND(SUM(pi_total_amount), 2) AS pi_total_amount,
                            SUM(cipl_record_count) AS cipl_record_count,
                            SUM(cipl_generate_events) AS cipl_event_count,
                            SUM(acq_discovered_count) AS acq_discovered_count,
                            SUM(acq_analyzed_count) AS acq_analyzed_count,
                            SUM(acq_reviewed_count) AS acq_reviewed_count,
                            SUM(acq_draft_count) AS acq_draft_count,
                            SUM(acq_event_count) AS acq_event_count,
                            SUM(priv_analyzed_count) AS priv_analyzed_count,
                            SUM(priv_confirmed_count) AS priv_confirmed_count,
                            SUM(priv_draft_count) AS priv_draft_count,
                            SUM(priv_followup_count) AS priv_followup_count,
                            SUM(priv_synced_count) AS priv_synced_count,
                            SUM(priv_event_count) AS priv_event_count,
                            SUM(email_work_count) AS email_work_count,
                            SUM(email_html_copy_events) AS email_html_copy_events,
                            SUM(email_eml_export_events) AS email_eml_export_events,
                            SUM(email_png_export_events) AS email_png_export_events,
                            SUM(email_event_count) AS email_event_count,
                            SUM(total_record_count) AS independent_outcome_count,
                            SUM(total_event_count) AS operation_event_count,
                            SUM(backfill_record_count) AS backfill_outcome_count,
                            SUM(realtime_record_count) AS realtime_outcome_count
                        FROM employee_daily_stats
                        WHERE {emp_sql} AND {date_sql}
                        GROUP BY period
                        ORDER BY CASE WHEN period = 'unknown' THEN 1 ELSE 0 END, period {sort_order}""",
                    [*emp_args, *date_args],
                ).fetchall()

        return {
            'granularity': granularity,
            'series': [dict(r) for r in rows],
        }

    # ------------------------------------------------------------------
    # Route 7: GET /api/work-analytics/metrics
    # ------------------------------------------------------------------
    def query_metrics(self, token: str, params: Mapping[str, str]) -> dict[str, Any]:
        _, scoped_employees = self.authenticate_and_authorize(token, params)
        self.ensure_backfilled()
        self.flush_spool()
        with self._lock:
            with self.connect() as conn:
                summary = self._aggregate_summary_conn(conn, scoped_employees, params)
        return {
            'definitions': {
                'distinction_rule': '所有模块均严格区分「独立业务成果数 (independent_outcomes)」与「操作事件次数 (operation_events)」，并区分「实时采集 (realtime / client_report)」与「历史回填 (backfill)」。',
                'modules': {
                    'quotation': {
                        'independent_outcomes': '按标准化报价单号 (number_key) 去重的独立报价单记录数、已转 PI 数、合计报价金额、去重客户数与去重型号数。',
                        'operation_events': '按唯一 event_id 去重的报价新建 (create)、修改 (update)、转 PI (convert_to_pi) 事件次数。',
                    },
                    'pi': {
                        'independent_outcomes': '按标准化 PI 发票号去重的独立 PI 单据记录数、关联报价单的 PI 数与合计金额。',
                        'operation_events': '按唯一 event_id 去重的 PI 新建 (create) 与修改 (update) 事件次数。',
                    },
                    'cipl': {
                        'independent_outcomes': '正式生成的独立 CI&PL 单据记录数及所覆盖的来源 PI 数量（不采集生成文件本体）。',
                        'operation_events': 'CI&PL 正式生成 (generate) 与归档结果 (archive) 分开记录。归档不增加生成次数或单据成果数。',
                    },
                    'acquisition': {
                        'independent_outcomes': '按员工+客户域名标识 (lead_id) 去重的发现新客数、已完成 AI 分析客户数、已人工核实客户数、已生成开发信草稿客户数。',
                        'operation_events': '新客模块发生的 discover / analyze / review / draft 操作事件次数。',
                    },
                    'private_dev': {
                        'independent_outcomes': '按员工+孚盟客户 ID 去重的私域背调客户数、已人工确认客户数、营销草稿数、已确认跟进数与已同步孚盟数。',
                        'operation_events': '私域模块发生的 analyze (背调) / confirm (人工确认) / draft (草稿) / followup_sync (跟进同步) 操作事件次数。',
                    },
                    'email': {
                        'independent_outcomes': '按邮件内容签名 (work_signature) 去重的独立邮件作品数（仅统计至少执行过一次正式复制或导出的作品，实时预览与输入变化不计入）。',
                        'operation_events': '仅统计客户端确认成功的 HTML 复制 (html_copy)、EML 导出 (eml_export) 和 PNG 导出 (png_export)。',
                    },
                },
            },
            'current_values': summary,
        }

    # ------------------------------------------------------------------
    # Route 8: GET /api/work-analytics/health
    # ------------------------------------------------------------------
    def query_health(self, token: str, params: Mapping[str, str]) -> dict[str, Any]:
        user, _ = self.authenticate_and_authorize(token, params)
        is_admin = user.get('role') == 'admin'
        spool_before = self.pending_spool_count()
        flush_res = self.flush_spool()
        db_ok = False
        wal_mode = ''
        counts = {}
        sync_states = []
        error_msg = ''
        try:
            self._ensure_schema()
            with self._lock:
                with self.connect() as conn:
                    wal_mode = str(conn.execute('PRAGMA journal_mode;').fetchone()[0])
                    db_ok = True
                    if is_admin:
                        counts = self._table_counts_conn(conn)
                        for r in conn.execute('SELECT * FROM analytics_sync_state ORDER BY sync_key'):
                            d = dict(r)
                            try:
                                d['reconciliation'] = json.loads(d.pop('reconciliation_json', '{}') or '{}')
                            except Exception:
                                d['reconciliation'] = {}
                            sync_states.append(d)
        except Exception as exc:
            error_msg = str(exc)

        result = {
            'status': 'healthy' if db_ok and flush_res['pending'] == 0 else ('degraded' if db_ok else 'unavailable'),
            'database_ok': db_ok,
            'journal_mode': wal_mode,
            'pending_spool_events': flush_res['pending'],
            'replayed_spool_events': flush_res['replayed'],
            'spool_before_check': spool_before,
            'checked_at': now_iso(),
        }
        if is_admin:
            result['db_path'] = str(self.db_path)
            result['table_counts'] = counts
            result['sync_state'] = sync_states
            if error_msg:
                result['error'] = error_msg
        return result

    # ------------------------------------------------------------------
    # HTTP GET Route Dispatcher & RPC Handler
    # ------------------------------------------------------------------
    def handle_http_get(self, raw_path: str, headers: Mapping[str, str]) -> tuple[int, dict[str, Any]]:
        """Dispatch GET /api/work-analytics/... requests and return (http_status, response_dict)."""
        from urllib.parse import parse_qs, unquote, urlsplit
        from controlled.authority import ServiceError

        try:
            auth_headers = headers.get_all('Authorization', []) if hasattr(headers, 'get_all') else [headers.get('Authorization', '')]
            auth_headers = [h for h in auth_headers if h]
            if len(auth_headers) > 1:
                raise ServiceError('invalid', '认证头无效')
            header = auth_headers[0] if auth_headers else ''
            token = header[7:].strip() if header.startswith('Bearer ') else ''
            if not token:
                raise ServiceError('unauthorized', '未提供有效的 Bearer 登录凭证')

            parsed = urlsplit(raw_path)
            path = parsed.path.rstrip('/') or '/'
            raw_qs = parse_qs(parsed.query, keep_blank_values=False)
            params = {k: v[-1] for k, v in raw_qs.items() if v}

            prefix = '/api/work-analytics'
            if not path.startswith(prefix):
                raise ServiceError('not_found', '不支持的请求路径')
            subpath = path[len(prefix):] or '/'

            if subpath == '/summary':
                data = self.query_summary(token, params)
            elif subpath == '/employees':
                data = self.query_employees(token, params)
            elif subpath == '/trends':
                data = self.query_trends(token, params)
            elif subpath == '/metrics':
                data = self.query_metrics(token, params)
            elif subpath == '/health':
                data = self.query_health(token, params)
            else:
                m_emp_sum = re.fullmatch(r'/employees/([^/]+)/summary', subpath)
                m_emp_act = re.fullmatch(r'/employees/([^/]+)/activities', subpath)
                m_mod_rec = re.fullmatch(r'/modules/([^/]+)/records', subpath)
                if m_emp_sum:
                    emp_id = unquote(m_emp_sum.group(1))
                    data = self.query_employee_summary(token, emp_id, params)
                elif m_emp_act:
                    emp_id = unquote(m_emp_act.group(1))
                    data = self.query_employee_activities(token, emp_id, params)
                elif m_mod_rec:
                    mod_name = unquote(m_mod_rec.group(1))
                    data = self.query_module_records(token, mod_name, params)
                else:
                    raise ServiceError('not_found', '不支持的统计接口路径')

            return 200, {'ok': True, 'data': data}
        except ServiceError as exc:
            status = {
                'unauthorized': 401,
                'password_change_required': 403,
                'permissions_changed': 403,
                'forbidden': 403,
                'not_found': 404,
                'conflict': 409,
                'busy': 503,
            }.get(exc.code, 400)
            return status, {'ok': False, 'code': exc.code, 'message': str(exc)}
        except ValueError as exc:
            return 400, {'ok': False, 'code': 'invalid', 'message': str(exc)}
        except Exception:
            return 500, {'ok': False, 'code': 'internal', 'message': '统计查询服务暂时不可用'}

    def handle_rpc(self, operation: str, body: Mapping[str, Any], token: str) -> Any:
        """Handle `analytics.*` operations sent over POST `/v1/call`."""
        from controlled.authority import reject
        action = operation.removeprefix('analytics.')
        with self.authority.lock:
            user = self.authority._account(token)
            if user.get('must_change_password'):
                reject('password_change_required', '请先修改密码')
            user = deepcopy(user)

        if action == 'report':
            return self.report_client_events(user, body)
        if action == 'backfill':
            if user.get('role') != 'admin':
                reject('forbidden', '仅管理员可执行历史数据回填')
            return self.backfill_all()
        if action == 'recompute':
            if user.get('role') != 'admin':
                reject('forbidden', '仅管理员可触发统计重算')
            self.flush_spool()
            self.recompute_daily_stats()
            return {'recomputed': True, 'recomputed_at': now_iso()}
        if action == 'whatsapp_summary':
            if user.get('role') != 'admin':
                reject('forbidden', '仅管理员或授权汇总服务可写入 WhatsApp 统计汇总')
            return self._apply_operation_direct('whatsapp_summary', dict(body, user=user), recompute=False)
        reject('invalid', '不支持的统计操作')
