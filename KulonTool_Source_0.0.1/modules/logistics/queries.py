"""Explicit public and internal projections for inquiries, versions and files."""
from decimal import Decimal
from json import loads
from core import auth

from . import attachments
from .dispatch import accepted, latest, release_state
from .domain import owner_identity
from .repository import pack
from .quotations import effective, feedback_text, publication_terms, shipment_cost_inquiry
from .validation import feedback_deadline, day, fields, flag, integer, markup, money, quote_comparison_issue, string


ACTIVE = ('draft', 'submitted', 'in_progress', 'pending_customer')
HISTORY = ('feedback', 'completed', 'cancelled')
STATUSES = ACTIVE + HISTORY


def summary(db, inquiry):
    cargo = loads(inquiry['requirement'])
    record = {key: inquiry[key] for key in ('id', 'number', 'round', 'owner', 'status', 'revision', 'submitted_at', 'created_at')}
    record.update({key: cargo[key] for key in ('customer', 'destination', 'transport', 'boxes', 'weight', 'weight_unit')})
    version = latest(db, inquiry['id'])
    record.update(customer_price=None, currency=None, baseline_pending=False)
    if version:
        calc = loads(version['calculation'])
        outcome = effective(db, version, calc)
        record.update(customer_price=outcome, currency=calc['currency'] if outcome is not None else None,
                      baseline_pending=bool(calc['exception']))
    return record


def team_inquiries(db, body):
    fields(body, ('scopes',), ('limit', 'offset'))
    scopes = body['scopes']
    if not isinstance(scopes, list) or len(scopes) > 60:
        raise ValueError('询价查看范围无效')
    identities = {account['username'].casefold(): owner_identity(account) for account in auth.load_users()}
    windows = []
    for scope in scopes:
        fields(scope, ('accounts', 'start_date', 'end_date'))
        start, end = day(scope['start_date']), day(scope['end_date'])
        if start > end or not isinstance(scope['accounts'], list) or len(scope['accounts']) > 1000:
            raise ValueError('询价查看范围无效')
        accounts = {identities.get(string(name, '业务员账号', 64, required=True).casefold()) for name in scope['accounts']}
        windows.extend(dict(owner=owner, start=start, end=end) for owner in accounts if owner)
    limit = integer(body.get('limit', 30), '每页条数', 1, 100)
    offset = integer(body.get('offset', 0), '分页位置')
    if not windows:
        return {'items': [], 'total': 0}
    where = """ WHERE submitted_at <> '' AND EXISTS (
        SELECT 1 FROM json_each(?) AS scope
        WHERE owner_id = json_extract(scope.value, '$.owner')
        AND date(submitted_at, '+8 hours') BETWEEN json_extract(scope.value, '$.start')
                                               AND json_extract(scope.value, '$.end'))"""
    params = (pack(windows),)
    total = db.execute('SELECT count(*) FROM logistics_inquiries' + where, params).fetchone()[0]
    rows = db.execute('SELECT * FROM logistics_inquiries' + where +
                      ' ORDER BY submitted_at DESC, id DESC LIMIT ? OFFSET ?', (*params, limit, offset))
    keys = ('number', 'owner', 'submitted_at', 'status', 'customer_price', 'currency')
    return {'items': [{key: item[key] for key in keys} for item in (summary(db, row) for row in rows)], 'total': total}


def list_inquiries(db, body, actor):
    fields(body, optional=('history', 'round', 'status', 'number', 'customer', 'destination', 'owner',
                           'start_date', 'end_date', 'offset', 'limit'))
    conditions, args = [], []
    if actor.internal:
        conditions.append("submitted_at <> ''")
        if actor.exclude_own:
            conditions.append('owner_id <> ?')
            args.append(actor.owner_id)
    else:
        conditions.append('owner_id = ?')
        args.append(actor.owner_id)
    scop = ' WHERE ' + ' AND '.join(conditions)
    stats = dict.fromkeys(STATUSES, 0)
    for row in db.execute('SELECT status, count(*) FROM logistics_inquiries' + scop + ' GROUP BY status', args):
        stats[row[0]] = row[1]
    if 'history' in body:
        statuses = HISTORY if flag(body['history']) else ACTIVE
        conditions.append('status IN (' + ','.join('?' for _ in statuses) + ')')
        args.extend(statuses)
    if body.get('status'):
        if body['status'] not in STATUSES:
            raise ValueError('询价状态无效')
        conditions.append('status = ?')
        args.append(body['status'])
    if 'round' in body:
        conditions.append('round = ?')
        args.append(integer(body['round'], '询价类型', 1, 2))
    if 'owner' in body and not actor.internal:
        raise ValueError('当前账号不支持按业务员筛选')
    for field, expr in (('owner', 'owner'), ('number', 'number'),
                        ('customer', "json_extract(requirement, '$.customer')"),
                        ('destination', "json_extract(requirement, '$.destination')")):
        query = string(body.get(field, ''), '筛选条件')
        if query:
            conditions.append(f'instr(lower({expr}), lower(?)) > 0')
            args.append(query)
    start = day(body['start_date']) if 'start_date' in body else ''
    end = day(body['end_date']) if 'end_date' in body else ''
    if start and end and start > end:
        raise ValueError('提交日期范围无效')
    for operator, bound in (('>=', start), ('<=', end)):
        if bound:
            conditions.append(f"date(submitted_at, '+8 hours') {operator} ?")
            args.append(bound)
    where = ' WHERE ' + ' AND '.join(conditions)
    total = db.execute('SELECT count(*) FROM logistics_inquiries' + where, args).fetchone()[0]
    limit, offset = integer(body.get('limit', 30), '每页条数', 1, 100), integer(body.get('offset', 0), '分页位置')
    rows = db.execute('SELECT * FROM logistics_inquiries' + where +
                      ' ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?', (*args, limit, offset))
    return {'items': [summary(db, inquiry) for inquiry in rows], 'total': total, 'stats': stats}


def version_view(db, version, actor):
    calc = loads(version['calculation'])
    failed = bool(calc['exception'])
    confirmations = [dict(row) for row in db.execute('''SELECT id, outcome, note, actor, created_at
        FROM logistics_customer_confirmations WHERE version_id = ? ORDER BY created_at, id''', (version['id'],))]
    for confirmation in confirmations:
        confirmation['files'] = attachments.metadata(db, version['inquiry_id'], 'confirmation', confirmation['id'])
    result = {key: version[key] for key in ('id', 'version', 'actor', 'created_at')}
    result['usable_until'] = feedback_deadline(version['created_at'], loads(version['solution'])['valid_until'])
    result.update(solution=None if failed and not actor.internal else loads(version['solution']),
                  currency=None if failed and not actor.internal else calc['currency'],
                  original=calc['original'], effective=effective(db, version, calc),
                  pending=None if confirmations and confirmations[-1]['outcome'] == 'accepted' else calc['pending'],
                  difference=calc['difference'], confirmations=confirmations,
                  baseline_pending=failed)
    if actor.internal:
        delta = money(Decimal(calc['cost']) - Decimal(calc['baseline_cost']), calc['currency']) if calc['baseline_cost'] else None
        result.update(quote_id=version['quote_id'], cost=calc['cost'], baseline_cost=calc['baseline_cost'],
                      cost_difference=delta, markup_rate=calc['markup_rate'], calculated=calc['calculated'],
                      trend=calc['changed'], exception=calc['exception'])
    return result


def quote_views(db, inquiry, transport):
    result = []
    rows = db.execute('''SELECT q.*, EXISTS(SELECT 1 FROM logistics_quotations WHERE supersedes = q.id) AS replaced,
        EXISTS(SELECT 1 FROM logistics_quote_versions WHERE quote_id = q.id) AS published
        FROM logistics_quotations q WHERE q.inquiry_id = ? ORDER BY q.created_at, q.id''', (inquiry,))
    for row in rows:
        terms = loads(row['terms'])
        result.append({**terms, 'id': row['id'], 'channel': loads(row['channel']), 'actor': row['actor'],
                       'created_at': row['created_at'], 'supersedes': row['supersedes'],
                       'replaced': bool(row['replaced']), 'published': bool(row['published']),
                       'calculated': markup(terms['cost'], terms['currency']),
                       'comparison_issue': quote_comparison_issue(terms, transport),
                       'files': attachments.metadata(db, inquiry, 'quote', row['id'])})
    return result


def detail(db, inquiry, actor):
    key = inquiry['id']
    result = summary(db, inquiry)
    raw_versions = db.execute('SELECT * FROM logistics_quote_versions WHERE inquiry_id = ? ORDER BY version DESC', (key,))
    versions = [version_view(db, item, actor) for item in raw_versions]
    result.update(shipment_cost=shipment_cost_inquiry(inquiry), requirement=loads(inquiry['requirement']), versions=versions,
                  files=attachments.metadata(db, key, 'product', key),
                  product_images=attachments.product_rows(db, key),
                  orders=[row[0] for row in db.execute(
                      'SELECT order_id FROM logistics_inquiry_orders WHERE inquiry_id = ? ORDER BY order_id', (key,))])
    if inquiry['demand_id']:
        result['release'] = release_state(db, inquiry['demand_id'])
    if actor.internal:
        result.update(quotes=quote_views(db, key, result['requirement'].get('transport', '')),
                      selected_quote=inquiry['selected_quote'])
        if actor.buy and versions:
            notification = db.execute('SELECT status, error, text FROM logistics_feedback_notifications WHERE version_id=?',
                                      (versions[0]['id'],)).fetchone()
            if notification:
                result['notification'] = dict(notification)
        if actor.buy and inquiry['status'] == 'in_progress' and not shipment_cost_inquiry(inquiry):
            selected = next((q for q in result['quotes'] if q['id'] == inquiry['selected_quote'] and not q['published']), None)
            if selected:
                _, calc = publication_terms(db, inquiry, selected)
                result['feedback_preview'] = dict(amount=calc['pending'] or calc['effective'], pending=bool(calc['pending']),
                                                  exception=calc['exception'],
                                                  text=feedback_text(inquiry['number'], result['requirement'], selected, calc))
    return result


def history(db, inquiry, actor, body):
    fields(body, optional=('before',))
    before = integer(body['before'], '操作记录位置', 1, 2**53 - 1) if 'before' in body else None
    params = [inquiry['id']]
    where = ' WHERE inquiry_id = ?'
    if not actor.internal:
        where += ' AND internal = 0'
    if before is not None:
        where += ' AND id < ?'
        params.append(before)
    columns = 'id, action, actor, created_at' + (', reference' if actor.internal else '')
    rows = [dict(row) for row in db.execute(f'SELECT {columns} FROM logistics_inquiry_logs' +
                                           where + ' ORDER BY id DESC LIMIT 101', params)]
    return {'items': rows[:100], 'next': rows[99]['id'] if len(rows) > 100 else None}
