"""Run order release and tracking scenarios against the loopback service and a temporary business DB."""
import logging
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from check_logistics_p0 import SOURCE, wait_for_view
from check_logistics_p1 import image


def seed(repository):
    from modules.logistics.repository import pack
    repository.schema_version()
    repository.migrate()
    with repository.connect(write=True) as db:
        db.execute("INSERT INTO procurement_suppliers(id,name,tax_id,address,contact,phone,created_at,updated_at,updated_by,created_by,version) VALUES ('s','供货方','','','','','','','','buyer',1)")
        for index, number in enumerate(('A', 'B', 'C', 'D', 'E'), 1):
            lines = [dict(id=str(n), model='M'+str(n), quantity=2) for n in (1, 2)]
            source = dict(orderNo=number, customer='客户', lines=lines)
            db.execute('INSERT INTO procurement_sales_sources VALUES (?,?,?)', (number, pack(source), '2026-11-30'))
            db.execute("""INSERT INTO procurement_purchase_orders
                (id,sales_no,supplier_id,supplier,supplier_address,supplier_contact,supplier_phone,buyer_code,
                purchase_date,daily_sequence,currency,created_by,created_at) VALUES (?,?,'s','供货方','','','','b',
                '2026-11-30',?,'CNY','buyer','2026-11-30')""", (number, number, index))
            db.execute("""INSERT INTO procurement_payments(purchase_no,amount_minor,paid_at,method,voucher,created_by,created_at)
                VALUES (?,100,'2026-11-30','现金','凭证','buyer','2026-11-30')""", (number,))
            for line in lines:
                key = line['id']
                db.execute("""INSERT INTO procurement_purchase_lines
                    (purchase_no,demand_line,position,quantity,unit_price_minor,urgent,included_tax,arrival_date,note)
                    VALUES (?,?,?,2,1,0,0,'','')""", (number, key, int(key)))
                db.execute('INSERT INTO procurement_purchase_line_sources VALUES (?,?,?,?,2)', (number,key,number,key))
                if number in ('A','B','E') and (number != 'B' or key == '1'):
                    db.execute("""INSERT INTO procurement_receipts VALUES (?,?,?,'2026-11-30','杭州仓','经办人',
                               2,2,'buyer','2026-11-30')""", (number+key,number,key))
                if number == 'D':
                    db.execute("""INSERT INTO procurement_direct_shipments VALUES (?,?,?,'2026-11-30',?,2,'buyer','2026-11-30')""",
                               (number+key,number,key,'direct-'+key))
        inquiry, quote, version = 'a'*32,'b'*32,'c'*32
        cargo=pack(dict(customer='客户',destination='Germany',items=lines))
        db.execute("""INSERT INTO logistics_inquiries(id,number,round,owner,owner_id,status,requirement,revision,created_at)
                   VALUES (?,'LQ-test',1,'seller','owner','feedback',?,1,'2026-12-01')""",(inquiry,cargo))
        db.execute("INSERT INTO logistics_quotations VALUES (?,?,NULL,'{}','{}','buyer','2026-12-01')",(quote,inquiry))
        db.execute("UPDATE logistics_inquiries SET selected_quote=? WHERE id=?",(quote,inquiry))
        db.execute("INSERT INTO logistics_quote_versions VALUES (?,?,1,?,?, ?, 'buyer',?)",
                   (version,inquiry,quote,pack(dict(provider='货代',valid_until='')),pack(dict(cost='850.00',currency='CNY')), '2026-11-29T16:01:00+00:00'))
    return version


def check_legacy_methods(directory):
    from modules.logistics.repository import LogisticsRepository, MIGRATIONS
    from modules.logistics.shipments import delivery_statistics, detail, handover, order_list, plan
    from modules.logistics.dispatch import Conflict

    directory.mkdir()
    repo = LogisticsRepository(directory)
    with patch.dict(MIGRATIONS):
        del MIGRATIONS[7]
        del MIGRATIONS[6]
        del MIGRATIONS[5]
        seed(repo)
    old = {'A': 'forwarder', 'B': 'customer_pickup', 'C': 'warehouse', 'D': 'supplier'}
    with repo.connect(write=True) as db:
        for number, method in old.items():
            db.execute("""INSERT INTO logistics_shipments
                (order_no,method,origin,location,carrier,stage,revision,actor,planned_at)
                VALUES (?,?,?,?,?,?,1,'buyer','2026-12-01')""",
                (number, method, 'supplier' if method=='supplier' else 'warehouse', '交接点', '承运人',
                 'planned' if number=='D' else 'handed'))
        db.execute("INSERT INTO logistics_waybills VALUES ('legacy-bill','C','C-1','customer_signed',2)")
    migrated = LogisticsRepository(directory)
    migrated.migrate()
    with migrated.connect(write=True) as db:
        mapped = {r['order_no']: r['method'] for r in order_list(db, False, {})['items']}
        assert mapped == {'A':'company_arranged','B':'customer_pickup','C':'pending','D':'pending','E':None}
        assert all(detail(db, key, False)['shipment']['legacy_method']==value for key, value in old.items())
        assert detail(db, 'C', True)['bills'][0]['status']=='customer_signed'
        assert delivery_statistics(db)=={'counts':{'company_arranged':{'运输中':1},'customer_pickup':{'已提货':1}},'pending':2}
        try:
            handover(db,'D',{'order':'D','revision':1,'contact':'','numbers':['D-1']},'buyer')
        except Conflict as exc:
            assert '发货方式' in str(exc)
        else:
            raise AssertionError('Historical pending shipment was released')
        plan(db,'D',dict(order='D',revision=1,method='company_arranged',origin='supplier',
                         location='供应商处',carrier='承运方',version_id=None),'buyer')
        assert delivery_statistics(db)['pending']==1
        assert detail(db,'D',False)['shipment']['legacy_method']=='supplier'
    print('PASS legacy method migration, original records, pending counts and confirmation')


def check_shipping_form(client):
    import tkinter as tk
    from ui.logistics_component import LogisticsComponent
    root = tk.Tk()
    root.geometry('1100x740+20000+0')
    component = LogisticsComponent(None, 'shipment', client)
    try:
        frame = tk.Frame(root)
        frame.pack(fill='both', expand=True)
        component.setup(frame)
        component.on_show()
        target = "Array.from(document.querySelectorAll('button.order')).find(b=>b.querySelector('strong')?.textContent==='B')"
        wait_for_view(root, component, '!!('+target+') && !('+target+').disabled')
        wait_for_view(root, component, "!document.querySelector('[role=tablist]') && !document.body.innerText.includes('交付登记与入库') && !document.body.innerText.includes('仓库入库数量')")
        component.module.view.eval_js(target+'.click()')
        wait_for_view(root, component, "document.querySelector('.detail-title h2')?.textContent==='B' && document.querySelector('.dispatch-form')?.innerText.includes('预计到货时间') && !document.querySelector('.form-actions button:first-child').disabled")
        for label, check in [('客户自提', "s.includes('提货人或提货单位') && s.includes('提货时的货物照片') && s.includes('0 元') && !s.includes('发起二次比价') && !s.includes('预计到货时间') && !s.includes('运单号')"),
                             ('我方安排运输', "s.includes('承运方') && s.includes('发货时的货物照片') && s.includes('发起二次比价') && !!document.querySelector('input[placeholder=填写本单运单号]') && s.includes('备货地点类型')")]:
            component.module.view.eval_js("document.querySelector('.dispatch-form .el-select__wrapper').click()")
            item = f"Array.from(document.querySelectorAll('.el-select-dropdown__item')).find(el=>el.offsetWidth && el.textContent.trim()==='{label}')"
            wait_for_view(root, component, "Array.from(document.querySelectorAll('.el-select-dropdown__item')).filter(el=>el.offsetWidth).length===2 && !!"+item)
            component.module.view.eval_js(item+'.click()')
            wait_for_view(root, component, f"(()=>{{const s=document.querySelector('.dispatch-form').innerText;return {check}}})()")
        # Reserve the space occupied by the desktop sidebar and top navigation.
        for width,height,columns in [(1280,720,2),(1366,768,4),(1440,900,4),(1920,1080,4)]:
            root.geometry(f'{width-232}x{height-118}+20000+0')
            wait_for_view(root, component, f"""(() => {{
                const box = selector => document.querySelector(selector).getBoundingClientRect()
                const fields = document.querySelector('.dispatch-form .fields')
                const footer = box('.form-actions'), left = box('.dispatch aside'), right = box('.dispatch main')
                const scroll = document.querySelector('.form-scroll')
                scroll.scrollTop=scroll.scrollHeight
                return Math.abs(window.innerWidth-{width-232}) < 32 && Math.abs(window.innerHeight-{height-118}) < 32 &&
                    getComputedStyle(fields).gridTemplateColumns.split(' ').length === {columns} &&
                    Math.abs(left.height-right.height)<2 && left.right<=right.left &&
                    document.documentElement.scrollWidth<=window.innerWidth && document.documentElement.scrollHeight<=window.innerHeight+1 &&
                    footer.bottom<=window.innerHeight && footer.top>=box('.form-scroll').bottom-1 &&
                    document.elementFromPoint(footer.right-40,footer.top+footer.height/2)?.closest('.form-actions')!==null
            }})()""")
        view=component.module.view
        wait_for_view(root,component,"[...document.querySelectorAll('.summary-card strong')].map(x=>x.textContent).join(',')==='33,0,0,4'")
        view.eval_js("document.querySelector('.queue-filters button').click()")
        wait_for_view(root,component,"document.querySelectorAll('button.order').length===30")
        view.eval_js("document.querySelector('aside nav button:last-child').click()")
        wait_for_view(root,component,"document.querySelectorAll('button.order').length===3")
        view.eval_js("document.querySelector('aside nav button:first-child').click()")
        wait_for_view(root,component, '!!('+target+') && !('+target+').disabled')
        view.eval_js(target+'.click()')
        wait_for_view(root,component,"document.querySelector('.detail-title h2')?.textContent==='B'")
        view.eval_js("""(() => {
            const png=atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aX1sAAAAASUVORK5CYII=')
            const file = new File([Uint8Array.from(png,c=>c.charCodeAt(0))], 'remove-me.png', {type:'image/png'})
            const transfer = new DataTransfer(); transfer.items.add(file)
            const input = document.querySelector('input[type=file]')
            input.files=transfer.files; input.dispatchEvent(new Event('change',{bubbles:true}))
        })()""")
        wait_for_view(root,component,"!!document.querySelector('.file-preview img')")
        view.eval_js("document.querySelector('.file-preview').click()")
        wait_for_view(root,component,"!!document.querySelector('.el-dialog img[src^=\"data:image/\"]')")
        view.eval_js("document.querySelector('.el-dialog__headerbtn').click()")
        view.eval_js("document.querySelector('.file-row .remove').click()")
        wait_for_view(root,component,"!document.querySelector('.file-row')")
        view.eval_js("document.querySelector('.form-actions button:first-child').click()")
        wait_for_view(root,component,"document.querySelector('[role=status]')?.textContent.includes('发货安排已保存') && document.querySelector('.form-actions button:last-child').disabled")
        wait_for_view(root,component,"document.querySelector('.ready-state')?.textContent.includes('待确认整单齐货')")
        view.eval_js("document.querySelector('.queue-filters button:nth-child(4)').click()")
        wait_for_view(root,component,"document.querySelectorAll('button.order').length===4")
        completed = target.replace("==='B'", "==='A'")
        component.module.view.eval_js(completed+'.click()')
        wait_for_view(root, component, "document.querySelector('.record-fields')?.innerText.includes('承运方') && !document.querySelector('.dispatch-form input')")
        view.eval_js("document.querySelector('.queue-filters button:first-child').click()")
        wait_for_view(root,component, '!!('+target+') && !('+target+').disabled')
        view.eval_js(target+'.click()')
        wait_for_view(root,component,"document.querySelector('.detail-title h2')?.textContent==='B'")
        button="label=>[...document.querySelectorAll('.dispatch-form button')].find(b=>b.textContent.trim()===label)"
        wait_for_view(root,component,"document.querySelector('.shipping')?.getAttribute('aria-busy')==='false'")
        view.eval_js(f"({button})('发起二次比价').click()")
        destination="Array.from(document.querySelectorAll('.el-form-item')).find(el=>el.querySelector('label')?.textContent.includes('目的国家或地区'))?.querySelector('input')"
        wait_for_view(root,component,'!!'+destination)
        wait_for_view(root,component,f"(()=>{{const el={destination};el.value='Germany';el.dispatchEvent(new Event('input',{{bubbles:true}}));return true}})()")
        wait_for_view(root,component,f"({destination})?.value==='Germany'")
        view.eval_js(f"({button})('提交到物流比价管理').click()")
        wait_for_view(root,component,"document.querySelector('.freight-line')?.innerText.includes('请在物流比价管理处理') && document.querySelector('.form-actions button:last-child').disabled")
        view.eval_js("document.querySelector('.queue-filters button:last-child').click()")
        wait_for_view(root,component, '!!('+target+') && !('+target+').disabled')
        view.eval_js(target+'.click()')
        wait_for_view(root,component,"document.querySelector('.cargo-confirmation input[type=checkbox]') && document.querySelector('.cargo-confirmation button').disabled")
        view.eval_js("document.querySelector('.cargo-confirmation input[type=checkbox]').click()")
        wait_for_view(root,component,"!document.querySelector('.cargo-confirmation button').disabled")
        view.eval_js(f"({button})('确认整单齐货').click()")
        wait_for_view(root,component,"document.querySelector('.ready-state')?.textContent.includes('整单货物已齐') && document.querySelector('.cargo-confirmation')?.textContent.includes('已通知业务员')")
        print('PASS native dispatch form, two freight paths, second-round submission and four viewport sizes')
    finally:
        component.close()
        root.destroy()


def check_tracking_view(client):
    import time
    import tkinter as tk
    from ui.logistics_component import LogisticsComponent
    root = tk.Tk()
    root.geometry('1100x700')
    component = LogisticsComponent(None, 'tracking', client)
    try:
        frame = tk.Frame(root)
        frame.pack(fill='both', expand=True)
        component.setup(frame)
        component.on_show()
        target = "Array.from(document.querySelectorAll('button.order')).find(b=>b.querySelector('strong')?.textContent==='E')"
        wait_for_view(root, component, '!!' + target)
        component.module.view.eval_js(target + '.click()')
        wait_for_view(root, component, "document.querySelector('article h3')?.textContent.includes('E1')")
        with patch('modules.logistics.desktop.webbrowser.open',return_value=True) as opened:
            for site, expected in [
                ('17TRACK','https://t.17track.net/zh-cn#nums=E1'),
                ('DHL','https://www.dhl.com/cn-zh/home/tracking.html?tracking-id=E1'),
                ('FedEx','https://www.fedex.com/fedextrack/?trknbr=E1'),
                ('UPS','https://www.ups.com/track?loc=zh_CN&tracknum=E1'),
            ]:
                component.module.view.eval_js(f"(()=>{{const el=document.querySelector('.site-picker select');el.value='{site}';el.dispatchEvent(new Event('change',{{bubbles:true}}))}})()")
                wait_for_view(root,component,f"document.querySelector('.tracking-lookup')?.innerText.includes('{site}') && !document.querySelector('.tracking-lookup').disabled")
                component.module.view.eval_js("document.querySelector('.tracking-lookup').click()")
                end=time.monotonic()+10
                while not opened.called and time.monotonic()<end:
                    root.update()
                    time.sleep(.02)
                opened.assert_called_once_with(expected,new=2)
                opened.reset_mock()
            wait_for_view(root,component,"!document.querySelector('.tracking-lookup').disabled")
        component.module.view.eval_js("""
            document.querySelector('.manual-update').open=true
            const form=document.querySelector('article form'), select=form.querySelector('select')
            select.value='transfer'; select.dispatchEvent(new Event('change',{bubbles:true}))
            const note=form.querySelector('input'); note.value='抵达中转仓'
            note.dispatchEvent(new Event('input',{bubbles:true})); form.requestSubmit()
        """)
        wait_for_view(root, component, "document.querySelector('article li')?.textContent.includes('抵达中转仓')")
        print('PASS native desktop waybill selection and transit warehouse update')
    finally:
        component.close()
        root.destroy()


def check_delivery_pages(admin, buyer):
    import tkinter as tk
    from ui.logistics_component import LogisticsComponent
    from ui.procurement_component import ProcurementComponent

    for component in (ProcurementComponent(None, 'supplier-lists', admin),
                      LogisticsComponent(None, 'receiving', buyer),
                      LogisticsComponent(None, 'documents', buyer),
                      LogisticsComponent(None, 'statistics', buyer)):
        root = tk.Tk()
        root.geometry('1100x740+20000+0')
        try:
            frame = tk.Frame(root)
            frame.pack(fill='both', expand=True)
            component.setup(frame)
            component.on_show()
            if component.page == 'supplier-lists':
                target = "Array.from(document.querySelectorAll('.workflow-row-actions button')).find(b=>b.innerText.trim()==='查看')"
                wait_for_view(root, component, '!!' + target)
                component.module.view.eval_js(target + '.click()')
                wait_for_view(root, component,
                              "document.querySelector('[aria-label=货物交付登记]')?.innerText.includes('2026-11-30')")
            elif component.page == 'documents':
                wait_for_view(root, component, "!!document.querySelector('.archive .order[aria-pressed=true]') && !!document.querySelector('.dossier .entry')")
            elif component.page == 'receiving':
                target = "Array.from(document.querySelectorAll('tbody button')).find(b=>b.innerText==='B')"
                wait_for_view(root, component, '!!' + target)
                component.module.view.eval_js(target + '.click()')
                wait_for_view(root, component, "document.querySelector('.receiving')?.innerText.includes('已通知')")
            else:
                wait_for_view(root, component, "document.querySelector('.statistics tbody')?.rows.length===2")
        finally:
            component.close()
            root.destroy()
    print('PASS desktop purchase readiness, receipt notification and two delivery methods')


def run(root, native):
    from controlled.server_config import configure_environment
    configure_environment(root)
    from controlled.authority import Authority
    from controlled.client import Client, RemoteError
    from controlled.service_http import make_service_server
    from core import auth
    from modules.logistics.repository import LogisticsRepository
    from modules.logistics.validation import feedback_deadline

    authority=Authority()
    password=token_urlsafe(18)
    assert auth.ensure_default_admins() and auth.initialize_admin_password(password)[0]
    assert auth.add_user('buyer','采购物流','salesperson',password,['tab.logistics','logistics.quotation.buy'])[0]
    assert auth.add_user('seller','业务员','salesperson',password,['tab.logistics'])[0]
    check_legacy_methods(root / 'legacy-methods')
    repo=LogisticsRepository(authority.data)
    version=seed(repo)
    assert feedback_deadline('2026-11-29T16:01:00+00:00')=='2026-12-04'
    assert feedback_deadline('2026-12-04T15:59:59+00:00')=='2026-12-04'
    assert feedback_deadline('2026-12-05T03:00:00+00:00')=='2026-12-04'
    with patch('modules.logistics.shipments.local_today',return_value='2026-12-04'), make_service_server(authority,port=0) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            def login(name):
                client=Client(f'http://127.0.0.1:{server.server_port}')
                client.login(name,password)
                return client
            admin=login('Admin')
            catalog=admin.call('catalog.read')
            for row in catalog['document']['modules']:
                if row['id'] in ('logistics.quotation','logistics.shipment','logistics.receiving','logistics.tracking','logistics.documents','logistics.statistics'):
                    row['status']='enabled'
            admin.call('catalog.save',catalog)
            buyer, seller=login('buyer'),login('seller')

            def rpc(action, **data):
                return buyer.call('logistics.'+action,dict(page=action.split('.')[0],**data))

            def rejected(code, fn, *args, **kwargs):
                try:
                    fn(*args,**kwargs)
                except RemoteError as error:
                    assert error.code==code, (code,error.code,str(error))
                else:
                    raise AssertionError('Expected rejection: '+str(args))

            def plan(number,method,origin,price=None):
                return rpc('shipment.plan',order=number,method=method,origin=origin,location='供应商处' if origin=='supplier'
                           else '杭州仓',carrier='' if method=='customer_pickup' else '货代',version_id=price,revision=0,expected_at='2026-12-08 09:30',cargo_note='整箱')

            def confirm(number, origin='warehouse', location='杭州仓', items=None):
                detail = rpc('shipment.detail', order=number)
                if items is None:
                    items = [{k: line[k] for k in ('id', 'model', 'quantity')}
                             for line in detail['lines']]
                return rpc('shipment.confirm_cargo', order=number, origin=origin, location=location, items=items,
                           revision=detail['shipment']['revision'] if detail['shipment'] else 0)

            def ship(number, bills, **extra):
                return rpc('shipment.handover',order=number,revision=extra.pop('revision',1),numbers=bills,contact='提货人',photos=[image('cargo.png','blue')],**extra)

            def event(number,bill,status):
                return rpc('tracking.update',order=number,bill=bill['id'],revision=bill['revision'],
                           status=status,note='跟进说明',recipient='收件人' if status.endswith('_signed') else '')

            def status(number):
                return rpc('tracking.list',query=number)['items'][0]['status']

            rejected('forbidden',seller.call,'logistics.shipment.list',{'page':'shipment'})
            rejected('forbidden',buyer.call,'logistics.shipment.plan',{'page':'tracking'})
            assert rpc('receiving.list')['editable']
            rejected('forbidden',buyer.call,'logistics.receiving.list',{'page':'shipment'})
            rejected('forbidden',buyer.call,'logistics.shipment.list',{'page':'receiving'})
            rejected('invalid', plan, 'B', 'warehouse', 'warehouse')
            plan('B','company_arranged','warehouse')
            from modules.procurement.workflow import PurchaseWorkflow, WorkflowConflict
            try:
                PurchaseWorkflow(repo,None).execute('ship','legacy-B',dict(orderNo='B',lineId='1',quantity=1,date='2026-12-04',reference='B'), 'buyer')
            except WorkflowConflict:
                pass
            else:
                raise AssertionError('Legacy entry must respect the logistics handover')
            rejected('conflict',ship,'B',['B1'])
            arrange = dict(revision=0,method='company_arranged',origin='warehouse',location='杭州仓',
                           carrier='承运方',version_id=version,cargo_note='2 箱',expected_at='2026-12-08 15:30')
            hand = dict(contact='',numbers=['A1'],photos=[],documents=[image('waybill.png','green')])
            rejected('conflict',rpc,'shipment.dispatch',order='A',plan=arrange,handover=hand)
            rejected('conflict',confirm,'A',items=[])
            rejected('forbidden',seller.call,'logistics.shipment.confirm_cargo',
                     {'page':'shipment','order':'A','origin':'warehouse','location':'杭州仓','items':[]})
            with patch('modules.procurement.arrival_notices.send_to_salesperson', side_effect=ValueError('测试通知失败')) as send:
                ready = confirm('A')['cargo_confirmation']
                assert ready['status']=='failed' and ready['confirmed_by']=='buyer'
                assert send.call_count==1
            with patch('modules.procurement.arrival_notices.send_to_salesperson', return_value='mock-ready') as send:
                assert rpc('shipment.notify_cargo',order='A')['cargo_confirmation']['status']=='sent'
                assert confirm('A')['cargo_confirmation']['id']==ready['id']
                assert send.call_count==1
            assert rpc('shipment.list',query='A')['items'][0]['status']=='待发货'
            rejected('conflict',rpc,'shipment.dispatch',order='A',
                     plan={**arrange,'location':'另一备货点'},handover=hand)
            rejected('invalid',rpc,'shipment.dispatch',order='A',plan=arrange,handover=hand)
            assert rpc('shipment.detail',order='A')['shipment'] is None
            hand['photos'] = [image('cargo.png','blue')]
            for invalid_numbers in ([], ['A1','A2'], ['A1，A2']):
                rejected('invalid',rpc,'shipment.dispatch',order='A',plan=arrange,
                         handover={**hand,'numbers':invalid_numbers})
                assert rpc('shipment.detail',order='A')['shipment'] is None
            a=rpc('shipment.dispatch',order='A',plan=arrange,handover=hand)
            assert a['shipment']['expected_at']=='2026-12-08 15:30' and a['shipment']['cargo_note']=='2 箱'
            assert [item['kind'] for item in a['files']]==['photo','document']
            assert rpc('shipment.file',order='A',id=a['files'][1]['id'])['content']==hand['documents'][0]['content']
            rejected('invalid',rpc,'shipment.file',order='B',id=a['files'][0]['id'])
            rejected('conflict',ship,'A',['A1','A2'])
            assert [row['order_no'] for row in rpc('tracking.list',query='A1')['items']]==['A']
            assert status('A')=='运输中'
            first,=a['bills']
            result=event('A',first,'transfer')
            assert status('A')=='运输中'
            result=event('A',result['bills'][0],'customer_signed')
            assert status('A')=='已完成'
            event('A',result['bills'][0],'exception')
            assert status('A')=='运输异常'
            rejected('conflict',event,'A',first,'transit')

            abandoned=rpc('shipment.requote',order='C',plan=arrange,
                          cargo=dict(destination='Germany',boxes=1,weight='2',volume='0.1'))
            pickup_settings=dict(order='C',method='customer_pickup',origin='supplier',location='供应商处',
                                 carrier='',version_id=None,revision=abandoned['shipment']['revision'],cargo_note='整箱')
            cleared=rpc('shipment.plan',**pickup_settings)
            assert cleared['freight_inquiry'] is None and cleared['freight_cost']=='0'
            rejected('invalid',rpc,'shipment.requote',order='C',plan=pickup_settings,
                     cargo=dict(destination='Germany',boxes=1,weight='2',volume='0.1'))
            rejected('conflict',ship,'C',[],revision=2,supplier_confirmed=True)
            with patch('modules.procurement.arrival_notices.send_to_salesperson') as send:
                assert confirm('C','supplier','供应商处')['cargo_confirmation']['status']=='not_required'
                send.assert_not_called()
            rejected('invalid',rpc,'shipment.handover',order='C',revision=2,numbers=[],contact='提货人',
                     supplier_proof=image('proof.png','green'),documents=[image('document.png','blue')])
            rejected('invalid',ship,'C',['C1'],revision=2,supplier_confirmed=True)
            c=ship('C',[],revision=2)
            assert c['freight_cost']=='0' and c['linked_quote'] is None
            assert c['shipment']['stage']=='handed' and not c['bills'] and not c['shipment']['expected_at']
            assert c['shipment']['cargo_note']=='整箱' and c['files'][0]['kind']=='photo'
            assert rpc('shipment.file',order='C',id=c['files'][0]['id'])['filename']=='cargo.png'
            assert rpc('tracking.list',query='C')['items']==[]
            archive = rpc('documents.list', query='A1', method='company_arranged')['items']
            assert [(row['order_no'], row['file_count']) for row in archive] == [('A', 2)]
            assert rpc('documents.detail', order='A')['bills'][0]['number'] == 'A1'
            assert rpc('documents.detail', order='C')['bills'] == []
            assert rpc('documents.file', order='A', id=a['files'][1]['id'])['content'] == hand['documents'][0]['content']
            rejected('invalid', rpc, 'documents.file', order='C', id=a['files'][1]['id'])
            rejected('invalid', rpc, 'documents.detail', order='D')
            rejected('forbidden', seller.call, 'logistics.documents.list', {'page':'documents'})
            from check_logistics_p1 import rpc as quote_rpc, add_quote, channel, select_and_publish
            request = dict(order='D',plan={**arrange,'origin':'supplier','location':'供应商'},
                           cargo=dict(destination='Germany',boxes=2,weight='16',volume='0.3'))
            task = rpc('shipment.requote',**request)
            same = rpc('shipment.requote',**request)
            assert task['freight_inquiry']==same['freight_inquiry'] and task['quotes']==[]
            rejected('conflict',ship,'D',['D1'])
            rejected('conflict',rpc,'shipment.dispatch',order='D',plan={**request['plan'],'revision':1},
                     handover={**hand,'numbers':['D1']})
            tasks=quote_rpc(buyer,'inquiry.list',number=task['freight_inquiry']['number'])
            row,=tasks['items']
            assert row['round']==2
            row=quote_rpc(buyer,'inquiry.start',id=row['id'],revision=row['revision'])
            row=add_quote(buyer,row,channel(buyer,'本单承运商'),'800')
            row=select_and_publish(buyer,row)
            assert row['status']=='completed' and not row.get('notification') and row['orders']==['D'] and row['versions'][0]['baseline_cost']=='850.00'
            d0=rpc('shipment.detail',order='D')
            price,=d0['quotes']
            assert price['cost']=='800.00' and price['provider']=='本单承运商'
            confirm('D','supplier','供应商')
            settings={**request['plan'],'revision':1,'version_id':price['id']}
            rejected('invalid',rpc,'shipment.dispatch',order='D',plan=settings,
                     handover={**hand,'numbers':['direct-1','direct-2']})
            d=rpc('shipment.dispatch',order='D',plan=settings,handover={**hand,'numbers':['D1']})
            assert d['freight_cost']=='800.00' and d['shipment']['carrier']=='本单承运商'
            assert [bill['number'] for bill in d['bills']]==['D1']
            assert set(d['direct_numbers'])=={'direct-1','direct-2'}

            plan('E','company_arranged','warehouse',version)
            with patch('modules.procurement.arrival_notices.send_to_salesperson', return_value='mock-ready'):
                confirm('E')
            with patch('modules.logistics.shipments.local_today',return_value='2026-12-07'):
                rejected('conflict',ship,'E',['E1'])
                assert not rpc('shipment.detail',order='E')['quotes']
            assert ship('E',['E1'])['linked_quote']['number']=='LQ-test'
            stats = rpc('statistics.delivery')
            assert stats == {'counts': {'company_arranged': {'待齐货': 1, '运输异常': 1, '运输中': 2},
                                        'customer_pickup': {'已提货': 1}}, 'pending': 0}, stats
            rejected('forbidden', seller.call, 'logistics.statistics.delivery', {'page': 'statistics'})
            if native:
                from modules.logistics.repository import pack
                with repo.connect(write=True) as db:
                    for index in range(32):
                        no=f'PAGE-{index:02}'
                        db.execute('INSERT INTO procurement_sales_sources VALUES (?,?,?)',
                            (no,pack({'orderNo':no,'customer':'分页验证','lines':[]}), '2025-01-01'))
                with patch('modules.procurement.arrival_notices.send_to_salesperson', return_value='mock-ready'):
                    check_shipping_form(buyer)
                check_tracking_view(buyer)
            with repo.connect() as db:
                assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
                assert db.execute("SELECT SUM(quantity) FROM procurement_shipments WHERE sales_no='A'").fetchone()[0]==4
                assert db.execute("SELECT COUNT(*) FROM procurement_shipments WHERE sales_no IN ('B','D')").fetchone()[0]==0
                assert db.execute("SELECT SUM(quantity) FROM procurement_shipments WHERE sales_no='C'").fetchone()[0]==4
                assert db.execute("SELECT COUNT(*) FROM procurement_direct_shipments WHERE purchase_no='C'").fetchone()[0]==0
                assert db.execute("SELECT COUNT(*) FROM procurement_receipts WHERE purchase_no='C'").fetchone()[0]==0
                assert db.execute("SELECT COUNT(*) FROM logistics_quote_versions").fetchone()[0]==2
            from uuid import uuid4
            batch_input = dict(purchaseNo='B', lineId='2', date='2026-11-30', warehouse='杭州仓',
                               receiver='仓管', arrived=1, accepted=1, photo=image('receipt.png','green'))
            request = dict(request_id=str(uuid4()), input=batch_input)
            with patch('modules.procurement.arrival_notices.send_to_salesperson', side_effect=ValueError('模拟绑定缺失')) as send:
                rpc('receiving.receive', **request)
                rpc('receiving.receive', **request)
                assert send.call_count == 1
            receipt = next(r for r in rpc('receiving.detail', number='B')['receipts'] if r['notice_status'])
            assert receipt['notice_status'] == 'failed' and receipt['arrived'] == 1
            with patch('modules.procurement.arrival_notices.send_to_salesperson', return_value='mock-message') as send:
                for _ in range(2):
                    assert rpc('receiving.notify', batch=receipt['id'])['notice_status'] == 'sent'
                assert send.call_count == 1
            if native:
                check_delivery_pages(admin, buyer)
            print('PASS delivery statistics and retryable arrival notices')
            print('PASS two modes, order readiness, atomic handover, quotation cutoff, page permissions, signatures and reopening')
        finally:
            server.shutdown()
            thread.join()


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--webview',action='store_true')
    args=parser.parse_args()
    with TemporaryDirectory(prefix='kulon-shipments-') as directory:
        try:
            run(Path(directory),args.webview)
        finally:
            logging.shutdown()
