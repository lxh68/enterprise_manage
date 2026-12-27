"""Discover only manifests shipped inside the application. No server-controlled import paths."""
import json
import keyword
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1] / 'modules' / 'extensions'


def manifests(root=None):
    root = ROOT if root is None else Path(root)
    result = {}
    if not root.exists():
        return result
    for path in sorted(root.rglob('manifest.json')):
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError('Extension manifest must remain inside the installed module root')
        row = json.loads(path.read_text(encoding='utf-8'))
        fields = {'schema_version', 'api_version', 'id', 'title', 'version', 'min_client_version',
                  'permission', 'implemented', 'template_version'}
        if not isinstance(row, dict) or set(row) != fields:
            raise ValueError('Invalid extension manifest fields')
        mid = row['id']
        if (not isinstance(mid, str) or len(mid) > 100 or not re.fullmatch(
                r'[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*){1,3}', mid)
                or any(keyword.iskeyword(p) for p in mid.split('.'))
                or path.parent.relative_to(root).parts != tuple(mid.split('.')) or mid in result):
            raise ValueError('Extension identity and installed path disagree')
        if (type(row['schema_version']) is not int or row['schema_version'] != 1
                or type(row['api_version']) is not int or row['api_version'] != 1
                or type(row['implemented']) is not bool or type(row['template_version']) is not int
                or not isinstance(row['title'], str) or not row['title'].strip() or len(row['title']) > 64
                or not isinstance(row['permission'], str) or len(row['permission']) > 100):
            raise ValueError('Unsupported extension contract')
        for key in ('version', 'min_client_version'):
            if not isinstance(row[key], str) or not re.fullmatch(r'\d{1,4}\.\d{1,4}\.\d{1,4}', row[key]):
                raise ValueError('Invalid extension version')
        result[mid] = row
    return result
