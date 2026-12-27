import base64
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import hashlib
import socket
import threading
import pytest
from PIL import Image, ImageChops, ImageOps
from modules.bulletin.bridge import BulletinBridge, save_new
from modules.bulletin import renderer as r


def avatar():
    image = Image.new('RGB', (400, 600), '#3891bb')
    from PIL import ImageDraw
    ImageDraw.Draw(image).rectangle((0, 0, 180, 600), fill='#b36636')
    data = BytesIO(); image.save(data, 'PNG')
    return base64.b64encode(data.getvalue()).decode()


def form(**changes):
    values = dict(name='张三',country='德国',customer='ABC Automation GmbH',amount='85,000.00',currency='USD',avatar=avatar())
    values.update(changes)
    return values


@pytest.mark.parametrize('value,expected', [('85000.00','$85,000.00'),('0.000000001','$0.000000001'),
    ('12345678901234567890.123456','$12,345,678,901,234,567,890.123456'),('12.3456789','$12.3456789')])
def test_exact_money_without_float_rounding(value, expected):
    assert r.validate(form(amount=value))['amount'] == expected


@pytest.mark.parametrize('value',['0','-1','NaN','Infinity','1e3','12,34','abc','0.0000000000001'])
def test_invalid_amount(value):
    with pytest.raises(ValueError): r.compose(form(amount=value))


def test_currencies_long_text_and_avatar_adjustment():
    assert r.compose(form(customer='International Automation and Industrial Control Technology Solutions Germany GmbH',
                          country='United Kingdom of Great Britain and Northern Ireland', amount='999,999,999,999,999.99'))
    assert r.compose(form(customer='国际自动化机械设备进出口贸易集团有限公司'*5))
    for code,symbol in r.CURRENCIES.items():
        assert r.validate(form(currency=code))['amount'] == symbol+'85,000.00'
    first = r.compose(form())
    second = r.compose(form(crop={'zoom':2,'x':1,'y':-1}))
    assert first != second
    for box in [(0,0,r.SIZE[0],700),(0,1230,r.SIZE[0],r.SIZE[1])]:
        assert Image.open(BytesIO(first)).crop(box).tobytes() == Image.open(BytesIO(second)).crop(box).tobytes()


@pytest.mark.parametrize('changes',[{'name':''},{'country':''},{'customer':''},{'avatar':''},{'avatar':'%%%'}])
def test_required_and_corrupt_images(changes):
    with pytest.raises(ValueError): r.compose(form(**changes))


def test_bad_files_and_template_failure(tmp_path,monkeypatch):
    with pytest.raises(ValueError): r.image_data('%%%')
    broken=tmp_path/'broken.png'; broken.write_bytes(b'broken')
    r.template.cache_clear()
    monkeypatch.setattr(r,'TEMPLATE',broken)
    try:
        with pytest.raises(ValueError, match='模板读取失败'): r.template()
    finally: r.template.cache_clear()


def test_bridge_offline_and_exact_preview_export(tmp_path,monkeypatch):
    def denied(*a,**k): raise AssertionError('network must not be used during render')
    monkeypatch.setattr(socket,'create_connection',denied)
    recorded_calls=[]
    def fake_call(op, body=None):
        recorded_calls.append((op, body))
        return {'record': {'id': 'rec-1', **(body or {}).get('form', {})}}
    client=SimpleNamespace(token='local-test',username='tester',call=fake_call)
    bridge=BulletinBridge(client,object())
    values=form()
    result=bridge.invoke({'action':'render','data':{'form':values,'revision':7}})
    assert result['ok'],result
    assert not recorded_calls
    png=base64.b64decode(result['result']['image'].split(',',1)[1])
    target=tmp_path/'poster.png'
    bridge.choose_path=lambda:str(target)
    saved=bridge.invoke({'action':'save','data':{'form':values,'revision':7}})
    assert saved['ok'] and saved['result']['server_saved'] is True
    assert target.read_bytes()==png
    assert Image.open(target).size == (1834,3430)
    assert len(recorded_calls)==1 and recorded_calls[0][0]=='bulletin.save_record'
    sent_form=recorded_calls[0][1]['form']
    assert 'avatar' not in sent_form and 'crop' not in sent_form
    assert sent_form=={'template':'order-share','name':'张三','country':'德国','customer':'ABC Automation GmbH','amount':'85,000.00','currency':'USD','share':''}
    assert not bridge.invoke({'action':'save','data':{'form':form(amount='2'),'revision':7}})['ok']
    bridge.choose_path=lambda:''
    assert bridge.invoke({'action':'save','data':{'form':values,'revision':7}})['result']['cancelled']
    assert len(recorded_calls)==1
    bridge.choose_path=lambda:str(tmp_path/'missing'/'test.png')
    assert not bridge.invoke({'action':'save','data':{'form':values,'revision':7}})['ok']
    # Local PNG save succeeds even if server reporting fails.
    client.call=lambda *a,**k: (_ for _ in ()).throw(OSError('offline'))
    target2=tmp_path/'poster2.png'
    bridge.choose_path=lambda:str(target2)
    offline_save=bridge.invoke({'action':'save','data':{'form':values,'revision':7}})
    assert offline_save['ok'] and offline_save['result']['server_saved'] is False
    assert target2.read_bytes()==png
    for action in ('ai_start','ai_job','ai_status'):
        assert not bridge.invoke({'action':action,'data':{}})['ok']
    client.token='changed'
    assert not bridge.invoke({'action':'render','data':{'form':values,'revision':8}})['ok']
    bridge.close()


def test_save_exclusive_and_cleanup(tmp_path,monkeypatch):
    target=tmp_path/'poster.png'
    save_new(target,b'first')
    with pytest.raises(ValueError): save_new(target,b'second')
    assert target.read_bytes()==b'first'
    monkeypatch.setattr('os.fsync',lambda *a: (_ for _ in ()).throw(OSError('disk full')))
    failed=tmp_path/'failed.png'
    with pytest.raises(OSError): save_new(failed,b'partial')
    assert not failed.exists()


def test_share_template_native_ratio_and_decorations_unchanged():
    config = r.template_config('order-share')
    base = r.template('order-share')
    assert base.size == (917, 1715)
    assert config['size'][0] * base.height == config['size'][1] * base.width
    empty = Image.open(BytesIO(r.compose({'template':'order-share'}, preview=True)))
    assert empty.size == (1834, 3430)
    assert ImageChops.difference(empty, base.resize(empty.size,Image.Resampling.LANCZOS)).getbbox() is None
    full = Image.open(BytesIO(r.compose(form(template='order-share',share='理解客户需求，持续专业跟进。\n\n及时反馈样品测试结果，建立长期合作。'))))
    mask = Image.new('L',full.size,255)
    from PIL import ImageDraw
    draw = ImageDraw.Draw(mask)
    for box in [config['avatar'], *config['boxes'].values()]:
        l,t,rr,b=box
        draw.rectangle((l*2-6,t*2-6,rr*2+6,b*2+6),fill=0)
    assert ImageChops.multiply(ImageChops.difference(full,empty).convert('L'),mask).getbbox() is None


def test_share_paragraphs_adaptive_size_and_no_overflow():
    from PIL import ImageDraw
    config=r.template_config('order-share')
    for text in ('需求沟通。\n\n持续跟进！', '专业沟通与交付，让客户建立信任。'*12,
                 'Listen to customer needs and provide reliable delivery. '*8):
        canvas=Image.new('RGB',config['native_size'],'white')
        r.draw_value(canvas,'share',text,config)
        bbox=ImageChops.difference(canvas,Image.new('RGB',canvas.size,'white')).getbbox()
        l,t,rr,b=config['boxes']['share']
        assert bbox and l<=bbox[0]<bbox[2]<=rr and t<=bbox[1]<bbox[3]<=b
    draw=ImageDraw.Draw(Image.new('RGB',(600,300)))
    lines=r.wrap(draw,'专业沟通，及时反馈，建立信任。',r.font(24),120,keep_punctuation=True)
    assert all(not line.startswith(('，','。')) for line in lines)
    with pytest.raises(ValueError,match='过长'):
        r.compose(form(template='order-share',share='长'*1200))
    with pytest.raises(ValueError,match='模板无效'):
        r.compose(form(template='other'))


def test_share_bridge_snapshot_filename_and_template_switch(tmp_path):
    bridge=BulletinBridge(SimpleNamespace(token='test',username='tester'),object())
    values=form(template='order-share',share='理解需求\n持续跟进')
    reply=bridge.invoke({'action':'render','data':{'form':values,'revision':1}})
    assert reply['ok'] and (reply['result']['width'],reply['result']['height'])==(1834,3430)
    expected=base64.b64decode(reply['result']['image'].split(',',1)[1])
    bridge.choose_path=lambda:str(tmp_path/'share.png')
    assert bridge.invoke({'action':'save','data':{'form':values,'revision':1}})['ok']
    assert (tmp_path/'share.png').read_bytes()==expected
    assert '张三' in bridge.filename and '签单分享版' in bridge.filename
    values['share']='新的分享'
    assert not bridge.invoke({'action':'save','data':{'form':values,'revision':1}})['ok']
    values['template']='classic'
    assert not bridge.invoke({'action':'render','data':{'form':values,'revision':2}})['ok']
    bridge.close()


def test_bulletin_server_save_and_query_endpoints(tmp_path, monkeypatch):
    import ast
    import http.client
    import json
    import config
    from core import auth
    from controlled.authority import Authority
    from controlled.service_http import make_service_server

    root = tmp_path / 'isolated'
    data_dir = root / 'data'
    files_dir = root / 'files'
    data_dir.mkdir(parents=True)
    files_dir.mkdir(parents=True)
    monkeypatch.setenv('KULONTOOL_CONTROLLED_ROLE', 'service')
    monkeypatch.setenv('KULONTOOL_DATA_DIR', str(data_dir))
    monkeypatch.setenv('KULONTOOL_BUSINESS_ROOT', str(files_dir))
    monkeypatch.setattr(config, 'DATA_DIR', str(data_dir))
    monkeypatch.setattr(config, 'get_business_files_root', lambda: str(files_dir))
    monkeypatch.setattr(auth, 'USERS_FILE', str(data_dir / 'users.json'))
    monkeypatch.setattr(auth, 'OPERATORS_FILE', str(data_dir / 'operators.json'))
    assert auth.ensure_default_admins()
    assert auth.initialize_admin_password('AdminPass123!')[0]
    assert auth.add_user('alice', 'Alice Zhang', 'salesperson', 'AlicePass123!', permissions=['tab.quote'])[0]
    assert auth.add_user('bob', 'Bob Li', 'salesperson', 'BobPass123!', permissions=['tab.quote'])[0]
    assert auth.add_user('noquote', 'No Quote', 'salesperson', 'NoQuote123!', permissions=['tab.settings'])[0]

    authority = Authority(local_documents=True, department_access=True)
    doc = authority.departments.read()
    sales_id = doc['document']['departments'][0]['id']
    doc['document']['departments'].append({'id': 'hr_dept', 'name': '无报价部', 'enabled': True, 'permissions': []})
    doc['document']['assignments'].update({'alice': sales_id, 'bob': sales_id, 'noquote': 'hr_dept'})
    authority.departments.save({'revision': doc['revision'], 'document': doc['document']}, auth.load_users())
    admin_token = authority.handle('login', {'username': 'admin', 'password': 'AdminPass123!'})['token']
    alice_token = authority.handle('login', {'username': 'alice', 'password': 'AlicePass123!'})['token']
    bob_token = authority.handle('login', {'username': 'bob', 'password': 'BobPass123!'})['token']
    noquote_token = authority.handle('login', {'username': 'noquote', 'password': 'NoQuote123!'})['token']

    with make_service_server(authority, port=0) as server:
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        thread.start()
        try:
            def post_rpc(op, body, token=''):
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
                try:
                    raw = json.dumps({'operation': op, 'body': body}).encode('utf-8')
                    headers = {'Content-Type': 'application/json', 'Content-Length': str(len(raw))}
                    if token:
                        headers['Authorization'] = f'Bearer {token}'
                    conn.request('POST', '/v1/call', body=raw, headers=headers)
                    resp = conn.getresponse()
                    return resp.status, json.loads(resp.read().decode('utf-8'))
                finally:
                    conn.close()

            def get_http(path, token=''):
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
                try:
                    headers = {'Authorization': f'Bearer {token}'} if token else {}
                    conn.request('GET', path, headers=headers)
                    resp = conn.getresponse()
                    return resp.status, json.loads(resp.read().decode('utf-8'))
                finally:
                    conn.close()

            # Missing quote permission cannot save or view.
            st, _ = post_rpc('bulletin.save_record', {'form': {'name': 'NQ', 'country': 'US', 'customer': 'ACME', 'amount': '100', 'currency': 'USD'}}, noquote_token)
            assert st == 403
            st, _ = get_http('/api/bulletins', noquote_token)
            assert st == 403

            # Reject avatar in form payload.
            st, _ = post_rpc('bulletin.save_record', {'form': {'name': 'Alice', 'country': 'DE', 'customer': 'GmbH', 'amount': '100', 'currency': 'USD', 'avatar': 'abc'}}, alice_token)
            assert st == 400

            # Save two records for alice (with idempotent retry on first) and one for bob.
            req1 = 'a' * 32
            st, res1 = post_rpc('bulletin.save_record', {'request_id': req1, 'form': {'template': 'order-share', 'name': 'Alice', 'country': '德国', 'customer': 'GmbH', 'amount': '85,000.00', 'currency': 'USD', 'share': '第一单'}}, alice_token)
            assert st == 200 and res1['ok']
            rec1 = res1['result']['record']
            assert rec1['username'] == 'alice' and rec1['amount'] == '85,000.00' and 'request_id' not in rec1

            st, res1_dup = post_rpc('bulletin.save_record', {'request_id': req1, 'form': {'template': 'order-share', 'name': 'Alice', 'country': '德国', 'customer': 'GmbH', 'amount': '85,000.00', 'currency': 'USD', 'share': '第一单'}}, alice_token)
            assert st == 200 and res1_dup['result']['record']['id'] == rec1['id']

            st, res1_conflict = post_rpc('bulletin.save_record', {'request_id': req1, 'form': {'template': 'order-share', 'name': 'Alice', 'country': '法国', 'customer': 'GmbH', 'amount': '85,000.00', 'currency': 'USD', 'share': '第一单'}}, alice_token)
            assert st == 409

            st, res2 = post_rpc('bulletin.save_record', {'form': {'name': 'Alice', 'country': '英国', 'customer': 'UK Ltd', 'amount': '12.3456789', 'currency': 'GBP', 'share': '第二单'}}, alice_token)
            assert st == 200 and res2['result']['record']['amount'] == '12.3456789'

            st, res3 = post_rpc('bulletin.save_record', {'form': {'name': 'Bob', 'country': '美国', 'customer': 'US Inc', 'amount': '5000', 'currency': 'EUR', 'share': ''}}, bob_token)
            assert st == 200

            # Persisted on disk as an array of objects.
            saved_disk = json.loads((data_dir / 'bulletin_records.json').read_text(encoding='utf-8'))
            assert isinstance(saved_disk['records'], list) and len(saved_disk['records']) == 3

            # Salesperson sees only own records; querying others fails with 403.
            st, alice_list = get_http('/api/bulletins', alice_token)
            assert st == 200 and alice_list['data']['total'] == 2
            assert all(item['username'] == 'alice' for item in alice_list['data']['items'])

            st, _ = post_rpc('bulletin.records', {'employee_ids': ['bob']}, alice_token)
            assert st == 403

            # Admin sees all records and can filter & paginate.
            st, admin_all = get_http('/api/bulletins', admin_token)
            assert st == 200 and admin_all['data']['total'] == 3 and len(admin_all['data']['items']) == 3

            st, admin_bob = post_rpc('bulletin.records', {'employee_ids': ['bob']}, admin_token)
            assert st == 200 and admin_bob['result']['total'] == 1 and admin_bob['result']['items'][0]['username'] == 'bob'

            st, admin_page = get_http('/api/bulletins?page=1&page_size=2', admin_token)
            assert st == 200 and len(admin_page['data']['items']) == 2 and admin_page['data']['total'] == 3
        finally:
            server.shutdown()
            thread.join(timeout=5)

    # Verify client bridge does not import server-only modules.
    bridge_ast = ast.parse((Path(__file__).resolve().parents[1] / 'modules' / 'bulletin' / 'bridge.py').read_text(encoding='utf-8'))
    imported = {
        node.module for node in ast.walk(bridge_ast) if isinstance(node, ast.ImportFrom) and node.module
    } | {
        alias.name for node in ast.walk(bridge_ast) if isinstance(node, ast.Import) for alias in node.names
    }
    assert not any(name.startswith('controlled') for name in imported)
