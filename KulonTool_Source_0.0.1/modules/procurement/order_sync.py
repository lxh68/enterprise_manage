"""Scheduled admission of approved Fumeng sales orders to procurement."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import logging
from threading import Event, Thread

from .integrations import SalesOrderQueryError

CHINA = timezone(timedelta(hours=8))
LAUNCH = datetime(2026, 12, 2, tzinfo=CHINA)
RETIRED = {'KL-ZYY-261111-DEI', 'KL-ZYY-261117-DEL', 'KL-YJ-261029-NV'}
LOG = logging.getLogger(__name__)


def latest_slot(now):
    if now < LAUNCH:
        return None
    day = now.astimezone(CHINA).replace(hour=0, minute=0, second=0, microsecond=0)
    for slot in (day + timedelta(hours=15, minutes=30), day + timedelta(hours=11)):
        if now >= slot:
            return slot
    return LAUNCH if day == LAUNCH else day - timedelta(hours=8, minutes=30)


def approved(row):
    converted = row.get('_convert') or {}
    state = converted.get('auditState') or row.get('auditState')
    if state is None or state == '':
        raise SalesOrderQueryError('孚盟销售订单缺少单据状态')
    return str(state).strip() in ('审核通过', '3')


class OrderImport:
    def __init__(self, repository, source):
        self.repo = repository
        self.source = source

    def get(self, number):
        self.repo.schema_version()
        with self.repo.connect() as db:
            row = db.execute('SELECT document FROM procurement_import_orders WHERE order_no=?', (number,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_orders(self, query, offset, limit):
        self.repo.schema_version()
        where = ' WHERE order_no=?' if query else ''
        args = (query,) if query else ()
        with self.repo.connect() as db:
            db.execute('BEGIN')
            if datetime.now(CHINA) >= LAUNCH + timedelta(hours=11):
                if db.execute('SELECT slot FROM procurement_import_clock').fetchone() is None:
                    raise SalesOrderQueryError('尚未取得上线零点基线，采购需求同步未启动')
            total = db.execute('SELECT count(*) FROM procurement_import_orders' + where, args).fetchone()[0]
            items = db.execute('SELECT order_no AS orderNo, customer, salesperson, delivery_date AS deliveryDate '
                               'FROM procurement_import_orders' + where + ' ORDER BY order_no LIMIT ? OFFSET ?',
                               (*args, limit, offset))
            return {'items': [dict(row) for row in items], 'total': total}

    def sync(self, now):
        slot = latest_slot(now)
        if slot is None:
            return
        self.repo.schema_version()
        stamp = slot.isoformat()
        with self.repo.connect() as db:
            previous = db.execute('SELECT slot FROM procurement_import_clock').fetchone()
            if previous and previous[0] >= stamp:
                return
            if not previous and now >= LAUNCH + timedelta(minutes=1):
                raise SalesOrderQueryError('缺少上线零点基线，请从上线时的已审核单号恢复')
            baseline = {r[0] for r in db.execute('SELECT order_no FROM procurement_import_baseline')}
        source = self.source()
        rows, message = source.client.sales_order_headers()
        if rows is None:
            raise SalesOrderQueryError(message)
        heads = {}
        for row in rows:
            if approved(row):
                number = str(row.get('billCode') or '').strip().upper()
                if not number:
                    raise SalesOrderQueryError('已审核的销售订单缺少订单编号')
                if number not in RETIRED:
                    heads[number] = row

        baseline = set(heads) if previous is None else baseline.intersection(heads)
        documents = []
        for number in sorted(heads.keys() - baseline):
            # Read the complete header for attachments and recheck state before reading lines.
            head = source._head(number)
            if head is None:
                raise SalesOrderQueryError('孚盟销售订单明细暂不可读')
            if not approved(head):
                continue
            order = source.project_order(head)
            documents.append((order['orderNo'], order['customer'], order['salesperson'], order['deliveryDate'],
                              json.dumps(order, ensure_ascii=False, sort_keys=True)))

        with self.repo.connect(write=True) as db:
            current = db.execute('SELECT slot FROM procurement_import_clock').fetchone()
            if (current and current[0]) != (previous and previous[0]):
                return
            db.execute('DELETE FROM procurement_import_baseline')
            db.executemany('INSERT INTO procurement_import_baseline VALUES (?)', ((n,) for n in baseline))
            db.execute('CREATE TEMP TABLE active_orders (number TEXT PRIMARY KEY COLLATE NOCASE)')
            db.executemany('INSERT INTO active_orders VALUES (?)', ((doc[0],) for doc in documents))
            db.execute('DELETE FROM procurement_import_orders WHERE order_no NOT IN (SELECT number FROM active_orders)')
            db.executemany("""INSERT INTO procurement_import_orders VALUES (?,?,?,?,?)
                ON CONFLICT(order_no) DO UPDATE SET customer=excluded.customer, salesperson=excluded.salesperson,
                delivery_date=excluded.delivery_date, document=excluded.document WHERE document<>excluded.document""", documents)
            db.execute('INSERT OR REPLACE INTO procurement_import_clock VALUES (1,?)', (stamp,))


@contextmanager
def scheduled_order_import(backend):
    stop = Event()

    def run():
        completed = None
        while not stop.is_set():
            now = datetime.now(CHINA)
            slot = latest_slot(now)
            if slot and slot != completed:
                try:
                    backend.order_import.sync(now)
                    completed = slot
                except SalesOrderQueryError as error:
                    LOG.warning('采购订单同步未完成：%s', error)
                    stop.wait(30 if slot == LAUNCH else 60)
                    continue
                except Exception as error:
                    LOG.error('采购订单同步未完成 (%s)', type(error).__name__)
                    stop.wait(30 if slot == LAUNCH else 60)
                    continue
            day = now.replace(hour=0, minute=0, second=0, microsecond=0)
            upcoming = [LAUNCH, day + timedelta(hours=11), day + timedelta(hours=15, minutes=30),
                        day + timedelta(days=1, hours=11)]
            next_slot = min(t for t in upcoming if t > now)
            stop.wait(max(0, min(60, (next_slot - datetime.now(CHINA)).total_seconds())))

    worker = Thread(target=run, name='procurement-order-import', daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join()
