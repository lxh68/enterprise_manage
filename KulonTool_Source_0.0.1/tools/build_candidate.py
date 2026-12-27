"""Build committed source with the approved venv; never launch output EXEs."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

spec = importlib.util.spec_from_file_location('kulon_build_baseline', Path(__file__).with_name('build_baseline.py'))
baseline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(baseline)


def validate_portable(portable, source):
    forbidden = {'users.json', 'users.json.state', 'operators.json', 'fumamx_api.json', 'clients.json', 'order.json', 'quotations.json', 'user_settings.json'}
    with zipfile.ZipFile(portable) as archive:
        if archive.testzip():
            raise ValueError('Portable ZIP CRC failed')
        names = archive.namelist()
        if any(Path(name).name.lower() in forbidden for name in names):
            raise ValueError('Runtime business/configuration data found in output')
        for name in baseline.RESOURCES:
            if archive.read('_internal/' + name) != (source / name).read_bytes():
                raise ValueError('Bundled public resource mismatch: ' + name)
        required = ('win32api.pyd', 'win32gui.pyd', 'pythoncom312.dll', 'pywintypes312.dll', 'python312.dll')
        for filename in required:
            if not any(Path(name).name.casefold() == filename for name in names):
                raise ValueError('Missing native dependency in package: ' + filename)
        return dict(files=len(names), public_resources_verified=len(baseline.RESOURCES), native_files_verified=list(required), crc=True, business_data_absent=True)


def validate_archives(executable, installer, portable, *, controlled=False):
    from PyInstaller.archive.readers import CArchiveReader
    from pefile import PE, DIRECTORY_ENTRY
    app = CArchiveReader(str(executable))
    pyz = app.open_embedded_archive('PYZ.pyz')
    ssl_check = validate_ssl_runtime(executable)
    required = ('utils.customer_cache', 'utils.json_storage', 'utils.system_tray', 'core.document_access', 'win32con')
    if controlled:
        required += ('controlled.authority', 'controlled.client', 'controlled.http_server',
                     'controlled.fumamx_service', 'controlled.service_credentials', 'controlled.password_gate')
    if not all(name in pyz.toc for name in required):
        raise ValueError('Repaired modules / win32con missing in embedded PYZ')
    container = CArchiveReader(str(installer))
    payload_name = 'KulonTool_Controlled_Test_Portable.zip' if controlled else 'KulonTool_v0.0.1_Portable.zip'
    if container.extract(payload_name) != portable.read_bytes():
        raise ValueError('Installer payload does not equal the candidate ZIP')
    pe = PE(str(installer), fast_load=True)
    try:
        machine = pe.FILE_HEADER.Machine
        signed_bytes = pe.OPTIONAL_HEADER.DATA_DIRECTORY[DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_SECURITY']].Size
    finally:
        pe.close()
    if machine != 0x8664:
        raise ValueError('Installer is not x64')
    return dict(embedded_zip_identical=True, modules_verified=list(required), installer_machine=machine, security_directory_bytes=signed_bytes, ssl=ssl_check, executed=False)


def validate_ssl_runtime(executable):
    """Exercise bundled SSL bytecode and its resources without launching EXEs."""
    import ssl
    import types
    from PyInstaller.archive.readers import CArchiveReader
    bundle = Path(executable).parent / '_internal'
    policy = Path(ssl.__file__).with_name('codex-rejected-cas.pem')
    if policy.is_file() and (bundle / policy.name).read_bytes() != policy.read_bytes():
        raise ValueError('Bundled SSL policy differs from approved runtime')
    pyz = CArchiveReader(str(executable)).open_embedded_archive('PYZ.pyz')
    module = types.ModuleType('ssl')
    module.__file__ = str(bundle / 'ssl.py')
    namespace = module.__dict__
    sys.modules['ssl'] = module
    try:
        exec(pyz.extract('ssl'), namespace)
    finally:
        sys.modules['ssl'] = ssl
    context = namespace['SSLContext'](namespace['PROTOCOL_TLS_CLIENT'])
    if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError('Bundled SSL peer verification is disabled')
    return dict(context_created=True, check_hostname=True, certificate_required=True,
                companion_policy_sha256=hashlib.sha256(policy.read_bytes()).hexdigest() if policy.is_file() else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', action='store_true')
    parser.add_argument('--ref', default='HEAD')
    parser.add_argument('--controlled', action='store_true', help='Build isolated controlled-data test edition')
    args = parser.parse_args()
    repository = Path(__file__).resolve().parents[2]
    if not args.build:
        print('Plan only. Pass --build using the approved candidate venv. Original delivery is read-only; output EXEs are never run.')
        return 0
    candidate_base = repository / 'docs/handover-audit/stage3-workspace/build-baseline'
    if not Path(sys.executable).resolve().is_relative_to(candidate_base.resolve()) or not Path(sys.prefix).name.startswith('candidate-env-'):
        raise ValueError('Only the explicitly approved isolated candidate venv may build')
    original_hashes = baseline.verify_originals(repository)
    snapshot = baseline.snapshot(repository, args.ref)
    work = Path(snapshot['directory']); source = work / 'source'
    pins = baseline.read_pins((source / 'packaging/requirements-win-py312-candidate.txt').read_text(encoding='utf-8'))
    inventory = baseline.inventory()
    gate = baseline.check_environment(pins, inventory)
    if gate['status'] != 'PASS':
        raise ValueError('Candidate environment gate failed: ' + str(gate['problems']))
    env = os.environ.copy()
    for key in ('PYTHONHOME', 'KULON_STAGE2_GUARD'):
        env.pop(key, None)
    env['PYTHONPATH'] = ''; env['PYTHONDONTWRITEBYTECODE'] = '1'
    for key, child in dict(KULONTOOL_DATA_DIR='Data', KULONTOOL_BUSINESS_ROOT='Files',
                           KULONTOOL_SHARED_ROOT='Shared', LOCALAPPDATA='Local', APPDATA='Roaming',
                           TEMP='Temp', TMP='Temp', PYINSTALLER_CONFIG_DIR='Cache').items():
        directory = work / child; directory.mkdir(exist_ok=True)
        env[key] = str(directory)
    env['KULONTOOL_FUMAMX_CONFIG_FILE'] = str(work / 'Data/fumamx_api.json')
    env['KULONTOOL_TEMPLATES_DIR'] = str(source / 'templates')
    (work / 'environment.json').write_text(json.dumps(inventory, indent=2), encoding='utf-8')
    def build(specfile, logname):
        with (work / logname).open('x', encoding='utf-8') as log:
            subprocess.run([sys.executable, '-B', '-m', 'PyInstaller', '--noconfirm', specfile], cwd=source, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
    try:
        build('KulonTool_Controlled.spec' if args.controlled else 'KulonTool.spec', 'portable-build.log')
        portable = source / ('release/controlled/KulonTool_Controlled_Test_Portable.zip' if args.controlled else 'release/0.0.1/KulonTool_v0.0.1_Portable.zip')
        portable.parent.mkdir(parents=True, exist_ok=True)
        dist = source / 'dist/KulonTool'
        if args.controlled:
            (dist / 'TESTING.md').write_bytes((source / 'CONTROLLED_TEST_GUIDE.md').read_bytes())
            for name, argument in (('1-Start-Test-Service.cmd', ' --test-service'), ('2-Start-Test-Client.cmd', '')):
                (dist / name).write_text('@echo off\r\nstart "" "%~dp0KulonTool.exe"' + argument + '\r\n', encoding='ascii')
        with zipfile.ZipFile(portable, 'x', zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(dist.rglob('*')):
                if path.is_file():
                    archive.write(path, path.relative_to(dist).as_posix())
        portable_check = validate_portable(portable, source)
        build('KulonTool_Controlled_Installer.spec' if args.controlled else 'KulonTool_Installer_v0.0.1.spec', 'installer-build.log')
        installer = source / ('dist/KulonTool_Controlled_Installer.exe' if args.controlled else 'dist/KulonTool_Installer_v0.0.1.exe')
        archive_check = validate_archives(dist / 'KulonTool.exe', installer, portable, controlled=args.controlled)
        manifest = json.loads((work / 'source-manifest.json').read_text(encoding='utf-8'))
        for row in manifest['files']:
            if baseline.file_hash(source / row['path']) != row['sha256']:
                raise ValueError('Committed source changed during build')
        plan = baseline.candidate_paths(repository, snapshot['commit'])
        outputs = [baseline.publish_candidate(repository, portable, plan['portable']),
                   baseline.publish_candidate(repository, installer, plan['installer'])]
        result = dict(commit=snapshot['commit'], work=str(work), outputs=outputs, portable=portable_check,
                      installer=archive_check, originals=original_hashes, original_hashes_unchanged=baseline.verify_originals(repository) == original_hashes,
                      source_manifest_unchanged=True, controlled=args.controlled,
                      scope=('Controlled local-only functional test edition, 0.0.2-controlled-test2. No EXE launched; not production acceptance.' if args.controlled else
                             'Experimental candidate only. No EXE launched. Internal version remains 0.0.1; not production release acceptance.'))
        (Path(plan['directory']) / 'build-manifest.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        (work / 'build-result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(result, indent=2))
        return 0
    finally:
        baseline.verify_originals(repository)


if __name__ == '__main__':
    raise SystemExit(main())
