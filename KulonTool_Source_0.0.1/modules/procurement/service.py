"""Authenticated procurement API backed by the service business database."""
import logging
import json
from pathlib import Path
from threading import Lock

from .domain import PAGES
from .access_rules import AccessRules
from .integrations import FumengOrderSource, SalesOrderQueryError
from .order_sync import OrderImport
from .repository import BusinessRepository
from .workflow import PurchaseWorkflow
from .schemas import (
    SALES_ORDER_DETAIL, SALES_ORDER_LIST, SALES_ORDER_PI, SUPPLIER_CREATE, SUPPLIER_LIST, SUPPLIER_UPDATE,
    validate_request, validate_sales_order_detail, validate_sales_order_list,
    validate_supplier_list, validate_supplier_write,
    WORKFLOW_PAGES, validate_workflow,
    QUOTE_LIST, QUOTE_SAVE, validate_quote,
)

LOG = logging.getLogger(__name__)


class ProcurementBackend:
    def __init__(self, data_dir):
        self.repository = BusinessRepository(data_dir)
        self.rules = AccessRules(Path(data_dir))
        self.order_import = OrderImport(self.repository, self._sale_orders)
        self._orders = None
        self._orders_lock = Lock()
        self._approvers_path = Path(data_dir) / 'procurement_payment_approvers.json'
        self._finance_path = Path(data_dir) / 'procurement_finance_accounts.json'
        self._buyers_path = Path(data_dir) / 'procurement_buyer_accounts.json'
        self.workflow = PurchaseWorkflow(self.repository, self._fetch_order, self._can_approve_payment,
                                         self._can_record_payment, self._can_purchase)

    def _can_approve_payment(self, username):
        return self._listed(self._approvers_path, username)

    def _can_record_payment(self, username):
        return self._listed(self._finance_path, username)

    def _can_purchase(self, username):
        return self._listed(self._buyers_path, username)

    @staticmethod
    def _listed(path, username):
        try:
            accounts = json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return False
        return isinstance(accounts, list) and any(isinstance(account, str)
            and account.strip().casefold() == username.strip().casefold() for account in accounts)

    def _fetch_order(self, order_no):
        return self.order_import.get(order_no)

    def _sale_orders(self):
        from controlled import service_credentials as credentials
        from utils.fumamx_client import FumamxClient

        with self._orders_lock:
            settings = credentials.settings()
            if not settings['enabled'] or not settings['app_id']:
                raise SalesOrderQueryError('服务端尚未启用孚盟销售订单查询')
            if self._orders is None or self._orders.client.settings != settings:
                secret = credentials.secret()
                if not secret:
                    raise SalesOrderQueryError('服务端尚未配置孚盟凭据')
                self._orders = FumengOrderSource(FumamxClient(settings, app_secret=secret, timeout=(4, 8)))
            return self._orders

    def handle(self, operation, body, actor):
        grants = self.rules.for_account(actor.get('account_id')) if operation.startswith('procurement.workflow.') or operation == 'procurement.info' else None
        if operation.startswith('procurement.workflow.'):
            action = operation.removeprefix('procurement.workflow.')
            if action not in WORKFLOW_PAGES:
                raise ValueError('不支持的采购流程操作')
            request = validate_workflow(action, body)
            if action == 'attachment_preview':
                from .attachment_preview import build_attachment_preview

                file, reference, page = request
                if file is not None:
                    name, content = file
                elif reference[0] == 'delivery':
                    name, content = self.workflow.delivery_photo_bytes(reference[1], reference[2])
                else:
                    name, content = self.workflow.attachment_bytes(reference[1], reference[2], actor['username'], grants)
                return build_attachment_preview(name, content, page)
            if action == 'attachment':
                kind, target_id, file_id = request
                if kind == 'delivery':
                    return self.workflow.delivery_photo(target_id, file_id)
                return self.workflow.attachment(target_id, file_id, actor['username'], grants)
            if action == 'read':
                return self.workflow.snapshot(request, actor=actor['username'], grants=grants)
            request_id, params = request
            return self.workflow.execute(action, request_id, params, actor['username'], grants=grants)
        if operation == QUOTE_LIST:
            return self.repository.list_quotes(*validate_quote(operation, body))
        if operation == QUOTE_SAVE:
            return self.repository.save_quote(*validate_quote(operation, body), actor['username'])
        if operation in (SALES_ORDER_LIST, SALES_ORDER_DETAIL, SALES_ORDER_PI):
            from utils.fumamx_client import _FumamxError

            try:
                if operation == SALES_ORDER_LIST:
                    query = validate_sales_order_list(body)
                    return self.order_import.list_orders(*query)
                if operation == SALES_ORDER_PI:
                    query = validate_sales_order_detail(body, with_pdf_page=True)
                    if self._fetch_order(query[0]) is None:
                        raise SalesOrderQueryError('该销售订单未纳入采购需求')
                    return self._sale_orders().fetch_pi_page(*query)
                order_no = validate_sales_order_detail(body)
                return self._fetch_order(order_no)
            except _FumamxError as error:
                raise SalesOrderQueryError(str(error)) from error
        if operation == SUPPLIER_LIST:
            if body.get('page') != 'suppliers' and not self._can_purchase(actor['username']):
                raise ValueError('仅采购员可在下单时查询供应商')
            return self.repository.list_suppliers(*validate_supplier_list(body))
        if operation in (SUPPLIER_CREATE, SUPPLIER_UPDATE):
            supplier_id, fields, version = validate_supplier_write(operation, body)
            record = self.repository.save_supplier(supplier_id, fields, actor['username'], version)
            LOG.info('Procurement operation %s by %s', operation, actor['username'])
            return record
        page = validate_request(operation, body)
        LOG.info('Procurement operation %s by %s', operation, actor['username'])
        if operation == 'procurement.health':
            return {'module': 'procurement', 'ready': True,
                    'schema_version': self.repository.schema_version()}
        if operation == 'procurement.info':
            legacy_approval = self._can_approve_payment(actor['username'])
            actions = {row['action'] for row in grants} if grants is not None else set()
            return {'module': 'procurement', 'pages': PAGES, 'actor': actor['username'],
                    'live_sales_orders': True, 'persistent_workflow': True,
                    'separate_access_rules': grants is not None,
                    'can_approve_purchase': 'review_purchase' in actions if grants is not None else legacy_approval,
                    'can_approve_payments': 'review_payment' in actions if grants is not None else legacy_approval,
                    'can_record_payments': 'pay' in actions if grants is not None else self._can_record_payment(actor['username']),
                    'can_purchase': self._can_purchase(actor['username'])}
        return {'page': page, 'items': [], 'total': 0, 'status': 'development'}
