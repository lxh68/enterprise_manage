"""Explicit configuration for the isolated headless pilot, before app imports."""
import json
import ntpath
import os
from pathlib import Path
import sys

MARKER = '.kulon-isolated-service.json'
IDENTITY = {'format': 1, 'mode': 'isolated-test'}


def load_settings(filename):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate configuration key')
            result[key] = value
        return result

    value = json.loads(Path(filename).read_text(encoding='utf-8'), object_pairs_hook=pairs)
    if not isinstance(value, dict) or set(value) != {'mode', 'root', 'port'}:
        raise ValueError('Expected exactly mode, root and port; no credentials in config')
    if value['mode'] != 'isolated-test':
        raise ValueError('Only isolated-test is implemented in this batch')
    raw = value['root']
    if not isinstance(raw, str) or not raw.strip() or raw != raw.strip():
        raise ValueError('An explicit absolute local root is required')
    # Check Windows spellings even when running on POSIX, before resolving paths.
    if ntpath.splitdrive(raw)[0].upper() == 'T:' or raw.startswith(('\\\\', '//')):
        raise ValueError('Shared paths are forbidden')
    root = Path(raw)
    if not root.is_absolute() or '..' in root.parts:
        raise ValueError('Root must be absolute without traversal')
    for part in (root, *root.parents):
        if part.is_symlink() or getattr(part, 'is_junction', lambda: False)():
            raise ValueError('Linked roots are forbidden')
    root = root.resolve()
    if root == Path(root.anchor):
        raise ValueError('Filesystem root is forbidden')
    port = value['port']
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError('Port must be an integer between 1024 and 65535')
    return root, port


def prepare_root(root, *, initialize=False):
    marker = root / MARKER
    if initialize and not marker.exists():
        # Never adopt an existing data directory or silently import old files.
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if any(root.iterdir()):
            raise ValueError('Initialization requires an empty isolated root')
        with marker.open('x', encoding='utf-8') as stream:
            json.dump(IDENTITY, stream)
    if marker.is_symlink() or json.loads(marker.read_text(encoding='utf-8')) != IDENTITY:
        raise ValueError('Missing or invalid isolated-root identity')
    for name in ('data', 'files', 'state', 'local', 'unused'):
        path = root / name
        if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
            raise ValueError('Linked service directories are forbidden')
        path.mkdir(exist_ok=True, mode=0o700)


def configure_environment(root):
    if 'config' in sys.modules:
        raise RuntimeError('Service configuration must precede application imports')
    os.environ.update(
        KULONTOOL_CONTROLLED_ROLE='service',
        KULONTOOL_DATA_DIR=str(root / 'data'),
        KULONTOOL_BUSINESS_ROOT=str(root / 'files'),
        KULONTOOL_SHARED_ROOT=str(root / 'unused'),
        KULONTOOL_FUMAMX_CONFIG_FILE=str(root / 'data' / 'fumamx_public.json'),
        KULONTOOL_SERVICE_CREDENTIALS='linux-systemd-helper' if sys.platform == 'linux' else 'windows',
        LOCALAPPDATA=str(root / 'local'),
    )
