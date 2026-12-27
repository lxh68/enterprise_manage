"""Verify P1 on a temporary SQLite database and real loopback HTTP, optionally with the native WebView."""
import argparse
from base64 import b64decode, b64encode
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
import time
from unittest.mock import patch

from check_logistics_p0 import SOURCE, wait_for_view


CARGO = {
    'customer': 'P1 Test Customer', 'customer_id': 'customer-01', 'address': '15 Test Road',
    'destination': '新加坡', 'boxes': 2, 'weight': '12', 'weight_unit': 'kg',
    'volume': '1.2', 'volume_unit': 'm³', 'transport': '空运',
    'items': [{'name': 'Power supply', 'model': 'P1-X', 'quantity': 8},
              {'name': 'Cable', 'model': 'P1-Y', 'quantity': 24}],
    'source': 'isolated', 'external_id': 'fixture-01',
}
CUSTOMER_FIXTURE = {
    'customer_key_id': 'p1-directory-fixture', 'bill_code': 'P1-Directory-Fixture',
    'company_name': 'Native WebView Draft', 'short_name': '', 'address_detail': 'Fixture Address',
    'address_country': '新加坡', 'region': '东南亚', 'email': 'private@example.test',
    'attn': 'P1 Shipping Contact', 'tel': '+65 9123 4567',
}
PAGED_CUSTOMERS = [CUSTOMER_FIXTURE] + [
    dict(CUSTOMER_FIXTURE, customer_key_id=f'customer-{index}', bill_code=f'PAGING-{index:03}',
         company_name=f'Pagination Customer {index:03}')
    for index in range(1, 108)
]
PRIVATE_KEYS = {
    'quotes', 'selected_quote', 'quote_id', 'cost', 'baseline_cost', 'cost_difference', 'base',
    'extras', 'channel_id', 'fee_scope', 'markup_rate', 'calculated', 'trend', 'exception',
}


def rpc(client, action, **body):
    return client.call('logistics.' + action, {'page': 'quotation', **body})


def refused(client, code, action, **body):
    from controlled.client import RemoteError
    try:
        rpc(client, action, **body)
    except RemoteError as error:
        assert error.code == code, (action, error.code, str(error))
        return str(error)
    raise AssertionError(f'Unexpected access for {action}')


def image(name, color):
    from PIL import Image
    with BytesIO() as buf:
        Image.new('RGB', (8, 8), color).save(buf, format='PNG')
        return {'name': name, 'content': b64encode(buf.getvalue()).decode('ascii')}


def public_projection(record):
    if isinstance(record, dict):
        assert not record.keys() & PRIVATE_KEYS, record.keys() & PRIVATE_KEYS
        for value in record.values():
            public_projection(value)
    elif isinstance(record, list):
        for item in record:
            public_projection(item)


def channel(client, name):
    return rpc(client, 'channel.save', channel={'provider': name, 'name': 'Standard',
                                                'transport': '空运'}, enabled=True)


def add_quote(client, row, source, base='1000', *, currency='CNY', extras='0', include_proof=False, **changes):
    quote = {'channel_id': source['id'], 'transport': '空运', 'base': base, 'extras': extras,
             'currency': currency, 'transit': '5–7 天', 'fee_scope': '含门到门运输与报关',
             'quoted_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
             'service': '门到门', 'notes': 'Internal confidential memo'}
    quote.update(changes)
    return rpc(client, 'quote.save', id=row['id'], revision=row['revision'], quote=quote,
               files=[image('internal.png', 'black')] if include_proof else [])


def select_and_publish(client, row, quote_id=None):
    row = rpc(client, 'quote.select', id=row['id'], revision=row['revision'],
              quote_id=quote_id or row['quotes'][-1]['id'])
    return rpc(client, 'quote.publish', id=row['id'], revision=row['revision'])


def first_round(sales, buyer, observer, admin, chosen, other):
    draft = rpc(sales, 'inquiry.create', requirement={'customer': CARGO['customer']})
    assert draft['status'] == 'draft'
    refused(buyer, 'forbidden', 'inquiry.get', id=draft['id'])
    draft = rpc(sales, 'draft.save', id=draft['id'], revision=draft['revision'], requirement=CARGO)
    for name, color in (('product-red.png', 'red'), ('product-blue.png', 'blue')):
        draft = rpc(sales, 'product_image.add', id=draft['id'], revision=draft['revision'], file=image(name, color))
    assert len(draft['files']) == 2
    bad = {'name': 'not-image.png', 'content': 'YWFhYQ=='}
    refused(sales, 'invalid', 'product_image.add', id=draft['id'], revision=draft['revision'], file=bad)
    refused(sales, 'invalid', 'product_image.add', id=draft['id'], revision=draft['revision'],
            file={**bad, 'name': '../bad.png'})
    first = rpc(sales, 'inquiry.submit', id=draft['id'], revision=draft['revision'])
    assert first['status'] == 'submitted' and first['submitted_at']
    assert rpc(buyer, 'inquiry.list', history=False, owner='p1sales', customer='Test Customer',
               destination='新加坡', number=first['number'], round=1)['items'][0]['id'] == first['id']
    refused(observer, 'forbidden', 'inquiry.get', id=first['id'])
    for file in first['files']:
        test = rpc(buyer, 'attachment.get', id=first['id'], file_id=file['id'])
        assert test['mime'] == 'image/png' and test['filename'] == file['filename']
        refused(observer, 'forbidden', 'attachment.get', id=first['id'], file_id=file['id'])
    refused(sales, 'forbidden', 'channel.list')
    refused(sales, 'forbidden', 'quote.select', id=first['id'], revision=first['revision'], quote_id=first['id'])
    refused(sales, 'conflict', 'draft.save', id=first['id'], revision=first['revision'], requirement=CARGO)
    refused(admin, 'forbidden', 'inquiry.start', id=first['id'], revision=first['revision'])
    first = rpc(buyer, 'inquiry.start', id=first['id'], revision=first['revision'])
    first = add_quote(buyer, first, chosen, '990', extras='10', include_proof=True)
    proof = first['quotes'][0]['files'][0]['id']
    assert rpc(buyer, 'attachment.get', id=first['id'], file_id=proof)['filename'] == 'internal.png'
    refused(sales, 'forbidden', 'attachment.get', id=first['id'], file_id=proof)
    only_one = select_and_publish(buyer, first)
    assert only_one['versions'][0]['effective'] == '1050.00'
    first = rpc(buyer, 'inquiry.start', id=first['id'], revision=only_one['revision'])
    first = add_quote(buyer, first, chosen, '1000')
    first = add_quote(buyer, first, other, '800')
    assert len(first['quotes']) == 3 and first['quotes'][-1]['calculated'] == '840.00'
    first = select_and_publish(buyer, first, first['quotes'][-2]['id'])
    assert first['status'] == 'feedback' and first['versions'][0]['version'] == 2
    assert first['versions'][0]['effective'] == '1050.00'
    customer_view = rpc(sales, 'inquiry.get', id=first['id'])
    assert customer_view['versions'][0]['solution']['provider'] == 'P1 Preferred Carrier'
    audit = rpc(sales, 'inquiry.history', id=first['id'])
    assert not any(item['action'] in {'quote_added', 'solution_selected'} for item in audit['items'])
    for projection in (customer_view, audit, rpc(sales, 'inquiry.list', history=True)):
        public_projection(projection)
        dumped = json.dumps(projection)
        assert 'Internal confidential memo' not in dumped and 'P1 Other Carrier' not in dumped
    assert rpc(admin, 'inquiry.get', id=first['id'])['versions'][0]['cost'] == '1000.00'
    details = {key: other[key] for key in ('provider', 'name', 'transport')}
    details['notes'] = 'changed channel notes'
    disabled = rpc(buyer, 'channel.save', id=other['id'], revision=other['revision'], channel=details, enabled=False)
    history = rpc(buyer, 'inquiry.get', id=first['id'])
    assert history['quotes'][-1]['channel']['notes'] != details['notes']
    assert not rpc(buyer, 'channel.list', enabled_only=True, query=other['provider'])['items']
    rpc(buyer, 'channel.save', id=other['id'], revision=disabled['revision'], channel=details, enabled=True)
    print('PASS first round, draft and queue, PNG uploads and permissions, one/many suppliers, feedback and audit', flush=True)
    return first


def snapshot(first, key, *, ready=(True, True), confirmed=True, revision=1, cargo=None, active=True):
    return {'demand_id': key, 'owner': 'p1sales', 'actor': 'isolated-order-adapter', 'revision': revision,
            'baseline_inquiry': first['id'] if first else None,
            'baseline_version': first['versions'][0]['id'] if first and first['versions'] else None,
            'cargo': cargo or CARGO, 'confirmed': confirmed, 'active': active,
            'orders': [{'id': f'SO-{key}-{i + 1}', 'customer_id': CARGO['customer_id'], 'ready': value}
                       for i, value in enumerate(ready)]}


def order_triggers(integration, first):
    partial = snapshot(first, 'partial', ready=(True, False))
    assert integration.receive(**partial)['inquiry_id'] is None
    partial['orders'][1]['ready'] = True
    partial['revision'] = 2
    generated = integration.receive(**partial)
    assert generated['inquiry_id'] and generated == integration.receive(**partial)
    assert len(integration.release('partial')['reasons']) == 1
    cargo_first = snapshot(first, 'arrived', confirmed=False)
    assert integration.receive(**cargo_first)['inquiry_id'] is None
    cargo_first.update(confirmed=True, revision=2)
    assert integration.receive(**cargo_first)['inquiry_id']
    assert not integration.release('unknown')['allowed']
    from modules.logistics.dispatch import Conflict
    overlap = {**partial, 'demand_id': 'other-demand', 'revision': 1}
    try:
        integration.receive(**overlap)
    except Conflict:
        pass
    else:
        raise AssertionError('An order was reserved twice')
    mixed = snapshot(first, 'mixed')
    mixed['orders'][0]['customer_id'] = 'different'
    try:
        integration.receive(**mixed)
    except ValueError as error:
        assert '不同客户' in str(error)
    else:
        raise AssertionError('Combined different customers')
    assert not integration.release('mixed')['allowed'] and not integration.release('other-demand')['allowed']
    print('PASS readiness/confirmation in both orders, trigger idempotency, cross-client and overlap rejection', flush=True)


def round_two(integration, first, buyer, source, key, cost, *, currency='CNY', cargo=None, **terms):
    demand = snapshot(first, key, cargo=cargo)
    result = integration.receive(**demand)
    assert result['inquiry_id'] and not result['allowed']
    row = rpc(buyer, 'inquiry.get', id=result['inquiry_id'])
    assert len(row['orders']) == 2 and row['round'] == 2
    row = rpc(buyer, 'inquiry.start', id=row['id'], revision=row['revision'])
    row = add_quote(buyer, row, source, cost, currency=currency, **terms)
    return select_and_publish(buyer, row), demand


def second_round(integration, first, sales, buyer, admin, source):
    order_triggers(integration, first)
    for case, raw, pending in [('lower', '900', None), ('equal', '1000', None),
                               ('small-rise', '1020', '1071.00'), ('large-rise', '1200', '1260.00')]:
        row, demand = round_two(integration, first, buyer, source, case, raw)
        version = row['versions'][0]
        assert (version['effective'], version['pending']) == ('1050.00', pending)
        assert integration.release(case)['allowed'] == (not pending)
        viewer = rpc(sales, 'inquiry.get', id=row['id'])
        public_projection(viewer)
        if not pending:
            continue
        assert viewer['status'] == 'pending_customer'
        key = version['id']
        refused(buyer, 'forbidden', 'customer.confirm', id=row['id'], version_id=key, outcome='accepted')
        refused(admin, 'forbidden', 'customer.confirm', id=row['id'], version_id=key, outcome='accepted')
        pending_payload = {'id': row['id'], 'version_id': key, 'outcome': 'not_accepted',
                           'note': '还在沟通', 'request_id': 'a' * 32}
        result = rpc(sales, 'customer.confirm', **pending_payload)
        assert result == rpc(sales, 'customer.confirm', **pending_payload)
        assert not result['release']['allowed']
        result = rpc(sales, 'customer.confirm', id=row['id'], version_id=key, outcome='accepted',
                     note='已同意', file=image('confirmation.png', 'green'))
        duplicate = rpc(sales, 'customer.confirm', id=row['id'], version_id=key, outcome='accepted')
        assert result == duplicate and integration.release(case)['allowed']
        assert result['versions'][0]['effective'] == pending and len(result['versions'][0]['confirmations']) == 2
        proof = result['versions'][0]['confirmations'][-1]['files'][0]['id']
        assert rpc(sales, 'attachment.get', id=row['id'], file_id=proof)['filename'] == 'confirmation.png'
        if case == 'small-rise':
            demand['orders'][1]['ready'] = False
            demand['revision'] = 2
            assert not integration.receive(**demand)['allowed']
            demand['orders'][1]['ready'] = True
            demand['revision'] = 3
            assert integration.receive(**demand)['allowed']
            row = rpc(buyer, 'inquiry.start', id=row['id'], revision=result['revision'])
            assert not integration.release(case)['allowed']
            row = select_and_publish(buyer, add_quote(buyer, row, source, '1100'))
            latest = row['versions'][0]
            assert (latest['effective'], latest['pending']) == ('1071.00', '1155.00')
            assert row['status'] == 'pending_customer' and not row['release']['allowed']
            refused(sales, 'conflict', 'customer.confirm', id=row['id'], version_id=key, outcome='accepted')
    change = deepcopy(CARGO)
    change['items'][1]['quantity'] += 1
    for case, baseline, currency, cargo, params in (
            ('currency', first, 'USD', None, {}), ('missing', None, 'CNY', None, {}),
            ('unverified', {**first, 'versions': []}, 'CNY', None, {}),
            ('cargo', first, 'CNY', change, {}), ('scope', first, 'CNY', None, {'fee_scope': '不含报关'})):
        row, _ = round_two(integration, baseline, buyer, source, case, '800', currency=currency, cargo=cargo, **params)
        assert row['versions'][0]['baseline_pending']
        assert '报价基准待核实' in integration.release(case)['reasons']
        view = rpc(sales, 'inquiry.get', id=row['id'])
        assert view['versions'][0]['solution'] is None
        public_projection(view)
    print('PASS 900 / 1000 / 1020 / 1100 / 1200 costs, version-bound confirmation, readiness regression, baseline exceptions', flush=True)


def concurrent_selection(sales, buyer, second_buyer, first_channel, second_channel):
    from controlled.client import RemoteError
    row = rpc(sales, 'inquiry.create', requirement=CARGO, submit=True)
    row = rpc(buyer, 'inquiry.start', id=row['id'], revision=row['revision'])
    row = add_quote(buyer, row, first_channel)
    quote_id = row['quotes'][0]['id']
    row = add_quote(buyer, row, second_channel, '1050')
    options = [quote_id, row['quotes'][-1]['id']]
    ready = Barrier(2)

    def compete(pair):
        client, candidate = pair
        ready.wait(timeout=5)
        try:
            return rpc(client, 'quote.select', id=row['id'], revision=row['revision'], quote_id=candidate)['selected_quote']
        except RemoteError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(compete, zip((buyer, second_buyer), options)))
    assert results.count('conflict') == 1
    final = rpc(buyer, 'inquiry.get', id=row['id'])
    assert final['selected_quote'] in results and final['selected_quote'] in options
    assert len(final['quotes']) == 2
    print('PASS concurrent selection returns one success and one conflict', flush=True)



def native_workbench(sales, buyer, observer, source, integration):
    import tkinter as tk
    from ui.logistics_component import LogisticsComponent

    root = tk.Tk()
    # Let the test host request a full-size viewport even on desktops with a taskbar.
    root.maxsize(1920, 1080)

    def run(client, steps, *, zoom=1.0):
        parent = tk.Frame(root)
        parent.pack(fill='both', expand=True)
        component = LogisticsComponent(None, 'quotation', client)
        component.setup(parent)
        component.on_show()

        def wait(expr):
            try:
                wait_for_view(root, component, expr)
            except AssertionError as error:
                output = []
                component.module.view.eval_js_with_callback(
                    """({
                        viewport: [innerWidth, innerHeight],
                        messages: Array.from(document.querySelectorAll('.el-alert,.form-error,.inquiry-photo-placeholder'))
                            .map(x => [x.innerText, x.querySelector('[title]')?.title].filter(Boolean).join(' ')).filter(Boolean)
                    })""",
                    output.append)
                deadline = time.monotonic() + 2
                while not output and time.monotonic() < deadline:
                    root.update()
                    time.sleep(.03)
                raise AssertionError(f'{error}; WebView state: {output}') from error

        def execute(script):
            component.module.view.eval_js(script)

        def click(text, *, selector='button'):
            code = f"Array.from(document.querySelectorAll({json.dumps(selector)})).find(x => x.getClientRects().length && !x.disabled && x.innerText.trim() === {json.dumps(text)})"
            wait(f'Boolean({code})')
            execute(f'({code}).click()')

        def open_row(number):
            click(number, selector='.number-link')
            wait(f"document.querySelector('.inquiry-detail-dialog .inquiry-number')?.textContent === {json.dumps(number)}")

        try:
            wait("Boolean(document.querySelector('.quotation-panel')) && document.documentElement.scrollWidth <= window.innerWidth")
            wait("Array.from(document.fonts).some(font => font.family.includes('Kulon Remix Icon') && font.status === 'loaded')")
            if zoom != 1.0:
                component.module.view.set_zoom(zoom)
                wait(f"Math.abs(innerWidth - {root.winfo_width()} / {zoom}) < 3")
            steps(wait, execute, click, open_row)
        finally:
            component.close()
            parent.destroy()

    def dialog_layout(wait, selector='.inquiry-detail-dialog'):
        wait(f"""(() => {{
            const dialog = document.querySelector({json.dumps(selector)});
            if (!dialog?.getClientRects().length) return false;
            const body = dialog.querySelector('.el-dialog__body');
            const header = dialog.querySelector('.el-dialog__header');
            const footer = dialog.querySelector('.el-dialog__footer');
            const rect = element => element.getBoundingClientRect();
            if (!body || !header || !footer || !body.clientHeight) return false;
            const previous = body.scrollTop;
            const fixed = [rect(header).top, rect(footer).bottom];
            body.scrollTop = body.scrollHeight;
            const valid = rect(dialog).width <= innerWidth * .94 + 1
                && rect(dialog).height <= innerHeight * .92 + 1
                && rect(header).top >= 0 && rect(footer).bottom <= innerHeight
                && fixed[0] === rect(header).top && fixed[1] === rect(footer).bottom
                && body.scrollWidth <= body.clientWidth + 1;
            body.scrollTop = previous;
            return valid;
        }})()""")

    def draft_steps(wait, execute, click, _open_row):
        wait("!document.querySelector('#tab-channels')")
        click('新建询价')
        wait("Array.from(document.querySelectorAll('.el-dialog__title')).some(node => node.textContent === '报价询价申请')")
        dialog_layout(wait, '.inquiry-editor-dialog')
        wait("""document.querySelector('.inquiry-editor .inquiry-products-empty')?.innerText.includes('暂无产品')
            && Array.from(document.querySelectorAll('.inquiry-editor .inquiry-product-table th')).some(th => th.textContent === '产品图片')
            && !document.querySelector('.inquiry-editor input[type=file], .inquiry-editor img, .inquiry-editor tfoot')""")
        click('添加产品')
        wait("document.querySelector('.inquiry-editor .product-image-cell')?.innerText.trim() === ''")
        click('移除', selector='button[aria-label="移除第 1 项产品"]')
        wait("""getComputedStyle(document.querySelector('.inquiry-editor-dialog .el-dialog__footer .el-button--primary'))
            .backgroundColor === 'rgb(17, 110, 103)'""")
        execute("""document.querySelector('.inquiry-editor [aria-label="客户名称"]').closest('.el-select__wrapper').click()""")
        option = """Array.from(document.querySelectorAll('.el-select-dropdown__item')).find(item =>
            item.getClientRects().length && item.textContent.includes('Native WebView Draft'))"""
        wait(f'Boolean({option})')
        wait("document.querySelectorAll('.el-select-dropdown__item').length >= 50")
        execute("""(() => {
            const option = [...document.querySelectorAll('.el-select-dropdown__item')]
                .find(item => item.textContent.includes('Native WebView Draft'));
            const wrap = option.closest('.el-scrollbar__wrap');
            wrap.scrollTop = wrap.scrollHeight;
            wrap.dispatchEvent(new Event('scroll'));
        })()""")
        wait("""[...document.querySelectorAll('.el-select-dropdown__item')]
            .some(item => item.getClientRects().length && item.textContent.includes('Pagination Customer 050'))""")
        execute(f'({option}).click()')
        wait("""document.querySelector('.inquiry-editor input[type=tel]')?.value === '+65 9123 4567'
            && Array.from(document.querySelectorAll('.inquiry-editor input')).some(field => field.value === 'P1 Shipping Contact')""")
        click('查找产品型号')
        wait("Boolean(document.querySelector('input[aria-label=\"搜索关键字\"]')?.getClientRects().length)")
        execute("""(() => {
            const input = document.querySelector('input[aria-label="搜索关键字"]');
            input.value = 'P1-TEST-MODEL';
            input.dispatchEvent(new Event('input', {bubbles: true}));
        })()""")
        click('搜索')
        click('P1-TEST-MODEL')
        wait("Boolean(document.querySelector('.inquiry-editor .product-row-photos'))")
        execute("document.querySelector('.inquiry-editor .product-row-photos').scrollIntoView({block:'center'})")
        wait("document.querySelector('.inquiry-editor .product-row-photos img')?.naturalWidth > 0")
        wait("document.querySelectorAll('.inquiry-editor img').length === 1 && Boolean(document.querySelector('.inquiry-editor .product-image-cell img'))")
        click('保存草稿')
        wait("document.querySelector('.inquiry-detail-dialog .inquiry-field-value')?.textContent === 'Native WebView Draft'")
        first_draft = rpc(sales, 'inquiry.list', customer='Native WebView Draft')['items'][0]
        draft_detail = rpc(sales, 'inquiry.get', id=first_draft['id'])
        assert not draft_detail['files']
        assert draft_detail['requirement']['recipient'] == 'P1 Shipping Contact'
        assert draft_detail['requirement']['phone'] == '+65 9123 4567'
        assert draft_detail['product_images'][0]['model'] == 'p1-test-model'
        attachment = rpc(sales, 'attachment.get', id=first_draft['id'], file_id=draft_detail['product_images'][0]['id'])
        assert b64decode(attachment['content']).startswith(b'\x89PNG\r\n\x1a\n')
        wait("!document.querySelector('.inquiry-detail-dialog .product-operation')")
        click('编辑草稿')
        wait("document.querySelector('.inquiry-editor-dialog .el-dialog__title')?.textContent === '编辑询价申请'")
        dialog_layout(wait, '.inquiry-editor-dialog')
        wait("document.querySelector('.inquiry-editor input[aria-label=\"型号\"]')?.value === 'P1-TEST-MODEL'")
        execute("document.querySelector('.inquiry-editor .product-image-cell').scrollIntoView({block: 'center'})")
        wait("document.querySelector('.inquiry-editor .product-image-cell img')?.naturalWidth > 0")
        execute("""(() => {
            const notes = document.querySelector('.inquiry-editor textarea');
            notes.value = '草稿编辑回归';
            notes.dispatchEvent(new Event('input', {bubbles: true}));
        })()""")
        click('取消', selector='.inquiry-editor-dialog .el-dialog__footer button')
        click('继续编辑', selector='.el-message-box button')
        click('保存草稿')
        wait("document.querySelector('.inquiry-detail-dialog .el-dialog__body')?.innerText.includes('草稿编辑回归')")
        saved = rpc(sales, 'inquiry.get', id=first_draft['id'])
        assert not saved['files']
        assert saved['product_images'] == draft_detail['product_images']

    def buyer_steps(wait, execute, click, open_row):
        wait("Boolean(document.querySelector('#tab-channels'))")
        wait("""(() => {
            const headers = document.querySelector('.quotation-table thead')?.innerText || '';
            return headers.includes('箱数 / 总重量') && headers.includes('业务员 / 提交时间')
                && headers.includes('处理状态') && !headers.includes('有效客户运费');
        })()""")
        open_row(first['number'])
        execute("""document.execCommand = command => {
            if (command === 'copy') window.__qqInquiry = document.activeElement.value;
            return false;
        }""")
        click('复制询价')
        wait("""window.__qqInquiry?.includes('运输方式：空运') && window.__qqInquiry.includes('询价编号：LQ-')
            && !window.__qqInquiry.includes('客户收件人') && !window.__qqInquiry.includes('联系电话')""")
        execute("document.querySelector('[aria-label=\"QQ 询价文案\"]').closest('.el-dialog').querySelector('.el-dialog__headerbtn').click()")
        click('开始询价', selector='.inquiry-detail-dialog .el-drawer__footer button')
        wait("document.querySelector('.buyer-offer') && !document.querySelector('.comparison')")
        wait("document.querySelector('.buyer-offer .el-select__wrapper')?.innerText.trim() === '空运'")
        execute("""(() => {
            const form = document.querySelector('.buyer-offer');
            for (const [input, value] of [[form.querySelector('[aria-label="物流公司"]'), 'Native Carrier'],
                [form.querySelector('[aria-label="询到的总价"]'), '1000'],
                [form.querySelector('[placeholder="如 5–7 个工作日"]'), '5–7 天']]) {
                input.value = value;
                input.dispatchEvent(new Event('input', {bubbles:true}));
            }
            form.querySelector('.el-select__wrapper').click();
        })()""")
        wait("""(() => {
            const options = [...document.querySelectorAll('.el-select-dropdown__item')]
                .filter(item => item.getClientRects().length).map(item => item.innerText.trim());
            return ['海运DDP', '空运DDP', '快递（DHL）', '快递（FedEx）', '快递（TNT）', '快递（UPS）']
                .every(method => options.includes(method));
        })()""")
        click('快递（TNT）', selector='.el-select-dropdown__item')
        wait("document.querySelector('.el-drawer__footer [role=status]')?.textContent.includes('当前填写的是「快递（TNT）」')")
        execute("document.querySelector('.buyer-offer .el-select__wrapper').click()")
        click('空运DDP', selector='.el-select-dropdown__item')
        click('保存询价结果')
        wait("document.querySelector('.buyer-feedback-preview')?.innerText.includes('1050.00 CNY')")
        click('关闭', selector='.inquiry-detail-dialog .el-drawer__footer button')
        open_row(first['number'])
        wait("""document.querySelector('.buyer-feedback-preview')?.innerText.includes('5–7 天')
            && document.querySelector('.buyer-offer [aria-label="询到的总价"]')?.value === '1000.00'
            && document.querySelector('.buyer-offer [aria-label="物流公司"]')?.value === 'Native Carrier'""")
        wait("document.querySelector('.feedback-message-preview p')?.innerText.includes('对客运费：1050.00 CNY')")
        execute("window.__previewText = document.querySelector('.feedback-message-preview p').textContent")
        click('确认并反馈业务员')
        wait("document.querySelector('.inquiry-detail-dialog .inquiry-dialog-meta')?.innerText.includes('已反馈报价')")
        wait("""[...document.querySelectorAll('.inquiry-outcomes p')].some(item => item.textContent === window.__previewText)
            && document.querySelector('#tab-history')?.classList.contains('is-active')""")
        click('关闭', selector='.inquiry-detail-dialog .el-drawer__footer button')
        open_row(first['number'])
        wait("document.querySelector('.inquiry-detail-dialog .inquiry-outcomes')?.innerText.includes('1050.00 CNY')")
        wait("""(() => {
            const summary = document.querySelector('.inquiry-outcomes .detail-pairs')?.innerText || '';
            return summary.includes('Native Carrier') && !summary.includes('报价有效至') && !summary.includes('对客服务说明');
        })()""")
        wait("""[...document.querySelectorAll('.inquiry-detail-dialog .inquiry-group summary')]
            .some(item => item.textContent === '报价版本与客户确认')""")

        wait("""(() => {
            const progress = [...document.querySelectorAll('.inquiry-detail-dialog summary')]
                .find(item => item.textContent === '询价进展')?.parentElement?.textContent || '';
            const steps = ['业务员已提交询价', '采购已开始询价', '已登记物流报价', '已选定运输方案', '已确认运输方案'];
            return steps.every((text, i) => progress.includes(text) && (!i || progress.indexOf(text) > progress.indexOf(steps[i - 1])))
                && progress.includes('1000.00 CNY') && !progress.includes('创建草稿');
        })()""")

    def sales_steps(wait, execute, click, open_row):
        wait("""(() => {
            const headers = document.querySelector('.quotation-table thead')?.innerText || '';
            return headers.includes('有效客户运费') && headers.includes('询价进度')
                && !headers.includes('箱数 / 总重量') && !headers.includes('业务员 / 提交时间');
        })()""")
        open_row(second['number'])
        wait("document.querySelector('.inquiry-outcomes')?.innerText.includes('1071.00 CNY') && !document.querySelector('.comparison')")
        wait("!document.querySelector('.inquiry-detail-dialog .inquiry-product-table img')")
        click('native-product.png', selector='.inquiry-detail-dialog .inquiry-product-table tfoot button')
        wait("document.querySelector('img.quotation-image')?.naturalWidth === 8")
        execute("document.querySelector('.inquiry-preview-dialog .el-dialog__headerbtn').click()")
        wait("!document.querySelector('img.quotation-image')?.getClientRects().length")
        click('确认客户已接受')
        wait("document.querySelector('.inquiry-outcomes')?.innerText.includes('发货放行校验通过')")

    def empty_steps(wait, _execute, click, _open_row):
        wait("document.querySelector('.quotation-empty')?.innerText.includes('新建询价后')")
        wait("Boolean(document.querySelector('.quotation-empty button')) && !document.querySelector('#tab-channels')")
        click('新建询价', selector='.quotation-empty button')
        dialog_layout(wait, '.inquiry-editor-dialog')
        click('取消', selector='.inquiry-editor-dialog .el-dialog__footer button')
        wait("!document.querySelector('.inquiry-editor-dialog')?.getClientRects().length")
        click('历史询价', selector='[role=tab]')
        wait("document.querySelector('.quotation-empty')?.innerText.includes('会显示在这里')")

    def layout_steps(wait, execute, click, open_row):
        wait("document.querySelectorAll('.quotation-table .el-table__body tr').length === 30")
        for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
            root.geometry(f'{width}x{height}+0+0')
            wait(f"Math.abs(innerWidth - {width}) <= 2 && Math.abs(innerHeight - {height}) <= 2")
            wait("""(() => {
                const workspace = document.querySelector('.workspace');
                const panel = document.querySelector('.quotation-panel');
                const table = document.querySelector('.quotation-table');
                const footer = document.querySelector('.review-pagination');
                const rect = element => element.getBoundingClientRect();
                const cards = Array.from(document.querySelectorAll('.quotation-stat'));
                const icons = Array.from(document.querySelectorAll('.quotation-workbench .logistics-icon'));
                const dates = Array.from(document.querySelectorAll('.date-control'));
                const scroll = table.querySelector('.el-table__body-wrapper .el-scrollbar__wrap');
                return cards.length === 4 && cards.every(card => rect(card).height === 80)
                    && new Set(cards.map(card => getComputedStyle(card).borderInlineStartColor)).size === 4
                    && dates.every(date => rect(date).width >= 140 && rect(date).height >= 32)
                    && icons.every(icon => !['none', 'normal'].includes(getComputedStyle(icon, '::before').content))
                    && document.documentElement.scrollWidth <= innerWidth && workspace.scrollHeight <= workspace.clientHeight + 1
                    && rect(table).height > 180 && scroll.scrollHeight > scroll.clientHeight
                    && Math.abs(rect(footer).bottom - rect(panel).bottom) < 3
                    && rect(footer).bottom <= innerHeight;
            })()""")
            first_page = rpc(buyer, 'inquiry.list', history=False)
            open_row(first_page['items'][0]['number'])
            wait("""(() => {
                const drawer = document.querySelector('.inquiry-detail-dialog.el-drawer');
                return drawer && Math.abs(drawer.getBoundingClientRect().right - innerWidth) < 2
                    && drawer.querySelector('.el-drawer__footer').getBoundingClientRect().bottom <= innerHeight + 1
                    && !!drawer.querySelector('.inquiry-packaging')?.getClientRects().length;
            })()""")
            click('关闭', selector='.inquiry-detail-dialog .el-drawer__footer button')
            print(f'PASS quotation layout {width}×{height}', flush=True)

        click('2', selector='.review-pagination .el-pager li')
        wait("document.querySelector('.review-pagination .el-pager .is-active')?.textContent.trim() === '2'")
        execute("""(() => {
            const input = document.querySelector('.quotation-filters input[aria-label="询价编号"]');
            input.value = 'NO-SUCH-INQUIRY';
            input.dispatchEvent(new Event('input', {bubbles: true}));
            const region = document.querySelector('.quotation-table-region');
            const observer = new MutationObserver(() => {
                if (region.getAttribute('aria-busy') === 'true' && region.querySelector('.quotation-loading')) {
                    region.dataset.loadingSeen = 'true';
                    observer.disconnect();
                }
            });
            observer.observe(region, { attributes: true, childList: true, subtree: true });
        })()""")
        click('查询')
        wait("document.querySelector('.quotation-empty')?.innerText.includes('请调整筛选条件')")
        wait("document.querySelector('.quotation-table-region')?.dataset.loadingSeen === 'true'")
        wait("!document.querySelector('.quotation-empty button') && !document.querySelector('.quotation-new')")
        click('重置')
        wait("document.querySelectorAll('.quotation-table .el-table__body tr').length === 30")
        execute("""(() => {
            const dates = document.querySelectorAll('.date-control input');
            for (const [index, date] of ['2026-12-02', '2026-12-01'].entries()) {
                dates[index].value = date;
                dates[index].dispatchEvent(new Event('input', {bubbles: true}));
            }
        })()""")
        click('查询')
        wait("document.querySelector('.quotation-error')?.innerText.includes('提交日期范围无效') && !document.querySelector('.quotation-empty')")
        click('重置')
        wait("document.querySelectorAll('.quotation-table .el-table__body tr').length === 30")
        click('历史询价', selector='[role=tab]')
        wait("""document.querySelector('#tab-history')?.classList.contains('is-active')
            && Boolean(document.querySelector('.quotation-table .number-link'))
            && !document.querySelector('.quotation-table .quotation-amount')""")
        click('物流渠道', selector='[role=tab]')
        wait("document.querySelector('.quotation-channels')?.innerText.includes('新增物流渠道')")
        click('询价任务', selector='[role=tab]')
        wait("document.querySelectorAll('.quotation-table .el-table__body tr').length === 30")
        print('PASS quotation search, reset, pagination, tabs, permissions, and empty/error states', flush=True)

    try:
        root.geometry('640x480')
        run(sales, draft_steps)
        assert rpc(sales, 'inquiry.list', customer='Native WebView Draft')['items'][0]['status'] == 'draft'
        first = rpc(sales, 'inquiry.create', requirement=CARGO)
        first = rpc(sales, 'product_image.add', id=first['id'], revision=first['revision'], file=image('native-product.png', 'red'))
        first = rpc(sales, 'inquiry.submit', id=first['id'], revision=first['revision'])
        root.geometry('1100x700')
        run(buyer, buyer_steps)
        assert rpc(sales, 'inquiry.get', id=first['id'])['customer_price'] == '1050.00'
        first = rpc(buyer, 'inquiry.get', id=first['id'])
        second, _ = round_two(integration, first, buyer, source, 'native', '1020', fee_scope='物流公司报价总价（含附加费用）')
        root.geometry('800x650')
        run(sales, sales_steps)
        assert integration.release('native')['allowed']
        root.geometry('1280x720+0+0')
        run(observer, empty_steps, zoom=1.25)
        for index in range(32):
            rpc(sales, 'inquiry.create', requirement={**CARGO, 'customer': f'布局核对客户 {index + 1}'}, submit=True)
        run(buyer, layout_steps)
        print('PASS Windows native WebView: draft, buyer queue, offline result entry, reopen and feedback, preview and customer acceptance', flush=True)
    finally:
        root.destroy()


def check_references(admin, sales, observer):
    import fitz
    from PIL import Image

    document = admin.call('products.list', {'limit': 1})
    saved = admin.call('products.save', {'revision': document['revision'],
                                         'products': [{'name': 'P1-TEST-MODEL', 'brand': 'meanwell'}]})
    with fitz.open() as pdf, BytesIO() as source:
        Image.new('RGB', (120, 90), 'blue').save(source, format='PNG')
        pdf.new_page().insert_image(fitz.Rect(80, 95, 400, 335), stream=source.getvalue())
        content = pdf.tobytes()
    upload = admin.call('products.upload.begin', {'revision': saved['revision'], 'name': 'P1-TEST-MODEL',
                                                  'kind': 'pdf', 'size': len(content)})
    admin.call('products.upload.chunk', {'upload_id': upload['upload_id'], 'offset': 0,
                                         'data': b64encode(content).decode('ascii')})
    admin.call('products.upload.finish', {'upload_id': upload['upload_id'], 'sha256': sha256(content).hexdigest()})
    assert rpc(sales, 'product.lookup', query='P1-TEST') == [
        {'label': 'P1-TEST-MODEL', 'model': 'P1-TEST-MODEL', 'brand': 'meanwell', 'has_pdf': True}]
    picture = rpc(sales, 'product.pdf_image', model='P1-TEST-MODEL')
    assert picture['source'] == 'embedded'
    with Image.open(BytesIO(b64decode(picture['content']))) as preview:
        assert preview.getpixel((20, 20)) == (0, 0, 255) and max(preview.size) == 640
    # Exercise the existing directory permission and projection under the real RPC.
    # Only the upstream network call is replaced by an isolated response.
    with patch('utils.fumamx_client.FumamxClient.list_customers', return_value=([CUSTOMER_FIXTURE], 'ok')):
        assert rpc(sales, 'customer.lookup', query='fixture') == [
            {'id': 'p1-directory-fixture', 'label': 'Native WebView Draft', 'address': 'Fixture Address',
             'destination': '新加坡', 'recipient': 'P1 Shipping Contact', 'phone': '+65 9123 4567'}]
        assert rpc(observer, 'customer.lookup', query='fixture') == []
    hidden = dict(PAGED_CUSTOMERS[-1], customer_key_id='other-region', region='其他区域')
    with patch('utils.fumamx_client.FumamxClient.list_customers', return_value=([*PAGED_CUSTOMERS, hidden], 'ok')):
        first = rpc(sales, 'customer.lookup', query='', offset=0)
        second = rpc(sales, 'customer.lookup', query='', offset=first['next_offset'])
        last = rpc(sales, 'customer.lookup', query='', offset=second['next_offset'])
        assert [len(page['items']) for page in (first, second, last)] == [50, 50, 8]
        assert last['next_offset'] is None
        assert [row['id'] for page in (first, second, last) for row in page['items']] == [
            row['customer_key_id'] for row in PAGED_CUSTOMERS]
        search = rpc(sales, 'customer.lookup', query='PAGING-107', offset=0)
        assert [row['id'] for row in search['items']] == ['customer-107']
        assert search['next_offset'] is None


def check_qq_quotes(sales, buyer, source):
    open_transport = rpc(sales, 'inquiry.create', requirement=dict(CARGO, transport=''), submit=True)
    assert open_transport['requirement']['transport'] == ''
    open_transport = rpc(buyer, 'inquiry.start', id=open_transport['id'], revision=open_transport['revision'])
    raw = f"{open_transport['number']}\n240 元，偏远费另算，5 天，DHL"
    open_transport = add_quote(buyer, open_transport, source, '240', transport='DHL', source_reply=raw, cost_pending=True)
    quote = open_transport['quotes'][0]
    assert quote['source_reply'] == raw and quote['comparison_issue'] == '费用待确认'
    refused(buyer, 'invalid', 'quote.select', id=open_transport['id'], revision=open_transport['revision'], quote_id=quote['id'])
    assert 'quotes' not in rpc(sales, 'inquiry.get', id=open_transport['id'])
    open_transport = add_quote(buyer, open_transport, source, '280', transport='DHL')
    assert next(row for row in open_transport['quotes'] if row['cost'] == '280.00')['comparison_issue'] == ''

    quick = add_quote(buyer, open_transport, {'id': ''}, '120', transport='快递（UPS）', transit='下周三送达')
    entry = next(row for row in quick['quotes'] if row['cost'] == '120.00')
    assert entry['channel_id'] == '' and entry['transit'] == '下周三送达' and not entry['comparison_issue']

    restricted = rpc(sales, 'inquiry.create', requirement=dict(CARGO, transport='快递（DHL）'), submit=True)
    restricted = rpc(buyer, 'inquiry.start', id=restricted['id'], revision=restricted['revision'])
    restricted = add_quote(buyer, restricted, source, '200', transport='空运DDP')
    quote = restricted['quotes'][0]
    assert quote['comparison_issue'] == '运输方式不符'
    refused(buyer, 'invalid', 'quote.select', id=restricted['id'], revision=restricted['revision'], quote_id=quote['id'])
    restricted = add_quote(buyer, restricted, source, '280', transport='DHL')
    assert next(row for row in restricted['quotes'] if row['cost'] == '280.00')['comparison_issue'] == ''
    print('PASS QQ quote source, optional transport, comparison eligibility and buyer-only visibility')


@patch.dict(os.environ, {'KULON_FEISHU_APP_ID': ''})
def run(root, native, department_access):
    from controlled.server_config import configure_environment
    assert SOURCE == Path(__file__).resolve().parents[1]
    configure_environment(root)
    os.environ['WEBVIEW2_USER_DATA_FOLDER'] = str(root / 'webview')
    from controlled.authority import Authority
    from controlled.client import Client
    from controlled.service_http import make_service_server
    from core import auth
    from modules.logistics.repository import MIGRATIONS, LogisticsRepository
    from modules.logistics.dispatch import DispatchIntegration
    from modules.procurement.repository import BusinessRepository
    from secrets import token_urlsafe

    authority = Authority(department_access=department_access)
    password = token_urlsafe(18)
    assert auth.ensure_default_admins() and auth.initialize_admin_password(password)[0]
    for name, permissions in {
        'p1sales': ['tab.logistics', 'tab.search', 'tab.quote'], 'p1observer': ['tab.logistics', 'tab.quote'],
        'p1buyer': ['tab.logistics', 'logistics.quotation.buy'],
        'p1buyer2': ['tab.logistics', 'logistics.quotation.buy'],
        'p1dual': ['tab.logistics', 'logistics.quotation.buy', 'logistics.quotation.submit'],
        'p1reviewer': ['tab.logistics', 'logistics.quotation.review'],
    }.items():
        assert auth.add_user(name, name, 'salesperson', password, permissions, '东南亚' if name == 'p1sales' else '')[0]

    procurement = BusinessRepository(authority.data)
    assert procurement.schema_version() >= 1
    with procurement.connect() as db:
        procurement_schema = db.execute("SELECT sql FROM sqlite_master WHERE name LIKE 'procurement_%' ORDER BY name").fetchall()
    with make_service_server(authority, port=0) as server:
        pump = Thread(target=server.serve_forever, daemon=True)
        pump.start()

        def client(account):
            session = Client(f'http://127.0.0.1:{server.server_port}')
            session.login(account, password)
            return session

        try:
            admin = client('Admin')
            document = admin.call('catalog.read')
            for row in document['document']['modules']:
                if row['id'] in ('logistics.quotation', 'products.search'):
                    row['status'] = 'enabled'
            admin.call('catalog.save', document)
            if department_access:
                access = admin.call('departments.read')
                for key, members, grants in (
                        ('p1-sales', ('p1sales', 'p1observer'), ['tab.quote', 'tab.search']),
                        ('p1-buyers', ('p1buyer', 'p1buyer2'), ['logistics.quotation.buy']),
                        ('p1-dual', ('p1dual',), ['logistics.quotation.buy', 'logistics.quotation.submit']),
                        ('p1-review', ('p1reviewer',), ['logistics.quotation.review'])):
                    access['document']['departments'].append({
                        'id': key, 'name': key, 'enabled': True, 'permissions': ['tab.logistics', *grants]})
                    access['document']['assignments'].update({user: key for user in members})
                admin.call('departments.save', {'document': access['document'], 'revision': access['revision']})
            sales, buyer, observer, second_buyer, reviewer = map(client,
                ('p1sales', 'p1buyer', 'p1observer', 'p1buyer2', 'p1reviewer'))
            assert rpc(sales, 'capabilities')['sales']
            from modules.logistics.feedback import employee_recipient
            from modules.logistics.domain import owner_identity
            owner_id = owner_identity(auth.get_user('p1sales'))
            assert employee_recipient(owner_id) is None
            assert admin.call('auth.update_user_profile', {'args': ['p1sales'], 'kwargs': {'feishu_account': 'Sales@Example.com'}})[0]
            assert employee_recipient(owner_id) == 'sales@example.com'
            assert admin.call('auth.get_user', {'args': ['p1sales'], 'kwargs': {}})['feishu_account'] == 'sales@example.com'
            assert 'feishu_account' not in sales.call('auth.get_user', {'args': ['p1sales'], 'kwargs': {}})
            assert not admin.call('auth.update_user_profile', {'args': ['p1observer'], 'kwargs': {'feishu_account': 'Sales@Example.com'}})[0]
            assert admin.call('auth.update_user_profile', {'args': ['p1sales'], 'kwargs': {'feishu_account': ''}})[0]
            assert employee_recipient(owner_id) == ''
            assert rpc(buyer, 'capabilities')['buy']
            assert rpc(reviewer, 'capabilities')['internal'] and not rpc(reviewer, 'capabilities')['buy']
            refused(reviewer, 'forbidden', 'channel.save', channel={}, enabled=True)
            refused(sales, 'forbidden', 'dispatch.receive', demand_id='not-a-public-operation')
            check_references(admin, sales, observer)
            source = channel(buyer, 'P1 Preferred Carrier')
            alternative = channel(buyer, 'P1 Other Carrier')
            first = first_round(sales, buyer, observer, admin, source, alternative)
            dual = client('p1dual')
            assert rpc(dual, 'capabilities')['dual_workspace']
            own = rpc(dual, 'inquiry.create', workspace='own', requirement=CARGO, submit=True)
            assert 'quotes' not in rpc(dual, 'inquiry.get', workspace='own', id=own['id'])
            assert rpc(dual, 'inquiry.list', workspace='own')['total'] == 1
            assert own['id'] not in [row['id'] for row in rpc(dual, 'inquiry.list')['items']]
            refused(dual, 'forbidden', 'inquiry.get', workspace='own', id=first['id'])
            refused(dual, 'forbidden', 'inquiry.start', id=own['id'], revision=own['revision'])
            refused(buyer, 'forbidden', 'inquiry.create', workspace='own', requirement=CARGO)
            date = datetime.fromisoformat(first['submitted_at']).astimezone(timezone(timedelta(hours=8))).date().isoformat()
            scopes = [dict(accounts=['p1sales'], start_date=date, end_date=date)]
            refused(dual, 'forbidden', 'inquiry.team_list', scopes=scopes)
            assert rpc(admin, 'inquiry.team_list', scopes=[]) == {'items': [], 'total': 0}
            progress = rpc(admin, 'inquiry.team_list', scopes=scopes)
            assert any(row['number'] == first['number'] for row in progress['items'])
            assert all(set(row) == {'number', 'owner', 'submitted_at', 'status', 'customer_price', 'currency'} and
                       row['owner'] == 'p1sales' for row in progress['items'])
            notice = rpc(buyer, 'inquiry.get', id=first['id'])['notification']
            assert notice['status'] == 'failed' and '1050.00 CNY' in notice['text']
            notice_args = dict(id=first['id'], revision=first['revision'], version_id=first['versions'][0]['id'])
            refused(sales, 'forbidden', 'quote.notify', **notice_args)
            with patch('modules.logistics.feedback.send', return_value='test-message-id') as sender:
                for _ in range(2):
                    assert rpc(buyer, 'quote.notify', **notice_args)['notification']['status'] == 'sent'
                sender.assert_called_once()
            observer_list = rpc(observer, 'inquiry.list')
            assert observer_list['total'] == 0 and not any(observer_list['stats'].values())
            assert rpc(reviewer, 'inquiry.get', id=first['id'])['quotes'][0]['cost'] == '1000.00'

            repository = LogisticsRepository(authority.data)
            assert repository.migrate() == LogisticsRepository(authority.data).migrate() == max(MIGRATIONS)
            integration = DispatchIntegration(repository)
            second_round(integration, first, sales, buyer, admin, source)
            concurrent_selection(sales, buyer, second_buyer, source, alternative)
            revised = rpc(buyer, 'inquiry.start', id=first['id'], revision=first['revision'])
            revised = select_and_publish(buyer, add_quote(buyer, revised, source, '1300'))
            assert revised['versions'][0]['effective'] == '1365.00'
            pinned, _ = round_two(integration, first, buyer, source, 'old-basis', '1020')
            assert pinned['versions'][0]['original'] == '1050.00' and pinned['versions'][0]['pending'] == '1071.00'
            if native:
                with patch('utils.fumamx_client.FumamxClient.list_customers', return_value=(PAGED_CUSTOMERS, 'ok')):
                    native_workbench(sales, buyer, observer, source, integration)
            check_qq_quotes(sales, buyer, source)
            if not department_access:
                assert auth.delete_user('p1sales')[0]
                assert auth.add_user('p1sales', 'Recreated account', 'salesperson', password, ['tab.logistics'])[0]
                replacement = client('p1sales')
                refused(replacement, 'forbidden', 'inquiry.get', id=first['id'])
                assert rpc(replacement, 'inquiry.list')['total'] == 0
            with repository.connect() as db:
                assert [row[0] for row in db.execute('SELECT version FROM logistics_schema_migrations ORDER BY version')] == sorted(MIGRATIONS)
                assert db.execute('PRAGMA foreign_key_check').fetchall() == []
                assert db.execute("SELECT sql FROM sqlite_master WHERE name LIKE 'procurement_%' ORDER BY name").fetchall() == procurement_schema
            print('PASS migrations repeat without data loss or procurement schema changes', flush=True)
        finally:
            server.shutdown()
            pump.join()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--webview', action='store_true')
    parser.add_argument('--department-access', action='store_true')
    args = parser.parse_args()
    directory = TemporaryDirectory(prefix='kulon-logistics-p1-')
    try:
        run(Path(directory.name), args.webview, args.department_access)
    finally:
        logging.shutdown()
        deadline = time.monotonic() + 8
        while True:
            try:
                directory.cleanup()
                break
            except PermissionError:
                # WebView2 can hold its metrics file briefly after the host closes.
                if not args.webview or time.monotonic() >= deadline:
                    raise
                time.sleep(.25)

