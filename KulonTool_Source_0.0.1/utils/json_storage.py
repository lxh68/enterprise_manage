"""Cooperating JSON writers: byte-range lock, revision check and verified replace.

No JSON schema change. Raw file access and writers bypassing this protocol are
outside its protection; qualify SMB locking/durability on the actual server.
"""
import hashlib
import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from copy import deepcopy
from utils.app_logger import get_logger

log = get_logger('data')
LOCK_TIMEOUT = 5.0
_thread_locks = {}
_thread_locks_guard = threading.Lock()


class JsonConflictError(RuntimeError):
    """Snapshot is stale. Reread before retrying the operation."""


class _JsonDict(dict):
    pass


class _JsonList(list):
    pass


def _path(filename):
    return os.path.normcase(os.path.abspath(os.fspath(filename)))


def _read_version(filename):
    try:
        with open(filename, 'rb') as stream:
            raw = stream.read()
    except FileNotFoundError:
        return None, None
    return json.loads(raw.decode('utf-8')), hashlib.sha256(raw).hexdigest()


def load_json_data(filename, default_data):
    """Keep dict/list compatibility; revision metadata is not JSON-serialized."""
    if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
        from controlled.client import get_client
        if get_client()._collection(filename) is not None:
            return get_client().load(filename, default_data)
    writable = True
    try:
        data, version = _read_version(filename)
        if version is None:
            data = deepcopy(default_data)
    except (OSError, ValueError):
        data, version, writable = deepcopy(default_data), None, False
    if isinstance(data, dict):
        data = _JsonDict(data)
    elif isinstance(data, list):
        data = _JsonList(data)
    else:
        return data
    data._json_path = _path(filename)
    data._json_version = version
    data._json_writable = writable
    return data


@contextmanager
def file_lock(filename, timeout=None):
    """Lock a persistent sidecar byte. Never unlink a shared lock file."""
    timeout = LOCK_TIMEOUT if timeout is None else max(0, timeout)
    filename = _path(filename)
    with _thread_locks_guard:
        local_lock = _thread_locks.setdefault(filename, threading.Lock())
    deadline = time.monotonic() + timeout
    if not local_lock.acquire(timeout=timeout):
        raise TimeoutError('JSON writer lock timed out')
    stream, locked = None, False
    try:
        folder = os.path.dirname(filename)
        os.makedirs(folder, exist_ok=True)
        lock_path = os.path.join(folder, '.' + os.path.basename(filename) + '.lock')
        descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_BINARY', 0), 0o600)
        stream = os.fdopen(descriptor, 'r+b', buffering=0)
        if os.fstat(stream.fileno()).st_size == 0:
            stream.write(b'\0')
        while True:
            try:
                stream.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError('JSON writer lock timed out')
                time.sleep(min(.02, max(0, deadline - time.monotonic())))
        yield
    finally:
        try:
            if stream is not None:
                try:
                    if locked:
                        stream.seek(0)
                        if os.name == 'nt':
                            import msvcrt
                            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
                finally:
                    stream.close()
        finally:
            local_lock.release()


def save_json_data(filename, data, *, raise_on_conflict=False):
    """Lock/check/flush/replace/verify. False can mean an unconfirmed commit.

    Plain dict/list retain replacement semantics for legacy callers. Only a
    loaded snapshot (metadata preserved) has optimistic concurrency protection.
    """
    if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
        from controlled.client import get_client
        if get_client()._collection(filename) is not None:
            return get_client().save(filename, data, raise_on_conflict=raise_on_conflict)
    tmp, descriptor = None, None
    try:
        filename = _path(filename)
        payload = json.dumps(data, indent=4, ensure_ascii=False, allow_nan=False).encode('utf-8')
        with file_lock(filename):
            _, current_version = _read_version(filename)
            if getattr(data, '_json_path', None) == filename:
                if not data._json_writable:
                    raise ValueError('Refusing to overwrite a failed JSON read')
                if data._json_version != current_version:
                    raise JsonConflictError('JSON changed; refresh and retry')
            candidate = os.path.join(os.path.dirname(filename), f'.{os.path.basename(filename)}.{uuid.uuid4().hex}.tmp')
            descriptor = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
            tmp = candidate
            with os.fdopen(descriptor, 'wb') as stream:
                descriptor = None
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, filename)
            tmp = None
            _, version = _read_version(filename)
            if version != hashlib.sha256(payload).hexdigest():
                raise OSError('JSON verification failed; refresh to confirm commit state')
            if getattr(data, '_json_path', None) == filename:
                data._json_version = version
        return True
    except JsonConflictError:
        if raise_on_conflict:
            raise
        log.warning('JSON changed; refresh before retrying: %s', filename)
        return False
    except (OSError, ValueError, TypeError):
        log.exception('JSON save failed or commit unconfirmed; refresh to check: %s', filename)
        return False
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
