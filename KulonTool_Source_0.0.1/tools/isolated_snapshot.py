"""Offline Linux pilot data snapshots. No production migration or key backup.

Run as root after stopping the pilot proxy and service. Restore only to a new
directory; test absolute attachment paths with a private systemd BindPaths mount.
The original data root, credentials host key and TLS keys are never overwritten.
"""
import argparse
from contextlib import contextmanager
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import sys
import tarfile
import tempfile

MARKER = '.kulon-isolated-service.json'
IDENTITY = {'format': 1, 'mode': 'isolated-test'}
MAX_FILES = 100000
MAX_FILE = 1024 ** 3
MAX_TOTAL = 16 * 1024 ** 3


def local_path(value):
    raw = os.fspath(value)
    path = Path(raw)
    if (not path.is_absolute() or path == Path('/') or '..' in path.parts
            or raw.startswith(('//', '\\\\')) or raw[:2].upper() == 'T:'):
        raise ValueError('Explicit local absolute path required')
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError('Linked paths refused')
    return path


def digest(stream):
    result = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        result.update(block)
    return result.hexdigest()


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def stopped_lock(root):
    import fcntl
    # Same persistent sidecar as server_entry/file_lock; never unlink it.
    if not stat.S_ISDIR((root / 'state').lstat().st_mode):
        raise ValueError('Real state directory required')
    fd = os.open(root / 'state' / '.service-process.lock', os.O_RDWR | os.O_NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_nlink != 1:
            raise ValueError('Invalid service lock')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def private_parent(path):
    parent = path.parent
    s = parent.stat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o077:
        raise ValueError('Root-owned private parent directory required')


def inventory(root):
    marker = (root / MARKER).lstat()
    if not stat.S_ISREG(marker.st_mode) or marker.st_nlink != 1:
        raise ValueError('Regular unlinked identity required')
    if json.loads((root / MARKER).read_text()) != IDENTITY:
        raise ValueError('Pilot identity required')
    if root.stat().st_uid == 0 or root.stat().st_mode & 0o077:
        raise ValueError('Private non-root service data required')
    rows, total = [], 0
    for p in sorted(root.rglob('*')):
        s = p.lstat()
        if stat.S_ISDIR(s.st_mode):
            continue
        if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
            raise ValueError('Only regular, unlinked data files supported')
        total += s.st_size
        if s.st_size > MAX_FILE or total > MAX_TOTAL or len(rows) >= MAX_FILES:
            raise ValueError('Pilot snapshot limit exceeded')
        with p.open('rb') as f:
            sha = digest(f)
        rows.append({'path': p.relative_to(root).as_posix(), 'size': s.st_size, 'sha256': sha})
    required = {MARKER, 'data/users.json', 'data/users.json.state', 'state/.service-process.lock'}
    if not required.issubset({r['path'] for r in rows}):
        raise ValueError('Incomplete account/lifecycle/lock files')
    return rows


def safe_name(value):
    if not isinstance(value, str) or not value or '\\' in value:
        raise ValueError('Invalid member path')
    p = PurePosixPath(value)
    if p.is_absolute() or '..' in p.parts or p.as_posix() != value or value == '.':
        raise ValueError('Unsafe member path')
    return value


def verify(archive):
    members = archive.getmembers()
    if len(members) > MAX_FILES + 1 or len({m.name for m in members}) != len(members):
        raise ValueError('Duplicate/excessive archive members')
    if any(not m.isfile() or m.size < 0 or m.size > MAX_FILE for m in members):
        raise ValueError('Only bounded regular archive members supported')
    header = archive.getmember('manifest.json')
    if header.size > 16 * 1024 ** 2:
        raise ValueError('Manifest too large')
    manifest = json.load(archive.extractfile(header))
    if (not isinstance(manifest, dict) or manifest.get('format') != 1
            or manifest.get('mode') != 'isolated-test'
            or not isinstance(manifest.get('files'), list)):
        raise ValueError('Invalid snapshot manifest')
    local_path(manifest['root'])
    rows = manifest['files']
    expected, total = {}, 0
    for r in rows:
        name = safe_name(r['path'])
        if name in expected or type(r['size']) is not int or not 0 <= r['size'] <= MAX_FILE:
            raise ValueError('Invalid file manifest')
        expected['root/' + name] = r
        total += r['size']
    if total > MAX_TOTAL or set(expected) | {'manifest.json'} != {m.name for m in members}:
        raise ValueError('Snapshot contents differ from manifest')
    required = {MARKER, 'data/users.json', 'data/users.json.state', 'state/.service-process.lock'}
    if not required.issubset({r['path'] for r in rows}):
        raise ValueError('Missing snapshot lifecycle files')
    for name, r in expected.items():
        m = archive.getmember(name)
        if m.size != r['size'] or digest(archive.extractfile(m)) != r['sha256']:
            raise ValueError('Snapshot checksum mismatch')
    if json.load(archive.extractfile('root/' + MARKER)) != IDENTITY:
        raise ValueError('Invalid pilot identity')
    return manifest


def backup(root, destination, revision):
    root, destination = local_path(root), local_path(destination)
    private_parent(destination)
    if root == destination or root in destination.parents or destination.exists():
        raise ValueError('New snapshot outside source root required')
    if not revision or len(revision) != 40 or any(c not in '0123456789abcdef' for c in revision):
        raise ValueError('Exact source commit required')
    # Reject a linked marker before reading its contents or taking the lock.
    if (root / MARKER).is_symlink():
        raise ValueError('Linked identity refused')
    with stopped_lock(root):
        rows = inventory(root)
        manifest = {'format': 1, 'mode': 'isolated-test', 'root': str(root),
                    'source_commit': revision, 'files': rows}
        fd, temporary = tempfile.mkstemp(prefix='.snapshot-', dir=destination.parent)
        try:
            with os.fdopen(fd, 'w+b') as raw:
                with tarfile.open(fileobj=raw, mode='w:gz') as tar:
                    data = json.dumps(manifest, sort_keys=True).encode('utf-8')
                    info = tarfile.TarInfo('manifest.json'); info.size = len(data); info.mode = 0o600
                    tar.addfile(info, io.BytesIO(data))
                    for row in rows:
                        info = tarfile.TarInfo('root/' + row['path'])
                        info.size = row['size']; info.mode = 0o600
                        with (root / row['path']).open('rb') as f:
                            tar.addfile(info, f)
                raw.flush(); os.fsync(raw.fileno())
            with tarfile.open(temporary, 'r:gz') as tar:
                verify(tar)
            # Exclusive publication: never overwrite a prior backup.
            os.link(temporary, destination)
            fsync_dir(destination.parent)
        finally:
            Path(temporary).unlink(missing_ok=True)
    return {'ok': True, 'files': len(rows), 'source_commit': revision}


def restore(snapshot, destination, uid, gid):
    snapshot, destination = local_path(snapshot), local_path(destination)
    private_parent(destination)
    s = snapshot.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_uid != 0 or s.st_mode & 0o077:
        raise ValueError('Root-private regular snapshot required')
    if uid <= 0 or gid <= 0 or destination.exists():
        raise ValueError('Non-root identity and new restore directory required')
    with tarfile.open(snapshot, 'r:gz') as tar:
        manifest = verify(tar)
        source = local_path(manifest['root'])
        if destination == source or source in destination.parents or destination in source.parents:
            raise ValueError('Restore must be separate from original root')
        staging = Path(tempfile.mkdtemp(prefix='.restore-', dir=destination.parent))
        try:
            # Keep JSON, lifecycle files and absolute attachment paths byte-identical.
            for name in ('data', 'files', 'state', 'local', 'unused'):
                (staging / name).mkdir(mode=0o700)
            for row in manifest['files']:
                p = staging / row['path']
                p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with p.open('xb') as target, tar.extractfile('root/' + row['path']) as original:
                    shutil.copyfileobj(original, target, length=1024 * 1024)
                    target.flush(); os.fsync(target.fileno())
                p.chmod(0o600)
                with p.open('rb') as f:
                    if digest(f) != row['sha256']:
                        raise ValueError('Restored readback mismatch')
            for p in sorted(staging.rglob('*'), reverse=True):
                os.chown(p, uid, gid)
                if p.is_dir():
                    p.chmod(0o700); fsync_dir(p)
            os.chown(staging, uid, gid); fsync_dir(staging)
            # Linux atomic no-replace rename: a racing destination is never adopted.
            libc = ctypes.CDLL(None, use_errno=True)
            result = libc.renameat2(-100, os.fsencode(staging), -100, os.fsencode(destination), 1)
            if result != 0:
                raise OSError(ctypes.get_errno(), 'Restore publication refused')
            fsync_dir(destination.parent)
        finally:
            if staging.exists():
                shutil.rmtree(staging)
    return {'ok': True, 'files': len(manifest['files']), 'source_commit': manifest['source_commit'],
            'absolute_paths_preserved': True, 'requires_original_path_mount_for_drill': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='operation', required=True)
    b = sub.add_parser('backup'); b.add_argument('--root', required=True)
    b.add_argument('--destination', required=True); b.add_argument('--source-commit', required=True)
    r = sub.add_parser('restore'); r.add_argument('--snapshot', required=True)
    r.add_argument('--destination', required=True); r.add_argument('--service-user', required=True)
    args = parser.parse_args()
    try:
        if sys.platform != 'linux' or os.geteuid() != 0:
            raise ValueError('Root maintenance on Linux required')
        if args.operation == 'backup':
            result = backup(args.root, args.destination, args.source_commit)
        else:
            import pwd
            user = pwd.getpwnam(args.service_user)
            result = restore(args.snapshot, args.destination, user.pw_uid, user.pw_gid)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, AttributeError):
        print('Snapshot operation refused or unconfirmed; preserve existing data and inspect maintenance evidence.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
