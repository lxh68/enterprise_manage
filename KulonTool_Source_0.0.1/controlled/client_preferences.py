"""Explicit, allowlisted personal preference copy; never copies login or business data."""
import json
import os
from pathlib import Path
import tempfile
from controlled.client_settings import local_path, scope, service_url


def select_preferences(value):
    if not isinstance(value, dict):
        raise ValueError('Preferences must be an object')
    selected = {}
    if 'output_dir' in value:
        if not isinstance(value['output_dir'], str) or len(value['output_dir']) > 4096:
            raise ValueError('Invalid output preference')
        selected['output_dir'] = value['output_dir']
    if 'close_behavior' in value:
        if value['close_behavior'] not in ('exit', 'tray'):
            raise ValueError('Invalid close preference')
        selected['close_behavior'] = value['close_behavior']
    if 'invoice_settings' in value:
        prefix = value['invoice_settings'].get('invoice_prefix') if isinstance(value['invoice_settings'], dict) else None
        if not isinstance(prefix, str) or len(prefix) > 128:
            raise ValueError('Invalid invoice prefix')
        selected['invoice_settings'] = {'invoice_prefix': prefix}
    if 'theme_settings' in value:
        theme = value['theme_settings']
        if (not isinstance(theme, dict) or theme.get('appearance_mode') not in ('dark', 'light', 'system')
                or theme.get('color_theme') not in ('kulon', 'blue', 'dark-blue', 'green', 'purple', 'orange')):
            raise ValueError('Invalid theme preference')
        selected['theme_settings'] = {k: theme[k] for k in ('appearance_mode', 'color_theme')}
    for name in ('hidden_tabs', 'tab_order'):
        if name in value:
            rows = value[name]
            if not isinstance(rows, list) or len(rows) > 64 or any(not isinstance(s, str) or len(s) > 128 for s in rows):
                raise ValueError('Invalid tab preference')
            selected[name] = rows
    return selected


def import_preferences(filename):
    if os.environ.get('KULONTOOL_CLIENT_EDITION') != 'server' or os.environ.get('KULONTOOL_CONTROLLED_ROLE') != 'client':
        raise RuntimeError('Configure the server client before preference import')
    source = local_path(filename)
    if source.name != 'user_settings.json' or not source.is_file() or source.stat().st_size > 65536:
        raise ValueError('Select a local user_settings.json only')
    value = json.loads(source.read_text(encoding='utf-8'))
    selected = select_preferences(value)
    if not selected:
        raise ValueError('No supported personal preferences')
    root = local_path(os.environ['LOCALAPPDATA']) / 'KulonToolServerClient' / scope(service_url(os.environ['KULONTOOL_SERVICE_URL']))
    target = root / 'user_settings.json'
    if target.exists():
        raise FileExistsError('Existing candidate preferences must not be overwritten')
    root.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.preferences-', dir=root)
    temporary = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(selected, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        # Publish exclusively; do not replace a concurrently created target.
        os.link(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return {'imported': sorted(selected), 'ignored': sorted(set(value) - set(selected))}
