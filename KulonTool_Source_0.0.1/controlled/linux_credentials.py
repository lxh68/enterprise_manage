"""Client of the fixed, separately installed isolated-pilot credential helper."""
import json
import os
import subprocess
import sys

COMMAND = ('/usr/bin/sudo', '-n', '--', '/usr/bin/python3', '-I', '-B',
           '/opt/kulontool-isolated/credential-helper.py')
ENVIRONMENT = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8'}


def valid_secret(value):
    return isinstance(value, str) and 0 < len(value) <= 1024 and not any(ord(c) < 32 for c in value)


def request(operation, value=None):
    if (sys.platform != 'linux' or os.environ.get('KULONTOOL_CONTROLLED_ROLE') != 'service'
            or os.environ.get('KULONTOOL_SERVICE_CREDENTIALS') != 'linux-systemd-helper'):
        raise OSError('Linux credential backend requires explicit isolated service configuration')
    body = {'operation': operation}
    if operation == 'store':
        if not valid_secret(value):
            return False
        body['secret'] = value
    elif operation not in ('load', 'clear'):
        raise ValueError('Unsupported credential operation')
    try:
        result = subprocess.run(COMMAND, input=json.dumps(body).encode('utf-8'),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=30, check=False, env=ENVIRONMENT)
        if result.returncode != 0 or len(result.stdout) > 16384:
            raise ValueError('Credential helper refused operation')
        response = json.loads(result.stdout)
        expected = {'ok', 'secret'} if operation == 'load' else {'ok'}
        if not isinstance(response, dict) or set(response) != expected or response['ok'] is not True:
            raise ValueError('Invalid credential helper response')
        if operation == 'load':
            secret = response['secret']
            if secret != '' and not valid_secret(secret):
                raise ValueError('Invalid stored credential')
            return secret
        return True
    except (OSError, ValueError, subprocess.SubprocessError):
        raise OSError('Linux credential operation failed; no shared/plaintext fallback') from None
