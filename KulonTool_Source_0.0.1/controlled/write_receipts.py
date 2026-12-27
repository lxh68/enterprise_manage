"""Bounded durable receipts for one JSON collection in the single-writer service.

Prepared records are synced before the business replace. Recovery compares the
actual file hash; unresolved external changes block writes rather than replaying.
This does not make multiple business files or orphan attachments transactional.
"""
import hashlib
import json
import os
from pathlib import Path
import stat
import uuid

LIMIT = 1024
MAX_LEDGER = 2 * 1024 * 1024


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def file_hash(path):
    try:
        with path.open('rb') as f:
            result = hashlib.sha256()
            for block in iter(lambda: f.read(1024 * 1024), b''):
                result.update(block)
            return result.hexdigest()
    except FileNotFoundError:
        return None


def sync_directory(path):
    if os.name == 'posix':
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class Receipts:
    def __init__(self, data, collection, filename):
        self.business = Path(data) / filename
        self.directory = Path(data).parent / 'state' / 'write-receipts'
        self.path = self.directory / (collection + '.json')

    def load(self):
        for p in (self.directory, self.directory.parent, self.path):
            if p.is_symlink():
                raise ValueError('Linked receipt path')
        if not self.path.exists():
            return []
        info = self.path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_LEDGER:
            raise ValueError('Receipt ledger limit')
        def pairs(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError('Duplicate receipt key')
                result[key] = value
            return result
        value = json.loads(self.path.read_bytes(), object_pairs_hook=pairs)
        if not isinstance(value, dict) or set(value) != {'format', 'entries'} or value['format'] != 1:
            raise ValueError('Invalid receipt ledger')
        entries = value['entries']
        if not isinstance(entries, list) or len(entries) > LIMIT:
            raise ValueError('Invalid receipt entries')
        seen = set()
        for entry in entries:
            if (not isinstance(entry, dict) or set(entry) != {'id', 'principal', 'request', 'before', 'after', 'phase'}
                    or entry['phase'] not in ('prepared', 'confirmed', 'not_applied')):
                raise ValueError('Invalid receipt')
            for field in ('id', 'principal', 'request', 'before', 'after'):
                v = entry[field]
                if v is None and field == 'before':
                    continue
                if not isinstance(v, str) or len(v) != 64 or any(c not in '0123456789abcdef' for c in v):
                    raise ValueError('Invalid receipt digest')
            key = (entry['principal'], entry['id'])
            if key in seen:
                raise ValueError('Duplicate receipt identity')
            seen.add(key)
        if sum(e['phase'] == 'prepared' for e in entries) > 1:
            raise ValueError('Multiple unresolved writes')
        return entries

    def persist(self, entries):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        raw = canonical({'format': 1, 'entries': entries})
        if len(raw) > MAX_LEDGER:
            raise ValueError('Receipt ledger full')
        temporary = self.directory / ('.receipt-' + uuid.uuid4().hex)
        try:
            fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, 'wb') as f:
                f.write(raw); f.flush(); os.fsync(f.fileno())
            os.replace(temporary, self.path)
            sync_directory(self.directory)
            sync_directory(self.directory.parent)
        finally:
            temporary.unlink(missing_ok=True)

    def reconcile(self):
        entries = self.load()
        pending = next((e for e in entries if e['phase'] == 'prepared'), None)
        if pending:
            actual = file_hash(self.business)
            if actual == pending['after']:
                sync_directory(self.business.parent)
                pending['phase'] = 'confirmed'
            elif actual == pending['before']:
                pending['phase'] = 'not_applied'
            else:
                raise ValueError('Prepared write cannot be resolved; preserve state')
            self.persist(entries)
        return entries

    def run(self, user, body, write):
        operation = body.get('operation_id')
        if not isinstance(operation, str) or len(operation) != 64 or any(c not in '0123456789abcdef' for c in operation):
            raise ValueError('Invalid operation ID')
        principal = hashlib.sha256(canonical([user['username'].casefold(), user['password_hash']])).hexdigest()
        request = hashlib.sha256(canonical(body)).hexdigest()
        entries = self.reconcile()
        entry = next((e for e in entries if e['id'] == operation and e['principal'] == principal), None)
        if entry:
            if entry['request'] != request:
                raise ValueError('Operation ID reused with different content')
            if entry['phase'] == 'confirmed':
                return {'revision': entry['after'], 'operation_id': operation, 'replayed': True}
            entries.remove(entry)
        elif len(entries) >= LIMIT:
            raise ValueError('Receipt ledger full; maintenance required')

        def prepare(before, after):
            nonlocal entry
            entry = {'id': operation, 'principal': principal, 'request': request,
                     'before': before, 'after': after, 'phase': 'prepared'}
            entries.append(entry)
            self.persist(entries)

        try:
            write(prepare)
        except Exception:
            # False save can mean replace succeeded but acknowledgement failed.
            current = self.reconcile()
            resolved = next((e for e in current if e['id'] == operation and e['principal'] == principal), None)
            if resolved and resolved['phase'] == 'confirmed':
                return {'revision': resolved['after'], 'operation_id': operation, 'replayed': True}
            raise
        current = self.reconcile()
        confirmed = next((e for e in current if e['id'] == operation and e['principal'] == principal), None)
        if not confirmed or confirmed['phase'] != 'confirmed':
            raise ValueError('Business commit unconfirmed')
        return {'revision': confirmed['after'], 'operation_id': operation, 'replayed': False}
