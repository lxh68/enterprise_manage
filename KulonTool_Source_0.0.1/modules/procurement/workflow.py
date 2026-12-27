"""Transactional purchase, payment, receipt and shipment operations."""
from base64 import b64encode
from collections import defaultdict
from uuid import uuid4
from hashlib import sha256
import json

from .repository import _timestamp
from .access_rules import permits


class WorkflowConflict(ValueError):
    """The operation conflicts with the current state of a purchase."""


def _one(db, sql, params, message):
    row = db.execute(sql, params).fetchone()
    if row is None:
        raise ValueError(message)
    return row


def _sum(db, sql, params):
    return db.execute(sql, params).fetchone()[0] or 0


def _serial(db, table, prefix, date):
    day = date[2:].replace('-', '')
    stem = f'{prefix}-{day}-'
    count = _sum(db, f'SELECT COUNT(*) FROM {table} WHERE id LIKE ?', (stem + '%',))
    return stem + f'{count + 1:03d}'


_REDUCTIONS = """SELECT purchase_no, line_id, SUM(quantity) AS removed
                 FROM procurement_purchase_reductions GROUP BY purchase_no, line_id"""


class PurchaseWorkflow:
    def __init__(self, repository, fetch_order, can_approve=None, can_pay=None, can_purchase=None):
        self.repository = repository
        self.fetch_order = fetch_order
        self.can_approve = can_approve or (lambda _actor: False)
        self.can_pay = can_pay or (lambda _actor: False)
        self.can_purchase = can_purchase or (lambda _actor: False)

    @staticmethod
    def _lookup_request(db, request_id, fingerprint):
        record = db.execute('SELECT fingerprint, result FROM procurement_workflow_requests WHERE id = ?',
                            (request_id,)).fetchone()
        if record is None:
            return None
        if record['fingerprint'] != fingerprint:
            raise WorkflowConflict('请求编号已被使用，请刷新后重新操作')
        return json.loads(record['result'])

    def execute(self, action, request_id, data, actor, *, grants=None):
        self.repository.schema_version()
        now = _timestamp()
        fingerprint_data = data
        if data.get('attachments'):
            fingerprint_data = {**fingerprint_data, 'attachments': [(name, sha256(content).hexdigest())
                                                                    for name, content in data['attachments']]}
        if data.get('photo'):
            name, content = data['photo']
            fingerprint_data = {**fingerprint_data, 'photo': (name, sha256(content).hexdigest())}
        fingerprint = sha256(json.dumps(
            [action, actor, fingerprint_data], ensure_ascii=False, sort_keys=True, separators=(',', ':'),
        ).encode('utf-8')).hexdigest()
        if action in ('create', 'revise_purchase', 'adopt_purchase', 'upload_contract', 'apply_payment') and not self.can_purchase(actor):
            raise WorkflowConflict('当前账号没有采购提交权限')
        if action in ('create', 'revise_purchase'):
            with self.repository.connect() as db:
                previous = self._lookup_request(db, request_id, fingerprint)
                if previous is not None:
                    return previous
            sources = {}
            for order_no in dict.fromkeys(line['orderNo'] for line in data['lines']):
                source = self.fetch_order(order_no)
                if source is None:
                    raise ValueError(f'孚盟未找到销售订单 {order_no}')
                sources[order_no] = source
        with self.repository.connect(write=True) as db:
            previous = self._lookup_request(db, request_id, fingerprint)
            if previous is not None:
                return previous
            if action == 'sign_direct' and db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='logistics_shipments'").fetchone():
                managed = db.execute('''SELECT sh.stage FROM procurement_direct_shipments d
                    JOIN procurement_purchase_line_sources s ON s.purchase_no=d.purchase_no AND s.line_id=d.line_id
                    JOIN logistics_shipments sh ON sh.order_no=s.sales_no WHERE d.id=?''', (data['directNo'],)).fetchone()
                if managed and managed['stage'] == 'handed':
                    raise WorkflowConflict('该订单已交接，请在运输跟踪管理按运单登记签收')
            if action in ('ship', 'direct_ship') and db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='logistics_shipments'").fetchone():
                order = data.get('orderNo')
                if action == 'direct_ship':
                    source = db.execute("""SELECT sales_no FROM procurement_purchase_line_sources
                        WHERE purchase_no=? AND line_id=?""", (data['purchaseNo'], data['lineId'])).fetchone()
                    order = source['sales_no'] if source else None
                if db.execute('SELECT 1 FROM logistics_shipments WHERE order_no=?', (order,)).fetchone():
                    raise WorkflowConflict('该销售订单已由物流安排，请在发货管理中确认整单交接')
            if action in ('create', 'revise_purchase'):
                result = self._create(db, data, actor, now, sources)
            elif action == 'adopt_purchase':
                result = self._adopt_purchase(db, data, actor, now, grants)
            elif action == 'review_purchase':
                result = self._review_purchase(db, data, actor, now, grants)
            elif action == 'upload_contract':
                result = self._upload_contract(db, data, actor, now)
            elif action == 'apply_payment':
                result = self._apply_payment(db, data, actor, now, request_id)
            elif action == 'review_payment':
                result = self._review_payment(db, data, actor, now, grants)
            elif action == 'pay':
                result = self._pay(db, data, actor, now, grants)
            elif action == 'receive':
                result = self._receive(db, data, actor, now)
            elif action == 'direct_ship':
                result = self._direct_ship(db, data, actor, now)
            elif action == 'sign_direct':
                result = self._sign_direct(db, data, actor, now, request_id)
            elif action == 'archive':
                result = self._archive(db, data, actor, now, request_id)
            elif action == 'ship':
                result = self._ship(db, data, actor, now)
            elif action == 'reduce':
                result = self._reduce(db, data, actor, now, request_id)
            else:
                raise ValueError('不支持的采购流程操作')
            db.execute('INSERT INTO procurement_workflow_requests (id, fingerprint, result) VALUES (?, ?, ?)',
                       (request_id, fingerprint, json.dumps(result, ensure_ascii=False)))
        if action == 'receive':
            from .arrival_notices import deliver
            deliver(self.repository, result['id'])
        return result

    def _create(self, db, data, actor, now, sources):
        supplier = _one(db, 'SELECT * FROM procurement_suppliers WHERE id = ?', (data['supplierId'],),
                        '供应商不存在，请重新选择')
        replacing = data.get('purchaseNo', '')
        if replacing:
            prior = self._purchase_review(db, replacing)
            if prior is None or prior['version'] != data['version'] or prior['status'] != 'rejected':
                raise WorkflowConflict('采购单审核状态已变化，请刷新')
            if prior['applicant'].casefold() != actor.casefold():
                raise WorkflowConflict('仅原申请人可修改被驳回的采购单')
            original = _one(db, 'SELECT purchase_date, supplier_id FROM procurement_purchase_orders WHERE id = ?',
                            (replacing,), '采购单不存在')
            if data['date'] != original['purchase_date']:
                raise WorkflowConflict('重新提交时采购日期不能更改')
            if db.execute('SELECT 1 FROM procurement_payments WHERE purchase_no = ?', (replacing,)).fetchone():
                raise WorkflowConflict('已付款采购单不能修改')
        current = {(source['orderNo'], row['id']): row for source in sources.values()
                   for row in source['lines'] if row['quantity'] is not None}
        allocations = defaultdict(int)
        for line in data['lines']:
            key = (sources[line['orderNo']]['orderNo'], line['demandLine'])
            if key not in current:
                raise WorkflowConflict('孚盟商品明细已变化，请刷新销售订单')
            allocations[key] += line['allocatedQuantity']
            if line['arrivalDate'] and line['arrivalDate'] < data['date']:
                raise ValueError('预计到货日期不得早于采购日期')

        for key, quantity in allocations.items():
            allocated = _sum(db, f'''
                SELECT SUM(MIN(s.allocated, l.quantity - COALESCE(r.removed, 0)))
                FROM procurement_purchase_line_sources s
                JOIN procurement_purchase_lines l ON l.purchase_no = s.purchase_no AND l.demand_line = s.line_id
                LEFT JOIN ({_REDUCTIONS}) r ON r.purchase_no = s.purchase_no AND r.line_id = s.line_id
                WHERE s.sales_no = ? AND s.demand_line = ? AND l.active = 1 AND l.purchase_no != ?
            ''', (*key, replacing))
            if allocated + quantity > current[key]['quantity']:
                raise WorkflowConflict(f'{key[0]} 的 {current[key]["model"] or key[1]} 分配数量超过剩余待采购量')

        for source in {item['orderNo']: item for item in sources.values()}.values():
            sales_no = source['orderNo']
            order_lines = {row['id']: row for row in source['lines'] if row['quantity'] is not None}
            old = db.execute('SELECT snapshot FROM procurement_sales_sources WHERE order_no = ?', (sales_no,)).fetchone()
            removed = [line for line in json.loads(old['snapshot'])['lines'] if line['id'] not in order_lines] if old else []
            snapshot = {**source, 'lines': [*order_lines.values(), *removed], 'status': '待采购'}
            db.execute('''
                INSERT INTO procurement_sales_sources (order_no, snapshot, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(order_no) DO UPDATE SET snapshot = excluded.snapshot, updated_at = excluded.updated_at
            ''', (sales_no, json.dumps(snapshot, ensure_ascii=False, allow_nan=False), now))
        if replacing:
            purchase_no = replacing
            version = prior['version'] + 1
            db.execute('''UPDATE procurement_purchase_orders SET sales_no=?, supplier_id=?, supplier=?, supplier_address=?,
                          supplier_contact=?, supplier_phone=?, currency=? WHERE id=?''',
                       (next(iter(sources.values()))['orderNo'], supplier['id'], supplier['name'], supplier['address'],
                        supplier['contact'], supplier['phone'], data['currency'], purchase_no))
            db.execute('UPDATE procurement_purchase_lines SET active=0 WHERE purchase_no=?', (purchase_no,))
            if original['supplier_id'] != supplier['id']:
                db.execute('UPDATE procurement_purchase_attachments SET active=0 WHERE purchase_no=?', (purchase_no,))
            db.execute('''UPDATE procurement_payment_requests SET status='rejected', reviewer=?, reviewed_at=?,
                          decision_note='采购单已修改，原付款申请失效，请重新申请'
                          WHERE purchase_no=? AND status IN ('pending','approved')''', (actor, now, purchase_no))
        else:
            version = 1
            sequence = 1 + _sum(db, 'SELECT MAX(daily_sequence) FROM procurement_purchase_orders WHERE purchase_date = ?',
                                (data['date'],))
            day = data['date'][2:].replace('-', '')
            purchase_no = f'KLPO-{data["buyerCode"]}-{day}{sequence:02d}'
            db.execute('''
                INSERT INTO procurement_purchase_orders (
                    id, sales_no, supplier_id, supplier, supplier_address, supplier_contact, supplier_phone,
                    buyer_code, purchase_date, daily_sequence, currency, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (purchase_no, next(iter(sources.values()))['orderNo'], supplier['id'], supplier['name'], supplier['address'], supplier['contact'],
                  supplier['phone'], data['buyerCode'], data['date'], sequence, data['currency'], actor, now))
        def line_id(index):
            return f'pl-{index}' if version == 1 else f'pl-v{version}-{index}'

        db.executemany('''
            INSERT INTO procurement_purchase_lines (
                purchase_no, demand_line, position, quantity, unit_price_minor, urgent,
                included_tax, tax_confirmed, arrival_date, note
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', [(purchase_no, line_id(i), i, line['quantity'], line['unitPriceMinor'],
               line['urgent'], bool(line['includedTax']), line['includedTax'] is not None,
               line['arrivalDate'], line['note'])
              for i, line in enumerate(data['lines'], 1)])
        db.executemany('''
            INSERT INTO procurement_purchase_line_sources (purchase_no, line_id, sales_no, demand_line, allocated)
            VALUES (?, ?, ?, ?, ?)
        ''', [(purchase_no, line_id(i), sources[line['orderNo']]['orderNo'], line['demandLine'], line['allocatedQuantity'])
              for i, line in enumerate(data['lines'], 1)])
        db.execute('''INSERT INTO procurement_purchase_reviews
                      (purchase_no, version, status, applicant, submitted_at) VALUES (?, ?, 'pending', ?, ?)''',
                   (purchase_no, version, actor, now))
        return {'id': purchase_no, 'message': f'采购单 {purchase_no} 已提交，等待采购审核'}

    def _upload_contract(self, db, data, actor, now):
        number = data['purchaseNo']
        _one(db, 'SELECT id FROM procurement_purchase_orders WHERE id = ?', (number,), '采购单不存在')
        self._require_purchase_approval(db, number)
        if db.execute('SELECT 1 FROM procurement_payments WHERE purchase_no = ?', (number,)).fetchone():
            raise WorkflowConflict('已付款采购单不能修改采购合同附件')
        if db.execute('''SELECT 1 FROM procurement_payment_requests
                         WHERE purchase_no = ? AND status IN ('pending','approved')''', (number,)).fetchone():
            raise WorkflowConflict('该采购单已有待审批或已通过的付款申请，不能修改采购合同附件')
        for file_id in data.get('removedAttachmentIds', []):
            db.execute('UPDATE procurement_purchase_attachments SET active=0 WHERE purchase_no=? AND id=?',
                       (number, file_id))
        current_files = db.execute('''SELECT COUNT(*), COALESCE(SUM(length(content)),0)
                                      FROM procurement_purchase_attachments WHERE purchase_no=? AND active=1''',
                                   (number,)).fetchone()
        new_files = data.get('attachments', [])
        from .schemas import ATTACHMENT_COUNT_LIMIT, ATTACHMENT_TOTAL_LIMIT
        if current_files[0] + len(new_files) < 1:
            raise WorkflowConflict('请至少保留或上传 1 份采购合同附件')
        if (current_files[0] + len(new_files) > ATTACHMENT_COUNT_LIMIT
                or current_files[1] + sum(len(content) for _, content in new_files) > ATTACHMENT_TOTAL_LIMIT):
            raise WorkflowConflict('原附件与新增附件合计超出限额')
        db.executemany('''
            INSERT INTO procurement_purchase_attachments (id, purchase_no, name, content, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', [(str(uuid4()), number, name, content, actor, now)
              for name, content in new_files])
        return {'id': number, 'message': f'采购单 {number} 的采购合同已上传'}

    def _reduce(self, db, data, actor, now, request_id):
        number, line_id = data['purchaseNo'], data['lineId']
        if db.execute('SELECT 1 FROM procurement_payments WHERE purchase_no = ?', (number,)).fetchone():
            raise WorkflowConflict('采购单已付款，请先处理退款或退货')
        if db.execute('''SELECT 1 FROM procurement_payment_requests
                       WHERE purchase_no = ? AND status IN ('pending','approved')''', (number,)).fetchone():
            raise WorkflowConflict('采购单已有待审批或已通过的付款申请，不能减量或取消')
        if self._purchase_review(db, number) is not None:
            raise WorkflowConflict('已提交审核的采购单不能减量或取消')
        line = _one(db, 'SELECT quantity FROM procurement_purchase_lines WHERE purchase_no = ? AND demand_line = ?',
                    (number, line_id), '采购商品不存在')
        released = _sum(db, 'SELECT SUM(quantity) FROM procurement_purchase_reductions WHERE purchase_no = ? AND line_id = ?',
                        (number, line_id))
        if data['quantity'] > line['quantity'] - released:
            raise WorkflowConflict('减少数量超过该商品剩余采购量')
        db.execute('''
            INSERT INTO procurement_purchase_reductions (id, purchase_no, line_id, quantity, reason, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (request_id, number, line_id, data['quantity'], data['reason'], actor, now))
        return {'id': number, 'message': f'已减少采购单 {number} 的采购数量'}

    @staticmethod
    def _payable_amount(db, number):
        amount = _sum(db, f'''
            SELECT SUM((l.quantity - COALESCE(r.removed, 0)) * l.unit_price_minor)
            FROM procurement_purchase_lines l
            LEFT JOIN ({_REDUCTIONS}) r ON r.purchase_no = l.purchase_no AND r.line_id = l.demand_line
            WHERE l.purchase_no = ? AND l.active = 1
        ''', (number,))
        return amount

    @staticmethod
    def _purchase_review(db, number):
        return db.execute('''SELECT * FROM procurement_purchase_reviews WHERE purchase_no=?
                             ORDER BY version DESC LIMIT 1''', (number,)).fetchone()

    def _require_purchase_approval(self, db, number):
        row = self._purchase_review(db, number)
        if row is None or row['status'] != 'approved':
            raise WorkflowConflict('采购订单须先审核通过')

    def _adopt_purchase(self, db, data, actor, now, grants=None):
        number = data['purchaseNo']
        row = self._purchase_review(db, number)
        if row is None or not row['legacy'] or row['status'] == 'approved' or self.can_purchase(row['applicant']):
            raise WorkflowConflict('该采购单不能接手')
        if (self.can_approve(actor) if grants is None else
            any(rule['action'] in ('review_purchase', 'review_payment') for rule in grants)):
            raise WorkflowConflict('审核账号不能接手历史采购申请')
        db.execute('''INSERT INTO procurement_purchase_reviews
                      (purchase_no, version, status, applicant, submitted_at, reviewer, reviewed_at, note)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                   (number, row['version'] + 1, row['status'], actor, now, row['reviewer'], row['reviewed_at'], row['note']))
        db.execute('''UPDATE procurement_payment_requests SET applicant=?
                      WHERE purchase_no=? AND status='pending' AND original_applicant != '' AND applicant=original_applicant''',
                   (actor, number))
        return {'id': number, 'message': '已接手历史采购单，可以修改并重提' if row['status'] == 'rejected' else '已接手历史采购单，等待老板审核'}

    def _review_purchase(self, db, data, actor, now, grants=None):
        if grants is None and not self.can_approve(actor):
            raise WorkflowConflict('当前账号没有采购审核权限')
        number = data['purchaseNo']
        row = self._purchase_review(db, number)
        if row is None or row['version'] != data['version'] or row['status'] != 'pending':
            raise WorkflowConflict('采购单审核状态已变化，请刷新')
        if row['applicant'].casefold() == actor.casefold():
            raise WorkflowConflict('申请人不能审核自己的采购单')
        if grants is not None:
            order = _one(db, 'SELECT currency FROM procurement_purchase_orders WHERE id = ?', (number,), '采购单不存在')
            if not permits(grants, 'review_purchase', order['currency'], self._payable_amount(db, number)):
                raise WorkflowConflict('当前账号没有此币种及金额范围的采购单审批权限')
        db.execute('''UPDATE procurement_purchase_reviews SET status=?, reviewer=?, reviewed_at=?, note=?
                      WHERE purchase_no=? AND version=?''',
                   (data['decision'], actor, now, data['note'], number, row['version']))
        return {'id': number, 'message': '采购审核通过' if data['decision'] == 'approved' else '采购审核已驳回'}

    def _apply_payment(self, db, data, actor, now, request_id):
        number = data['purchaseNo']
        self._require_purchase_approval(db, number)
        order = _one(db, 'SELECT currency FROM procurement_purchase_orders WHERE id = ?', (number,), '采购单不存在')
        if not db.execute('SELECT 1 FROM procurement_purchase_attachments WHERE purchase_no = ? AND active = 1',
                          (number,)).fetchone():
            raise WorkflowConflict('请先上传采购合同附件后再申请付款')
        if db.execute('SELECT 1 FROM procurement_payments WHERE purchase_no = ?', (number,)).fetchone():
            raise WorkflowConflict('该采购单已登记全款')
        if db.execute('''SELECT 1 FROM procurement_payment_requests
                         WHERE purchase_no = ? AND status IN ('pending','approved')''', (number,)).fetchone():
            raise WorkflowConflict('该采购单已有生效的付款申请')
        amount = self._payable_amount(db, number)
        if amount <= 0:
            raise WorkflowConflict('该采购单已取消')
        db.execute('''INSERT INTO procurement_payment_requests
                      (id, purchase_no, amount_minor, currency, status, applicant, applied_at, note,
                       supplier_bank_account, payer_bank_account, bank_memo, requested_method)
                      VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?)''',
                   (request_id, number, amount, order['currency'], actor, now, data['note'],
                    data['supplierBankAccount'], data['payerBankAccount'], data['bankMemo'], data.get('requestedMethod', '')))
        return {'id': 'PAY-' + number, 'message': '付款申请已提交，等待老板审批'}

    def _review_payment(self, db, data, actor, now, grants=None):
        if grants is None and not self.can_approve(actor):
            raise WorkflowConflict('当前账号没有付款审批权限')
        number = data['purchaseNo']
        self._require_purchase_approval(db, number)
        row = _one(db, '''SELECT id, applicant, status, amount_minor, currency, supplier_bank_account, payer_bank_account
                          FROM procurement_payment_requests
                          WHERE id = ? AND purchase_no = ?''',
                   (data['applicationId'], number), '付款申请不存在')
        if row['applicant'].strip().casefold() == actor.strip().casefold():
            raise WorkflowConflict('申请人不能审批自己的付款申请')
        if row['status'] != 'pending':
            raise WorkflowConflict('该付款申请已处理，请刷新')
        if grants is not None and not permits(grants, 'review_payment', row['currency'], row['amount_minor']):
            raise WorkflowConflict('当前账号没有此币种及金额范围的付款审批权限')
        if data['decision'] == 'approved':
            if not row['supplier_bank_account']:
                raise WorkflowConflict('付款申请缺少供应商开户行及账号，请驳回并补齐后重新提交')
            if self._payable_amount(db, number) != row['amount_minor']:
                raise WorkflowConflict('应付金额已变化，请驳回并重新申请')
        db.execute('''UPDATE procurement_payment_requests SET status = ?, reviewer = ?, reviewed_at = ?, decision_note = ?
                      WHERE id = ?''', (data['decision'], actor, now, data['note'], row['id']))
        return {'id': 'PAY-' + number, 'message': '付款申请已通过，可以登记全款'
                if data['decision'] == 'approved' else '付款申请已驳回'}

    def _pay(self, db, data, actor, now, grants=None):
        application_id = data.get('applicationId')
        if grants is None and not (self.can_pay(actor) or (application_id and self.can_approve(actor))):
            raise WorkflowConflict('只有付款审批人或财务账号可以登记实际付款')
        number = data['purchaseNo']
        self._require_purchase_approval(db, number)
        order = _one(db, 'SELECT purchase_date FROM procurement_purchase_orders WHERE id = ?', (number,),
                     '采购单不存在')
        if data['date'] < order['purchase_date']:
            raise ValueError('付款日期不得早于采购日期')
        if db.execute('SELECT 1 FROM procurement_payments WHERE purchase_no = ?', (number,)).fetchone():
            raise WorkflowConflict('该采购单已登记全款')
        amount = self._payable_amount(db, number)
        if amount <= 0:
            raise WorkflowConflict('该采购单已取消')
        approved = db.execute('''SELECT id, amount_minor, currency, reviewer FROM procurement_payment_requests
                                 WHERE purchase_no = ? AND status = 'approved' ''', (number,)).fetchone()
        if approved is None:
            raise WorkflowConflict('付款申请须经老板审批通过后才能登记全款')
        if application_id and approved['id'] != application_id:
            raise WorkflowConflict('已批准的付款申请发生变更，请刷新后重新核对')
        if approved['amount_minor'] != amount:
            raise WorkflowConflict('应付金额与批准金额不一致')
        if grants is not None:
            if not permits(grants, 'pay', approved['currency'], amount):
                raise WorkflowConflict('当前账号没有此币种及金额范围的付款登记权限')
            if approved['reviewer'].strip().casefold() == actor.strip().casefold():
                raise WorkflowConflict('本笔付款的审批人不能登记该笔付款')
        db.execute('''
            INSERT INTO procurement_payments (purchase_no, amount_minor, paid_at, method, voucher, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (number, amount, data['date'], data['method'], data['voucher'], actor, now))
        payment_no = 'PAY-' + number
        return {'id': payment_no, 'message': f'已登记全款 {payment_no}'}

    def _receive(self, db, data, actor, now):
        number, line = data['purchaseNo'], data['lineId']
        # Earlier desktop builds send the demand ID for a single matching line.
        if not db.execute('SELECT 1 FROM procurement_purchase_lines WHERE purchase_no = ? AND demand_line = ? AND active=1',
                          (number, line)).fetchone():
            alternatives = db.execute('''
                SELECT s.line_id FROM procurement_purchase_line_sources s
                JOIN procurement_purchase_lines l ON l.purchase_no=s.purchase_no AND l.demand_line=s.line_id
                WHERE s.purchase_no = ? AND s.demand_line = ? AND l.active=1
            ''', (number, line)).fetchall()
            if len(alternatives) == 1:
                line = alternatives[0]['line_id']
        planned = self._paid_line(db, number, line)
        if data['date'] < planned['paid_at']:
            raise ValueError('到货日期不得早于付款日期')
        if data['arrived'] > planned['quantity'] - self._delivered_on_line(db, number, line):
            raise WorkflowConflict('到货数量超过待入库数量')
        if data['accepted'] > data['arrived']:
            raise ValueError('合格数量不得超过到货数量')
        receipt = _serial(db, 'procurement_receipts', 'GR', data['date'])
        db.execute('''
            INSERT INTO procurement_receipts (
                id, purchase_no, demand_line, received_at, warehouse, receiver, arrived, accepted, created_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (receipt, number, line, data['date'], data['warehouse'], data['receiver'],
              data['arrived'], data['accepted'], actor, now))
        photo_name, photo_bytes = data['photo']
        db.execute('''
            INSERT INTO procurement_delivery_photos (id, batch_type, batch_id, name, content, created_by, created_at)
            VALUES (?, 'receipt', ?, ?, ?, ?, ?)
        ''', (str(uuid4()), receipt, photo_name, photo_bytes, actor, now))
        if data['warehouse'].strip() in ('杭州仓', '杭州仓库'):
            source = db.execute('SELECT snapshot FROM procurement_sales_sources WHERE order_no=?',
                                (planned['sales_no'],)).fetchone()
            order = json.loads(source['snapshot'])
            model = next((item.get('model') for item in order['lines'] if item['id'] == planned['demand_line']), '')
            text = (f"杭州仓到货：销售单 {planned['sales_no']}，采购单 {number}，"
                    f"{model or planned['demand_line']} 到货 {data['arrived']}，日期 {data['date']}。")
            db.execute('''INSERT INTO procurement_arrival_notices(receipt_id,message_key,salesperson,text)
                          VALUES (?,?,?,?)''', (receipt, str(uuid4()), order.get('salesperson') or '', text))
        return {'id': receipt, 'message': f'已登记到货批次 {receipt}'}

    @staticmethod
    def _paid_line(db, number, line):
        planned = _one(db, f'''
            SELECT l.quantity - COALESCE(r.removed, 0) AS quantity, p.paid_at, s.sales_no, s.demand_line, s.allocated
            FROM procurement_purchase_lines l
            JOIN procurement_purchase_line_sources s ON s.purchase_no = l.purchase_no AND s.line_id = l.demand_line
            LEFT JOIN procurement_payments p ON p.purchase_no = l.purchase_no
            LEFT JOIN ({_REDUCTIONS}) r ON r.purchase_no = l.purchase_no AND r.line_id = l.demand_line
            WHERE l.purchase_no = ? AND l.demand_line = ? AND l.active = 1
        ''', (number, line), '采购商品不存在')
        if planned['paid_at'] is None:
            raise WorkflowConflict('请先完成全款登记')
        return planned

    @staticmethod
    def _delivered_on_line(db, number, line):
        return _sum(db, '''
            SELECT SUM(quantity) FROM (
                SELECT accepted AS quantity FROM procurement_receipts WHERE purchase_no = ? AND demand_line = ?
                UNION ALL
                SELECT quantity FROM procurement_direct_shipments WHERE purchase_no = ? AND line_id = ?
            )
        ''', (number, line, number, line))

    @staticmethod
    def _direct_quantity_for_sale(db, number, line):
        return _sum(db, '''
            SELECT SUM(d.quantity) FROM procurement_direct_shipments d
            JOIN procurement_purchase_line_sources s ON s.purchase_no = d.purchase_no AND s.line_id = d.line_id
            WHERE s.sales_no = ? AND s.demand_line = ?
        ''', (number, line))

    @staticmethod
    def _sales_quantity(db, number, line):
        row = _one(db, 'SELECT snapshot FROM procurement_sales_sources WHERE order_no = ?', (number,),
                   '销售订单尚未关联采购需求')
        demand = next((item for item in json.loads(row['snapshot'])['lines'] if item['id'] == line), None)
        if demand is None:
            raise ValueError('销售订单商品不存在')
        return demand['quantity']

    def _direct_ship(self, db, data, actor, now):
        number, line = data['purchaseNo'], data['lineId']
        planned = self._paid_line(db, number, line)
        if data['date'] < planned['paid_at']:
            raise ValueError('发货日期不得早于付款日期')
        remaining = min(planned['quantity'], planned['allocated']) - self._delivered_on_line(db, number, line)
        sale = (planned['sales_no'], planned['demand_line'])
        warehouse_shipped = _sum(db, 'SELECT SUM(quantity) FROM procurement_shipments WHERE sales_no = ? AND demand_line = ?', sale)
        sales_remaining = self._sales_quantity(db, *sale) - warehouse_shipped - self._direct_quantity_for_sale(db, *sale)
        if data['quantity'] > min(remaining, sales_remaining):
            raise WorkflowConflict('直发数量超过采购商品可直发余量或销售需求')
        shipment = _serial(db, 'procurement_direct_shipments', 'DS', data['date'])
        db.execute('''
            INSERT INTO procurement_direct_shipments (id, purchase_no, line_id, ship_date, tracking_no, quantity, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (shipment, number, line, data['date'], data['trackingNo'], data['quantity'], actor, now))
        photo_name, photo_bytes = data['photo']
        db.execute('''
            INSERT INTO procurement_delivery_photos (id, batch_type, batch_id, name, content, created_by, created_at)
            VALUES (?, 'direct', ?, ?, ?, ?, ?)
        ''', (str(uuid4()), shipment, photo_name, photo_bytes, actor, now))
        return {'id': shipment, 'message': f'已登记直发批次 {shipment}，等待客户签收'}

    def _sign_direct(self, db, data, actor, now, request_id):
        shipment = data['directNo']
        row = _one(db, 'SELECT ship_date, quantity FROM procurement_direct_shipments WHERE id = ?', (shipment,), '直发批次不存在')
        if data['date'] < row['ship_date']:
            raise ValueError('签收日期不得早于发货日期')
        signed = _sum(db, 'SELECT SUM(quantity) FROM procurement_direct_signatures WHERE shipment_id = ?', (shipment,))
        if data['quantity'] > row['quantity'] - signed:
            raise WorkflowConflict('签收数量超过该批次待签收数量')
        db.execute('''
            INSERT INTO procurement_direct_signatures (id, shipment_id, signed_date, signer, quantity, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (request_id, shipment, data['date'], data['signer'], data['quantity'], actor, now))
        return {'id': shipment, 'message': f'已登记 {shipment} 的客户签收 {data["quantity"]} 件'}

    def _archive(self, db, data, actor, now, request_id):
        receipt = data['receiptNo']
        row = _one(db, 'SELECT accepted FROM procurement_receipts WHERE id = ?', (receipt,), '到货批次不存在')
        archived = _sum(db, 'SELECT SUM(quantity) FROM procurement_receipt_archives WHERE receipt_id = ?', (receipt,))
        if data['quantity'] > row['accepted'] - archived:
            raise WorkflowConflict('归档数量超过该批次剩余合格数量')
        db.execute('''
            INSERT INTO procurement_receipt_archives (id, receipt_id, quantity, created_by, created_at)
            VALUES (?, ?, ?, ?, ?)
        ''', (request_id, receipt, data['quantity'], actor, now))
        return {'id': receipt, 'message': f'已归档 {receipt} 的 {data["quantity"]} 件'}

    def _ship(self, db, data, actor, now, *, confirmed_quantity=None):
        number, line = data['orderNo'], data['lineId']
        demand_quantity = available = confirmed_quantity
        if confirmed_quantity is None:
            demand_quantity = self._sales_quantity(db, number, line)
            available = _sum(db, '''
                SELECT SUM(MIN(s.allocated, COALESCE((
                    SELECT SUM(r.accepted) FROM procurement_receipts r
                    WHERE r.purchase_no = s.purchase_no AND r.demand_line = s.line_id AND r.received_at <= ?
                ), 0)))
                FROM procurement_purchase_line_sources s WHERE s.sales_no = ? AND s.demand_line = ?
            ''', (data['date'], number, line))
        shipped = _sum(db, 'SELECT SUM(quantity) FROM procurement_shipments WHERE sales_no = ? AND demand_line = ?',
                       (number, line))
        if shipped + data['quantity'] > min(available, demand_quantity - self._direct_quantity_for_sale(db, number, line)):
            raise WorkflowConflict('出库数量超过该日期的合格入库余量或销售需求')
        shipment = _serial(db, 'procurement_shipments', 'OUT', data['date'])
        db.execute('''
            INSERT INTO procurement_shipments (id, sales_no, demand_line, ship_date, reference, quantity, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (shipment, number, line, data['date'], data['reference'], data['quantity'], actor, now))
        return {'id': shipment, 'message': f'已登记出库 {shipment}'}

    def attachment_bytes(self, purchase_no, attachment_id, actor='', grants=None):
        self.repository.schema_version()
        with self.repository.connect() as db:
            if grants is not None and not self.can_purchase(actor):
                order = _one(db, 'SELECT currency FROM procurement_purchase_orders WHERE id=?', (purchase_no,), '采购单不存在')
                payment = db.execute('''SELECT currency, amount_minor, status FROM procurement_payment_requests
                    WHERE purchase_no=? ORDER BY rowid DESC LIMIT 1''', (purchase_no,)).fetchone()
                amount = self._payable_amount(db, purchase_no)
                if not (permits(grants, 'review_purchase', order['currency'], amount) or
                        (payment and (permits(grants, 'review_payment', payment['currency'], payment['amount_minor']) or
                         (payment['status'] == 'approved' and permits(grants, 'pay', payment['currency'], payment['amount_minor']))))):
                    raise WorkflowConflict('当前账号无权查看该采购单附件')
            row = _one(db, '''SELECT name, content FROM procurement_purchase_attachments
                              WHERE id = ? AND purchase_no = ? AND active = 1''',
                       (attachment_id, purchase_no), '采购单附件不存在')
            return row['name'], row['content']

    def attachment(self, purchase_no, attachment_id, actor='', grants=None):
        name, content = self.attachment_bytes(purchase_no, attachment_id, actor, grants)
        return {'name': name, 'content': b64encode(content).decode('ascii')}

    def delivery_photo_bytes(self, batch_id, photo_id):
        self.repository.schema_version()
        with self.repository.connect() as db:
            row = _one(db, '''SELECT name, content FROM procurement_delivery_photos
                              WHERE id = ? AND batch_id = ?''',
                       (photo_id, batch_id), '交付凭证照片不存在')
            return row['name'], row['content']

    def delivery_photo(self, batch_id, photo_id):
        name, content = self.delivery_photo_bytes(batch_id, photo_id)
        return {'name': name, 'content': b64encode(content).decode('ascii')}

    def snapshot(self, known_revision=None, *, actor='', grants=None):
        self.repository.schema_version()
        with self.repository.connect() as db:
            db.execute('BEGIN')
            revision = _sum(db, 'SELECT MAX(rowid) FROM procurement_workflow_requests', ())
            if known_revision == revision and grants is None:
                return {'revision': revision, 'state': None}
            lines = defaultdict(list)
            for row in db.execute(f'''
                SELECT l.*, s.sales_no, s.demand_line AS source_line, s.allocated, COALESCE(r.removed, 0) AS removed
                FROM procurement_purchase_lines l
                JOIN procurement_purchase_line_sources s ON s.purchase_no = l.purchase_no AND s.line_id = l.demand_line
                LEFT JOIN ({_REDUCTIONS}) r ON r.purchase_no = l.purchase_no AND r.line_id = l.demand_line
                WHERE l.active = 1
                ORDER BY l.position
            '''):
                quantity = row['quantity'] - row['removed']
                lines[row['purchase_no']].append({
                    'id': row['demand_line'], 'orderNo': row['sales_no'], 'demandLine': row['source_line'],
                    'quantity': quantity, 'allocatedQuantity': min(quantity, row['allocated']),
                    'reducedQuantity': row['removed'],
                    'unitPrice': row['unit_price_minor'] / 100, 'urgent': bool(row['urgent']),
                    'includedTax': bool(row['included_tax']) if row['tax_confirmed'] else None,
                    'arrivalDate': row['arrival_date'], 'note': row['note'],
                })
            attachments = defaultdict(list)
            for row in db.execute("""SELECT id, purchase_no, name, length(content) AS size
                                      FROM procurement_purchase_attachments WHERE active=1 ORDER BY rowid"""):
                attachments[row['purchase_no']].append({'id': row['id'], 'name': row['name'], 'size': row['size']})
            payment_requests = {}
            payment_access = {}
            can_approve = bool(actor) and self.can_approve(actor)
            can_pay = bool(actor) and self.can_pay(actor)
            viewer = actor.strip().casefold()
            for row in db.execute('''SELECT pr.* FROM procurement_payment_requests pr
                                     JOIN (SELECT MAX(rowid) AS last_row FROM procurement_payment_requests
                                           GROUP BY purchase_no) latest ON latest.last_row = pr.rowid'''):
                review_allowed = can_approve
                pay_allowed = can_pay
                if grants is not None:
                    review_allowed = permits(grants, 'review_payment', row['currency'], row['amount_minor'])
                    pay_allowed = row['status'] == 'approved' and permits(grants, 'pay', row['currency'], row['amount_minor'])
                    payment_access[row['purchase_no']] = {
                        'review_payment': review_allowed and viewer != row['applicant'].strip().casefold(),
                        'pay': pay_allowed and viewer != row['reviewer'].strip().casefold(),
                    }
                private_details = review_allowed or (pay_allowed and row['status'] == 'approved') or (
                    bool(viewer) and viewer == row['applicant'].strip().casefold())
                payment_requests[row['purchase_no']] = {
                    'id': row['id'], 'status': row['status'], 'applicant': row['applicant'], 'appliedAt': row['applied_at'],
                    'requestedMethod': row['requested_method'],
                    'note': row['note'] if private_details else '', 'reviewer': row['reviewer'], 'reviewedAt': row['reviewed_at'],
                    'decisionNote': row['decision_note'], 'amount': row['amount_minor'] / 100, 'currency': row['currency'],
                }
                if private_details:
                    payment_requests[row['purchase_no']].update(
                        supplierBankAccount=row['supplier_bank_account'], payerBankAccount=row['payer_bank_account'],
                        bankMemo=row['bank_memo'],
                    )
            reviews = {row['purchase_no']: {
                'version': row['version'], 'status': row['status'], 'applicant': row['applicant'],
                'needsBuyer': bool(row['legacy'] and not self.can_purchase(row['applicant'])),
                'submittedAt': row['submitted_at'], 'reviewer': row['reviewer'],
                'reviewedAt': row['reviewed_at'], 'note': row['note'],
            } for row in db.execute('''SELECT r.* FROM procurement_purchase_reviews r
                JOIN (SELECT purchase_no, MAX(version) AS version FROM procurement_purchase_reviews GROUP BY purchase_no) x
                ON x.purchase_no=r.purchase_no AND x.version=r.version''')}
            lists = [{
                'id': row['id'], 'purchaseReview': reviews.get(row['id']), 'supplierId': row['supplier_id'],
                'buyerCode': row['buyer_code'], 'supplier': row['supplier'], 'supplierAddress': row['supplier_address'],
                'supplierContact': row['supplier_contact'], 'supplierPhone': row['supplier_phone'],
                'confirmedAt': row['purchase_date'], 'paymentNo': 'PAY-' + row['id'], 'paidAt': row['paid_at'] or '',
                'paymentMethod': row['method'] or '', 'voucher': row['voucher'] or '', 'currency': row['currency'],
                'paymentRequest': payment_requests.get(row['id']), 'lines': lines[row['id']], 'attachments': attachments[row['id']],
            } for row in db.execute('''
                SELECT o.*, p.paid_at, p.method, p.voucher FROM procurement_purchase_orders o
                LEFT JOIN procurement_payments p ON p.purchase_no = o.id
                ORDER BY o.purchase_date DESC, o.daily_sequence DESC
            ''')]
            if grants is not None:
                for order in lists:
                    number = order['id']
                    order['access'] = {
                        'review_purchase': permits(grants, 'review_purchase', order['currency'], self._payable_amount(db, number))
                        and viewer != (reviews.get(number) or {}).get('applicant', '').strip().casefold(),
                        **payment_access.get(number, {'review_payment': False, 'pay': False}),
                    }
            delivery_photos = {}
            for row in db.execute('''SELECT id, batch_type, batch_id, name, length(content) AS size
                                     FROM procurement_delivery_photos ORDER BY rowid'''):
                delivery_photos[(row['batch_type'], row['batch_id'])] = {
                    'id': row['id'], 'name': row['name'], 'size': row['size'],
                }
            receipts = []
            received = defaultdict(int)
            for row in db.execute('''
                SELECT r.*, s.sales_no, s.demand_line AS source_line, s.allocated, COALESCE(a.archived, 0) AS archived
                FROM procurement_receipts r
                JOIN procurement_purchase_line_sources s ON s.purchase_no = r.purchase_no AND s.line_id = r.demand_line
                LEFT JOIN (SELECT receipt_id, SUM(quantity) AS archived FROM procurement_receipt_archives
                           GROUP BY receipt_id) a ON a.receipt_id = r.id
                ORDER BY r.received_at, r.rowid
            '''):
                key = (row['purchase_no'], row['demand_line'])
                to_order = min(row['accepted'], max(0, row['allocated'] - received[key]))
                received[key] += row['accepted']
                receipts.append({
                    'id': row['id'], 'purchaseNo': row['purchase_no'], 'lineId': row['demand_line'],
                    'orderNo': row['sales_no'], 'demandLine': row['source_line'],
                    'date': row['received_at'], 'warehouse': row['warehouse'], 'receiver': row['receiver'],
                    'arrived': row['arrived'], 'accepted': row['accepted'], 'sourceAccepted': to_order,
                    'archived': row['archived'], 'photo': delivery_photos.get(('receipt', row['id'])),
                })
            receipts.reverse()
            signatures = defaultdict(list)
            for row in db.execute('SELECT * FROM procurement_direct_signatures ORDER BY signed_date DESC, rowid DESC'):
                signatures[row['shipment_id']].append({
                    'id': row['id'], 'date': row['signed_date'], 'signer': row['signer'], 'quantity': row['quantity'],
                })
            direct_shipments = []
            for row in db.execute('''
                SELECT d.*, s.sales_no, s.demand_line FROM procurement_direct_shipments d
                JOIN procurement_purchase_line_sources s ON s.purchase_no = d.purchase_no AND s.line_id = d.line_id
                ORDER BY d.ship_date DESC, d.rowid DESC
            '''):
                events = signatures[row['id']]
                direct_shipments.append({
                    'id': row['id'], 'purchaseNo': row['purchase_no'], 'lineId': row['line_id'],
                    'orderNo': row['sales_no'], 'demandLine': row['demand_line'],
                    'date': row['ship_date'], 'trackingNo': row['tracking_no'], 'quantity': row['quantity'],
                    'signed': sum(event['quantity'] for event in events), 'signatures': events,
                    'photo': delivery_photos.get(('direct', row['id'])),
                })
            shipments = [{
                'id': row['id'], 'orderNo': row['sales_no'], 'demandLine': row['demand_line'],
                'date': row['ship_date'], 'quantity': row['quantity'], 'reference': row['reference'],
            } for row in db.execute('SELECT * FROM procurement_shipments ORDER BY ship_date DESC, id DESC')]
            orders = [json.loads(row['snapshot']) for row in db.execute(
                'SELECT snapshot FROM procurement_sales_sources ORDER BY updated_at DESC, order_no')]
        return {'revision': revision, 'state': {
            'lists': lists, 'receipts': receipts, 'shipments': shipments, 'directShipments': direct_shipments,
            'sourceOrders': orders, 'suppliers': [],
        }}
