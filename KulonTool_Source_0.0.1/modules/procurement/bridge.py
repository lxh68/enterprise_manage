"""Token-free, origin-pinned bridge from Vue to the existing client session."""
import json
from controlled.client import RemoteError
from .domain import PAGES
from .review_state import _MAX_STATE, load_review_orders, render_review_pdf_page, review_snapshot
from .schemas import SUPPLIER_LIST_PAGES, WORKFLOW_PAGES


class ProcurementBridge:
    SUPPLIER_ACTIONS = {'suppliers.list', 'suppliers.create', 'suppliers.update'}
    SALES_ORDER_ACTIONS = {'demands.sales_orders', 'demands.sales_order', 'demands.sales_order_pi',
                           'demands.quotes', 'demands.save_quote'}
    WORKFLOW_ACTIONS = {'workflow.' + action: pages for action, pages in WORKFLOW_PAGES.items()}
    EMBEDDED_PAGES = {
        'workflow.review_payment': 'payments', 'workflow.pay': 'payments',
    }
    ACTIONS = ({'health', 'info', 'list', 'reviewRead', 'reviewSave', 'reviewOrder', 'reviewPiPage'}
               | SUPPLIER_ACTIONS | SALES_ORDER_ACTIONS | WORKFLOW_ACTIONS.keys())

    def __init__(self, client, page):
        if page not in PAGES:
            raise ValueError('采购页面未注册')
        self.client = client
        self.page = page
        self.identity = (client.token, client.username)
        self.closed = False

    def close(self):
        self.closed = True

    def _order_views(self):
        catalog = getattr(self.client, 'module_catalog', None) or {}
        return [
            row['id'].split('.', 1)[1] for row in catalog.get('modules', [])
            if row['id'] == 'procurement.payments'
            and row.get('status') == 'enabled' and not row.get('unavailable_reason')
        ]

    def invoke(self, payload=None):
        try:
            if self.closed or not self.identity[0] or self.identity != (self.client.token, self.client.username):
                raise PermissionError('登录状态已变化，请重新打开采购模块')
            if not isinstance(payload, dict) or set(payload) != {'action', 'data'}:
                raise ValueError('请求格式无效')
            action, data = payload['action'], payload['data']
            if not isinstance(action, str) or action not in self.ACTIONS or not isinstance(data, dict):
                raise ValueError('不支持的采购操作')
            limit = {'reviewSave': _MAX_STATE, 'workflow.create': 9 * 1024 * 1024, 'workflow.revise_purchase': 9 * 1024 * 1024,
                     'workflow.upload_contract': 9 * 1024 * 1024, 'workflow.receive': 8 * 1024 * 1024,
                     'workflow.direct_ship': 8 * 1024 * 1024, 'workflow.attachment_preview': 8 * 1024 * 1024}.get(action, 4096)
            if len(json.dumps(payload, ensure_ascii=False).encode('utf-8')) > limit:
                raise ValueError('请求过大')
            if action == 'reviewOrder':
                if data:
                    raise ValueError('读取演练订单无需参数')
                return {'ok': True, 'result': load_review_orders()}
            if action == 'reviewPiPage':
                if (self.page != 'demands' or set(data) not in ({'page'}, {'page', 'documentId'})
                        or type(data['page']) is not int or data['page'] < 1):
                    raise ValueError('PI 预览参数无效')
                return {'ok': True, 'result': render_review_pdf_page(data['page'], data.get('documentId'))}
            if action in ('reviewRead', 'reviewSave'):
                result = review_snapshot(self.client, self.identity, data, update=action == 'reviewSave')
                if action == 'reviewRead' and self.page == 'supplier-lists':
                    result['orderViews'] = self._order_views()
                return {'ok': True, 'result': result}
            if action in ('health', 'info') and data:
                raise ValueError('此操作不接受参数')
            if action == 'list' and (set(data) != {'page'} or data['page'] != self.page):
                raise ValueError('页面参数无效')
            if action in self.SUPPLIER_ACTIONS:
                pages = SUPPLIER_LIST_PAGES if action == 'suppliers.list' else {'suppliers'}
                if self.page not in pages or 'page' in data:
                    raise ValueError('当前页面不支持此供应商操作')
            if action in self.SALES_ORDER_ACTIONS and (self.page != 'demands' or 'page' in data):
                raise ValueError('销售订单查询仅支持采购需求页面')
            page = self.page
            if action == 'suppliers.list' and not (getattr(self.client, 'module_catalog', None) or {}).get('module_access_supported'):
                page = 'suppliers'
            if action in ('workflow.review_purchase', 'workflow.review_payment'):
                raise PermissionError('请在 KULON 网页后台审核')
            if action in self.WORKFLOW_ACTIONS:
                if self.page == 'supplier-lists':
                    page = self.EMBEDDED_PAGES.get(action, self.page)
                if page not in self.WORKFLOW_ACTIONS[action] or 'page' in data:
                    raise ValueError('当前页面不支持此采购操作')
            if action == 'info' and page == 'suppliers':
                catalog = getattr(self.client, 'module_catalog', None) or {}
                advertised = {row['id'] for row in catalog.get('modules', [])}
                if 'procurement.suppliers' not in advertised and 'procurement.supplier_lists' in advertised:
                    page = 'supplier-lists'
            result = self.client.call('procurement.' + action, {**data, 'page': page})
            if self.closed or self.identity != (self.client.token, self.client.username):
                raise PermissionError('登录状态已变化，请重新打开采购模块')
            if action == 'workflow.read' and self.page == 'supplier-lists':
                result['orderViews'] = self._order_views()
            return {'ok': True, 'result': result}
        except (RemoteError, ValueError, PermissionError) as error:
            return {'ok': False, 'message': str(error)[:300]}
        except Exception:
            return {'ok': False, 'message': '采购模块请求失败，请联系维护人员'}
