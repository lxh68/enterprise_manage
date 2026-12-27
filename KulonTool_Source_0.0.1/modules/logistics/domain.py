"""Stable workbench page identifiers."""
PAGES = {
    'quotation': '物流比价管理',
    'shipment': '发货管理',
    'receiving': '仓库到货登记',
    'documents': '物流单据管理',
    'tracking': '运输跟踪管理',
    'expenses': '物流费用管理',
    'statistics': '物流数据统计',
}

BUY_PERMISSION = 'logistics.quotation.buy'
SUBMIT_PERMISSION = 'logistics.quotation.submit'
REVIEW_PERMISSION = 'logistics.quotation.review'
READ_ACTIONS = frozenset({
    'capabilities', 'inquiry.list', 'inquiry.get', 'inquiry.history', 'attachment.get', 'channel.list',
    'product.lookup', 'product.pdf_image', 'customer.lookup', 'inquiry.team_list',
})
QUOTATION_ACTIONS = READ_ACTIONS | {
    'inquiry.create', 'draft.save', 'inquiry.submit', 'inquiry.cancel', 'inquiry.start',
    'product_image.add', 'product_image.remove', 'channel.save', 'quote.save', 'quote.select',
    'quote.publish', 'quote.notify', 'customer.confirm',
}


RECEIVING_READS = {'receiving.list', 'receiving.detail', 'receiving.photo'}
RECEIVING_WRITES = {'receiving.receive', 'receiving.archive', 'receiving.sign', 'receiving.notify'}

DOCUMENT_READS = {'documents.list', 'documents.detail', 'documents.file'}

PAGE_ACTIONS = {
    'documents': DOCUMENT_READS,
    'quotation': QUOTATION_ACTIONS,
    'shipment': {'shipment.list', 'shipment.detail', 'shipment.plan', 'shipment.requote', 'shipment.dispatch', 'shipment.file', 'shipment.handover', 'shipment.confirm_cargo', 'shipment.notify_cargo'},
    'receiving': RECEIVING_READS | RECEIVING_WRITES,
    'statistics': {'statistics.delivery'},
    'tracking': {'tracking.list', 'tracking.detail', 'tracking.update'},
}
LOGISTICS_READ_ACTIONS = READ_ACTIONS | RECEIVING_READS | DOCUMENT_READS | {'statistics.delivery', 'shipment.list', 'shipment.detail', 'shipment.file', 'tracking.list', 'tracking.detail'}


def owner_identity(account):
    return account.get('account_id') or 'legacy:' + account['username'].casefold()
