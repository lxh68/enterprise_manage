"""Channel quote, publication and customer confirmation state transitions."""
from decimal import Decimal
from json import loads
import re

from . import attachments
from .dispatch import Conflict, accepted, get, latest
from .repository import audit, identifier, now, pack
from .validation import MARKUP, cargo_scope, fields, integer, local_today, feedback_deadline, markup, money, quotation, quote_comparison_issue, string, token


def touch(db, inquiry, *, status=None, selected=None):
    db.execute('''UPDATE logistics_inquiries SET status = ?, selected_quote = ?, revision = revision + 1
        WHERE id = ?''', (status or inquiry['status'], selected, inquiry['id']))


def revise(db, inquiry, expected):
    if inquiry['revision'] != integer(expected, '询价版本', 1, 2_147_483_647):
        raise Conflict('询价已更新，请刷新后重试')


def quote_row(db, inquiry, value):
    row = get(db, 'logistics_quotations', token(value))
    if not row or row['inquiry_id'] != inquiry:
        raise ValueError('渠道报价不存在')
    return row


def live_quote(db, inquiry, value):
    row = quote_row(db, inquiry, value)
    if db.execute('SELECT 1 FROM logistics_quotations WHERE supersedes = ?', (row['id'],)).fetchone():
        raise Conflict('此渠道报价已有修订，请选择最新记录')
    return row


def valid_quote(db, inquiry, value):
    row = live_quote(db, inquiry['id'], value)
    terms = loads(row['terms'])
    issue = quote_comparison_issue(terms, loads(inquiry['requirement']).get('transport', ''))
    if issue:
        raise ValueError(f'{issue}，请登记或选择符合要求的报价')
    return row


def add_quote(db, inquiry, body, actor):
    fields(body, ('revision', 'quote'), ('supersedes', 'files'))
    revise(db, inquiry, body['revision'])
    if inquiry['status'] != 'in_progress':
        raise Conflict('请先开始询价或发起重新询价')
    terms = quotation(body['quote'])
    if any(number.upper() != inquiry['number'] for number in
           re.findall(r'\bLQ-\d{8}-\d+\b', terms['source_reply'], re.IGNORECASE)):
        raise ValueError('回复包含其他询价编号，请核对报价归属')
    if terms['channel_id']:
        target = get(db, 'logistics_channels', terms['channel_id'])
        if not target or not target['enabled']:
            raise ValueError('请选择已启用的物流渠道')
        channel_details = target['details']
    else:
        sequence = db.execute('SELECT count(*) FROM logistics_quotations WHERE inquiry_id = ?', (inquiry['id'],)).fetchone()[0] + 1
        channel_details = pack(dict(provider='未指定物流公司', name=f'报价 {sequence}', transport=terms['transport'],
                                    contact='', phone='', coverage='', notes=''))
    prior = live_quote(db, inquiry['id'], body['supersedes']) if 'supersedes' in body else None
    if prior and db.execute('SELECT 1 FROM logistics_quote_versions WHERE quote_id = ?', (prior['id'],)).fetchone():
        raise Conflict('已发布渠道报价必须以新的报价记录重新登记')
    if prior and loads(prior['terms'])['channel_id'] != terms['channel_id']:
        raise ValueError('修订须使用原渠道。其他渠道请另行登记报价')
    uploads = body.get('files', [])
    if not isinstance(uploads, list) or len(uploads) > 2:
        raise ValueError('每次可上传最多 2 张报价凭证')
    files = [attachments.image(upload) for upload in uploads]
    if sum(len(content) for _, _, content in files) > 6 * 1024 * 1024:
        raise ValueError('本次报价凭证合计不能超过 6 MB')
    previous = prior['id'] if prior else None
    if previous and len(attachments.metadata(db, inquiry['id'], 'quote', previous)) + len(uploads) > attachments.MAX_IMAGES:
        raise ValueError('报价凭证数量已达上限')
    key = identifier()
    db.execute('INSERT INTO logistics_quotations VALUES (?, ?, ?, ?, ?, ?, ?)',
               (key, inquiry['id'], previous, prior['channel'] if prior and not terms['channel_id'] else channel_details, pack(terms), actor, now()))
    if previous:
        db.execute('''INSERT INTO logistics_attachments
            SELECT lower(hex(randomblob(16))), inquiry_id, kind, ?, filename, mime, content, 1, actor, created_at
            FROM logistics_attachments WHERE inquiry_id = ? AND kind = 'quote' AND target_id = ? AND active = 1''',
            (key, inquiry['id'], previous))
    for upload in files:
        attachments.insert(db, inquiry['id'], 'quote', key, upload, actor)
    selected = inquiry['selected_quote']
    touch(db, inquiry, selected=selected if selected != previous else None)
    audit(db, inquiry['id'], 'quote_revised' if previous else 'quote_added', actor, internal=True, reference=key)


def client_solution(quote):
    channel, terms = loads(quote['channel']), loads(quote['terms'])
    carrier = terms.get('carrier_name') if not terms['channel_id'] else ''
    return {'provider': carrier or channel['provider'], 'channel': '' if carrier else channel['name'], 'transport': terms['transport'],
            'transit': terms['transit'], 'valid_until': terms['valid_until'], 'service': terms['service']}


def select(db, inquiry, body, actor):
    fields(body, ('revision', 'quote_id'))
    revise(db, inquiry, body['revision'])
    if inquiry['status'] != 'in_progress':
        raise Conflict('当前状态不能选择运输方案')
    selected = valid_quote(db, inquiry, body['quote_id'])
    if db.execute('SELECT 1 FROM logistics_quote_versions WHERE quote_id = ?', (selected['id'],)).fetchone():
        raise Conflict('请登记或选择本次重新询价的报价')
    touch(db, inquiry, selected=selected['id'])
    audit(db, inquiry['id'], 'solution_selected', actor, internal=True, reference=selected['id'])


def effective(db, version, calc):
    if calc['pending'] and accepted(db, version['id']):
        return calc['pending']
    return calc['effective']


def _baseline(db, inquiry, terms):
    version = get(db, 'logistics_quote_versions', inquiry['baseline_version']) if inquiry['baseline_version'] else None
    if not version:
        return None, '缺少有效的第一轮客户运费报价或统一合并报价依据'
    original = get(db, 'logistics_inquiries', version['inquiry_id'])
    first, second = loads(original['requirement']), loads(inquiry['requirement'])
    if (not first['customer_id'] or first['customer_id'].casefold() != second['customer_id'].casefold()
            or cargo_scope(first) != cargo_scope(second)):
        return None, '两轮客户或整批货物与目的地范围不一致，请核实统一报价依据'
    prior = loads(version['calculation'])
    if not prior['effective']:
        return None, '原客户运费无法确认'
    if prior['currency'] != terms['currency']:
        return None, '两轮报价币种不同，请提供相同币种的有效报价依据'
    normalize = lambda text: ' '.join(text.casefold().split())
    if normalize(prior['fee_scope']) != normalize(terms['fee_scope']):
        return None, '两轮报价费用口径不同，请提供一致费用口径的有效报价依据'
    return prior, ''


def shipment_cost_inquiry(inquiry):
    return inquiry['round'] == 2 and inquiry['demand_id'] is None


def publication_terms(db, inquiry, terms):
    candidate = markup(terms['cost'], terms['currency'])
    calc = {key: terms[key] for key in ('currency', 'cost', 'fee_scope')}
    calc.update(markup_rate=str(MARKUP), calculated=candidate, baseline_cost=None, original=None,
                effective=None, pending=None, difference=None, changed=None, exception='')
    status = 'feedback'
    if shipment_cost_inquiry(inquiry):
        if inquiry['baseline_version']:
            prior = get(db, 'logistics_quote_versions', inquiry['baseline_version'])
            baseline = loads(prior['calculation'])
            if baseline.get('currency') == terms['currency']:
                calc['baseline_cost'] = baseline.get('cost')
        return 'completed', calc
    if inquiry['round'] == 1:
        calc['effective'] = candidate
    else:
        baseline, calc['exception'] = _baseline(db, inquiry, terms)
        status = 'in_progress' if calc['exception'] else 'completed'
        if baseline:
            current_cost, original_cost = Decimal(terms['cost']), Decimal(baseline['cost'])
            calc.update(baseline_cost=baseline['cost'], original=baseline['effective'],
                        changed='increase' if current_cost > original_cost else
                                'decrease' if current_cost < original_cost else 'unchanged',
                        effective=baseline['effective'])
            # Use the latest accepted/effective round-two price when a later version is pending.
            for version in db.execute('''SELECT * FROM logistics_quote_versions WHERE inquiry_id = ? ORDER BY version DESC''',
                                      (inquiry['id'],)):
                prior = loads(version['calculation'])
                if not prior['exception'] and (price := effective(db, version, prior)) is not None:
                    calc['effective'] = price
                    break
            if calc['changed'] == 'increase':
                calc['pending'] = candidate
                status = 'pending_customer'
            calc['difference'] = money(Decimal(calc['pending'] or calc['effective']) -
                                       Decimal(calc['original']), calc['currency'])
    return status, calc


def feedback_text(number, cargo, terms, calc):
    if calc['exception']:
        return ''
    label = '待客户确认运费' if calc['pending'] else '对客运费'
    return '\n'.join(('物流询价结果', f"询价编号：{number}", f"客户：{cargo['customer']}",
                      f"目的地：{cargo['destination']}", f"{label}：{calc['pending'] or calc['effective']} {calc['currency']}",
                      f"实际运输方式：{terms['transport']}", f"预计到货：{terms['transit']}"))


def publish(db, inquiry, body, actor):
    fields(body, ('revision',))
    revise(db, inquiry, body['revision'])
    if inquiry['status'] != 'in_progress' or not inquiry['selected_quote']:
        raise Conflict('请先选择有效运输方案')
    quote = valid_quote(db, inquiry, inquiry['selected_quote'])
    previous = latest(db, inquiry['id'])
    if previous and previous['quote_id'] == quote['id']:
        raise Conflict('请登记或选择本次重新询价的报价')
    status, calc = publication_terms(db, inquiry, loads(quote['terms']))
    key = identifier()
    db.execute('INSERT INTO logistics_quote_versions VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
               (key, inquiry['id'], previous['version'] + 1 if previous else 1, quote['id'],
                pack(client_solution(quote)), pack(calc), actor, now()))
    touch(db, inquiry, status=status, selected=None if calc['exception'] else quote['id'])
    audit(db, inquiry['id'], 'baseline_exception' if calc['exception'] else 'published', actor, reference=key)
    if not calc['exception'] and not shipment_cost_inquiry(inquiry):
        cargo = loads(inquiry['requirement'])
        terms = loads(quote['terms'])
        text = feedback_text(inquiry['number'], cargo, terms, calc)
        db.execute('INSERT INTO logistics_feedback_notifications(version_id, owner_id, text) VALUES (?,?,?)',
                   (key, inquiry['owner_id'], text))


def confirm(db, inquiry, body, actor):
    fields(body, ('version_id', 'outcome'), ('note', 'file', 'request_id'))
    version = latest(db, inquiry['id'])
    if not version or token(body['version_id']) != version['id']:
        raise Conflict('客户确认仅适用于最新报价版本')
    outcome = body['outcome']
    if outcome not in ('accepted', 'not_accepted', 'follow_up'):
        raise ValueError('客户沟通结果无效')
    note = string(body.get('note', ''), '客户沟通备注', 1000)
    request_id = token(body['request_id']) if 'request_id' in body else None
    if request_id:
        existing = db.execute('''SELECT * FROM logistics_customer_confirmations
            WHERE version_id = ? AND request_id = ?''', (version['id'], request_id)).fetchone()
        if existing:
            proof = db.execute('''SELECT filename, mime, content FROM logistics_attachments
                WHERE inquiry_id = ? AND kind = 'confirmation' AND target_id = ?''',
                (inquiry['id'], existing['id'])).fetchone()
            upload = attachments.image(body['file']) if 'file' in body else None
            if (existing['outcome'] != outcome or existing['note'] != note
                    or (tuple(proof) if proof else None) != upload):
                raise Conflict('同一客户确认请求包含不同数据')
            return
    if accepted(db, version['id']) and outcome == 'accepted' and inquiry['status'] == 'completed':
        return
    if inquiry['status'] != 'pending_customer' or not loads(version['calculation'])['pending']:
        raise Conflict('当前报价没有待确认的客户运费')
    valid_until = loads(version['solution'])['valid_until']
    if outcome == 'accepted' and feedback_deadline(version['created_at'], valid_until) < local_today():
        raise Conflict('运输报价已过期，请重新询价后再确认')
    key = identifier()
    db.execute('INSERT INTO logistics_customer_confirmations VALUES (?, ?, ?, ?, ?, ?, ?)',
               (key, version['id'], outcome, note, actor, now(), request_id))
    if 'file' in body:
        attachments.insert(db, inquiry['id'], 'confirmation', key, attachments.image(body['file']), actor)
    touch(db, inquiry, status='completed' if outcome == 'accepted' else 'pending_customer',
          selected=version['quote_id'])
    audit(db, inquiry['id'], 'customer_' + outcome, actor, reference=version['id'])
