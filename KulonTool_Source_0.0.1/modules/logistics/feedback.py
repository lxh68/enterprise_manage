"""Deliver a committed customer-facing quotation to its originating salesperson."""
import json
import os
import re
import time

import requests
from core import auth

from .dispatch import Conflict
from .domain import owner_identity


def employee_recipient(owner_id):
    account = next((user for user in auth.load_users() if owner_identity(user) == owner_id), None)
    if not account or not account.get('enabled'):
        return ''
    return account.get('feishu_account')


MOBILE_LOOKUP = 'contact/v3/users/batch_get_id'


def personal_recipient(account, lookup_mobile):
    if account.startswith('ou_'):
        return 'open_id', account
    if '@' in account:
        return 'email', account
    if not re.fullmatch(r'1[3-9][0-9]{9}|\+[1-9][0-9]{6,14}', account):
        raise ValueError('未发送：该员工的飞书手机号格式无效')
    data = lookup_mobile(account)
    users = data.get('user_list') if isinstance(data, dict) else None
    if isinstance(users, list) and len(users) == 1 and isinstance(users[0], dict):
        open_id = users[0].get('user_id')
        if isinstance(open_id, str) and re.fullmatch(r'ou_[a-zA-Z0-9]+', open_id):
            return 'open_id', open_id
    raise ValueError('未发送：未找到该手机号对应的飞书用户，请核对手机号和应用通讯录范围')


def send(owner_id, version_id, text):
    app = os.environ.get('KULON_FEISHU_APP_ID')
    secret = os.environ.get('KULON_FEISHU_APP_SECRET')
    if not app or not secret:
        raise ValueError('未发送：受控服务尚未配置飞书应用')
    recipient = employee_recipient(owner_id)
    if recipient is None:
        try:
            recipients = json.loads(os.environ.get('KULON_FEISHU_SALES_OPEN_IDS', '{}'))
        except ValueError:
            raise ValueError('未发送：飞书收件人配置无效') from None
        recipient = recipients.get(owner_id) if isinstance(recipients, dict) else None
    if not isinstance(recipient, str) or not recipient:
        raise ValueError('未发送：该业务员账号尚未绑定飞书收件人')

    def post(path, body, headers=None):
        try:
            response = requests.post('https://open.feishu.cn/open-apis/' + path, json=body,
                                     headers=headers, timeout=(3, 7), allow_redirects=False)
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError
        except (requests.RequestException, ValueError):
            raise ValueError('未取得飞书回执，请核对后重试') from None
        if response.status_code != 200 or data.get('code') != 0:
            raise ValueError(f"飞书请求失败（{data.get('code') or response.status_code}）")
        return data

    token = post('auth/v3/tenant_access_token/internal', {'app_id': app, 'app_secret': secret}).get('tenant_access_token')
    if not token:
        raise ValueError('未发送：飞书应用认证失败')
    headers = {'Authorization': 'Bearer ' + token}

    def lookup_mobile(mobile):
        return post(MOBILE_LOOKUP + '?user_id_type=open_id', {'mobiles': [mobile]}, headers).get('data')

    recipient_type, recipient = personal_recipient(recipient, lookup_mobile)
    result = post('im/v1/messages?receive_id_type=' + recipient_type, {
        'receive_id': recipient, 'msg_type': 'text', 'content': json.dumps({'text': text}, ensure_ascii=False),
        'uuid': version_id,
    }, headers)
    receipt = (result.get('data') or {}).get('message_id')
    if not receipt:
        raise ValueError('未取得飞书消息回执，请核对后重试')
    return receipt


def deliver(repository, inquiry_id, version_id, sender=None):
    with repository.connect(write=True) as db:
        row = db.execute('''SELECT n.* FROM logistics_feedback_notifications n
            WHERE version_id=(SELECT id FROM logistics_quote_versions WHERE inquiry_id=? ORDER BY version DESC LIMIT 1)
            AND version_id=?''', (inquiry_id, version_id)).fetchone()
        if not row:
            raise Conflict('该反馈版本已更新或没有待发送的飞书通知')
        attempt = time.time()
        if row['status'] == 'sent' or (row['status'] == 'sending' and attempt - row['attempt'] < 60):
            return
        db.execute("UPDATE logistics_feedback_notifications SET status='sending', error='正在发送', attempt=? WHERE version_id=?",
                   (attempt, version_id))
    try:
        receipt = (sender or send)(row['owner_id'], version_id, row['text'])
        status, error = 'sent', ''
    except ValueError as exc:
        receipt, status, error = '', 'failed', str(exc)
    with repository.connect(write=True) as db:
        db.execute('UPDATE logistics_feedback_notifications SET status=?, error=?, message_id=? WHERE version_id=? AND attempt=?',
                   (status, error, receipt, version_id, attempt))
