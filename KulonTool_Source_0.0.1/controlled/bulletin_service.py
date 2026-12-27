"""Authenticated, server-only image jobs.

``bulletin.start`` paints decoration only. ``bulletin.poster`` renders the whole
poster and therefore receives the operator's own copy (name, country, customer and
formatted amount); the portrait photo is never uploaded.
"""
from base64 import b64decode
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import json
import re
import threading
import uuid

from controlled.authority import ServiceError, reject
from controlled.bulletin_prompts import STYLES, background_prompt, poster_prompt
from core.permissions import PermissionChecker, TAB_QUOTE
from utils import json_storage as storage

SYMBOLS = {'USD': '$', 'CNY': '¥', 'EUR': '€', 'GBP': '£'}
RECORD_CURRENCIES = ('USD', 'CNY', 'EUR', 'GBP', 'JPY', 'HKD', 'AUD', 'CAD', 'CHF')
POSTER_KEYS = {'name', 'country', 'customer', 'amount', 'currency'}
RECORD_KEYS = {'template', 'name', 'country', 'customer', 'amount', 'currency', 'share'}
RECORD_REQUIRED_KEYS = {'name', 'country', 'customer', 'amount', 'currency'}
RECORD_QUERY_KEYS = {'start_date', 'end_date', 'employee_ids', 'username', 'page', 'page_size'}
SHANGHAI_TZ = timezone(timedelta(hours=8))


def config(path):
    try:
        document = json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(document, dict) or set(document) != {'base_url', 'api_key', 'model'}:
            raise ValueError()
        base = document['base_url'].rstrip('/')
        parts = urlsplit(base)
        if (parts.scheme != 'https' or not parts.hostname or parts.username or parts.password
                or parts.query or parts.fragment or parts.path not in ('', '/', '/v1')
                or not re.fullmatch(r'[A-Za-z0-9._-]{2,100}', document['model'])
                or not isinstance(document['api_key'], str) or len(document['api_key']) < 20):
            raise ValueError()
        return base, document['api_key'], document['model']
    except (OSError, ValueError, TypeError, KeyError):
        raise ValueError('AI 生图尚未配置；标准模板仍可离线使用') from None


def request_background(path, style, prompt=None):
    """One explicit paid request; adapter accepts only inline image bytes, never remote URLs."""
    import requests
    base, key, model = config(path)
    if prompt is None:
        prompt = background_prompt(style)
    endpoint = base + ('/images/generations' if base.endswith('/v1') else '/v1/images/generations')
    payload = {'model': model, 'prompt': prompt,
               'size': '1024x1536', 'n': 1}
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(endpoint, json=payload, headers={'Authorization': 'Bearer ' + key,
                                    'User-Agent': 'KulonTool/1.0', 'Accept': 'application/json'},
                                    timeout=(10, 120), allow_redirects=False, stream=True)
            if response.status_code != 200:
                if response.status_code == 503:
                    raise ValueError('当前 Key 所属分组没有该生图模型的可用渠道，请检查服务商分组')
                if response.status_code == 403:
                    raise ValueError('生图网关拒绝请求，请检查 Key 权限和请求地址')
                if response.status_code == 429:
                    raise ValueError('生图请求过于频繁或额度不足，请稍后重试')
                raise ValueError(f'AI 生图接口返回 {response.status_code}，请检查模型和请求参数')
            data = bytearray()
            for chunk in response.iter_content(65536):
                data.extend(chunk)
                if len(data) > 12_000_000:
                    raise ValueError('AI 返回图片超过大小限制')
            result = json.loads(data)
        encoded = result['data'][0]['b64_json']
        image = b64decode(encoded, validate=True)
        if not 0 < len(image) <= 8_000_000:
            raise ValueError()
        return encoded
    except ValueError:
        raise
    except Exception:
        raise ValueError('AI 生图连接或返回格式异常，请稍后重试；标准模板仍可使用') from None


def poster_fields(raw):
    """Validate the operator's copy and render the amount exactly as it will be printed."""
    if not isinstance(raw, dict) or set(raw) != POSTER_KEYS:
        reject('invalid', '喜报内容格式无效')
    values = {}
    for key, maximum in (('name', 50), ('country', 80), ('customer', 140)):
        text = ' '.join(str(raw[key]).split())
        if not text or len(text) > maximum:
            reject('invalid', '请填写真实姓名、成交国家和客户名称')
        values[key] = text
    currency = raw['currency']
    if currency not in SYMBOLS:
        reject('invalid', '币种无效')
    try:
        amount = Decimal(str(raw['amount']).replace(',', '').strip())
    except (InvalidOperation, AttributeError, TypeError):
        reject('invalid', '成交金额格式无效')
    if not amount.is_finite() or amount <= 0 or amount > Decimal('999999999999.99'):
        reject('invalid', '成交金额必须大于零且不超过 999999999999.99')
    values['amount'] = f'{SYMBOLS[currency]}{amount:,.2f}'
    return values


def request_poster(path, style, fields):
    return request_background(path, style, poster_prompt(style, fields))


def now_shanghai():
    return datetime.now(SHANGHAI_TZ)


def record_fields(raw):
    """Validate salesperson-entered bulletin fields (without avatar/crop)."""
    if not isinstance(raw, dict) or not (RECORD_REQUIRED_KEYS <= set(raw) <= RECORD_KEYS):
        reject('invalid', '喜报表单字段无效')
    template_raw = raw.get('template', 'order-share')
    if not isinstance(template_raw, str):
        reject('invalid', '喜报模板无效')
    template = template_raw.strip()
    if not template or len(template) > 50 or any(ord(c) < 32 for c in template):
        reject('invalid', '喜报模板无效')
    values = {'template': template}
    for key, maximum in (('name', 50), ('country', 80), ('customer', 140)):
        val = raw.get(key)
        if not isinstance(val, str):
            reject('invalid', '请填写业务员姓名、成交国家和客户名称')
        text = val.strip()
        if not text or len(text) > maximum or any(ord(c) < 32 for c in text):
            reject('invalid', '请填写业务员姓名、成交国家和客户名称')
        values[key] = text
    currency = raw.get('currency')
    if currency not in RECORD_CURRENCIES:
        reject('invalid', '币种无效')
    values['currency'] = currency
    raw_amount = raw.get('amount')
    if isinstance(raw_amount, bool) or not isinstance(raw_amount, (str, int)):
        reject('invalid', '成交金额格式无效')
    amount_str = str(raw_amount).strip()
    if not amount_str or len(amount_str) > 100 or not re.fullmatch(r'(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{0,12})?', amount_str):
        reject('invalid', '成交金额格式无效')
    try:
        amount = Decimal(amount_str.replace(',', ''))
    except InvalidOperation:
        reject('invalid', '成交金额格式无效')
    if not amount.is_finite() or amount <= 0:
        reject('invalid', '成交金额必须大于零')
    values['amount'] = format(amount, ',f')
    share_raw = raw.get('share', '')
    if not isinstance(share_raw, str):
        reject('invalid', '签单分享内容格式无效')
    share = share_raw.replace('\r\n', '\n').replace('\r', '\n').replace('\t', '    ').strip()
    if len(share) > 1200 or any(ord(c) < 32 and c != '\n' for c in share):
        reject('invalid', '签单分享文字过长或包含无效字符')
    values['share'] = share
    return values


class BulletinBackend:
    def __init__(self, authority, generate=request_background):
        self.authority, self.generate = authority, generate
        self.jobs, self.lock = {}, threading.RLock()

    @property
    def records_path(self):
        return self.authority.data / 'bulletin_records.json'

    def _user(self, token):
        with self.authority.lock:
            user = deepcopy(self.authority._account(token))
        if user.get('enabled') is False:
            reject('forbidden', '当前账号不可使用喜报模块')
        if user.get('must_change_password'):
            reject('password_change_required', '请先修改密码')
        return user

    def account(self, token):
        user = self._user(token)
        if not PermissionChecker(user).can(TAB_QUOTE):
            reject('forbidden', '当前账号不可使用喜报模块')
        return user['username'].casefold()

    def _load_records(self):
        document = storage.load_json_data(self.records_path, {'records': []})
        if (not isinstance(document, dict) or not getattr(document, '_json_writable', False)
                or not isinstance(document.get('records'), list)
                or any(not isinstance(row, dict) for row in document['records'])):
            reject('storage', '喜报记录数据不可读，请联系管理员；未覆盖原文件')
        return document

    @staticmethod
    def _public_record(record):
        result = deepcopy(record)
        result.pop('request_id', None)
        return result

    def save_record(self, user, body):
        if user.get('role') != 'admin' and not PermissionChecker(user).can(TAB_QUOTE):
            reject('forbidden', '当前账号不可使用喜报模块')
        if not isinstance(body, dict) or 'form' not in body or not (set(body) <= {'form', 'request_id'}):
            reject('invalid', '喜报保存请求参数无效')
        request_id = body.get('request_id')
        if request_id is not None:
            if not isinstance(request_id, str) or not re.fullmatch(r'[0-9a-fA-F]{16,64}', request_id):
                reject('invalid', '喜报提交标识无效')
            request_id = request_id.lower()
        fields = record_fields(body['form'])
        owner_key = user['username'].casefold()
        with self.lock:
            document = self._load_records()
            if request_id:
                existing = next(
                    (row for row in document['records']
                     if isinstance(row.get('username'), str)
                     and row['username'].casefold() == owner_key
                     and row.get('request_id') == request_id),
                    None,
                )
                if existing is not None:
                    if any(existing.get(k) != fields.get(k) for k in RECORD_KEYS):
                        reject('conflict', '重复提交的喜报标识与上次内容不一致')
                    return {'record': self._public_record(existing)}
            now_dt = now_shanghai()
            record = {
                'id': uuid.uuid4().hex,
                'username': user['username'],
                'display_name': user.get('display_name') or user['username'],
                'department_id': user.get('department_id') or '',
                'department_name': user.get('department_name') or '',
                **fields,
                'record_date': now_dt.strftime('%Y-%m-%d'),
                'created_at': now_dt.isoformat(timespec='seconds'),
            }
            if request_id:
                record['request_id'] = request_id
            document['records'].append(record)
            if not storage.save_json_data(self.records_path, document):
                reject('storage', '喜报记录保存未确认，请稍后重试')
            return {'record': self._public_record(record)}

    def list_records(self, user, body):
        is_admin = user.get('role') == 'admin'
        if not is_admin and not PermissionChecker(user).can(TAB_QUOTE):
            reject('forbidden', '当前账号无权查看喜报记录')
        if not isinstance(body, dict) or not (set(body) <= RECORD_QUERY_KEYS):
            reject('invalid', '喜报查询参数无效')

        def parse_day(key):
            raw_day = body.get(key)
            if raw_day is None or raw_day == '':
                return ''
            if not isinstance(raw_day, str):
                reject('invalid', '日期参数格式无效')
            text = raw_day.strip()
            try:
                date.fromisoformat(text)
            except ValueError:
                reject('invalid', '日期参数格式无效，请使用 YYYY-MM-DD')
            return text

        start_date = parse_day('start_date')
        end_date = parse_day('end_date')
        if start_date and end_date and start_date > end_date:
            reject('invalid', '开始日期不能晚于结束日期')

        explicit_scope = False
        requested: list[str] = []
        if 'employee_ids' in body and body['employee_ids'] is not None:
            explicit_scope = True
            raw_ids = body['employee_ids']
            if isinstance(raw_ids, str):
                requested = [item.strip().casefold() for item in raw_ids.split(',') if item.strip()]
            elif isinstance(raw_ids, list) and all(isinstance(item, str) for item in raw_ids):
                requested = [item.strip().casefold() for item in raw_ids if item.strip()]
            else:
                reject('invalid', 'employee_ids 参数格式无效')
        elif 'username' in body and body['username'] is not None and body['username'] != '':
            if not isinstance(body['username'], str):
                reject('invalid', 'username 参数格式无效')
            explicit_scope = True
            uname = body['username'].strip().casefold()
            if uname:
                requested = [uname]

        if not is_admin:
            own = user['username'].casefold()
            if explicit_scope and any(item != own for item in requested):
                reject('forbidden', '无权查看其他业务员的喜报记录')
            scoped = set(requested) if explicit_scope else {own}
        else:
            scoped = set(requested) if explicit_scope else None

        paginated = ('page' in body and body['page'] is not None) or ('page_size' in body and body['page_size'] is not None)
        page = 1
        page_size = 20
        if paginated:
            try:
                page = int(body.get('page', 1)) if body.get('page') is not None else 1
                page_size = int(body.get('page_size', 20)) if body.get('page_size') is not None else 20
            except (TypeError, ValueError):
                reject('invalid', '分页参数无效')
            if isinstance(body.get('page'), bool) or isinstance(body.get('page_size'), bool) or page < 1 or not 1 <= page_size <= 200:
                reject('invalid', '分页参数超出范围')

        with self.lock:
            document = self._load_records()
            filtered = []
            for row in document['records']:
                uname_key = str(row.get('username') or '').strip().casefold()
                if scoped is not None and uname_key not in scoped:
                    continue
                rec_date = str(row.get('record_date') or '')
                if start_date and rec_date < start_date:
                    continue
                if end_date and rec_date > end_date:
                    continue
                filtered.append(self._public_record(row))

        filtered.sort(key=lambda r: (str(r.get('created_at') or ''), str(r.get('id') or '')), reverse=True)
        total = len(filtered)
        if paginated:
            offset = (page - 1) * page_size
            items = filtered[offset:offset + page_size]
            return {'items': items, 'total': total, 'page': page, 'page_size': page_size}
        return {'items': filtered, 'total': total}

    def handle_http_get(self, raw_path, headers):
        try:
            auth_headers = headers.get_all('Authorization', []) if hasattr(headers, 'get_all') else [headers.get('Authorization', '')]
            auth_headers = [h for h in auth_headers if h]
            if len(auth_headers) > 1:
                raise ServiceError('invalid', '认证头无效')
            header = auth_headers[0] if auth_headers else ''
            token = header[7:].strip() if header.startswith('Bearer ') else ''
            if not token:
                raise ServiceError('unauthorized', '未提供有效的 Bearer 登录凭证')
            user = self._user(token)

            parsed = urlsplit(raw_path)
            path = parsed.path.rstrip('/') or '/'
            if path != '/api/bulletins':
                raise ServiceError('not_found', '不支持的喜报接口路径')
            raw_qs = parse_qs(parsed.query, keep_blank_values=False)
            params = {k: v[-1] for k, v in raw_qs.items() if v}
            data = self.list_records(user, params)
            return 200, {'ok': True, 'data': data}
        except ServiceError as exc:
            status = {
                'unauthorized': 401,
                'password_change_required': 403,
                'permissions_changed': 403,
                'forbidden': 403,
                'not_found': 404,
                'conflict': 409,
                'busy': 503,
            }.get(exc.code, 400)
            return status, {'ok': False, 'code': exc.code, 'message': str(exc)}
        except ValueError as exc:
            return 400, {'ok': False, 'code': 'invalid', 'message': str(exc)}
        except Exception:
            return 500, {'ok': False, 'code': 'internal', 'message': '喜报查询服务暂时不可用'}

    def handle(self, operation, body, token):
        action = operation.removeprefix('bulletin.')
        if action == 'save_record':
            user = self._user(token)
            return self.save_record(user, body)
        if action in ('records', 'list_records'):
            user = self._user(token)
            return self.list_records(user, body)
        owner = self.account(token)
        if action == 'status' and not body:
            try:
                config(self.authority.data / 'bulletin_ai.json')
                configured = True
            except ValueError:
                configured = False
            return {'ai_configured': configured}
        if action == 'job' and set(body) == {'job_id'}:
            with self.lock:
                job = self.jobs.get(body['job_id'])
                if not job or job['owner'] != owner:
                    reject('invalid', '生图任务不存在或已失效')
                return {key: value for key, value in job.items() if key != 'owner'}
        if action not in ('start', 'poster') or body.get('style') not in STYLES:
            reject('invalid', '喜报生图请求无效')
        if action == 'poster':
            if set(body) != {'style', 'fields'}:
                reject('invalid', '喜报生图请求无效')
            fields = poster_fields(body['fields'])
        else:
            if set(body) != {'style'}:
                reject('invalid', '喜报生图请求无效')
            fields = None
        path = self.authority.data / 'bulletin_ai.json'
        config(path)  # Fail before reserving a paid job.
        with self.lock:
            if any(job['owner'] == owner and job['status'] == 'running' for job in self.jobs.values()):
                reject('busy', '已有一项生图任务进行中，请等待结果')
            identity = uuid.uuid4().hex
            self.jobs[identity] = {'owner': owner, 'job_id': identity, 'status': 'running', 'image': '', 'message': ''}
            while len(self.jobs) > 20:
                old = next((key for key, row in self.jobs.items() if row['status'] != 'running'), None)
                if old is None: break
                self.jobs.pop(old)
        def work():
            try:
                prompt = poster_prompt(body['style'], fields) if fields else None
                image = self.generate(path, body['style'], prompt)
                outcome = {'status': 'done', 'image': image, 'message': ''}
            except Exception as error:
                outcome = {'status': 'error', 'image': '', 'message': str(error)[:180] if isinstance(error, ValueError) else 'AI 生图失败，请稍后重试'}
            with self.lock:
                self.jobs[identity].update(outcome)
        threading.Thread(target=work, daemon=True, name='bulletin-background').start()
        return {'job_id': identity}
