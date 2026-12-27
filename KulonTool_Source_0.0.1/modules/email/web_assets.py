"""Explicit public editor assets; never serve a source directory recursively."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CORE = ('compiler.js', 'schema.js', 'templates.js', 'salespeople.js', 'email-compat.js',
        'compatible-signature.js', 'medical-template.js', 'adaptor-template.js', 'charger-template.js',
        'din-rail-template.js', 'display-template.js', 'enclosed-template.js', 'grow-light-template.js',
        'indoor-led-template.js', 'inverter-template.js', 'knx-template.js', 'outdoor-led-template.js',
        'pcb-template.js', 'rainproof-template.js', 'security-power-template.js', 'signage-template.js')


def static_files():
    paths = {f'/email/vendor/core/{name}': ROOT / 'vendor' / 'core' / name for name in CORE}
    paths['/email/compiler-adapter.js'] = ROOT / 'compiler-adapter.js'
    paths.update({f'/email/web/{name}': ROOT / 'web' / name for name in
                  ('editor.js', 'bridge.js', 'preview-viewport.js', 'editor.css', 'host.css', 'vendor/html-to-image.js')})
    paths['/email/web/'] = ROOT / 'web' / 'index.html'
    return paths
