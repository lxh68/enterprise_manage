"""Shared module identities and catalog contract. No UI imports or remote code."""
from copy import deepcopy
import base64
import re
import struct
import zlib

SCHEMA_VERSION = 1
STATES = ('enabled', 'development', 'maintenance', 'disabled')
ICONS = ('document', 'boxes', 'calculator', 'search', 'rates')
MAX_ICON_BYTES = 16 * 1024


def valid_icon(value):
    if value in ICONS:
        return True
    if not isinstance(value, str) or not value.startswith('data:image/png;base64,') or len(value) > 4 * MAX_ICON_BYTES // 3 + 32:
        return False
    try:
        raw = base64.b64decode(value.partition(',')[2], validate=True)
        if len(raw) > MAX_ICON_BYTES or not raw.startswith(b'\x89PNG\r\n\x1a\n'):
            return False
        position, seen_header, seen_image, seen_end = 8, False, False, False
        compressed = bytearray()
        while position + 12 <= len(raw):
            length = struct.unpack_from('>I', raw, position)[0]
            end = position + 12 + length
            if end > len(raw):
                return False
            kind = raw[position + 4:position + 8]
            chunk = raw[position + 8:end - 4]
            if zlib.crc32(kind + chunk) != struct.unpack_from('>I', raw, end - 4)[0]:
                return False
            if not seen_header:
                if kind != b'IHDR' or length != 13:
                    return False
                width, height = struct.unpack_from('>II', chunk)
                if not (0 < width <= 128 and 0 < height <= 128):
                    return False
                seen_header = True
            elif kind == b'IDAT':
                compressed.extend(chunk)
                seen_image = True
            elif kind == b'IEND':
                seen_end = length == 0 and end == len(raw)
                break
            position = end
        if not (seen_header and seen_image and seen_end):
            return False
        decoder = zlib.decompressobj()
        decoded = decoder.decompress(bytes(compressed), 128 * 128 * 8 + 1)
        return len(decoded) <= 128 * 128 * 8 and decoder.eof
    except (ValueError, OSError, struct.error, zlib.error, base64.binascii.Error):
        return False
# Installed module registration is code-reviewed and shipped with KT.
# module id, canonical page title, existing permission, module version
from modules.logistics.domain import PAGES as LOGISTICS_PAGES

MODULES = (
    ('documents.quote', '报价单', 'tab.quote', '1.0.0'),
    ('documents.pi', 'PI 形式发票', 'tab.pi', '1.0.0'),
    ('documents.cipl', 'CI & PL', 'tab.cipl', '1.0.0'),
    ('opportunities.home', '商机管理', '', '1.0.0'),
    ('opportunities.follow', '商机跟进', '', '1.0.0'),
    ('marketing.email', '邮件生成器', 'tab.email', '1.0.0'),
    ('marketing.acquisition', '新客开发', 'tab.marketing', '1.0.0'),
    ('marketing.private', '私域客户开发', 'tab.private_development', '1.0.0'),
    ('marketing.customers', '客户管理', '', '1.0.0'),
    ('social.home', '社媒营销', '', '1.0.0'),
    ('shipping.calculator', '运费计算器', 'tab.calc', '1.0.0'),
    ('shipping.rates', '费率维护', 'freight.edit_rates', '1.0.0'),
    ('products.search', '搜索型号', 'tab.search', '1.0.0'),
    ('bulletin.share', '喜报', 'tab.quote', '1.0.0'),
    ('procurement.demands', '采购需求', 'tab.procurement', '1.0.0'),
    ('procurement.summary', '采购需求汇总', 'tab.procurement', '1.0.0'),
    ('procurement.suppliers', '供应商管理', 'tab.procurement', '1.0.0'),
    ('procurement.supplier_lists', '供应商采购清单', 'tab.procurement', '1.0.0'),
    ('procurement.payments', '付款清单', 'tab.procurement', '1.0.0'),
    ('procurement.receipts', '到货与入库', 'tab.procurement', '1.0.0'),
    ('procurement.orders', '销售订单进度', 'tab.procurement', '1.0.0'),
)
MODULES += tuple((f"logistics.{page}", title, "tab.logistics", "1.0.0") for page, title in LOGISTICS_PAGES.items())
REGISTRY = {key: {'id': key, 'title': title, 'permission': permission, 'version': version,
                  'implemented': key not in ('opportunities.home', 'social.home')}
            for key, title, permission, version in MODULES}
from core.extension_modules import manifests as extension_manifests
EXTENSIONS = extension_manifests()
if set(REGISTRY) & set(EXTENSIONS):
    raise ValueError('扩展模块不能覆盖内置模块')
REGISTRY.update(EXTENSIONS)
MODULE_ID_PATTERN = r'[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*){1,3}'


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{1,4}\.\d{1,4}\.\d{1,4}', value):
        raise ValueError('版本号须为数字格式，例如 3.0.50')
    return tuple(int(n) for n in value.split('.'))


def defaults():
    groups = [('business', '业务全流程'), ('opportunities', '商机管理'), ('marketing', '客户营销'),
              ('social', '社媒营销'), ('shipping', '物流出货'), ('purchase', '采购管理'),
              ('products', '产品中心'), ('bulletin', '喜报'), ('logistics', '物流管理')]
    rows = []
    for index, (key, title, _permission, _version) in enumerate(MODULES):
        group = 'business' if key.startswith('documents.') else 'purchase' if key.startswith('procurement.') else key.split('.')[0]
        rows.append({'id': key, 'group_id': group,
                     'name': '功能正在开发中' if key in ('opportunities.home', 'social.home') else '签单分享' if key == 'bulletin.share' else title,
                     'description': '', 'icon': {'products': 'search', 'shipping': 'calculator'}.get(group, 'document'),
                     'order': index, 'status': 'development' if key in ('opportunities.home', 'social.home') else 'enabled',
                     'min_client_version': '3.0.50', 'min_module_version': '1.0.0',
                     'roles': [], 'departments': [], 'accounts': []})
        if group == 'logistics':
            rows[-1]['status'] = 'disabled'
    return {'schema_version': 1, 'groups': [{'id': key, 'name': title, 'icon': 'document', 'order': i, 'enabled': True}
            for i, (key, title) in enumerate(groups)], 'modules': rows}


def validate(document, previous=None):
    if not isinstance(document, dict) or set(document) != {'schema_version', 'groups', 'modules'} or type(document['schema_version']) is not int or document['schema_version'] != 1:
        raise ValueError('功能目录格式无效')
    groups, modules = document['groups'], document['modules']
    if not isinstance(groups, list) or len(groups) > 64 or not isinstance(modules, list) or len(modules) > 256:
        raise ValueError('目录最多64组、256项')
    def text(value, limit, empty=False):
        return isinstance(value, str) and len(value) <= limit and (empty or bool(value.strip())) and value == value.strip() and all(ord(c) >= 32 for c in value)
    group_ids, names = set(), set()
    for row in groups:
        if not isinstance(row, dict) or set(row) != {'id', 'name', 'icon', 'order', 'enabled'}:
            raise ValueError('一级目录字段无效')
        key = row['id']
        if not isinstance(key, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', key) or key in group_ids:
            raise ValueError('一级目录标识无效或重复')
        if not text(row['name'], 64) or row['name'] in names or not valid_icon(row['icon']) or type(row['enabled']) is not bool or type(row['order']) is not int or not 0 <= row['order'] <= 10000:
            raise ValueError('目录名称、图标、排序或状态无效')
        group_ids.add(key); names.add(row['name'])
    ids = set()
    for row in modules:
        fields = {'id', 'group_id', 'name', 'description', 'icon', 'order', 'status', 'min_client_version', 'min_module_version', 'roles', 'departments', 'accounts'}
        if not isinstance(row, dict) or set(row) != fields:
            raise ValueError('模块字段无效，不接受远程脚本、路径或入口地址')
        key = row['id']
        if not isinstance(key, str) or not re.fullmatch(MODULE_ID_PATTERN, key) or len(key) > 100 or key in ids:
            raise ValueError('模块标识无效或重复，例如 hr.performance')
        if not isinstance(row['group_id'], str) or row['group_id'] not in group_ids or not text(row['name'], 64) or not text(row['description'], 240, True) or not valid_icon(row['icon']) or row['status'] not in STATES:
            raise ValueError('模块名称、所属目录、说明或状态无效')
        if type(row['order']) is not int or not 0 <= row['order'] <= 10000:
            raise ValueError('模块排序无效')
        version_tuple(row['min_client_version']); version_tuple(row['min_module_version'])
        for field in ('roles', 'departments', 'accounts'):
            values = row[field]
            if not isinstance(values, list) or len(values) > 1000 or any(not text(v, 64) for v in values) or len(set(values)) != len(values):
                raise ValueError('开放范围无效')
        if set(row['roles']) - {'admin', 'salesperson'}:
            raise ValueError('权限角色无效；岗位范围可通过部门和账号设置')
        if any(v != v.casefold() for v in row['accounts']):
            raise ValueError('账号须使用小写规范标识')
        ids.add(key)
    # Identities cannot be deleted/renamed and silently inherit another module.
    if previous and set(row['id'] for row in previous['modules']) - ids:
        raise ValueError('已有模块标识不可删除或改名，请使用停用状态')


def audience_allowed(row, user):
    return (not row['roles'] or user.get('role') in row['roles']) and (
        not row['departments'] or user.get('department_id') in row['departments']) and (
        not row['accounts'] or str(user.get('username', '')).casefold() in row['accounts'])


def module_access_allowed(module_id, user, can):
    if user.get('role') == 'admin':
        return True
    if user.get('module_access', {}).get(module_id) is False:
        return False
    permission = REGISTRY.get(module_id, {}).get('permission')
    return not permission or can(permission)


def availability(row, client_version, installed=None):
    installed = REGISTRY if installed is None else installed
    if row['status'] == 'disabled': return '已停用'
    if row['status'] == 'development': return '功能正在开发中'
    if row['status'] == 'maintenance': return '功能维护中'
    if version_tuple(client_version) < version_tuple(row['min_client_version']): return '需要更新客户端'
    manifest = installed.get(row['id'])
    if manifest is None: return '模块尚未安装'
    if manifest.get('implemented') is False: return '功能正在开发中'
    if version_tuple(client_version) < version_tuple(manifest.get('min_client_version', '0.0.0')): return '需要更新客户端'
    if version_tuple(manifest['version']) < version_tuple(row['min_module_version']): return '需要更新模块'
    return ''


def client_menu(document, user, client_version, can):
    validate(document)
    rows = []
    for row in sorted(document['modules'], key=lambda r: (r['order'], r['id'])):
        if row['id'] in ('procurement.receipts', 'procurement.orders'):
            continue
        if row['status'] == 'disabled' or not audience_allowed(row, user): continue
        if not module_access_allowed(row['id'], user, can): continue
        item = deepcopy(row)
        item['unavailable_reason'] = availability(row, client_version)
        rows.append(item)
    active_groups = {r['group_id'] for r in rows}
    configured_groups = {r['group_id'] for r in document['modules']}
    preview_empty = user.get('role') == 'admin'
    groups = [deepcopy(g) for g in sorted(document['groups'], key=lambda r: (r['order'], r['id']))
              if g['enabled'] and (g['id'] in active_groups or (preview_empty and g['id'] not in configured_groups))]
    for group in groups:
        if group['id'] not in configured_groups:
            # Transient navigation only: this reserved identity cannot be saved
            # as a real module or queued for code generation. A restricted group
            # whose real modules were filtered out remains hidden.
            rows.append({'id': '@empty-group:' + group['id'], 'group_id': group['id'],
                         'name': '功能正在开发中', 'description': '尚未添加二级功能模块',
                         'icon': group['icon'], 'order': 0, 'status': 'development',
                         'min_client_version': '0.0.0', 'min_module_version': '1.0.0',
                         'roles': [], 'departments': [], 'accounts': [],
                         'unavailable_reason': '功能正在开发中，管理员可在后台添加二级功能模块。'})
    allowed = {g['id'] for g in groups}
    return {'groups': groups, 'modules': [r for r in rows if r['group_id'] in allowed]}
