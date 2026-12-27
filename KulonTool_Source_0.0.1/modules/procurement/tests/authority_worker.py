"""Runs only with temporary service roots provided by the test."""
import os
import http.client
import json
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

assert os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'service'
assert 'procurement-test-' in os.environ['KULONTOOL_DATA_DIR']

from controlled.authority import Authority, ServiceError
from controlled.client import Client
from modules.logistics.bridge import LogisticsBridge
from modules.procurement.bridge import ProcurementBridge
from controlled.service_http import make_service_server

TEST_DELIVERY_PHOTO = {
    'name': 'delivery.png',
    'content': 'iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAE0lEQVR4nGNkaGBgYGBgAhEMDAAGKgCE2O/yUgAAAABJRU5ErkJggg==',
}
TEST_PAYMENT_ACCOUNTS = {'supplierBankAccount': '测试收款行 TEST-VENDOR',
                         'payerBankAccount': '测试付款行 TEST-PAYER', 'bankMemo': '测试备注'}


class AuthorityIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.users = [
            dict(username='admin', display_name='Admin', role='admin', enabled=True,
                 permissions=['*'], password_hash='test-hash'),
            dict(username='alice', display_name='Alice', role='salesperson', enabled=True,
                 permissions=[], password_hash='test-hash'),
        ]
        self.load = patch('core.auth.load_users', lambda: self.users)
        self.auth = patch('core.auth.authenticate', lambda name, password:
                          (next(user for user in self.users if user['username'] == name), 'ok'))
        self.load.start(); self.auth.start()
        self.addCleanup(self.load.stop); self.addCleanup(self.auth.stop)
        self.authority = Authority()
        backend = self.authority._procurement()
        backend._buyers_path.write_text(json.dumps(['admin']), encoding='utf-8')
        backend._finance_path.write_text(json.dumps(['test-finance']), encoding='utf-8')
        backend._approvers_path.write_text(json.dumps(['test-boss']), encoding='utf-8')

    def _procurement_action_as(self, action, page, fields, actor):
        return self.authority._procurement().handle('procurement.workflow.' + action,
            {'page': page, 'request_id': str(uuid4()), 'input': fields}, {'username': actor})

    def _open_logistics(self, admin):
        catalog = admin.call('catalog.read')
        for row in catalog['document']['modules']:
            if row['id'] in ('logistics.receiving', 'logistics.shipment'):
                row['status'] = 'enabled'
        admin.call('catalog.save', catalog)
        self.users.append(dict(username='test-logistics', display_name='物流测试', role='salesperson',
                               enabled=True, permissions=['tab.logistics', 'logistics.quotation.buy'],
                               password_hash='test-hash'))
        client = Client('http://127.0.0.1:8765', transport=self.authority.handle)
        client.login('test-logistics', 'test')
        self.receiving = LogisticsBridge(client, 'receiving')
        self.shipping = LogisticsBridge(client, 'shipment')

    def _register(self, action, values, request_id=None):
        return self.receiving.invoke({'action': 'receiving.' + action,
                                      'body': {'request_id': request_id or str(uuid4()), 'input': values}})

    def _dispatch(self, number, *, ready=False):
        if ready:
            detail = self.shipping.invoke({'action': 'shipment.detail', 'body': {'order': number}})
            self.assertTrue(detail['ok'], detail)
            items = [{key: row[key] for key in ('id', 'model', 'quantity')} for row in detail['result']['lines']]
            confirmation = self.shipping.invoke({'action': 'shipment.confirm_cargo', 'body': {
                'order': number, 'origin': 'supplier', 'location': '其他备货点', 'items': items, 'revision': 0,
            }})
            self.assertTrue(confirmation['ok'], confirmation)
        return self.shipping.invoke({'action': 'shipment.dispatch', 'body': {
            'order': number,
            'plan': {'method': 'customer_pickup', 'origin': 'supplier', 'location': '其他备货点', 'carrier': '测试承运人',
                     'revision': 0, 'expected_at': '2026-12-08 10:00', 'version_id': None},
            'handover': {'numbers': [], 'contact': '测试提货人', 'photos': [TEST_DELIVERY_PHOTO]},
        }})

    def _approve_po(self, number, version=1):
        return self._procurement_action_as('review_purchase', 'supplier-lists',
            {'purchaseNo': number, 'version': version, 'decision': 'approved', 'note': ''}, 'test-boss')

    def test_session_permission_and_page_catalog(self):
        admin = self.authority.handle('login', {'username': 'admin', 'password': 'test',
                                                 'client_version': '3.0.59'})['token']
        alice = self.authority.handle('login', {'username': 'alice', 'password': 'test',
                                                 'client_version': '3.0.59'})['token']
        self.assertEqual(self.authority.handle('procurement.info', {'page': 'demands'}, admin)['actor'], 'admin')
        self.assertEqual(self.authority.handle('procurement.list', {'page': 'summary'}, admin)['items'], [])
        with self.assertRaises(ServiceError) as missing:
            self.authority.handle('procurement.info', {'page': 'demands'})
        self.assertEqual(missing.exception.code, 'unauthorized')
        with self.assertRaises(ServiceError) as forbidden:
            self.authority.handle('procurement.info', {'page': 'demands'}, alice)
        self.assertEqual(forbidden.exception.code, 'forbidden')
        snapshot = self.authority.handle('catalog.read', {}, admin)
        row = next(row for row in snapshot['document']['modules'] if row['id'] == 'procurement.summary')
        row['status'] = 'disabled'
        self.authority.handle('catalog.save', snapshot, admin)
        with self.assertRaises(ServiceError) as disabled:
            self.authority.handle('procurement.list', {'page': 'summary'}, admin)
        self.assertEqual(disabled.exception.code, 'forbidden')

    def test_existing_client_session_reaches_procurement_service(self):
        client = Client('http://127.0.0.1:8765',
                        transport=lambda operation, body, token: self.authority.handle(operation, body, token))
        client.login('admin', 'test')
        bridge = ProcurementBridge(client, 'demands')
        response = bridge.invoke({'action': 'info', 'data': {}})
        self.assertTrue(response['ok'], response)
        self.assertEqual(response['result']['actor'], 'admin')
        client.logout()
        self.assertFalse(bridge.invoke({'action': 'list', 'data': {'page': 'demands'}})['ok'])

    def test_supplier_bridge_routes_forms_to_service(self):
        client = Client('http://127.0.0.1:8765',
                        transport=lambda operation, body, token: self.authority.handle(operation, body, token))
        client.login('admin', 'test')
        bridge = ProcurementBridge(client, 'suppliers')
        supplier = {'name': '供应商界面验证', 'tax_id': '00123', 'address': '杭州', 'contact': '', 'phone': ''}
        data = {'id': str(uuid4()), 'supplier': supplier}
        created = bridge.invoke({'action': 'suppliers.create', 'data': data})
        self.assertTrue(created['ok'], created)
        updated = bridge.invoke({'action': 'suppliers.update', 'data': {
            **data, 'version': created['result']['version'], 'supplier': {**supplier, 'phone': '0571-00000000'},
        }})
        self.assertTrue(updated['ok'], updated)
        listed = bridge.invoke({'action': 'suppliers.list', 'data': {'query': supplier['name'], 'limit': 8, 'offset': 0}})
        self.assertEqual(listed, {'ok': True, 'result': {'items': [updated['result']], 'total': 1}})
        demands = ProcurementBridge(client, 'demands')
        self.assertTrue(demands.invoke({'action': 'suppliers.list', 'data': {'query': supplier['name']}})['ok'])
        self.assertFalse(demands.invoke({'action': 'suppliers.create', 'data': data})['ok'])

    def test_separate_purchase_and_payment_authorization(self):
        backend = self.authority._procurement()
        for name in ('po-reviewer', 'payment-reviewer', 'payment-clerk'):
            self.users.append(dict(username=name, display_name=name, role='salesperson', enabled=True,
                                   permissions=['tab.procurement'], password_hash='test-hash', account_id=uuid4().hex))
        clients = {user['username']: Client('http://127.0.0.1:8765',
                   transport=lambda operation, body, token: self.authority.handle(operation, body, token))
                   for user in self.users}
        for name, client in clients.items():
            client.login(name, 'test')
        admin = clients['admin']

        def rule(name, action, limit):
            return dict(username=name, action=action, currency='CNY', minimum='0', maximum=limit)

        rules = [rule('po-reviewer', 'review_purchase', '100.00'),
                 rule('payment-reviewer', 'review_payment', '100.00'),
                 rule('payment-clerk', 'pay', '99.99')]
        policy = admin.call('procurement.access.read')
        body = dict(revision=policy['revision'], rules=rules)
        with self.assertRaises(ServiceError):
            clients['po-reviewer'].call('procurement.access.save', body)
        saved = admin.call('procurement.access.save', body)
        self.assertFalse(saved['active'])
        with self.assertRaises(ServiceError):
            admin.call('procurement.access.save', body)
        backend.rules.active = True
        info = clients['po-reviewer'].call('procurement.info', {'page': 'supplier-lists'})
        self.assertTrue(info['can_approve_purchase'])
        self.assertFalse(info['can_approve_payments'])

        supplier = str(uuid4())
        admin.call('procurement.suppliers.create', {'page': 'suppliers', 'id': supplier, 'supplier': {'name': '权限测试供应商'}})
        date = '2026-11-19'
        source = {'orderNo': 'ACCESS-TEST', 'lines': [{'id': 'access-test-line', 'model': 'TEST', 'quantity': 1.0}]}

        def action(name, operation, page, fields, request_id=None):
            return clients[name].call('procurement.workflow.' + operation,
                                      dict(page=page, request_id=request_id or str(uuid4()), input=fields))

        with patch.object(backend.workflow, 'fetch_order', return_value=source):
            number = action('admin', 'create', 'demands', dict(orderNo=source['orderNo'], supplierId=supplier,
                buyerCode='QA', currency='CNY', date=date, lines=[dict(demandLine='access-test-line',
                quantity=1, unitPrice=100, urgent=False, arrivalDate=date, note='', includedTax=False)]))['id']
        review = dict(purchaseNo=number, version=1, decision='approved', note='')
        with self.assertRaisesRegex(ServiceError, '采购单审批权限'):
            action('payment-reviewer', 'review_purchase', 'supplier-lists', review)
        action('po-reviewer', 'review_purchase', 'supplier-lists', review)
        from base64 import b64encode
        import fitz
        with fitz.open() as contract:
            contract.new_page()
            content = b64encode(contract.tobytes()).decode()
        action('admin', 'upload_contract', 'supplier-lists', dict(purchaseNo=number,
               attachments=[{'name': 'contract.pdf', 'content': content}]))
        payment_id = str(uuid4())
        action('admin', 'apply_payment', 'supplier-lists', dict(purchaseNo=number, note='权限联调', **TEST_PAYMENT_ACCOUNTS), payment_id)
        decision = dict(purchaseNo=number, applicationId=payment_id, decision='approved', note='')
        with self.assertRaisesRegex(ServiceError, '付款审批权限'):
            action('po-reviewer', 'review_payment', 'payments', decision)
        action('payment-reviewer', 'review_payment', 'payments', decision)
        payment = dict(purchaseNo=number, applicationId=payment_id, date=date, method='银行转账', voucher='TEST')
        with self.assertRaisesRegex(ServiceError, '付款登记权限'):
            action('payment-reviewer', 'pay', 'payments', payment)
        with self.assertRaisesRegex(ServiceError, '付款登记权限'):
            action('payment-clerk', 'pay', 'payments', payment)
        rules[-1]['maximum'] = '100.00'
        admin.call('procurement.access.save', dict(revision=saved['revision'], rules=rules))
        action('payment-clerk', 'pay', 'payments', payment)
        self.assertFalse(admin.call('procurement.info', {'page': 'payments'})['can_record_payments'])

    def test_purchase_workflow_uses_server_data_and_persists_each_transition(self):
        from modules.procurement.service import ProcurementBackend

        client = Client('http://127.0.0.1:8765',
                        transport=lambda operation, body, token: self.authority.handle(operation, body, token))
        client.login('admin', 'test')
        self._open_logistics(client)
        demands = ProcurementBridge(client, 'demands')
        purchase = ProcurementBridge(client, 'supplier-lists')
        payments = ProcurementBridge(client, 'payments')
        supplier_id = str(uuid4())
        master = ProcurementBridge(client, 'suppliers')
        self.assertTrue(master.invoke({'action': 'suppliers.create', 'data': {
            'id': supplier_id, 'supplier': {'name': '采购联调供应商'},
        }})['ok'])
        order_no = 'KULON-WORKFLOW-TEST'
        demand_line = 'fumamx-workflow-line'
        source = {'orderNo': order_no, 'customer': '联调客户', 'lines': [{'id': demand_line, 'model': 'PRODUCT', 'quantity': 5.0}]}
        date = '2026-11-19'

        def operation(bridge, action, values, request_id=None):
            return bridge.invoke({'action': 'workflow.' + action,
                                  'data': {'request_id': request_id or str(uuid4()), 'input': values}})

        create = {'orderNo': order_no, 'supplierId': supplier_id, 'buyerCode': 'QL', 'currency': 'CNY', 'date': date,
                  'lines': [{'demandLine': demand_line, 'quantity': 5, 'unitPrice': 2.87, 'urgent': False,
                             'arrivalDate': date, 'note': '', 'includedTax': False}]}
        from base64 import b64encode
        from io import BytesIO
        import fitz
        from openpyxl import Workbook
        with fitz.open() as document:
            document.new_page().insert_text((72, 72), 'Purchase contract')
            file_content = b64encode(document.tobytes()).decode('ascii')
        workbook = Workbook()
        workbook.active.title = '报价'
        workbook.active.append(['型号', '单价'])
        workbook.create_sheet('交期').append(['2026-11-20'])
        stream = BytesIO()
        workbook.save(stream)
        workbook.close()
        preview = demands.invoke({'action': 'workflow.attachment_preview', 'data': {
            'index': 2, 'file': {'name': '供应商报价.xlsx', 'content': b64encode(stream.getvalue()).decode('ascii')},
        }})
        self.assertTrue(preview['ok'], preview)
        self.assertEqual(preview['result']['sheets'], ['报价', '交期'])
        self.assertEqual(preview['result']['rows'], [['2026-11-20']])

        contract_file = {'name': '采购合同.pdf', 'content': file_content}
        with_attachments = {**create, 'attachments': [contract_file]}
        self.assertFalse(operation(demands, 'create', with_attachments)['ok'])
        request_id = str(uuid4())
        with patch.object(self.authority._procurement().workflow, 'fetch_order', return_value=source) as read_source:
            created = operation(demands, 'create', create, request_id)
            self.assertTrue(created['ok'], created)
            self.assertRegex(created['result']['id'], r'^KLPO-QL-261119\d{2,}$')
            self.assertEqual(operation(demands, 'create', create, request_id), created)
            self.assertEqual(read_source.call_count, 1)
            self.assertFalse(operation(demands, 'create', create)['ok'])
        purchase_no = created['result']['id']
        receipt = {'purchaseNo': purchase_no, 'lineId': demand_line, 'date': date,
                   'warehouse': '测试仓', 'receiver': '测试人', 'arrived': 5, 'accepted': 4,
                   'photo': TEST_DELIVERY_PHOTO}
        self.assertFalse(operation(purchase, 'receive', receipt)['ok'])
        self.assertIn('全款', self._register('receive', receipt)['message'])
        payment = {'purchaseNo': purchase_no, 'date': date, 'method': '转账', 'voucher': 'TEST-VOUCHER'}
        self.assertFalse(operation(demands, 'pay', payment)['ok'])
        self.assertIn('财务', operation(payments, 'pay', payment)['message'])
        application = {'purchaseNo': purchase_no, 'note': '合同全款', **TEST_PAYMENT_ACCOUNTS}
        self.assertIn('须先审核', operation(purchase, 'apply_payment', application)['message'])
        self.assertIn('须先审核', operation(purchase, 'upload_contract', {'purchaseNo': purchase_no, 'attachments': [contract_file]})['message'])
        from modules.procurement.workflow import WorkflowConflict
        with self.assertRaisesRegex(WorkflowConflict, '采购订单须先审核通过'):
            self._procurement_action_as('pay', 'payments', payment, 'test-finance')
        self._approve_po(purchase_no)
        self.assertIn('采购合同', operation(purchase, 'apply_payment', application)['message'])
        self.assertFalse(operation(purchase, 'upload_contract', {
            'purchaseNo': purchase_no, 'attachments': [{'name': '../采购合同.pdf', 'content': file_content}],
        })['ok'])
        self.assertTrue(operation(purchase, 'upload_contract', {
            'purchaseNo': purchase_no, 'attachments': [contract_file],
        })['ok'])
        applicant = demands.client.username
        backend = self.authority._procurement()
        backend._approvers_path.write_text(json.dumps(['test-boss', applicant]), encoding='utf-8')
        first_id = str(uuid4())
        missing_supplier = operation(purchase, 'apply_payment', {**application, 'supplierBankAccount': '  '})
        self.assertFalse(missing_supplier['ok'])
        self.assertIn('供应商开户行及账号', missing_supplier['message'])
        self.assertTrue(operation(purchase, 'apply_payment', application, first_id)['ok'])
        self.assertFalse(operation(purchase, 'apply_payment', application)['ok'])
        def payment_view(actor):
            state = backend.handle('procurement.workflow.read', {'page': 'supplier-lists'}, {'username': actor})['state']
            return next(row['paymentRequest'] for row in state['lists'] if row['id'] == purchase_no)
        for actor in ('test-boss', applicant):
            self.assertEqual({key: payment_view(actor)[key] for key in TEST_PAYMENT_ACCOUNTS}, TEST_PAYMENT_ACCOUNTS)
        self.assertNotIn('payerBankAccount', payment_view('other-user'))
        self.assertNotIn('payerBankAccount', payment_view('test-finance'))
        approval = {'page': 'payments', 'input': {'purchaseNo': purchase_no,
                    'applicationId': first_id, 'decision': 'approved', 'note': ''}}
        def review_as(actor, payload):
            return backend.handle('procurement.workflow.review_payment',
                                  {**payload, 'request_id': str(uuid4())}, {'username': actor})
        from modules.procurement.workflow import WorkflowConflict
        with self.assertRaisesRegex(WorkflowConflict, '没有付款审批权限'):
            review_as('other-user', approval)
        with self.assertRaisesRegex(WorkflowConflict, '自己的付款申请'):
            review_as(applicant, approval)
        review_as('test-boss', {**approval, 'input': {**approval['input'], 'decision': 'rejected', 'note': '核对合同'}})
        with self.assertRaisesRegex(WorkflowConflict, '审批'):
            self._procurement_action_as('pay', 'payments', payment, 'test-finance')
        second_id = str(uuid4())
        application.pop('payerBankAccount')
        self.assertIn('请选择付款方式', operation(purchase, 'apply_payment', application)['message'])
        self.assertIn('请选择付款方式', operation(purchase, 'apply_payment', {**application, 'requestedMethod':'invalid'})['message'])
        application['requestedMethod'] = '电汇'
        self.assertTrue(operation(purchase, 'apply_payment', {**application, 'note': '已核对合同'}, second_id)['ok'])
        boss_payment = {**payment, 'applicationId': second_id}
        with self.assertRaisesRegex(WorkflowConflict, '审批'):
            self._procurement_action_as('pay', 'payments', boss_payment, 'test-boss')
        review_as('test-boss', {**approval, 'input': {**approval['input'], 'applicationId': second_id}})
        self.assertEqual(payment_view('test-finance')['payerBankAccount'], '')
        self.assertEqual(payment_view('test-finance')['requestedMethod'], '电汇')
        self.assertIn('财务', operation(payments, 'pay', payment)['message'])
        with self.assertRaisesRegex(WorkflowConflict, '只有付款审批人或财务'):
            self._procurement_action_as('pay', 'payments', boss_payment, 'other-user')
        with self.assertRaisesRegex(WorkflowConflict, '付款申请发生变更'):
            self._procurement_action_as('pay', 'payments', {**boss_payment, 'applicationId': first_id}, 'test-boss')
        registration = {'page': 'payments', 'request_id': str(uuid4()), 'input': boss_payment}
        paid = backend.handle('procurement.workflow.pay', registration, {'username': 'test-boss'})
        self.assertEqual(backend.handle('procurement.workflow.pay', registration, {'username': 'test-boss'}), paid)
        self.assertEqual(paid['id'], 'PAY-' + purchase_no)
        with self.assertRaisesRegex(WorkflowConflict, '已登记全款'):
            self._procurement_action_as('pay', 'payments', payment, 'test-finance')
        received = self._register('receive', receipt)
        self.assertTrue(received['ok'], received)
        self.assertFalse(self._register('receive', receipt)['ok'])
        detail = self.receiving.invoke({'action': 'receiving.detail', 'body': {'number': purchase_no}})
        self.assertTrue(detail['ok'], detail)
        batch, = detail['result']['receipts']
        archive = {'receiptNo': batch['id'], 'quantity': 4}
        self.assertTrue(self._register('archive', archive)['ok'])
        self.assertFalse(self._register('archive', archive)['ok'])
        self.assertIn('齐货', self._dispatch(order_no)['message'])
        self.assertTrue(self._register('receive', {**receipt, 'arrived': 1, 'accepted': 1})['ok'])
        shipped = self._dispatch(order_no, ready=True)
        self.assertTrue(shipped['ok'], shipped)
        reopened = ProcurementBackend(self.authority.data)
        result = reopened.workflow.snapshot()
        saved_order = next(row for row in result['state']['lists'] if row['id'] == purchase_no)
        self.assertIs(saved_order['lines'][0]['includedTax'], False)
        attachment, = saved_order['attachments']
        self.assertEqual(attachment['name'], '采购合同.pdf')
        self.assertNotIn('content', attachment)
        download = {'action': 'workflow.attachment',
                    'data': {'purchaseNo': purchase_no, 'attachmentId': attachment['id']}}
        self.assertEqual(purchase.invoke(download), {'ok': True, 'result': contract_file})
        saved_preview = purchase.invoke({'action': 'workflow.attachment_preview',
                                         'data': {**download['data'], 'index': 1}})
        self.assertTrue(saved_preview['ok'], saved_preview)
        self.assertEqual(saved_preview['result']['kind'], 'pdf')
        self.assertTrue(saved_preview['result']['image'])

        download['data']['purchaseNo'] = 'KLPO-QL-26111999'
        self.assertFalse(purchase.invoke(download)['ok'])

        self.assertEqual(sum(row['quantity'] for row in result['state']['shipments'] if row['orderNo'] == order_no), 5)
        self.assertEqual(reopened.workflow.snapshot(result['revision'])['state'], None)
        with reopened.repository.connect() as db:
            amount = db.execute('SELECT amount_minor FROM procurement_payments WHERE purchase_no = ?',
                                (purchase_no,)).fetchone()[0]
        self.assertEqual(amount, 1435)
        read = purchase.invoke({'action': 'workflow.read', 'data': {}})
        self.assertTrue(read['ok'], read)

    def test_purchase_merges_orders_splits_lines_and_releases_quantity(self):
        client = Client('http://127.0.0.1:8765',
                        transport=lambda operation, body, token: self.authority.handle(operation, body, token))
        client.login('admin', 'test')
        self._open_logistics(client)
        demand, purchase, supplier = (ProcurementBridge(client, page)
                                               for page in ('demands', 'supplier-lists', 'suppliers'))
        operations = self.authority._procurement().workflow
        with patch.object(operations, 'fetch_order', side_effect=lambda number: {
            'orderNo': number,
            'lines': [{'id': 'fumamx-' + number, 'model': 'SAME', 'quantity': 4}],
        }):
            first, second = str(uuid4()), str(uuid4())
            for supplier_id in (first, second):
                reply = supplier.invoke({'action': 'suppliers.create', 'data': {
                    'id': supplier_id, 'supplier': {'name': '多单联调供应商'},
                }})
                self.assertTrue(reply['ok'], reply)
            for supplier_id, price in ((first, 3.5), (second, 3)):
                reply = demand.invoke({'action': 'demands.save_quote', 'data': {
                    'product_code': 'TEST-SKU', 'supplier_id': supplier_id, 'available': 4,
                    'unit_price': price, 'currency': 'CNY', 'arrival_date': '2026-11-20',
                }})
                self.assertTrue(reply['ok'], reply)
            quotes = demand.invoke({'action': 'demands.quotes', 'data': {'product_code': 'TEST-SKU'}})
            self.assertCountEqual([row['unit_price'] for row in quotes['result']['items']], [3, 3.5])
            def call(bridge, kind, body):
                return bridge.invoke({'action': 'workflow.' + kind,
                                      'data': {'request_id': str(uuid4()), 'input': body}})
            def line(no, quantity, allocation, price=2):
                return {'orderNo': no, 'demandLine': 'fumamx-' + no, 'quantity': quantity,
                        'allocatedQuantity': allocation, 'unitPrice': price, 'includedTax': True, 'urgent': False, 'arrivalDate': '', 'note': ''}
            base = {'buyerCode': 'QL', 'date': '2026-11-19', 'currency': 'CNY'}
            a, b = 'WORKFLOW-MULTI-A', 'WORKFLOW-MULTI-B'
            unconfirmed_stock = call(demand, 'create', {**base, 'supplierId': first,
                                     'lines': [line(b, 3, 2)]})
            self.assertFalse(unconfirmed_stock['ok'])
            self.assertIn('采购数量必须等于', unconfirmed_stock['message'])
            for invalid_tax_line in (
                {k: v for k, v in line(b, 2, 2).items() if k != 'includedTax'},
                {**line(b, 2, 2), 'includedTax': None},
            ):
                invalid_tax = call(demand, 'create', {**base, 'supplierId': first, 'lines': [invalid_tax_line]})
                self.assertFalse(invalid_tax['ok'])
                self.assertIn('是否含税', invalid_tax['message'])
            joined = call(demand, 'create', {**base, 'supplierId': first,
                          'lines': [line(a, 2, 2), line(b, 2, 2), line(b, 1, 1, 3)]})
            self.assertTrue(joined['ok'], joined)
            po = joined['result']['id']
            over = call(demand, 'create', {**base, 'supplierId': second, 'lines': [line(a, 3, 3)]})
            self.assertFalse(over['ok'])
            reduced = call(purchase, 'reduce', {'purchaseNo': po, 'lineId': 'pl-1', 'quantity': 1, 'reason': '缺货'})
            self.assertFalse(reduced['ok'], reduced)
            self.assertFalse(call(purchase, 'review_purchase', {'purchaseNo': po, 'version': 1, 'decision': 'approved', 'note': ''})['ok'])
            self._procurement_action_as('review_purchase', 'supplier-lists',
                {'purchaseNo': po, 'version': 1, 'decision': 'rejected', 'note': '修正采购数量'}, 'test-boss')
            revised = call(purchase, 'revise_purchase', {**base, 'purchaseNo': po, 'version': 1, 'supplierId': first,
                           'lines': [line(a, 1, 1), line(b, 2, 2), line(b, 1, 1, 3)]})
            self.assertTrue(revised['ok'], revised)
            from modules.procurement.workflow import WorkflowConflict
            with self.assertRaisesRegex(WorkflowConflict, '状态已变化'):
                self._approve_po(po, version=1)
            self._approve_po(po, version=2)
            from base64 import b64encode
            sample_contract = {'name': 'contract.pdf', 'content': b64encode(b'%PDF-1.4').decode('ascii')}
            self.assertTrue(call(purchase, 'upload_contract', {'purchaseNo': po, 'attachments': [sample_contract]})['ok'])
            new = call(demand, 'create', {**base, 'supplierId': second, 'lines': [line(a, 3, 3)]})
            self.assertTrue(new['ok'], new)
            self.authority._procurement()._approvers_path.write_text(json.dumps(['test-boss']), encoding='utf-8')
            self.assertTrue(call(purchase, 'apply_payment', {'purchaseNo': po, 'note': '全款', **TEST_PAYMENT_ACCOUNTS})['ok'])
            applied = next(row for row in operations.snapshot()['state']['lists'] if row['id'] == po)['paymentRequest']
            self.authority._procurement().handle('procurement.workflow.review_payment',
                {'page': 'payments', 'request_id': str(uuid4()), 'input': {'purchaseNo': po,
                 'applicationId': applied['id'], 'decision': 'approved', 'note': ''}}, {'username': 'test-boss'})
            self.assertEqual(self._procurement_action_as('pay', 'payments', {'purchaseNo': po, 'date': base['date'],
                             'method': '转账', 'voucher': 'MULTI'}, 'test-finance')['id'], 'PAY-' + po)
            self.assertFalse(call(purchase, 'reduce', {'purchaseNo': po, 'lineId': 'pl-1', 'quantity': 1,
                                                       'reason': '已付款'} )['ok'])
            got = self._register('receive', {'purchaseNo': po, 'lineId': 'pl-v2-2', 'date': base['date'],
                                           'warehouse': '仓库', 'receiver': '采购', 'arrived': 2, 'accepted': 2,
                                           'photo': TEST_DELIVERY_PHOTO})
            self.assertTrue(got['ok'], got)
            self.assertIn('齐货', self._dispatch(b)['message'])
            state = operations.snapshot()['state']
            entry = next(row for row in state['lists'] if row['id'] == po)
            self.assertEqual([(row['orderNo'], row['allocatedQuantity']) for row in entry['lines']],
                             [(a, 1), (b, 2), (b, 1)])
            batch = next(row for row in state['receipts'] if row['purchaseNo'] == po and row['orderNo'] == b)
            self.assertEqual((batch['accepted'], batch['sourceAccepted']), (2, 2))

            mixed = new['result']['id']
            dispatch = {'purchaseNo': mixed, 'lineId': 'pl-1', 'date': base['date'],
                        'trackingNo': '测试物流 TEST01', 'quantity': 2, 'photo': TEST_DELIVERY_PHOTO}
            # Historical direct batches still support signatures through the receiving page.
            from modules.procurement.workflow import WorkflowConflict
            def legacy_direct(data):
                return self._procurement_action_as('direct_ship', 'receipts', data, 'test-logistics')

            self.assertFalse(call(purchase, 'direct_ship', dispatch)['ok'])
            with self.assertRaisesRegex(WorkflowConflict, '全款'):
                legacy_direct(dispatch)
            self._approve_po(mixed)
            self.assertTrue(call(purchase, 'upload_contract', {'purchaseNo': mixed, 'attachments': [sample_contract]})['ok'])
            self.assertTrue(call(purchase, 'apply_payment', {'purchaseNo': mixed, 'note': '全款', **TEST_PAYMENT_ACCOUNTS})['ok'])
            application = next(row for row in operations.snapshot()['state']['lists'] if row['id'] == mixed)['paymentRequest']
            self._procurement_action_as('review_payment', 'payments', {'purchaseNo': mixed,
                'applicationId': application['id'], 'decision': 'approved', 'note': ''}, 'test-boss')
            self._procurement_action_as('pay', 'payments', {'purchaseNo': mixed, 'date': base['date'],
                'method': '转账', 'voucher': 'DIRECT'}, 'test-finance')

            with self.assertRaisesRegex(ValueError, '日期'):
                legacy_direct({**dispatch, 'date': '2026-11-18'})
            direct_no = legacy_direct(dispatch)['id']
            receive = {'purchaseNo': mixed, 'lineId': 'pl-1', 'date': base['date'],
                       'warehouse': '仓库', 'receiver': '采购', 'arrived': 2, 'accepted': 2,
                       'photo': TEST_DELIVERY_PHOTO}
            self.assertFalse(self._register('receive', receive)['ok'])
            self.assertTrue(self._register('receive', {**receive, 'arrived': 1, 'accepted': 1})['ok'])
            with self.assertRaises(WorkflowConflict):
                legacy_direct({**dispatch, 'quantity': 1})
            self.assertIn('齐货', self._dispatch(a)['message'])

            sign = {'directNo': direct_no, 'date': '2026-11-20', 'signer': '客户', 'quantity': 1}
            self.assertFalse(self._register('sign', {**sign, 'date': '2026-11-18'})['ok'])
            signature_id = str(uuid4())
            saved = self._register('sign', sign, signature_id)
            self.assertTrue(saved['ok'], saved)
            self.assertEqual(self._register('sign', sign, signature_id), saved)
            state = operations.snapshot()['state']
            self.assertEqual([(row['orderNo'], row['quantity'], row['signed']) for row in state['directShipments']], [(a, 2, 1)])
            self.assertEqual(sum(row['accepted'] for row in state['receipts'] if row['purchaseNo'] == mixed), 1)
            self.assertFalse(self._register('sign', {**sign, 'quantity': 2})['ok'])
            self.assertTrue(self._register('sign', {**sign, 'date': '2026-11-21'})['ok'])
            self.assertFalse(self._register('sign', sign)['ok'])
            batch = operations.snapshot()['state']['directShipments'][0]
            self.assertEqual((batch['signed'], len(batch['signatures'])), (2, 2))

    def test_existing_http_service_enforces_bearer_session(self):
        admin = self.authority.handle('login', {'username': 'admin', 'password': 'test',
                                                 'client_version': '3.0.59'})['token']
        alice = self.authority.handle('login', {'username': 'alice', 'password': 'test',
                                                 'client_version': '3.0.59'})['token']
        server = make_service_server(self.authority, port=0)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .05})
        thread.start()
        try:
            def request(token, operation='procurement.info', body=None):
                connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
                headers = {'Content-Type': 'application/json'}
                if token:
                    headers['Authorization'] = 'Bearer ' + token
                connection.request('POST', '/v1/call',
                                   json.dumps({'operation': operation, 'body': body or {'page': 'demands'}}),
                                   headers)
                response = connection.getresponse()
                result = response.status, json.loads(response.read())
                connection.close()
                return result

            self.assertEqual(request('')[0], 401)
            self.assertEqual(request(alice)[0], 403)
            status, payload = request(admin)
            self.assertEqual(status, 200)
            self.assertEqual(payload['result']['actor'], 'admin')
            supplier = {'name': '示例供应商', 'tax_id': '', 'address': '', 'contact': '', 'phone': ''}
            body = {'page': 'suppliers', 'id': str(uuid4()), 'supplier': supplier}
            self.assertEqual(request(alice, 'procurement.suppliers.create', body)[0], 403)
            self.assertEqual(request(admin, 'procurement.suppliers.create', {**body, 'page': 'demands'})[0], 400)
            status, payload = request(admin, 'procurement.suppliers.create', body)
            self.assertEqual(status, 200)
            update = {**body, 'version': payload['result']['version'],
                      'supplier': {**supplier, 'phone': '0571-00000000'}}
            status, payload = request(admin, 'procurement.suppliers.update', update)
            self.assertEqual(status, 200)
            self.assertEqual(payload['result']['version'], 2)
            conflict = {**update, 'supplier': {**supplier, 'phone': '0571-00000001'}}
            self.assertEqual(request(admin, 'procurement.suppliers.update', conflict)[0], 409)
            snapshot = self.authority.handle('catalog.read', {}, admin)
            row = next(row for row in snapshot['document']['modules'] if row['id'] == 'procurement.suppliers')
            row['status'] = 'disabled'
            self.authority.handle('catalog.save', snapshot, admin)
            self.assertEqual(request(admin, 'procurement.suppliers.list', {'page': 'suppliers'})[0], 403)
            row['status'] = 'enabled'
            current = self.authority.handle('catalog.read', {}, admin)
            self.authority.handle('catalog.save', {**current, 'document': snapshot['document']}, admin)
        finally:
            server.shutdown()
            thread.join(timeout=2)
            server.server_close()


if __name__ == '__main__':
    unittest.main()
