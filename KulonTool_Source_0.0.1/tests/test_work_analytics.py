# -*- coding: utf-8 -*-
"""Comprehensive automated tests for KULON TOOL Work Analytics & HTTP API."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import http.client
import json
from pathlib import Path
import sqlite3
import threading
import urllib.parse

import pytest

import config
from core import auth
from controlled.authority import Authority, ServiceError
from controlled.client import Client
from controlled.email_service import EmailService
from controlled.service_http import make_service_server
from modules.email.catalog import CatalogSnapshot
from modules.marketing.store import MarketingStore
from modules.private_development.store import ResearchStore


def _setup_isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr('controlled.work_analytics.now_iso', lambda: '2026-11-05T15:00:00+08:00')
    root = tmp_path / 'kulontool-isolated'
    data_dir = root / 'data'
    files_dir = root / 'files'
    state_dir = root / 'state'
    local_dir = root / 'local'
    for d in (data_dir, files_dir, state_dir, local_dir):
        d.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv('KULONTOOL_CONTROLLED_ROLE', 'service')
    monkeypatch.setenv('KULONTOOL_DATA_DIR', str(data_dir))
    monkeypatch.setenv('KULONTOOL_BUSINESS_ROOT', str(files_dir))
    monkeypatch.setattr(config, 'DATA_DIR', str(data_dir))
    monkeypatch.setattr(config, 'LOCAL_USER_DIR', str(local_dir))
    monkeypatch.setattr(config, 'get_business_files_root', lambda: str(files_dir))
    monkeypatch.setattr(auth, 'USERS_FILE', str(data_dir / 'users.json'))
    monkeypatch.setattr(auth, 'OPERATORS_FILE', str(data_dir / 'operators.json'))

    assert auth.ensure_default_admins()
    ok, _ = auth.initialize_admin_password('AdminPass123!')
    assert ok

    # Ensure operators exist for email signature binding
    auth.add_operator('monica', 'Monica', region='欧洲区', email='Monica@kulon.com')
    auth.update_operator('monica', display_name='Monica', region='欧洲区', email='Monica@kulon.com')
    auth.add_operator('amanda', 'Amanda', region='北美区', email='Amanda@kulon.com')
    auth.update_operator('amanda', display_name='Amanda', region='北美区', email='Amanda@kulon.com')

    # Add two salesperson accounts: alice and bob
    ok_a, msg_a = auth.add_user(
        'alice', 'Alice Zhang', 'salesperson', 'AlicePass123!',
        permissions=[], region='欧洲区', assigned_operators=['monica'],
    )
    assert ok_a, msg_a
    ok_b, msg_b = auth.add_user(
        'bob', 'Bob Li', 'salesperson', 'BobPass123!',
        permissions=[], region='北美区', assigned_operators=['amanda'],
    )
    assert ok_b, msg_b

    catalog_data = {
        'contract_version': 'catalog-v1',
        'products': [
            {
                'brand': 'MEANWELL',
                'model': 'LRS-350-24',
                'family': 'LRS-350',
                'category': 'AC/DC',
                'price': '18.50',
                'currency': 'USD',
                'availability': 'In stock',
                'imageUrl': 'https://www.meanwell.com/img/lrs.png',
                'imageSource': 'official',
                'quoteDate': '2026-10-01',
                'source': {'id': 'src-1', 'date': '2026-10-01', 'version': 'v1'},
            }
        ],
    }
    snapshot = CatalogSnapshot(json.dumps(catalog_data).encode('utf-8'))
    sig_bindings = {
        'monica': {'compiler_key': 'Monica', 'verified_email': 'Monica@kulon.com'},
        'amanda': {'compiler_key': 'Amanda', 'verified_email': 'Amanda@kulon.com'},
    }
    email_svc = EmailService(lambda: snapshot, lambda: sig_bindings)

    authority = Authority(local_documents=True, department_access=True, email_service=email_svc)
    # Assign alice and bob to sales department with all sales + email + marketing + private_development permissions
    dept_doc = authority.departments.read()
    policy = dept_doc['document']
    for dept in policy['departments']:
        if dept['id'] == 'sales':
            for perm in ('tab.email', 'email.export', 'tab.marketing', 'tab.private_development'):
                if perm not in dept['permissions']:
                    dept['permissions'].append(perm)
    policy['assignments']['alice'] = 'sales'
    policy['assignments']['bob'] = 'sales'
    authority.departments.save({'revision': dept_doc['revision'], 'document': policy}, auth.load_users())

    return root, data_dir, authority


def _http_get(port: int, path: str, token: str = '') -> tuple[int, dict]:
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        headers = {'Authorization': f'Bearer {token}'} if token else {}
        conn.request('GET', path, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode('utf-8')
        return resp.status, json.loads(raw)
    finally:
        conn.close()


def _http_post_call(port: int, operation: str, body: dict, token: str = '') -> tuple[int, dict]:
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        payload = json.dumps({'operation': operation, 'body': body}, ensure_ascii=False).encode('utf-8')
        headers = {
            'Content-Type': 'application/json',
            'Content-Length': str(len(payload)),
        }
        if token:
            headers['Authorization'] = f'Bearer {token}'
        conn.request('POST', '/v1/call', body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode('utf-8')
        return resp.status, json.loads(raw)
    finally:
        conn.close()


def test_schema_wal_and_six_modules_collection(tmp_path, monkeypatch):
    _, data_dir, authority = _setup_isolated_env(tmp_path, monkeypatch)
    analytics = authority._analytics()

    # Verify DB file location & WAL mode
    assert analytics.db_path == data_dir / 'work_analytics.sqlite3'
    with analytics.connect() as conn:
        journal_mode = conn.execute('PRAGMA journal_mode;').fetchone()[0]
        busy_timeout = conn.execute('PRAGMA busy_timeout;').fetchone()[0]
        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert journal_mode.lower() == 'wal'
    assert busy_timeout >= 5000
    assert {
        'work_events',
        'document_records',
        'acquisition_records',
        'private_dev_records',
        'email_records',
        'employee_daily_stats',
        'analytics_sync_state',
    } <= tables

    # Login as alice, bob, and admin
    alice_login = authority.handle('login', {'username': 'alice', 'password': 'AlicePass123!'})
    bob_login = authority.handle('login', {'username': 'bob', 'password': 'BobPass123!'})
    admin_login = authority.handle('login', {'username': 'admin', 'password': 'AdminPass123!'})
    alice_token = alice_login['token']
    bob_token = bob_login['token']
    admin_token = admin_login['token']

    # 1. Module: Quotation (Create & Modify & Unchanged snapshot row deduplication)
    q_read = authority.handle('read', {'collection': 'quotations'}, alice_token)
    quote_row = {
        'quote_no': 'KLQ-ALC-261105F-ACME',
        'quotation_id': 'QUOTATION_KLQ-ALC-261105-ACME',
        'quote_date': '2026-11-05',
        'currency_code': 'USD',
        'total_amount_with_shipping': '1850.00',
        'status': 'pending',
        'client': {'customer_id': 'CUST-001', 'company_name': 'Acme Power GmbH', 'address_country': 'Germany'},
        'products': [
            {'model': 'LRS-350-24', 'qty': 50, 'unit_price': 18.5, 'amount': 925.0},
            {'model': 'NDR-240-24', 'qty': 25, 'unit_price': 37.0, 'amount': 925.0},
        ],
    }
    q_write1 = authority.handle(
        'write',
        {'collection': 'quotations', 'revision': q_read['revision'], 'document': {'quotations': [quote_row]}},
        alice_token,
    )
    # Modify the quotation (update price/amount)
    quote_row_v2 = deepcopy(quote_row)
    quote_row_v2['total_amount_with_shipping'] = '2000.00'
    quote_row_v2['products'][0]['unit_price'] = 21.5
    quote_row_v2['products'][0]['amount'] = 1075.0
    q_write2 = authority.handle(
        'write',
        {'collection': 'quotations', 'revision': q_write1['revision'], 'document': {'quotations': [quote_row_v2]}},
        alice_token,
    )
    # Save a second quotation while keeping the first quotation unchanged in the snapshot
    quote_row_2 = {
        'quote_no': 'KLQ-ALC-261105S-BETA',
        'quotation_id': 'QUOTATION_KLQ-ALC-261105-BETA',
        'quote_date': '2026-11-05',
        'currency_code': 'USD',
        'total_amount_with_shipping': '500.00',
        'status': 'pending',
        'client': {'customer_id': 'CUST-002', 'company_name': 'Beta Lighting Ltd', 'address_country': 'UK'},
        'products': [{'model': 'HLG-150H-24A', 'qty': 10, 'unit_price': 50.0, 'amount': 500.0}],
    }
    authority.handle(
        'write',
        {'collection': 'quotations', 'revision': q_write2['revision'], 'document': {'quotations': [quote_row_v2, quote_row_2]}},
        alice_token,
    )

    # 2. Module: PI (Create with linked quotation & Update)
    o_read = authority.handle('read', {'collection': 'orders'}, alice_token)
    source_rev = authority.handle('read', {'collection': 'quotations'}, alice_token)['document']['quotations'][0]['_service_revision']
    pi_row = {
        'order_id': 'PI_KL-261105-ACME',
        'pi_id': 'PI_KL-261105-ACME',
        'created_at': '2026-11-05 10:30',
        'currency_code': 'USD',
        '_service_quote_revision': source_rev,
        'buyer': {'customer_id': 'CUST-001', 'company_name': 'Acme Power GmbH', 'address_country': 'Germany'},
        'invoice': {
            'invoice_no': 'KL-261105-ACME',
            'offering_date': '2026-11-05',
            'from_quote_no': 'KLQ-ALC-261105F-ACME',
            'quotation_id': 'QUOTATION_KLQ-ALC-261105-ACME',
            'kulon_attn': 'Monica',
        },
        'fees': {'total_amount': 2050.0, 'freight': 50.0, 'bank_fee': 0.0, 'co_bl_fee': 0.0},
        'products': [
            {'model': 'LRS-350-24', 'qty': 50, 'unit_price': 21.5, 'line_amount': 1075.0},
            {'model': 'NDR-240-24', 'qty': 25, 'unit_price': 37.0, 'line_amount': 925.0},
        ],
    }
    o_write1 = authority.handle(
        'write',
        {'collection': 'orders', 'revision': o_read['revision'], 'document': {'orders': [pi_row]}},
        alice_token,
    )
    assert o_write1['revision']

    # 3. Module: CI&PL (Client lightweight metadata report without file upload + idempotency check)
    cipl_event_payload = {
        'event_id': 'evt_cipl_acme_20261105_001',
        'module': 'cipl',
        'action': 'generate',
        'occurred_at': '2026-11-05T11:00:00+08:00',
        'data': {
            'invoice_no': 'KL-261105-ACME',
            'order_id': 'CIPL_KL-261105-ACME',
            'source_pi_ids': ['PI_KL-261105-ACME'],
            'source_invoice_nos': ['KL-261105-ACME'],
            'customer_id': 'CUST-001',
            'customer_name': 'Acme Power GmbH',
            'currency': 'USD',
            'total_amount': 2050.0,
            'models': ['LRS-350-24', 'NDR-240-24'],
            'cartons': 4,
            'gw': 42.5,
            'nw': 38.0,
            'volume': 0.125,
            'shipping_method': 'DHL',
            'destination': 'Germany',
        },
    }
    rep1 = authority.handle('analytics.report', {'events': [cipl_event_payload]}, alice_token)
    assert rep1['accepted_count'] == 1
    assert rep1['duplicate_count'] == 0
    # Re-reporting the exact same event_id must be idempotently deduplicated
    rep2 = authority.handle('analytics.report', {'events': [cipl_event_payload]}, alice_token)
    assert rep2['accepted_count'] == 0
    assert rep2['duplicate_count'] == 1

    # 4. Module: Acquisition (discover, analyze, review, draft)
    alice_user = authority._account(alice_token)
    lead_sample = {
        'id': 'lead_nordic_001',
        'name': 'Nordic Automation AB',
        'website': 'nordic-auto.example.com',
        'country': 'Sweden',
        'profile_id': 'prof_eu',
        'profile': {'name': '欧洲工业自动化'},
        'task_id': 'task_001',
        'status': '待分析',
        'created_at': '2026-11-05T09:15:00+08:00',
        'reviewed': False,
    }
    analytics.record_acquisition_action(alice_user, 'discover', lead_sample, event_id='evt_acq_disc_1')
    lead_analyzed = deepcopy(lead_sample)
    lead_analyzed['status'] = '已分析'
    lead_analyzed['analysis'] = {
        'analyzed_at': '2026-11-05T09:20:00+08:00',
        'model': 'deepseek-chat',
        'decision': {'grade': '推荐', 'completeness': 85, 'registry_status': '未发现撞单'},
        'strategy': {'template_id': 'industrial_power'},
    }
    analytics.record_acquisition_action(alice_user, 'analyze', lead_analyzed, event_id='evt_acq_ana_1')
    lead_reviewed = deepcopy(lead_analyzed)
    lead_reviewed['reviewed'] = True
    lead_reviewed['reviewed_at'] = '2026-11-05T09:25:00+08:00'
    lead_reviewed['verification'] = {'checked_at': '2026-11-05T09:25:00+08:00', 'allowed': True}
    analytics.record_acquisition_action(alice_user, 'review', lead_reviewed, event_id='evt_acq_rev_1')
    lead_drafted = deepcopy(lead_reviewed)
    lead_drafted['draft'] = {
        'created_at': '2026-11-05T09:30:00+08:00',
        'content': {'template_id': 'industrial_power', 'subject': 'MEAN WELL Power Supply Inquiry'},
    }
    analytics.record_acquisition_action(alice_user, 'draft', lead_drafted, event_id='evt_acq_drf_1')

    # 5. Module: Private Development (analyze, confirm + draft + followup_sync)
    priv_customer = {
        'id': 'FM-CUST-888',
        'ownerCtId': 'OP-MONICA',
        'custName': 'EuroTech Systems',
        'countryRegion': 'France',
    }
    analytics.record_private_dev_action(
        alice_user,
        'analyze',
        priv_customer,
        {'analyzed_at': '2026-11-05T13:00:00+08:00', 'strategy': {'template_id': 'led_driver'}},
    )
    analytics.record_private_dev_action(
        alice_user,
        'draft',
        priv_customer,
        {
            'event_id': 'priv_ev_1001',
            'template_id': 'led_driver',
            'company': 'EuroTech Systems',
            'manual_verification': {'status_confirmed': True, 'website_confirmed': True},
            'sync_status': 'synced',
            'sync_message': '已同步孚盟',
        },
        store_event_id='priv_ev_1001',
    )

    # 6. Module: Email (preview ignored; html_copy, eml_export, png_export counted; 1 work vs 3 events)
    bootstrap_res = authority.handle('email.bootstrap', {}, alice_token)
    email_req_base = {
        'contract_version': 'email-v1',
        'catalog_version': bootstrap_res['catalog_version'],
        'template_id': bootstrap_res['templates'][0],
        'salesperson_id': 'monica',
        'products': [{'brand': 'MEANWELL', 'model': 'LRS-350-24'}],
        'content': {
            'subject': 'MEAN WELL LRS-350-24 Quotation Follow-up',
            'intro': 'Dear Acme Team, here is the LRS-350-24 overview.',
            'closing': 'Best regards, Monica',
            'compatibility_mode': False,
            'client': {'company': 'Acme Power GmbH', 'contact': 'Hans', 'market': 'Germany', 'previous_contact_count': 1},
        },
        'format': 'preview',
    }
    # Preview MUST NOT be recorded
    authority.handle('email.prepare', email_req_base, alice_token)
    with analytics.connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM email_records').fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM work_events WHERE module = 'email'").fetchone()[0] == 0

    # Legacy clients can still prepare all formats, including the second export
    # verification request. Preparation alone produces no completion events.
    for fmt in ('html', 'eml', 'png'):
        request = {**email_req_base, 'format': fmt}
        for _ in range(2):
            authority.handle('email.prepare', request, alice_token)
    with analytics.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM work_events WHERE module = 'email'").fetchone()[0] == 0

    for fmt in ('html', 'eml', 'png'):
        event = {'event_id': f'email-completion-{fmt}', 'module': 'email', 'action': fmt,
                 'data': {'request': {**email_req_base, 'format': fmt}}}
        report = {'events': [event]}
        assert authority.handle('analytics.report', report, alice_token)['accepted_count'] == 1
        assert authority.handle('analytics.report', report, alice_token)['duplicate_count'] == 1

    # Bob also creates a quotation so we can test cross-employee permission isolation
    bob_q_read = authority.handle('read', {'collection': 'quotations'}, bob_token)
    bob_quote = {
        'quote_no': 'KLQ-BOB-261105F-USCO',
        'quotation_id': 'QUOTATION_KLQ-BOB-261105-USCO',
        'quote_date': '2026-11-05',
        'currency_code': 'USD',
        'total_amount_with_shipping': '3200.00',
        'status': 'pending',
        'client': {'customer_id': 'US-100', 'company_name': 'US Controls Inc', 'address_country': 'USA'},
        'products': [{'model': 'RSP-500-24', 'qty': 40, 'unit_price': 80.0, 'amount': 3200.0}],
    }
    authority.handle(
        'write',
        {'collection': 'quotations', 'revision': bob_q_read['revision'], 'document': {'quotations': [bob_quote]}},
        bob_token,
    )

    # Start HTTP server and verify all 8 /api/work-analytics endpoints & permissions
    with make_service_server(authority, port=0) as server:
        port = server.server_address[1]
        server_thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        server_thread.start()
        try:
            # Unauthenticated -> 401
            st, body = _http_get(port, '/api/work-analytics/summary')
            assert st == 401
            assert body['ok'] is False

            # Alice queries her own summary -> 200, scoped strictly to alice
            st, body = _http_get(port, '/api/work-analytics/summary?date=2026-11-05', alice_token)
            assert st == 200
            data = body['data']
            assert data['filters']['employee_scope'] == ['alice']
            mods = data['modules']

            # Quotation: 2 unique quotations (ACME + BETA), 3 events (create ACME, update ACME, create BETA), 3 distinct models
            assert mods['quotation']['independent_outcomes']['record_count'] == 2
            assert mods['quotation']['independent_outcomes']['total_amount'] == 2500.0
            assert mods['quotation']['independent_outcomes']['unique_customer_count'] == 2
            assert mods['quotation']['independent_outcomes']['unique_model_count'] == 3
            assert mods['quotation']['operation_events']['total_events'] == 3
            assert mods['quotation']['operation_events']['actions'] == {'create': 2, 'update': 1}

            # PI: 1 unique PI linked to quotation, 1 create event
            assert mods['pi']['independent_outcomes']['record_count'] == 1
            assert mods['pi']['independent_outcomes']['from_quote_count'] == 1
            assert mods['pi']['independent_outcomes']['total_amount'] == 2050.0
            assert mods['pi']['operation_events']['total_events'] == 1

            # CI&PL: 1 unique CI&PL covering 1 source PI, 1 generate event
            assert mods['cipl']['independent_outcomes']['record_count'] == 1
            assert mods['cipl']['independent_outcomes']['covered_source_pi_count'] == 1
            assert mods['cipl']['operation_events']['total_events'] == 1

            # Acquisition: 1 lead discovered, analyzed, reviewed, drafted -> 1 outcome, 4 events
            assert mods['acquisition']['independent_outcomes']['discovered_count'] == 1
            assert mods['acquisition']['independent_outcomes']['analyzed_count'] == 1
            assert mods['acquisition']['independent_outcomes']['reviewed_count'] == 1
            assert mods['acquisition']['independent_outcomes']['draft_count'] == 1
            assert mods['acquisition']['operation_events']['total_events'] == 4

            # Private Dev: 1 customer analyzed, confirmed, drafted, synced -> 1 outcome, 4 events (analyze, confirm, draft, followup_sync)
            assert mods['private_dev']['independent_outcomes']['customer_count'] == 1
            assert mods['private_dev']['independent_outcomes']['analyzed_count'] == 1
            assert mods['private_dev']['independent_outcomes']['confirmed_count'] == 1
            assert mods['private_dev']['independent_outcomes']['draft_count'] == 1
            assert mods['private_dev']['independent_outcomes']['synced_followup_count'] == 1
            assert mods['private_dev']['operation_events']['total_events'] == 4

            # Email: 1 independent email work, 3 operation events (html_copy, eml_export, png_export)
            assert mods['email']['independent_outcomes']['independent_work_count'] == 1
            assert mods['email']['independent_outcomes']['html_copy_total'] == 1
            assert mods['email']['independent_outcomes']['eml_export_total'] == 1
            assert mods['email']['independent_outcomes']['png_export_total'] == 1
            assert mods['email']['operation_events']['total_events'] == 3

            # Permission check: Alice cannot query Bob's summary or activities -> 403 Forbidden
            st_forbid1, _ = _http_get(port, '/api/work-analytics/employees/bob/summary', alice_token)
            assert st_forbid1 == 403
            st_forbid2, _ = _http_get(port, '/api/work-analytics/employees/bob/activities', alice_token)
            assert st_forbid2 == 403
            st_forbid3, _ = _http_get(port, '/api/work-analytics/summary?employee_id=bob', alice_token)
            assert st_forbid3 == 403

            # Alice can query her own employee summary & monthly/daily breakdown
            st_emp, emp_body = _http_get(port, '/api/work-analytics/employees/alice/summary?month=2026-11', alice_token)
            assert st_emp == 200
            assert emp_body['data']['employee']['employee_id'] == 'alice'
            assert len(emp_body['data']['daily_breakdown']) == 1
            assert len(emp_body['data']['monthly_breakdown']) == 1
            assert emp_body['data']['monthly_breakdown'][0]['month'] == '2026-11'

            # Alice can query her own activities with pagination & module filter
            st_act, act_body = _http_get(
                port, '/api/work-analytics/employees/alice/activities?module=email&page=1&page_size=2', alice_token
            )
            assert st_act == 200
            assert act_body['data']['pagination']['total'] == 3
            assert len(act_body['data']['items']) == 2

            # Admin can query all employees & module records across employees
            st_adm_emp, adm_emp_body = _http_get(port, '/api/work-analytics/employees?sort_by=quotation_total_amount&sort_order=desc', admin_token)
            assert st_adm_emp == 200
            emp_ids = [item['employee_id'] for item in adm_emp_body['data']['items']]
            assert 'alice' in emp_ids and 'bob' in emp_ids

            for mod_name in ('quotation', 'pi', 'cipl', 'acquisition', 'private_dev', 'email'):
                st_mod, mod_body = _http_get(port, f'/api/work-analytics/modules/{mod_name}/records', admin_token)
                assert st_mod == 200
                assert mod_body['data']['module'] == mod_name
                assert mod_body['data']['pagination']['total'] >= 1

            # Trends (day and month)
            st_tr_d, tr_d_body = _http_get(port, '/api/work-analytics/trends?granularity=day', admin_token)
            assert st_tr_d == 200
            assert tr_d_body['data']['series'][0]['period'] == '2026-11-05'
            st_tr_m, tr_m_body = _http_get(port, '/api/work-analytics/trends?granularity=month', admin_token)
            assert st_tr_m == 200
            assert tr_m_body['data']['series'][0]['period'] == '2026-11'

            # Metrics & Health
            st_met, met_body = _http_get(port, '/api/work-analytics/metrics', admin_token)
            assert st_met == 200
            assert 'independent_outcomes' in met_body['data']['definitions']['modules']['email']

            st_hlth, hlth_body = _http_get(port, '/api/work-analytics/health', admin_token)
            assert st_hlth == 200
            assert hlth_body['data']['status'] == 'healthy'
            assert hlth_body['data']['journal_mode'].lower() == 'wal'
        finally:
            server.shutdown()
            server_thread.join(timeout=2)


def test_historical_backfill_idempotency_and_reconciliation(tmp_path, monkeypatch):
    _, data_dir, authority = _setup_isolated_env(tmp_path, monkeypatch)

    # Prepare historical files BEFORE running backfill:
    # 1) quotations.json (1 with date, 1 legacy record without created_at or quote_date)
    hist_quotations = {
        'quotations': [
            {
                'quote_no': 'KLQ-ALC-260901F-HIST1',
                'quotation_id': 'QUOTATION_KLQ-ALC-260901-HIST1',
                'quote_date': '2026-09-01',
                'created_by': 'alice',
                'created_by_name': 'Alice Zhang',
                'currency_code': 'USD',
                'total_amount_with_shipping': '1200.00',
                'status': 'converted',
                'client': {'customer_id': 'C-H1', 'company_name': 'Historical Client 1'},
                'products': [{'model': 'LRS-150-24', 'qty': 100, 'unit_price': 12.0, 'amount': 1200.0}],
            },
            {
                'quote_no': 'KLQ-BOB-LEGACY-NO-DATE',
                'created_by': 'bob',
                'currency_code': 'EUR',
                # Deliberately omit quote_date, created_at, and total_amount_with_shipping
                'client': {'company_name': 'Legacy Unknown Date Co'},
                'products': [{'model': 'HDR-60-24', 'qty': 10}],
            },
        ]
    }
    q_file = data_dir / 'quotations.json'
    q_file.write_text(json.dumps(hist_quotations, ensure_ascii=False, indent=2), encoding='utf-8')
    q_hash_before = hashlib.sha256(q_file.read_bytes()).hexdigest()

    # 2) order.json
    hist_orders = {
        'orders': [
            {
                'order_id': 'PI_KL-260902-HIST1',
                'pi_id': 'PI_KL-260902-HIST1',
                'created_by': 'alice',
                'created_at': '2026-09-02 14:20',
                'currency_code': 'USD',
                'buyer': {'customer_id': 'C-H1', 'company_name': 'Historical Client 1'},
                'invoice': {
                    'invoice_no': 'KL-260902-HIST1',
                    'offering_date': '2026-09-02',
                    'from_quote_no': 'KLQ-ALC-260901F-HIST1',
                    'quotation_id': 'QUOTATION_KLQ-ALC-260901-HIST1',
                },
                'fees': {'total_amount': 1200.0},
                'products': [{'model': 'LRS-150-24', 'qty': 100, 'unit_price': 12.0, 'line_amount': 1200.0}],
            }
        ]
    }
    o_file = data_dir / 'order.json'
    o_file.write_text(json.dumps(hist_orders, ensure_ascii=False, indent=2), encoding='utf-8')
    o_hash_before = hashlib.sha256(o_file.read_bytes()).hexdigest()

    # 3) Per-account marketing/<sha256(alice)>/acquisition.sqlite3
    alice_hash = hashlib.sha256(b'alice').hexdigest()
    mkt_db_path = data_dir / 'marketing' / alice_hash / 'acquisition.sqlite3'
    mkt_store = MarketingStore(mkt_db_path)
    mkt_store.save_profile({'name': '欧洲LED照明'})
    prof_id = mkt_store.profile_id('欧洲LED照明')
    task = mkt_store.create_task({'name': '欧洲LED照明'}, [], {})
    mkt_store.add_lead(task['id'], prof_id, 50, {
        'id': 'hist_lead_1',
        'name': 'Hist Solar GmbH',
        'website': 'histsolar.de',
        'country': 'Germany',
        'profile_id': prof_id,
        'task_id': task['id'],
        'created_at': '2026-09-05T10:00:00+08:00',
        'status': '已分析',
        'reviewed': True,
        'reviewed_at': '2026-09-05T11:00:00+08:00',
        'analysis': {
            'analyzed_at': '2026-09-05T10:30:00+08:00',
            'model': 'deepseek-chat',
            'decision': {'grade': '推荐', 'completeness': 90},
            'strategy': {'template_id': 'led_driver'},
        },
    })
    mkt_store.add_lead(task['id'], prof_id, 50, {
        'id': 'hist_lead_deleted',
        'name': 'Deleted Corp',
        'website': 'deleted-corp.de',
        'country': 'Germany',
        'profile_id': prof_id,
        'task_id': task['id'],
        'created_at': '2026-09-06T10:00:00+08:00',
        'status': '已分析',
        'analysis': {'analyzed_at': '2026-09-06T10:10:00+08:00', 'decision': {'grade': '排除'}},
    })
    mkt_store.delete_lead('hist_lead_deleted')
    mkt_hash_before = hashlib.sha256(mkt_db_path.read_bytes()).hexdigest()

    # 4) Per-account private_development/<sha256(alice)>/research.sqlite3
    priv_store = ResearchStore(data_dir, 'alice')
    priv_cust = {'id': 'FM-HIST-01', 'ownerCtId': 'OP-MONICA', 'custName': 'Hist Private Customer'}
    priv_store.save_analysis(priv_cust, {
        'analyzed_at': '2026-09-10T15:00:00+08:00',
        'strategy': {'template_id': 'industrial_power'},
        'facts': ['Historical fact'],
    })
    ev_id = priv_store.create_event(
        priv_cust,
        {
            'template_id': 'industrial_power',
            'company': 'Hist Private Customer',
            'country': 'Italy',
            'manual_verification': {'status_confirmed': True, 'website_confirmed': False},
        },
        '已核实无在途订单',
    )
    priv_store.event_status(ev_id, 'synced', 'REMOTE-999')
    priv_hash_before = hashlib.sha256(priv_store.path.read_bytes()).hexdigest()

    # Execute first historical backfill
    analytics = authority._analytics()
    report1 = analytics.backfill_all()
    assert report1['reconciled'] is True
    assert report1['sources']['quotations']['source_count'] == 2
    assert report1['sources']['quotations']['inserted_count'] == 2
    assert report1['sources']['quotations']['after_count'] == 2
    assert report1['sources']['orders']['source_count'] == 1
    assert report1['sources']['orders']['inserted_count'] == 1
    assert report1['sources']['acquisition']['source_count'] == 2
    assert report1['sources']['acquisition']['inserted_count'] == 2
    assert report1['sources']['private_dev']['source_count'] == 1
    assert report1['sources']['private_dev']['inserted_count'] == 1

    # Verify original files were NEVER modified
    assert hashlib.sha256(q_file.read_bytes()).hexdigest() == q_hash_before
    assert hashlib.sha256(o_file.read_bytes()).hexdigest() == o_hash_before
    assert hashlib.sha256(mkt_db_path.read_bytes()).hexdigest() == mkt_hash_before
    assert hashlib.sha256(priv_store.path.read_bytes()).hexdigest() == priv_hash_before

    # Verify missing fields remain unknown/null and no fake events were fabricated for quotations/orders
    with analytics.connect() as conn:
        legacy_row = conn.execute(
            "SELECT * FROM document_records WHERE doc_no = 'KLQ-BOB-LEGACY-NO-DATE'"
        ).fetchone()
        assert legacy_row is not None
        assert legacy_row['record_date'] == 'unknown'
        assert legacy_row['created_at'] == ''
        assert legacy_row['total_amount'] is None
        assert legacy_row['is_backfill'] == 1
        assert legacy_row['source_type'] == 'backfill'
        # No fabricated quotation/pi events in work_events from backfill
        assert conn.execute("SELECT COUNT(*) FROM work_events WHERE module IN ('quotation', 'pi')").fetchone()[0] == 0
        # Real persisted event in research.sqlite3 events table WAS backfilled with is_backfill=1
        assert conn.execute("SELECT COUNT(*) FROM work_events WHERE module = 'private_dev' AND is_backfill = 1").fetchone()[0] == 1

    # Execute second backfill: must be 100% idempotent with zero new inserts
    report2 = analytics.backfill_all()
    assert report2['reconciled'] is True
    assert report2['sources']['quotations']['inserted_count'] == 0
    assert report2['sources']['quotations']['unchanged_count'] == 2
    assert report2['sources']['orders']['inserted_count'] == 0
    assert report2['sources']['acquisition']['inserted_count'] == 0
    assert report2['sources']['private_dev']['inserted_count'] == 0
    assert report2['after_totals'] == report1['after_totals']


def test_fault_isolation_spool_compensation_and_client_retry(tmp_path, monkeypatch):
    _, data_dir, authority = _setup_isolated_env(tmp_path, monkeypatch)
    analytics = authority._analytics()
    alice_login = authority.handle('login', {'username': 'alice', 'password': 'AlicePass123!'})
    admin_login = authority.handle('login', {'username': 'admin', 'password': 'AdminPass123!'})
    alice_token = alice_login['token']
    admin_token = admin_login['token']

    # 1. Simulate analytics DB failure on the server
    analytics.simulate_db_failure = True
    q_read = authority.handle('read', {'collection': 'quotations'}, alice_token)
    quote_during_outage = {
        'quote_no': 'KLQ-ALC-261105F-OUTAGE',
        'quote_date': '2026-11-05',
        'currency_code': 'USD',
        'total_amount_with_shipping': '999.00',
        'client': {'company_name': 'Outage Resilient Co'},
        'products': [{'model': 'LRS-100-24', 'qty': 10, 'unit_price': 99.9, 'amount': 999.0}],
    }
    # Business write MUST still succeed despite analytics DB failure!
    write_res = authority.handle(
        'write',
        {'collection': 'quotations', 'revision': q_read['revision'], 'document': {'quotations': [quote_during_outage]}},
        alice_token,
    )
    assert write_res['revision']
    assert analytics.pending_spool_count() == 1

    # 2. Restore analytics DB and verify compensation spool recovery on health/query
    analytics.simulate_db_failure = False
    health = analytics.query_health(admin_token, {})
    assert health['status'] == 'healthy'
    assert health['replayed_spool_events'] == 1
    assert health['pending_spool_events'] == 0

    summary = analytics.query_summary(alice_token, {'date': '2026-11-05'})
    assert summary['modules']['quotation']['independent_outcomes']['record_count'] == 1
    assert summary['modules']['quotation']['independent_outcomes']['total_amount'] == 999.0

    # 3. Test Client lightweight event retry queue during transient network failure
    network_online = {'up': False}

    def flaky_transport(operation, body, token):
        if not network_online['up']:
            from controlled.client import RemoteError
            raise RemoteError('unavailable', 'Simulated network outage')
        return authority.handle(operation, body, token)

    client = Client('http://127.0.0.1:8765', transport=flaky_transport, local_documents=True)
    client.token = alice_token
    client.username = 'alice'
    monkeypatch.setattr(client, '_wake_analytics_worker', lambda: None)

    # Report CI&PL while network is down: must not raise, and must queue locally
    ev_id = client.report_cipl_generated(
        {
            'invoice': {'invoice_no': 'KL-261105-RETRY', 'offering_date': '2026-11-05'},
            'buyer': {'company_name': 'Retry Client Ltd'},
            'fees': {'total_amount': 880.0},
            'products': [{'model': 'LRS-50-24', 'qty': 20}],
            'source_pi_ids': ['PI_KL-261105-RETRY'],
        },
        primary_invoice_no='KL-261105-RETRY',
    )
    assert ev_id
    assert len(client._load_analytics_queue()) == 1

    # Bring network back up and flush
    network_online['up'] = True
    flush_status = client.flush_analytics_events()
    assert flush_status == {'flushed': 1, 'pending': 0}
    assert len(client._load_analytics_queue()) == 0

    cipl_recs = analytics.query_module_records(alice_token, 'cipl', {})
    assert cipl_recs['pagination']['total'] == 1
    assert cipl_recs['items'][0]['doc_no'] == 'KL-261105-RETRY'

    # 4. Constraint 6: Reject WhatsApp raw chat text, allow summary counters only
    with pytest.raises(ServiceError, match='聊天原文'):
        authority.handle(
            'analytics.whatsapp_summary',
            {
                'employee_id': 'alice',
                'stat_date': '2026-11-05',
                'summary': {'contact_count': 5, 'messages': ['Hello raw chat text']},
            },
            admin_token,
        )
    wa_ok = authority.handle(
        'analytics.whatsapp_summary',
        {
            'employee_id': 'alice',
            'stat_date': '2026-11-05',
            'summary': {'contact_count': 5, 'inbound_count': 12, 'outbound_count': 15},
        },
        admin_token,
    )
    assert wa_ok['updated'] is True
    assert wa_ok['whatsapp_summary'] == {'contact_count': 5, 'inbound_count': 12, 'outbound_count': 15}

    # 5. Verify deployment CLI tool (tools/verify_work_analytics.py) in local & HTTP modes
    from tools import verify_work_analytics

    with make_service_server(authority, port=0) as server:
        port = server.server_address[1]
        server_thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        server_thread.start()
        try:
            rc = verify_work_analytics.main([
                '--data-dir', str(data_dir),
                '--backfill',
                '--http-url', f'http://127.0.0.1:{port}',
                '--username', 'admin',
                '--password', 'AdminPass123!',
            ])
            assert rc == 0
        finally:
            server.shutdown()


@pytest.mark.parametrize('server_first', [True, False])
def test_cipl_shared_operation_counts_one_generation_and_keeps_archive_results(tmp_path, monkeypatch, server_first):
    _, _, authority = _setup_isolated_env(tmp_path, monkeypatch)
    token = authority.handle('login', {'username': 'alice', 'password': 'AlicePass123!'})['token']
    user = authority._account(token)
    analytics = authority._analytics()
    invoice_no, operation_id = 'KL-261105-CIPL', 'a' * 64
    order = {'invoice': {'invoice_no': invoice_no}}
    generate = {'event_id': operation_id, 'module': 'cipl', 'action': 'generate',
                'data': {'invoice_no': invoice_no, 'operation_id': operation_id}}
    archive = {'event_id': operation_id + ':local-archive', 'module': 'cipl', 'action': 'archive',
               'data': {'invoice_no': invoice_no, 'operation_id': operation_id, 'archive_status': 'failed'}}
    for source in (('server', 'client') if server_first else ('client', 'server')):
        for _ in range(2):
            if source == 'server':
                analytics.record_cipl_archive(user, [order], invoice_no, 'b' * 64, operation_id)
            else:
                authority.handle('analytics.report', {'events': [generate, archive]}, token)
    with analytics.connect() as conn:
        assert conn.execute("SELECT count(*) FROM document_records WHERE doc_type='cipl'").fetchone()[0] == 1
        rows = conn.execute("SELECT action, payload_json FROM work_events WHERE module='cipl'").fetchall()
        assert sum(row['action'] == 'generate' for row in rows) == 1
        assert {json.loads(row['payload_json'])['archive_status'] for row in rows if row['action'] == 'archive'} == {
            'failed', 'succeeded',
        }
        assert conn.execute('SELECT sum(cipl_generate_events) FROM employee_daily_stats').fetchone()[0] == 1


def test_private_confirmation_without_draft_then_reused(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from controlled.private_development import PrivateDevelopmentBackend
    from modules.private_development.campaign import campaign_options

    _, _, authority = _setup_isolated_env(tmp_path, monkeypatch)
    token = authority.handle('login', {'username': 'alice', 'password': 'AlicePass123!'})['token']
    user = authority._account(token)
    customer = {'id': 'test-customer', 'ownerCtId': 'owner', 'custName': 'Test Co',
                'eligibility': {'status': 'eligible'}}
    campaign = campaign_options(None)
    backend = PrivateDevelopmentBackend(authority)
    monkeypatch.setattr(backend, 'context', lambda token: (user, SimpleNamespace(_json_version='rev'), ['owner']))
    real_handle = backend.handle
    monkeypatch.setattr(backend, 'handle', lambda op, body, token: {'customer': customer}
                        if op == 'private_development.detail' else real_handle(op, body, token))
    monkeypatch.setattr(ResearchStore, 'analysis', lambda store, row: {'campaign': campaign})
    confirmation_id = '5fed244e-dce3-4e29-9fd3-12e48157bcee'
    data = {'customer_id': customer['id'], 'campaign': campaign, 'confirmed': True,
            'confirmation': 'Checked current trading status', 'status_confirmed': True,
            'confirmation_id': confirmation_id}
    for _ in range(2):
        assert backend.handle('private_development.confirm', data, token) == {'confirmed': True}
    analytics = authority._analytics()
    with analytics.connect() as conn:
        row = conn.execute('SELECT manual_confirmed, status_confirmed, draft_count FROM private_dev_records').fetchone()
        assert tuple(row) == (1, 1, 0)
    assert analytics.record_private_dev_action(
        user, 'draft', customer, {'event_id': 'draft-record', 'sync_status': 'pending',
                                  'manual_verification': {'status_confirmed': True}},
        event_id=confirmation_id,
    )
    with analytics.connect() as conn:
        events = conn.execute("SELECT action FROM work_events WHERE module='private_dev'").fetchall()
        assert sorted(row['action'] for row in events) == ['confirm', 'draft', 'followup_sync']


def test_background_retry_does_not_hold_business_lock_or_lose_unacknowledged_event(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'LOCAL_USER_DIR', str(tmp_path))
    entered, release, retried = threading.Event(), threading.Event(), threading.Event()
    calls = []
    def transport(operation, body, token):
        if operation == 'status':
            return {'ready': True}
        calls.append((token, body['events']))
        if len(calls) == 1:
            entered.set()
            release.wait(5)
            raise OSError('network unavailable')
        retried.set()
        return {'accepted': [event['event_id'] for event in body['events']], 'duplicates': []}

    client = Client('http://127.0.0.1:8765', transport=transport)
    client.token, client.username = 'alice-token', 'alice'
    try:
        event_id = client.report_analytics_event('cipl', 'generate', {'invoice_no': 'KL-TEST'})
        assert entered.wait(2)
        with client.lock:
            assert not release.is_set()
        assert client.call('status') == {'ready': True}
        assert client._load_analytics_queue()[0]['event_id'] == event_id
    finally:
        release.set()
    # Reopen as a new client to simulate application restart and the original user's next login.
    next_client = Client(client.url, transport=transport)
    next_client.token, next_client.username = 'alice-token', 'alice'
    next_client._wake_analytics_worker()
    assert retried.wait(3)
    assert calls[-1][0] == 'alice-token'
    assert calls[-1][1][0]['event_id'] == event_id


def test_email_distinct_completions_in_same_second_are_counted(tmp_path, monkeypatch):
    _, _, authority = _setup_isolated_env(tmp_path, monkeypatch)
    token = authority.handle('login', {'username': 'alice', 'password': 'AlicePass123!'})['token']
    events = [{'event_id': event_id, 'module': 'email', 'action': 'png',
               'occurred_at': '2026-11-05T12:00:01+08:00', 'data': {'subject': 'Same email'}}
              for event_id in ('png-click-one', 'png-click-two')]
    assert authority.handle('analytics.report', {'events': events}, token)['accepted_count'] == 2
    assert authority.handle('analytics.report', {'events': events}, token)['duplicate_count'] == 2


def test_legacy_email_prepare_rows_are_excluded_from_formal_statistics(tmp_path, monkeypatch):
    _, _, authority = _setup_isolated_env(tmp_path, monkeypatch)
    token = authority.handle('login', {'username': 'alice', 'password': 'AlicePass123!'})['token']
    analytics = authority._analytics()
    event = {'event_id': 'completion-123', 'module': 'email', 'action': 'eml',
             'data': {'subject': 'Same subject as old prepare'}}
    assert authority.handle('analytics.report', {'events': [event]}, token)['accepted_count'] == 1
    with analytics.connect() as conn:
        conn.execute("UPDATE work_events SET source_ref='email_service', event_id='legacy-prepare'")
        conn.execute("UPDATE email_records SET source_ref='email_service', work_signature='legacy', record_id='legacy'")
    assert authority.handle('analytics.report', {'events': [event]}, token)['accepted_count'] == 1
    summary = analytics.query_summary(token, {})['modules']['email']
    assert summary['operation_events']['total_events'] == 1
    assert summary['independent_outcomes']['eml_export_total'] == 1
    assert analytics.query_module_records(token, 'email', {})['pagination']['total'] == 1
    assert analytics.query_employee_activities(token, 'alice', {'module': 'email'})['pagination']['total'] == 1
    with analytics.connect() as conn:
        assert conn.execute('SELECT count(*) FROM email_records').fetchone()[0] == 2
        assert conn.execute('SELECT sum(email_eml_export_events) FROM employee_daily_stats').fetchone()[0] == 1


def test_unwritable_server_spool_does_not_acknowledge_client_event(tmp_path, monkeypatch):
    _, _, authority = _setup_isolated_env(tmp_path, monkeypatch)
    token = authority.handle('login', {'username': 'alice', 'password': 'AlicePass123!'})['token']
    analytics = authority._analytics()
    analytics.simulate_db_failure = True
    monkeypatch.setattr(analytics, '_spool_operation', lambda *_: False)
    event = {'event_id': 'completion-123', 'module': 'email', 'action': 'eml',
             'data': {'subject': 'Test'}}
    with pytest.raises(ServiceError) as error:
        authority.handle('analytics.report', {'events': [event]}, token)
    assert error.value.code == 'storage'


def test_transient_local_queue_write_failure_retries_without_losing_event(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'LOCAL_USER_DIR', str(tmp_path))
    sent = threading.Event()
    delivered = []

    def transport(operation, body, token):
        assert operation == 'analytics.report'
        delivered.extend(body['events'])
        sent.set()
        return {'accepted': [event['event_id'] for event in body['events']], 'duplicates': []}

    client = Client('http://127.0.0.1:8765', transport=transport)
    client.token, client.username = 'alice-token', 'alice'
    store = client._store_links
    write_failed = False

    def flaky_store(filename, data):
        nonlocal write_failed
        if not write_failed:
            write_failed = True
            raise OSError('temporarily unavailable')
        store(filename, data)

    monkeypatch.setattr(client, '_store_links', flaky_store)
    event_id = client.report_analytics_event('cipl', 'archive', {
        'invoice_no': 'KL-TEST', 'operation_id': 'a' * 64, 'archive_status': 'failed',
    })
    assert write_failed and event_id
    assert sent.wait(3)
    assert delivered[0]['event_id'] == event_id
    assert delivered[0]['data']['archive_status'] == 'failed'
