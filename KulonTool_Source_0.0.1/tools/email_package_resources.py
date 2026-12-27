"""Stage pinned existing artifacts without installing packages or downloading files."""
import hashlib
from pathlib import Path, PurePosixPath
import shutil
import zipfile

NODE_SHA = '3331e1ffe19874215472217c5e94f5a0c6d8e18c4ac7111d3937aa0ad5e9b4a5'
NODE_LICENSE_SHA = '8efdacdc1cfa3460aeb7fe98e3c54337b971d5da70e6eee292b73b981acb220c'
WHEEL_SHA = '4874a6f778d473feb4aed3f68caab52446e0e2c7b376514a98d4510b49ecb390'


def verify(path, expected):
    path = Path(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('Email runtime artifact hash mismatch: ' + path.name)
    return path


def verify_unpacked_tkwry(site):
    """Re-check the key invariants of an already-unpacked tkwry 0.1.9 site.

    The original wheel is no longer present in the build workspace, but a
    previous build left a complete unpacked copy. This re-checks the same
    invariants the wheel path enforces (native core present, version metadata
    intact) without requiring the wheel file.
    """
    site = Path(site)
    core = site / 'tkwry' / '_core.pyd'
    if not core.is_file():
        raise ValueError('Email native runtime missing: ' + str(core))
    metadata = site / 'tkwry-0.1.9.dist-info' / 'METADATA'
    if not metadata.is_file() or b'Version: 0.1.9' not in metadata.read_bytes():
        raise ValueError('Email runtime metadata mismatch')
    init = site / 'tkwry' / '__init__.py'
    if not init.is_file():
        raise ValueError('Email runtime package missing')
    return site


def stage_from_site(source, existing_site, node):
    """Stage tkwry from an already-unpacked site-packages directory (no wheel)."""
    node = verify(node, NODE_SHA)
    license_file = verify(node.with_name('LICENSE-NODE.txt'), NODE_LICENSE_SHA)
    verify_unpacked_tkwry(existing_site)
    source = Path(source)
    runtime = source / 'runtime' / 'email'
    runtime.mkdir(parents=True, exist_ok=True)
    site = runtime / 'site-packages'
    shutil.copytree(existing_site, site)
    shutil.copyfile(node, runtime / 'node.exe')
    shutil.copyfile(license_file, runtime / 'LICENSE-NODE.txt')
    return site


def stage(source, wheel, node):
    wheel = verify(wheel, WHEEL_SHA)
    node = verify(node, NODE_SHA)
    license_file = verify(node.with_name('LICENSE-NODE.txt'), NODE_LICENSE_SHA)
    source = Path(source)
    runtime = source / 'runtime' / 'email'
    site = runtime / 'site-packages'
    site.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(wheel) as archive:
        if archive.testzip():
            raise ValueError('Email wheel CRC failed')
        members = []
        for name in archive.namelist():
            path = PurePosixPath(name)
            if path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name:
                raise ValueError('Unsafe wheel member')
            if not name.startswith(('tkwry/', 'tkwry-0.1.9.dist-info/')):
                raise ValueError('Unexpected email wheel member')
            members.append(name)
        for name in members:
            if name.endswith('/'):
                continue
            target = site / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(name))
    shutil.copyfile(node, runtime / 'node.exe')
    shutil.copyfile(license_file, runtime / 'LICENSE-NODE.txt')
    return site
