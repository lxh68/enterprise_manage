"""Logistics receipt register on the shared purchase lines and historical delivery batches."""
from base64 import b64encode
from json import loads

from controlled.authority import ServiceError
from modules.procurement.schemas import validate_workflow
from modules.procurement.workflow import PurchaseWorkflow
from .validation import fields, integer, local_today, string

WRITES = {'receiving.receive': 'receive', 'receiving.archive': 'archive', 'receiving.sign': 'sign_direct'}

LINES = """
    SELECT p.id purchase_no, p.supplier, s.line_id, s.sales_no, s.demand_line,
           l.quantity - COALESCE(red.qty,0) quantity, COALESCE(r.qty,0) accepted,
           COALESCE(d.qty,0) direct, COALESCE(d.outstanding,0) outstanding,
           p.purchase_date, pay.paid_at
    FROM procurement_purchase_orders p
    JOIN procurement_payments pay ON pay.purchase_no=p.id
    JOIN procurement_purchase_line_sources s ON s.purchase_no=p.id
    JOIN procurement_purchase_lines l ON l.purchase_no=s.purchase_no AND l.demand_line=s.line_id AND l.active=1
    LEFT JOIN (SELECT purchase_no,line_id,SUM(quantity) qty FROM procurement_purchase_reductions
               GROUP BY purchase_no,line_id) red ON red.purchase_no=s.purchase_no AND red.line_id=s.line_id
    LEFT JOIN (SELECT purchase_no,demand_line,SUM(accepted) qty FROM procurement_receipts
               GROUP BY purchase_no,demand_line) r ON r.purchase_no=s.purchase_no AND r.demand_line=s.line_id
    LEFT JOIN (SELECT x.purchase_no,x.line_id,SUM(x.quantity) qty,
               SUM(MAX(0,x.quantity-COALESCE(sig.qty,0))) outstanding FROM procurement_direct_shipments x
               LEFT JOIN (SELECT shipment_id,SUM(quantity) qty FROM procurement_direct_signatures GROUP BY shipment_id) sig
               ON sig.shipment_id=x.id GROUP BY x.purchase_no,x.line_id) d ON d.purchase_no=s.purchase_no AND d.line_id=s.line_id
"""


def register(db, body):
    fields(body, optional=('query','status','offset'))
    query = string(body.get('query',''), '采购单、销售单或供应商').strip()
    status = string(body.get('status',''), '交付状态')
    offset = integer(body.get('offset',0),'分页位置')
    rows = db.execute(f"""WITH lines AS ({LINES}), orders AS (
        SELECT purchase_no, supplier, GROUP_CONCAT(DISTINCT sales_no) sales, MAX(purchase_date) purchased,
               SUM(quantity) quantity,SUM(accepted) accepted,SUM(direct) direct,
               SUM(CASE WHEN sh.stage='handed' THEN CASE WHEN sh.method='customer_pickup' OR NOT EXISTS(
                    SELECT 1 FROM logistics_waybills w WHERE w.order_no=lines.sales_no
                    AND w.status NOT IN ('customer_signed','recipient_signed')) THEN 0 ELSE direct END
                    ELSE outstanding END) outstanding
        FROM lines LEFT JOIN logistics_shipments sh ON sh.order_no=lines.sales_no GROUP BY purchase_no),
        result AS (SELECT *,CASE WHEN outstanding>0 THEN '直发待签收'
             WHEN direct>0 AND accepted+direct>=quantity THEN '已交付'
             WHEN accepted>=quantity THEN '已入库' WHEN accepted+direct>0 THEN '部分入库' ELSE '待到货' END status
             FROM orders WHERE quantity>0)
        SELECT * FROM result WHERE (?='' OR status=?) AND
        (instr(lower(purchase_no),lower(?)) OR instr(lower(sales),lower(?)) OR instr(lower(supplier),lower(?)))
        ORDER BY purchased DESC,purchase_no DESC LIMIT 31 OFFSET ?""",(status,status,query,query,query,offset)).fetchall()
    return dict(items=[dict(row) for row in rows[:30]],more=len(rows)>30)


def detail(db, number):
    lines=[]
    for row in db.execute(f"""SELECT v.*, o.snapshot FROM ({LINES}) v
        JOIN procurement_sales_sources o ON o.order_no=v.sales_no WHERE purchase_no=? ORDER BY line_id""",(number,)):
        item=next((l for l in loads(row['snapshot'])['lines'] if l['id']==row['demand_line']),{})
        lines.append(dict(id=row['line_id'],order=row['sales_no'],model=item.get('model') or row['demand_line'],
                          quantity=row['quantity'],remaining=max(0,row['quantity']-row['accepted']-row['direct']),
                          paid_at=row['paid_at']))
    if not lines:
        raise ValueError('找不到已付款采购单')
    receipts=db.execute("""SELECT r.*, n.status notice_status, n.error notice_error, n.salesperson, COALESCE((SELECT SUM(quantity) FROM procurement_receipt_archives
        WHERE receipt_id=r.id),0) archived FROM procurement_receipts r LEFT JOIN procurement_arrival_notices n ON n.receipt_id=r.id WHERE purchase_no=? ORDER BY r.received_at DESC,r.rowid DESC""",(number,))
    direct=db.execute("""SELECT d.*,s.sales_no,sh.stage,COALESCE((SELECT SUM(quantity) FROM procurement_direct_signatures
        WHERE shipment_id=d.id),0) signed FROM procurement_direct_shipments d JOIN procurement_purchase_line_sources s
        ON s.purchase_no=d.purchase_no AND s.line_id=d.line_id LEFT JOIN logistics_shipments sh ON sh.order_no=s.sales_no
        WHERE d.purchase_no=? ORDER BY ship_date DESC,d.rowid DESC""",(number,))
    direct_rows=[]
    for batch in direct:
        signs=db.execute('SELECT signed_date,signer,quantity FROM procurement_direct_signatures WHERE shipment_id=? ORDER BY signed_date',(batch['id'],))
        direct_rows.append({**dict(batch),'signatures':[dict(s) for s in signs]})
    photos=db.execute("""SELECT batch_id,id,name FROM procurement_delivery_photos WHERE batch_id IN
        (SELECT id FROM procurement_receipts WHERE purchase_no=? UNION SELECT id FROM procurement_direct_shipments WHERE purchase_no=?)""",(number,number))
    return dict(number=number,lines=lines,receipts=[dict(r) for r in receipts],direct=direct_rows,
                photos={r['batch_id']:dict(r) for r in photos})


def handle(repository, action, body, actor):
    write=action in WRITES or action=='receiving.notify'
    if not (actor.buy if write else actor.internal):
        raise ServiceError('forbidden','当前账号没有物流交付登记权限')
    repository.schema_version()
    repository.migrate()
    payload={k:v for k,v in body.items() if k!='page'}
    workflow=PurchaseWorkflow(repository,None)
    if action=='receiving.notify':
        from modules.procurement.arrival_notices import deliver
        fields(payload, ('batch',))
        status = deliver(repository, string(payload['batch'], '到货批次', required=True))
        if status is None:
            raise ValueError('该到货批次没有通知记录')
        return {'notice_status': status}
    if write:
        fields(payload,('request_id','input'))
        kind=WRITES[action]
        request_id,data=validate_workflow(kind,{'page':'receipts',**payload})
        if data.get('date','')>local_today():
            raise ValueError('实际交付日期不能晚于今天')
        workflow.execute(kind,request_id,data,actor.key)
        return {'saved':True}
    with repository.connect() as db:
        db.execute('BEGIN')
        if action=='receiving.list':
            return {**register(db,payload),'editable':actor.buy}
        if action=='receiving.detail':
            fields(payload,('number',))
            return detail(db,string(payload['number'],'采购单号',required=True))
        fields(payload,('batch','photo'))
        name,content=workflow.delivery_photo_bytes(string(payload['batch'],'批次',required=True),
                                                    string(payload['photo'],'凭证',required=True))
        return dict(name=name,content=b64encode(content).decode('ascii'))
