"""Local SQLite persistence. Every connection belongs to the calling thread."""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import os
import sqlite3
import uuid


def now():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')


def process_alive(pid):
    if type(pid) is not int or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.GetExitCodeProcess.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
        kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5
        try:
            code = ctypes.c_ulong()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


class MarketingStore:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, day TEXT NOT NULL,
                    status TEXT NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS leads(id TEXT PRIMARY KEY, domain TEXT UNIQUE NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS task_leads(task_id TEXT NOT NULL, lead_id TEXT NOT NULL,
                    PRIMARY KEY(task_id, lead_id));
                CREATE TABLE IF NOT EXISTS discoveries(profile_id TEXT NOT NULL, day TEXT NOT NULL, domain TEXT NOT NULL,
                    PRIMARY KEY(profile_id, day, domain));
                CREATE TABLE IF NOT EXISTS search_history(key TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS deleted_leads(id TEXT PRIMARY KEY, domain TEXT UNIQUE NOT NULL, data TEXT NOT NULL);
            ''')
            needs_legacy_history = db.execute('SELECT COUNT(*) FROM search_history').fetchone()[0] == 0
        if needs_legacy_history:
            for row in self.query_history():
                if row.get('status') == 'legacy':
                    self.save_query(row)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def profiles(self):
        with self.connect() as db:
            return {r['name']: json.loads(r['data']) for r in db.execute('SELECT * FROM profiles ORDER BY rowid')}

    def save_profile(self, profile, original_name=None):
        with self.connect() as db:
            original = db.execute('SELECT * FROM profiles WHERE name=?', (original_name,)).fetchone()
            exists = db.execute('SELECT id FROM profiles WHERE name=?', (profile['name'],)).fetchone()
            if exists and (not original or exists['id'] != original['id']):
                raise ValueError('画像名称已存在，请修改名称。')
            profile = dict(profile)
            profile['created_at'] = json.loads(original['data'])['created_at'] if original else now()
            profile['updated_at'] = now()
            identity = original['id'] if original else uuid.uuid4().hex
            db.execute('INSERT OR REPLACE INTO profiles VALUES(?,?,?)', (identity, profile['name'], json.dumps(profile, ensure_ascii=False)))
        return profile

    def profile_id(self, name):
        with self.connect() as db:
            row = db.execute('SELECT id FROM profiles WHERE name=?', (name,)).fetchone()
            if not row:
                raise ValueError('请先保存画像。')
            return row['id']

    def create_task(self, profile, plan, settings):
        identity = uuid.uuid4().hex
        data = {'id': identity, 'profile': profile, 'plan': plan, 'settings': settings,
                'owner_pid': os.getpid(),
                'profile_id': self.profile_id(profile['name']), 'cursor': 0, 'new_companies': 0,
                'created_at': now(), 'updated_at': now(), 'events': [], 'search_calls': 0, 'ai_usage': []}
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for row in db.execute("SELECT data FROM tasks WHERE status='运行中'"):
                active = json.loads(row['data'])
                if process_alive(active.get('owner_pid')):
                    raise ValueError('其他本地窗口已有获客任务运行，请等待完成或在原窗口停止。')
            db.execute('INSERT INTO tasks VALUES(?,?,?,?,?)',
                       (identity, self.profile_id(profile['name']), now()[:10], '运行中', json.dumps(data, ensure_ascii=False)))
        return data

    def update_task(self, task, status):
        task['updated_at'] = now()
        task['status'] = status
        with self.connect() as db:
            db.execute('UPDATE tasks SET status=?, data=? WHERE id=?', (status, json.dumps(task, ensure_ascii=False), task['id']))

    def quota_used(self, profile_id):
        with self.connect() as db:
            return db.execute('SELECT COUNT(*) FROM discoveries WHERE profile_id=? AND day=?', (profile_id, now()[:10])).fetchone()[0]

    def add_lead(self, task_id, profile_id, quota, lead):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT id FROM leads WHERE domain=?', (lead['website'],)).fetchone()
            if existing:
                # A local repeated discovery is not a new customer or a quota debit.
                db.execute('INSERT OR IGNORE INTO task_leads VALUES(?,?)', (task_id, existing['id']))
                return False
            if db.execute('SELECT 1 FROM deleted_leads WHERE domain=?', (lead['website'],)).fetchone():
                # A salesperson removed this company; later searches must not bring it back.
                return False
            used = db.execute('SELECT COUNT(*) FROM discoveries WHERE profile_id=? AND day=?', (profile_id, now()[:10])).fetchone()[0]
            if used >= quota:
                raise ValueError('该画像今日新增企业配额已用完。')
            db.execute('INSERT INTO leads VALUES(?,?,?)', (lead['id'], lead['website'], json.dumps(lead, ensure_ascii=False)))
            db.execute('INSERT INTO task_leads VALUES(?,?)', (task_id, lead['id']))
            db.execute('INSERT OR IGNORE INTO discoveries VALUES(?,?,?)', (profile_id, now()[:10], lead['website']))
            return True

    def save_lead(self, lead):
        with self.connect() as db:
            db.execute('UPDATE leads SET data=? WHERE id=?', (json.dumps(lead, ensure_ascii=False), lead['id']))

    def save_company_report(self, identity, website, report):
        with self.connect() as db:
            updated = db.execute(
                "UPDATE leads SET data=json_set(data, '$.apollo_company', json(?)) WHERE id=? AND domain=?",
                (json.dumps(report, ensure_ascii=False), identity, website))
            if not updated.rowcount:
                raise ValueError('客户资料已变化，请刷新后重试。')

    def delete_lead(self, identity):
        """Remove a lead and keep a tombstone so discovery does not re-add it.

        Daily discovery quota rows are intentionally kept: deleting is not a refund.
        """
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM leads WHERE id=?', (identity,)).fetchone()
            if not row:
                raise ValueError('客户不存在或已删除，请刷新后重试。')
            lead = json.loads(row['data'])
            record = {'id': row['id'], 'name': lead.get('name', ''), 'website': row['domain'], 'deleted_at': now()}
            db.execute('INSERT OR REPLACE INTO deleted_leads VALUES(?,?,?)',
                       (row['id'], row['domain'], json.dumps(record, ensure_ascii=False)))
            db.execute('DELETE FROM leads WHERE id=?', (identity,))
            db.execute('DELETE FROM task_leads WHERE lead_id=?', (identity,))
        return record

    def deleted_leads(self):
        with self.connect() as db:
            return [json.loads(r['data']) for r in db.execute('SELECT data FROM deleted_leads ORDER BY rowid')]

    def query_history(self):
        from modules.marketing.discovery import search_key
        with self.connect() as db:
            result = {r['key']: json.loads(r['data']) for r in db.execute('SELECT * FROM search_history ORDER BY rowid')}
            legacy = [json.loads(r['data']) for r in db.execute('SELECT data FROM tasks ORDER BY rowid')]
        # Import actual charged legacy attempts, not unexecuted preview plans.
        for task in legacy:
            if task.get('strategy_version'):
                continue
            for query in task.get('plan', [])[:task.get('search_calls', 0)]:
                row = dict(query, page=query.get('page', 1), channel=query.get('channel', 'website'), status='legacy')
                result.setdefault(search_key(row), row)
        return list(result.values())

    def save_query(self, query):
        from modules.marketing.discovery import search_key
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO search_history VALUES(?,?)',
                       (search_key(query), json.dumps(query, ensure_ascii=False)))

    def leads(self):
        with self.connect() as db:
            return {r['id']: json.loads(r['data']) for r in db.execute('SELECT * FROM leads ORDER BY rowid DESC')}

    def tasks(self):
        with self.connect() as db:
            return [json.loads(r['data']) for r in db.execute('SELECT data FROM tasks ORDER BY rowid DESC LIMIT 30')]

    def recover(self):
        # A killed process must not leave a task looking active forever.
        for task in self.tasks():
            if task.get('status', '运行中') == '运行中' and not process_alive(task.get('owner_pid')):
                self.update_task(task, '中断，可重新获客')
