"""One versioned policy document: departments, feature grants and membership.

No account rewrite or default assignment is performed. Import only in service
mode; all callers supply freshly loaded accounts and hold the authority lock.
"""
from copy import deepcopy
from hashlib import sha256
import json
import re
from uuid import uuid4

from core.module_catalog import MODULE_ID_PATTERN, REGISTRY
from core.permissions import get_all_permission_keys, PERMISSION_GROUPS, DELIVERY_CORE_PERMISSIONS
from utils import json_storage as storage

BASE = frozenset({'tab.settings', 'settings.change_password', 'settings.output_dir'})
INACTIVE = frozenset({'client.add', 'client.delete', 'client.save_local', 'client.view_all',
    'doc.view_all', 'freight.view_all', 'settings.user_management', 'settings.dropdown_options',
    'settings.customs_defaults', 'tab.customs', 'customs.generate', 'tab.doc_center',
    'settings.banks', 'settings.theme', 'product.modify', 'quote.export_pdf', 'client.import_pi'})
FEATURES = frozenset(key for key in get_all_permission_keys()
                     if key not in INACTIVE and not key.startswith('doc.')) | {'freight.inquiry'}
LABELS = [{'key': key, 'name': label, 'group': group, 'required': key in BASE}
          for group, entries in PERMISSION_GROUPS for key, label, _ in entries if key in FEATURES]
LABELS.append({'key': 'freight.inquiry', 'name': '发起运费询价', 'group': '运费 / 物流', 'required': False})
SALES = sorted((DELIVERY_CORE_PERMISSIONS | {'product.add_packing'}) & FEATURES)
MODULE_FEATURES = {item['permission'] for item in REGISTRY.values()}
EMPLOYEE_FEATURES = FEATURES - BASE - MODULE_FEATURES
EMPLOYEE_MODULES = {key for key, item in REGISTRY.items() if item['permission'] in FEATURES - BASE}


def empty_policy():
    return {'schema_version': 1, 'departments': [
        {'id': 'sales', 'name': '业务部', 'enabled': True, 'permissions': SALES.copy()},
        {'id': 'marketing', 'name': '市场部', 'enabled': True, 'permissions': []},
        {'id': 'hr', 'name': '人事部', 'enabled': True, 'permissions': []}], 'assignments': {}}


def validate(document, users=None):
    if not isinstance(document, dict) or set(document) != {'schema_version', 'departments', 'assignments'}:
        raise ValueError('部门配置字段无效')
    if type(document['schema_version']) is not int or document['schema_version'] != 1:
        raise ValueError('不支持的部门配置格式')
    rows, members = document['departments'], document['assignments']
    if not isinstance(rows, list) or len(rows) > 64 or not isinstance(members, dict) or len(members) > 10000:
        raise ValueError('部门或成员数量/格式无效')
    identifiers, names = set(), set()
    for row in rows:
        if not isinstance(row, dict) or set(row) - {'module_access'} != {'id', 'name', 'enabled', 'permissions'}:
            raise ValueError('部门字段无效')
        key, name, permissions = row['id'], row['name'], row['permissions']
        if not isinstance(key, str) or not re.fullmatch(r'[a-z0-9_-]{1,64}', key) or key in identifiers:
            raise ValueError('部门标识无效或重复')
        if not isinstance(name, str) or not name.strip() or name != name.strip() or len(name) > 64 or any(ord(c) < 32 for c in name):
            raise ValueError('部门名称无效')
        if name.casefold() in names or type(row['enabled']) is not bool:
            raise ValueError('部门名称重复或启用状态无效')
        if not isinstance(permissions, list) or any(not isinstance(p, str) or p not in FEATURES for p in permissions) or len(set(permissions)) != len(permissions):
            raise ValueError('部门功能权限无效，不能授予管理员或数据范围权限')
        module_access = row.get('module_access', {})
        if (not isinstance(module_access, dict) or len(module_access) > 256
                or any(not isinstance(mid, str) or not re.fullmatch(MODULE_ID_PATTERN, mid)
                       or len(mid) > 100 or type(enabled) is not bool for mid, enabled in module_access.items())):
            raise ValueError('模块访问权限无效')
        identifiers.add(key); names.add(name.casefold())
    known = {u['username'].casefold() for u in users} if users is not None else None
    for username, department in members.items():
        if (not isinstance(username, str) or not username or username != username.strip().casefold()
                or len(username) > 64 or not isinstance(department, str) or department not in identifiers
                or (known is not None and username not in known)):
            raise ValueError('人员或所属部门无效，请刷新人员列表')


class DepartmentStore:
    def __init__(self, data):
        self.filename = data / 'departments.json'
        self.employee_filename = data / 'employee-desktop-access.json'

    def _employee_rules(self):
        rules = storage.load_json_data(self.employee_filename, {})
        if not getattr(rules, '_json_writable', False):
            raise ValueError('员工桌面权限配置不可读')
        return rules

    @staticmethod
    def _validate_overrides(value):
        if not isinstance(value, dict) or set(value) != {'modules', 'features'}:
            raise ValueError('员工桌面权限字段无效')
        for key, possible in (('modules', EMPLOYEE_MODULES), ('features', EMPLOYEE_FEATURES)):
            entries = value[key]
            if not isinstance(entries, dict) or any(item not in possible or type(allowed) is not bool for item, allowed in entries.items()):
                raise ValueError('员工桌面权限包含无效或不可覆盖的设置')

    def describe_employee(self, user):
        rules = self._employee_rules()
        document = self.load()
        personal = rules.get(user.get('account_id'), {'modules': {}, 'features': {}})
        self._validate_overrides(personal)
        baseline = self._apply(user, document, {'modules': {}, 'features': {}})
        effective = self._apply(user, document, personal)
        editable = bool(user.get('role') != 'admin' and user.get('enabled'))
        return {
            'revision': rules._json_version, 'department_name': baseline['department_name'], 'editable': editable,
            'department_enabled': baseline['department_enabled'], 'overrides': personal,
            'modules': [
                {'id': key, 'label': REGISTRY[key]['title'], 'default_allowed': bool(baseline.get('module_access', {}).get(key)),
                 'effective': bool(effective.get('module_access', {}).get(key)) or user.get('role') == 'admin'}
                for key in REGISTRY if key in EMPLOYEE_MODULES
            ],
            'features': [
                {'id': item['key'], 'label': item['name'], 'default_allowed': item['key'] in baseline.get('permissions', ()),
                 'effective': item['key'] in effective.get('permissions', ()) or user.get('role') == 'admin'}
                for item in LABELS if item['key'] in EMPLOYEE_FEATURES
            ],
        }

    def save_employee(self, user, revision, value):
        if not user.get('enabled') or user.get('role') == 'admin':
            raise ValueError('只可为已启用的普通员工配置个人桌面权限')
        self._validate_overrides(value)
        rules = self._employee_rules()
        if revision != rules._json_version:
            raise ValueError('员工桌面权限已有更新，请刷新后重试')
        if any(value.values()):
            if not user.get('account_id'):
                from core import auth
                users = auth.load_users()
                target = next((row for row in users if row['username'].casefold() == user['username'].casefold()), None)
                if not target or not target.get('enabled') or target.get('role') == 'admin':
                    raise ValueError('员工账号已变更，请刷新后重试')
                if not target.get('account_id'):
                    target['account_id'] = uuid4().hex
                    if not auth.save_users(users):
                        raise ValueError('员工账号标识保存失败，请刷新后重试')
                user = target
            rules[user['account_id']] = value
        else:
            rules.pop(user.get('account_id'), None)
        if not storage.save_json_data(self.employee_filename, rules):
            raise ValueError('员工桌面权限保存未确认，请刷新核对')
        return self.describe_employee(user)

    def load(self):
        document = storage.load_json_data(self.filename, empty_policy())
        if not getattr(document, '_json_writable', False):
            raise ValueError('部门配置不可读，保留原件并联系维护人员')
        validate(document)
        return document

    def read(self):
        document = self.load()
        return {'document': dict(document), 'revision': document._json_version, 'features': deepcopy(LABELS),
                'module_access_supported': True}

    def save(self, body, users):
        document = self.load()
        if body.get('revision', object()) != document._json_version:
            raise ValueError('部门配置已变更，请刷新后重试')
        incoming = deepcopy(body.get('document'))
        validate(incoming, users)
        remaining = {row['id'] for row in incoming['departments']}
        if any(value not in remaining for value in document['assignments'].values()):
            raise ValueError('部门仍有关联人员，请先转移或解除分配，再删除部门')
        document.clear(); document.update(incoming)
        if not storage.save_json_data(self.filename, document):
            raise ValueError('部门保存未确认，请刷新核对，不要覆盖其他管理员的修改')
        return {'revision': document._json_version}

    def apply(self, user):
        document = self.load() if user.get('role') != 'admin' else {}
        personal = self._employee_rules().get(user.get('account_id'), {'modules': {}, 'features': {}}) if document else {'modules': {}, 'features': {}}
        self._validate_overrides(personal)
        return self._apply(user, document, personal)

    def _apply(self, user, document, personal):
        result = deepcopy(user)
        result['department_managed'] = True
        if user.get('role') == 'admin':
            result.update(department_id='', department_name='管理员', department_enabled=True)
            return result
        key = document['assignments'].get(user['username'].casefold(), '')
        department = next((row for row in document['departments'] if row['id'] == key), None)
        # Customer data scope is retained on the individual account, never
        # widened by a department feature checkbox.
        scope = {'client.view_all'} & set(user.get('permissions') or [])
        enabled = bool(department and department['enabled'])
        grants = set(department['permissions']) if enabled else set()
        # Existing grants remain the defaults. Overrides split modules sharing a
        # permission while retaining the backing permission for enabled siblings.
        overrides = {mid: allowed and enabled for mid, allowed in department.get('module_access', {}).items()} if department else {}
        module_access = dict(overrides)
        effective = grants.copy()
        for mid, manifest in REGISTRY.items():
            permission = manifest['permission']
            if permission not in FEATURES or permission in BASE:
                continue
            effective.discard(permission)
            allowed = overrides.get(mid, permission in grants)
            module_access[mid] = personal['modules'].get(mid, allowed) if enabled else False
        effective.update(manifest['permission'] for mid, manifest in REGISTRY.items()
                         if module_access.get(mid) and manifest['permission'] in FEATURES)
        if enabled:
            for feature, allowed in personal['features'].items():
                if allowed:
                    effective.add(feature)
                else:
                    effective.discard(feature)
        revision = document._json_version
        if any(personal.values()):
            digest = sha256(json.dumps(personal, sort_keys=True).encode()).hexdigest()[:16]
            revision = f'{revision}:{digest}'
        result.update(permissions=sorted(BASE | scope | effective), module_access=module_access, department_id=key,
                      department_name=department['name'] if department else '未分配',
                      department_enabled=enabled,
                      department_revision=revision)
        return result


def can_read_collection(checker, kind):
    if kind == 'config':
        return True  # Personal settings bootstrap; sensitive sections are removed.
    if kind in ('quotations', 'orders'):
        # Existing local filename guards and quote->PI/CI workflows inspect
        # both kinds of the caller's own history. No write right is implied.
        return checker.can_any('tab.quote', 'tab.pi', 'tab.cipl')
    if kind == 'products':
        return checker.can_any('tab.quote', 'tab.pi', 'tab.cipl', 'tab.calc', 'tab.search',
                               'product.modify', 'product.add_packing')
    if kind == 'rates':
        return checker.can_any('tab.quote', 'tab.pi', 'tab.cipl', 'tab.calc',
                               'freight.inquiry', 'freight.edit_rates')
    if kind == 'freight':
        return checker.can_any('freight.inquiry', 'freight.fill_quote')
    return False
