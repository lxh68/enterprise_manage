"""Build and run the local logistics desktop, service and Admin workspace."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
import webbrowser


SOURCE = Path(__file__).resolve().parents[1]
ADMIN = SOURCE.parents[1] / 'KULON_Admin'
ROOT = SOURCE.parent / 'docs/handover-audit/stage3-workspace/logistics-p0-local-dev'
TOOL_PORT, ADMIN_PORT = 18767, 8001
TOOL_URL = f'http://127.0.0.1:{TOOL_PORT}/v1/call'
ADMIN_URL = f'http://localhost:{ADMIN_PORT}'
HTTP = build_opener(ProxyHandler({}))

ADMIN_BOOTSTRAP = '''
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session
from backend.cli import init_admin
from backend.config import Settings
from backend.models import EmployeePageAccess, make_engine

url = Settings(_env_file=None).database_url
config = Config('alembic.ini')
config.set_main_option('sqlalchemy.url', url.replace('%', '%%'))
command.upgrade(config, 'head')
engine = make_engine(url)
try:
    with Session(engine) as db:
        employee = init_admin(db, name='Admin')
        db.merge(EmployeePageAccess(employee_id=employee.id, page='logistics', allowed=True))
        db.commit()
finally:
    engine.dispose()
'''
ADMIN_SERVER = '''
import sys
import uvicorn
from backend.config import Settings
from backend.main import create_app

uvicorn.run(create_app(Settings(_env_file=None)), host='127.0.0.1', port=int(sys.argv[1]))
'''


def post(url, payload, headers=None):
    request = Request(url, json.dumps(payload).encode(),
                      {'Content-Type': 'application/json', **(headers or {})})
    with HTTP.open(request, timeout=3) as response:
        return json.load(response)


def wait_for(process, probe, name):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f'{name}启动失败，退出码 {process.returncode}')
        try:
            if probe():
                return
        except URLError:
            pass
        time.sleep(.25)
    raise RuntimeError(f'{name}启动超时')


def stop(process):
    if process.poll() is None:
        if os.name == 'nt':
            # A Windows venv starts a redirector which owns the listening interpreter.
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        else:
            process.terminate()
        process.wait(timeout=10)


def start(stack, command, **kwargs):
    process = subprocess.Popen(command, **kwargs)
    stack.callback(stop, process)
    return process


def assert_ports_free():
    for port in (TOOL_PORT, ADMIN_PORT):
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1', port)) == 0:
                raise RuntimeError(f'本地端口 {port} 已被占用，请先关闭占用该端口的启动窗口')


def build_frontends():
    npm = shutil.which('npm.cmd')
    if not npm:
        raise RuntimeError('找不到 npm.cmd，请安装 Node.js 后重试')
    for project in (SOURCE / 'modules/procurement/frontend', SOURCE / 'modules/logistics/frontend', ADMIN / 'frontend'):
        if not (project / 'node_modules/.bin/vue-tsc.cmd').is_file():
            subprocess.run([npm, 'ci'], cwd=project, check=True)
        subprocess.run([npm, 'run', 'build'], cwd=project, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Verify both services and exit without opening windows')
    parser.add_argument('--skip-build', action='store_true', help='Use the last successful frontend builds')
    parser.add_argument('--logistics-profile', choices=('buyer', 'sales'), help='Open the desktop with a local role account')
    args = parser.parse_args()
    admin_python = ADMIN / '.venv/Scripts/python.exe'
    if not admin_python.is_file():
        raise RuntimeError('找不到 KULON Admin 的 .venv/Scripts/python.exe')
    assert_ports_free()
    if not args.skip_build:
        build_frontends()
    for dist in (SOURCE / 'modules/logistics/web/dist', ADMIN / 'frontend/dist'):
        if not (dist / 'index.html').is_file():
            raise RuntimeError(f'缺少前端构建产物 {dist}')

    tool_env = {key: value for key, value in os.environ.items() if not key.startswith('KULONTOOL_')}
    tool_env.update(PYTHONUTF8='1', KULONTOOL_LOCAL_DEV_INSTANCE='logistics')
    deps = SOURCE.parent / '.tmp_test_deps'
    if deps.is_dir():
        tool_env['PYTHONPATH'] = str(deps)
    else:
        tool_env.pop('PYTHONPATH', None)
    admin_env = {key: value for key, value in tool_env.items()
                 if not key.startswith(('ADMIN_', 'FUMENG_')) and key != 'PYTHONPATH'}
    admin_env.update(
        ADMIN_RUNTIME_MODE='server', ADMIN_DEMO='true', ADMIN_COOKIE_SECURE='false',
        ADMIN_ORIGIN=ADMIN_URL, ADMIN_UPSTREAM_URL=f'http://127.0.0.1:{TOOL_PORT}',
        ADMIN_DATABASE_URL='sqlite:///' + (ROOT / 'data/logistics-admin.sqlite3').as_posix(),
    )

    credentials = ROOT / 'LOCAL-DEV-LOGIN.txt'
    dev_args = ['--root', str(ROOT), '--port', str(TOOL_PORT)]
    with ExitStack() as stack:
        assert_ports_free()
        service = start(stack, [sys.executable, '-B', str(SOURCE / 'tools/run_procurement_dev_service.py'),
                                *dev_args, '--enable-logistics'], cwd=SOURCE, env=tool_env)
        wait_for(service, lambda: post(TOOL_URL, {'operation': 'status', 'body': {}})['ok'], '本地业务服务')
        subprocess.run([str(admin_python), '-B', '-c', ADMIN_BOOTSTRAP], cwd=ADMIN, env=admin_env, check=True)
        admin = start(stack, [str(admin_python), '-B', '-c', ADMIN_SERVER, str(ADMIN_PORT)], cwd=ADMIN, env=admin_env)

        def admin_ready():
            with HTTP.open(ADMIN_URL + '/logistics', timeout=3) as response:
                return response.headers.get_content_type() == 'text/html'

        wait_for(admin, admin_ready, 'KULON Admin')
        login = {}
        for line in credentials.read_text(encoding='utf-8').splitlines():
            key, _, value = line.partition(': ')
            if key in ('Username', 'Password') and value:
                login[key.lower()] = value
        if login.keys() != {'username', 'password'}:
            raise RuntimeError(f'本地测试账号文件内容不完整 {credentials}')
        print(f'物流服务 {TOOL_URL}\nAdmin {ADMIN_URL}/logistics\n本地测试账号 {login["username"]}', flush=True)
        if args.check:
            token = post(TOOL_URL, {'operation': 'login', 'body': login})['result']['token']
            headers = {'Authorization': 'Bearer ' + token}
            for page in ('quotation', 'shipment', 'receiving', 'documents', 'tracking', 'expenses', 'statistics'):
                result = post(TOOL_URL, {'operation': 'logistics.info', 'body': {'page': page}}, headers)
                if not result['ok'] or result['result']['page'] != page:
                    raise RuntimeError(f'物流页面未就绪 {page}')
            try:
                account = post(ADMIN_URL + '/api/auth/login', login, {'Origin': ADMIN_URL})
            except HTTPError as error:
                detail = json.load(error).get('detail')
                raise RuntimeError(f'Admin 登录检查失败，HTTP {error.code}，{detail}') from error
            if 'logistics' not in account['pages']:
                raise RuntimeError('Admin 测试账号缺少物流权限')
            print('通过检查：物流页面接口、独立数据库、Admin 登录及物流授权。', flush=True)
            return 0

        form_data = json.dumps(login).encode('ascii')
        client_args = [sys.executable, '-B', str(SOURCE / 'tools/run_procurement_dev_client.py'), *dev_args]
        if args.logistics_profile:
            client = start(stack, [*client_args, '--logistics-profile', args.logistics_profile], cwd=SOURCE, env=tool_env)
        else:
            client = start(stack, [*client_args, '--prefill-stdin'], cwd=SOURCE, env=tool_env, stdin=subprocess.PIPE)
            with client.stdin as pipe:
                pipe.write(form_data)
        browser = subprocess.run([str(admin_python), '-B', str(ADMIN / 'tools/open_local_admin.py'), '--logistics'],
                                 cwd=ADMIN, env=admin_env, input=form_data)
        if browser.returncode:
            webbrowser.open(ADMIN_URL + '/logistics')
            print(f'浏览器未能自动填写时，可从 {credentials} 读取本地测试账号。', flush=True)
        print('关闭桌面客户端即可结束本次物流联调。', flush=True)
        while client.poll() is None:
            if service.poll() is not None or admin.poll() is not None:
                raise RuntimeError('本地测试服务已退出，请查看上方日志')
            time.sleep(.5)
        return client.returncode


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        print(f'启动失败：{error}', file=sys.stderr)
        raise SystemExit(1)
