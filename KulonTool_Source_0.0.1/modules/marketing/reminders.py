"""Daily account reminders in Shanghai time, independent of CRM/search/AI calls."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import uuid

SHANGHAI = timezone(timedelta(hours=8))
MESSAGE = '亲，今天你开发客户了吗？'
INTERVAL_SECONDS = 30 * 60
LEASE_SECONDS = 5 * 60


class ReminderStore:
    def __init__(self, account_directory, clock=None):
        self.directory = Path(account_directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory/'reminders.sqlite3'
        self.clock = clock or (lambda: datetime.now(SHANGHAI))
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS usage_days(day TEXT PRIMARY KEY, started_at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS reminder_days(day TEXT PRIMARY KEY, notified_at REAL,
                    lease_token TEXT, lease_until REAL);
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:yield db
        finally:db.close()

    def now(self):
        value = self.clock()
        if value.tzinfo is None:
            raise ValueError('提醒时间必须包含时区')
        return value.astimezone(SHANGHAI)

    def mark_started(self):
        now = self.now()
        with self.connect() as db:
            db.execute('INSERT OR IGNORE INTO usage_days VALUES (?,?)', (now.date().isoformat(), now.timestamp()))

    def used(self, db, day):
        if db.execute('SELECT 1 FROM usage_days WHERE day=?', (day,)).fetchone():
            return True
        # Recognize tasks created before this feature, or if the auxiliary usage
        # write was unavailable. Never create/load a marketing service or call CRM.
        path = self.directory/'acquisition.sqlite3'
        if not path.is_file():
            return False
        history = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=5)
        try:
            return bool(history.execute('SELECT 1 FROM tasks WHERE day=? LIMIT 1', (day,)).fetchone())
        finally:history.close()

    def check(self):
        now = self.now(); day = now.date().isoformat(); stamp = now.timestamp()
        cutoff = now.replace(hour=9, minute=30, second=0, microsecond=0)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            used = self.used(db, day)
            result = {'day':day, 'due':False, 'used_today':used, 'message':MESSAGE, 'next_check_seconds':60}
            if used:
                db.execute('UPDATE reminder_days SET lease_token=NULL,lease_until=NULL WHERE day=?', (day,))
                return result
            if now < cutoff:
                result['next_check_seconds'] = max(1, min(60, int((cutoff-now).total_seconds())))
                return result
            row = db.execute('SELECT * FROM reminder_days WHERE day=?', (day,)).fetchone()
            if row and (row['lease_until'] or 0) > stamp:
                return result
            if row and row['notified_at'] is not None and stamp-row['notified_at'] < INTERVAL_SECONDS:
                result['next_check_seconds'] = max(1,min(60,int(INTERVAL_SECONDS-(stamp-row['notified_at']))))
                return result
            token = uuid.uuid4().hex
            db.execute('INSERT INTO reminder_days VALUES (?,?,?,?) ON CONFLICT(day) DO UPDATE SET '
                       'lease_token=excluded.lease_token,lease_until=excluded.lease_until',
                       (day, None, token, stamp+LEASE_SECONDS))
            return dict(result, due=True, lease=token)

    def acknowledge(self, day, token):
        if not isinstance(day, str) or not isinstance(token, str) or len(token) != 32:
            return {'acknowledged':False}
        now = self.now(); stamp = now.timestamp()
        if day != now.date().isoformat():
            return {'acknowledged':False}
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            used = self.used(db, day)
            row = db.execute('SELECT * FROM reminder_days WHERE day=?', (day,)).fetchone()
            if not row or row['lease_token'] != token or (row['lease_until'] or 0) < stamp:
                return {'acknowledged':False, 'used_today':used}
            db.execute('UPDATE reminder_days SET notified_at=?,lease_token=NULL,lease_until=NULL WHERE day=?',
                       (None if used else stamp, day))
            return {'acknowledged':not used, 'used_today':used}
