# -*- coding: utf-8 -*-
from pathlib import Path
from types import SimpleNamespace
import json
import sqlite3

from controlled.work_analytics import WorkAnalyticsService


def _service(tmp_path: Path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'clients.json').write_text(json.dumps({'clients': [
        {'customer_id': '11111111-1111-1111-1111-111111111111', 'bill_code': 'FM-001'},
        {'customer_id': '22222222-2222-2222-2222-222222222222', 'bill_code': 'FM-002'},
    ]}), encoding='utf-8')
    return WorkAnalyticsService(SimpleNamespace(data=str(data)), db_path=data / 'analytics.sqlite3')


def _quotation_record(service, bill_code=''):
    return service._build_quotation_record({
        'quotation_id': 'Q-1', 'quote_no': 'Q-1', 'created_by': 'alice',
        'client': {'customer_id': '11111111-1111-1111-1111-111111111111',
                   'bill_code': bill_code, 'company_name': 'Acme'},
        'products': [{'model': 'M-1', 'quantity': 2, 'unit_price': 3}],
    })


def test_quotation_resolves_bill_code_and_upserts(tmp_path):
    service = _service(tmp_path)
    record = _quotation_record(service)
    assert record['customer_id'] == '11111111-1111-1111-1111-111111111111'
    assert record['bill_code'] == 'FM-001'
    with service.connect() as conn:
        assert service._upsert_document_record_conn(conn, record)[0] == 'inserted'
        row = conn.execute('SELECT customer_id, bill_code FROM document_records').fetchone()
        assert tuple(row) == ('11111111-1111-1111-1111-111111111111', 'FM-001')


def test_pi_resolves_explicit_and_mapped_bill_code(tmp_path):
    service = _service(tmp_path)
    base = {'pi_id': 'PI-1', 'invoice': {'invoice_no': 'PI-1'}, 'created_by': 'alice',
            'buyer': {'customer_id': '22222222-2222-2222-2222-222222222222', 'company_name': 'Acme'},
            'products': [{'model': 'M-1', 'quantity': 1, 'unit_price': 5}]}
    assert service._build_pi_record(base)['bill_code'] == 'FM-002'
    base['buyer']['bill_code'] = 'FM-EXPLICIT'
    assert service._build_pi_record(base)['bill_code'] == 'FM-EXPLICIT'


def test_old_database_migrates_and_backfill_is_idempotent(tmp_path):
    service = _service(tmp_path)
    with service.connect() as conn:
        conn.execute('DROP TABLE document_records')
        conn.execute('''CREATE TABLE document_records (
            record_id TEXT PRIMARY KEY, doc_type TEXT NOT NULL, doc_no TEXT NOT NULL,
            doc_id TEXT NOT NULL DEFAULT '', employee_id TEXT NOT NULL,
            employee_name TEXT NOT NULL DEFAULT '', operator_name TEXT NOT NULL DEFAULT '',
            customer_id TEXT NOT NULL DEFAULT '', customer_name TEXT NOT NULL DEFAULT '',
            customer_country TEXT NOT NULL DEFAULT '', currency TEXT NOT NULL DEFAULT '',
            total_amount REAL, models_json TEXT NOT NULL DEFAULT '[]',
            model_count INTEGER NOT NULL DEFAULT 0, item_count INTEGER NOT NULL DEFAULT 0,
            total_qty REAL, status TEXT NOT NULL DEFAULT '', related_quote_no TEXT NOT NULL DEFAULT '',
            related_quotation_id TEXT NOT NULL DEFAULT '', source_pi_ids_json TEXT NOT NULL DEFAULT '[]',
            source_invoice_nos_json TEXT NOT NULL DEFAULT '[]', revision_hash TEXT NOT NULL DEFAULT '',
            version_count INTEGER NOT NULL DEFAULT 1, doc_date TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT '',
            record_date TEXT NOT NULL DEFAULT 'unknown', source_type TEXT NOT NULL DEFAULT 'realtime',
            source_ref TEXT NOT NULL DEFAULT '', is_backfill INTEGER NOT NULL DEFAULT 0,
            extra_json TEXT NOT NULL DEFAULT '{}')''')
        conn.execute("INSERT INTO document_records(record_id, doc_type, doc_no, employee_id, customer_id) VALUES ('pi:1','pi','PI-1','alice','22222222-2222-2222-2222-222222222222')")
    service._initialized = False
    service._ensure_schema()
    assert service.backfill_bill_codes() == {'updated': 1}
    assert service.backfill_bill_codes() == {'updated': 0}
    with service.connect() as conn:
        assert conn.execute('SELECT bill_code FROM document_records').fetchone()[0] == 'FM-002'


def test_upsert_backfills_empty_bill_code_without_overwriting(tmp_path):
    service = _service(tmp_path)
    record = _quotation_record(service)
    with service.connect() as conn:
        service._upsert_document_record_conn(conn, record)
        conn.execute("UPDATE document_records SET bill_code = ''")
        record['bill_code'] = ''
        service._upsert_document_record_conn(conn, record)
        assert conn.execute('SELECT bill_code FROM document_records').fetchone()[0] == 'FM-001'
        conn.execute("UPDATE document_records SET bill_code = 'KEEP-ME'")
        service._upsert_document_record_conn(conn, record)
        assert conn.execute('SELECT bill_code FROM document_records').fetchone()[0] == 'KEEP-ME'


def test_backfill_uses_document_archives_when_no_clients_master(tmp_path):
    """Live isolated server has no clients.json; archives are the only source."""
    from utils.customer_identity import fuma_customer_id

    data = tmp_path / 'data'
    data.mkdir()
    code = 'IN24827342'
    customer_id = fuma_customer_id(bill_code=code)
    (data / 'quotations.json').write_text(json.dumps({'quotations': [
        {'quote_no': 'Q-ARCH', 'client': {'bill_code': code, 'company_name': 'Archived Co'}},
    ]}), encoding='utf-8')
    (data / 'order.json').write_text(json.dumps({'orders': [
        {'invoice': {'invoice_no': 'PI-ARCH'},
         'buyer': {'bill_code': code, 'company_name': 'Archived Co'}},
    ]}), encoding='utf-8')
    service = WorkAnalyticsService(SimpleNamespace(data=str(data)), db_path=data / 'analytics.sqlite3')
    with service.connect() as conn:
        conn.execute(
            "INSERT INTO document_records(record_id, doc_type, doc_no, employee_id, customer_id) VALUES (?,?,?,?,?)",
            ('quotation:arch', 'quotation', 'Q-ARCH', 'alice', customer_id))
        conn.execute(
            "INSERT INTO document_records(record_id, doc_type, doc_no, employee_id, customer_id) VALUES (?,?,?,?,?)",
            ('pi:arch', 'pi', 'PI-ARCH', 'alice', customer_id))
    assert service.backfill_bill_codes() == {'updated': 2}
    with service.connect() as conn:
        assert {row[0] for row in conn.execute('SELECT bill_code FROM document_records')} == {code}
    assert service.backfill_bill_codes() == {'updated': 0}


def test_resolve_bill_code_from_archive_when_client_lacks_explicit_code(tmp_path):
    from utils.customer_identity import fuma_customer_id

    data = tmp_path / 'data'
    data.mkdir()
    code = 'CA4522'
    (data / 'quotations.json').write_text(json.dumps({'quotations': [
        {'quote_no': 'Q-1', 'client': {'bill_code': code, 'company_name': 'Acme'}},
    ]}), encoding='utf-8')
    service = WorkAnalyticsService(SimpleNamespace(data=str(data)), db_path=data / 'analytics.sqlite3')
    assert service._resolve_bill_code({}, fuma_customer_id(bill_code=code)) == code
    assert service._resolve_bill_code({}, '') == ''
