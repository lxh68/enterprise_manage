"""Read-only sales order projection for procurement and the dispatch contract."""
from base64 import b64encode
import io
import json
from math import isfinite
from pathlib import Path
import re
from typing import Protocol
from urllib.parse import urlsplit

from .review_state import render_pdf_page

_IMAGE_DATA_CACHE: dict[str, str] = {}
_ALLOWED_IMAGE_HOSTS = {'cdncerespuc.fumamx.com', 'file.fumamx.com', 'img.fumamx.com', 'oss.fumamx.com'}


class SalesOrderQueryError(RuntimeError):
    pass


def _text(row, field):
    value = row.get(field)
    return str(value).strip()[:500] if isinstance(value, (str, int, float)) else ''


def _label(row, field):
    converted = row.get('_convert')
    return _text(converted, field) if isinstance(converted, dict) else ''


def _date(row):
    value = _text(row, 'deliveryDate') or _label(row, 'deliveryDate')
    match = re.match(r'^\d{4}-\d{2}-\d{2}', value)
    return match[0] if match else ''


def _number(row, field):
    try:
        value = float(row[field])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return value if isfinite(value) else None


def _header(row):
    return {
        'orderNo': _text(row, 'billCode'), 'customer': _text(row, 'custName') or _label(row, 'custName'),
        'salesperson': _label(row, 'saleCtId'), 'deliveryDate': _date(row),
    }


class FumengOrderSource:
    def __init__(self, client, review_orders=None):
        self.client = client
        self.review_orders = review_orders or {}

    def _head(self, order_no):
        rows = self.client.sales_order_structure(1, bill_code=order_no)
        return next((row for row in rows if _text(row, 'billCode').casefold() == order_no.casefold()), None)

    def list_orders(self, query, offset, limit):
        order_numbers = (query,) if query else self.review_orders
        orders = [_header(head) for number in order_numbers if (head := self._head(number)) is not None]
        return {'items': orders[offset:offset + limit], 'total': len(orders)}

    def _pi_attachment(self, order_no, head):
        expected = self.review_orders.get(order_no) or (order_no + '.pdf')
        files = head.get('attachmentFile')
        if not isinstance(files, list):
            return None
        for attachment in files:
            if not isinstance(attachment, dict) or _text(attachment, 'name').casefold() != expected.casefold():
                continue
            link = attachment.get('url')
            if not isinstance(link, str):
                continue
            try:
                url = urlsplit(link)
                if (url.scheme == 'https' and url.hostname in {'cdncerespuc.fumamx.com', 'file.fumamx.com'}
                        and url.port in (443, None) and not url.username and not url.password):
                    return attachment
            except ValueError:
                continue
        return None

    def _line_image_data_url(self, row, model, code):
        raw = row.get('imagesId') or row.get('images_id')
        if not raw:
            return ''
        parsed = raw
        if isinstance(raw, str):
            text = raw.strip()
            if not text:
                return ''
            if text.startswith(('https://', 'http://')):
                parsed = [{'url': text}]
            elif text.startswith(('[', '{')):
                try:
                    parsed = json.loads(text)
                except ValueError:
                    return ''
            else:
                return ''
        items = parsed if isinstance(parsed, list) else [parsed]
        for item in items:
            if not isinstance(item, dict):
                continue
            link = _text(item, 'url') or _text(item, 'Url') or _text(item, 'URL')
            if not link:
                continue
            try:
                url = urlsplit(link)
            except ValueError:
                continue
            if (url.scheme != 'https' or url.hostname not in _ALLOWED_IMAGE_HOSTS
                    or url.port not in (443, None) or url.username or url.password):
                continue
            cache_key = model or code or url.path
            if cache_key and cache_key in _IMAGE_DATA_CACHE:
                return _IMAGE_DATA_CACHE[cache_key]
            raw_bytes = b''
            try:
                local_path = None
                if model and hasattr(self.client, '_cached_product_image'):
                    local_path = self.client._cached_product_image(model)
                if not local_path and model and hasattr(self.client, '_download_fumamx_image'):
                    local_path = self.client._download_fumamx_image(model, link, name_hint=_text(item, 'name'))
                if local_path and Path(local_path).is_file():
                    raw_bytes = Path(local_path).read_bytes()
                else:
                    import requests
                    with requests.get(link, timeout=(4, 8), stream=True, allow_redirects=False) as response:
                        if response.status_code == 200:
                            buf = bytearray()
                            for chunk in response.iter_content(chunk_size=32768):
                                buf.extend(chunk)
                                if len(buf) > 5 * 1024 * 1024:
                                    buf.clear()
                                    break
                            raw_bytes = bytes(buf)
                if not raw_bytes:
                    continue
                from PIL import Image
                with Image.open(io.BytesIO(raw_bytes)) as img:
                    img.thumbnail((160, 128), Image.Resampling.LANCZOS)
                    out = io.BytesIO()
                    img.save(out, format='PNG', optimize=True)
                    data_url = 'data:image/png;base64,' + b64encode(out.getvalue()).decode('ascii')
                if cache_key:
                    _IMAGE_DATA_CACHE[cache_key] = data_url
                return data_url
            except Exception:
                continue
        return ''

    def fetch_order(self, order_no):
        head = self._head(order_no)
        if head is None:
            return None
        return self.project_order(head)

    def project_order(self, head):
        master_id = _text(head, 'key_id') or _text(head, 'master_id')
        if not master_id.isascii() or not master_id.isdecimal():
            raise SalesOrderQueryError('孚盟销售订单缺少主档编号')
        rows = self.client.sales_order_structure(2, master_key_id=master_id)
        lines = []
        for row in rows:
            line_id = _text(row, 'key_id') or _text(row, 'id')
            if not line_id:
                raise SalesOrderQueryError('孚盟商品明细缺少行编号')
            code = _text(row, 'spuCode')
            model = _text(row, 'spuName')
            line_item = {
                'id': 'fumamx-' + line_id, 'code': code,
                'model': model, 'name': _text(row, 'enSpuName') or _text(row, 'displayDesc'),
                'brand': _label(row, 'brand') or _text(row, 'brandName'),
                'spec': _text(row, 'spuSpec'), 'unit': _label(row, 'unit'),
                'quantity': _number(row, 'saleQty'), 'price': _number(row, 'salePrice'),
                'amount': _number(row, 'totAmt'), 'deliveryDate': _date(row),
            }
            image_url = self._line_image_data_url(row, model, code)
            if image_url:
                line_item['imageUrl'] = image_url
            lines.append(line_item)
        rate = _number(head, 'cnyExRate')
        order = {
            **_header(head), 'country': _label(head, 'countryid'), 'tradeTerms': _label(head, 'tradeMode'),
            'shippingMethod': _label(head, 'transMode'), 'destination': _label(head, 'arrivePort'),
            'currency': _text(head, 'cur'), 'cnyRate': rate if rate and rate > 0 else None,
            'productTotal': _number(head, 'totProdAmt'), 'lines': lines,
        }
        pi = self._pi_attachment(order['orderNo'], head)
        if pi:
            order['pi'] = {'fileName': _text(pi, 'name'), 'originalPdf': True}
        return order

    def fetch_pi_page(self, order_no, page_number):
        import fitz
        import requests

        head = self._head(order_no)
        attachment = self._pi_attachment(_text(head, 'billCode'), head) if head else None
        if attachment is None:
            raise SalesOrderQueryError('该销售订单未找到对应的 PI PDF 附件')
        try:
            with requests.get(attachment['url'], timeout=(4, 8), stream=True, allow_redirects=False) as response:
                if response.status_code != 200:
                    raise SalesOrderQueryError('孚盟 PI 附件下载失败')
                content = bytearray()
                for chunk in response.iter_content(chunk_size=65536):
                    content.extend(chunk)
                    if len(content) > 20 * 1024 * 1024:
                        raise SalesOrderQueryError('PI 文件超过预览大小限制')
            if not content.startswith(b'%PDF-'):
                raise SalesOrderQueryError('孚盟附件未返回有效 PDF')
            with fitz.open(stream=bytes(content), filetype='pdf') as document:
                result = render_pdf_page(document, page_number)
                for page in document.pages(0, min(len(document), 10)):
                    text = page.get_text(sort=True)
                    total = re.search(r'TOTAL AMOUNT\s*\(([A-Z]{3})\)\s*[$€£¥]?\s*([\d,]+(?:\.\d+)?)', text, re.I)
                    if total and re.search(r'PRO\s*FORMA\s+INVOICE', text, re.I):
                        result['amounts'] = {'currency': total[1].upper(), 'total': float(total[2].replace(',', '')), 'fees': []}
                        invoice = re.search(r'INVOICE NO\.?\s*:\s*([A-Z\d-]+)', text, re.I)
                        if invoice:
                            result['invoiceNo'] = invoice[1]
                        break
                return result
        except (requests.RequestException, fitz.FileDataError):
            raise SalesOrderQueryError('无法读取孚盟 PI PDF 原件') from None


class LogisticsDispatchSource(Protocol):
    def fetch_dispatches(self, business_reference_id: str) -> list[dict]: ...
