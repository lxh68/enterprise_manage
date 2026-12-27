"""Read-only environment check and committed-source snapshot. No installs/builds.

Run using the intended venv Python. Does not import application modules, execute
delivered binaries, access runtime JSON, or copy untracked workstation files.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import importlib.util
import io
import json
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import zipfile

SOURCE = 'KulonTool_Source_0.0.1'
ORIGINALS = {
    'KulonTool_Installer_v0.0.1.exe': 'fcdb3bde6a48b6033aae7e3ea1da0ae3c1f7ebb91476860b560bba8ed8d9b238',
    'KulonTool_v0.0.1_Portable.zip': '13a9762ee54cccfb48fa136aa4bc790ab47b0bf688ab90dbb231884983b43cf3',
}
RESOURCES = frozenset((
    'assets/icon_logo/bgc_logo.png', 'assets/icon_logo/Logo.ico', 'assets/icon_logo/Logo.png',
    'templates/CI & PL Template.docx', 'templates/PI Template.docx',
    'templates/Quote from Kulon(Simple).docx', 'templates/Quote from Kulon.docx',
    'themes/kulon.json', 'themes/purple.json', 'themes/orange.json', 'data/products_backen.json', 'data/model_index.json',
    'data/model_index_mornsun.json', 'data/model_index_ltech.json',
    'data/model_index_inventronics.json', 'data/ltech_pdf_mapping.json',
    'data/inventronics_pdf_mapping.json',
))
DEPLOYMENT_EXAMPLES = frozenset((
    'deployment/linux-isolated/server.example.json',
    'deployment/linux-isolated/nginx.example.conf',
    'deployment/linux-isolated/kulontool-isolated.service.example',
))
EMAIL_RESOURCES = frozenset(('service_resources/email/catalog.json', 'service_resources/email/signatures.json'))


def canonical(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def read_pins(text):
    pins = {}
    for line in text.splitlines():
        line = line.split('#', 1)[0].strip()
        if not line:
            continue
        match = re.fullmatch(r'([A-Za-z0-9][A-Za-z0-9_.-]*)==([A-Za-z0-9_.+!-]+)', line)
        if not match:
            raise ValueError('Only flat, exact name==version pins are accepted')
        name = canonical(match[1])
        if name in pins:
            raise ValueError('Duplicate distribution pin: ' + name)
        pins[name] = match[2]
    return pins


def inventory():
    modules = {name: importlib.util.find_spec(name) is not None
               for name in ('win32api', 'win32con', 'win32gui', 'pythoncom', 'pywintypes')}
    return dict(python=platform.python_version(), implementation=platform.python_implementation(),
                bits=struct.calcsize('P') * 8, platform=sys.platform,
                venv=sys.prefix != sys.base_prefix, modules=modules,
                packages={canonical(d.metadata['Name']): d.version
                          for d in importlib.metadata.distributions()})


def check_environment(pins, observed, python_minor='3.12', require_tray=True):
    problems = []
    if not observed['venv']:
        problems.append('An isolated virtual environment is required')
    if observed['platform'] != 'win32' or observed['bits'] != 64:
        problems.append('Windows x64 is required')
    if observed['implementation'] != 'CPython' or '.'.join(observed['python'].split('.')[:2]) != python_minor:
        problems.append('CPython ' + python_minor + ' is required')
    for name, version in pins.items():
        if observed['packages'].get(name) != version:
            problems.append(f'Distribution {name}: expected {version}, observed {observed["packages"].get(name, "missing")}')
    if require_tray:
        for name in ('win32api', 'win32con', 'win32gui', 'pythoncom', 'pywintypes'):
            if not observed['modules'].get(name):
                problems.append('Missing Win32 module: ' + name)
    return dict(status='BLOCKED' if problems else 'PASS', problems=problems,
                scope='Metadata and module discovery only; not native tray, pip check, license or release acceptance')


def allowed_source(name):
    path = PurePosixPath(name)
    if (not name or '\\' in name or ':' in name or '\x00' in name or path.is_absolute()
            or name != path.as_posix() or '..' in path.parts or any(part.startswith('.') for part in path.parts)):
        return False
    reserved = {'con', 'prn', 'aux', 'nul', *(f'com{n}' for n in range(1, 10)), *(f'lpt{n}' for n in range(1, 10))}
    if any(part.endswith((' ', '.')) or part.split('.')[0].casefold() in reserved for part in path.parts):
        return False
    if name in RESOURCES or name in DEPLOYMENT_EXAMPLES or name in EMAIL_RESOURCES:
        return True
    if name in {'assets/bulletin/kulon_order_share.png', 'assets/iconfont/LICENSE', 'assets/iconfont/iconfont.ttf'}:
        return True
    if name.startswith('modules/email/') and path.suffix in {'.js', '.mjs', '.css', '.html', '.LICENSE'}:
        return True
    if name.startswith('modules/private_development/web/') and path.suffix in {'.js', '.css', '.html', '.LICENSE'}:
        return True
    if name.startswith('modules/bulletin/web/') and path.suffix in {'.js', '.css', '.html', '.LICENSE'}:
        return True
    if name.startswith('modules/marketing/web/') and path.name != 'email-demo-handoff.js' and path.suffix in {'.js', '.css', '.html'}:
        return True
    if name.startswith(('modules/procurement/frontend/', 'modules/logistics/frontend/')) and 'node_modules' not in path.parts and path.suffix in {'.vue', '.ts', '.json', '.html', '.css', '.png'}:
        return True
    if name.startswith(('modules/procurement/web/dist/', 'modules/logistics/web/dist/')) and path.suffix in {'.js', '.css', '.html', '.svg', '.ttf'}:
        return True
    if name in ('tools/compile_marketing_ui.cjs', 'tests/marketing_native_api.test.cjs', 'tests/customer_information_card.test.cjs'):
        return True
    if name == 'tools/compile_bulletin_ui.cjs':
        return True
    if name == 'tools/vendor/vue.compiler.global.prod.js':
        return True
    if name in ('modules/private_development/web/vendor/manifest.json',
                'tools/compile_private_ui.cjs', 'tests/private_native_api.test.cjs'):
        return True
    if name in ('modules/marketing/reference/company.toml', 'modules/marketing/reference/templates.json',
                'tools/export_marketing_templates.mjs'):
        return True
    if name in {'tools/work_analytics_dashboard/index.html', 'tools/work_analytics_dashboard/dashboard.css',
                'tools/work_analytics_dashboard/dashboard.js'}:
        return True
    if name.startswith('tests/email-') and path.suffix == '.mjs':
        return True
    if name in ('modules/marketing/web/email-demo-handoff.js', 'tests/test_marketing_handoff.cjs'):
        return True
    if any(part.casefold() in {'data', 'files', 'assets', 'templates', 'themes', 'build', 'dist', 'release', 'venv', '__pycache__'} for part in path.parts):
        return False
    return path.suffix.lower() in {'.py', '.md', '.txt', '.spec'}


def extract_snapshot(archive_bytes, destination):
    """Validate every member before writing. No general tar extraction."""
    destination = Path(destination)
    planned = []; names = set()
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode='r:') as archive:
        for member in archive.getmembers():
            if member.isdir():
                continue
            prefix = SOURCE + '/'
            if not member.name.startswith(prefix) or not member.isfile():
                raise ValueError('Unexpected archive root or non-regular member')
            name = member.name[len(prefix):]
            if not allowed_source(name) or name.casefold() in names:
                raise ValueError('Source member denied: ' + name)
            names.add(name.casefold())
            planned.append((name, archive.extractfile(member).read()))
    missing = RESOURCES - {name for name, _ in planned}
    if missing:
        raise ValueError('Required public resources missing: ' + ', '.join(sorted(missing)))
    destination.mkdir(parents=True, exist_ok=False)
    manifest = []
    for name, data in planned:
        target = destination / name
        if not target.resolve().is_relative_to(destination.resolve()):
            raise ValueError('Snapshot path escaped destination')
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(data)
        manifest.append(dict(path=name, bytes=len(data), sha256=hashlib.sha256(data).hexdigest()))
    return manifest


def snapshot(repository, ref):
    repository = Path(repository).resolve()
    def git(*args):
        return subprocess.run(['git', '-C', str(repository), *args], check=True, capture_output=True).stdout
    commit = git('rev-parse', '--verify', ref + '^{commit}').decode().strip()
    # Explicit ref means only committed bytes are used; untracked/uncommitted
    # files are never staging inputs, even if they resemble application files.
    archive = git('archive', '--format=tar', commit, SOURCE)
    base = repository / 'docs/handover-audit/stage3-workspace/build-baseline'
    if not base.resolve().is_relative_to(repository):
        raise ValueError('Build workspace escaped repository')
    work = base / datetime.now(timezone.utc).strftime('snapshot-%Y%m%dT%H%M%S%fZ')
    work.mkdir(parents=True, exist_ok=False)
    files = extract_snapshot(archive, work / 'source')
    result = dict(commit=commit, source=SOURCE, files=files,
                  scope='Committed-source snapshot only; no build, installer or package executed')
    (work / 'source-manifest.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return dict(commit=commit, directory=str(work), files=len(files), scope=result['scope'])


def inspect_wheel(path, expected_hash):
    data = Path(path).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if not re.fullmatch(r'[0-9a-f]{64}', expected_hash) or digest != expected_hash:
        raise ValueError('Wheel SHA256 mismatch')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if archive.testzip() is not None:
            raise ValueError('Wheel CRC failed')
        names = archive.namelist()
        if any(PurePosixPath(n).is_absolute() or '..' in PurePosixPath(n).parts or '\\' in n or ':' in n for n in names):
            raise ValueError('Unsafe wheel member')
        metadata = [n for n in names if n.endswith('.dist-info/METADATA')]
        if len(metadata) != 1:
            raise ValueError('Ambiguous wheel metadata')
        from email.parser import BytesParser
        details = BytesParser().parsebytes(archive.read(metadata[0]))
        return dict(name=details.get('Name'), version=details.get('Version'), sha256=digest,
                    entries=len(names), declared_license=details.get('License-Expression') or details.get('License'),
                    license_files=[n for n in names if 'license' in n.lower()],
                    scope='ZIP/hash/metadata only. No imports, installation, vulnerability scan or native validation')


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def verify_originals(repository):
    result = {}
    for name, expected in ORIGINALS.items():
        if not (Path(repository) / name).is_file():
            # Ignored historical packages may have been removed independently.
            # Record absence; every remaining original still needs its pin.
            result[name] = None
            continue
        actual = file_hash(Path(repository) / name)
        if actual != expected:
            raise ValueError('Original delivery changed; stop: ' + name)
        result[name] = actual
    return result


def candidate_paths(repository, commit):
    repository = Path(repository).resolve()
    baseline = verify_originals(repository)
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('A full Git commit SHA is required')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    base = repository / 'docs/handover-audit/stage3-workspace/candidate-builds'
    if not base.resolve().is_relative_to(repository):
        raise ValueError('Candidate directory escaped repository')
    directory = base / (commit[:12] + '-' + stamp)
    return dict(directory=str(directory),
                installer=str(directory / f'KulonTool_Installer_candidate_{commit[:12]}.exe'),
                portable=str(directory / f'KulonTool_Portable_candidate_{commit[:12]}.zip'),
                originals=baseline, scope='Plan only; no output directory or package created')


def publish_candidate(repository, source, destination):
    """Copy only inside the isolated candidate area, never replace a file.

    Callers must not distribute anything until the complete build/static/VM
    checks succeed. A failed copy is retained as incomplete evidence, not a
    successful release. This helper never runs the artifact.
    """
    repository = Path(repository).resolve()
    source, destination = Path(source).resolve(), Path(destination).resolve()
    workspace = repository / 'docs/handover-audit/stage3-workspace'
    output_base = workspace / 'candidate-builds'
    if not workspace.resolve().is_relative_to(repository):
        raise ValueError('Workspace escaped repository')
    if not output_base.resolve().is_relative_to(workspace.resolve()):
        raise ValueError('Candidate output area escaped workspace')
    if not source.is_relative_to(workspace.resolve()) or not destination.is_relative_to(output_base.resolve()):
        raise ValueError('Artifacts must stay in the isolated candidate workspace')
    if not re.fullmatch(r'KulonTool_(?:Installer_candidate_[0-9a-f]{12}\.exe|Portable_candidate_[0-9a-f]{12}\.zip)', destination.name):
        raise ValueError('Candidate filename must differ from original delivery')
    verify_originals(repository)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open('rb') as original, destination.open('xb') as output:
        shutil.copyfileobj(original, output)
    if file_hash(source) != file_hash(destination):
        raise ValueError('Candidate copy hash mismatch; do not distribute')
    verify_originals(repository)
    return dict(path=str(destination), sha256=file_hash(destination), scope='Copied only; not executed or release accepted')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--inventory', action='store_true')
    modes.add_argument('--check', type=Path, metavar='PINS_FILE')
    modes.add_argument('--snapshot', action='store_true')
    modes.add_argument('--verify-wheel', type=Path)
    modes.add_argument('--check-originals', action='store_true')
    modes.add_argument('--plan-outputs', action='store_true')
    parser.add_argument('--python-minor', choices=('3.12', '3.13'), default='3.12')
    parser.add_argument('--ref', default='HEAD')
    parser.add_argument('--sha256')
    args = parser.parse_args()
    repository = Path(__file__).resolve().parents[2]
    if args.inventory:
        result = inventory()
    elif args.check:
        result = check_environment(read_pins(args.check.read_text(encoding='utf-8')), inventory(), args.python_minor)
    elif args.snapshot:
        result = snapshot(repository, args.ref)
    elif args.check_originals:
        result = dict(status='PASS', originals=verify_originals(repository))
    elif args.plan_outputs:
        commit = subprocess.run(['git', '-C', str(repository), 'rev-parse', '--verify', args.ref + '^{commit}'], check=True, capture_output=True, text=True).stdout.strip()
        result = candidate_paths(repository, commit)
    else:
        if not args.sha256:
            parser.error('--verify-wheel requires --sha256')
        result = inspect_wheel(args.verify_wheel, args.sha256)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result.get('status') == 'BLOCKED' else 0


if __name__ == '__main__':
    raise SystemExit(main())
