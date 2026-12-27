import base64
import copy
import hashlib
import os
from pathlib import Path
import unittest
from unittest.mock import patch

assert os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'service'
from controlled.authority import Authority, ServiceError
from controlled.client import Client
from controlled.products import CHUNK_SIZE
from utils import json_storage
from utils.server_products import ServerModelSearcher


class ProductTests(unittest.TestCase):
    def setUp(self):
        self.users = [dict(username='admin', role='admin', enabled=True, password_hash='synthetic', permissions=['*']),
                      dict(username='reader', role='salesperson', enabled=True, password_hash='synthetic', permissions=['tab.search']),
                      dict(username='packing', role='salesperson', enabled=True, password_hash='synthetic', permissions=['product.add_packing','tab.quote']),
                      dict(username='blocked', department_managed=True, role='salesperson', enabled=True, password_hash='synthetic', permissions=[])]
        auth = patch('core.auth.load_users', lambda: copy.deepcopy(self.users)); auth.start(); self.addCleanup(auth.stop)
        login = patch('core.auth.authenticate', lambda name, password: (next(u for u in self.users if u['username'] == name), 'ok')); login.start(); self.addCleanup(login.stop)
        self.authority = Authority()
        self.tokens = {user['username']: self.authority.handle('login', {'username': user['username'], 'password': 'synthetic'})['token'] for user in self.users}
        path = self.authority.data/'products_backen.json'
        current = json_storage.load_json_data(path, {'products': []})
        current['products'] = [{'name': 'TEST-100', 'packing': '1KG', 'bill_code': 'CODE100'}]
        self.assertTrue(json_storage.save_json_data(path, current))

    def call(self, op, body=None, user='admin'):
        return self.authority.handle('products.'+op, body or {}, self.tokens[user])

    def upload(self, name, raw, kind='pdf'):
        revision = self.call('list')['revision']
        upload_id = self.call('upload.begin', {'revision': revision, 'name': name, 'kind': kind, 'size': len(raw)})['upload_id']
        for offset in range(0,len(raw),CHUNK_SIZE):
            self.call('upload.chunk', {'upload_id': upload_id, 'offset': offset, 'data': base64.b64encode(raw[offset:offset+CHUNK_SIZE]).decode()})
        return self.call('upload.finish', {'upload_id': upload_id, 'sha256': hashlib.sha256(raw).hexdigest()})

    def test_permissions_cas_atomic_import_and_brand_collision(self):
        with self.assertRaises(ServiceError): self.authority.handle('products.list', {}, '')
        with self.assertRaises(ServiceError): self.call('list', user='blocked')
        with self.assertRaises(ServiceError): self.call('save', {'products': [{'name':'BAD'}]}, 'reader')
        revision = self.call('list')['revision']
        self.call('save', {'revision': revision, 'products':[{'name':'TEST-200','brand':'mornsun'}]})
        with self.assertRaises(ServiceError): self.call('save', {'revision':revision,'products':[{'name':'STALE'}]})
        revision = self.call('list')['revision']
        with self.assertRaises(ServiceError): self.call('save', {'revision':revision,'products':[{'name':'PARTIAL'}, {'name':'BAD', 'brand':'unknown'}]})
        self.assertNotIn('PARTIAL', [p['name'] for p in self.call('list')['products']])

    def test_chunked_upload_integrity_download_and_legacy_packing_edit(self):
        raw = b'%PDF-1.7\n' + b'x' * (CHUNK_SIZE + 31)
        asset = self.upload('TEST-100', raw)['asset']
        first = self.call('asset', {'name':'TEST-100','kind':'pdf'}, 'reader')
        second = self.call('asset', {'name':'TEST-100','kind':'pdf','offset':first['next_offset'],'sha256':asset['sha256']}, 'reader')
        self.assertEqual(base64.b64decode(first['data']) + base64.b64decode(second['data']),raw)
        self.assertTrue(second['eof'])
        legacy = self.authority.handle('read', {'collection':'products'}, self.tokens['packing'])
        reduced = {'products':[{'name':'TEST-100','packing':'2KG','bill_code':'CODE100'}]}
        self.authority.handle('write', {'collection':'products','revision':legacy['revision'],'document':reduced}, self.tokens['packing'])
        row = self.call('list')['products'][0]
        self.assertEqual(row['assets']['pdf'],asset)
        self.assertEqual(row['packing'],'2KG')
        self.assertEqual(row['bill_code'],'CODE100')
        # Existing quote/PI consumers still see their original field contract.
        from utils.data_handler import normalize_products_data
        normalized = normalize_products_data({'products':[row]}, lambda packing: packing)
        self.assertEqual(normalized['products'][0], {'name':'TEST-100','packing':'2KG','bill_code':'CODE100'})

    def test_invalid_files_offsets_and_stale_upload_do_not_replace_active_asset(self):
        old = self.upload('TEST-100',b'%PDF-1.7\noriginal')['asset']
        revision = self.call('list')['revision']
        upload_id = self.call('upload.begin', {'revision':revision,'name':'TEST-100','kind':'pdf','size':4})['upload_id']
        with self.assertRaises(ServiceError): self.call('upload.chunk', {'upload_id':upload_id,'offset':2,'data':'eHh4eA=='})
        self.call('upload.chunk', {'upload_id':upload_id,'offset':0,'data':'eHh4eA=='})
        with self.assertRaises(ServiceError): self.call('upload.finish', {'upload_id':upload_id,'sha256':hashlib.sha256(b'xxxx').hexdigest()})
        self.call('upload.abort', {'upload_id':upload_id})
        self.assertEqual(self.call('list')['products'][0]['assets']['pdf'],old)
        with self.assertRaises(ServiceError): self.call('asset', {'name':'TEST-100','kind':'pdf','sha256':'0'*64})
        with self.assertRaises(ServiceError): self.call('asset', {'name':'TEST-100','kind':'../outside'})

    def test_client_fetches_only_selected_verified_file_without_local_index(self):
        self.upload('TEST-100', b'%PDF-1.7\nviewer')
        calls=[]
        client = Client('http://127.0.0.1:8765', transport=lambda op,body,token: (calls.append(op),self.authority.handle(op,body,token))[1])
        client.login('reader','synthetic')
        with patch('utils.server_products.get_client', lambda:client), patch('requests.request', side_effect=AssertionError('No manufacturer network')):
            searcher=ServerModelSearcher('meanwell')
            self.assertEqual(searcher.get_catalog_models(),['TEST-100'])
            self.assertNotIn('products.asset',calls)
            path=Path(searcher.download_pdf('ignored','TEST-100'))
            self.assertEqual(path.read_bytes(),b'%PDF-1.7\nviewer')
            self.assertEqual(searcher.suggest_models('TEST'),['TEST-100'])
            searcher.close(); self.assertFalse(path.exists())
        self.assertFalse((self.authority.data/'model_index.json').exists())

    def test_disabled_assets_hidden_but_history_master_retained(self):
        self.upload('TEST-100',b'%PDF-1.7\noriginal')
        snapshot=self.call('list')
        self.call('save',{'revision':snapshot['revision'],'products':[{'name':'TEST-100','enabled':False}]})
        self.assertEqual(self.call('list',user='reader')['total'],0)
        with self.assertRaises(ServiceError):self.call('asset',{'name':'TEST-100','kind':'pdf'},'reader')
        legacy=self.authority.handle('read',{'collection':'products'},self.tokens['packing'])
        self.assertEqual(legacy['document']['products'][0]['bill_code'],'CODE100')


    def test_image_only_product_can_be_viewed_and_website_cannot_be_fetched(self):
        raw=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aX1cAAAAASUVORK5CYII=')
        self.upload('TEST-100',raw,'image')
        client=Client('http://127.0.0.1:8765',transport=lambda op,body,token:self.authority.handle(op,body,token))
        client.login('reader','synthetic')
        with patch('utils.server_products.get_client',lambda:client):
            searcher=ServerModelSearcher('meanwell')
            searcher.preview_kind='image'
            self.assertEqual(searcher.get_catalog_models(),['TEST-100'])
            path=Path(searcher.download_pdf('ignored','TEST-100'))
            self.assertEqual(path.suffix,'.png')
            self.assertEqual(path.read_bytes(),raw)
            searcher.close()

    def test_migration_dry_run_conflicts_and_repeat_are_safe(self):
        import tempfile
        from tools.migrate_server_products import build_plan,apply_plan
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); one=root/'one';two=root/'two';one.mkdir();two.mkdir()
            raw=b'%PDF-1.7\nproduct migration'
            (one/'MIGRATE-100.pdf').write_bytes(raw)
            (two/'MIGRATE-100.pdf').write_bytes(raw)
            plan=build_plan(roots=[('meanwell',str(one)),('meanwell',str(two))])
            self.assertEqual(len(plan['assets']),1)
            self.assertEqual(plan['errors'],[])
            self.assertEqual(self.call('list')['total'],1)  # dry run performs no writes
            client=Client('http://127.0.0.1:8765',transport=lambda op,body,token:self.authority.handle(op,body,token))
            client.login('admin','synthetic')
            with self.assertRaises(ValueError):
                apply_plan(client,{**plan,'pending_products':[{'name':'MISSING'}]})
            self.assertEqual(apply_plan(client,plan)['copied_assets'],1)
            again=apply_plan(client,plan)
            self.assertEqual(again['copied_assets'],0)
            self.assertEqual(again['skipped_identical_assets'],1)
            (two/'MIGRATE-100.pdf').write_bytes(b'%PDF-1.7\ndifferent')
            conflict=build_plan(roots=[('meanwell',str(one)),('meanwell',str(two))])
            self.assertEqual(len(conflict['errors']),1)
            with self.assertRaises(ValueError):apply_plan(client,conflict)
            self.assertEqual((one/'MIGRATE-100.pdf').read_bytes(),raw)

    def test_unrelated_pages_do_not_depend_on_product_master_refresh(self):
        from types import SimpleNamespace
        from ui.main_window import InvoiceApp
        calls=[]
        app=SimpleNamespace(_workbench_page_is_current=lambda idx:True,
            _workbench_module_reason=lambda idx:'', _wb_titles=['新客开发'],
            _wb_module_ids=['marketing.acquisition'], _wb_onshow=[lambda:calls.append('show')],
            reload_products_data=lambda:calls.append('products'))
        with patch.dict(os.environ, KULONTOOL_CONTROLLED_ROLE='client', KULONTOOL_CLIENT_EDITION='server'):
            self.assertTrue(InvoiceApp._run_workbench_onshow_if_current(app,0))
            self.assertEqual(calls,['show'])
            calls.clear();app._wb_module_ids=['documents.quote']
            self.assertTrue(InvoiceApp._run_workbench_onshow_if_current(app,0))
            self.assertEqual(calls,['products','show'])

    def test_corrupted_server_file_is_rejected_before_download(self):
        asset=self.upload('TEST-100',b'%PDF-1.7\noriginal')['asset']
        self.call('asset',{'name':'TEST-100','kind':'pdf'})
        target=self.authority.data/'product-assets'/asset['sha256']
        target.write_bytes(b'%PDF-1.7\nmodified')
        with self.assertRaises(ServiceError):self.call('asset',{'name':'TEST-100','kind':'pdf'})

    def test_server_preview_missing_message_does_not_request_local_download(self):
        from types import SimpleNamespace
        from ui.search_model_component import SearchModelComponent
        messages=[]
        app=SimpleNamespace(ctx=SimpleNamespace(model_searcher=SimpleNamespace(
            server_owned=True,get_local_path=lambda model:None)),
            _close_search_preview_document=lambda:None,
            _clear_search_preview=lambda message:messages.append(message))
        SearchModelComponent._load_pdf_preview(app,'NO-PDF')
        self.assertIn('服务器',messages[0])
        self.assertNotIn('本地',messages[0])

    def test_server_preview_never_writes_temporary_files_and_hides_missing_assets(self):
        self.upload('TEST-100',b'%PDF-1.7\npreview memory only')
        revision=self.call('list')['revision']
        self.call('save',{'revision':revision,'products':[{'name':'NO-ASSET','brand':'meanwell'}]})
        client=Client('http://127.0.0.1:8765',transport=lambda op,body,token:self.authority.handle(op,body,token))
        client.login('reader','synthetic')
        with patch('utils.server_products.get_client',lambda:client), \
             patch('tempfile.mkstemp',side_effect=PermissionError('No file writes allowed')), \
             patch('tempfile.TemporaryDirectory',side_effect=PermissionError('No directories allowed')):
            searcher=ServerModelSearcher('meanwell')
            self.assertEqual(searcher.get_catalog_models(),['TEST-100'])
            first=searcher.fetch_preview('TEST-100','pdf')
            self.assertEqual(first['data'],b'%PDF-1.7\npreview memory only')
            self.assertIs(searcher.fetch_preview('TEST-100','pdf'),first)
            self.assertIsNone(searcher.get_local_path('TEST-100'))
            searcher.close()

    def test_ui_opens_server_preview_from_memory_stream(self):
        from types import SimpleNamespace
        from ui.search_model_component import SearchModelComponent
        import ui.search_model_component as component
        content={'data':b'%PDF-1.7\nfixture','sha256':'a'*64,'mime':'application/pdf'}
        opened=object();calls=[]
        app=SimpleNamespace(ctx=SimpleNamespace(model_searcher=SimpleNamespace(server_owned=True,
            get_preview_data=lambda model:content,get_local_path=lambda model:None)),
            search_preview_path='',search_preview_doc=None,
            _close_search_preview_document=lambda:None,
            _clear_search_preview=lambda message:self.fail(message),_render_search_preview=lambda:calls.append('render'))
        with patch.object(component,'fitz') as library:
            library.open.return_value=opened
            SearchModelComponent._load_pdf_preview(app,'TEST-100')
            library.open.assert_called_once_with(stream=content['data'],filetype='pdf')
        self.assertEqual(calls,['render'])


if __name__ == '__main__': unittest.main()
