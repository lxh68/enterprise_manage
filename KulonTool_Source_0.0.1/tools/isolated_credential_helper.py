"""Standalone root-owned helper source; installation/permissions are NOT automatic.

Install only as /opt/kulontool-isolated/credential-helper.py after review.
Run via the exact sudo command in controlled/linux_credentials.py, never as a
network service. Only stdlib imports; -I prevents imports from application code.
"""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

CONFIG = Path('/etc/kulontool-isolated-credential-helper.json')
DIRECTORY = Path('/var/lib/kulontool-isolated-credentials')
HOST_KEY = Path('/var/lib/systemd/credential.secret')
NAME = 'kulontool-isolated.fumamx.v1'
MAX_ENVELOPE = 16384


def decode(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate key')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs)


def validate_request(value):
    if not isinstance(value, dict):
        raise ValueError('Invalid request')
    op = value.get('operation')
    if op == 'store':
        secret = value.get('secret')
        if (set(value) != {'operation', 'secret'} or not isinstance(secret, str)
                or not 0 < len(secret) <= 1024 or any(ord(c) < 32 for c in secret)):
            raise ValueError('Invalid secret')
    elif op not in ('load', 'clear') or set(value) != {'operation'}:
        raise ValueError('Unsupported request')
    return op


def secure_path(path, *, directory=False):
    """Root-owned paths only; no group/other writes, links or hardlink files."""
    for parent in reversed(path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise PermissionError('Unsafe credential ancestor')
    info = path.lstat()
    correct = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if (not correct or info.st_uid != 0 or info.st_mode & 0o077
            or (not directory and info.st_nlink != 1)):
        raise PermissionError('Unsafe credential path')


def authorize():
    if sys.platform != 'linux' or os.geteuid() != 0:
        raise PermissionError('Helper requires approved sudo execution')
    if len(sys.argv) != 1:
        raise ValueError('Helper accepts no command-line arguments')
    secure_path(Path(__file__).absolute())
    secure_path(CONFIG)
    if CONFIG.stat().st_size > 4096:
        raise ValueError('Invalid helper configuration')
    value = decode(CONFIG.read_bytes())
    if (not isinstance(value, dict) or set(value) != {'service_uid'}
            or type(value['service_uid']) is not int or value['service_uid'] <= 0
            or str(value['service_uid']) != os.environ.get('SUDO_UID')):
        raise PermissionError('Unexpected credential caller')
    secure_path(DIRECTORY, directory=True)
    # Host-key provisioning is a separate maintenance action. Never let encrypt
    # implicitly create a system-wide key while processing an application call.
    secure_path(HOST_KEY)


def crypt(command, content):
    args = ['/usr/bin/systemd-creds', '--name=' + NAME, '--newline=no']
    if command == 'encrypt':
        args.append('--with-key=host')
    elif command != 'decrypt':
        raise ValueError('Invalid codec operation')
    args.extend([command, '-', '-'])
    result = subprocess.run(args, input=content, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=10, check=False,
                            env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8'})
    limit = MAX_ENVELOPE if command == 'encrypt' else 4096
    if result.returncode != 0 or len(result.stdout) > limit or (command == 'encrypt' and not result.stdout):
        raise OSError('Credential codec failed')
    return result.stdout


def sync_directory(directory):
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class Vault:
    def __init__(self, directory):
        self.directory = directory
        self.path = directory / (NAME + '.cred')

    def load(self):
        try:
            secure_path(self.path)
        except FileNotFoundError:
            return ''
        if not 0 < self.path.stat().st_size <= MAX_ENVELOPE:
            raise ValueError('Invalid credential envelope')
        secret = crypt('decrypt', self.path.read_bytes()).decode('utf-8')
        if secret:
            validate_request({'operation': 'store', 'secret': secret})
        return secret

    def store(self, secret):
        # Empty plaintext is an encrypted clear tombstone, never a fallback file.
        if secret:
            validate_request({'operation': 'store', 'secret': secret})
        if self.path.exists() or self.path.is_symlink():
            secure_path(self.path)
        content = secret.encode('utf-8')
        envelope = crypt('encrypt', content)
        if crypt('decrypt', envelope) != content:
            raise OSError('Credential preparation not confirmed')
        fd, name = tempfile.mkstemp(prefix='.credential-', dir=self.directory)
        temporary = Path(name)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(envelope)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            sync_directory(self.directory)
            if self.load() != secret:
                raise OSError('Credential readback not confirmed')
        finally:
            temporary.unlink(missing_ok=True)


def execute(value):
    operation = validate_request(value)
    vault = Vault(DIRECTORY)
    if operation == 'load':
        return {'ok': True, 'secret': vault.load()}
    vault.store(value['secret'] if operation == 'store' else '')
    return {'ok': True}


def main():
    try:
        authorize()
        # Serialize all helper processes, including reads, across atomic replace.
        import fcntl
        fd = os.open(DIRECTORY / '.helper.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'r+b') as lock:
            secure_path(DIRECTORY / '.helper.lock')
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            raw = sys.stdin.buffer.read(16385)
            if not 0 < len(raw) <= 16384:
                raise ValueError('Invalid request size')
            result = execute(decode(raw))
        print(json.dumps(result, ensure_ascii=True), flush=True)
        return 0
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        # Codec stderr, request content and arbitrary exceptions are never emitted.
        print('{"ok":false}', flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
