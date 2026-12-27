"""Read-only archive of actual handovers, keyed by whole sales order."""
from .attachments import download
from .validation import fields, integer, string, token


def read(db, action, payload):
    if action == 'documents.list':
        fields(payload, optional=('query', 'method', 'offset'))
        query = string(payload.get('query', ''), '订单、客户或运单号')
        method = payload.get('method', '')
        if method not in ('', 'company_arranged', 'customer_pickup', 'pending'):
            raise ValueError('请选择有效的发货方式')
        offset = integer(payload.get('offset', 0), '起始位置')
        rows = db.execute("""
            SELECT s.order_no, json_extract(o.snapshot,'$.customer') customer, s.method, s.handed_at,
                   (SELECT count(*) FROM logistics_shipment_files f WHERE f.order_no=s.order_no) file_count
            FROM logistics_shipments s JOIN procurement_sales_sources o ON o.order_no=s.order_no
            WHERE s.stage='handed' AND (:method='' OR s.method=:method)
            AND (instr(lower(s.order_no),lower(:query)) OR instr(lower(json_extract(o.snapshot,'$.customer')),lower(:query))
                 OR EXISTS(SELECT 1 FROM logistics_waybills b WHERE b.order_no=s.order_no AND instr(lower(b.number),lower(:query))))
            ORDER BY s.handed_at DESC,s.order_no LIMIT 31 OFFSET :offset""",
            dict(query=query, method=method, offset=offset)).fetchall()
        return {'items': [dict(row) for row in rows[:30]], 'more': len(rows) > 30}

    fields(payload, ('order', 'id') if action == 'documents.file' else ('order',))
    number = string(payload['order'], '销售订单号', required=True)
    shipment = db.execute("""SELECT s.order_no,s.method,s.location,s.carrier,s.contact,s.handed_at,s.handed_by,
            json_extract(o.snapshot,'$.customer') customer
            FROM logistics_shipments s JOIN procurement_sales_sources o ON o.order_no=s.order_no
            WHERE s.order_no=? AND s.stage='handed'""", (number,)).fetchone()
    if not shipment:
        raise ValueError('找不到已交接的发货记录')
    if action == 'documents.file':
        file = db.execute('SELECT filename,mime,content FROM logistics_shipment_files WHERE order_no=? AND id=?',
                          (number, token(payload['id']))).fetchone()
        if not file:
            raise ValueError('本单没有该附件')
        return download(file)
    bills = db.execute('SELECT number,status FROM logistics_waybills WHERE order_no=? ORDER BY rowid', (number,))
    files = db.execute('SELECT id,kind,filename,mime FROM logistics_shipment_files WHERE order_no=? ORDER BY rowid', (number,))
    return {**dict(shipment), 'bills': [dict(bill) for bill in bills], 'files': [dict(file) for file in files]}
