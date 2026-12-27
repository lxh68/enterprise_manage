"""In-memory review data shared by procurement WebViews in one client session."""
from threading import Lock
from weakref import WeakKeyDictionary
from base64 import b64encode
import json
import os
from pathlib import Path

_lock = Lock()
_sessions = WeakKeyDictionary()
_MAX_STATE = 24000


def _review_folder():
    folder = os.environ.get('KULONTOOL_PROCUREMENT_REVIEW_DIR')
    return Path(folder) if folder else None


def load_review_orders():
    folder = _review_folder()
    if folder is None:
        return None
    for name in ('orders.json', 'order.json'):
        path = folder / name
        if not path.is_file():
            continue
        if path.stat().st_size > _MAX_STATE:
            raise ValueError('本地订单文件超过大小限制')
        return json.loads(path.read_text(encoding='utf-8'))
    return None


def render_review_pdf_page(page_number, document_id=None):
    import fitz

    folder = _review_folder()
    if folder is None:
        raise ValueError('当前演练未配置 PI 原件')
    pdf = folder / 'original-pi.pdf'
    if document_id is not None:
        orders = load_review_orders()
        if (not isinstance(document_id, str) or not document_id.isascii()
                or not document_id.isdecimal() or not isinstance(orders, list)
                or not any((order.get('pi') or {}).get('documentId') == document_id for order in orders)):
            raise ValueError('PI 文件编号无效')
        pdf = folder / (document_id + '.pdf')
    if not pdf.is_file():
        raise ValueError('本机 PI 原件不存在')
    if pdf.stat().st_size > 20 * 1024 * 1024:
        raise ValueError('PI 文件超过本地预览大小限制')
    with pdf.open('rb') as stream:
        if stream.read(5) != b'%PDF-':
            raise ValueError('PI 原件格式无效')
    with fitz.open(pdf) as doc:
        return render_pdf_page(doc, page_number)


def render_pdf_page(doc, page_number):
    import fitz

    if doc.needs_pass:
        raise ValueError('此 PI PDF 已加密，无法预览')
    if not 1 <= page_number <= len(doc):
        raise ValueError('PDF 页码超出范围')
    page = doc[page_number - 1]
    scale = min(2.5, 1800 / max(page.rect.width, page.rect.height, 1))
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    image = b64encode(pixmap.tobytes('jpeg', jpg_quality=88)).decode('ascii')
    return {'pages': len(doc), 'page': page_number, 'image': image}


def review_snapshot(client, identity, data, *, update=False):
    if identity != (client.token, client.username):
        raise PermissionError('登录状态已变化，请重新打开采购模块')
    with _lock:
        saved_identity, revision, state = _sessions.get(client, (None, 0, None))
        if saved_identity != identity:
            revision, state = 0, None
        if update:
            if set(data) != {'revision', 'state'} or type(data['revision']) is not int:
                raise ValueError('演练版本无效')
            if data['revision'] != revision:
                raise ValueError('其他页面已更新样例，请刷新后重试')
            proposed = data['state']
            if (not isinstance(proposed, dict) or not {'lists', 'receipts'} <= proposed.keys()
                    or proposed.keys() - {'lists', 'receipts', 'suppliers', 'sourceOrders'}):
                raise ValueError('演练记录无效')
            if not all(isinstance(rows, list) and len(rows) <= 100 for rows in proposed.values()):
                raise ValueError('样例记录过多或格式无效')
            revision, state = revision + 1, proposed
            _sessions[client] = identity, revision, state
        elif data:
            raise ValueError('读取演练记录无需参数')
        return {'revision': revision, 'state': state}
