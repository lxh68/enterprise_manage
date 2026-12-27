"""Private CI/PL copies bound to authorized, versioned PI sources."""
import base64
import hashlib
import json

from controlled.authority import reject, ServiceError
from controlled.policy import source_revision
from controlled.write_receipts import Receipts, canonical
from core.document_workflow import merge_pi_orders_for_cipl
from core.permissions import PermissionChecker
from utils import json_storage as storage

INDEX = 'cipl_archives.json'


def valid_id(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def index(authority):
    data = storage.load_json_data(authority.data / INDEX, {'archives': []})
    if (not isinstance(data, dict) or not getattr(data, '_json_writable', False)
            or set(data) != {'archives'} or not isinstance(data['archives'], list)
            or any(not isinstance(r, dict) for r in data['archives'])):
        reject('storage', 'CI/PL归档索引不可读；未覆盖原文件')
    seen = set()
    for row in data['archives']:
        if (not valid_id(row.get('id')) or row['id'] in seen
                or not isinstance(row.get('created_by'), str)
                or not valid_id(row.get('request_hash')) or not valid_id(row.get('sha256'))
                or not isinstance(row.get('sources'), list) or not row['sources']
                or any(not isinstance(s, dict) or set(s) != {'number', 'revision'}
                       or not isinstance(s['number'], str) or not valid_id(s['revision']) for s in row['sources'])):
            reject('storage', 'CI/PL归档索引结构异常；请保留文件')
        seen.add(row['id'])
    return data


def authorized_sources(authority, user, sources):
    if not isinstance(sources, list) or not 1 <= len(sources) <= 100:
        reject('invalid', '请选择有效的PI来源')
    all_orders = authority._load('orders')['orders']
    orders, seen = [], set()
    for ref in sources:
        if (not isinstance(ref, dict) or set(ref) != {'number', 'revision'}
                or not isinstance(ref['number'], str) or not valid_id(ref['revision'])
                or ref['number'] in seen):
            reject('invalid', 'PI来源参数无效')
        seen.add(ref['number'])
        matches = [r for r in all_orders if authority._key(r, 'orders') == ref['number']]
        if len(matches) != 1 or not authority._visible(user, matches[0]):
            reject('forbidden', '无权使用所选PI归档')
        orders.append(matches[0])
    return orders


def handle(authority, user, operation, body):
    if operation == 'file':
        if set(body) != {'archive_id'} or not valid_id(body['archive_id']):
            reject('invalid', '归档标识无效')
        row = next((r for r in index(authority)['archives'] if r['id'] == body['archive_id']), None)
        if not row or not authority._visible(user, row):
            reject('forbidden', '无权读取此CI/PL归档')
        authorized_sources(authority, user, row['sources'])
        raw = authority._blob(row.get('docx_path'))
        if raw is None or hashlib.sha256(raw).hexdigest() != row['sha256']:
            reject('storage', 'CI/PL归档文件不可用或校验失败')
        return {'content': base64.b64encode(raw).decode('ascii'), 'sha256': row['sha256']}
    if operation != 'archive' or set(body) != {'sources', 'primary', 'content', 'operation_id'}:
        reject('invalid', '不支持的CI/PL归档操作')
    if not PermissionChecker(user).can('cipl.generate'):
        reject('forbidden', '无CI/PL生成权限')
    if not valid_id(body['operation_id']) or not isinstance(body['primary'], str):
        reject('invalid', '归档参数无效')
    orders = authorized_sources(authority, user, body['sources'])
    if body['primary'] not in {authority._key(r, 'orders') for r in orders}:
        reject('invalid', '主PI不在所选来源内')
    archive_id = hashlib.sha256(canonical([user['username'].casefold(), body['operation_id']])).hexdigest()
    request_hash = hashlib.sha256(canonical(body)).hexdigest()

    def write(prepare):
        for row, ref in zip(orders, body['sources']):
            if source_revision(row) != ref['revision']:
                reject('conflict', 'PI已变更，请刷新并重新生成CI/PL后归档')
        try:
            merge_pi_orders_for_cipl(orders)
        except (ValueError, TypeError, ArithmeticError):
            reject('invalid', '所选PI客户、币种或金额不兼容，无法归档')
        data = index(authority)
        existing = next((r for r in data['archives'] if r['id'] == archive_id), None)
        if existing:
            raw = authority._blob(existing.get('docx_path'))
            if (existing['request_hash'] != request_hash or raw is None
                    or hashlib.sha256(raw).hexdigest() != existing['sha256']):
                reject('storage', '已有归档不匹配；请保留文件核对')
            prepare(data._json_version, data._json_version)
            return
        row = {'id': archive_id, 'created_by': user['username'], 'sources': body['sources'],
               'primary': body['primary'], 'request_hash': request_hash}
        authority._persist_files(row, {'docx_path': body['content']})
        raw = authority._blob(row['docx_path'])
        if raw is None:
            reject('storage', 'CI/PL归档读回未确认')
        row['sha256'] = hashlib.sha256(raw).hexdigest()
        data['archives'].append(row)
        after = hashlib.sha256(json.dumps(data, indent=4, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        prepare(data._json_version, after)
        if not storage.save_json_data(authority.data / INDEX, data):
            reject('storage', 'CI/PL归档结果未确认，请核对后再操作')

    try:
        result = Receipts(authority.data, 'cipl-archives', INDEX).run(user, body, write)
    except (OSError, ValueError) as exc:
        if isinstance(exc, ServiceError):
            raise
        reject('storage', 'CI/PL归档回执未确认，请保留本机文件并联系维护人员')
    saved = next((r for r in index(authority)['archives'] if r['id'] == archive_id), None)
    raw = authority._blob(saved.get('docx_path')) if saved else None
    if not saved or saved['request_hash'] != request_hash or raw is None or hashlib.sha256(raw).hexdigest() != saved['sha256']:
        reject('storage', 'CI/PL归档当前不可读；请保留本机文件并核对')
    try:
        authority._analytics().record_cipl_archive(
            user, orders, body['primary'], archive_id, body.get('operation_id', ''),
        )
    except Exception:
        pass
    return {**result, 'archive_id': archive_id}
