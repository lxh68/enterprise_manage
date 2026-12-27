"""Start the existing Controlled Service with isolated local development data."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))

from controlled.server_config import MARKER, prepare_root, configure_environment

DEFAULT_ROOT = SOURCE.parent / 'docs' / 'handover-audit' / 'stage3-workspace' / 'procurement-local-dev'


def local_feishu_sender(owner_id, recipient, executable, profile):
    from modules.logistics.feedback import MOBILE_LOOKUP, employee_recipient, personal_recipient

    command = [executable]
    if profile:
        command.extend(('--profile', profile))

    def lookup_mobile(mobile):
        try:
            result = subprocess.run(
                [*command, 'api', 'POST', '/open-apis/' + MOBILE_LOOKUP, '--as', 'bot',
                 '--params', '{"user_id_type":"open_id"}', '--data', '-'],
                input=json.dumps({'mobiles': [mobile]}), capture_output=True, encoding='utf-8',
                timeout=20, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            response = json.loads((result.stderr or result.stdout) if result.returncode else result.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            raise ValueError('未发送：飞书测试应用未能按手机号查找员工') from None
        if result.returncode:
            error = response.get('error') if isinstance(response, dict) else None
            if isinstance(error, dict) and error.get('code') == 99991672:
                raise ValueError('未发送：飞书测试应用需要开通“通过手机号或邮箱获取用户 ID”权限')
            raise ValueError('未发送：飞书测试应用未能按手机号查找员工')
        return response.get('data') if isinstance(response, dict) else None

    def send(owner, version, text):
        target = employee_recipient(owner)
        if target is None and owner == owner_id:
            target = recipient
        if not target:
            raise ValueError('未发送：该业务员账号尚未绑定飞书收件人')
        recipient_type, target = personal_recipient(target, lookup_mobile)
        if recipient_type == 'open_id':
            args = ['im', '+messages-send', '--as', 'bot', '--user-id', target,
                    '--idempotency-key', version, '--text', '-']
            payload = text
        else:
            args = ['api', 'POST', '/open-apis/im/v1/messages', '--as', 'bot',
                    '--params', '{"receive_id_type":"email"}', '--data', '-']
            payload = json.dumps({'receive_id': target, 'msg_type': 'text', 'uuid': version,
                                  'content': json.dumps({'text': text}, ensure_ascii=False)}, ensure_ascii=False)
        try:
            result = subprocess.run(
                [*command, *args], input=payload, capture_output=True, encoding='utf-8', timeout=20,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if result.returncode:
                error = json.loads(result.stderr).get('error', {})
                code = error.get('code')
                raise ValueError(f'飞书测试应用发送失败（{code}）' if isinstance(code, int) else '飞书测试应用发送失败')
            response = json.loads(result.stdout)
            receipt = response.get('data', {}).get('message_id')
            if response.get('ok') and receipt:
                return receipt
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            pass
        raise ValueError('未取得飞书消息回执，请核对后重试')
    return send


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=DEFAULT_ROOT)
    parser.add_argument('--port', type=int, default=18765)
    parser.add_argument('--enable-logistics', action='store_true', help='Enable logistics in this isolated development root')
    parser.add_argument('--test-procurement-access', action='store_true', help='Enforce the separate procurement access rules in this isolated root')
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_relative_to((SOURCE.parent / 'docs' / 'handover-audit' / 'stage3-workspace').resolve()):
        parser.error('Development data must stay inside the ignored stage3-workspace directory')
    if not 1024 <= args.port <= 65535:
        parser.error('Port must be between 1024 and 65535')

    first_start = not (root / MARKER).exists()
    prepare_root(root, initialize=first_start)
    configure_environment(root)
    from core import auth
    from utils.json_storage import file_lock
    from controlled.authority import Authority
    from controlled.service_http import make_service_server
    from modules.procurement.order_sync import scheduled_order_import

    with file_lock(root / 'state' / 'service-process', timeout=0):
        if first_start:
            if not auth.ensure_default_admins():
                raise RuntimeError('Local development account initialization failed')
            password = secrets.token_urlsafe(18)
            ok, _ = auth.initialize_admin_password(password)
            if not ok:
                raise RuntimeError('Local development Admin password initialization failed')
            credentials = root / 'LOCAL-DEV-LOGIN.txt'
            credentials.write_text('Username: Admin\nPassword: ' + password + '\n', encoding='utf-8')
        if auth.admin_setup_status() != 'ready':
            raise RuntimeError('Local development account is not ready')
        authority = Authority(local_documents=True, department_access=True)
        authority._procurement().rules.active = args.test_procurement_access
        if args.enable_logistics:
            from modules.logistics.domain import PAGES
            from modules.procurement.repository import BusinessRepository

            if sys.platform == 'win32' and root.name == 'logistics-p0-local-dev':
                from modules.logistics.workbench import LogisticsWorkbench
                from modules.logistics.domain import owner_identity
                from logistics_live_products import LogisticsLiveProducts

                live_references = LogisticsLiveProducts(authority.product_service, root, authority._logistics_customers)
                sender = None
                binding_file = root / 'state' / 'logistics-feishu-test.json'
                binding = json.loads(binding_file.read_text(encoding='utf-8-sig')) if binding_file.is_file() else {}
                recipient = os.environ.get('KULON_DEV_FEISHU_TEST_OPEN_ID') or binding.get('open_id')
                if recipient:
                    account = auth.get_user('logistics_sales_demo')
                    executable = os.environ.get('KULON_DEV_FEISHU_CLI') or binding.get('executable')
                    if not account or not executable:
                        raise RuntimeError('测试飞书通知需要本地测试业务员和已配置的 CLI')
                    profile = os.environ.get('KULON_DEV_FEISHU_PROFILE') or binding.get('profile')
                    sender = local_feishu_sender(owner_identity(account), recipient, executable, profile)
                authority._logistics_workbench = LogisticsWorkbench(
                    authority.data, live_references, live_references.customers, feedback_sender=sender)

            BusinessRepository(authority.data).schema_version()
            departments = authority.departments.read()
            if departments['revision'] is None:
                authority.departments.save(departments, auth.load_users())
            catalog = authority.module_catalog.read()
            logistics_ids = {'logistics.' + page for page in PAGES}
            rows = [row for row in catalog['document']['modules'] if row['id'] in logistics_ids]
            if any(row['status'] != 'enabled' for row in rows):
                for row in rows:
                    row['status'] = 'enabled'
                authority.module_catalog.save(catalog)
        with make_service_server(authority, port=args.port) as server, scheduled_order_import(authority._procurement()):
            print(f'DEV_SERVICE_READY http://127.0.0.1:{args.port}/v1/call', flush=True)
            print(f'DEV_LOGIN_FILE {root / "LOCAL-DEV-LOGIN.txt"}', flush=True)
            try:
                server.serve_forever(poll_interval=0.1)
            except KeyboardInterrupt:
                pass


if __name__ == '__main__':
    main()
