"""Authorized P1 workbench backed by the existing controlled service."""
from dataclasses import dataclass
from json import loads
import logging
import sqlite3

from config import FREIGHT_SHIPPING_METHODS
from controlled.authority import ServiceError
from core.permissions import PermissionChecker

from . import attachments, feedback, inquiries, queries, quotations, product_images
from .dispatch import Conflict, DispatchIntegration, get, new_inquiry
from .domain import BUY_PERMISSION, REVIEW_PERMISSION, SUBMIT_PERMISSION, owner_identity
from .repository import LogisticsRepository, identifier, now, pack
from .validation import CURRENCIES, channel, fields, flag, integer, requirement, string, token


LOG = logging.getLogger(__name__)
INQUIRY_TRANSPORT = ('海运DDP', '空运DDP', '快递（DHL）', '快递（FedEx）', '快递（TNT）', '快递（UPS）')
CUSTOMER_PAGE_SIZE = 50


@dataclass(frozen=True)
class Actor:
    key: str
    owner_id: str
    buy: bool
    internal: bool
    exclude_own: bool = False

    @classmethod
    def from_account(cls, account):
        permissions = PermissionChecker(account)
        # Admin has implicit feature grants. Logistics management remains read-only for that role.
        buy = not permissions.is_admin and permissions.can(BUY_PERMISSION)
        return cls(account['username'].casefold(), owner_identity(account), buy, buy or permissions.can(REVIEW_PERMISSION))


SALES_WRITES = {
    'draft.save': inquiries.edit, 'inquiry.submit': inquiries.submit, 'inquiry.cancel': inquiries.cancel,
    'product_image.add': inquiries.add_image, 'product_image.remove': inquiries.remove_image,
    'customer.confirm': quotations.confirm,
}
BUYER_WRITES = {
    'inquiry.start': inquiries.start, 'quote.save': quotations.add_quote,
    'quote.select': quotations.select, 'quote.publish': quotations.publish,
}


class LogisticsWorkbench:
    def __init__(self, data_dir, products, customers, *, feedback_sender=None):
        self.repository = LogisticsRepository(data_dir)
        self.dispatch = DispatchIntegration(self.repository)
        self.products = products
        self.customers = customers
        self.feedback_sender = feedback_sender

    def handle(self, action, body, account):
        if body.get('page') in ('shipment', 'receiving', 'tracking', 'statistics', 'documents'):
            from .shipments import handle
            return handle(self.repository, action, body, Actor.from_account(account))
        if not isinstance(action, str) or body.get('page') != 'quotation':
            raise ServiceError('forbidden', '当前页面不支持此物流操作')
        payload = {key: value for key, value in body.items() if key != 'page'}
        actor = Actor.from_account(account)
        internal_access = actor.internal
        allow_own = not actor.internal or (
            account.get('role') != 'admin' and PermissionChecker(account).can(SUBMIT_PERMISSION))
        workspace = payload.pop('workspace', None)
        if workspace not in (None, 'own'):
            raise ValueError('无效的询价工作区')
        if workspace == 'own':
            self._require(allow_own)
            actor = Actor(actor.key, actor.owner_id, False, False)
        elif actor.internal and allow_own:
            actor = Actor(actor.key, actor.owner_id, actor.buy, True, exclude_own=True)
        if action == 'capabilities':
            fields(payload)
            return {'buy': actor.buy, 'internal': actor.internal, 'sales': not actor.internal,
                    'dual_workspace': allow_own and internal_access,
                    'currencies': list(CURRENCIES), 'transport_methods': FREIGHT_SHIPPING_METHODS,
                    'inquiry_transport_methods': INQUIRY_TRANSPORT}
        if action in ('product.lookup', 'product.pdf_image', 'customer.lookup'):
            self._require(allow_own)
            return self._reference(action, payload, account)
        if action in BUYER_WRITES or action in ('channel.save', 'quote.notify'):
            self._require(actor.buy)
        if action in SALES_WRITES or action == 'inquiry.create':
            self._require(not actor.internal)
        if action == 'channel.list':
            self._require(actor.internal)
        if action == 'inquiry.team_list':
            self._require(PermissionChecker(account).is_admin)
        try:
            self.repository.migrate()
            if action == 'quote.notify':
                fields(payload, ('id', 'revision', 'version_id'))
                key = token(payload['id'])
                with self.repository.connect() as db:
                    inquiry = self._visible_inquiry(db, key, actor)
                    self._require(inquiry['owner_id'] != actor.owner_id)
                feedback.deliver(self.repository, key, token(payload['version_id']), self.feedback_sender)
                with self.repository.connect() as db:
                    return self._execute(db, 'inquiry.get', {'id': key}, actor)
            write = action in {*BUYER_WRITES, *SALES_WRITES, 'inquiry.create', 'channel.save'}
            with self.repository.connect(write=write) as db:
                if not write:
                    db.execute('BEGIN')
                result = self._execute(db, action, payload, actor)
            if action == 'quote.publish' and result.get('notification'):
                feedback.deliver(self.repository, result['id'], result['versions'][0]['id'], self.feedback_sender)
                with self.repository.connect() as db:
                    return self._execute(db, 'inquiry.get', {'id': result['id']}, actor)
            return result
        except Conflict as error:
            raise ServiceError('conflict', str(error)) from None
        except sqlite3.Error as error:
            LOG.warning('Logistics database operation failed (%s)', type(error).__name__)
            raise ServiceError('storage', '物流业务数据库暂不可用，请稍后重试') from None

    def _reference(self, action, body, account):
        if action == 'product.pdf_image':
            fields(body, ('model',))
            return product_images.from_catalog(self.products, account, string(body['model'], '产品型号', 160, required=True))
        fields(body, ('query',), ('offset',) if action == 'customer.lookup' else ())
        query = string(body['query'], '搜索关键字', 120, required=action == 'product.lookup')
        if action == 'product.lookup':
            products = self.products.handle(account, 'list', {'query': query, 'limit': 20})['products']
            return [{'label': row['name'], 'model': row['name'], 'brand': row['brand'],
                     'has_pdf': bool(row.get('assets', {}).get('pdf'))} for row in products]
        paginated = 'offset' in body
        offset = integer(body['offset'], '客户列表起始位置') if paginated else 0
        page_size = CUSTOMER_PAGE_SIZE if paginated else 20
        customers = self.customers(account)
        if customers is None:
            raise ServiceError('upstream', '客户资料暂不可查询，可手动填写客户信息')
        result = []
        keyword = query.casefold()
        matched = 0
        for row in customers:
            terms = (row['company_name'], row['short_name'], row['bill_code'])
            if row['customer_key_id'] and row['company_name'] and any(keyword in term.casefold() for term in terms):
                matched += 1
                if matched <= offset:
                    continue
                if len(result) == page_size:
                    return {'items': result, 'next_offset': offset + page_size}
                result.append({'id': row['customer_key_id'], 'label': row['company_name'],
                               'address': row['address_detail'], 'destination': row['address_country'],
                               'recipient': row.get('attn', ''), 'phone': row.get('tel', '')})
                if not paginated and len(result) == page_size:
                    break
        if paginated:
            return {'items': result, 'next_offset': None}
        return result

    def _execute(self, db, action, body, actor):
        if action == 'inquiry.team_list':
            return queries.team_inquiries(db, body)
        if action == 'channel.list':
            return self._channels(db, body)
        if action == 'channel.save':
            return self._save_channel(db, body, actor.key)
        if action == 'inquiry.list':
            return queries.list_inquiries(db, body, actor)
        if action == 'inquiry.create':
            fields(body, ('requirement',), ('submit',))
            submit = flag(body['submit']) if 'submit' in body else False
            cargo = requirement(body['requirement'], complete=submit)
            key = new_inquiry(db, actor.key, actor.owner_id, cargo)
            inquiry = get(db, 'logistics_inquiries', key)
            if submit:
                inquiries.submit(db, inquiry, {'revision': inquiry['revision']}, actor.key)
            return queries.detail(db, get(db, 'logistics_inquiries', key), actor)
        if action not in {'inquiry.get', 'inquiry.history', 'attachment.get', *BUYER_WRITES, *SALES_WRITES}:
            raise ValueError('不支持的物流操作')
        inquiry = self._visible_inquiry(db, token(body.get('id')), actor)
        if action in BUYER_WRITES:
            self._require(inquiry['owner_id'] != actor.owner_id)
        payload = {key: value for key, value in body.items() if key != 'id'}
        if action == 'inquiry.get':
            fields(payload)
            return queries.detail(db, inquiry, actor)
        if action == 'inquiry.history':
            return queries.history(db, inquiry, actor, payload)
        if action == 'attachment.get':
            return self._file(db, inquiry['id'], actor, payload)
        mutation = BUYER_WRITES.get(action) or SALES_WRITES[action]
        mutation(db, inquiry, payload, actor.key)
        return queries.detail(db, get(db, 'logistics_inquiries', inquiry['id']), actor)

    def _visible_inquiry(self, db, key, actor):
        inquiry = get(db, 'logistics_inquiries', key)
        self._require(inquiry and ((actor.internal and inquiry['submitted_at']
                                    and (not actor.exclude_own or inquiry['owner_id'] != actor.owner_id))
                                   or (not actor.internal and inquiry['owner_id'] == actor.owner_id)))
        return inquiry

    @staticmethod
    def _require(condition):
        if not condition:
            raise ServiceError('forbidden', '无权访问此物流记录或执行此操作')

    def _file(self, db, inquiry, actor, body):
        fields(body, ('file_id',))
        row = get(db, 'logistics_attachments', token(body['file_id']))
        self._require(row and row['inquiry_id'] == inquiry and row['active']
                      and (row['kind'] in ('product', 'product_row', 'confirmation') or actor.internal))
        return attachments.download(row)

    @staticmethod
    def _channels(db, body):
        fields(body, optional=('enabled_only', 'query', 'offset', 'limit'))
        enabled = flag(body.get('enabled_only', False))
        query = string(body.get('query', ''), '渠道搜索')
        limit = integer(body.get('limit', 50), '每页条数', 1, 100)
        offset = integer(body.get('offset', 0), '分页位置')
        clause = " WHERE (? = 0 OR enabled = 1) AND (instr(lower(json_extract(details, '$.provider')), lower(?)) > 0 " \
                 "OR instr(lower(json_extract(details, '$.name')), lower(?)) > 0 OR ? = '')"
        params = (enabled, query, query, query)
        total = db.execute('SELECT count(*) FROM logistics_channels' + clause, params).fetchone()[0]
        rows = db.execute('SELECT * FROM logistics_channels' + clause +
                          ' ORDER BY updated_at DESC, id LIMIT ? OFFSET ?', (*params, limit, offset))
        return {'items': [LogisticsWorkbench._channel_view(row) for row in rows], 'total': total}

    @staticmethod
    def _channel_view(row):
        result = dict(row)
        result.update(loads(result.pop('details')))
        result['enabled'] = bool(result['enabled'])
        return result

    def _save_channel(self, db, body, actor):
        fields(body, ('channel', 'enabled'), ('id', 'revision'))
        record, enabled = channel(body['channel']), flag(body['enabled'])
        timestamp = now()
        if 'id' in body:
            key = token(body['id'])
            revision = integer(body.get('revision'), '渠道版本', 1, 2_147_483_647)
            updated = db.execute('''UPDATE logistics_channels SET details = ?, enabled = ?, updated_at = ?,
                updated_by = ?, revision = revision + 1 WHERE id = ? AND revision = ?''',
                (pack(record), enabled, timestamp, actor, key, revision))
            if updated.rowcount != 1:
                raise Conflict('物流渠道已变更，请刷新后再操作')
        else:
            if 'revision' in body:
                raise ValueError('新渠道不接受历史版本号')
            key = identifier()
            db.execute('INSERT INTO logistics_channels VALUES (?, ?, ?, 1, ?, ?, ?)',
                       (key, pack(record), enabled, timestamp, timestamp, actor))
        return self._channel_view(get(db, 'logistics_channels', key))
