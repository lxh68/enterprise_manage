"""Server deployment verification, historical backfill reconciliation, and HTTP API smoke check for Work Analytics.

Usage examples on isolated Linux server:
  # 1. Run backfill & DB reconciliation against /etc/kulontool-isolated/server.json
  /opt/kulontool-isolated/current/venv/bin/python -B /opt/kulontool-isolated/current/source/tools/verify_work_analytics.py \
      --config /etc/kulontool-isolated/server.json --backfill

  # 2. Verify live HTTP API on loopback port
  /opt/kulontool-isolated/current/venv/bin/python -B /opt/kulontool-isolated/current/source/tools/verify_work_analytics.py \
      --http-url http://127.0.0.1:8765 --username Admin --password-stdin
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import sys
import threading
import urllib.error
import urllib.request

SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))


class _LocalAuthorityStub:
    def __init__(self, data_dir: Path):
        self.data = Path(data_dir).resolve()
        self.lock = threading.RLock()


def _configure_from_args(args: argparse.Namespace) -> Path:
    if args.config:
        from controlled import server_config

        root, _port = server_config.load_settings(args.config)
        server_config.prepare_root(root, initialize=False)
        server_config.configure_environment(root)
        return root / 'data'
    if args.data_dir:
        data_dir = Path(args.data_dir).resolve()
        root = data_dir.parent
        os.environ.update(
            KULONTOOL_CONTROLLED_ROLE='service',
            KULONTOOL_DATA_DIR=str(data_dir),
            KULONTOOL_BUSINESS_ROOT=str(root / 'files'),
            LOCALAPPDATA=str(root / 'local'),
        )
        return data_dir
    default_linux = Path('/var/lib/kulontool-isolated/data')
    if sys.platform == 'linux' and default_linux.is_dir():
        root = default_linux.parent
        os.environ.update(
            KULONTOOL_CONTROLLED_ROLE='service',
            KULONTOOL_DATA_DIR=str(default_linux),
            KULONTOOL_BUSINESS_ROOT=str(root / 'files'),
            LOCALAPPDATA=str(root / 'local'),
        )
        return default_linux
    data_dir = (SOURCE_ROOT / 'data').resolve()
    os.environ.setdefault('KULONTOOL_CONTROLLED_ROLE', 'service')
    os.environ.setdefault('KULONTOOL_DATA_DIR', str(data_dir))
    return data_dir


def run_local_verification(args: argparse.Namespace) -> dict:
    data_dir = _configure_from_args(args)
    import config
    from core import auth
    from controlled.work_analytics import WorkAnalyticsService

    config.DATA_DIR = str(data_dir)
    auth.USERS_FILE = str(data_dir / 'users.json')
    auth.OPERATORS_FILE = str(data_dir / 'operators.json')

    service = WorkAnalyticsService(_LocalAuthorityStub(data_dir))
    spool_result = service.flush_spool()
    if args.backfill:
        backfill_result = service.backfill_all()
    elif args.recompute:
        service.recompute_daily_stats()
        backfill_result = {'recomputed': True}
    else:
        backfill_result = service.ensure_backfilled()

    service._ensure_schema()
    with service.connect() as conn:
        journal_mode = str(conn.execute('PRAGMA journal_mode;').fetchone()[0])
        counts = service._table_counts_conn(conn)
        summary = service._aggregate_summary_conn(conn, None, {})
        sync_states = []
        for row in conn.execute('SELECT * FROM analytics_sync_state ORDER BY sync_key'):
            item = dict(row)
            try:
                item['reconciliation'] = json.loads(item.pop('reconciliation_json', '{}') or '{}')
            except Exception:
                item['reconciliation'] = {}
            sync_states.append(item)

    return {
        'mode': 'local_db_verification',
        'ok': journal_mode.lower() == 'wal' and spool_result.get('pending', 0) == 0,
        'data_dir': str(data_dir),
        'db_path': str(service.db_path),
        'journal_mode': journal_mode,
        'table_counts': counts,
        'spool_flush': spool_result,
        'sync_state': sync_states,
        'summary': summary,
        'backfill_detail': backfill_result,
    }


def _http_json(url: str, *, method: str = 'GET', token: str = '', payload: dict | None = None) -> tuple[int, dict]:
    headers = {'Accept': 'application/json'}
    data = None
    if token:
        headers['Authorization'] = f'Bearer {token}'
    if payload is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode('utf-8', errors='replace')
        try:
            body = json.loads(raw)
        except ValueError:
            body = {'raw': raw}
        return exc.code, body


def run_http_verification(args: argparse.Namespace) -> dict:
    base = args.http_url.rstrip('/')
    token = args.token or ''
    if not token:
        if not args.username:
            raise ValueError('--token or --username is required for --http-url verification')
        if args.password_stdin:
            password = sys.stdin.read().rstrip('\r\n')
        elif args.password:
            password = args.password
        else:
            password = getpass.getpass(f'Password for {args.username}: ')
        status, login_body = _http_json(
            f'{base}/v1/call',
            method='POST',
            payload={'operation': 'login', 'body': {'username': args.username, 'password': password}},
        )
        if status != 200 or not login_body.get('ok'):
            return {'mode': 'http_verification', 'ok': False, 'stage': 'login', 'status': status, 'response': login_body}
        token = login_body['result']['token']

    endpoints = [
        '/api/work-analytics/health',
        '/api/work-analytics/metrics',
        '/api/work-analytics/summary',
        '/api/work-analytics/employees?page=1&page_size=10',
        '/api/work-analytics/trends?granularity=day',
        '/api/work-analytics/modules/quotation/records?page=1&page_size=5',
        '/api/work-analytics/modules/pi/records?page=1&page_size=5',
        '/api/work-analytics/modules/cipl/records?page=1&page_size=5',
        '/api/work-analytics/modules/acquisition/records?page=1&page_size=5',
        '/api/work-analytics/modules/private_dev/records?page=1&page_size=5',
        '/api/work-analytics/modules/email/records?page=1&page_size=5',
    ]
    checks = []
    for ep in endpoints:
        status, body = _http_json(f'{base}{ep}', method='GET', token=token)
        checks.append({
            'endpoint': ep,
            'status': status,
            'ok': status == 200 and bool(body.get('ok')),
        })

    unauth_status, _ = _http_json(f'{base}/api/work-analytics/summary', method='GET', token='')
    checks.append({
        'endpoint': '/api/work-analytics/summary (unauthenticated)',
        'status': unauth_status,
        'ok': unauth_status == 401,
    })

    return {
        'mode': 'http_verification',
        'ok': all(item['ok'] for item in checks),
        'base_url': base,
        'checks': checks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--config', type=Path, help='Path to isolated server.json (/etc/kulontool-isolated/server.json)')
    parser.add_argument('--data-dir', type=Path, help='Explicit data directory path')
    parser.add_argument('--backfill', action='store_true', help='Force full idempotent historical backfill and daily stats recompute')
    parser.add_argument('--recompute', action='store_true', help='Recompute employee_daily_stats from existing records/events')
    parser.add_argument('--http-url', type=str, help='Verify running HTTP service (e.g. http://127.0.0.1:8765)')
    parser.add_argument('--token', type=str, help='Existing session_token for HTTP verification')
    parser.add_argument('--username', type=str, help='Username for HTTP login verification')
    parser.add_argument('--password', type=str, help='Password for HTTP login verification')
    parser.add_argument('--password-stdin', action='store_true', help='Read password from stdin')
    args = parser.parse_args(argv)

    results = {}
    if args.config or args.data_dir or args.backfill or args.recompute or not args.http_url:
        results['local'] = run_local_verification(args)
    if args.http_url:
        results['http'] = run_http_verification(args)

    overall_ok = all(section.get('ok', False) for section in results.values())
    output = {'ok': overall_ok, **results}
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0 if overall_ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
