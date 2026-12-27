from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import sqlite3
import unittest
from uuid import uuid4

from controlled.module_catalog import ModuleCatalogStore
from core.module_catalog import defaults
from modules.procurement.bridge import ProcurementBridge
from modules.procurement.service import ProcurementBackend
from modules.procurement.domain import PAGES
from modules.procurement.integrations import FumengOrderSource


class ScaffoldTests(unittest.TestCase):
    def test_legacy_unpaid_purchase_holds_existing_payment_until_purchase_approval(self):
        from unittest.mock import patch
        from modules.procurement.migrations import MIGRATIONS
        from modules.procurement.repository import BusinessRepository
        from modules.procurement.workflow import WorkflowConflict

        with TemporaryDirectory() as directory:
            with patch.dict(MIGRATIONS, clear=False):
                for version in list(MIGRATIONS):
                    if version > 6:
                        MIGRATIONS.pop(version)
                repo = BusinessRepository(directory)
                self.assertEqual(repo.schema_version(), 6)
                with repo.connect(write=True) as db:
                    repo_id = str(uuid4())
                    db.execute("INSERT INTO procurement_suppliers VALUES (?, 'vendor','','','','','','Admin','','Admin',1)", (repo_id,))
                    db.execute("""INSERT INTO procurement_sales_sources VALUES ('SO', '{"lines":[]}', '')""")
                    for no, seq, owner in [('unpaid', 1, 'Admin'), ('paid', 2, 'Admin'), ('cancelled', 3, 'Admin')]:
                        db.execute("""INSERT INTO procurement_purchase_orders
                            VALUES (?, 'SO', ?, 'vendor','','','','QL','2026-11-20',?,'CNY',?,'')""", (no, repo_id, seq, owner))
                        db.execute("""INSERT INTO procurement_purchase_lines
                            (purchase_no,demand_line,position,quantity,unit_price_minor,urgent,included_tax,arrival_date,note)
                            VALUES (?, 'pl-1',1,3,100,0,0,'','')""", (no,))
                        db.execute("INSERT INTO procurement_purchase_line_sources VALUES (?, 'pl-1','SO','source',3)", (no,))
                    application = str(uuid4())
                    db.execute("""INSERT INTO procurement_payment_requests
                        (id,purchase_no,amount_minor,currency,status,applicant,applied_at,note)
                        VALUES (?, 'unpaid',300,'CNY','pending','Admin','','')""", (application,))
                    db.execute("INSERT INTO procurement_payments VALUES ('paid',300,'2026-11-20','transfer','ref','finance','')")
                    db.execute("INSERT INTO procurement_purchase_reductions VALUES ('x','cancelled','pl-1',3,'test','Admin','')")
            backend = ProcurementBackend(directory)
            Path(directory, 'procurement_buyer_accounts.json').write_text('["buyer"]', encoding='utf8')
            Path(directory, 'procurement_payment_approvers.json').write_text('["Admin"]', encoding='utf8')
            Path(directory, 'procurement_finance_accounts.json').write_text('["finance"]', encoding='utf8')
            state = {row['id']: row for row in backend.workflow.snapshot()['state']['lists']}
            self.assertIsNone(state['paid']['purchaseReview'])
            self.assertEqual(state['paid']['paidAt'], '2026-11-20')
            self.assertIsNone(state['cancelled']['purchaseReview'])
            self.assertEqual(state['unpaid']['paymentRequest']['id'], application)
            self.assertTrue(state['unpaid']['purchaseReview']['needsBuyer'])
            pay_review = {'purchaseNo': 'unpaid', 'applicationId': application, 'decision': 'approved', 'note': ''}
            with self.assertRaisesRegex(WorkflowConflict, '采购订单须先审核通过'):
                backend.workflow.execute('review_payment', str(uuid4()), pay_review, 'Admin')
            with self.assertRaisesRegex(WorkflowConflict, '自己的采购单'):
                backend.workflow.execute('review_purchase', str(uuid4()),
                    {'purchaseNo': 'unpaid', 'version': 1, 'decision': 'approved', 'note': ''}, 'Admin')
            backend.workflow.execute('adopt_purchase', str(uuid4()), {'purchaseNo': 'unpaid'}, 'buyer')
            backend.workflow.execute('review_purchase', str(uuid4()),
                {'purchaseNo': 'unpaid', 'version': 2, 'decision': 'approved', 'note': ''}, 'Admin')
            with self.assertRaisesRegex(WorkflowConflict, '缺少供应商开户行及账号'):
                backend.workflow.execute('review_payment', str(uuid4()), pay_review, 'Admin')
            backend.workflow.execute('review_payment', str(uuid4()),
                {**pay_review, 'decision': 'rejected', 'note': '请补齐开户行及账号'}, 'Admin')
            updated = next(row for row in backend.workflow.snapshot()['state']['lists'] if row['id'] == 'unpaid')
            self.assertEqual(updated['paymentRequest']['id'], application)
            self.assertEqual(updated['paymentRequest']['status'], 'rejected')
            self.assertFalse(updated['paidAt'])

    def test_workbench_registers_distinct_page_factories(self):
        from ui.module_registry import workbench_specs

        class FakeApp:
            def __getattr__(self, name):
                if name.endswith('_component'):
                    return SimpleNamespace(setup=lambda parent: None, on_show=lambda: None)
                return lambda *args: None

        app = FakeApp()
        app.logistics_components = {}
        app.procurement_components = {
            page: SimpleNamespace(setup=lambda parent, name=page: name,
                                  on_show=lambda name=page: name)
            for page in PAGES
        }
        specs = workbench_specs(app)
        for page in PAGES:
            self.assertEqual(specs['procurement.' + page.replace('-', '_')][2](), page)

    def test_existing_purchase_group_gains_registered_entries(self):
        with TemporaryDirectory() as directory:
            data = Path(directory)
            document = defaults()
            document['modules'] = [m for m in document['modules'] if not m['id'].startswith('procurement.')]
            (data / 'module_catalog.json').write_text(json.dumps(document), encoding='utf-8')
            catalog = ModuleCatalogStore(data)
            loaded = catalog.load()
            self.assertEqual(sum(g['id'] == 'purchase' for g in loaded['groups']), 1)
            expected_ids = {'procurement.' + page.replace('-', '_') for page in PAGES}
            self.assertEqual({m['id'] for m in loaded['modules'] if m['id'].startswith('procurement.')}, expected_ids)
            self.assertTrue(catalog.allowed('procurement.demands', {'role': 'admin'}))

    def test_empty_api_and_isolated_database(self):
        with TemporaryDirectory() as directory:
            backend = ProcurementBackend(directory)
            actor = {'username': 'server-user'}
            info = backend.handle('procurement.info', {'page': 'demands'}, actor)
            self.assertEqual(info['actor'], 'server-user')
            self.assertEqual(info['pages'], PAGES)
            result = backend.handle('procurement.list', {'page': 'demands'}, actor)
            self.assertEqual((result['items'], result['total']), ([], 0))
            self.assertEqual(backend.handle('procurement.health', {'page': 'demands'}, actor)['schema_version'], 13)
            self.assertTrue((Path(directory) / 'kulon_business.sqlite3').is_file())
            self.assertFalse((Path(directory) / 'work_analytics.sqlite3').exists())
            with self.assertRaises(ValueError):
                backend.handle('procurement.list', {'page': 'unknown'}, actor)

    def test_supplier_migration_and_persistence(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'kulon_business.sqlite3'
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('CREATE TABLE procurement_schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)')
            actor = {'username': 'buyer'}
            supplier = {'name': '  示例供应商 ', 'tax_id': '001234', 'address': '杭州',
                        'contact': '李经理', 'phone': '0571-00000000'}
            body = {'page': 'suppliers', 'id': str(uuid4()), 'supplier': supplier}
            backend = ProcurementBackend(directory)
            created = backend.handle('procurement.suppliers.create', body, actor)
            self.assertEqual((created['name'], created['tax_id'], created['created_by'], created['version']),
                             ('示例供应商', '001234', 'buyer', 1))
            backend = ProcurementBackend(directory)
            self.assertEqual(backend.handle('procurement.suppliers.create', body, actor), created)
            found = backend.handle('procurement.suppliers.list', {'page': 'suppliers', 'query': '00123'}, actor)
            self.assertEqual(found, {'total': 1, 'items': [created]})
            next_page = backend.handle('procurement.suppliers.list', {'page': 'suppliers', 'offset': 1}, actor)
            self.assertEqual(next_page, {'total': 1, 'items': []})
            with self.assertRaisesRegex(ValueError, '供应商名称'):
                backend.handle('procurement.suppliers.create',
                               {**body, 'id': str(uuid4()), 'supplier': {'name': '  '}}, actor)

    def test_delivery_photo_required_and_previewable_for_receive_and_direct_ship(self):
        # Minimal valid 1x1 PNG
        png_b64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
        photo_payload = {'name': 'receipt.png', 'content': png_b64}
        with TemporaryDirectory() as directory:
            backend = ProcurementBackend(directory)
            backend.repository.schema_version()
            with backend.repository.connect(write=True) as db:
                sid = str(uuid4())
                db.execute("INSERT INTO procurement_suppliers VALUES (?, 'vendor','','','','','','Admin','','Admin',1)", (sid,))
                db.execute("""INSERT INTO procurement_sales_sources VALUES ('SO1', '{"orderNo":"SO1","customer":"C1","lines":[{"id":"l1","model":"M1","unit":"pcs","quantity":10}]}', '')""")
                db.execute("INSERT INTO procurement_purchase_orders VALUES ('PO1', 'SO1', ?, 'vendor','','','','QL','2026-11-20',1,'CNY','buyer','')", (sid,))
                db.execute("INSERT INTO procurement_purchase_lines (purchase_no,demand_line,position,quantity,unit_price_minor,urgent,included_tax,tax_confirmed,arrival_date,note,active) VALUES ('PO1','pl-1',1,10,1000,0,1,1,'2026-11-26','',1)")
                db.execute("INSERT INTO procurement_purchase_line_sources VALUES ('PO1','pl-1','SO1','l1',10)")
                db.execute("INSERT INTO procurement_payments VALUES ('PO1',10000,'2026-11-20','transfer','V1','finance','')")
            actor = {'username': 'buyer'}
            r1 = backend.handle('procurement.workflow.receive', {'page': 'receipts', 'request_id': str(uuid4()), 'input': {
                'purchaseNo': 'PO1', 'lineId': 'pl-1', 'date': '2026-11-25', 'warehouse': '杭州仓', 'receiver': 'test',
                'arrived': 4, 'accepted': 4, 'photo': photo_payload,
            }}, actor)
            r2 = backend.handle('procurement.workflow.direct_ship', {'page': 'receipts', 'request_id': str(uuid4()), 'input': {
                'purchaseNo': 'PO1', 'lineId': 'pl-1', 'date': '2026-11-25', 'trackingNo': 'SF123', 'quantity': 3, 'photo': photo_payload,
            }}, actor)
            snap = backend.handle('procurement.workflow.read', {'page': 'receipts'}, actor)['state']
            rec_photo = snap['receipts'][0]['photo']
            dir_photo = snap['directShipments'][0]['photo']
            self.assertEqual(rec_photo['name'], 'receipt.png')
            self.assertEqual(dir_photo['name'], 'receipt.png')
            dl = backend.handle('procurement.workflow.attachment', {'page': 'receipts', 'batchId': r2['id'], 'photoId': dir_photo['id']}, actor)
            self.assertEqual(dl['name'], 'receipt.png')
            self.assertEqual(dl['content'], png_b64)

    def test_bridge_uses_existing_session_and_rejects_changed_identity(self):
        calls = []
        client = SimpleNamespace(token='session-test', username='alice',
                                 call=lambda operation, body: calls.append((operation, body)) or {'items': []})
        bridge = ProcurementBridge(client, 'demands')
        self.assertTrue(bridge.invoke({'action': 'list', 'data': {'page': 'demands'}})['ok'])
        self.assertEqual(calls, [('procurement.list', {'page': 'demands'})])
        order_bridge = ProcurementBridge(client, 'supplier-lists')
        contract_payload = {'request_id': str(uuid4()), 'input': {'purchaseNo': 'KLPO-QL-26112403',
                            'attachments': [{'name': 'contract.docx', 'content': 'A' * 120000}]}}
        self.assertTrue(order_bridge.invoke({'action': 'workflow.upload_contract', 'data': contract_payload})['ok'])
        client.token = 'different-session'
        self.assertFalse(bridge.invoke({'action': 'info', 'data': {}})['ok'])
        self.assertEqual(len(calls), 2)

    def test_sales_order_projection_keeps_rate_and_omits_source_fields(self):
        header = {'billCode': 'KL-ORDER', 'key_id': '875464357407592448', 'custName': 'Example',
                  'cur': 'USD', 'cnyExRate': '6.6000', 'totProdAmt': '12.30', 'exportBankAccount': 'private',
                  '_convert': {'saleCtId': 'Staff', 'tradeMode': 'EXW'}}
        line = {'key_id': '875464357991534592', 'spuCode': 'SKU', 'saleQty': '3',
                'salePrice': '4.10', 'totAmt': '12.30', '_convert': {'unit': '个'}}
        def structure(struct_id, **keys):
            if struct_id == 1:
                self.assertIn('bill_code', keys)
                return [header]
            self.assertEqual(keys, {'master_key_id': header['key_id']})
            return [line]
        source = FumengOrderSource(SimpleNamespace(sales_order_structure=structure))
        order = source.fetch_order('KL-ORDER')
        self.assertEqual((order['cnyRate'], order['currency'], order['lines'][0]['amount']), (6.6, 'USD', 12.3))
        self.assertNotIn('exportBankAccount', order)
        self.assertEqual(source.list_orders('missing-order', 0, 5), {'items': [], 'total': 0})


if __name__ == '__main__':
    unittest.main()
