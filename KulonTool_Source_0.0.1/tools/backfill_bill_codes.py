# -*- coding: utf-8 -*-
"""Back up analytics DB and backfill missing Fumamx bill_code values."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from controlled.work_analytics import WorkAnalyticsService


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', required=True, help='Shared data directory; clients.json optional, falls back to quotations.json/order.json archives')
    parser.add_argument('--db', required=True, help='Path to work_analytics.sqlite3')
    parser.add_argument('--backup-dir', required=True, help='Directory for the pre-change SQLite backup')
    args = parser.parse_args()

    db = Path(args.db).resolve()
    backup_dir = Path(args.backup_dir).resolve()
    if not db.is_file():
        parser.error(f'Database not found: {db}')
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    backup = backup_dir / f'work_analytics.before-bill-code.{stamp}.sqlite3'
    source = sqlite3.connect(str(db))
    target = sqlite3.connect(str(backup))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    check = sqlite3.connect(str(backup))
    try:
        integrity = check.execute('PRAGMA integrity_check').fetchone()[0]
    finally:
        check.close()
    if integrity != 'ok':
        raise RuntimeError(f'Backup integrity check failed: {integrity}')

    authority = type('BackfillAuthority', (), {'data': str(Path(args.data_dir).resolve())})()
    service = WorkAnalyticsService(authority, db_path=db)
    report = service.backfill_bill_codes()
    with service.connect() as conn:
        report['quotation_with_bill_code'] = conn.execute(
            "SELECT COUNT(*) FROM document_records WHERE doc_type='quotation' AND bill_code != ''"
        ).fetchone()[0]
        report['pi_with_bill_code'] = conn.execute(
            "SELECT COUNT(*) FROM document_records WHERE doc_type='pi' AND bill_code != ''"
        ).fetchone()[0]
        report['quotation_without_bill_code'] = conn.execute(
            "SELECT COUNT(*) FROM document_records WHERE doc_type='quotation' AND bill_code = ''"
        ).fetchone()[0]
        report['pi_without_bill_code'] = conn.execute(
            "SELECT COUNT(*) FROM document_records WHERE doc_type='pi' AND bill_code = ''"
        ).fetchone()[0]
    report.update({'database': str(db), 'backup': str(backup), 'backup_integrity': integrity})
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
