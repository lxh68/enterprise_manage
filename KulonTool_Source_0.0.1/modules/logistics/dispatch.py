"""Trusted in-process boundary for the future P2 shipment service."""
from json import loads
import sqlite3

from core.auth import get_user
from .domain import owner_identity
from .repository import audit, identifier, now, pack
from .validation import cargo_scope, fields, flag, integer, requirement, string, token, local_today, feedback_deadline


class Conflict(ValueError):
    pass


def get(db, table, key):
    return db.execute(f'SELECT * FROM {table} WHERE id = ?', (key,)).fetchone()


def latest(db, inquiry):
    return db.execute('''SELECT * FROM logistics_quote_versions WHERE inquiry_id = ?
        ORDER BY version DESC LIMIT 1''', (inquiry,)).fetchone()


def accepted(db, version):
    return db.execute('''SELECT * FROM logistics_customer_confirmations
        WHERE version_id = ? AND outcome = 'accepted' ''', (version,)).fetchone()


def new_inquiry(db, owner, owner_id, cargo, *, demand_id=None, baseline=None, shipment_order=None, actor=None):
    second_round = bool(demand_id or shipment_order)
    key = identifier()
    created = now()
    serial = db.execute('SELECT COALESCE(MAX(rowid), 0) + 1 FROM logistics_inquiries').fetchone()[0]
    number = f'LQ-{local_today().replace("-", "")}-{serial:06d}'
    db.execute('''INSERT INTO logistics_inquiries
        (id, number, round, owner, owner_id, status, requirement, revision, demand_id, baseline_version, created_at, submitted_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)''',
        (key, number, 2 if second_round else 1, owner, owner_id, 'submitted' if second_round else 'draft', pack(cargo),
         demand_id, baseline, created, created if second_round else ''))
    if shipment_order:
        db.execute('INSERT INTO logistics_inquiry_orders VALUES (?,?)', (key, shipment_order))
    audit(db, key, 'dispatch_triggered' if second_round else 'created', actor or ('system' if demand_id else owner))
    return key


def release_state(db, demand_id):
    demand = get(db, 'logistics_dispatch_demands', demand_id)
    if not demand or not demand['active']:
        return {'allowed': False, 'reasons': ['发货需求不存在或已取消']}
    reasons = []
    if not demand['confirmed']:
        reasons.append('业务员尚未确认发货需求')
    orders = db.execute('SELECT ready FROM logistics_dispatch_orders WHERE demand_id = ?', (demand_id,)).fetchall()
    if not orders or not all(row['ready'] for row in orders):
        reasons.append('本次发货关联订单尚未全部到齐')
    inquiry = db.execute('SELECT * FROM logistics_inquiries WHERE demand_id = ?', (demand_id,)).fetchone()
    if not inquiry or inquiry['status'] == 'cancelled':
        reasons.append('缺少有效的第二轮询价')
        return {'allowed': False, 'reasons': reasons}
    version = latest(db, inquiry['id'])
    if not version:
        reasons.append('最新运输方案及报价版本尚未确定')
        return {'allowed': False, 'reasons': reasons}
    solution, calculation = loads(version['solution']), loads(version['calculation'])
    if inquiry['status'] in ('submitted', 'in_progress') or inquiry['selected_quote'] != version['quote_id']:
        reasons.append('最新运输方案及报价版本尚未确定')
    if feedback_deadline(version['created_at'], solution['valid_until']) < local_today():
        reasons.append('当前运输方案报价已过期')
    if calculation['exception']:
        reasons.append('报价基准待核实')
    if calculation['changed'] == 'increase' and not accepted(db, version['id']):
        reasons.append('客户尚未接受当前版本的运费报价')
    return {'allowed': not reasons, 'reasons': reasons, 'version_id': version['id']}


class DispatchIntegration:
    def __init__(self, repository):
        self.repository = repository

    def receive(self, *, demand_id, owner, actor, cargo, orders, confirmed, revision,
                baseline_inquiry=None, baseline_version=None, active=True):
        """Apply a complete authoritative snapshot from P2 after order and actor verification.

        The external revision orders changes from either source. An identical
        retry returns the existing inquiry. Readiness may regress and blocks
        release immediately. Pass the exact first-round version accepted for
        the whole shipment when there is a verified basis. A cancelled demand
        ID is terminal.
        """
        demand_id = string(demand_id, '发货需求标识', 160, required=True)
        owner = string(owner, '业务员账号', required=True).casefold()
        account = get_user(owner)
        if not account:
            raise ValueError('发货需求的业务员账号不存在')
        owner_id = owner_identity(account)
        actor = string(actor, '来源操作人员', required=True)
        revision = integer(revision, '发货需求版本', 1, 2_147_483_647)
        confirmed, active = flag(confirmed), flag(active)
        cargo = requirement(cargo, complete=True)
        verified = self._orders(orders, cargo['customer_id'])
        baseline = token(baseline_inquiry) if baseline_inquiry is not None else None
        version_id = token(baseline_version) if baseline_version is not None else None
        if version_id and not baseline:
            raise ValueError('原客户报价版本须关联第一轮询价')
        self.repository.migrate()
        try:
            with self.repository.connect(write=True) as db:
                return self._receive(db, demand_id, owner, owner_id, actor, cargo, verified,
                                     confirmed, revision, baseline, version_id, active)
        except sqlite3.IntegrityError as error:
            if 'logistics_dispatch_orders.order_id' in str(error):
                raise Conflict('关联销售订单已处于其他有效发货需求') from None
            raise

    @staticmethod
    def _orders(orders, customer):
        if not customer or not isinstance(orders, (list, tuple)) or not 0 < len(orders) <= 100:
            raise ValueError('发货需求必须包含可靠的客户标识和 1–100 张已核验销售订单')
        rows = {}
        for order in orders:
            fields(order, ('id', 'customer_id', 'ready'))
            number = string(order['id'], '销售订单标识', 160, required=True)
            key = number.casefold()
            actual = string(order['customer_id'], '客户标识', 128, required=True).casefold()
            if actual != customer.casefold():
                raise ValueError('不能合并不同客户的销售订单')
            if key in rows:
                raise ValueError('销售订单不能重复关联')
            rows[key] = (number, actual, flag(order['ready']))
        return rows

    def _receive(self, db, key, owner, owner_id, actor, cargo, orders, confirmed, revision, baseline, version_id, active):
        stored = get(db, 'logistics_dispatch_demands', key)
        inquiry = db.execute('SELECT * FROM logistics_inquiries WHERE demand_id = ?', (key,)).fetchone()
        prior_orders = {row['order_id']: (row['order_number'], row['customer_id'], bool(row['ready'])) for row in db.execute(
            'SELECT * FROM logistics_dispatch_orders WHERE demand_id = ?', (key,))}
        if stored:
            same_scope = (requirement(loads(stored['requirement'])) == cargo and baseline == stored['baseline_inquiry']
                          and version_id == stored['baseline_version']
                          and orders.keys() == prior_orders.keys())
            if (owner_id != stored['owner_id'] or revision < stored['revision']
                    or (not stored['active'] and active) or (inquiry and not same_scope)):
                raise Conflict('发货需求版本、归属或已锁定的运输范围不一致')
            if revision == stored['revision']:
                if not (same_scope and orders == prior_orders and confirmed == stored['confirmed'] and active == stored['active']):
                    raise Conflict('相同发货需求版本包含不同数据')
                return {'inquiry_id': inquiry['id'] if inquiry else None, **release_state(db, key)}
        first = get(db, 'logistics_inquiries', baseline) if baseline else None
        if first and (first['owner_id'] != owner_id or first['round'] != 1):
            raise ValueError('原询价归属或类型无效')
        version = get(db, 'logistics_quote_versions', version_id) if first and version_id else None
        if version and version['inquiry_id'] != first['id']:
            raise ValueError('原客户报价版本与第一轮询价不匹配')
        db.execute('''INSERT INTO logistics_dispatch_demands VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET baseline_inquiry=excluded.baseline_inquiry,
            baseline_version=excluded.baseline_version, requirement=excluded.requirement,
            confirmed=excluded.confirmed, active=excluded.active,
            revision=excluded.revision, updated_at=excluded.updated_at''',
            (key, owner, owner_id, baseline, version_id, pack(cargo), confirmed, active, revision, now()))
        db.execute('DELETE FROM logistics_dispatch_orders WHERE demand_id = ?', (key,))
        db.executemany('INSERT INTO logistics_dispatch_orders VALUES (?, ?, ?, ?, ?, ?)',
                       [(key, order, number, customer, ready, active)
                        for order, (number, customer, ready) in orders.items()])
        inquiry_id = inquiry['id'] if inquiry else None
        if active and not inquiry and confirmed and all(ready for _, _, ready in orders.values()):
            inquiry_id = new_inquiry(db, owner, owner_id, cargo, demand_id=key, baseline=version['id'] if version else None)
            db.executemany('INSERT INTO logistics_inquiry_orders VALUES (?, ?)',
                           [(inquiry_id, number) for number, _, _ in orders.values()])
            if first and version and cargo_scope(loads(first['requirement'])) == cargo_scope(cargo):
                db.execute('''INSERT INTO logistics_attachments
                    SELECT lower(hex(randomblob(16))), ?, kind, CASE WHEN kind = 'product' THEN ? ELSE target_id END,
                    filename, mime, content, 1, actor, created_at
                    FROM logistics_attachments WHERE inquiry_id = ? AND kind IN ('product', 'product_row') AND active = 1''',
                    (inquiry_id, inquiry_id, first['id']))
        if inquiry_id:
            if not active:
                db.execute("UPDATE logistics_inquiries SET status = 'cancelled', revision = revision + 1 WHERE id = ? AND status <> 'cancelled'",
                           (inquiry_id,))
            audit(db, inquiry_id, 'dispatch_sync' if active else 'dispatch_cancelled', actor, internal=True, reference=str(revision))
        return {'inquiry_id': inquiry_id, **release_state(db, key)}

    def release(self, demand_id):
        key = string(demand_id, '发货需求标识', 160, required=True)
        self.repository.migrate()
        with self.repository.connect() as db:
            db.execute('BEGIN')
            return release_state(db, key)
