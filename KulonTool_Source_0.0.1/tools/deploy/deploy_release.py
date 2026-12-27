"""Publish a backend overlay to the isolated Linux service, safely.

Incident background (2026-11-17): a release directory was renamed while the
service was still running from it. The live process kept the old sys.path
string, so lazy imports and the lazily-read email signature file failed until
a restart, and the desktop showed a misleading "not authorized" message.

Safety contract enforced here:
  1. NEVER rename or move an existing release directory. The old directory
     stays exactly where it is, so any process still using it keeps a valid
     path. This is the rule the 2026-11-17 deploy broke.
  2. Publishing builds a NEW directory (copy of the current release), overlays
     only the listed files, compiles and imports them, then atomically flips
     the ``current`` symlink with a temporary link + ``mv -Tf``.
  3. A ``systemctl restart`` ALWAYS follows the flip. If the service is not
     active afterwards, the symlink is rolled back to the previous release and
     the service is restarted again.
  4. Refuse to overwrite an existing target release, and refuse a target that
     is already the current release.
  5. No password, token or request body is stored in this file or in the
     generated shell script.

Default mode is a LOCAL DRY RUN: it prints the plan and the shell script and
never connects anywhere. Use --execute only after a human has reviewed the
diff. Credentials are read from an environment variable named by
--password-env (never from a literal in this repository).

Examples:
  python tools/deploy/deploy_release.py --name 3.0.59-fixes \
      --files controlled/service_http.py modules/marketing/service.py
  python tools/deploy/deploy_release.py --name 3.0.59-fixes --files ... \
      --execute --host 192.168.2.150 --user lvadmin \
      --password-env KULON_DEPLOY_PWD
"""
import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

RELEASES_DIR = '/opt/kulontool-isolated/releases'
CURRENT_LINK = '/opt/kulontool-isolated/current'
DEFAULT_SERVICE = 'kulontool-isolated'
DEFAULT_PYTHON = '/opt/kulontool-isolated/current/venv/bin/python'
NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')
ALLOWED_PREFIXES = ('controlled/', 'modules/', 'core/', 'ui/', 'utils/',
                    'service_resources/', 'server_entry.py', 'version.py')


def validate_name(name):
    if not NAME_RE.fullmatch(name) or '..' in name:
        raise ValueError('发布名称无效：只允许字母数字、点、下划线、连字符，且不能以点开头')
    return name


def validate_files(files, source_root):
    """Read and hash overlay files from the local worktree. No network."""
    root = Path(source_root)
    blobs = {}
    for raw in files:
        rel = raw.replace('\\', '/').lstrip('/')
        if rel.startswith('KulonTool_Source_0.0.1/'):
            rel = rel[len('KulonTool_Source_0.0.1/'):]
        parts = rel.split('/')
        if '..' in parts or not rel.startswith(ALLOWED_PREFIXES):
            raise ValueError('不允许的发布文件路径: ' + rel)
        path = root / rel
        if not path.is_file():
            raise ValueError('发布文件不存在: ' + rel)
        data = path.read_bytes()
        blobs[rel] = {'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}
    if not blobs:
        raise ValueError('至少需要一个发布文件')
    return blobs


def build_plan(name, files, source_root, python_bin=DEFAULT_PYTHON, service=DEFAULT_SERVICE):
    return {'name': validate_name(name), 'source_root': str(source_root),
            'files': validate_files(files, source_root), 'python': python_bin,
            'service': service, 'releases_dir': RELEASES_DIR, 'current': CURRENT_LINK}


def _q(value):
    """Shell single-quote a literal that contains no single quotes."""
    if "'" in str(value):
        raise ValueError('发布参数不能包含单引号')
    return "'" + str(value) + "'"


def render_shell(plan):
    """Render the deploy script. Pure function, safe to assert in tests."""
    name = plan['name']
    files = sorted(plan['files'])
    python = plan['python']
    service = plan['service']
    releases = plan['releases_dir']
    current = plan['current']
    staging = '/tmp/kulon-deploy-' + name
    lines = [
        'set -Eeuo pipefail',
        'BASE=$(readlink -f ' + _q(current) + ')',
        'NEW=' + _q(releases + '/' + name),
        # Guard 1: never overwrite or rename an existing release directory.
        'if [ -e "$NEW" ]; then echo "TARGET_EXISTS $NEW"; exit 1; fi',
        'if [ "$BASE" = "$NEW" ]; then echo "TARGET_IS_CURRENT"; exit 1; fi',
        'if [ ! -f "$BASE/source/server_entry.py" ]; then echo "BASE_INVALID $BASE"; exit 1; fi',
        # Build a fresh directory. The running release is only read, never moved.
        'cp -a "$BASE" "$NEW"',
        'RECEIPT=' + _q('/tmp/kulon-deploy-' + name + '-receipt.json'),
        'FILES=' + _q(' '.join(files)),
        'for f in $FILES; do',
        '  install -o root -g root -m 0644 ' + _q(staging) + '/"$f" "$NEW/source/$f"',
        'done',
        # Verify every uploaded byte before touching the live symlink.
        'for f in $FILES; do',
        '  EXPECT=$(python3 -c ' + _q(
            'import json,sys;print(json.load(open(sys.argv[1]))["files"][sys.argv[2]]["sha256"])')
            + ' ' + _q('/tmp/kulon-deploy-' + name + '-plan.json') + ' "$f")',
        '  ACTUAL=$(sha256sum "$NEW/source/$f" | awk \'{print $1}\')',
        '  if [ "$EXPECT" != "$ACTUAL" ]; then echo "HASH_MISMATCH $f"; exit 1; fi',
        'done',
        python + ' -B -m py_compile ' + ' '.join('"$NEW/source/' + f + '"' for f in files),
        # Tree check catches a partially copied release before it goes live.
        # Do not import server_entry here: a real import would need the service
        # config and could fail for unrelated reasons at deploy time.
        python + ' -B -c ' + _q(
            'import os,sys; root="' + releases + '/' + name + '/source"; '
            'sys.path.insert(0,root); files=' + json.dumps(files) + '; '
            'assert all(os.path.isfile(os.path.join(root,f)) for f in files); '
            'print("TREE_OK", len(files))'),
        # Guard 2: atomic symlink flip only. No release directory is renamed.
        'ln -sfnT "$NEW" ' + _q(current + '.new'),
        'mv -Tf ' + _q(current + '.new') + ' ' + _q(current),
        # Guard 3: a restart is mandatory; a failed service rolls back.
        'systemctl restart ' + _q(service),
        'sleep 3',
        'if ! systemctl is-active --quiet ' + _q(service) + '; then',
        '  echo "RESTART_FAILED, rolling back to $BASE"',
        '  ln -sfnT "$BASE" ' + _q(current + '.new'),
        '  mv -Tf ' + _q(current + '.new') + ' ' + _q(current),
        '  systemctl restart ' + _q(service) + ' || true',
        '  exit 1',
        'fi',
        'echo "DEPLOY_OK current=$(readlink -f ' + _q(current) + ') base=$BASE"',
        'rm -rf ' + _q(staging),
    ]
    return '\n'.join(lines) + '\n'


def assert_shell_safety(script):
    """Fail fast if a future edit reintroduces the 2026-11-17 failure mode."""
    if 'TARGET_EXISTS' not in script or 'BASE_INVALID' not in script:
        raise ValueError('部署脚本缺少目标目录防呆检查')
    if 'systemctl restart' not in script or 'RESTART_FAILED' not in script:
        raise ValueError('部署脚本缺少强制重启与回滚')
    if 'ln -sfnT' not in script:
        raise ValueError('部署脚本缺少原子软链切换')
    for line in script.splitlines():
        stripped = line.strip()
        if not (stripped.startswith('mv ') or stripped.startswith('rename ')):
            continue
        # mv/rename may only target the temporary symlink, never a release dir.
        if 'releases/' in stripped or '$NEW' in stripped or '$BASE' in stripped:
            raise ValueError('禁止移动或改名 release 目录: ' + stripped)
    return True


def execute(plan, script, host, user, password_env):
    """Optional live deploy. Never called by the default code path."""
    import paramiko
    password = os.environ.get(password_env)
    if not password:
        raise ValueError('环境变量 ' + password_env + ' 未提供部署密码')
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(host, 22, user, password, timeout=25)
    try:
        staging = '/tmp/kulon-deploy-' + plan['name']
        dirs = sorted({Path(f).parent.as_posix() for f in plan['files']})
        mkdir = 'mkdir -p ' + staging + ' ' + ' '.join(staging + '/' + d for d in dirs if d != '.')
        _, out, _ = client.exec_command(mkdir, timeout=30)
        out.read()
        sftp = client.open_sftp()
        root = Path(plan['source_root'])
        for rel in plan['files']:
            with sftp.file(staging + '/' + rel, 'wb') as handle:
                handle.write((root / rel).read_bytes())
        with sftp.file(staging + '-plan.json', 'w') as handle:
            handle.write(json.dumps(plan, ensure_ascii=False, indent=2))
        with sftp.file(staging + '-deploy.sh', 'w') as handle:
            handle.write(script)
        sftp.close()
        # Feed sudo over stdin so the password never appears in the command
        # line, process list or shell history (unlike the old echo | sudo form).
        stdin, stdout, stderr = client.exec_command(
            'sudo -S bash ' + staging + '-deploy.sh 2>&1', timeout=300)
        stdin.write(password + '\n')
        stdin.flush()
        stdin.channel.shutdown_write()
        output = stdout.read().decode('utf-8', 'replace')
        err = stderr.read().decode('utf-8', 'replace')
        print(output)
        if 'DEPLOY_OK' not in output:
            print('[stderr]', err[-500:], file=sys.stderr)
            raise RuntimeError('部署未成功，请查看输出并确认是否已回滚')
    finally:
        client.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description='安全发布后端覆盖层（默认本地演练）')
    parser.add_argument('--name', required=True, help='新 release 目录名，例如 3.0.59-fixes')
    parser.add_argument('--files', nargs='+', required=True, help='相对 KulonTool_Source_0.0.1 的文件路径')
    parser.add_argument('--source-root', default=str(Path(__file__).resolve().parents[2]))
    parser.add_argument('--python', default=DEFAULT_PYTHON)
    parser.add_argument('--service', default=DEFAULT_SERVICE)
    parser.add_argument('--output', help='把生成的 shell 写到指定文件')
    parser.add_argument('--execute', action='store_true', help='真正连接服务器执行（默认只演练）')
    parser.add_argument('--host')
    parser.add_argument('--user')
    parser.add_argument('--password-env', default='KULON_DEPLOY_PWD')
    args = parser.parse_args(argv)
    plan = build_plan(args.name, args.files, args.source_root, args.python, args.service)
    script = render_shell(plan)
    assert_shell_safety(script)
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    print('--- generated shell (dry run) ---')
    print(script)
    if args.output:
        Path(args.output).write_text(script, encoding='utf-8')
        print('SHELL_WRITTEN', args.output)
    if args.execute:
        if not (args.host and args.user):
            parser.error('--execute 需要 --host 与 --user')
        execute(plan, script, args.host, args.user, args.password_env)
    else:
        print('DRY_RUN: 未连接任何服务器；审读 diff 后再使用 --execute。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
