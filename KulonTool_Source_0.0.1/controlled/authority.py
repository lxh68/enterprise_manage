"""Server authority. Import only AFTER setting explicit service directories.

This is not a replacement for server-account NTFS/SMB permissions. The desktop
never receives the private root, credential, password hashes or raw file API.
"""
import base64
from copy import deepcopy
import hashlib
import inspect
import json
import os
from pathlib import Path
import secrets
import threading
import time
import uuid

import config
from core import auth
from core.document_access import document_number, number_key, prepare_document
from core.permissions import PermissionChecker
from utils import json_storage as storage
from controlled.policy import AUTH_METHODS, AUTH_ADMIN, COLLECTIONS, PATH_FIELDS, MAX_FILE, source_revision


class ServiceError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def public_user(user, *, include_feishu=False):
    fields = ('username', 'display_name', 'role', 'enabled', 'permissions', 'region',
              'assigned_operators', 'must_change_password', 'phone', 'email', 'gender',
              'department_managed', 'department_id', 'department_name',
              'department_enabled', 'department_revision')
    if include_feishu:
        fields += ('feishu_account',)
    return {key: deepcopy(user[key]) for key in fields if key in user}


def reject(code, message):
    raise ServiceError(code, message)


class Authority:
    def __init__(self, *, local_documents=False, department_access=False, email_service=None):
        if os.environ.get('KULONTOOL_CONTROLLED_ROLE') != 'service':
            raise RuntimeError('Authority requires explicit service mode')
        self.data = Path(config.DATA_DIR).resolve()
        self.files = Path(config.get_business_files_root()).resolve()
        for path in (self.data, self.files):
            if str(path).startswith(('\\\\', '//')) or path.drive.upper() == 'T:':
                raise ValueError('Test service must not use company shares')
            path.mkdir(parents=True, exist_ok=True)
        self.sessions = {}
        # The historical test2 backend retains its archive contract. The Ubuntu
        # entry explicitly selects server records with workstation-only files.
        self.local_documents = local_documents
        self.department_access = department_access
        from controlled.departments import DepartmentStore
        self.departments = DepartmentStore(self.data)
        from controlled.module_catalog import ModuleCatalogStore
        self.module_catalog = ModuleCatalogStore(self.data)
        self.login_attempts = []
        self.lock = threading.RLock()
        self.email_service = email_service  # Explicit opt-in; existing entrypoints remain disabled.
        self._analytics_service = None
        self._bulletin_backend = None
        self._procurement_backend = None
        self._logistics_workbench = None
        from controlled.products import ProductService
        self.product_service = ProductService(self)

    def _analytics(self):
        with self.lock:
            if self._analytics_service is None:
                from controlled.work_analytics import WorkAnalyticsService
                self._analytics_service = WorkAnalyticsService(self)
            return self._analytics_service

    def _bulletin(self):
        with self.lock:
            if self._bulletin_backend is None:
                from controlled.bulletin_service import BulletinBackend
                self._bulletin_backend = BulletinBackend(self)
            return self._bulletin_backend

    def _procurement(self):
        with self.lock:
            if self._procurement_backend is None:
                from modules.procurement.service import ProcurementBackend
                self._procurement_backend = ProcurementBackend(self.data)
            return self._procurement_backend

    def _logistics_customers(self, account):
        self._feature(account, 'tab.quote', 'tab.pi', 'tab.cipl')
        from controlled.fumamx_service import handle_fumamx
        return handle_fumamx(account, 'customers', {})[0]

    def _account(self, token, *, refresh_access=False):
        session = self.sessions.get(token)
        if not session or session['expires'] < time.monotonic():
            self.sessions.pop(token, None)
            reject('unauthorized', '登录已失效，请重新登录')
        user = next((u for u in auth.load_users() if u['username'].casefold() == session['name']), None)
        if not user or not user.get('enabled') or user.get('password_hash') != session['hash']:
            self.sessions.pop(token, None)
            reject('unauthorized', '账号状态已变更，请重新登录')
        user = self._effective(user)
        if self.department_access and user['role'] != 'admin' and session.get('department_revision') != user.get('department_revision'):
            if not refresh_access:
                reject('permissions_changed', '部门权限或人员分配已变更，请点击“刷新页面”获取最新权限')
        return user

    def _effective(self, user):
        try:
            return self.departments.apply(user) if self.department_access else user
        except (OSError, ValueError):
            reject('storage', '部门权限配置不可用，请联系管理员；未回退旧权限')

    def _feature(self, user, *keys, all_keys=False):
        if not self.department_access or user['role'] == 'admin':
            return
        checker = PermissionChecker(user)
        if not (checker.can_all(*keys) if all_keys else checker.can_any(*keys)):
            reject('forbidden', '所属部门未开放此功能，请联系管理员')

    def _login(self, body):
        now = time.monotonic()
        self.login_attempts = [t for t in self.login_attempts if now - t < 60]
        if len(self.login_attempts) >= 20:
            reject('rate_limited', '登录尝试过多，请稍后重试')
        self.login_attempts.append(now)
        name, password = body.get('username'), body.get('password')
        if not isinstance(name, str) or not isinstance(password, str) or len(name) > 64 or len(password) > 1024:
            reject('invalid', '登录参数无效')
        user, _ = auth.authenticate(name, password)
        if not user:
            reject('unauthorized', '账号或密码错误，或账号数据不可用')
        user = self._effective(user)
        self.sessions = {k: v for k, v in self.sessions.items() if v['expires'] > now}
        if len(self.sessions) >= 128:
            reject('busy', '会话数量已达上限')
        token = secrets.token_urlsafe(32)
        self.sessions[token] = {'name': user['username'].casefold(), 'hash': user['password_hash'], 'expires': now + 8 * 3600}
        if self.department_access:
            self.sessions[token]['department_revision'] = user.get('department_revision')
        result = {'token': token, 'user': public_user(user)}
        try:
            result['module_catalog'] = self.module_catalog.menu(user, body.get('client_version', '0.0.0'))
        except (OSError, ValueError):
            self.sessions.pop(token, None)
            reject('storage', '功能目录不可用，请联系管理员')
        result['catalog_supported'] = True
        if self.department_access:
            result['departments_supported'] = True
        if self.local_documents:
            result['document_storage'] = 'client'
        return result

    @staticmethod
    def _admin(user):
        if user.get('role') != 'admin':
            reject('forbidden', '仅管理员可执行此操作')

    @staticmethod
    def _visible(user, row):
        return user['role'] == 'admin' or (isinstance(row.get('created_by'), str)
            and row['created_by'].strip().casefold() == user['username'].casefold())

    def _load(self, collection):
        if collection not in COLLECTIONS:
            reject('invalid', '不支持的数据集合')
        name, key = COLLECTIONS[collection]
        default = deepcopy(config.DEFAULT_CONFIG) if collection == 'config' else {key: []} if key else {}
        if collection == 'rates':
            from utils.freight_rates import DEFAULT_FREIGHT_RATES
            default = deepcopy(DEFAULT_FREIGHT_RATES)
        document = storage.load_json_data(self.data / name, default)
        if not isinstance(document, dict) or not getattr(document, '_json_writable', False):
            reject('storage', '数据不可读，请由管理员检查；未覆盖原文件')
        if key and (not isinstance(document.get(key), list) or any(not isinstance(r, dict) for r in document[key])):
            reject('storage', '数据结构异常；未覆盖原文件')
        return document

    def _blob(self, path):
        """Only read server-created files inside the private blob directory."""
        try:
            candidate = Path(path).resolve()
            if candidate.parent != self.files or not candidate.is_file():
                return None
            if candidate.stat().st_size > MAX_FILE:
                reject('invalid', '附件超过测试版大小限制')
            return candidate.read_bytes()
        except (OSError, TypeError, ValueError):
            return None

    def _public_row(self, row, kind):
        result = deepcopy(row)
        # No arbitrary paths (including legacy paths) leave the service.
        for key in list(result):
            if key.endswith('_path') or key.startswith('_service_'):
                result.pop(key)
        if kind in ('quotations', 'orders'):
            result['_service_revision'] = source_revision(row)
        result['_service_files'] = [] if self.local_documents else [key for key in PATH_FIELDS if self._blob(row.get(key)) is not None]
        return result

    def _read(self, user, collection):
        if self.department_access and user['role'] != 'admin':
            from controlled.departments import can_read_collection
            if not can_read_collection(PermissionChecker(user), collection):
                reject('forbidden', '所属部门未开放此数据功能')
        document = self._load(collection)
        key = COLLECTIONS[collection][1]
        if collection in ('quotations', 'orders', 'freight'):
            result = {key: [self._public_row(r, collection) for r in document[key] if self._visible(user, r)]}
        elif collection == 'config':
            result = config.sanitize_delivery_config(document)
            # Never propagate a server output directory to employee computers.
            result['output_settings'] = {'output_dir': ''}
            if self.department_access and not PermissionChecker(user).can_any('tab.quote', 'tab.pi', 'settings.banks'):
                result['banks'] = []
        else:
            result = dict(document)
        return {'document': result, 'revision': document._json_version}

    def _key(self, row, kind):
        if kind == 'freight':
            value = row.get('id')
            if not isinstance(value, str) or not value.strip() or len(value) > 256:
                reject('invalid', '询价编号无效')
            return value.casefold()
        return number_key(document_number(row, kind), kind)

    def _persist_files(self, row, attachments):
        if not isinstance(attachments, dict) or set(attachments) - PATH_FIELDS:
            reject('invalid', '附件字段无效')
        if self.local_documents and attachments:
            reject('forbidden', '单据文件仅保存在业务电脑，服务器不接受上传')
        for field, encoded in attachments.items():
            try:
                raw = base64.b64decode(encoded, validate=True)
            except (ValueError, TypeError):
                reject('invalid', '附件编码无效')
            if not raw or len(raw) > MAX_FILE:
                reject('invalid', '附件为空或过大')
            suffix = '.pdf' if 'pdf' in field else '.docx'
            if (suffix == '.docx' and not raw.startswith(b'PK')) or (suffix == '.pdf' and not raw.startswith(b'%PDF-')):
                reject('invalid', '附件格式不匹配')
            if self._blob(row.get(field)) == raw:
                continue
            path = self.files / (uuid.uuid4().hex + suffix)
            with path.open('xb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            if self._blob(path) != raw:
                reject('storage', '附件写入未确认；业务记录未提交，请保留文件并联系维护人员')
            row[field] = str(path)
        if attachments:
            # The JSON must not confirm a path whose directory entry is still unsynced.
            # Windows remains a test backend; directory fsync is enforced on POSIX.
            from controlled.write_receipts import sync_directory
            sync_directory(self.files)

    def _conversion(self, user, before, after, attachments):
        if after.get('status') != 'converted' or (before and before.get('status') == 'converted'):
            return
        if not before:
            reject('invalid', '新报价不能直接标为已转换')
        self._feature(user, 'tab.pi', 'pi.generate', 'quote.convert_to_pi', all_keys=True)
        expected = source_revision(before)
        if source_revision(after) != expected:
            reject('conflict', '转换时不可同时改动报价来源内容，请先保存并重新导入 PI')
        for field, encoded in attachments.items():
            try:
                unchanged = base64.b64decode(encoded, validate=True) == self._blob(before.get(field))
            except (ValueError, TypeError):
                unchanged = False
            if not unchanged:
                reject('conflict', '转换时附件已变更，请重新生成并核对 PI')
        orders = self._load('orders')['orders']
        identifier = before.get('quotation_id') or f"QUOTATION_{before['quote_no']}"
        for order in orders:
            invoice = order.get('invoice') or {}
            if (self._visible(user, order) and invoice.get('quotation_id') == identifier
                    and invoice.get('from_quote_no') == before.get('quote_no')
                    and order.get('_service_quote_revision') == expected
                    and (self.local_documents or self._blob(order.get('docx_path')))):
                return
        reject('invalid', '缺少已保存且来源版本匹配的 PI，不可标记转换完成')

    @staticmethod
    def _product_index(document):
        if not isinstance(document.get('products'), list):
            reject('invalid', '产品列表结构无效')
        result = {}
        for row in document['products']:
            if not isinstance(row, dict) or not isinstance(row.get('name'), str) or not row['name'].strip():
                reject('invalid', '产品名称无效')
            key = row['name'].strip().upper()
            if key in result:
                reject('conflict', '产品名称重复，请核查目录')
            if 'packing' in row and not isinstance(row['packing'], str):
                reject('invalid', '包装必须是文本')
            result[key] = row
        return result

    def _packing_only(self, current, incoming):
        before, after = self._product_index(current), self._product_index(incoming)
        if ({k: v for k, v in current.items() if k != 'products'} !=
                {k: v for k, v in incoming.items() if k != 'products'} or set(before) - set(after)):
            reject('forbidden', '包装录入权限不能删除产品或修改目录元数据')
        for key, row in after.items():
            if key not in before:
                if set(row) != {'name', 'packing'}:
                    reject('forbidden', '新包装型号仅允许名称和包装字段')
            elif ({k: v for k, v in row.items() if k != 'packing'} !=
                    {k: v for k, v in before[key].items() if k != 'packing'}):
                reject('forbidden', '包装权限不能修改型号、报关编码或其他产品字段')

    def _config_edit(self, user, current, incoming):
        incoming = config.sanitize_delivery_config(incoming)
        if user['role'] == 'admin':
            return incoming
        checker = PermissionChecker(user)
        # The desktop merges personal preferences into its in-memory config.
        # They must not become global changes when a delegated bank editor saves.
        for key in ('theme_settings', 'invoice_settings', 'output_settings'):
            if key in current:
                incoming[key] = deepcopy(current[key])
            else:
                incoming.pop(key, None)
        grants = {'banks': 'settings.banks', 'dropdown_options': 'settings.dropdown_options',
                  'cipl_settings': 'settings.customs_defaults'}
        for key in set(current) | set(incoming):
            if current.get(key) != incoming.get(key) and (key not in grants or not checker.can(grants[key])):
                reject('forbidden', '无权修改此共享配置字段')
        return incoming

    def _write(self, user, body, prepare=None):
        kind = body.get('collection')
        conversion_only = False
        if self.department_access and user['role'] != 'admin':
            checker = PermissionChecker(user)
            if kind == 'quotations':
                if not checker.can_all('tab.quote', 'quote.generate'):
                    self._feature(user, 'tab.pi', 'pi.generate', 'quote.convert_to_pi', all_keys=True)
                    conversion_only = True
            elif kind == 'orders':
                self._feature(user, 'tab.pi', 'pi.generate', all_keys=True)
            elif kind == 'freight':
                self._feature(user, 'freight.inquiry', 'freight.fill_quote')
        current = self._load(kind)
        if body.get('revision', object()) != current._json_version:
            reject('conflict', '数据已被修改，请刷新后重试')
        incoming = body.get('document')
        if not isinstance(incoming, dict):
            reject('invalid', '数据格式无效')
        if kind not in ('quotations', 'orders', 'freight'):
            checker = PermissionChecker(user)
            if kind == 'rates':
                if not checker.can('freight.edit_rates'):
                    reject('forbidden', '无费率维护权限')
                from utils.packing_policy import (GROSS_WEIGHT_BUFFER_KEY,
                    gross_weight_buffer_from_rates, validate_gross_weight_buffer_rate)
                previous_buffer = gross_weight_buffer_from_rates(current)
                try:
                    requested_buffer = validate_gross_weight_buffer_rate(
                        incoming.get(GROSS_WEIGHT_BUFFER_KEY, previous_buffer))
                except ValueError as exc:
                    reject('invalid', str(exc))
                if user.get('role') != 'admin' and requested_buffer != previous_buffer:
                    reject('forbidden', '仅管理员可修改毛重余量')
                incoming[GROSS_WEIGHT_BUFFER_KEY] = requested_buffer
                incoming['updated_by'] = user['username']
            elif kind == 'products':
                if not checker.can_any('product.modify', 'product.add_packing'):
                    reject('forbidden', '无产品维护权限')
                # Older clients normalize products to name/packing/bill_code.
                # Preserve server-owned files and metadata on their legitimate edits.
                from controlled.products import MANAGED_FIELDS
                before = self._product_index(current)
                incoming = deepcopy(incoming)
                after = self._product_index(incoming)
                for product_key, old in before.items():
                    if product_key not in after and any(field in old for field in MANAGED_FIELDS):
                        reject('forbidden', '服务器管理的产品须在后台停用，不能从客户端删除')
                for product_key, row in after.items():
                    for field in MANAGED_FIELDS:
                        if field in before.get(product_key, {}):
                            row[field] = deepcopy(before[product_key][field])
                        else:
                            row.pop(field, None)
                self._product_index(incoming)
                if not checker.can('product.modify'):
                    self._packing_only(current, incoming)
            else:
                incoming = self._config_edit(user, current, incoming)
            if kind == 'config':
                incoming = config.sanitize_delivery_config(incoming)
            current.clear()
            current.update(incoming)
        else:
            key = COLLECTIONS[kind][1]
            rows = incoming.get(key)
            if set(incoming) != {key} or not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
                reject('invalid', '记录列表无效')
            indexed = {}
            for row in current[key]:
                identity = self._key(row, kind)
                if identity in indexed:
                    reject('storage', '现有编号重复，请管理员核查')
                indexed[identity] = row
            replacement, seen = [], set()
            for raw in rows:
                identity = self._key(raw, kind)
                if identity in seen:
                    reject('conflict', '编号重复')
                seen.add(identity)
                before = indexed.get(identity)
                if before and not self._visible(user, before):
                    reject('forbidden', '无权操作此记录')
                row = deepcopy(raw)
                attachments = row.pop('_service_uploads', {})
                imported_revision = row.pop('_service_quote_revision', None)
                for field in list(row):
                    if field.endswith('_path') or field.startswith('_service_'):
                        row.pop(field)
                if before:
                    for field in PATH_FIELDS:
                        if field in before:
                            row[field] = before[field]
                    for field in ('created_by', 'created_by_name', 'created_at', 'quotation_id', 'pi_id', 'order_id'):
                        if field in before:
                            row[field] = before[field]
                        else:
                            row.pop(field, None)
                elif user['role'] != 'admin' or not row.get('created_by'):
                    row['created_by'] = user['username']
                    row['created_by_name'] = user.get('display_name') or user['username']
                if kind == 'quotations':
                    if conversion_only and (not before or source_revision(before) != source_revision(row) or attachments
                            or row.get('status') not in (before.get('status'), 'converted')):
                        reject('forbidden', '仅获准确认报价转PI，不能修改报价内容')
                    self._conversion(user, before, row, attachments)
                if kind == 'orders':
                    if imported_revision:
                        self._feature(user, 'quote.convert_to_pi', 'client.import_quote', all_keys=True)
                        if not isinstance(imported_revision, str) or len(imported_revision) != 64:
                            reject('invalid', '报价来源版本无效')
                        row['_service_quote_revision'] = imported_revision
                    elif before and '_service_quote_revision' in before:
                        row['_service_quote_revision'] = before['_service_quote_revision']
                if kind == 'freight' and row.get('quotes') != (before or {}).get('quotes'):
                    if not PermissionChecker(user).can('freight.fill_quote'):
                        reject('forbidden', '无运费回填权限')
                    for quote in row.get('quotes') or []:
                        quote['filled_by'] = user['username']
                        quote['filled_by_name'] = user.get('display_name') or user['username']
                if (kind == 'freight' and self.department_access and user['role'] != 'admin'
                        and not PermissionChecker(user).can('freight.inquiry')):
                    if (not before or attachments or
                            {k: v for k, v in row.items() if k not in ('quotes', 'status')} !=
                            {k: v for k, v in before.items() if k not in ('quotes', 'status')}
                            or row.get('status') != ('已报价' if row.get('quotes') else '待报价')):
                        reject('forbidden', '仅获准回填运费，不能新增或修改询价内容')
                self._persist_files(row, attachments)
                replacement.append(row)
            if self.local_documents and kind in ('quotations', 'orders') and user['role'] != 'admin':
                if any(self._visible(user, row) and self._key(row, kind) not in seen for row in current[key]):
                    reject('forbidden', '服务器保留业务历史，业务员不能删除报价或PI记录')
            if (kind == 'freight' and self.department_access and user['role'] != 'admin'
                    and not PermissionChecker(user).can('freight.inquiry')
                    and any(self._visible(user, row) and self._key(row, kind) not in seen for row in current[key])):
                reject('forbidden', '仅获准回填运费，不能删除询价')
            # Omitted hidden records cannot be deleted by a filtered snapshot.
            current[key] = [r for r in current[key] if not self._visible(user, r)] + replacement
        if prepare:
            expected = hashlib.sha256(json.dumps(current, indent=4, ensure_ascii=False,
                                                  allow_nan=False).encode('utf-8')).hexdigest()
            prepare(current._json_version, expected)
        if not storage.save_json_data(self.data / COLLECTIONS[kind][0], current):
            reject('storage', '保存失败或结果未确认，请刷新核对，不要盲目重试')
        if kind in ('quotations', 'orders'):
            try:
                self._analytics().record_document_write(
                    user, kind, indexed, replacement,
                    operation_id=str(body.get('operation_id') or ''),
                )
            except Exception:
                pass
        return {'revision': current._json_version}

    def handle(self, operation, body, token=''):
        if not isinstance(body, dict):
            reject('invalid', '参数必须为对象')
        if not isinstance(operation, str):
            reject('invalid', '操作名称无效')
        if operation not in ('login', 'status') and not (operation.startswith('email.') and self.email_service is None):
            with self.lock:
                account = self._account(token, refresh_access=operation in ('session.refresh', 'catalog.menu', 'logistics.info'))
                try:
                    self.module_catalog.authorize(operation, body, account)
                except PermissionError as error:
                    reject('forbidden', str(error))
                except (OSError, ValueError):
                    reject('storage', '功能目录不可用，请联系管理员')
        if isinstance(operation, str) and operation.startswith('analytics.'):
            try:
                return self._analytics().handle_rpc(operation, body, token)
            except ServiceError:
                raise
            except ValueError as error:
                reject('invalid', str(error))
        if isinstance(operation, str) and operation.startswith('bulletin.'):
            try:
                return self._bulletin().handle(operation, body, token)
            except ServiceError:
                raise
            except ValueError as error:
                reject('invalid', str(error))
        if operation.startswith('logistics.'):
            if account.get('must_change_password'):
                reject('password_change_required', '请先修改密码')
            if operation == 'logistics.info':
                from modules.logistics.service import module_info
                if set(body) != {'page'}:
                    reject('invalid', '物流模块请求无效')
                return module_info(self.data, account['username'], body['page'])
            from modules.logistics.domain import PAGE_ACTIONS
            action = operation.removeprefix('logistics.')
            if action not in PAGE_ACTIONS.get(body['page'], ()):
                reject('forbidden', '当前页面不支持此物流操作')
            with self.lock:
                if self._logistics_workbench is None:
                    from modules.logistics.workbench import LogisticsWorkbench
                    self._logistics_workbench = LogisticsWorkbench(
                        self.data, self.product_service, self._logistics_customers)
            return self._logistics_workbench.handle(action, body, account)
        if operation.startswith('procurement.'):
            if operation in {'procurement.workflow.' + name for name in
                             ('receive', 'archive', 'sign_direct', 'direct_ship', 'ship')}:
                reject('forbidden', '交付、入库与签收已移至物流管理')
            from modules.procurement.integrations import SalesOrderQueryError
            from modules.procurement.repository import SupplierConflict
            from modules.procurement.workflow import WorkflowConflict

            with self.lock:
                user = self._account(token)
                if operation in ('procurement.access.read', 'procurement.access.save'):
                    self._admin(user)
                    if user.get('must_change_password'):
                        reject('password_change_required', '请先修改密码')
                    try:
                        rules = self._procurement().rules
                        if operation.endswith('.read'):
                            if body:
                                reject('invalid', '采购权限配置参数无效')
                            return rules.read()
                        return rules.save(body, auth.load_users())
                    except ValueError as error:
                        reject('invalid', str(error))
                if not PermissionChecker(user).can('tab.procurement'):
                    reject('forbidden', '无采购与订单管理权限')
                if user.get('must_change_password'):
                    reject('password_change_required', '请先修改密码')
                actor = {**public_user(user), 'account_id': user.get('account_id')}
            try:
                return self._procurement().handle(operation, body, actor)
            except (SupplierConflict, WorkflowConflict) as error:
                reject('conflict', str(error))
            except SalesOrderQueryError as error:
                reject('upstream', str(error))
        if isinstance(operation, str) and operation.startswith('private_development.'):
            with self.lock:
                if not hasattr(self, '_private_development_backend'):
                    from controlled.private_development import PrivateDevelopmentBackend
                    self._private_development_backend = PrivateDevelopmentBackend(self)
            try:
                return self._private_development_backend.handle(operation, body, token)
            except ServiceError:
                raise
            except ValueError as error:
                reject('invalid', str(error))
        if isinstance(operation, str) and operation.startswith('marketing.'):
            with self.lock:
                if not hasattr(self, '_marketing_backend'):
                    from controlled.marketing_service import MarketingBackend
                    self._marketing_backend = MarketingBackend(self)
            try:
                return self._marketing_backend.handle(operation, body, token)
            except ServiceError:
                raise
            except ValueError as error:
                reject('invalid', str(error))
        if isinstance(operation, str) and operation.startswith('opportunity.'):
            with self.lock:
                if not hasattr(self, '_opportunity_backend'):
                    from controlled.opportunity_ticket import OpportunityBackend
                    self._opportunity_backend = OpportunityBackend(self)
            try:
                return self._opportunity_backend.handle(operation, body, token)
            except ServiceError:
                raise
            except ValueError as error:
                reject('invalid', str(error))
        if isinstance(operation, str) and operation.startswith('email.'):
            if self.email_service is None:
                reject('configuration', '此服务尚未启用邮件模块')
            # The email adapter takes only short authority snapshots under the lock.
            return self.email_service.handle(self, operation, body, token)
        with self.lock:
            if operation == 'status':
                return {'ready': auth.admin_setup_status() == 'ready', 'protocol': 1, 'test_only': True}
            if operation == 'login':
                return self._login(body)
            user = self._account(token, refresh_access=operation in ('session.refresh', 'catalog.menu', 'logistics.info'))
            if user.get('must_change_password') and operation not in ('auth.change_own_password', 'logout'):
                reject('password_change_required', '请先修改密码')
            if operation == 'session.refresh':
                if body:
                    reject('invalid', '刷新不接受身份或权限参数')
                if self.department_access:
                    self.sessions[token]['department_revision'] = user.get('department_revision')
                return {'user': public_user(user)}
            if operation == 'logout':
                self.sessions.pop(token, None)
                return True
            if operation.startswith('catalog.'):
                try:
                    if operation == 'catalog.menu':
                        result = self.module_catalog.menu(user, body.get('client_version', '0.0.0'))
                        result['user'] = public_user(user)
                        if self.department_access:
                            self.sessions[token]['department_revision'] = user.get('department_revision')
                        return result
                    self._admin(user)
                    if operation == 'catalog.read': return self.module_catalog.read()
                    if operation == 'catalog.save': return self.module_catalog.save(body)
                except (OSError, ValueError) as error:
                    reject('invalid', str(error))
                reject('invalid', '功能目录操作无效')
            if operation.startswith('products.'):
                return self.product_service.handle(user, operation[9:], body)
            if operation.startswith('bug.'):
                from controlled.bug_tickets import handle
                return handle(self, user, operation[4:], body)
            if operation.startswith('departments.'):
                self._admin(user)
                if not self.department_access:
                    reject('configuration', '此服务尚未启用部门权限版本')
                try:
                    if operation == 'departments.read':
                        return self.departments.read()
                    if operation == 'departments.save':
                        return self.departments.save(body, auth.load_users())
                    if operation in ('departments.employee_access.read', 'departments.employee_access.save'):
                        fields = {'username'} if operation.endswith('.read') else {'username', 'revision', 'overrides'}
                        if set(body) != fields or not isinstance(body.get('username'), str):
                            reject('invalid', '员工桌面权限参数无效')
                        target = auth.get_user(body['username'])
                        if not target:
                            reject('invalid', 'KULON 账号不存在')
                        if operation.endswith('.read'):
                            return self.departments.describe_employee(target)
                        return self.departments.save_employee(target, body['revision'], body['overrides'])
                except (OSError, ValueError):
                    reject('invalid', '部门配置保存失败、格式无效或已被修改，请刷新核对；有成员的部门须先解除分配')
                reject('invalid', '不支持的部门操作')
            if operation.startswith('auth.'):
                name = operation[5:]
                if name not in AUTH_METHODS:
                    reject('forbidden', '不支持的账号操作')
                args, kwargs = body.get('args', []), body.get('kwargs', {})
                if not isinstance(args, list) or not isinstance(kwargs, dict):
                    reject('invalid', '账号参数无效')
                function = getattr(auth, name)
                bound = inspect.signature(function).bind(*args, **kwargs)
                if name == 'change_own_password' and user.get('must_change_password'):
                    replacement = bound.arguments.get('new_password')
                    if not isinstance(replacement, str) or auth.verify_password(replacement, user['password_hash']):
                        reject('invalid', '强制改密时新密码必须不同于当前密码')
                if name in AUTH_ADMIN:
                    self._admin(user)
                elif name in ('get_user', 'get_user_by_username', 'change_own_password'):
                    if str(bound.arguments.get('username', '')).casefold() != user['username'].casefold():
                        self._admin(user)
                if name == 'load_users':
                    return [public_user(self._effective(u), include_feishu=user['role'] == 'admin')
                            for u in auth.load_users() if user['role'] == 'admin' or u['username'] == user['username']]
                if name in ('add_user', 'delete_user'):
                    from controlled.private_development import PrivateDevelopmentStore
                    account_key = str(bound.arguments.get('username', '')).strip().casefold()
                    if name == 'add_user' and auth.get_user(account_key):
                        reject('invalid', '用户名已存在，未改动其私域绑定')
                    PrivateDevelopmentStore(self.data).remove_account(account_key)
                if self.department_access and name in ('add_user', 'delete_user'):
                    # Never let a recreated username inherit a deleted account's department.
                    key = str(bound.arguments.get('username', '')).strip().casefold()
                    if name == 'add_user' and auth.get_user(key):
                        reject('invalid', '用户名已存在，未改动其部门分配')
                    policy = self.departments.load()
                    if key in policy['assignments']:
                        policy['assignments'].pop(key)
                        if not storage.save_json_data(self.departments.filename, policy):
                            reject('storage', '部门分配解除未确认，账号操作未执行')
                if name in ('load_operators', 'get_all_operators', 'get_operator_by_username', 'get_operator_usernames_for_region'):
                    self._feature(user, 'tab.quote', 'tab.pi', 'tab.cipl')
                result = function(*args, **kwargs)
                if name in ('get_user', 'get_user_by_username'):
                    if name == 'get_user':
                        return public_user(self._effective(result), include_feishu=user['role'] == 'admin') if result else None
                    return [public_user(self._effective(result[0]), include_feishu=user['role'] == 'admin') if result[0] else None, result[1]]
                if name == 'change_own_password' and result[0]:
                    fresh = auth.get_user(user['username'])
                    self.sessions[token]['hash'] = fresh['password_hash']
                return result
            if operation == 'read':
                return self._read(user, body.get('collection'))
            if operation in ('write', 'write_once'):
                kind = body.get('collection')
                if kind not in COLLECTIONS:
                    reject('invalid', '不支持的数据集合')
                from controlled.write_receipts import Receipts
                receipts = Receipts(self.data, kind, COLLECTIONS[kind][0])
                try:
                    if operation == 'write_once':
                        return receipts.run(user, body, lambda prepare: self._write(user, deepcopy(body), prepare))
                    # Legacy clients must settle a pending receipt before another write.
                    receipts.reconcile()
                    return self._write(user, body)
                except (OSError, ValueError) as exc:
                    if isinstance(exc, ServiceError):
                        raise
                    reject('storage', '保存回执未确认或不可用；请保留数据并联系维护人员，不要另建重复单据')
            if operation == 'file':
                if self.local_documents:
                    reject('forbidden', '单据文件仅保存在生成它的业务电脑')
                kind = body.get('collection')
                if kind not in ('quotations', 'orders') or body.get('field') not in PATH_FIELDS:
                    reject('invalid', '附件请求无效')
                target = body.get('number')
                row = next((r for r in self._load(kind)[COLLECTIONS[kind][1]] if self._key(r, kind) == target), None)
                if not row or not self._visible(user, row):
                    reject('forbidden', '无权读取附件')
                raw = self._blob(row.get(body['field']))
                if raw is None:
                    reject('not_found', '附件不存在')
                return {'content': base64.b64encode(raw).decode('ascii')}
            if operation.startswith('cipl.'):
                if self.local_documents:
                    reject('forbidden', 'CI/PL文件仅保存在业务电脑，不提供服务器归档')
                from controlled.cipl_archive import handle
                return handle(self, user, operation[5:], body)
            if operation.startswith('fumamx.'):
                if operation in ('fumamx.customers', 'fumamx.contacts', 'fumamx.image'):
                    self._feature(user, 'tab.quote', 'tab.pi', 'tab.cipl')
                from controlled.fumamx_service import handle_fumamx
                return handle_fumamx(user, operation[7:], body)
            reject('invalid', '不支持的操作')
