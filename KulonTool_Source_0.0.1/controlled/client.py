"""Desktop protocol adapter: in-memory session, explicit errors, no file fallback."""
import base64
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

from controlled.policy import AUTH_METHODS, COLLECTIONS, PATH_FIELDS, MAX_FILE, MAX_BODY
from modules.logistics.domain import LOGISTICS_READ_ACTIONS
from utils.app_logger import get_logger

log = get_logger('client')

# These calls neither change client state nor submit business writes. A slow
# read must not hold the desktop's session lock and block unrelated tabs.
CONCURRENT_CLIENT_READS = frozenset({
    'catalog.menu', 'catalog.read', 'session.refresh', 'auth.load_users',
    'logistics.info',
    'procurement.health', 'procurement.info', 'procurement.list', 'procurement.suppliers.list',
    'procurement.demands.sales_orders', 'procurement.demands.sales_order', 'procurement.demands.sales_order_pi',
    'procurement.workflow.read', 'procurement.workflow.attachment_preview',
    'procurement.demands.quotes',
    'bug.notifications', 'bug.list', 'bug.get',
    'email.bootstrap', 'email.products',
    'products.list', 'products.asset',
    'private_development.customers', 'private_development.detail',
    'private_development.catalog', 'private_development.job',
    'private_development.research', 'marketing.job', 'marketing.auto_status',
    'marketing.snapshot', 'marketing.plan', 'marketing.resumable',
    'marketing.prompt_template',
}) | frozenset('logistics.' + action for action in LOGISTICS_READ_ACTIONS)

# Authentication/bootstrap calls must never trigger a nested re-login.
REAUTH_EXCLUDED_OPERATIONS = frozenset({'login', 'logout'})
REAUTH_FAILURE_COOLDOWN_SECONDS = 30.0


class RemoteError(OSError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def client_mode():
    return os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client'


class Client:
    def __init__(self, url, transport=None, *, ca_bundle=None, local_documents=None):
        parsed = urlsplit(url)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/')
                or (parsed.scheme == 'http' and parsed.hostname not in ('127.0.0.1', '::1'))):
            raise ValueError('Service URL requires TLS, except explicit loopback test mode')
        self.url = url.rstrip('/')
        if ca_bundle is not None and (not isinstance(ca_bundle, str) or not ca_bundle):
            raise ValueError('CA bundle must be a certificate-file path')
        self.verify = ca_bundle if ca_bundle is not None else True
        self.token = ''
        self.username = ''
        self.local_documents = (os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server'
                                if local_documents is None else local_documents)
        self.document_links = {}
        self.department_required = os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server'
        self.user = None
        self.module_catalog = None
        self.revisions = {}
        self.path_hints = {}
        self.hints_loaded = False
        # Last rejected write, so callers can explain a server refusal instead
        # of a generic "保存失败".
        self.last_write_error = ''
        self._analytics_lock = threading.Lock()
        self._analytics_wake = threading.Event()
        self._analytics_worker = None
        self._analytics_unsaved = {}
        self.transport = transport
        self.lock = threading.RLock()
        self._reauth_lock = threading.RLock()
        self._reauth_callback = None
        self._reauth_blocked_until = 0.0
        self._session_generation = 0

    def set_reauth_callback(self, callback):
        """Install a process-local credential provider for transparent re-login.

        The callback must return ``(username, password)`` from credentials the
        desktop already holds in memory. The client never persists or logs them.
        Passing ``None`` disables recovery (for logout / shutdown).
        """
        with self.lock:
            self._reauth_callback = callback if callable(callback) else None

    def _call_once(self, operation, body, token):
        if operation in CONCURRENT_CLIENT_READS:
            result = self._request(operation, body, token)
            with self.lock:
                if token != self.token:
                    raise RemoteError('unauthorized', '登录状态已变化，请重新打开当前页面')
            return result
        with self.lock:
            return self._request(operation, body, self.token)

    def _recover_session(self, failed_token, failed_generation):
        """Re-login once after the server restarts or the 8-hour token expires."""
        with self._reauth_lock:
            with self.lock:
                now = time.monotonic()
                if now < self._reauth_blocked_until:
                    return False
                current_token = self.token
                generation = self._session_generation
                callback = self._reauth_callback
                username = self.username
            # Another thread completed a genuine login while this read was in
            # flight; the caller can retry with the newly issued token.
            if current_token != failed_token and generation != failed_generation:
                return bool(current_token)
            # A session changed through any other path is not safe to retry.
            if current_token != failed_token or not callback or not username:
                return False
            try:
                credentials = callback() or ()
            except Exception:
                log.exception('Session recovery credential callback failed')
                credentials = ()
            if len(credentials) != 2:
                self._block_reauth()
                return False
            supplied_username, password = credentials
            if (not isinstance(supplied_username, str) or not isinstance(password, str)
                    or supplied_username.strip().casefold() != username.casefold()
                    or not password):
                self._block_reauth()
                return False
            try:
                self.login(supplied_username, password)
            except Exception as exc:
                log.warning('Session recovery login failed: %s', type(exc).__name__)
                self._block_reauth()
                return False
            with self.lock:
                if self.user and self.user.get('must_change_password'):
                    log.warning('Session recovery blocked by required password change')
                    self.logout()
                    self._block_reauth()
                    return False
                success = bool(self.token and self.token != failed_token)
            if success:
                log.info('Session recovered after token loss; server authorization rules unchanged')
            return success

    def _block_reauth(self):
        with self.lock:
            self._reauth_blocked_until = time.monotonic() + REAUTH_FAILURE_COOLDOWN_SECONDS

    def call(self, operation, body=None):
        with self.lock:
            token = self.token
            generation = self._session_generation
        try:
            return self._call_once(operation, body, token)
        except RemoteError as exc:
            if (exc.code != 'unauthorized' or not token
                    or operation in REAUTH_EXCLUDED_OPERATIONS):
                raise
            if not self._recover_session(token, generation):
                raise
            with self.lock:
                retry_token = self.token
            return self._call_once(operation, body, retry_token)

    def _request(self, operation, body, token, *, timeout=(3, 45)):
        if self.transport:
            return self.transport(operation, body or {}, token)
        import requests
        try:
            with requests.Session() as session:
                session.trust_env = False
                response = session.post(self.url + '/v1/call', json={'operation': operation, 'body': body or {}},
                    headers={'Authorization': 'Bearer ' + token}, timeout=timeout, allow_redirects=False, stream=True,
                    verify=self.verify)
                content = b''.join(self._limited(response.iter_content(65536)))
                payload = json.loads(content)
                if not isinstance(payload, dict) or not payload.get('ok'):
                    raise RemoteError(payload.get('code', 'remote'), payload.get('message', '服务请求失败'))
                if response.status_code != 200:
                    raise RemoteError('remote', '服务返回异常状态')
                return payload['result']
        except RemoteError:
            raise
        except requests.exceptions.SSLError:
            raise RemoteError('tls', '服务器证书校验失败，请联系维护人员检查地址和CA证书；未回退共享文件') from None
        except (requests.RequestException, OSError, ValueError, KeyError, TypeError):
            raise RemoteError('unavailable', '无法访问受控数据服务；未回退共享文件，请检查服务状态') from None

    @staticmethod
    def _limited(chunks):
        length = 0
        for chunk in chunks:
            length += len(chunk)
            if length > MAX_BODY:
                raise RemoteError('invalid', '服务响应超过测试版大小限制')
            yield chunk

    def login(self, username, password):
        with self.lock:
            self.token = ''
            self.username = ''
            self.user = None
            self.module_catalog = None
            self.document_links.clear()
            self.revisions.clear()
            from version import APP_VERSION_TUPLE
            client_version = '.'.join(str(n) for n in APP_VERSION_TUPLE[:3])
            result = self.call('login', {'username': username, 'password': password, 'client_version': client_version})
            self.token = result['token']
            if self.local_documents and result.get('document_storage') != 'client':
                self.logout()
                raise RemoteError('configuration', '服务端尚未启用单据仅保存在业务电脑的模式，请联系维护人员升级')
            if self.department_required and result.get('departments_supported') is not True:
                self.logout()
                raise RemoteError('configuration', '此客户端需要配套部门权限版服务器，请联系维护人员升级')
            self.username = result['user']['username'].strip().casefold()
            self.user = result['user']
            self.module_catalog = result.get('module_catalog')
            self._session_generation += 1
            self._reauth_blocked_until = 0.0
            self._wake_analytics_worker()
            return result['user'], 'ok'

    def logout(self):
        with self.lock:
            try:
                if self.token:
                    self.call('logout')
            except RemoteError:
                pass  # A stopped service must not prevent local logout.
            finally:
                self.token = ''
                self.username = ''
                self.user = None
                self.module_catalog = None
                self.document_links.clear()
                self.revisions.clear()
                self._session_generation += 1

    def refresh_access(self):
        """Refresh the same authenticated identity without extending its lifetime."""
        with self.lock:
            result = self.call('session.refresh')
            user = result.get('user') if isinstance(result, dict) else None
            if (not isinstance(user, dict) or not self.token
                    or str(user.get('username') or '').strip().casefold() != self.username):
                raise RemoteError('invalid', '刷新返回的账号信息无效，请重新登录')
            self.user = deepcopy(user)
            self.revisions.clear()
            return deepcopy(user)

    def _links_file(self):
        import config
        if not self.username:
            raise RemoteError('unauthorized', '请先登录再访问本机单据位置')
        identity = hashlib.sha256((self.url + '\n' + self.username).encode('utf-8')).hexdigest()
        # Leave room for the atomic JSON writer's temporary suffix on Windows.
        return Path(config.LOCAL_USER_DIR) / 'Links' / (identity[:32] + '.json')

    def _local_links(self):
        from utils.json_storage import load_json_data
        try:
            links = load_json_data(self._links_file(), {})
            if isinstance(links, dict):
                # Memory retains a just-confirmed save if the disposable path
                # index failed to persist. It never supplies business records.
                return {**links, **self.document_links}
        except (OSError, ValueError):
            pass
        return self.document_links.copy()

    @staticmethod
    def _link_key(kind, row):
        from core.document_access import document_number, number_key
        return kind + ':' + number_key(document_number(row, kind), kind)

    def _remember_links(self, updates):
        from utils.json_storage import file_lock, load_json_data
        self.document_links.update(updates)
        try:
            filename = self._links_file()
            filename.parent.mkdir(parents=True, exist_ok=True)
            with file_lock(str(filename) + '.links'):
                existing = load_json_data(filename, {})
                if isinstance(existing, dict) and getattr(existing, '_json_writable', True):
                    existing.update(updates)
                    self._store_links(filename, existing)
        except (OSError, ValueError):
            pass  # A local path index cannot undo a confirmed server save.

    @staticmethod
    def _store_links(filename, links):
        # Disposable local metadata uses a short temporary name: the generic
        # business JSON writer includes the complete basename in its temp name,
        # which can exceed the Windows path limit in a long local profile.
        raw = json.dumps(links, ensure_ascii=False, allow_nan=False).encode('utf-8')
        descriptor, temporary = tempfile.mkstemp(prefix='.ln-', dir=filename.parent)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, filename)
            if filename.read_bytes() != raw:
                raise OSError('Local document path index was not confirmed')
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _collection(self, filename):
        import config
        path, data = Path(filename).resolve(), Path(config.DATA_DIR).resolve()
        if path.parent != data:
            return None
        for kind, (name, _) in COLLECTIONS.items():
            if path.name.casefold() == name.casefold():
                return kind
        raise RemoteError('forbidden', '受控模式禁止直接读取未授权的数据文件')

    def _load_hints(self):
        if self.hints_loaded or not client_mode():
            return
        self.hints_loaded = True
        import config
        try:
            data = json.loads((Path(config.LOCAL_USER_DIR) / 'download_hints.json').read_text(encoding='utf-8'))
            if isinstance(data, dict):
                self.path_hints.update({key: value for key, value in data.items()
                    if isinstance(key, str) and len(key) == 64 and isinstance(value, str)})
        except (OSError, ValueError):
            pass  # Disposable local hints are never an authorization source.

    @staticmethod
    def _document_path(path):
        """Documents may live on local disks, mapped drives or UNC shares."""
        import ntpath
        text = os.fspath(path)
        return bool(text) and '\x00' not in text and (os.path.isabs(text) or ntpath.isabs(text))

    def _cache_file(self, raw, suffix):
        import config
        self._load_hints()
        digest = hashlib.sha256(raw).hexdigest()
        hint = self.path_hints.get(digest)
        if hint and self._document_path(hint) and Path(hint).is_file() and hashlib.sha256(Path(hint).read_bytes()).hexdigest() == digest:
            return str(hint)
        directory = Path(config.LOCAL_USER_DIR) / 'Downloads'
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / (digest[:32] + suffix)
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
            return str(target)
        descriptor, temporary = tempfile.mkstemp(prefix='.dl-', dir=directory)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return str(target)

    def load(self, filename, default):
        from utils.json_storage import _JsonDict
        kind = self._collection(filename)
        if kind is None:
            raise ValueError('Not a controlled collection')
        if kind == 'config' and not self.token:
            # Theme fallback before login is a local default, not an anonymous API read.
            return deepcopy(default)
        result = self.call('read', {'collection': kind})
        document = _JsonDict(result['document'])
        document._json_path = os.path.normcase(os.path.abspath(filename))
        document._json_version = result['revision']
        document._json_writable = True
        self.revisions[kind] = result['revision']
        key = COLLECTIONS[kind][1]
        if kind in ('quotations', 'orders'):
            from core.document_access import number_key, document_number
            import config
            links = self._local_links() if self.local_documents else {}
            for row in document[key]:
                if self.local_documents:
                    row.pop('_service_files', None)
                    local = links.get(self._link_key(kind, row), {})
                    if isinstance(local, dict):
                        row.update({field: value for field, value in local.items()
                                    if field in PATH_FIELDS and isinstance(value, str) and self._document_path(value)})
                    continue
                number = number_key(document_number(row, kind), kind)
                for field in row.pop('_service_files', []):
                    if field not in PATH_FIELDS:
                        raise RemoteError('invalid', '附件字段无效')
                    content = self.call('file', {'collection': kind, 'number': number, 'field': field})
                    raw = base64.b64decode(content['content'], validate=True)
                    suffix = '.pdf' if 'pdf' in field else '.docx'
                    row[field] = self._cache_file(raw, suffix)
        return document

    def archive_cipl(self, orders, primary, filename, *, operation_id=None):
        if self.local_documents:
            raise RemoteError('forbidden', 'CI/PL文件仅保存在业务电脑，不上传服务器')
        from core.document_access import document_number, number_key
        if not self._document_path(filename):
            raise RemoteError('forbidden', '请选择完整的单据文件路径')
        path = Path(filename)
        if not path.is_file() or not 0 < path.stat().st_size <= MAX_FILE:
            raise RemoteError('invalid', 'CI/PL文件不存在或超过大小限制')
        raw = path.read_bytes()
        if not raw.startswith(b'PK') or len(raw) > MAX_FILE:
            raise RemoteError('invalid', 'CI/PL文件格式或大小无效')
        body = {'sources': [{'number': number_key(document_number(row, 'orders'), 'orders'),
                              'revision': row.get('_service_revision')} for row in orders],
                'primary': number_key(primary, 'orders'), 'content': base64.b64encode(raw).decode('ascii')}
        body['operation_id'] = operation_id or hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':'),
            ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        result = self.call('cipl.archive', body)
        if result.get('operation_id') != body['operation_id'] or not isinstance(result.get('archive_id'), str):
            raise RemoteError('storage', '服务器归档结果未确认，请保留本机文件')
        return result['archive_id']

    def save(self, filename, data, *, raise_on_conflict=False):
        from utils.json_storage import JsonConflictError
        self.last_write_error = ''
        if not self.local_documents:
            self._load_hints()
        kind = self._collection(filename)
        revision = getattr(data, '_json_version', self.revisions.get(kind))
        if kind not in self.revisions or getattr(data, '_json_writable', True) is not True:
            self.last_write_error = '本地数据版本已失效，请刷新后重试'
            return False
        payload = deepcopy(dict(data))
        local_updates = {}
        if kind in ('quotations', 'orders'):
            key = COLLECTIONS[kind][1]
            for row in payload[key]:
                uploads = {}
                local = {}
                if self.local_documents:
                    row.pop('_service_uploads', None)
                for field in PATH_FIELDS:
                    path = row.pop(field, '')
                    if path:
                        source = Path(path)
                        if not self._document_path(source):
                            raise RemoteError('forbidden', '请选择完整的单据文件路径')
                        if self.local_documents:
                            local[field] = str(source.resolve())
                            continue
                        # These are client-owned output files, never server-side paths.
                        if source.is_file():
                            if source.stat().st_size > MAX_FILE:
                                raise RemoteError('invalid', '附件超过测试版大小限制')
                            uploads[field] = base64.b64encode(source.read_bytes()).decode('ascii')
                            self.path_hints[hashlib.sha256(source.read_bytes()).hexdigest()] = str(source)
                if uploads:
                    row['_service_uploads'] = uploads
                if local:
                    local_updates[self._link_key(kind, row)] = local
        try:
            body = {'collection': kind, 'revision': revision, 'document': payload}
            # Stable for the exact request, including its original revision and bytes.
            # Retrying never silently creates another intent or contacts a legacy write endpoint.
            body['operation_id'] = hashlib.sha256(json.dumps(body, sort_keys=True,
                separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()
            result = self.call('write_once', body)
            if result.get('operation_id') != body['operation_id']:
                self.last_write_error = '服务器未确认本次写入，请刷新核对'
                return False
        except RemoteError as exc:
            self.last_write_error = str(exc) or exc.code
            if exc.code == 'conflict' and raise_on_conflict:
                raise JsonConflictError(str(exc)) from None
            return False
        self.revisions[kind] = result['revision']
        if self.local_documents and local_updates:
            self._remember_links(local_updates)
        if not self.local_documents and client_mode() and self.path_hints:
            import config
            from utils.json_storage import save_json_data
            # A cache failure must not turn a confirmed server commit into a
            # retryable business failure. Hints can be regenerated from blobs.
            save_json_data(Path(config.LOCAL_USER_DIR) / 'download_hints.json', self.path_hints)
        if hasattr(data, '_json_version'):
            data._json_version = result['revision']
        return True

    def _analytics_queue_file(self, username=None):
        import config
        username = self.username if username is None else username
        if not username:
            return None
        identity = hashlib.sha256((self.url + '\n' + username).encode('utf-8')).hexdigest()
        return Path(config.LOCAL_USER_DIR) / 'Analytics' / (identity[:32] + '.json')

    def _load_analytics_queue(self, filename=None):
        filename = filename or self._analytics_queue_file()
        if filename is None:
            return []
        try:
            return json.loads(filename.read_text(encoding='utf-8'))['events']
        except FileNotFoundError:
            return []

    def _append_analytics_events(self, filename, events, *, timeout):
        from utils.json_storage import file_lock
        with file_lock(filename, timeout=timeout):
            pending = {event['event_id']: event for event in self._load_analytics_queue(filename)}
            for event in events:
                pending.setdefault(event['event_id'], event)
            self._store_links(filename, {'events': list(pending.values())})

    def _wake_analytics_worker(self):
        with self._analytics_lock:
            if self._analytics_worker is None:
                self._analytics_worker = threading.Thread(target=self._retry_analytics, daemon=True)
                self._analytics_worker.start()
            self._analytics_wake.set()

    def _retry_analytics(self):
        while True:
            self._analytics_wake.wait(10)
            self._analytics_wake.clear()
            with self._analytics_lock:
                unsaved = list(self._analytics_unsaved.items())
            for (filename, event_id), event in unsaved:
                try:
                    self._append_analytics_events(filename, [event], timeout=0.2)
                except (OSError, ValueError):
                    continue
                with self._analytics_lock:
                    self._analytics_unsaved.pop((filename, event_id), None)
            while self.flush_analytics_events()['flushed']:
                pass

    def flush_analytics_events(self):
        from utils.json_storage import file_lock
        pending = []
        try:
            # Capture the session atomically, then do all network I/O outside the business lock.
            with self.lock:
                token, username = self.token, self.username
            if not token or not username:
                return {'flushed': 0, 'pending': 0}
            filename = self._analytics_queue_file(username)
            if not filename.is_file():
                return {'flushed': 0, 'pending': 0}
            with file_lock(filename):
                pending = self._load_analytics_queue(filename)
            if not pending:
                return {'flushed': 0, 'pending': 0}
            # Keep below the HTTP body limit even with large email metadata.
            batch = pending[:8]
            result = self._request('analytics.report', {'events': batch}, token, timeout=(3, 10))
            acknowledged = set(result['accepted']) | set(result['duplicates'])
            sent = {event['event_id'] for event in batch} & acknowledged
            if sent:
                with file_lock(filename):
                    current = self._load_analytics_queue(filename)
                    remaining = [event for event in current if event['event_id'] not in sent]
                    self._store_links(filename, {'events': remaining})
                return {'flushed': len(sent), 'pending': len(remaining)}
        except Exception:
            pass  # Keep unacknowledged events on disk for the next attempt.
        return {'flushed': 0, 'pending': len(pending)}

    def report_analytics_event(self, module, action, data=None, *, event_id=None, occurred_at=None, username=None):
        from datetime import datetime, timedelta, timezone
        try:
            filename = self._analytics_queue_file(username)
            if filename is None:
                return None
            event_id = event_id or uuid4().hex
            event = {
                'event_id': event_id,
                'module': module,
                'action': action,
                'occurred_at': occurred_at or datetime.now(timezone(timedelta(hours=8))).isoformat(),
                'data': dict(data or {}),
            }
            try:
                self._append_analytics_events(filename, [event], timeout=0.2)
            except (OSError, ValueError):
                with self._analytics_lock:
                    self._analytics_unsaved.setdefault((filename, event_id), event)
            self._wake_analytics_worker()
            return event_id
        except Exception:
            return None

    def report_cipl_generated(self, data, orders=None, primary_invoice_no='', *, operation_id=None):
        """Report CI&PL formal generation metadata without uploading generated files."""
        try:
            invoice = (data or {}).get('invoice') if isinstance((data or {}).get('invoice'), dict) else {}
            buyer = (data or {}).get('buyer') if isinstance((data or {}).get('buyer'), dict) else {}
            fees = (data or {}).get('fees') if isinstance((data or {}).get('fees'), dict) else {}
            totals = (data or {}).get('packing_totals') if isinstance((data or {}).get('packing_totals'), dict) else {}
            inv_no = str(primary_invoice_no or invoice.get('invoice_no') or '').strip()
            if not inv_no:
                return None
            products = (data or {}).get('products') or []
            models = []
            seen_m = set()
            total_qty = 0.0
            for p in products:
                if isinstance(p, dict):
                    m = str(p.get('model') or p.get('name') or '').strip()
                    if m and m.upper() not in seen_m:
                        seen_m.add(m.upper())
                        models.append(m)
                    try:
                        total_qty += float(p.get('qty') or 0)
                    except (TypeError, ValueError):
                        pass
            source_pi_ids = list((data or {}).get('source_pi_ids') or [])
            merged_inv_nos = list((data or {}).get('merged_invoice_nos') or [])
            if orders and not source_pi_ids:
                for o in orders:
                    if isinstance(o, dict):
                        oinv = str(((o.get('invoice') or {}).get('invoice_no')) or '').strip()
                        if oinv and oinv not in merged_inv_nos:
                            merged_inv_nos.append(oinv)
                        pid = str(o.get('pi_id') or o.get('order_id') or (f'PI_{oinv}' if oinv else '')).strip()
                        if pid and pid not in source_pi_ids:
                            source_pi_ids.append(pid)
            meta = {
                'invoice_no': inv_no,
                'order_id': str((data or {}).get('order_id') or f'CIPL_{inv_no}'),
                'source_pi_ids': source_pi_ids,
                'source_invoice_nos': merged_inv_nos or [inv_no],
                'customer_id': str(buyer.get('customer_id') or buyer.get('bill_code') or ''),
                'customer_name': str(buyer.get('company_name') or ''),
                'currency': str((data or {}).get('currency_code') or ((data or {}).get('bank') or {}).get('currency_code') or 'USD'),
                'total_amount': fees.get('total_amount') if 'total_amount' in fees else fees.get('total_price'),
                'models': models,
                'item_count': len(products),
                'total_qty': total_qty if total_qty > 0 else totals.get('qty'),
                'cartons': totals.get('cartons'),
                'gw': totals.get('gw'),
                'nw': totals.get('nw'),
                'volume': totals.get('volume'),
                'shipping_method': str(((data or {}).get('terms') or {}).get('shipping_method') or ''),
                'destination': str(buyer.get('address_country') or ''),
                'doc_date': str(invoice.get('offering_date') or ''),
            }
            return self.report_analytics_event('cipl', 'generate', {
                **meta, 'operation_id': operation_id,
            }, event_id=operation_id)
        except Exception:
            return None


_client = None


def get_client():
    global _client
    if _client is None:
        if os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server':
            from controlled.client_settings import service_url
            try:
                url = service_url(os.environ.get('KULONTOOL_SERVICE_URL', ''))
                _client = Client(url, ca_bundle=os.environ.get('KULONTOOL_SERVICE_CA_BUNDLE') or None)
            except ValueError:
                raise RemoteError('configuration', '服务器连接配置无效；未回退本机服务或共享文件') from None
        else:
            _client = Client(os.environ.get('KULONTOOL_SERVICE_URL', 'http://127.0.0.1:8765'))
    return _client


def install_auth_adapters(namespace):
    """Keep UI signatures while all authority operations run on the server."""
    def authenticate(username, password):
        try:
            return get_client().login(username, password)
        except RemoteError as exc:
            return None, str(exc)
    namespace['authenticate'] = authenticate
    def status():
        try:
            return 'ready' if get_client().call('status')['ready'] else 'error'
        except RemoteError:
            return 'error'
    namespace['admin_setup_status'] = status
    namespace['admin_password_is_initialized'] = lambda: status() == 'ready'
    namespace['ensure_default_admins'] = lambda: status() == 'ready'
    namespace['initialize_admin_password'] = lambda *a, **k: (False, '请在测试服务控制台初始化管理员')
    def wrapper(name):
        def call(*args, **kwargs):
            try:
                return get_client().call('auth.' + name, {'args': list(args), 'kwargs': kwargs})
            except RemoteError as exc:
                from controlled.policy import AUTH_ADMIN
                if name in AUTH_ADMIN or name == 'change_own_password':
                    return False, str(exc)
                raise
        call.__name__ = name
        return call
    for name in AUTH_METHODS:
        namespace[name] = wrapper(name)
    # No raw account replacement or local-only helper is available in client mode.
    namespace['save_users'] = lambda *a, **k: False
    namespace['save_operators'] = lambda *a, **k: False
    namespace['_change_password_local_only'] = lambda *a, **k: (False, '仅服务端操作')
    namespace['_change_own_password_local_only'] = namespace['change_own_password']
