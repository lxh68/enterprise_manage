"""Server-owned menu configuration, CAS editing and operation enforcement."""
from core.module_catalog import defaults, validate, client_menu, audience_allowed, module_access_allowed, REGISTRY
from core.permissions import PermissionChecker
from modules.logistics.domain import PAGES as LOGISTICS_PAGES
from utils import json_storage as storage


class ModuleCatalogStore:
    def __init__(self, data):
        self.filename = data / 'module_catalog.json'

    def load(self):
        result = storage.load_json_data(self.filename, defaults())
        if not getattr(result, '_json_writable', False):
            raise ValueError('功能目录不可读；未回退默认权限')
        validate(result)
        # Existing server catalogs may already contain the purchase first-level
        # group. Add reviewed second-level entries to the in-memory view; administrators
        # can publish their configured audience through the usual CAS save.
        baseline = defaults()
        if not any(g['id'] == 'purchase' for g in result['groups']):
            result['groups'].append(next(g for g in baseline['groups'] if g['id'] == 'purchase'))
        logistics_group = next((g for g in result['groups'] if g['id'] == 'logistics'), None)
        if logistics_group is None:
            logistics_group = next((g for g in result['groups'] if g['name'] == '物流管理'), None)
        if logistics_group is None:
            logistics_group = next(g for g in baseline['groups'] if g['id'] == 'logistics')
            result['groups'].append(logistics_group)
        for row in baseline['modules']:
            if row['id'].startswith('logistics.'):
                row['group_id'] = logistics_group['id']
        for row in result['modules']:
            if row['id'] == 'logistics.shipment' and row['name'] == '出库与发货管理':
                row['name'] = LOGISTICS_PAGES['shipment']
            if row['id'] == 'logistics.receiving' and row['name'] == '交付登记与入库':
                row['name'] = LOGISTICS_PAGES['receiving']
        present = {row['id'] for row in result['modules']}
        result['modules'].extend(row for row in baseline['modules']
                                 if row['id'].startswith(('procurement.', 'logistics.')) and row['id'] not in present)
        return result

    def read(self):
        result = self.load()
        return {'document': dict(result), 'revision': result._json_version, 'registry': list(REGISTRY.values())}

    def save(self, body):
        current = self.load()
        if body.get('revision', object()) != current._json_version:
            raise ValueError('功能目录已被修改，请刷新后重试')
        incoming = body.get('document')
        validate(incoming, current)
        current.clear(); current.update(incoming)
        if not storage.save_json_data(self.filename, current):
            raise ValueError('功能目录保存未确认，请刷新核对')
        return self.read()

    def menu(self, user, version):
        document = self.load()
        result = client_menu(document, user, version, PermissionChecker(user).can)
        result['revision'] = document._json_version
        result['module_access_supported'] = True
        return result

    def allowed(self, key, user, *, check_department=True):
        document = self.load()
        row = next((r for r in document['modules'] if r['id'] == key), None)
        return bool(row and row['status'] == 'enabled' and audience_allowed(row, user)
                    and any(g['id'] == row['group_id'] and g['enabled'] for g in document['groups'])
                    and (not check_department or not user.get('department_managed')
                         or module_access_allowed(key, user, PermissionChecker(user).can)))

    def authorize(self, operation, body, user):
        # Administrative configuration remains reachable while a module is off.
        if user.get('role') == 'admin' and operation in {
                'private_development.config', 'private_development.save_config', 'private_development.catalog',
                'bulletin.records', 'bulletin.list_records', 'procurement.access.read', 'procurement.access.save'}:
            return
        key = None
        if operation.startswith('logistics.'):
            page = body.get('page')
            if not isinstance(page, str) or page not in LOGISTICS_PAGES:
                raise PermissionError('物流页面未注册')
            key = 'logistics.' + page
            if not module_access_allowed(key, user, PermissionChecker(user).can):
                raise PermissionError('当前账号没有此物流页面的访问权限')
        if operation.startswith('procurement.'):
            page = body.get('page')
            if not isinstance(page, str):
                raise PermissionError('采购页面参数无效')
            key = 'procurement.' + page.replace('-', '_')
            if key not in REGISTRY:
                raise PermissionError('采购页面未注册')
        if operation.startswith('extension.'):
            matches = [mid for mid in REGISTRY if operation.startswith('extension.' + mid + '.')]
            if not matches:
                raise PermissionError('模块尚未注册')
            key = max(matches, key=len)
            permission = REGISTRY[key]['permission']
            if permission and not PermissionChecker(user).can(permission):
                raise PermissionError('无此模块操作权限')
        for prefix, module in [('email.', 'marketing.email'), ('marketing.', 'marketing.acquisition'),
                               ('private_development.', 'marketing.private'), ('bulletin.', 'bulletin.share'), ('cipl.', 'documents.cipl')]:
            if operation.startswith(prefix): key = module; break
        if operation in ('write', 'write_once'):
            key = {'quotations': 'documents.quote', 'orders': 'documents.pi',
                   'freight': 'shipping.calculator', 'rates': 'shipping.rates'}.get(body.get('collection'))
        # The freight inquiry tab and calculator share a collection. The
        # former retains its separate inquiry/fill permission at the write handler.
        shared_freight = operation in ('write', 'write_once') and body.get('collection') == 'freight'
        if key and not self.allowed(key, user, check_department=not shared_freight):
            raise PermissionError('此模块已停用、维护中或不在当前账号开放范围内')
