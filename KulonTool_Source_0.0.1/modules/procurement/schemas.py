"""Strict request validation for procurement operations."""
from base64 import b64decode
from binascii import Error as Base64Error
from uuid import UUID
from datetime import date
from decimal import Decimal
from math import isfinite
import re

from .domain import PAGES
from .models import SUPPLIER_FIELDS

SUPPLIER_LIST = 'procurement.suppliers.list'
SUPPLIER_LIST_PAGES = frozenset({'suppliers', 'demands', 'summary', 'supplier-lists'})
SUPPLIER_CREATE = 'procurement.suppliers.create'
SUPPLIER_UPDATE = 'procurement.suppliers.update'
SALES_ORDER_LIST = 'procurement.demands.sales_orders'
SALES_ORDER_DETAIL = 'procurement.demands.sales_order'
SALES_ORDER_PI = 'procurement.demands.sales_order_pi'
QUOTE_LIST = 'procurement.demands.quotes'
QUOTE_SAVE = 'procurement.demands.save_quote'
WORKFLOW_PAGES = {
    'attachment': frozenset({'supplier-lists', 'demands', 'orders', 'receipts'}),
    'attachment_preview': frozenset({'supplier-lists', 'demands', 'orders', 'receipts'}),
    'read': frozenset({'demands', 'summary', 'supplier-lists', 'payments', 'receipts', 'orders'}),
    'adopt_purchase': frozenset({'supplier-lists'}),
    'revise_purchase': frozenset({'supplier-lists'}),
    'review_purchase': frozenset({'supplier-lists'}),
    'upload_contract': frozenset({'supplier-lists'}),
    'create': frozenset({'demands'}),
    'apply_payment': frozenset({'supplier-lists'}),
    'review_payment': frozenset({'payments'}),
    'pay': frozenset({'payments'}),
    'receive': frozenset({'receipts'}),
    'direct_ship': frozenset({'receipts'}),
    'sign_direct': frozenset({'receipts'}),
    'archive': frozenset({'receipts'}),
    'ship': frozenset({'orders'}),
    'reduce': frozenset({'supplier-lists'}),
}


def validate_request(operation, body):
    if operation not in ('procurement.health', 'procurement.info', 'procurement.list'):
        raise ValueError('不支持的采购操作')
    if set(body) != {'page'} or not isinstance(body['page'], str) or body['page'] not in PAGES:
        raise ValueError('页面参数无效')
    return body['page']


def _text(value, label, limit):
    if not isinstance(value, str) or len(value) > limit or any(ord(char) < 32 for char in value):
        raise ValueError(f'{label}须为不超过 {limit} 字的文本')
    return value.strip()


def _integer(value, label, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'{label}须为 {minimum} 到 {maximum} 之间的整数')
    return value


def _uuid(value, label):
    try:
        parsed = UUID(value) if isinstance(value, str) and len(value) == 36 else None
    except ValueError:
        parsed = None
    if parsed is None or parsed.version != 4 or str(parsed) != value:
        raise ValueError(f'{label}须为标准 UUID v4')
    return value


def _required(value, label, limit=128):
    text = _text(value, label, limit)
    if not text:
        raise ValueError(f'请填写{label}')
    return text


def _date(value, label='业务日期'):
    value = _required(value, label, 10)
    try:
        if len(value) != 10 or date.fromisoformat(value).isoformat() != value:
            raise ValueError()
    except ValueError:
        raise ValueError(f'{label}须为有效日期') from None
    return value


def _qty(value, label, minimum=1):
    return _integer(value, label, minimum, 10_000_000)


def _price_minor(price):
    if type(price) not in (int, float) or not 0 < price <= 10_000_000 or not isfinite(price):
        raise ValueError('请填写有效的采购单价')
    minor = Decimal(str(price)) * 100
    if minor != minor.to_integral_value():
        raise ValueError('采购单价最多保留两位小数')
    return int(minor)


def validate_quote(operation, body):
    keys = {'page', 'product_code'}
    if operation == QUOTE_SAVE:
        keys |= {'supplier_id', 'available', 'unit_price', 'currency', 'arrival_date'}
    if body.get('page') != 'demands' or set(body) != keys:
        raise ValueError('供应商报价参数无效')
    code = _required(body['product_code'], '商品编号', 128)
    if operation == QUOTE_LIST:
        return (code,)
    supplier = _uuid(body['supplier_id'], '供应商编号')
    available = None if body['available'] is None else _qty(body['available'], '可供数量', 0)
    price = None if body['unit_price'] is None else _price_minor(body['unit_price'])
    arrival = '' if body['arrival_date'] == '' else _date(body['arrival_date'], '承诺到货日期')
    if body['currency'] not in ('CNY', 'USD') or (available is None and price is None and not arrival):
        raise ValueError('请选择币种，并填写可供数量、报价或承诺到货日')
    return code, supplier, available, price, body['currency'], arrival


def _purchase_line(line, default_order):
    required = {'demandLine', 'quantity', 'unitPrice', 'urgent', 'arrivalDate', 'note'}
    if (not isinstance(line, dict) or not required <= line.keys()
            or line.keys() - required - {'includedTax', 'orderNo', 'allocatedQuantity'}):
        raise ValueError('采购商品明细字段无效')
    tax_flag = line.get('includedTax')
    if type(tax_flag) is not bool:
        raise ValueError('是否含税请选择「是」或「否」')
    if type(line['urgent']) is not bool:
        raise ValueError('请选择是否紧急')
    quantity = _qty(line['quantity'], '采购数量')
    allocated = _integer(line.get('allocatedQuantity', quantity), '分配给销售订单的数量', 1, quantity)
    if quantity != allocated:
        raise ValueError('采购数量必须等于分配给销售单的数量')
    return {
        'orderNo': _required(line.get('orderNo', default_order), '销售订单号'),
        'demandLine': _required(line['demandLine'], '销售需求商品编号'),
        'quantity': quantity, 'allocatedQuantity': allocated,
        'unitPriceMinor': _price_minor(line['unitPrice']),
        'urgent': line['urgent'],
        'includedTax': tax_flag,
        'arrivalDate': '' if line['arrivalDate'] == '' else _date(line['arrivalDate'], '预计到货日期'),
        'note': _text(line['note'], '备注', 150),
    }


ATTACHMENT_FILE_LIMIT = 5 * 1024 * 1024
ATTACHMENT_TOTAL_LIMIT = 6 * 1024 * 1024
ATTACHMENT_COUNT_LIMIT = 5
ATTACHMENT_EXTENSIONS = {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.png', '.jpg', '.jpeg'}
PHOTO_EXTENSIONS = {'.png', '.jpg', '.jpeg'}


def delivery_photo_content(item):
    name, binary = attachment_content(item)
    ext = '.' + name.rsplit('.', 1)[-1].lower()
    if ext not in PHOTO_EXTENSIONS:
        raise ValueError('交付凭证照片仅支持 PNG、JPG、JPEG 图片格式')
    return name, binary


def attachment_content(item):
    if not isinstance(item, dict) or set(item) != {'name', 'content'}:
        raise ValueError('采购附件格式无效')
    name = _required(item['name'], '附件名称', 180)
    ext = '.' + name.rsplit('.', 1)[-1].lower()
    if ('.' not in name or ext not in ATTACHMENT_EXTENSIONS
            or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in name)
            or not name.rsplit('.', 1)[0].strip(' .')
            or re.match(r'^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:[ .]|$)', name, re.I)):
        raise ValueError('附件文件名或文件类型不受支持')
    content = item['content']
    if not isinstance(content, str) or not content or len(content) > ((ATTACHMENT_FILE_LIMIT + 2) // 3) * 4:
        raise ValueError('附件不能为空，且单个文件不能超过 5 MB')
    try:
        binary = b64decode(content, validate=True)
    except (ValueError, Base64Error):
        raise ValueError('附件内容格式无效') from None
    if not 0 < len(binary) <= ATTACHMENT_FILE_LIMIT:
        raise ValueError('附件不能为空，且单个文件不能超过 5 MB')
    return name, binary


def _attachments(value):
    if not isinstance(value, list) or len(value) > ATTACHMENT_COUNT_LIMIT:
        raise ValueError('每张采购单最多上传 5 个附件')
    files = [attachment_content(item) for item in value]
    if sum(len(content) for _, content in files) > ATTACHMENT_TOTAL_LIMIT:
        raise ValueError('附件合计不能超过 6 MB')
    return files


def validate_workflow(action, body):
    if body.get('page') not in WORKFLOW_PAGES[action]:
        raise ValueError('当前页面不支持此采购操作')
    if action == 'attachment_preview':
        page = _integer(body.get('index'), '附件预览页码', 1, 100000)
        if set(body) == {'page', 'index', 'file'} and body['page'] in ('demands', 'supplier-lists', 'receipts'):
            return attachment_content(body['file']), None, page
        if set(body) == {'page', 'index', 'purchaseNo', 'attachmentId'}:
            return None, ('purchase', _required(body['purchaseNo'], '采购单编号'), _uuid(body['attachmentId'], '附件编号')), page
        if set(body) == {'page', 'index', 'batchId', 'photoId'}:
            return None, ('delivery', _required(body['batchId'], '交付批次编号'), _uuid(body['photoId'], '照片编号')), page
        raise ValueError('采购附件预览参数无效')
    if action == 'attachment':
        if set(body) == {'page', 'purchaseNo', 'attachmentId'}:
            return 'purchase', _required(body['purchaseNo'], '采购单编号'), _uuid(body['attachmentId'], '附件编号')
        if set(body) == {'page', 'batchId', 'photoId'}:
            return 'delivery', _required(body['batchId'], '交付批次编号'), _uuid(body['photoId'], '照片编号')
        raise ValueError('采购附件查询参数无效')
    if action == 'read':
        if set(body) - {'page', 'revision'}:
            raise ValueError('采购流程查询参数无效')
        return _integer(body['revision'], '采购记录版本', 0, 2**53 - 1) if 'revision' in body else None
    if set(body) != {'page', 'request_id', 'input'} or not isinstance(body['input'], dict):
        raise ValueError('采购操作参数无效')
    request_id = _uuid(body['request_id'], '请求编号')
    data = body['input']
    keys = {
        'adopt_purchase': {'purchaseNo'},
        'review_purchase': {'purchaseNo', 'version', 'decision', 'note'},
        'revise_purchase': {'purchaseNo', 'version', 'supplierId', 'buyerCode', 'lines', 'currency', 'date'},
        'upload_contract': {'purchaseNo'},
        'create': {'supplierId', 'buyerCode', 'lines', 'currency', 'date'},
        'apply_payment': {'purchaseNo', 'note', 'supplierBankAccount'},
        'review_payment': {'purchaseNo', 'applicationId', 'decision', 'note'},
        'pay': {'purchaseNo', 'date', 'method', 'voucher'},
        'receive': {'purchaseNo', 'lineId', 'date', 'warehouse', 'receiver', 'arrived', 'accepted', 'photo'},
        'direct_ship': {'purchaseNo', 'lineId', 'date', 'trackingNo', 'quantity', 'photo'},
        'sign_direct': {'directNo', 'date', 'signer', 'quantity'},
        'archive': {'receiptNo', 'quantity'},
        'ship': {'orderNo', 'lineId', 'date', 'reference', 'quantity'},
        'reduce': {'purchaseNo', 'lineId', 'quantity', 'reason'},
    }
    if action in ('create', 'revise_purchase') and ('attachments' in data or 'removedAttachmentIds' in data):
        raise ValueError('采购合同须在采购订单审核通过后上传')
    optional = {'orderNo'} if action in ('create', 'revise_purchase') else set()
    if action == 'upload_contract':
        optional.update({'attachments', 'removedAttachmentIds'})
    if action == 'apply_payment':
        optional.update({'bankMemo', 'payerBankAccount', 'requestedMethod'})
    if action == 'pay':
        optional.add('applicationId')
    if set(data) - optional != keys[action]:
        raise ValueError('采购操作字段无效')
    if action == 'upload_contract':
        attachments = _attachments(data.get('attachments', []))
        removed = data.get('removedAttachmentIds', [])
        if not isinstance(removed, list) or len(removed) > ATTACHMENT_COUNT_LIMIT:
            raise ValueError('附件变更无效')
        removed = sorted({_uuid(value, '附件编号') for value in removed})
        if not attachments and not removed:
            raise ValueError('请上传采购合同附件')
        return request_id, {
            'purchaseNo': _required(data['purchaseNo'], '采购单编号'),
            **({'attachments': attachments} if attachments else {}),
            'removedAttachmentIds': removed,
        }
    if action in ('create', 'revise_purchase'):
        if not isinstance(data['lines'], list) or not 1 <= len(data['lines']) <= 100:
            raise ValueError('请填写 1 到 100 项采购商品')
        lines = []
        for index, row in enumerate(data['lines'], 1):
            try:
                lines.append(_purchase_line(row, data.get('orderNo', '')))
            except ValueError as error:
                raise ValueError(f'第 {index} 项商品：{error}') from error
        if sum(row['quantity'] * row['unitPriceMinor'] for row in lines) > 2**53 - 1:
            raise ValueError('采购单金额超出范围')
        buyer = _required(data['buyerCode'], '采购员简称', 10).upper()
        if not re.fullmatch(r'[A-Z0-9]{1,10}', buyer):
            raise ValueError('采购员简称须为字母或数字')
        if data['currency'] not in ('CNY', 'USD'):
            raise ValueError('采购币种须为 CNY 或 USD')
        return request_id, {
            **({'purchaseNo': _required(data['purchaseNo'], '采购单编号'),
                'version': _integer(data['version'], '审核版本', 1, 2**31-1)} if action == 'revise_purchase' else {}),
            'supplierId': _uuid(data['supplierId'], '供应商编号'),
            'buyerCode': buyer, 'lines': lines, 'currency': data['currency'], 'date': _date(data['date']),
        }
    if action in ('apply_payment', 'review_payment', 'review_purchase'):
        normalized = {'purchaseNo': _required(data['purchaseNo'], '采购单编号'),
                      'note': _text(data['note'], '备注', 300)}
        if action == 'apply_payment':
            if 'requestedMethod' in data:
                if data['requestedMethod'] not in ('电汇', '支票', '其他'):
                    raise ValueError('请选择付款方式')
                normalized['requestedMethod'] = data['requestedMethod']
            elif not data.get('payerBankAccount'):
                raise ValueError('请选择付款方式')
            normalized.update(
                note=_required(data['note'], '付款摘要', 300),
                supplierBankAccount=_required(data['supplierBankAccount'], '供应商开户行及账号', 200),
                payerBankAccount=_text(data.get('payerBankAccount', ''), '我司付款开户行及账号', 200),
                bankMemo=_text(data.get('bankMemo', ''), '银行备注', 300),
            )
        else:
            decision = data['decision']
            if decision not in ('approved', 'rejected'):
                raise ValueError('请选择审批结果')
            if decision == 'rejected' and not normalized['note']:
                raise ValueError('请填写驳回原因')
            normalized['decision'] = decision
            if action == 'review_payment':
                normalized['applicationId'] = _uuid(data['applicationId'], '付款申请编号')
            else:
                normalized['version'] = _integer(data['version'], '审核版本', 1, 2**31-1)
        return request_id, normalized
    if action == 'adopt_purchase':
        return request_id, {'purchaseNo': _required(data['purchaseNo'], '采购单编号')}
    normalized = {}
    for key, value in data.items():
        if key == 'date':
            normalized[key] = _date(value)
        elif key == 'photo':
            normalized[key] = delivery_photo_content(value)
        elif key == 'applicationId':
            normalized[key] = _uuid(value, '付款申请编号')
        elif key in ('quantity', 'arrived', 'accepted'):
            label = {'quantity': '数量', 'arrived': '到货数量', 'accepted': '合格数量'}[key]
            normalized[key] = _qty(value, label, 0 if key == 'accepted' else 1)
        else:
            label, limit = {
                'purchaseNo': ('采购单号', 64), 'lineId': ('商品编号', 128), 'method': ('付款方式', 30),
                'voucher': ('凭证编号', 60), 'warehouse': ('仓库', 30), 'receiver': ('验收人', 30),
                'receiptNo': ('到货批次', 64), 'orderNo': ('销售订单号', 128), 'reference': ('出库凭证编号', 64),
                'reason': ('减量或取消原因', 150),
                'trackingNo': ('物流公司及运单号', 128), 'directNo': ('直发批次', 64), 'signer': ('签收人', 30),
            }[key]
            normalized[key] = _required(value, label, limit)
    return request_id, normalized


def validate_sales_order_list(body):
    if body.get('page') != 'demands' or set(body) - {'page', 'query', 'offset', 'limit'}:
        raise ValueError('销售订单列表参数无效')
    return (
        _text(body.get('query', ''), '销售订单号', 128),
        _integer(body.get('offset', 0), '起始位置', 0, 2_147_483_647),
        _integer(body.get('limit', 5), '每页条数', 1, 50),
    )


def validate_sales_order_detail(body, *, with_pdf_page=False):
    keys = {'page', 'order_no', 'pdf_page'} if with_pdf_page else {'page', 'order_no'}
    if body.get('page') != 'demands' or set(body) != keys:
        raise ValueError('销售订单明细参数无效')
    order_no = _text(body['order_no'], '销售订单号', 128)
    if not order_no:
        raise ValueError('请填写销售订单号')
    return (order_no, _integer(body['pdf_page'], 'PDF 页码', 1, 10_000)) if with_pdf_page else order_no


def validate_supplier_list(body):
    if body.get('page') not in SUPPLIER_LIST_PAGES or set(body) - {'page', 'query', 'offset', 'limit'}:
        raise ValueError('供应商查询参数无效')
    return (
        _text(body.get('query', ''), '搜索关键词', 120),
        _integer(body.get('offset', 0), '起始位置', 0, 2_147_483_647),
        _integer(body.get('limit', 20), '每页条数', 1, 100),
    )


def validate_supplier_write(operation, body):
    keys = {'page', 'id', 'supplier'}
    if operation == SUPPLIER_UPDATE:
        keys.add('version')
    if body.get('page') != 'suppliers' or set(body) != keys:
        raise ValueError('供应商保存参数无效')
    supplier_id = _uuid(body['id'], '供应商编号')
    supplier = body['supplier']
    if (not isinstance(supplier, dict) or 'name' not in supplier or supplier.keys() - SUPPLIER_FIELDS.keys()
            or (operation == SUPPLIER_UPDATE and supplier.keys() != SUPPLIER_FIELDS.keys())):
        raise ValueError('供应商字段无效；修改时须提交全部五个字段')
    fields = {key: _text(supplier.get(key, ''), label, limit)
              for key, (label, limit) in SUPPLIER_FIELDS.items()}
    if not fields['name']:
        raise ValueError('请填写供应商名称')
    version = _integer(body['version'], '记录版本', 1, 2_147_483_647) if operation == SUPPLIER_UPDATE else 0
    return supplier_id, fields, version
