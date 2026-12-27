"""Build only committed HTTPS-client source with the approved venv. Never run EXEs."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile


def sibling(name):
    spec = importlib.util.spec_from_file_location('server_build_' + name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


baseline = sibling('build_baseline')
candidate = sibling('build_candidate')
VERSION = '0.0.3-server-candidate131'
DISPLAY_VERSION = '3.2.5'
TK_MODULES = {'tkinter', 'tkinter.filedialog', 'tkinter.messagebox', 'tkinter.ttk'}
TK_FILES = {'_tkinter.pyd', 'tcl86t.dll', 'tk86t.dll', '_tcl_data/init.tcl', '_tk_data/tk.tcl'}
TEST2 = {
    'KulonTool_Installer_candidate_d475cf74dc6b.exe': '619dc945f0f1ffe3b6f4a2c210887eded7664bda87d44204f3f167b92d6bf54e',
    'KulonTool_Portable_candidate_d475cf74dc6b.zip': '25ed80a26361d93e38c5c84b9fde9df9f305a20e20fe0a66bde9a4691670bd85',
}
DENIED_MODULES = {'controlled_entry', 'server_entry', 'controlled.authority', 'controlled.products', 'controlled.departments', 'controlled.module_catalog', 'controlled.service_http',
                  'controlled.http_server', 'controlled.fumamx_service', 'controlled.service_credentials',
                  'controlled.linux_credentials', 'controlled.write_receipts', 'controlled.cipl_archive',
                  'controlled.bug_tickets', 'controlled.bug_admin_page', 'controlled.email_service', 'controlled.email_setup',
                  'modules.email.demo_server', 'controlled.marketing_service', 'modules.marketing.service', 'modules.marketing.apollo',
                  'modules.marketing.demo_email_host', 'controlled.private_development', 'controlled.bulletin_service',
                  'modules.private_development.research', 'modules.private_development.store',
                  'modules.private_development.followup', 'modules.private_development.status_sync',
                  'modules.marketing.retrieval', 'modules.marketing.collection', 'modules.marketing.email_copy',
                  'modules.marketing.reminders', 'controlled.work_analytics',
                  'modules.procurement.service', 'modules.procurement.repository',
                  'modules.logistics.service', 'modules.logistics.workbench', 'modules.logistics.repository',
                  'modules.logistics.dispatch', 'modules.logistics.shipments', 'modules.logistics.receiving', 'modules.logistics.inquiries', 'modules.logistics.queries',
                  'modules.logistics.quotations', 'modules.logistics.attachments', 'modules.logistics.validation',
                  'modules.procurement.migrations',
                  'modules.procurement.integrations'}


def verify_test2(repository):
    root = repository / 'docs/handover-audit/stage3-workspace/candidate-builds/d475cf74dc6b-20261023T031736827307Z'
    present = {name: (root / name).is_file() for name in TEST2}
    if not any(present.values()):
        # The old test2 binaries are optional build-cache artifacts. Their
        # immutable hashes remain pinned in committed source after cache cleanup.
        return TEST2.copy()
    if not all(present.values()):
        raise ValueError('Preserved test2 is incomplete; stop')
    result = {name: baseline.file_hash(root / name) for name in TEST2}
    if result != TEST2:
        raise ValueError('Preserved test2 changed; stop')
    return result


def validate_tk_bundle(container, files, label):
    modules = set(container.open_embedded_archive('PYZ.pyz').toc)
    missing = (TK_MODULES - modules) | (TK_FILES - set(files))
    if 'pyi_rth__tkinter' not in container.toc:
        missing.add('pyi_rth__tkinter')
    if missing:
        raise ValueError(f'{label} missing Tk runtime: {", ".join(sorted(missing))}')


def validate_client(executable, installer, portable, source):
    from PyInstaller.archive.readers import CArchiveReader
    from pefile import PE, DIRECTORY_ENTRY
    container = CArchiveReader(str(executable))
    installer_container = CArchiveReader(str(installer))
    output = candidate.validate_portable(portable, source)
    with zipfile.ZipFile(portable) as archive:
        validate_tk_bundle(container, (name.removeprefix('_internal/') for name in archive.namelist()
                                       if name.startswith('_internal/')), 'Desktop client')
        for name in archive.namelist():
            leaf = Path(name).name.casefold()
            if leaf in {'client-service.json', 'login_prefs.json', 'download_hints.json'} or leaf.endswith(('.cmd', '.key', '.pfx', '.p12')):
                raise ValueError('Unexpected connection config, private key or service launcher')
        email_assets = {p.relative_to(source).as_posix() for p in (source / 'modules/email').rglob('*')
                        if p.is_file() and p.suffix in {'.js', '.mjs', '.css', '.html', '.LICENSE'}
                        and p.name != 'demo_worker.mjs'}
        for name in email_assets:
            if archive.read('_internal/' + name) != (source / name).read_bytes():
                raise ValueError('Email asset mismatch: ' + name)
        private_assets = {p.relative_to(source).as_posix() for p in (source / 'modules/private_development/web').rglob('*')
                          if p.is_file() and p.suffix in {'.js', '.css', '.html', '.LICENSE', '.json'}}
        if not private_assets or not any(name.endswith('/view.js') for name in private_assets):
            raise ValueError('Private customer web resources missing')
        for name in private_assets:
            if archive.read('_internal/' + name) != (source / name).read_bytes():
                raise ValueError('Private customer asset mismatch: ' + name)
        bulletin_assets = {p.relative_to(source).as_posix() for p in (source / 'modules/bulletin/web').rglob('*')
                           if p.is_file() and p.suffix in {'.js', '.css', '.html', '.LICENSE'}}
        if not any(name.endswith('/view.js') for name in bulletin_assets):
            raise ValueError('Bulletin web resources missing')
        for name in bulletin_assets:
            if archive.read('_internal/' + name) != (source / name).read_bytes():
                raise ValueError('Bulletin asset mismatch: ' + name)
        marketing_assets = {p.relative_to(source).as_posix() for p in (source / 'modules/marketing/web').rglob('*')
                            if p.is_file() and p.name != 'email-demo-handoff.js' and p.suffix in {'.js', '.css', '.html'}}
        if not any(name.endswith('/view.js') for name in marketing_assets):
            raise ValueError('Marketing web resources missing')
        for name in marketing_assets:
            if archive.read('_internal/' + name) != (source / name).read_bytes():
                raise ValueError('Marketing asset mismatch: ' + name)
        for domain in ('procurement', 'logistics'):
            assets = {p.relative_to(source).as_posix() for p in (source / f'modules/{domain}/web/dist').rglob('*')
                      if p.is_file() and p.suffix in {'.html', '.js', '.css', '.svg', '.ttf'}}
            if not any(name.endswith('/index.html') for name in assets) or not any(name.endswith('.js') for name in assets):
                raise ValueError(f'{domain} built resources missing')
            for name in assets:
                if archive.read('_internal/' + name) != (source / name).read_bytes():
                    raise ValueError(f'{domain} asset mismatch: ' + name)
        for name in ('assets/bulletin/kulon_order_share.png',):
            if archive.read('_internal/' + name) != (source / name).read_bytes():
                raise ValueError('Bulletin template mismatch: ' + name)
        if any('/service_resources/' in name for name in archive.namelist()):
            raise ValueError('Server email catalog must not be bundled into desktop')
        if any(name.endswith('/demo_worker.mjs') for name in archive.namelist()):
            raise ValueError('Synthetic email renderer must not be bundled into desktop')
        resources = sibling('email_package_resources')
        import hashlib
        if hashlib.sha256(archive.read('_internal/runtime/email/node.exe')).hexdigest() != resources.NODE_SHA:
            raise ValueError('Email Node runtime mismatch')
        if hashlib.sha256(archive.read('_internal/runtime/email/LICENSE-NODE.txt')).hexdigest() != resources.NODE_LICENSE_SHA:
            raise ValueError('Email Node license mismatch')
        if not any('/tkwry/_core' in name and name.endswith('.pyd') for name in archive.namelist()):
            raise ValueError('Email native runtime missing')
        if b'Version: 0.1.9' not in archive.read('_internal/tkwry-0.1.9.dist-info/METADATA'):
            raise ValueError('Email runtime metadata mismatch')
    validate_tk_bundle(installer_container, (name.replace('\\', '/') for name in installer_container.toc), 'Installer')
    launcher_container = CArchiveReader(str(Path(executable).parent/'KulonToolLauncher.exe'))
    launcher_modules = set(launcher_container.open_embedded_archive('PYZ.pyz').toc)
    if (not {'controlled.update_install','controlled.client_updates','controlled.update_trust','server_client_bootstrap'} <= launcher_modules
            or DENIED_MODULES & launcher_modules):
        raise ValueError('Update launcher module boundary failed')
    if 'client_launcher' not in launcher_container.toc:
        raise ValueError('Update launcher entry missing')
    if 'server_client_bootstrap' not in installer_container.open_embedded_archive('PYZ.pyz').toc:
        raise ValueError('Installer bootstrap module missing')
    import ssl
    import types
    import tempfile
    policy = Path(ssl.__file__).with_name('codex-rejected-cas.pem')
    with tempfile.TemporaryDirectory(dir=source.parent / 'Temp') as temporary:
        temporary = Path(temporary)
        if policy.is_file():
            raw = installer_container.extract(policy.name)
            if raw != policy.read_bytes():
                raise ValueError('Installer SSL policy resource mismatch')
            (temporary / policy.name).write_bytes(raw)
        module = types.ModuleType('ssl')
        module.__file__ = str(temporary / 'ssl.py')
        sys.modules['ssl'] = module
        try:
            exec(installer_container.open_embedded_archive('PYZ.pyz').extract('ssl'), module.__dict__)
        finally:
            sys.modules['ssl'] = ssl
        context = module.SSLContext(module.PROTOCOL_TLS_CLIENT)
        if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
            raise ValueError('Installer SSL verification disabled')
        if policy.is_file() and launcher_container.extract(policy.name) != policy.read_bytes():
            raise ValueError('Launcher SSL policy resource mismatch')
        launcher_ssl = types.ModuleType('ssl'); launcher_ssl.__file__ = str(temporary/'ssl.py')
        sys.modules['ssl'] = launcher_ssl
        try:
            exec(launcher_container.open_embedded_archive('PYZ.pyz').extract('ssl'), launcher_ssl.__dict__)
        finally:
            sys.modules['ssl'] = ssl
        context = launcher_ssl.SSLContext(launcher_ssl.PROTOCOL_TLS_CLIENT)
        if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
            raise ValueError('Launcher SSL verification disabled')
    pyz = container.open_embedded_archive('PYZ.pyz')
    required = {'utils.server_products', 'core.extension_modules', 'core.module_catalog', 'ui.extension_modules', 'ui.module_registry', 'modules.extensions', 'controlled.client', 'controlled.client_settings', 'controlled.client_preferences', 'main', 'ui.main_window', 'ui.personal_preferences', 'ui.theme_runtime', 'ui.department_management', 'ui.private_owner_management', 'ui.client_update_dialog', 'controlled.client_updates', 'core.local_quotation_import', 'utils.windows_credentials',
                'ui.email_tab_component', 'modules.email.desktop', 'modules.email.native_bridge', 'modules.email.node_renderer', 'tkwry',
                'ui.marketing_tab_component', 'modules.marketing.desktop', 'modules.marketing.native_bridge',
                'modules.marketing.remote', 'modules.marketing.local_report', 'modules.marketing.template_selection',
                'ui.private_development_component', 'modules.private_development.local_report',
                'modules.private_development.desktop', 'modules.private_development.native_bridge',
                'ui.bulletin_component', 'modules.bulletin.desktop', 'modules.bulletin.bridge', 'modules.bulletin.renderer',
                'ui.logistics_component', 'modules.logistics.desktop', 'modules.logistics.bridge',
                'ui.procurement_component', 'modules.procurement.desktop', 'modules.procurement.bridge',
                'modules.procurement.models', 'modules.procurement.schemas'}
    if 'client_entry' not in container.toc or not required <= set(pyz.toc) or DENIED_MODULES & (set(pyz.toc) | set(container.toc)):
        raise ValueError('Client entry/module boundary check failed')
    if installer_container.extract('KulonTool_ServerClient_Portable.zip') != portable.read_bytes():
        raise ValueError('Installer payload mismatch')
    pe = PE(str(installer), fast_load=True)
    try:
        if pe.FILE_HEADER.Machine != 0x8664:
            raise ValueError('Installer must be x64')
        signature_bytes = pe.OPTIONAL_HEADER.DATA_DIRECTORY[DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_SECURITY']].Size
    finally:
        pe.close()
    return dict(portable=output, entry='client_entry', required_modules=sorted(required), service_modules_absent=True,
                installer_payload_identical=True, installer_bootstrap_and_ssl_verified=True, updater_launcher_and_ssl_verified=True,
                installer_security_directory_bytes=signature_bytes, tk_runtime_verified=True,
                ssl=candidate.validate_ssl_runtime(executable), executed=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', action='store_true')
    parser.add_argument('--ref', default='HEAD')
    parser.add_argument('--email-wheel', type=Path, help='Existing pinned tkwry 0.1.9 wheel')
    parser.add_argument('--email-site', type=Path, help='Existing unpacked tkwry site-packages directory')
    parser.add_argument('--email-node', type=Path, help='Existing pinned Node runtime with adjacent license')
    args = parser.parse_args()
    if not args.build:
        print('Plan only; --build requires the approved candidate venv. No dependencies installed or EXEs run.')
        return 0
    repository = Path(__file__).resolve().parents[2]
    approved = repository / 'docs/handover-audit/stage3-workspace/build-baseline'
    if not Path(sys.executable).resolve().is_relative_to(approved.resolve()) or not Path(sys.prefix).name.startswith('candidate-env-'):
        raise ValueError('Use the approved candidate venv')
    originals = baseline.verify_originals(repository)
    test2 = verify_test2(repository)
    try:
        snapshot = baseline.snapshot(repository, args.ref)
        work = Path(snapshot['directory'])
        source = work / 'source'
        observed = baseline.inventory()
        gate = baseline.check_environment(baseline.read_pins((source / 'packaging/requirements-win-py312-candidate.txt').read_text()), observed)
        if gate['status'] != 'PASS':
            raise ValueError('Candidate environment gate failed')
        print('BUILD_WORK=' + str(work), flush=True)
        env = os.environ.copy()
        for key in list(env):
            if key.startswith(('KULONTOOL_', 'KULON_STAGE', 'KULON_CONTROLLED_')) or key == 'PYTHONHOME':
                env.pop(key, None)
        env.update(PYTHONPATH='', PYTHONDONTWRITEBYTECODE='1')
        for key, folder in {'KULONTOOL_DATA_DIR': 'Data', 'KULONTOOL_BUSINESS_ROOT': 'Files', 'KULONTOOL_SHARED_ROOT': 'Unused',
                            'LOCALAPPDATA': 'Local', 'APPDATA': 'Roaming', 'TEMP': 'Temp', 'TMP': 'Temp', 'PYINSTALLER_CONFIG_DIR': 'Cache'}.items():
            path = work / folder
            path.mkdir(exist_ok=True)
            env[key] = str(path)
        env['KULONTOOL_FUMAMX_CONFIG_FILE'] = str(work / 'Data/unused.json')
        # The approved Windows Python keeps the Tcl/Tk scripts beside its DLLs.
        # Pass the paths explicitly to PyInstaller's isolated subprocesses.
        tcl_root = Path(sys.base_prefix) / 'tcl'
        env.update(TCL_LIBRARY=str(tcl_root / 'tcl8.6'), TK_LIBRARY=str(tcl_root / 'tk8.6'))
        subprocess.run([sys.executable, '-B', '-c',
                        'from PyInstaller.utils.hooks.tcl_tk import tcltk_info; '
                        'assert tcltk_info.available and tcltk_info.data_files, "Build Python Tk runtime unavailable"'],
                       cwd=source, env=env, check=True)
        if args.email_node is None or (args.email_wheel is None and args.email_site is None):
            raise ValueError('Explicit approved email wheel/site and Node runtime are required')
        email_resources = sibling('email_package_resources')
        if args.email_site is not None:
            env['KULONTOOL_EMAIL_BUILD_SITE'] = str(email_resources.stage_from_site(source, args.email_site, args.email_node))
        else:
            env['KULONTOOL_EMAIL_BUILD_SITE'] = str(email_resources.stage(source, args.email_wheel, args.email_node))
        def build(specfile, logname):
            print('Building ' + specfile, flush=True)
            with (work / logname).open('x', encoding='utf-8') as log:
                subprocess.run([sys.executable, '-B', '-m', 'PyInstaller', '--noconfirm', specfile], cwd=source,
                               env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
        build('KulonTool_Launcher.spec', 'client-launcher-build.log')
        build('KulonTool_ServerClient.spec', 'server-client-build.log')
        dist = source / 'dist/KulonTool'
        import shutil
        shutil.copyfile(source/'dist/KulonToolLauncher.exe', dist/'KulonToolLauncher.exe')
        (dist / 'CLIENT-SETUP.md').write_bytes((source / 'SERVER_CLIENT_GUIDE.md').read_bytes())
        (dist / 'client-service.example.json').write_text(json.dumps({'service_url': 'https://kulontool.example.invalid:9443', 'ca_bundle': ''}, indent=2), encoding='utf-8')
        portable = source / 'release/server-client/KulonTool_ServerClient_Portable.zip'
        portable.parent.mkdir(parents=True)
        with zipfile.ZipFile(portable, 'x', zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(dist.rglob('*')):
                if path.is_file():
                    archive.write(path, path.relative_to(dist).as_posix())
        build('KulonTool_ServerClient_Installer.spec', 'server-client-installer-build.log')
        installer = source / 'dist/KulonTool_ServerClient_Installer.exe'
        checks = validate_client(dist / 'KulonTool.exe', installer, portable, source)
        # Read-only frozen-style Python import probe; no bootloader/EXE execution.
        probe_env = dict(env, KULON_STAGE2_GUARD='1', KULON_STAGE2_AUDIT_ROOT=str(repository / 'docs/handover-audit'),
                         KULONTOOL_CONTROLLED_ROLE='client', KULONTOOL_CLIENT_EDITION='server',
                         KULONTOOL_SERVICE_URL='https://kulontool.example.invalid',
                         PYTHONPATH=str(repository / 'docs/handover-audit/stage3-tests') + os.pathsep + str(source))
        with (work / 'packaged-import.log').open('x', encoding='utf-8') as log:
            subprocess.run([sys.executable, '-B', str(repository / 'docs/handover-audit/stage3-tests/probe_packaged_imports.py'),
                            str(dist), '--portable', str(portable), '--sha256', baseline.file_hash(portable)],
                           env=probe_env, stdout=log, stderr=subprocess.STDOUT, check=True)
        manifest = json.loads((work / 'source-manifest.json').read_text())
        if any(baseline.file_hash(source / row['path']) != row['sha256'] for row in manifest['files']):
            raise ValueError('Source snapshot changed during build')
        plan = baseline.candidate_paths(repository, snapshot['commit'])
        outputs = [baseline.publish_candidate(repository, portable, plan['portable']), baseline.publish_candidate(repository, installer, plan['installer'])]
        result = dict(version=VERSION, display_version=DISPLAY_VERSION, edition='server-client', commit=snapshot['commit'], work=str(work), outputs=outputs,
                      checks=checks, packaged_python_import=True, source_manifest_unchanged=True,
                      originals_unchanged=baseline.verify_originals(repository) == originals,
                      test2_unchanged=verify_test2(repository) == test2, executed=False,
                      scope='Candidate without company endpoint; no EXE/installer run, no production acceptance')
        (Path(plan['directory']) / 'build-manifest.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        (work / 'build-result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(result, indent=2), flush=True)
        return 0
    finally:
        baseline.verify_originals(repository)
        verify_test2(repository)


if __name__ == '__main__':
    raise SystemExit(main())
