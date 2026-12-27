"""One command for reviewed KULON client releases. Stdlib orchestration; no EXE runs.

Defaults to an offline plan. Credentials remain in the existing SSH helper.
Backend changes require a reviewed, hash-sealed job and fresh stop-writing approval.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'KulonTool_Source_0.0.1'
WORK = ROOT / 'docs/handover-audit/stage3-workspace'
PYTHON = WORK / 'build-baseline/candidate-env-20261109/Scripts/python.exe'
NODE = WORK / 'build-baseline/snapshot-20261117T015034Z/source/runtime/email/node.exe'
TKWY_SITE = WORK / 'build-baseline/snapshot-20261117T015034Z/source/runtime/email/site-packages'
SESSION = WORK / 'server-session/session.py'
FLAGS = ('packaged_python_import', 'source_manifest_unchanged', 'originals_unchanged', 'test2_unchanged')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def git(*args):
    return subprocess.check_output(['git', '-C', str(ROOT), *args], text=True, encoding='utf-8').strip()


def version_at(commit):
    versions = []
    for name in ('version.py', 'tools/build_server_client.py', 'packaging/server_client_installer.py'):
        raw = git('show', f'{commit}:KulonTool_Source_0.0.1/{name}')
        values = set(re.findall(r"0\.0\.3-server-candidate([0-9]+)", raw))
        require(len(values) == 1, f'Inconsistent version in {name}')
        versions.append(int(values.pop()))
    require(len(set(versions)) == 1, 'Version metadata differs across build/installer/application')
    return versions[0]


def checked_file(path, parent):
    path = Path(path).absolute()
    require(path.resolve().is_relative_to(Path(parent).resolve()), 'File is outside its allowed workspace')
    require(path.is_file() and not path.is_symlink(), 'Expected regular file is missing or is a link')
    for p in (path, *path.parents):
        require(not p.is_symlink() and not (hasattr(p, 'is_junction') and p.is_junction()), 'Linked paths are not allowed')
    return path.resolve()


def verify_manifest(path, commit, sequence):
    path = checked_file(path, WORK / 'candidate-builds')
    data = json.loads(path.read_text(encoding='utf-8'))
    require(data.get('commit') == commit and data.get('version') == f'0.0.3-server-candidate{sequence}', 'Build manifest source/version mismatch')
    require(all(data.get(flag) is True for flag in FLAGS), 'A required build check did not pass')
    require(data.get('executed') is False and data.get('checks', {}).get('service_modules_absent') is True, 'Build boundary/execution check failed')
    require(len(data.get('outputs', [])) == 2, 'Expected portable and installer outputs')
    for row in data['outputs']:
        artifact = checked_file(row['path'], path.parent)
        require(digest(artifact) == row['sha256'], 'Local artifact hash mismatch')
    package = checked_file(data['outputs'][0]['path'], path.parent)
    require(package.suffix == '.zip', 'First output must be the portable ZIP')
    release = {'format': 1, 'sequence': sequence, 'version': data['version'], 'sha256': digest(package),
               'size': package.stat().st_size, 'compatibility': 'departments-v1'}
    return data, package, release


def backend_changes(base, commit):
    """Conservative guard for shared/server runtime paths; UI-only edits pass."""
    names = git('diff', '--name-only', base, commit, '--', 'KulonTool_Source_0.0.1').splitlines()
    client_controlled = {'client.py','client_updates.py','client_preferences.py','client_settings.py',
                         'update_install.py','update_trust.py'}
    client_private = {'desktop.py','native_bridge.py','remote.py','local_report.py'}
    shared_runtime = {'core/auth.py','core/permissions.py','core/module_catalog.py','core/extension_modules.py',
                      'modules/extensions/__init__.py','utils/json_storage.py','utils/fumamx_client.py',
                      'utils/fumamx_credentials.py','config.py'}
    result = []
    for raw in names:
        name = raw.removeprefix('KulonTool_Source_0.0.1/')
        if (name.startswith('controlled/') and Path(name).name not in client_controlled
            or name.startswith('modules/private_development/') and name.endswith('.py') and Path(name).name not in client_private
            or name.startswith('modules/marketing/reference/')
            or name.startswith('modules/extensions/') and name.endswith('/manifest.json')
            or name in {'modules/marketing/service.py','modules/marketing/providers.py','modules/marketing/business_reference.py','modules/marketing/apollo.py','modules/marketing/store.py'}
            or name.startswith('modules/logistics/') and name.endswith('.py')
                and Path(name).name not in {'bridge.py', 'desktop.py', '__init__.py'} and '/tests/' not in name
            or name == 'modules/procurement/repository.py'
            or name in shared_runtime):
            result.append(name)
    return result


def check_already_current(release, commit):
    matches = []
    for path in (WORK/'candidate-builds').glob('*/build-manifest.json'):
        data = json.loads(path.read_text(encoding='utf-8'))
        if data.get('version') == release['version'] and data.get('outputs', [{}])[0].get('sha256') == release['sha256']:
            matches.append(data['commit'])
    require(len(set(matches)) == 1, 'Cannot identify live source; choose a new version before publishing')
    require(not git('diff','--name-only',matches[0],commit,'--','KulonTool_Source_0.0.1'),
            'Application source differs from the live package; increment the version before publishing')


def failure_status(receipt):
    if receipt.get('published'):return 'failed-after-publication'
    if receipt.get('publication_outcome_unknown'):return 'publication-outcome-unknown'
    if receipt.get('backend_activated'):return 'failed-after-backend-cutover'
    if receipt.get('backend_cutover_started'):return 'backend-cutover-outcome-unknown'
    return 'stopped-before-publication'


def backend_job(path, commit):
    if not path:
        return None
    path = checked_file(path, WORK)
    data = json.loads(path.read_text(encoding='utf-8'))
    require(data.get('format') == 1 and data.get('commit') == commit, 'Backend job source must match the client build')
    require(re.fullmatch(r'/opt/kulontool-isolated/releases/[a-zA-Z0-9_-]+', data.get('target', '')), 'Invalid backend target')
    require(re.fullmatch(r'/opt/kulontool-isolated/releases/[a-zA-Z0-9_-]+', data.get('base', '')), 'Invalid backend base')
    require(data['base'] != data['target'], 'Backend base and target must differ')
    require(isinstance(data.get('files'), list) and data['files'], 'Backend job must list target source hashes')
    for row in data['files']:
        name = row['path']
        require(isinstance(name,str) and re.fullmatch(r'[a-zA-Z0-9_./-]+',name) and '..' not in Path(name).parts
                and not name.startswith('/') and re.fullmatch('[a-f0-9]{64}',row['sha256']), 'Invalid backend source entry')
    if 'base_commit' in data:
        base_commit = data['base_commit']
        require(isinstance(base_commit, str) and re.fullmatch('[a-f0-9]{40}', base_commit),
                'Invalid backend base commit')
        require(git('rev-parse', '--verify', base_commit+'^{commit}') == base_commit, 'Unknown backend base commit')
        require(all('base_sha256' in row and (row['base_sha256'] is None
                    or isinstance(row['base_sha256'], str)
                    and re.fullmatch('[a-f0-9]{64}', row['base_sha256'])) for row in data['files']),
                'Backend baseline without overlay metadata requires pinned source hashes or absent-file guards')
    for key in ('stage', 'cutover', 'verify'):
        row = data[key]; script = checked_file(path.parent / row['file'], path.parent)
        require(script.suffix == '.sh' and digest(script) == row['sha256'], f'Backend {key} script hash mismatch')
    for row in data.get('uploads', []):
        artifact = checked_file(path.parent / row['file'], path.parent)
        require(digest(artifact) == row['sha256'], 'Backend upload hash mismatch')
        require(re.fullmatch(r'/tmp/kulon-[a-zA-Z0-9_.-]+', row['remote']), 'Invalid backend upload path')
    return path, data


def shell(code):
    return "set -euo pipefail\npython3 - <<'PY'\n" + code + '\nPY\n'


IMPORTS = 'import pathlib,json,hashlib,os,shutil,zipfile,urllib.request,fcntl\n'
STATUS = """
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
request=urllib.request.Request('http://127.0.0.1:8765/v1/call',data=b'{"operation":"status","body":{}}',headers={'Content-Type':'application/json'})
with opener.open(request,timeout=5) as response:
 status=json.load(response);assert status['ok'] and status['result']['ready'],'Backend is not ready'
"""


def inventory_script(job=None, *, client_only=False):
    baseline = job[1] if job and job[1].get('base_commit') else {}
    return shell(IMPORTS + f'baseline={baseline!r}\nclient_only={client_only!r}\n' + """
root=pathlib.Path('/var/lib/kulontool-client-updates')
backend=pathlib.Path('/opt/kulontool-isolated/current').resolve()
assert backend.parent==pathlib.Path('/opt/kulontool-isolated/releases')
indexes=[json.loads(p.read_text()) for p in backend.glob('*overlay.json')]
commits=[v['commit'] for v in indexes if v.get('commit') and backend.name.startswith(v['commit'][:12])]
if not commits and baseline and str(backend)==baseline['base']:
    for row in baseline['files']:
        path=backend/'source'/row['path']
        assert not path.is_symlink() and path.resolve().is_relative_to(backend/'source')
        if row['base_sha256'] is None:
            assert not path.exists(),'Backend baseline expected an absent file'
        else:
            assert hashlib.sha256(path.read_bytes()).hexdigest()==row['base_sha256'],'Backend baseline hash mismatch'
    commits=[baseline['base_commit']]
overlays={v['overlay_sha256'] for v in indexes if isinstance(v.get('overlay_sha256'),str)
          and len(v['overlay_sha256'])==64 and all(c in '0123456789abcdef' for c in v['overlay_sha256'])
          and backend.name.endswith('-'+v['overlay_sha256'][:10])}
assert len(set(commits))==1 or (client_only and not commits and len(overlays)==1),'Backend source baseline is unknown; review deployment metadata'
""" + STATUS + "\nprint('RELEASE_STATE='+json.dumps({'feed':json.loads((root/'latest.json').read_text()),'backend':str(backend),'commit':next(iter(commits),None),'overlay':next(iter(overlays),None)}))")


def staged_script(job):
    _, data = job
    return shell(IMPORTS + f"target=pathlib.Path({data['target']!r})\nrows={data['files']!r}\n" + """
if target.exists():
 assert not target.is_symlink() and target.resolve().parent==pathlib.Path('/opt/kulontool-isolated/releases')
 for row in rows:
  p=target/'source'/row['path'];assert p.is_file() and not p.is_symlink()
  with p.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==row['sha256']
 print('STAGED_READY=true')
else:print('STAGED_READY=false')
""")


def publish_script(expected, release, backend, remote, run_id, apply):
    code = IMPORTS + f'expected={expected!r}\nrelease={release!r}\nexpected_backend={backend!r}\n'
    code += """
root=pathlib.Path('/var/lib/kulontool-client-updates').resolve();latest=root/'latest.json'
lock=(root/'.release-script.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX)
assert json.loads(latest.read_text())==expected,'Feed changed; stop without publishing'
assert str(pathlib.Path('/opt/kulontool-isolated/current').resolve())==expected_backend,'Backend changed; stop'
""" + f"source=pathlib.Path({remote!r})\n"
    code += """
assert source.is_file() and not source.is_symlink() and source.stat().st_size==release['size']
with source.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==release['sha256']
with zipfile.ZipFile(source) as z:
 assert z.testzip() is None
 for name in ('KulonTool.exe','KulonToolLauncher.exe','_internal/modules/email/web/index.html','_internal/modules/private_development/web/view.js'):
  assert name in z.namelist()
""" + STATUS
    if apply:
        code += f"backup=root/{('latest.before-'+run_id+'.json')!r}\ntemporary=root/{('latest.'+run_id+'.tmp')!r}\n"
        code += """
with backup.open('xb') as f:f.write(latest.read_bytes());f.flush();os.fsync(f.fileno())
os.chmod(backup,0o644)
artifact=root/'artifacts'/(release['sha256']+'.zip')
if artifact.exists():
 assert not artifact.is_symlink()
 with artifact.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==release['sha256']
else:
 with source.open('rb') as src,artifact.open('xb') as dst:shutil.copyfileobj(src,dst);dst.flush();os.fsync(dst.fileno())
 os.chmod(artifact,0o644)
assert json.loads(latest.read_text())==expected
with temporary.open('x') as f:json.dump(release,f,indent=2);f.flush();os.fsync(f.fileno())
os.chmod(temporary,0o644);os.replace(temporary,latest)
fd=os.open(root,os.O_DIRECTORY)
try:os.fsync(fd)
finally:os.close(fd)
assert json.loads(latest.read_text())==release
print('PUBLISHED='+json.dumps({'release':release,'backup':str(backup),'backend':expected_backend}))
"""
    else:
        code += "\nprint('PREFLIGHT_OK')\n"
    return shell(code)


def prune_script(release, previous, run_id):
    return shell(IMPORTS + f'release={release!r}\nprevious={previous!r}\n' + """
root=pathlib.Path('/var/lib/kulontool-client-updates').resolve();latest=root/'latest.json'
lock=(root/'.release-script.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX)
assert json.loads(latest.read_text())==release
keep={r['sha256']+'.zip':r for r in (release,previous)}
for name,r in keep.items():
 p=root/'artifacts'/name;assert p.is_file() and not p.is_symlink() and p.stat().st_size==r['size']
 with p.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==r['sha256']
rows=[]
for p in (root/'artifacts').iterdir():
 if p.name in keep:continue
 assert p.is_file() and not p.is_symlink() and len(p.stem)==64 and all(c in '0123456789abcdef' for c in p.stem) and p.suffix=='.zip'
 assert p.resolve().parent==root/'artifacts'
 rows.append({'path':str(p),'size':p.stat().st_size})
""" + f"receipt=root/{('retention-'+run_id+'.json')!r}\n" + """
with receipt.open('x') as f:json.dump({'keep':[release,previous],'removed':rows},f,indent=2);f.flush();os.fsync(f.fileno())
for row in rows:pathlib.Path(row['path']).unlink()
print('RETENTION='+json.dumps({'kept':[release['sequence'],previous['sequence']],'removed':len(rows)}))
""")


class Pipeline:
    def __init__(self, output):
        self.output = output
        output.mkdir(parents=True, exist_ok=False)
        self.receipt = {'steps': [], 'status': 'running', 'published': False}

    def save(self):
        (self.output/'result.json').write_text(json.dumps(self.receipt, indent=2), encoding='utf-8')

    def run(self, name, args, timeout=600):
        print(f'[{name}]', flush=True)
        result = subprocess.run([str(a) for a in args], cwd=ROOT, capture_output=True, timeout=timeout,
                                env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        output = (result.stdout + result.stderr).decode('utf-8', 'replace')
        (self.output/(name+'.log')).write_text(output, encoding='utf-8')
        self.receipt['steps'].append({'name': name, 'exit_code': result.returncode}); self.save()
        require(result.returncode == 0, f'{name} failed; inspect {self.output/(name+".log")}')
        return output

    def remote(self, name, code):
        script = self.output/(name+'.sh')
        script.write_text(code, encoding='utf-8', newline='\n')
        raw = script.read_bytes()
        if len(raw) > 3500:
            # Keep large inventories out of the Windows SSH command line.
            seal = hashlib.sha256(raw).hexdigest()
            remote = f'/tmp/kulon-release-{seal}.sh'
            self.run(name+'-upload', [PYTHON, '-B', SESSION, '--upload', script, '--destination', remote])
            script = self.output/(name+'-invoke.sh')
            launcher = (f"import hashlib, pathlib, subprocess\nb = pathlib.Path({remote!r}).read_bytes()\n"
                        f"assert hashlib.sha256(b).hexdigest() == {seal!r}\n"
                        "subprocess.run(['/bin/bash'], input=b, check=True)\n")
            script.write_text(shell(launcher), encoding='utf-8', newline='\n')
        return self.run(name, [PYTHON, '-B', SESSION, '--script', script, '--sudo'])

    def job_step(self, job, name):
        path, data = job
        # Recheck hashes immediately before executing a prepared deployment job.
        backend_job(path, data['commit'])
        script = path.parent/data[name]['file']
        remote = f'/tmp/kulon-backend-{data[name]["sha256"][:16]}-{name}.sh'
        self.run('backend-'+name+'-upload', [PYTHON, '-B', SESSION, '--upload', script,
                                             '--destination', remote])
        return self.remote('backend-'+name,
                           f"set -euo pipefail\necho '{data[name]['sha256']}  {remote}' | sha256sum -c -\n"
                           f"/bin/bash '{remote}'\n")


def remote_state(pipeline, name, job=None, *, client_only=False):
    output = pipeline.remote(name, inventory_script(job, client_only=client_only))
    return json.loads(next(line.split('=', 1)[1] for line in output.splitlines()
                           if line.startswith('RELEASE_STATE=')))


def stage_backend(pipeline, job, backend):
    path, data = job
    require(backend == data['base'], 'Backend no longer matches the reviewed job base')
    staged = pipeline.remote('backend-staged-check', staged_script(job))
    if 'STAGED_READY=true' not in staged.splitlines():
        for i, row in enumerate(data.get('uploads', [])):
            pipeline.run('backend-upload-'+str(i), [PYTHON, '-B', SESSION, '--upload',
                                                   path.parent/row['file'], '--destination', row['remote']])
        pipeline.job_step(job, 'stage')
        checked = pipeline.remote('backend-staged-verify', staged_script(job))
        require('STAGED_READY=true' in checked.splitlines(), 'Staged backend target was not verified')


def backend_only(args, commit, job):
    require(job, 'Select a reviewed backend job')
    require(not args.manifest and not args.client_baseline, 'Backend-only mode does not accept client artifacts')
    if args.mode == 'plan':
        print(json.dumps({'mode': 'offline-plan', 'scope': 'backend', 'commit': commit,
                          'steps': ['inventory', 'stage', 'cutover', 'verify'], 'network_requests': 0,
                          'production_changes': False}, ensure_ascii=False, indent=2))
        return 0
    require(SESSION.is_file(), 'Required approved SSH helper is missing')
    _, data = job
    for row in data['files']:
        raw = subprocess.check_output(['git', '-C', str(ROOT), 'show',
                                       f"{commit}:KulonTool_Source_0.0.1/{row['path']}"])
        require(hashlib.sha256(raw).hexdigest() == row['sha256'], 'Backend job file differs from selected Git commit')
    run_id = f'backend-{commit[:12]}-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    pipeline = Pipeline(WORK/'release-runs'/run_id)
    print('LOG_DIR='+str(pipeline.output), flush=True)
    pipeline.receipt.update(commit=commit, scope='backend')
    try:
        state = remote_state(pipeline, 'inventory', job)
        if args.mode == 'verify' or state['backend'] == data['target']:
            require(state['backend'] == data['target'], 'Selected backend is not active')
            pipeline.job_step(job, 'verify')
            pipeline.receipt.update(status='backend-verified', backend=state['backend'])
        else:
            stage_backend(pipeline, job, state['backend'])
            if args.mode == 'prepare':
                pipeline.receipt['status'] = 'backend-prepared'
            else:
                before_cutover = remote_state(pipeline, 'backend-preflight', job)
                require(before_cutover == state, 'Active release changed while staging')
                pipeline.receipt['backend_cutover_started'] = True
                pipeline.save()
                pipeline.job_step(job, 'cutover')
                pipeline.receipt.update(backend_activated=True, backend=data['target'])
                pipeline.save()
                active = remote_state(pipeline, 'post-health')
                require(active['backend'] == data['target'] and active['commit'] == commit
                        and active['feed'] == state['feed'], 'Backend or client feed differs from expected state')
                pipeline.job_step(job, 'verify')
                pipeline.receipt['status'] = 'backend-published-and-verified'
        pipeline.save()
        print(pipeline.receipt['status'], flush=True)
        return 0
    except Exception:
        pipeline.receipt['status'] = failure_status(pipeline.receipt)
        pipeline.save()
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('plan','prepare','publish','verify'), default='plan')
    parser.add_argument('--scope', choices=('auto', 'client', 'backend', 'combined'), default='auto')
    parser.add_argument('--ref', default='HEAD'); parser.add_argument('--manifest', type=Path)
    parser.add_argument('--backend-job', type=Path); parser.add_argument('--writing-paused', action='store_true')
    parser.add_argument('--client-baseline', help='Pinned source of the live client for client-only updates after handoff')
    args = parser.parse_args(argv)
    commit = git('rev-parse', '--verify', args.ref+'^{commit}')
    job = backend_job(args.backend_job, commit)
    require(args.scope != 'client' or not job, 'Client-only mode does not accept a backend job')
    require(args.scope not in ('backend', 'combined') or job, 'Select a reviewed backend job')
    if args.mode != 'plan':
        require(Path(sys.executable).resolve() == PYTHON.resolve(), 'Use release.ps1 / the approved build Python')
        if job and args.mode == 'publish':
            require(args.writing_paused, 'Backend restart needs this release stop-writing confirmation: --writing-paused')
    if args.scope == 'backend':
        return backend_only(args, commit, job)
    sequence = version_at(commit)
    if args.mode == 'plan':
        print(json.dumps({'mode':'offline-plan','commit':commit,'sequence':sequence,
            'steps':['pinned HTTPS current version','build or reuse verified manifest','upload','preflight',
                     'backend cutover only with fresh stop-writing approval' if job else 'backend remains unchanged',
                     'CAS publish','complete pinned TLS download and health','retain latest and previous server ZIP'],
            'network_requests':0,'production_changes':False}, ensure_ascii=False, indent=2))
        return 0
    require(not git('diff', '--name-only', commit, '--', 'KulonTool_Source_0.0.1'), 'Commit application changes before releasing')
    for path in (NODE, SESSION):require(path.is_file(), f'Required approved dependency/helper is missing: {path}')
    require(TKWY_SITE.is_dir(), f'Required approved dependency/helper is missing: {TKWY_SITE}')
    run_id = f'candidate{sequence}-{commit[:12]}-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    pipeline = Pipeline(WORK/'release-runs'/run_id)
    print('LOG_DIR='+str(pipeline.output), flush=True)
    sys.path.insert(0, str(SOURCE))
    from controlled.client_updates import fetch_release, download_package
    try:
        previous = fetch_release(); pipeline.receipt.update(commit=commit, previous=previous)
        require(sequence >= previous['sequence'], 'Ref is older than the live version')
        output = pipeline.remote('inventory', inventory_script(job, client_only=bool(args.client_baseline) and not job))
        state = json.loads(next(line.split('=',1)[1] for line in output.splitlines() if line.startswith('RELEASE_STATE=')))
        require(state['feed'] == previous, 'Pinned feed and server feed differ; retry from a new plan')
        if args.client_baseline:
            require(not job, 'Client baseline cannot authorize a backend deployment')
            base = git('rev-parse', '--verify', args.client_baseline+'^{commit}')
            require(version_at(base) == previous['sequence'], 'Client baseline version does not match the live feed')
            require(subprocess.run(['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', base, commit],
                                   capture_output=True).returncode == 0, 'Client baseline must precede this release')
            changed = backend_changes(base, commit)
            require(not changed, 'Client-only update includes backend/shared changes: '+', '.join(changed))
            pipeline.receipt['client_baseline'] = base
        else:
            changed = backend_changes(state['commit'], commit)
        require(not changed or job, 'Backend changes need a sealed --backend-job: '+', '.join(changed))
        require(args.mode != 'verify' or sequence == previous['sequence'], 'Verify mode only checks an already published version')
        if sequence == previous['sequence']:
            require(not job, 'This version is already published; do not repeat a backend cutover')
            if args.mode != 'verify':check_already_current(previous, commit)
            pipeline.receipt['release'] = previous
            download = download_package(previous, pipeline.output/'download-verification')
            pipeline.receipt.update(status='already-current-verified', downloaded_bytes=download.stat().st_size)
            pipeline.save(); print('Already current; complete pinned TLS download verified. No publication performed.'); return 0
        if args.manifest:
            manifest_path = args.manifest
        else:
            matches = list((WORK/'candidate-builds').glob(commit[:12]+'-*/build-manifest.json'))
            require(len(matches) <= 1, 'Multiple builds found; choose --manifest explicitly')
            if not matches:
                require(git('rev-parse','HEAD') == commit, 'New builds require the checked-out committed source')
                require(__import__('shutil').disk_usage(ROOT).free >= 4*1024**3, 'At least 4 GiB free space is required before building')
                pipeline.run('build', [PYTHON,'-B',SOURCE/'tools/build_server_client.py','--build','--ref',commit,
                                      '--email-site',TKWY_SITE,'--email-node',NODE], timeout=1800)
                matches = list((WORK/'candidate-builds').glob(commit[:12]+'-*/build-manifest.json'))
            require(len(matches) == 1, 'Completed build manifest is missing'); manifest_path = matches[0]
        manifest, package, release = verify_manifest(manifest_path, commit, sequence)
        pipeline.receipt.update(release=release, manifest=str(manifest_path)); pipeline.save()
        remote = f'/tmp/kulon-client-{release["sha256"]}.zip'
        upload_check = pipeline.remote('upload-check', shell(IMPORTS + f'path=pathlib.Path({remote!r})\n'
            + f'expected={release!r}\n' + """
ready=path.is_file() and not path.is_symlink() and path.stat().st_size==expected['size']
if ready:
 with path.open('rb') as f:ready=hashlib.file_digest(f,'sha256').hexdigest()==expected['sha256']
print('REMOTE_UPLOAD_READY='+str(ready).lower())
"""))
        if 'REMOTE_UPLOAD_READY=true' not in upload_check.splitlines():
            pipeline.run('upload', [PYTHON,'-B',SESSION,'--upload',package,'--destination',remote])
        if job:
            stage_backend(pipeline, job, state['backend'])
        pipeline.remote('preflight', publish_script(previous,release,state['backend'],remote,run_id,False))
        if args.mode == 'prepare':
            pipeline.receipt['status']='prepared'; pipeline.save(); print('Prepared and uploaded. Feed and active backend unchanged.'); return 0
        backend = state['backend']
        if job:
            pipeline.receipt['backend_cutover_started']=True; pipeline.save()
            pipeline.job_step(job, 'cutover'); backend = job[1]['target']
            pipeline.receipt.update(backend_activated=True, backend=backend); pipeline.save()
        pipeline.receipt['publication_attempted']=True; pipeline.save()
        pipeline.remote('publish', publish_script(previous,release,backend,remote,run_id,True))
        pipeline.receipt['published']=True; pipeline.save()
        require(fetch_release() == release, 'Pinned TLS feed verification failed after publication')
        download = download_package(release, pipeline.output/'download-verification')
        after = pipeline.remote('post-health', inventory_script(client_only=bool(args.client_baseline) and not job))
        active = json.loads(next(line.split('=',1)[1] for line in after.splitlines() if line.startswith('RELEASE_STATE=')))
        require(active['feed'] == release and active['backend'] == backend, 'Post-publication backend/feed mismatch')
        if args.client_baseline:
            require(active['overlay'] == state['overlay'], 'Backend overlay changed during client publication')
        if job:pipeline.job_step(job, 'verify')
        pipeline.remote('retention', prune_script(release,previous,run_id))
        pipeline.receipt.update(status='published-and-verified', downloaded_bytes=download.stat().st_size,
                                backend=backend, retained_sequences=[sequence,previous['sequence']])
        pipeline.save(); print(f'Published candidate{sequence}; download/hash/health verified. Backend restart: {bool(job)}')
        return 0
    except Exception:
        if pipeline.receipt.get('publication_attempted') and not pipeline.receipt['published']:
            try:
                observed = fetch_release()
                pipeline.receipt['published'] = observed == pipeline.receipt['release']
                pipeline.receipt['publication_outcome_unknown'] = observed not in (pipeline.receipt['previous'], pipeline.receipt['release'])
            except Exception:
                pipeline.receipt['publication_outcome_unknown']=True
        pipeline.receipt['status']=failure_status(pipeline.receipt)
        pipeline.save(); raise


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        print('STOP: '+str(error), file=sys.stderr); raise SystemExit(1)
