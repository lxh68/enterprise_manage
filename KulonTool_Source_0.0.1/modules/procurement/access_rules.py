"""Versioned procurement authorization rules for the isolated trial."""
from decimal import Decimal
import re

from utils import json_storage as storage


ACTIONS = ('review_purchase', 'review_payment', 'pay')


def _minor(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,2})?', value):
        raise ValueError('金额须为非负数字，最多两位小数')
    return int(Decimal(value) * 100)


def permits(rules, action, currency, amount):
    return any(rule['action'] == action and rule['currency'] == currency
               and _minor(rule['minimum']) <= amount
               and (not rule['maximum'] or amount <= _minor(rule['maximum']))
               for rule in rules)


class AccessRules:
    def __init__(self, data):
        self.filename = data / 'procurement-access-rules.json'
        self.active = False

    def load(self):
        document = storage.load_json_data(self.filename, {'rules': []})
        if not getattr(document, '_json_writable', False) or not isinstance(document.get('rules'), list):
            raise ValueError('采购权限规则不可读取')
        return document

    def read(self):
        document = self.load()
        return {'active': self.active, 'revision': document._json_version,
                'rules': [{key: value for key, value in row.items() if key != 'account_id'} for row in document['rules']]}

    def save(self, body, accounts):
        if set(body) != {'revision', 'rules'}:
            raise ValueError('采购权限配置参数无效')
        document = self.load()
        if body['revision'] != document._json_version:
            raise ValueError('规则已被修改，请刷新后重试')
        rows = body['rules']
        if not isinstance(rows, list) or len(rows) > 500:
            raise ValueError('采购权限规则数量无效')
        enabled = {user['username'].casefold(): user for user in accounts if user.get('enabled') and user.get('account_id')}
        normalized = []
        for row in rows:
            if not isinstance(row, dict) or set(row) != {'username', 'action', 'currency', 'minimum', 'maximum'}:
                raise ValueError('规则字段无效')
            if not isinstance(row['username'], str) or row['action'] not in ACTIONS or row['currency'] not in ('CNY', 'USD'):
                raise ValueError('请选择有效员工、权限及币种')
            user = enabled.get(row['username'].strip().casefold())
            if not user:
                raise ValueError('规则仅可绑定具备固定账号标识的启用员工')
            minimum = _minor(row['minimum'])
            if row['maximum'] != '' and _minor(row['maximum']) < minimum:
                raise ValueError('金额上限不得小于下限')
            normalized.append({**row, 'username': user['username'], 'account_id': user['account_id']})
        if len({tuple(sorted(row.items())) for row in normalized}) != len(normalized):
            raise ValueError('存在重复的采购权限规则')
        document['rules'] = normalized
        if not storage.save_json_data(self.filename, document):
            raise ValueError('采购权限规则未保存，请刷新后重试')
        return self.read()

    def for_account(self, account_id):
        if not self.active:
            return None
        return [row for row in self.load()['rules'] if account_id and row['account_id'] == account_id]
