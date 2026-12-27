"""Order-level shipment planning, physical handover and manual waybill tracking."""
from collections import Counter
from datetime import datetime
from json import loads
import logging
import math
import re
import sqlite3

from controlled.authority import ServiceError
from modules.procurement.workflow import PurchaseWorkflow
from modules.procurement.schemas import attachment_content
from .attachments import download, image
from .dispatch import Conflict, get, new_inquiry, release_state
from .domain import PAGE_ACTIONS, RECEIVING_WRITES
from .repository import identifier, now, pack
from .validation import feedback_deadline, fields, integer, local_today, requirement, string, token

METHODS = {'company_arranged', 'customer_pickup'}
SIGNED = {'customer_signed', 'recipient_signed'}
EVENTS = SIGNED | {'transit', 'transfer', 'exception'}


def summary_status(stage, method, statuses):
    if stage == 'planned':
        return '待交接'
    if method == 'customer_pickup':
        return '已提货'
    if 'exception' in statuses:
        return '运输异常'
    if statuses and all(status in SIGNED for status in statuses):
        return '已完成'
    if any(status in SIGNED for status in statuses):
        return '部分收货'
    return '运输中'


def quantities(db, number, source):
    totals = {row['demand_line']: row for row in db.execute("""
        SELECT s.demand_line, SUM(MIN(s.allocated, COALESCE(r.qty,0))) warehouse,
               SUM(COALESCE(d.qty,0)) supplier
        FROM procurement_purchase_line_sources s
        LEFT JOIN (SELECT purchase_no, demand_line, SUM(accepted) qty FROM procurement_receipts
                   WHERE received_at<=? GROUP BY purchase_no,demand_line) r
               ON r.purchase_no=s.purchase_no AND r.demand_line=s.line_id
        LEFT JOIN (SELECT purchase_no,line_id,SUM(quantity) qty FROM procurement_direct_shipments
                   WHERE ship_date<=? GROUP BY purchase_no,line_id) d
               ON d.purchase_no=s.purchase_no AND d.line_id=s.line_id
        WHERE s.sales_no=? GROUP BY s.demand_line""", (local_today(), local_today(), number))}
    lines = []
    for item in source['lines']:
        row = totals.get(item['id'])
        lines.append(dict(id=item['id'], model=item.get('model') or item['id'], quantity=item['quantity'],
                          warehouse=row['warehouse'] if row else 0, supplier=row['supplier'] if row else 0))
    available = Counter()
    for row in supplier_allocations(db, number):
        available[row['demand_line']] += max(0, row['remaining'])
    for line in lines:
        line['supplier_available'] = available[line['id']]
    return lines


def supplier_allocations(db, number):
    """Paid allocations still at the supplier. Physical readiness also needs a handover confirmation."""
    return db.execute("""
        SELECT s.purchase_no,s.line_id,s.demand_line,p.supplier,
               MIN(s.allocated,l.quantity-COALESCE((SELECT SUM(quantity) FROM procurement_purchase_reductions
                   WHERE purchase_no=s.purchase_no AND line_id=s.line_id),0))
               - COALESCE((SELECT SUM(accepted) FROM procurement_receipts WHERE purchase_no=s.purchase_no
                   AND demand_line=s.line_id),0)
               - COALESCE((SELECT SUM(quantity) FROM procurement_direct_shipments WHERE purchase_no=s.purchase_no
                   AND line_id=s.line_id),0) remaining
        FROM procurement_purchase_line_sources s
        JOIN procurement_purchase_lines l ON l.purchase_no=s.purchase_no AND l.demand_line=s.line_id
        JOIN procurement_purchase_orders p ON p.id=s.purchase_no
        JOIN procurement_payments pay ON pay.purchase_no=s.purchase_no
        WHERE s.sales_no=? AND l.active=1 AND pay.paid_at<=? ORDER BY s.purchase_no,s.line_id""",
        (number, local_today())).fetchall()


def cargo_counts(items):
    result = Counter()
    for item in items:
        result[str(item.get('model') or item.get('name') or '').strip().casefold()] += item['quantity'] or 0
    return result


def quote_choices(db, number, source):
    result = []
    record = shipment(db, number)
    active_inquiry = record['freight_inquiry'] if record else None
    for row in db.execute("""
        SELECT v.*, i.number, i.requirement, i.demand_id FROM logistics_quote_versions v
        JOIN logistics_inquiries i ON i.id=v.inquiry_id
        WHERE i.status IN ('feedback','completed') AND v.quote_id=i.selected_quote
        AND v.version=(SELECT MAX(x.version) FROM logistics_quote_versions x WHERE x.inquiry_id=i.id)
        AND (i.round=1 OR i.id=? OR EXISTS (SELECT 1 FROM logistics_dispatch_orders o
             WHERE o.demand_id=i.demand_id AND o.active AND o.order_id=lower(?)))
        ORDER BY v.created_at DESC""", (active_inquiry, number)):
        if active_inquiry and row['inquiry_id'] != active_inquiry:
            continue
        cargo = loads(row['requirement'])
        if cargo['customer'].strip().casefold() != source['customer'].strip().casefold():
            continue
        # Destination is shown alongside the inquiry for the operator to verify.
        # The ERP country and the free-form inquiry destination may use different languages.
        if row['demand_id']:
            scope = db.execute('SELECT count(*) FROM logistics_dispatch_orders WHERE demand_id=? AND active',
                               (row['demand_id'],)).fetchone()[0]
            if scope != 1:
                continue
            if not release_state(db, row['demand_id'])['allowed']:
                continue
        elif cargo_counts(cargo['items']) != cargo_counts(source['lines']):
            continue
        solution = loads(row['solution'])
        until = feedback_deadline(row['created_at'], solution.get('valid_until'))
        if until >= local_today():
            result.append(dict(id=row['id'], label=f"{row['number']} · V{row['version']} · {solution['provider']}",
                               destination=cargo['destination'], until=until, provider='' if solution['provider']=='未指定物流公司' else solution['provider'],
                               cost=loads(row['calculation']).get('cost'), currency=loads(row['calculation']).get('currency')))
    return result


def source_order(db, number):
    row = db.execute("""SELECT COALESCE(i.document, s.snapshot) FROM procurement_sales_sources s
        LEFT JOIN procurement_import_orders i ON i.order_no=s.order_no WHERE s.order_no=?""", (number,)).fetchone()
    if not row:
        raise ValueError('销售订单不存在或尚未进入采购')
    return loads(row[0])


def shipment(db, number):
    return db.execute('SELECT * FROM logistics_shipments WHERE order_no=?', (number,)).fetchone()


def waybills(db, number):
    result = []
    for row in db.execute('SELECT * FROM logistics_waybills WHERE order_no=? ORDER BY rowid', (number,)):
        history = db.execute('SELECT * FROM logistics_waybill_events WHERE waybill_id=? ORDER BY id DESC', (row['id'],))
        result.append({**dict(row), 'history': [dict(event) for event in history]})
    return result


def delivery_statistics(db):
    counts = {method: {} for method in sorted(METHODS)}
    pending = 0
    rows = db.execute("""SELECT s.order_no, s.method, s.stage, s.origin, s.location,
        COALESCE(i.document,o.snapshot) source, (SELECT group_concat(status) FROM logistics_waybills
        WHERE order_no=s.order_no) statuses
        FROM logistics_shipments s JOIN procurement_sales_sources o ON o.order_no=s.order_no
        LEFT JOIN procurement_import_orders i ON i.order_no=s.order_no""")
    for row in rows:
        if row['method'] == 'pending':
            pending += 1
            continue
        status = fulfillment_status(db, row)
        group = counts[row['method']]
        group[status] = group.get(status, 0) + 1
    return {'counts': counts, 'pending': pending}


def cargo_items(source):
    return sorted(({'id': line['id'], 'model': line.get('model') or line['id'], 'quantity': line['quantity']}
                   for line in source.get('lines', [])), key=lambda item: item['id'])


def current_cargo(db, number, source):
    row = db.execute("""SELECT id,origin,location,items,confirmed_at,confirmed_by,status,error
        FROM logistics_cargo_confirmations WHERE order_no=? ORDER BY rowid DESC LIMIT 1""", (number,)).fetchone()
    if row and loads(row['items']) == cargo_items(source):
        result = dict(row)
        result.pop('items')
        return result
    return None


def fulfillment_status(db, row):
    if row['stage'] != 'handed':
        confirmation = current_cargo(db, row['order_no'], loads(row['source']))
        if not confirmation or (row['stage'] and (confirmation['origin'], confirmation['location']) != (
            row['origin'], row['location']
        )):
            return '待齐货'
        if not row['stage']:
            return '待发货'
    return summary_status(row['stage'], row['method'], (row['statuses'] or '').split(','))


def confirm_cargo(db, number, payload, actor):
    fields(payload, ('order', 'origin', 'location', 'items', 'revision'))
    record = shipment(db, number)
    if record and record['stage'] == 'handed':
        raise Conflict('已交接的订单不能重新确认货齐')
    if integer(payload['revision'], '发货记录版本') != (record['revision'] if record else 0):
        raise Conflict('发货安排已更新，请刷新并重新核对')
    source = source_order(db, number)
    origin = payload['origin']
    if origin not in ('warehouse', 'supplier'):
        raise ValueError('请选择实际备货地点类型')
    location = string(payload['location'], '实际备货地点', required=True)
    items = cargo_items(source)
    if not items or any(type(line['quantity']) not in (int, float) or not math.isfinite(line['quantity']) or line['quantity'] <= 0 for line in items):
        raise Conflict('订单没有完整的货物明细，暂不可确认')
    reported = payload['items']
    if not isinstance(reported, list) or any(not isinstance(row, dict) or not isinstance(row.get('id'), str)
                                              or type(row.get('quantity')) not in (int, float) for row in reported):
        raise ValueError('请核对整单货物明细')
    if sorted(reported, key=lambda item: item['id']) != items:
        raise Conflict('销售订单商品或数量已变化，请刷新并重新核对')
    prior = current_cargo(db, number, source)
    if record and (record['origin'], record['location']) != (origin, location):
        db.execute('UPDATE logistics_shipments SET origin=?, location=?, revision=revision+1 WHERE order_no=?',
                   (origin, location, number))
    if prior and (prior['origin'], prior['location']) == (origin, location):
        return prior['id']
    key = identifier()
    if origin == 'warehouse':
        status = 'pending'
        text = f'杭州仓整单货物已齐。销售订单 {number}，客户 {source["customer"]}，可安排发货或客户自提。'
        # A corrected location or order revision can queue a new business event,
        # but repeated requests for the same current confirmation reuse the ID.
    else:
        status, text = 'not_required', ''
    db.execute("""INSERT INTO logistics_cargo_confirmations
        (id,order_no,origin,location,items,confirmed_at,confirmed_by,salesperson,message_key,text,status)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (key, number, origin, location, pack(items), now(), actor, source.get('salesperson') or '', key, text, status))
    return key


def order_list(db, tracking, payload):
    fields(payload, optional=('query', 'offset'))
    query = string(payload.get('query', ''), '订单或客户')
    offset = integer(payload.get('offset', 0), '起始位置')
    condition = "AND s.stage='handed' AND s.method<>'customer_pickup'" if tracking else ''
    bill_match = """ OR EXISTS (SELECT 1 FROM logistics_waybills b WHERE b.order_no=o.order_no
                                AND instr(lower(b.number),lower(:query)))""" if tracking else ''
    rows = db.execute(f"""SELECT o.order_no, json_extract(o.snapshot,'$.customer') customer,
        s.stage, s.method, s.origin, s.location, COALESCE(i.document,o.snapshot) source, (SELECT group_concat(status) FROM logistics_waybills
        WHERE order_no=o.order_no) statuses FROM procurement_sales_sources o
        LEFT JOIN logistics_shipments s ON s.order_no=o.order_no
        LEFT JOIN procurement_import_orders i ON i.order_no=o.order_no
        WHERE (instr(lower(o.order_no),lower(:query)) OR instr(lower(json_extract(o.snapshot,'$.customer')),lower(:query)){bill_match})
        {condition} ORDER BY COALESCE(NULLIF(s.handed_at,''),s.planned_at,o.updated_at) DESC,o.order_no
        LIMIT 31 OFFSET :offset""", dict(query=query, offset=offset)).fetchall()
    items = []
    for row in rows[:30]:
        item = dict(row)
        item.pop('source')
        status = fulfillment_status(db, row)
        items.append({**item, 'status': status, 'cargo_ready': status != '待齐货'})
    return {'more': len(rows) > 30, 'items': items}


def detail(db, number, tracking):
    source = source_order(db, number)
    record = shipment(db, number)
    handed = record and record['stage'] == 'handed'
    if tracking and (not handed or record['method'] == 'customer_pickup'):
        raise ValueError('该订单没有待跟踪的运单')
    bills = waybills(db, number)
    direct_numbers = db.execute("""SELECT DISTINCT d.tracking_no FROM procurement_direct_shipments d
        JOIN procurement_purchase_line_sources s ON s.purchase_no=d.purchase_no AND s.line_id=d.line_id
        WHERE s.sales_no=? AND d.ship_date<=? ORDER BY d.tracking_no""", (number, local_today()))
    linked = None
    inquiry = get(db, 'logistics_inquiries', record['freight_inquiry']) if record and record['freight_inquiry'] else None
    cost = '0' if record and record['method']=='customer_pickup' else None
    currency = None
    if record and record['version_id']:
        quote = db.execute("""SELECT i.number,v.version,v.solution,v.created_at,v.calculation FROM logistics_quote_versions v
            JOIN logistics_inquiries i ON i.id=v.inquiry_id WHERE v.id=?""", (record['version_id'],)).fetchone()
        calculation = loads(quote['calculation'])
        cost, currency = calculation.get('cost'), calculation.get('currency')
        linked = dict(number=quote['number'], version=quote['version'], transport=loads(quote['solution']).get('transport', ''),
                      until=feedback_deadline(quote['created_at'], loads(quote['solution']).get('valid_until')))
    files = db.execute('SELECT id, kind, filename, mime FROM logistics_shipment_files WHERE order_no=? ORDER BY rowid', (number,))
    return dict(order=number, cargo_confirmation=current_cargo(db, number, {'lines': loads(record['items'])} if handed else source), freight_cost=cost, currency=currency,
                freight_inquiry=dict(number=inquiry['number'], status=inquiry['status']) if inquiry else None,
                destination=source.get('destination') or source.get('country') or '', files=[dict(row) for row in files], customer=source['customer'], linked_quote=linked, shipment=dict(record) if record else None,
                lines=loads(record['items']) if handed else quantities(db, number, source),
                bills=bills, direct_numbers=[r[0] for r in direct_numbers],
                quotes=[] if handed or tracking else quote_choices(db, number, source))


def plan(db, number, payload, actor, *, replacing_quote=False):
    fields(payload, ('order', 'revision', 'method', 'origin', 'location', 'carrier', 'version_id'), ('expected_at', 'cargo_note'))
    source = source_order(db, number)
    record = shipment(db, number)
    revision = integer(payload['revision'], '发货记录版本')
    if revision != (record['revision'] if record else 0) or (record and record['stage'] != 'planned'):
        raise Conflict('发货记录已更新，请刷新')
    method, origin = payload['method'], payload['origin']
    if method not in tuple(METHODS) or origin not in ('warehouse', 'supplier'):
        raise ValueError('请选择发货方式和货物来源')
    location = string(payload['location'], '实际交接地点', required=True)
    carrier = string(payload['carrier'], '承运方', required=False)
    note = string(payload.get('cargo_note', record['cargo_note'] if record else ''), '货物信息', 1000)
    expected = string(payload.get('expected_at', record['expected_at'] if record else ''), '预计到货时间', 16)
    if method == 'customer_pickup':
        expected = ''
    elif expected:
        try:
            if datetime.strptime(expected, '%Y-%m-%d %H:%M').strftime('%Y-%m-%d %H:%M') != expected:
                raise ValueError()
        except ValueError:
            raise ValueError('请填写有效的预计到货日期和时间') from None
    version = payload['version_id']
    if method == 'customer_pickup':
        version = None
    if version is not None:
        selected = next((q for q in quote_choices(db, number, source) if q['id'] == token(version)), None)
        if not selected:
            raise Conflict('报价已过期、已变更或不适用本单，请重新询价')
        carrier = selected['provider'] or carrier
    if method == 'customer_pickup' and record and record['freight_inquiry']:
        inquiry_id = record['freight_inquiry']
        db.execute("UPDATE logistics_inquiries SET status='cancelled', revision=revision+1 WHERE id=? AND status IN ('submitted','in_progress')", (inquiry_id,))
        db.execute('UPDATE logistics_shipments SET freight_inquiry=NULL WHERE order_no=?', (number,))
    if not replacing_quote and method != 'customer_pickup' and record and record['version_id'] and method == record['method'] and not version:
        raise Conflict('本安排已引用运价，请选择当前有效的询价结果')
    db.execute("""INSERT INTO logistics_shipments
        (order_no,method,origin,location,carrier,version_id,stage,revision,actor,planned_at)
        VALUES (?,?,?,?,?,?,'planned',1,?,?) ON CONFLICT(order_no) DO UPDATE SET
        method=excluded.method, origin=excluded.origin, location=excluded.location, carrier=excluded.carrier,
        version_id=excluded.version_id, revision=revision+1, actor=excluded.actor, planned_at=excluded.planned_at""",
        (number, method, origin, location, carrier, version, actor, now()))
    db.execute('UPDATE logistics_shipments SET cargo_note=?, expected_at=? WHERE order_no=?', (note, expected, number))


def request_requote(db, number, payload, actor):
    fields(payload, ('order', 'plan', 'cargo'))
    settings = payload['plan']
    if not isinstance(settings, dict) or settings.get('method') != 'company_arranged':
        raise ValueError('仅我方安排运输可发起二次比价')
    record = shipment(db, number)
    if record and record['stage'] == 'handed':
        raise Conflict('已交接的订单不能发起比价')
    if record and record['freight_inquiry']:
        current = get(db, 'logistics_inquiries', record['freight_inquiry'])
        if current['status'] in ('submitted', 'in_progress'):
            return
    source = source_order(db, number)
    cargo = payload['cargo']
    fields(cargo, ('destination', 'boxes', 'weight', 'volume'), ('notes',))
    destination = string(cargo['destination'], '目的地', required=True)
    cargo = requirement({**cargo, 'customer':source['customer'], 'destination':destination,
                         'items':[dict(name=l.get('name',''), model=l.get('model',''), quantity=l['quantity'])
                                  for l in source['lines']]})
    baseline = settings.get('version_id') or (record['version_id'] if record else None)
    if baseline and (not record or record['version_id'] != baseline):
        if token(baseline) not in {q['id'] for q in quote_choices(db, number, source)}:
            raise Conflict('原报价已变更，请刷新后重新发起')
    plan(db, number, {**settings, 'order':number, 'version_id':None}, actor, replacing_quote=True)
    key = new_inquiry(db, source.get('salesperson') or actor, 'shipment:'+number, cargo, baseline=baseline, shipment_order=number, actor=actor)
    db.execute('UPDATE logistics_shipments SET freight_inquiry=? WHERE order_no=?', (key, number))


def handover(db, number, payload, actor):
    fields(payload, ('order', 'revision', 'numbers', 'contact'), ('supplier_proof', 'photos', 'documents', 'supplier_confirmed'))
    record = shipment(db, number)
    revision = integer(payload['revision'], '发货记录版本', 1)
    if not record or record['stage'] != 'planned' or record['revision'] != revision:
        raise Conflict('请刷新发货记录，确认是否已交接')
    if record['method'] not in METHODS:
        raise Conflict('请先确认本单的发货方式')
    source = source_order(db, number)
    lines = quantities(db, number, source)
    confirmation = current_cargo(db, number, source)
    if not confirmation or (confirmation['origin'], confirmation['location']) != (record['origin'], record['location']):
        raise Conflict('尚未确认该备货地点整单齐货，请核对订单后确认')
    if record['method'] == 'company_arranged' and not record['version_id']:
        raise Conflict('请先在物流比价管理确定本单报价，再确认发货')
    if record['version_id'] and record['version_id'] not in {q['id'] for q in quote_choices(db, number, source)}:
        raise Conflict('原报价已过期或已变更，请重新询价并更新发货安排')
    pickup = record['method'] == 'customer_pickup'
    if not pickup and not record['carrier']:
        raise ValueError('请填写实际承运方')
    contact = string(payload['contact'], '提货人或提货单位' if pickup else '交接人', required=pickup)
    raw = payload['numbers']
    if not isinstance(raw, list) or len(raw) != (0 if pickup else 1):
        raise ValueError('客户自提无需运单号，我方安排运输须登记一个运单号')
    waybill = '' if pickup else string(raw[0], '运单号', required=True)
    if re.search(r'[\s,，;；、]', waybill):
        raise ValueError('请只填写一个运单号')
    photos = payload.get('photos', [])
    documents = payload.get('documents', [])
    if not isinstance(photos, list) or not 1 <= len(photos) <= 5:
        raise ValueError('请上传 1–5 张发货时的货物照片')
    if not isinstance(documents, list) or len(documents) > 5:
        raise ValueError('每次发货最多上传 5 份单据')
    uploads = [('photo', image(item)) for item in photos]
    for item in documents:
        filename, content = attachment_content(item)
        if filename.lower().endswith('.pdf') and content.startswith(b'%PDF-'):
            upload = filename, 'application/pdf', content
        else:
            upload = image(item)
        uploads.append(('document', upload))
    if sum(len(upload[2]) for _, upload in uploads) > 15 * 1024 * 1024:
        raise ValueError('发货附件合计不能超过 15 MB')
    for kind, (filename, mime, content) in uploads:
        db.execute('INSERT INTO logistics_shipment_files VALUES (?,?,?,?,?,?)',
                   (identifier(), number, kind, filename, mime, content))
    stamp = now()
    workflow = PurchaseWorkflow(None, None)
    for line in lines:
        shipped = db.execute('SELECT COALESCE(SUM(quantity),0) FROM procurement_shipments WHERE sales_no=? AND demand_line=?',
                             (number, line['id'])).fetchone()[0]
        remaining = line['quantity'] - shipped - workflow._direct_quantity_for_sale(db, number, line['id'])
        if remaining > 0:
            workflow._ship(db, dict(orderNo=number, lineId=line['id'], date=local_today(), quantity=remaining,
                                    reference=number), actor, stamp, confirmed_quantity=line['quantity'])
    db.execute("""UPDATE logistics_shipments SET stage='handed', revision=revision+1, handed_at=?, handed_by=?,
        contact=?, items=? WHERE order_no=?""", (stamp, actor, contact, pack(lines), number))
    if waybill:
        key = identifier()
        db.execute('INSERT INTO logistics_waybills VALUES (?,?,?,?,1)', (key, number, waybill, 'transit'))
        add_event(db, key, 'transit', '已交接承运方', '', actor, stamp)


def dispatch(db, number, payload, actor):
    fields(payload, ('order', 'plan', 'handover'))
    if not isinstance(payload['plan'], dict) or not isinstance(payload['handover'], dict):
        raise ValueError('发货安排格式不正确')
    plan(db, number, {**payload['plan'], 'order': number}, actor)
    handover(db, number, {**payload['handover'], 'order': number,
                         'revision': shipment(db, number)['revision']}, actor)


def add_event(db, key, status, note, recipient, actor, stamp):
    db.execute("""INSERT INTO logistics_waybill_events(waybill_id,status,note,recipient,actor,created_at)
                  VALUES (?,?,?,?,?,?)""", (key, status, note, recipient, actor, stamp))


def track(db, number, payload, actor):
    fields(payload, ('order', 'bill', 'revision', 'status', 'note', 'recipient'))
    key = token(payload['bill'])
    row = db.execute('SELECT * FROM logistics_waybills WHERE id=? AND order_no=?', (key, number)).fetchone()
    if not row or integer(payload['revision'], '运单版本', 1) != row['revision']:
        raise Conflict('运单已更新，请刷新后重试')
    status = payload['status']
    if status not in tuple(EVENTS) or (row['status'] in SIGNED and status != 'exception'):
        raise ValueError('已签收运单仅可重新登记异常，请核对跟踪状态')
    recipient = string(payload['recipient'], '签收人', required=status in SIGNED)
    note = string(payload['note'], '跟踪情况', 1000, required=status not in SIGNED)
    db.execute('UPDATE logistics_waybills SET status=?, revision=revision+1 WHERE id=?', (status, key))
    add_event(db, key, status, note, recipient, actor, now())


def handle(repository, action, body, actor):
    page = body['page']
    from . import receiving
    write = action in ('shipment.confirm_cargo', 'shipment.notify_cargo', 'shipment.plan', 'shipment.requote', 'shipment.dispatch', 'shipment.handover', 'tracking.update') or action in RECEIVING_WRITES
    if action not in PAGE_ACTIONS[page] or not (actor.buy if write else actor.internal):
        raise ServiceError('forbidden', '当前账号没有此物流操作权限')
    payload = {k: v for k, v in body.items() if k != 'page'}
    tracking = page == 'tracking'
    try:
        if action.startswith('receiving.'):
            return receiving.handle(repository, action, body, actor)
        repository.schema_version()
        repository.migrate()
        if action in ('shipment.confirm_cargo', 'shipment.notify_cargo'):
            from modules.procurement.arrival_notices import deliver_cargo
            number = string(payload.get('order'), '销售订单号', required=True)
            with repository.connect(write=True) as db:
                if action == 'shipment.confirm_cargo':
                    key = confirm_cargo(db, number, payload, actor.key)
                else:
                    fields(payload, ('order',))
                    confirmation = current_cargo(db, number, source_order(db, number))
                    if not confirmation or confirmation['origin'] != 'warehouse':
                        raise ValueError('该订单没有需要发送的杭州仓齐货通知')
                    key = confirmation['id']
            deliver_cargo(repository, key)
            with repository.connect() as db:
                return detail(db, number, False)
        with repository.connect(write=write) as db:
            if not write:
                db.execute('BEGIN')
            if page == 'documents':
                from . import documents
                return documents.read(db, action, payload)
            if action == 'statistics.delivery':
                fields(payload)
                return delivery_statistics(db)
            if action.endswith('.list'):
                return {**order_list(db, tracking, payload), 'editable': actor.buy}
            number = string(payload.get('order'), '销售订单号', required=True)
            if write:
                {'shipment.plan': plan, 'shipment.requote': request_requote, 'shipment.dispatch': dispatch, 'shipment.handover': handover,
                 'tracking.update': track}[action](db, number, payload, actor.key)
            elif action == 'shipment.file':
                fields(payload, ('order', 'id'))
                file = db.execute('SELECT filename,mime,content FROM logistics_shipment_files WHERE order_no=? AND id=?',
                                  (number, token(payload['id']))).fetchone()
                if not file:
                    raise ValueError('发货附件不存在')
                return download(file)
            else:
                fields(payload, ('order',))
            return detail(db, number, tracking)
    except Conflict as error:
        raise ServiceError('conflict', str(error)) from None
    except ValueError as error:
        raise ServiceError('invalid', str(error)) from None
    except sqlite3.Error as error:
        logging.getLogger(__name__).exception('Shipment storage operation failed')
        raise ServiceError('storage', '物流数据暂不可用，请刷新后重试') from error
