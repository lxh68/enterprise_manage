"""Runs only in a synthetic isolated service environment."""
import copy
import os
import unittest
from unittest.mock import patch
from types import SimpleNamespace
assert os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'service'
from controlled.authority import Authority, ServiceError
from controlled.client import Client


class CatalogServiceTests(unittest.TestCase):
    def setUp(self):
        self.users = [dict(username='admin', display_name='Admin', enabled=True, role='admin',
                           permissions=['*'], password_hash='synthetic'),
                      dict(username='alice', display_name='Alice', enabled=True, role='salesperson',
                           permissions=['tab.email'], password_hash='synthetic', department_id='sales')]
        self.load = patch('core.auth.load_users', lambda: copy.deepcopy(self.users)); self.load.start(); self.addCleanup(self.load.stop)
        self.auth = patch('core.auth.authenticate', lambda name, password: (next(u for u in self.users if u['username'] == name), 'ok'))
        self.auth.start(); self.addCleanup(self.auth.stop)
        self.authority = Authority()
        self.admin = self.authority.handle('login', {'username': 'admin', 'password': 'synthetic', 'client_version': '3.0.50'})['token']
        self.alice = self.authority.handle('login', {'username': 'alice', 'password': 'synthetic', 'client_version': '3.0.50'})['token']

    def test_admin_cas_edit_and_server_operation_denial(self):
        snapshot = self.authority.handle('catalog.read', {}, self.admin)
        old = snapshot['revision']
        row = next(r for r in snapshot['document']['modules'] if r['id'] == 'marketing.email')
        row['status'] = 'disabled'
        saved = self.authority.handle('catalog.save', {'revision': old, 'document': snapshot['document']}, self.admin)
        self.assertNotEqual(saved['revision'], old)
        for operation in ('catalog.save', 'catalog.read', 'email.bootstrap'):
            with self.subTest(operation=operation), self.assertRaises(ServiceError):
                self.authority.handle(operation, {'revision': old, 'document': snapshot['document']}, self.alice)
        with self.assertRaises(ServiceError):
            self.authority.handle('catalog.save', {'revision': old, 'document': snapshot['document']}, self.admin)
        menu = self.authority.handle('catalog.menu', {'client_version': '3.0.50'}, self.alice)
        self.assertNotIn('marketing.email', {r['id'] for r in menu['modules']})
        # No cache/file reset is needed to restore the next operation's policy.
        row['status'] = 'enabled'; row['accounts'] = ['admin']
        self.authority.handle('catalog.save', {'revision': saved['revision'], 'document': snapshot['document']}, self.admin)
        with self.assertRaises(ServiceError):self.authority.handle('email.bootstrap', {}, self.alice)

    def test_login_returns_catalog_and_client_clears_on_logout(self):
        client = Client('http://127.0.0.1:8765', transport=lambda op, body, token: self.authority.handle(op, body, token))
        client.login('admin', 'synthetic')
        self.assertIsNotNone(client.module_catalog)
        client.logout()
        self.assertIsNone(client.module_catalog)

    def test_employee_desktop_overrides_enforce_server_and_do_not_grant_on_disabled_department(self):
        self.users[1]['account_id'] = '1' * 32
        authority = Authority(department_access=True)
        def login(user):
            return authority.handle('login', {'username': user, 'password': 'synthetic', 'client_version': '3.0.59'})['token']
        admin, alice = login('admin'), login('alice')
        policy = authority.handle('departments.read', {}, admin)
        policy['document']['assignments']['alice'] = 'override-test'
        dept = {'id': 'override-test', 'name': '个人覆盖联调部门', 'enabled': True, 'permissions': ['tab.procurement']}
        policy['document']['departments'].append(dept)
        authority.handle('departments.save', policy, admin)
        target = {'username': 'alice'}
        before = authority.handle('departments.employee_access.read', target, admin)
        self.assertTrue(next(row for row in before['modules'] if row['id'] == 'procurement.payments')['effective'])
        with self.assertRaises(ServiceError):
            authority.handle('departments.employee_access.read', target, alice)
        changed = authority.handle('departments.employee_access.save', {
            **target, 'revision': before['revision'],
            'overrides': {'modules': {'procurement.receipts': False}, 'features': {'freight.fill_quote': True}},
        }, admin)
        self.assertFalse(next(row for row in changed['modules'] if row['id'] == 'procurement.receipts')['effective'])
        self.assertTrue(next(row for row in changed['features'] if row['id'] == 'freight.fill_quote')['effective'])
        menu = authority.handle('catalog.menu', {'client_version': '3.0.59'}, alice)
        visible = {row['id'] for row in menu['modules']}
        self.assertIn('procurement.suppliers', visible)
        self.assertNotIn('procurement.receipts', visible)
        with self.assertRaises(ServiceError) as denied:
            authority.handle('procurement.info', {'page': 'receipts'}, alice)
        self.assertEqual(denied.exception.code, 'forbidden')
        self.users[1]['account_id'] = '2' * 32
        restored = authority.handle('departments.employee_access.read', target, admin)
        self.assertEqual(restored['overrides'], {'modules': {}, 'features': {}})
        policy = authority.handle('departments.read', {}, admin)
        next(row for row in policy['document']['departments'] if row['id'] == 'override-test')['enabled'] = False
        authority.handle('departments.save', policy, admin)
        self.users[1]['account_id'] = '1' * 32
        disabled = authority.handle('departments.employee_access.read', target, admin)
        self.assertFalse(next(row for row in disabled['features'] if row['id'] == 'freight.fill_quote')['effective'])

    def test_department_module_grants_keep_legacy_and_enforce_menu_and_rpc(self):
        authority = Authority(department_access=True)
        admin = authority.handle('login', {
            'username': 'admin', 'password': 'synthetic', 'client_version': '3.0.59',
        })['token']
        policy = authority.handle('departments.read', {}, admin)
        self.assertTrue(policy['module_access_supported'])
        department = next(row for row in policy['document']['departments'] if row['id'] == 'sales')
        department['permissions'].append('tab.procurement')
        policy['document']['assignments']['alice'] = department['id']
        authority.handle('departments.save', policy, admin)
        employee = authority.handle('login', {
            'username': 'alice', 'password': 'synthetic', 'client_version': '3.0.59',
        })
        token = employee['token']
        self.assertCountEqual([row['id'] for row in employee['module_catalog']['modules']
                               if row['id'].startswith('procurement.')],
                              ['procurement.demands', 'procurement.summary', 'procurement.suppliers',
                               'procurement.supplier_lists', 'procurement.payments'])
        policy = authority.handle('departments.read', {}, admin)
        department = next(row for row in policy['document']['departments'] if row['id'] == 'sales')
        department['module_access'] = {mid: mid == 'procurement.payments' for mid in
            (row['id'] for row in authority.handle('catalog.read', {}, admin)['document']['modules']
             if row['id'].startswith('procurement.'))}
        department['module_access']['bulletin.share'] = False
        authority.handle('departments.save', policy, admin)
        with self.assertRaises(ServiceError) as stale:
            authority.handle('procurement.info', {'page': 'payments'}, token)
        self.assertEqual(stale.exception.code, 'permissions_changed')
        catalog = authority.handle('catalog.menu', {'client_version': '3.0.59'}, token)
        self.assertTrue(catalog['module_access_supported'])
        visible = {row['id'] for row in catalog['modules']}
        self.assertEqual({mid for mid in visible if mid.startswith('procurement.')}, {'procurement.payments'})
        self.assertIn('documents.quote', visible)
        self.assertNotIn('bulletin.share', visible)
        payment_info = authority.handle('procurement.info', {'page': 'payments'}, token)
        self.assertFalse(payment_info['can_record_payments'])
        self.assertFalse(payment_info['can_approve_payments'])
        for page in ('demands', 'suppliers', 'supplier-lists', 'receipts'):
            with self.subTest(page=page), self.assertRaises(ServiceError) as denied:
                authority.handle('procurement.info', {'page': page}, token)
            self.assertEqual(denied.exception.code, 'forbidden')
        with self.assertRaises(ServiceError) as denied:
            authority.handle('bulletin.list_records', {}, token)
        self.assertEqual(denied.exception.code, 'forbidden')

        catalog = authority.handle('catalog.read', {}, admin)
        payment = next(row for row in catalog['document']['modules'] if row['id'] == 'procurement.payments')
        payment['departments'] = ['finance']
        authority.handle('catalog.save', catalog, admin)
        with self.assertRaises(ServiceError) as restricted:
            authority.handle('procurement.info', {'page': 'payments'}, token)
        self.assertEqual(restricted.exception.code, 'forbidden')

        policy = authority.handle('departments.read', {}, admin)
        department = next(row for row in policy['document']['departments'] if row['id'] == 'sales')
        department['module_access']['procurement.demands'] = True
        authority.handle('departments.save', policy, admin)
        authority.handle('catalog.menu', {'client_version': '3.0.59'}, token)
        authority._procurement()._buyers_path.write_text('["alice"]', encoding='utf8')
        suppliers = authority.handle('procurement.suppliers.list', {'page': 'demands'}, token)
        self.assertEqual(suppliers['total'], 0)
        with self.assertRaises(ServiceError) as denied:
            authority.handle('procurement.suppliers.list', {'page': 'suppliers'}, token)
        self.assertEqual(denied.exception.code, 'forbidden')


class DraftPreservationTests(unittest.TestCase):
    def test_procurement_only_employee_can_see_the_workbench_tab(self):
        from core.permissions import PermissionChecker
        from ui.main_window import InvoiceApp

        app = InvoiceApp.__new__(InvoiceApp)
        app.ctx = SimpleNamespace()
        app.perm = PermissionChecker({'role': 'salesperson', 'department_managed': True,
                                      'permissions': ['tab.procurement', 'tab.settings']})
        app._all_tab_specs = lambda: [('工作台', None, '', None), ('设置', 'tab.settings', '', None)]
        with patch.dict(os.environ, {'KULONTOOL_CONTROLLED_ROLE': 'client', 'KULONTOOL_CLIENT_EDITION': 'test'}):
            with patch('controlled.client.get_client') as get_client:
                client = get_client.return_value
                client.module_catalog = {'modules': [{'id': 'procurement.demands', 'status': 'enabled'}]}
                self.assertEqual(app._permitted_tab_labels(), ['工作台', '设置'])
                client.module_catalog = {'modules': []}
                self.assertEqual(app._permitted_tab_labels(), ['设置'])
                client.module_catalog = None
                self.assertEqual(app._permitted_tab_labels(), ['工作台', '设置'])

    def test_return_from_settings_restores_cached_page_even_without_catalog_connection(self):
        from ui.main_window import InvoiceApp
        class Page:
            visible = True
            raised = False
            draft = 'unfinished invoice'
            def grid_remove(self): self.visible = False
            def grid(self, **kwargs): self.visible = True
            def tkraise(self): self.raised = True
            def winfo_exists(self): return True
        page = Page(); calls = []
        app = SimpleNamespace(_wb_current_idx=0, _wb_pages=[page], _wb_initialized=[True],
            _wb_titles=['CI & PL'], _wb_nav=[], _wb_page_groups=[], _wb_groups={},
            _workbench_module_reason=lambda idx: '', _paint_workbench_navigation=lambda: None,
            _run_workbench_onshow_if_current=lambda idx: calls.append(idx),
            _current_tab_label=lambda: '工作台', _resize_window_for_current_tab=lambda: None)
        app._hide_active_workbench_page = lambda: InvoiceApp._hide_active_workbench_page(app)
        app._show_workbench_page = lambda idx: InvoiceApp._show_workbench_page(app, idx)
        app._hide_active_workbench_page()
        self.assertFalse(page.visible)
        InvoiceApp._run_tab_transition(app, '工作台', 0)
        self.assertTrue(page.visible); self.assertTrue(page.raised)
        self.assertEqual(page.draft, 'unfinished invoice')
        self.assertEqual(calls, [0])
        self.assertIs(app._wb_pages[0], page)
        InvoiceApp._run_tab_transition(app, '工作台', 1)
        self.assertEqual(calls, [0])  # A stale tab callback must not switch modules.

    def test_refresh_reuses_existing_page_and_unknown_module_gets_placeholder(self):
        from ui.main_window import InvoiceApp
        from core.module_catalog import defaults, client_menu
        page = object()
        fake_surface = SimpleNamespace(winfo_children=lambda: [])
        notices = []
        app = SimpleNamespace(current_user={'username': 'alice'}, _wb_sidebar_content=fake_surface,
            _wb_catalog_notice=SimpleNamespace(configure=lambda **kw: None), _wb_groups={},
            _wb_pages=[page], _wb_module_ids=['documents.quote'], _wb_titles=['报价单'],
            _wb_initialized=[True], _wb_onshow=[None], _wb_canvas_attr=[None], _wb_current_idx=0,
            _wb_module_specs={'documents.quote': (None, None, None)}, _wb_right=object(),
            _add_workbench_group=lambda *args: fake_surface, _add_workbench_nav=lambda *args: None,
            _show_workbench_page=lambda idx: notices.append(idx), _toggle_workbench_group=lambda *args: None)
        doc = defaults()
        module = copy.deepcopy(doc['modules'][0]); module.update(id='hr.performance', name='HR', status='enabled')
        doc['modules'].append(module)
        menu = client_menu(doc, app.current_user, '3.0.50', lambda p: True)
        with patch('ui.main_window.APP_VERSION', '3.0.50'), patch('ui.main_window.ttk.Frame', lambda *_args: object()):
            InvoiceApp._apply_workbench_catalog(app, menu)
            self.assertIs(app._wb_pages[0], page)
            self.assertEqual(app._wb_visible_modules['hr.performance']['unavailable_reason'], '模块尚未安装')
            menu['modules'] = [m for m in menu['modules'] if m['id'] != 'documents.quote']
            InvoiceApp._apply_workbench_catalog(app, menu)
            self.assertIs(app._wb_pages[0], page)
            self.assertNotIn('documents.quote', app._wb_visible_modules)
            self.assertEqual(notices, [0, 0])

    def test_summary_does_not_duplicate_the_procurement_demand_navigation(self):
        from core.module_catalog import defaults
        from ui.main_window import InvoiceApp

        needs, summary = 'procurement.demands', 'procurement.summary'
        doc = defaults()
        menu = {'groups': [group for group in doc['groups'] if group['id'] == 'purchase'],
                'modules': [row for row in doc['modules'] if row['id'] in (needs, summary)],
                'module_access_supported': True}
        fake_surface = SimpleNamespace(winfo_children=lambda: [])
        shown = []
        app = SimpleNamespace(current_user={'username': 'alice'}, _wb_sidebar_content=fake_surface,
            _wb_catalog_notice=SimpleNamespace(configure=lambda **kw: None), _wb_groups={},
            _wb_pages=[object()], _wb_module_ids=[summary], _wb_titles=['采购需求汇总'],
            _wb_initialized=[True], _wb_onshow=[None], _wb_canvas_attr=[None], _wb_current_idx=0,
            _wb_module_specs={needs: (None, None, None), summary: (None, None, None)}, _wb_right=object(),
            _add_workbench_group=lambda *args: fake_surface, _add_workbench_nav=lambda *args: None,
            _show_workbench_page=shown.append, _toggle_workbench_group=lambda *args: None)
        with patch('ui.main_window.APP_VERSION', '3.0.59'), patch('ui.main_window.ttk.Frame', lambda *_args: object()):
            InvoiceApp._apply_workbench_catalog(app, menu)
            self.assertEqual(set(app._wb_visible_modules), {needs})
            self.assertEqual(app._wb_module_ids[shown[-1]], needs)
            menu['modules'] = [row for row in menu['modules'] if row['id'] == summary]
            InvoiceApp._apply_workbench_catalog(app, menu)
            self.assertEqual(set(app._wb_visible_modules), {summary})

    def test_receiving_is_inside_shipping_for_old_catalogs_and_separate_grants(self):
        from core.module_catalog import defaults
        from ui.main_window import InvoiceApp

        shipment, receiving = 'logistics.shipment', 'logistics.receiving'
        doc = defaults()
        pages = {r['id']: dict(r, status='enabled') for r in doc['modules'] if r['id'] in (shipment, receiving, 'logistics.expenses')}
        pages[receiving]['name'] = '交付登记与入库'
        group = next(g for g in doc['groups'] if g['id'] == 'logistics')
        surface = SimpleNamespace(winfo_children=lambda: [])
        nav = []
        app = SimpleNamespace(current_user={'username': 'buyer'}, _wb_sidebar_content=surface,
            _wb_catalog_notice=SimpleNamespace(configure=lambda **kw: None), _wb_groups={}, _wb_pages=[],
            _wb_module_ids=[], _wb_titles=[], _wb_initialized=[], _wb_onshow=[], _wb_canvas_attr=[],
            _wb_current_idx=0, _wb_module_specs={mid: (None, None, None) for mid in pages}, _wb_right=object(),
            _add_workbench_group=lambda *args: surface, _add_workbench_nav=lambda parent, i, label, desc: nav.append((i,label)),
            _show_workbench_page=lambda idx: None)
        with patch('ui.main_window.APP_VERSION', '3.0.59'), patch('ui.main_window.ttk.Frame', lambda *_: object()):
            for allowed, target in [([shipment, receiving], shipment), ([receiving], receiving), ([shipment], shipment)]:
                nav.clear()
                InvoiceApp._apply_workbench_catalog(app, {'groups': [group], 'modules': [pages[mid] for mid in [*allowed, 'logistics.expenses']]})
                self.assertEqual(set(app._wb_visible_modules), set(allowed))
                self.assertEqual(nav, [(app._wb_module_ids.index(target), '发货管理')])


if __name__ == '__main__': unittest.main()
