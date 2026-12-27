"""Company-managed HTTPS connection settings; no default production endpoint."""
import hashlib
import json
import ntpath
import os
from pathlib import Path
import ssl
import sys
from urllib.parse import urlsplit, urlunsplit


def service_url(value):
    if (not isinstance(value, str) or not value or any(c.isspace() or ord(c) < 32 for c in value)
            or any(c in value for c in ('\\', '?', '#', '%'))):
        raise ValueError('Invalid HTTPS service URL')
    parts = urlsplit(value)
    if (parts.scheme != 'https' or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.path not in ('', '/')):
        raise ValueError('Service requires a fixed HTTPS origin')
    port = parts.port
    if port is not None and not 1 <= port <= 65535:
        raise ValueError('Invalid HTTPS port')
    host = parts.hostname.encode('idna').decode('ascii').lower()
    host = '[' + host + ']' if ':' in host else host
    return urlunsplit(('https', host + (':' + str(port) if port not in (None, 443) else ''), '', '', ''))


def scope(url):
    return hashlib.sha256(url.encode('utf-8')).hexdigest()[:16]


def local_path(value):
    value = os.fspath(value)
    if ntpath.splitdrive(value)[0].upper() == 'T:' or value.startswith(('\\\\', '//')):
        raise ValueError('Connection settings must be local')
    path = Path(value).resolve()
    if path.drive.upper() == 'T:' or str(path).startswith(('\\\\', '//')):
        raise ValueError('Connection settings must resolve locally')
    return path


def configure_client(filename):
    if 'config' in sys.modules or 'controlled.client' in sys.modules:
        raise RuntimeError('Connection settings must precede application imports')
    filename = local_path(filename)
    if filename.stat().st_size > 65536:
        raise ValueError('Connection settings too large')
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate connection setting')
            result[key] = value
        return result
    settings = json.loads(filename.read_text(encoding='utf-8'), object_pairs_hook=pairs)
    if (not isinstance(settings, dict) or 'service_url' not in settings
            or set(settings) - {'service_url', 'ca_bundle'}):
        raise ValueError('Expected service_url and optional ca_bundle only')
    url = service_url(settings['service_url'])
    ca = settings.get('ca_bundle', '')
    if not isinstance(ca, str):
        raise ValueError('CA must be a certificate-file path')
    if ca:
        candidate = local_path(ca) if Path(ca).is_absolute() else local_path(filename.parent / ca)
        if not candidate.is_file():
            raise ValueError('CA bundle unavailable')
        # Validate PEM syntax before UI imports; never install it system-wide.
        ssl.create_default_context(cafile=str(candidate))
        ca = str(candidate)
    local = local_path(os.environ.get('LOCALAPPDATA') or Path.home())
    private = local / 'KulonToolServerClient' / scope(url)
    os.environ.update(KULONTOOL_CONTROLLED_ROLE='client', KULONTOOL_CLIENT_EDITION='server',
                      LOCALAPPDATA=str(local),
                      KULONTOOL_SERVICE_URL=url, KULONTOOL_SERVICE_CA_BUNDLE=ca,
                      KULONTOOL_DATA_DIR=str(private / 'ClientLocks'),
                      KULONTOOL_BUSINESS_ROOT=str(private / 'Files'),
                      KULONTOOL_SHARED_ROOT=str(private / 'Unused'),
                      KULONTOOL_FUMAMX_CONFIG_FILE=str(private / 'unused_fumamx.json'))
    return url
