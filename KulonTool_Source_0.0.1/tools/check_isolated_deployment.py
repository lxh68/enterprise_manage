"""Read-only isolated-pilot preflight. Does not initialize, bind, install or import the app."""
import argparse
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys

SOURCE = Path(__file__).resolve().parents[1]
MATERIALS = SOURCE / 'deployment/linux-isolated'
MODULES = {'certifi': 'certifi', 'charset-normalizer': 'charset_normalizer', 'et_xmlfile': 'et_xmlfile',
           'idna': 'idna', 'openpyxl': 'openpyxl', 'requests': 'requests', 'urllib3': 'urllib3'}


def pins(path):
    result = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        match = re.fullmatch(r'([A-Za-z0-9_-]+)==([0-9]+(?:\.[0-9]+)*)', line)
        if not match or match[1] in result:
            raise ValueError('Invalid or repeated dependency pin')
        result[match[1]] = match[2]
    if set(result) != set(MODULES):
        raise ValueError('Unexpected isolated dependency set')
    return result


def occupied_ports(lines):
    result = set()
    for line in lines.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 4 and fields[3] == '0A':
            result.add(int(fields[1].rsplit(':', 1)[1], 16))
    return result


def private_directory(path, uid):
    info = path.lstat()
    return stat.S_ISDIR(info.st_mode) and info.st_uid == uid and not info.st_mode & 0o077


def report(config_file=None, *, material_only=False):
    checks = []
    def check(name, passed):
        checks.append({'name': name, 'ok': bool(passed)})
    try:
        proposed = pins(MATERIALS / 'requirements.proposed.txt')
        check('dependency_list', True)
    except (OSError, ValueError):
        proposed = {}
        check('dependency_list', False)
    for name, version in proposed.items():
        try:
            valid = importlib.metadata.version(name) == version and importlib.util.find_spec(MODULES[name]) is not None
        except (ImportError, ValueError):
            valid = False
        check('dependency:' + name, valid)
    check('python_3_12', sys.version_info[:2] == (3, 12))
    check('source_entry', (SOURCE / 'server_entry.py').is_file())
    if not material_only:
        check('linux', sys.platform == 'linux')
        uid = getattr(os, 'geteuid', lambda: 0)()
        check('nonroot_service_identity', uid != 0)
        try:
            spec = importlib.util.spec_from_file_location('isolated_config_preflight', SOURCE / 'controlled/server_config.py')
            settings = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(settings)
            root, port = settings.load_settings(config_file)
            check('explicit_isolated_config', True)
            private = all(private_directory(path, uid) for path in
                          (root, root / 'data', root / 'files', root / 'state', root / 'local'))
            check('private_directories', private)
            marker = root / settings.MARKER
            check('isolated_identity', private and not marker.is_symlink()
                  and json.loads(marker.read_text(encoding='utf-8')) == settings.IDENTITY)
            check('account_files_present', private and all(not (root / 'data' / name).is_symlink()
                  and (root / 'data' / name).is_file() for name in ('users.json', 'users.json.state')))
            # Observational check only. The service's actual bind is authoritative.
            ports = occupied_ports(Path('/proc/net/tcp').read_text(encoding='ascii'))
            ipv6 = Path('/proc/net/tcp6')
            if ipv6.exists():
                ports |= occupied_ports(ipv6.read_text(encoding='ascii'))
            check('loopback_port_observed_free', port not in ports)
        except (OSError, ValueError, TypeError):
            check('isolated_runtime_paths_or_port', False)
    passed = all(item['ok'] for item in checks)
    return {'mode': 'materials' if material_only else 'isolated-runtime', 'ok': passed, 'checks': checks,
            'not_verified': ['Linux package resolution and release hashes', 'account semantics and business data',
                             'credential helper authorization', 'TLS/proxy/firewall', 'backup/restore and capacity']}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--material-only', action='store_true')
    args = parser.parse_args(argv)
    if not args.material_only and args.config is None:
        parser.error('--config is required for an isolated runtime check')
    result = report(args.config, material_only=args.material_only)
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
