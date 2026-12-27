"""Cooperating desktop document access; filesystem permissions remain essential.

No row-level security is possible against users directly editing shared JSON.
The operation lock covers authorization, generated files and history together;
the existing JSON revision/replace protocol still guards the final commit.
"""
import os
import re
import threading
from contextlib import contextmanager
from copy import deepcopy

from core.excel_generator import sanitize_filename_component
from utils.data_handler import load_json_data
from utils.json_storage import file_lock
from config import DATA_DIR


class DocumentAccessError(ValueError):
    pass


_held = threading.local()
_OUTPUT_GUARD = os.path.join(DATA_DIR, 'document_outputs')


def _path(path):
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def document_guard_held(path):
    return _path(path) in getattr(_held, 'paths', set())


@contextmanager
def document_guard(path):
    """Reentrant per thread; cross-process sidecar lock for upgraded writers."""
    key = _path(path)
    if document_guard_held(path):
        yield
        return
    # All generators share one filename namespace, including CI/PL (which has
    # no independent history). Always acquire this guard before a store guard.
    if key != _path(_OUTPUT_GUARD):
        with document_guard(_OUTPUT_GUARD):
            with _document_store_guard(key):
                yield
        return
    with _document_store_guard(key):
        yield


@contextmanager
def _document_store_guard(key):
    with file_lock(key + '.access'):
        paths = getattr(_held, 'paths', None)
        if paths is None:
            paths = _held.paths = set()
        paths.add(key)
        try:
            yield
        finally:
            paths.remove(key)


def quote_version_number(number, marker):
    """Exact filename/body versioning rule shared by authorization and UI."""
    value = str(number or '').strip()
    marker = str(marker or '').strip().upper()[:1]
    if not marker:
        return value
    match = re.search(r'(?<![0-9A-Za-z])(\d{6})', value)
    if not match:
        return value + marker
    end = match.end()
    while end < len(value) and value[end].upper() in {'F', 'S'}:
        end += 1
    return value[:match.start()] + match.group(1) + marker + value[end:]


def actor_name(perm):
    name = getattr(perm, 'username', '')
    return name.strip() if isinstance(name, str) else ''


def is_document_admin(perm):
    return bool(actor_name(perm)) and getattr(perm, 'role', '') == 'admin'


def can_access_document(perm, record):
    if not actor_name(perm) or not isinstance(record, dict):
        return False
    if is_document_admin(perm):
        return True
    owner = record.get('created_by')
    return isinstance(owner, str) and bool(owner.strip()) and owner.strip().casefold() == actor_name(perm).casefold()


def document_number(record, kind):
    if not isinstance(record, dict):
        return ''
    if kind == 'quotations':
        value = record.get('quote_no')
    else:
        invoice = record.get('invoice')
        value = invoice.get('invoice_no') if isinstance(invoice, dict) else None
    return value.strip() if isinstance(value, str) else ''


def number_key(number, kind):
    value = number.strip() if isinstance(number, str) else ''
    if not value:
        raise DocumentAccessError('单据编号为空或格式错误')
    if kind == 'quotations':
        # F/S are Word presentation versions of the same quotation number.
        value = quote_version_number(value, 'F')
    return sanitize_filename_component(value).casefold()


def load_documents(path, kind):
    log = load_json_data(path, {kind: []})
    if (not isinstance(log, dict) or getattr(log, '_json_writable', True) is not True
            or not isinstance(log.get(kind), list)
            or any(not isinstance(row, dict) or not document_number(row, kind) for row in log[kind])):
        raise DocumentAccessError('单据历史不可读或结构异常，请先备份并检查')
    return log, log[kind]


def find_document(rows, kind, number, perm, *, required=True):
    if not actor_name(perm):
        raise DocumentAccessError('登录身份不可用，请重新登录')
    key = number_key(number, kind)
    matches = [row for row in rows if document_number(row, kind) and number_key(document_number(row, kind), kind) == key]
    if len(matches) > 1:
        raise DocumentAccessError('存在重复或文件名冲突的单据编号，请由管理员核查')
    if not matches:
        if required:
            raise DocumentAccessError('单据不存在或已变更，请刷新')
        return None
    if not can_access_document(perm, matches[0]):
        raise DocumentAccessError('无权操作其他员工或归属不明的单据')
    return matches[0]


def prepare_document(rows, kind, record, perm):
    """Check persisted ownership, never trust an employee's incoming owner."""
    number = document_number(record, kind)
    existing = find_document(rows, kind, number, perm, required=False)
    result = deepcopy(record)
    if existing is not None:
        # Cross-user admin edits keep the original owner and stable identities.
        for field in ('created_by', 'created_by_name', 'created_at', 'quotation_id', 'pi_id', 'order_id'):
            if field in existing:
                result[field] = existing[field]
            elif field in ('created_by', 'created_by_name'):
                result.pop(field, None)
    else:
        owner = record.get('created_by')
        if not is_document_admin(perm) or not isinstance(owner, str) or not owner.strip():
            result['created_by'] = actor_name(perm)
            result['created_by_name'] = getattr(perm, 'display_name', '') or actor_name(perm)
    return existing, result


def upsert_document(rows, kind, record, perm):
    existing, result = prepare_document(rows, kind, record, perm)
    if existing is None:
        rows.append(result)
    else:
        rows[rows.index(existing)] = result
    return result


def write_failure_text(default='保存失败，请刷新后重试'):
    """Explain a refused write instead of a bare failure.

    The service rejects writes it cannot attribute (for example a PI number
    already registered by another salesperson). Without the reason, staff only
    see "保存失败" and retry blindly.
    """
    try:
        from controlled.client import client_mode, get_client
        if not client_mode():
            return default
        detail = str(getattr(get_client(), 'last_write_error', '') or '').strip()
    except Exception:
        return default
    if not detail:
        return default
    if '无权操作此记录' in detail:
        return ('该发票号已由其他业务员登记在服务器，你的账号不能覆盖他人的记录。\n'
                '请让原业务员在其账号下生成 CI & PL，或联系管理员把该单据的归属调整给你后重试')
    return f'{default}（{detail}）'


def authorize_output_path(path, perm, order_file, quotation_file):
    """Check cross-type filenames and known archived/output paths before writing.

    Hold document_guard throughout this check, generation and history commit.
    An unregistered existing file cannot be safely attributed to an employee.
    """
    if not actor_name(perm):
        raise DocumentAccessError('登录身份不可用，请重新登录')
    target = _path(path)
    from controlled.client import client_mode, get_client
    if client_mode() and get_client().local_documents and not get_client()._document_path(target):
        raise DocumentAccessError('请选择完整的单据文件路径')
    filename = os.path.basename(target).casefold()
    recognized = False
    for source, kind in ((order_file, 'orders'), (quotation_file, 'quotations')):
        _, records = load_documents(source, kind)
        for row in records:
            paths = { _path(value) for key, value in row.items()
                      if key.endswith('_path') and isinstance(value, str) and value }
            names = set()
            number = document_number(row, kind)
            if number:
                if kind == 'orders':
                    safe = sanitize_filename_component(number).casefold()
                    names.update((safe + '.docx', 'ci & pl for ' + safe + '.docx'))
                else:
                    names.update(sanitize_filename_component(quote_version_number(number, marker)).casefold() + '.docx' for marker in ('F', 'S'))
            if target in paths or filename in names:
                if not can_access_document(perm, row):
                    raise DocumentAccessError('输出文件名与其他员工或归属不明的单据冲突，请更换编号')
                # A same-named file in an unrelated directory is not proof of
                # ownership. CI/PL and F/S variants are recognized only beside
                # a registered generated file belonging to the same source.
                if target in paths or any(os.path.dirname(value) == os.path.dirname(target) for value in paths):
                    recognized = True
    if os.path.exists(path) and not recognized and not is_document_admin(perm):
        raise DocumentAccessError('已有输出文件无法确认归属，请更换编号或由管理员核查')
