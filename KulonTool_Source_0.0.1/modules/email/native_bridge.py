"""Fixed native actions. Session credentials remain on the existing Python client."""
from copy import deepcopy
import json
import threading

from .domain import EmailError, EmailRequest, MAX_REQUEST_BYTES, require
from .remote import EmailRemote
from .vendor.registry import SIGNATURE_EMAILS

MESSAGES = {
    'SESSION_EXPIRED': '登录已失效、权限已变更或账号已切换，请在设置中刷新页面；登录过期时需重新登录。',
    'FORBIDDEN': '当前账号、部门或业务员签名未获授权。',
    'CATALOG_CONFLICT': '产品目录已变更或不可用，请刷新后重试。',
    'FEATURE_UNAVAILABLE': '当前服务或运行环境尚未提供此邮件能力。',
    'VALIDATION': '邮件输入格式或范围无效，请检查后重试。',
    'UNAVAILABLE': '邮件服务暂时不可用，请稍后重试。',
    'CLOSED': '邮件窗口已关闭。',
    'EXPORT_FAILED': '邮件导出未完成，请保留当前编辑内容。',
    'EXPORT_TOO_LARGE': '导出图片内容过大，请减少产品或图片后重试。',
}
ERROR_CODES = {'unauthorized': 'SESSION_EXPIRED', 'permissions_changed': 'SESSION_EXPIRED',
               'password_change_required': 'SESSION_EXPIRED', 'forbidden': 'FORBIDDEN',
               'configuration': 'FEATURE_UNAVAILABLE', 'unavailable': 'UNAVAILABLE',
               'tls': 'UNAVAILABLE', 'invalid': 'VALIDATION', 'storage': 'UNAVAILABLE'}
# Preview CTA buttons may only address known company mailboxes; anything else is refused.
ALLOWED_CTA_EMAILS = frozenset(address.lower() for address in SIGNATURE_EMAILS.values()) | {'sales@kulon.com'}


class NativeEmailBridge:
    def __init__(self, client, renderer=None, *, theme='light', mailto_opener=None):
        require(theme in ('light', 'dark'), 'unsupported host theme')
        self._client = client
        self._remote = EmailRemote(client)
        self._renderer = renderer
        self._theme = theme
        self._mailto_opener = mailto_opener
        self._identity = (client.token, client.username)
        self._closed = threading.Event()
        self._download_lock = threading.Lock()
        self._downloads = {}
        self._draft_lock = threading.Lock()
        self._draft = None
        self._draft_revision = -1

    def close(self):
        self._closed.set()
        with self._download_lock:
            self._downloads.clear()
        with self._draft_lock:
            self._draft = None

    def _check(self):
        require(not self._closed.is_set(), 'closed', 'CLOSED')
        require(bool(self._identity[0]) and self._identity == (self._client.token, self._client.username),
                'session changed', 'SESSION_EXPIRED')

    def _payload(self, payload):
        require(isinstance(payload, dict), 'object required')
        try:
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
        except (TypeError, ValueError, RecursionError):
            raise EmailError('VALIDATION', 'invalid JSON') from None
        require(len(raw) <= MAX_REQUEST_BYTES, 'request exceeds byte limit')
        return json.loads(raw)

    def _run(self, work):
        try:
            self._check()
            result = work()
            self._check()
            return {'ok': True, 'result': result}
        except Exception as error:
            original = getattr(error, 'code', '')
            code = ERROR_CODES.get(original, original if original in MESSAGES else 'UNAVAILABLE')
            # Do not reflect arbitrary exception strings, tokens, URLs, paths or request bodies to JS.
            return {'ok': False, 'error': {'code': code, 'message': MESSAGES[code]}}

    def bootstrap(self, payload=None):
        def work():
            require(not self._payload({} if payload is None else payload), 'bootstrap takes no identity')
            result = deepcopy(self._remote.bootstrap())
            require(isinstance(result, dict) and result.get('contract_version') == 'email-v1',
                    'unsupported email contract', 'FEATURE_UNAVAILABLE')
            # Keep a fixed public response rather than forwarding future server fields into the page.
            fields = ('contract_version', 'catalog_version', 'signatures', 'selected_signature_id', 'categories', 'templates')
            public = {key: result[key] for key in fields}
            notice = result.get('notice', '邮件生成器')
            require(isinstance(notice, str) and len(notice) <= 500, 'invalid service notice')
            public.update(mode='controlled', notice=notice, copy_available=result.get('export_available') is True,
                          export_available=result.get('export_available') is True and self._renderer is not None,
                          theme=self._theme)
            with self._draft_lock:
                public['draft'] = deepcopy(self._draft)
                public['draft_revision'] = self._draft_revision
            return public
        return self._run(work)

    def save_draft(self, payload):
        def work():
            data = self._payload(payload)
            require(set(data) == {'revision', 'draft'}, 'invalid draft envelope')
            revision, draft = data['revision'], data['draft']
            require(type(revision) is int and 0 <= revision <= 1_000_000_000, 'invalid draft revision')
            require(isinstance(draft, dict) and set(draft) == {
                'template_id', 'salesperson_id', 'products', 'content'}, 'invalid draft fields')
            require(all(isinstance(draft[key], str) and len(draft[key]) <= 200
                        for key in ('template_id', 'salesperson_id')), 'invalid draft identity')
            require(isinstance(draft['products'], list) and len(draft['products']) <= 8,
                    'invalid draft products')
            require(isinstance(draft['content'], dict), 'invalid draft content')
            require(len(json.dumps(draft, ensure_ascii=False).encode('utf-8')) <= 128 * 1024,
                    'draft exceeds byte limit')
            with self._draft_lock:
                if revision > self._draft_revision:
                    self._draft = deepcopy(draft)
                    self._draft_revision = revision
            return {'saved': True}
        return self._run(work)

    def products(self, payload):
        def work():
            data = self._payload(payload)
            require(set(data) <= {'q', 'category', 'imageOnly', 'offset', 'limit'}, 'invalid query fields')
            require(data.get('imageOnly', 'false') in ('true', 'false'), 'invalid image filter')
            require(all(isinstance(data.get(key, default), str) and data.get(key, default).isdigit()
                        for key, default in (('offset', '0'), ('limit', '80'))), 'invalid pagination')
            return self._remote.products(query=data.get('q', ''), category=data.get('category', ''),
                                         image_only=data.get('imageOnly', 'false') == 'true',
                                         offset=int(data.get('offset', '0')), limit=int(data.get('limit', '80')))
        return self._run(work)

    def prepare(self, payload):
        def work():
            data = self._payload(payload)
            require(data.get('format') in ('preview', 'html'), 'invalid preparation format')
            result = self._remote.prepare(data)
            self._check()
            return result
        return self._run(work)

    def export(self, payload):
        def work():
            data = self._payload(payload)
            require(data.get('format') in ('png', 'eml'), 'invalid export format')
            require(self._renderer is not None, 'renderer not configured', 'FEATURE_UNAVAILABLE')
            prepared = self._remote.prepare(data)
            self._check()
            result = self._renderer(deepcopy(prepared), data['format'])
            # Rendering runs after Client.call has released its lock. Recheck permissions/version after it.
            self._check()
            fresh = self._remote.prepare(data)
            require(fresh == prepared, 'directory or signature changed', 'CATALOG_CONFLICT')
            require(isinstance(result, dict) and isinstance(result.get('body'), str), 'invalid export', 'EXPORT_FAILED')
            expected = ('eml', 'message/rfc822') if data['format'] == 'eml' else ('png-render-input', 'text/html')
            require((result.get('kind'), result.get('contentType')) == expected, 'invalid export type', 'EXPORT_FAILED')
            require(len(result['body'].encode('utf-8')) <= 32 * 1024 * 1024, 'export exceeds limit', 'EXPORT_FAILED')
            public = {key: result.get(key, '') for key in ('kind', 'contentType', 'body', 'subject')}
            # Reviewed tkwry 0.1.9 has a 10 MiB envelope cap; leave room for its wrapper.
            require(len(json.dumps(public, ensure_ascii=False, allow_nan=False).encode('utf-8')) <= 8 * 1024 * 1024,
                    'native export exceeds transport limit', 'EXPORT_TOO_LARGE')
            return public
        return self._run(work)

    def track_output(self, payload):
        def work():
            data = self._payload(payload)
            require(set(data) <= {'request', 'event_id', 'url'}, 'invalid output receipt')
            request, event_id, url = data['request'], data['event_id'], data.get('url')
            fmt = EmailRequest.from_payload(request).format
            require(isinstance(event_id, str) and len(event_id) == 36, 'invalid output ID')
            if fmt == 'html':
                require(url is None, 'invalid clipboard receipt')
                self._record_output(fmt, request, event_id)
            else:
                require(fmt in ('eml', 'png') and isinstance(url, str)
                        and url.startswith('blob:http://127.0.0.1:') and len(url) <= 150,
                        'invalid download receipt')
                with self._download_lock:
                    if len(self._downloads) >= 64:
                        self._downloads.pop(next(iter(self._downloads)))
                    self._downloads[url] = (fmt, request, event_id)
            return {}
        return self._run(work)

    def download_complete(self, download, success):
        with self._download_lock:
            pending = self._downloads.pop(download.url, None)
        if pending and success and not self._closed.is_set():
            self._record_output(*pending)

    def _record_output(self, fmt, request, event_id):
        self._client.report_analytics_event('email', fmt, {'request': request},
                                            event_id=event_id, username=self._identity[1])

    def open_mailto(self, payload):
        """Open a preview CTA mailto: link in the OS mail client after strict validation."""
        def work():
            data = self._payload(payload)
            require(set(data) <= {'url'}, 'invalid mailto request')
            url = data.get('url')
            require(isinstance(url, str) and 7 <= len(url) <= 2000, 'invalid mail link', 'VALIDATION')
            require(not any(character in url for character in '\r\n\t'), 'invalid mail link', 'VALIDATION')
            require(url[:7].lower() == 'mailto:', 'invalid mail link', 'VALIDATION')
            address = url[7:].split('?', 1)[0].strip().lower()
            require(address in ALLOWED_CTA_EMAILS, 'unsupported mail recipient', 'FORBIDDEN')
            require(self._mailto_opener is not None, 'host cannot open mail links', 'FEATURE_UNAVAILABLE')
            self._mailto_opener(url)
            return {}
        return self._run(work)

    def actions(self):
        return {'email_bootstrap': self.bootstrap, 'email_products': self.products,
                'email_prepare': self.prepare, 'email_export': self.export,
                'email_track_output': self.track_output, 'email_open_mailto': self.open_mailto,
                'email_save_draft': self.save_draft}
