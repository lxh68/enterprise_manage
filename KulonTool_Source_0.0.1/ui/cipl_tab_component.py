from ui.components import Canvas, Toplevel
import logging
import os
import time
from copy import deepcopy
from utils.calculations import merge_invoice_fees, money_amount
from datetime import datetime

import tkinter as tk
from tkinter import filedialog
from ui import feedback as messagebox
from ui import components as ttk

from config import ORDER_FILE, QUOTATION_FILE
from utils.data_handler import load_json_data, save_json_data
from utils.document_archive import archive_document_files
from utils.customer_identity import resolve_order_customer_id
from core.excel_generator import sanitize_filename_component
from core.pi_word_generator import generate_cipl_docx
from core.shipping_mark import generate_shipping_mark_docx, shipping_mark_warning
from core.document_workflow import build_cipl_packing, packing_comparison_text
from core.cipl_draft import CIPLDraft
from core.permissions import CIPL_GENERATE
from ui.grid_table import GridTreeview
from ui.cipl_edit_dialog import edit_value
from core.document_access import (
    DocumentAccessError, document_guard, load_documents, find_document,
    upsert_document, can_access_document, document_number, number_key,
    is_document_admin, write_failure_text,
    authorize_output_path,
)


log = logging.getLogger(__name__)


class CIPLTabComponent:
    """CI & PL Tab 组件（从 CIPLTabMixin 拆出，组合替代继承）。

    注入：ctx + root + load_order_log + build_pl_rows + ensure_output_dir + get_currency_symbol。
    _format_display_number 搬为 static method（纯函数，无需注入）。
    """

    def __init__(self, ctx, root, load_order_log, build_pl_rows,
                 ensure_output_dir, get_currency_symbol, user_settings=None):
        self.ctx = ctx
        self.root = root
        self._load_order_log = load_order_log
        self._build_pl_rows = build_pl_rows
        self._ensure_output_dir_selected = ensure_output_dir
        self._get_currency_symbol = get_currency_symbol

    @staticmethod
    def _format_display_number(value):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value or "").strip()
        if number.is_integer():
            return str(int(number))
        return f"{number:.3f}".rstrip("0").rstrip(".")

    def setup(self, parent):
        main_container = ttk.Frame(parent)
        main_container.pack(fill="both", expand=True, padx=8, pady=8)

        left_panel = ttk.Frame(main_container, width=580)
        left_panel.pack(fill="both", expand=True)
        self.cipl_canvas = Canvas(left_panel, highlightthickness=0)
        self.cipl_scrollbar = ttk.Scrollbar(left_panel, orient="vertical", command=self.cipl_canvas.yview)
        self.cipl_scrollable_frame = ttk.Frame(self.cipl_canvas)
        self.cipl_canvas.create_window((0, 0), window=self.cipl_scrollable_frame, anchor="nw", tags="self.cipl_scrollable_frame")

        self.cipl_scrollable_frame.bind("<Configure>", lambda e: self.cipl_canvas.configure(scrollregion=self.cipl_canvas.bbox("all")))
        self.cipl_canvas.bind('<Configure>', lambda e: self.cipl_canvas.itemconfig("self.cipl_scrollable_frame", width=e.width))
        self.cipl_canvas.configure(yscrollcommand=self.cipl_scrollbar.set)
        from ui.scrolling import bind_form_canvas
        bind_form_canvas(self.cipl_canvas, self.cipl_scrollable_frame, "self.cipl_scrollable_frame")

        self.cipl_canvas.pack(side="left", fill="both", expand=True)
        self.cipl_scrollbar.pack(side="right", fill="y")

        cipl_main_frame = ttk.Frame(self.cipl_scrollable_frame, padding="10")
        cipl_main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        cipl_main_frame.columnconfigure(0, weight=1)
        self.cipl_scrollable_frame.grid_columnconfigure(0, weight=1)

        order_selection_frame = ttk.LabelFrame(cipl_main_frame, text="选择客户订单 (Select PI Order)", padding="10")
        order_selection_frame.grid(row=0, column=0, sticky=(tk.W, tk.E), pady=5, padx=5)
        ttk.Label(order_selection_frame, text="搜索并选择 PI（可多选）:").grid(row=0, column=0, sticky=tk.NW, pady=2, padx=5)
        order_list_frame = ttk.Frame(order_selection_frame)
        order_list_frame.grid(row=0, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)
        order_list_frame.grid_columnconfigure(0, weight=1)

        order_search_frame = ttk.Frame(order_list_frame)
        order_search_frame.grid(row=0, column=0, sticky=(tk.W, tk.E))
        order_search_frame.grid_columnconfigure(0, weight=1)
        self.pi_order_search_var = tk.StringVar(value="")
        self.pi_order_search_entry = ttk.Entry(
            order_search_frame,
            textvariable=self.pi_order_search_var,
        )
        self.pi_order_search_entry.grid(row=0, column=0, sticky=(tk.W, tk.E))
        self.pi_order_dropdown_button = ttk.Button(
            order_search_frame,
            text="▼",
            width=3,
            command=self._toggle_pi_order_dropdown,
        )
        self.pi_order_dropdown_button.grid(row=0, column=1, padx=(4, 0))

        self.pi_order_dropdown_panel = ttk.Frame(
            order_list_frame,
            relief="solid",
            borderwidth=1,
        )
        self.pi_order_dropdown_panel.grid(
            row=1,
            column=0,
            sticky=(tk.W, tk.E),
            pady=(3, 0),
        )
        self.pi_order_dropdown_panel.grid_columnconfigure(0, weight=1)
        order_background = ttk.Style().lookup("TFrame", "background") or self.cipl_canvas.cget("background")
        self.pi_order_canvas = Canvas(
            self.pi_order_dropdown_panel,
            height=138,
            background=order_background,
            highlightthickness=0,
            borderwidth=0,
        )
        self.pi_order_canvas.grid(row=0, column=0, sticky=(tk.W, tk.E))
        self.pi_order_scrollbar = ttk.Scrollbar(
            self.pi_order_dropdown_panel,
            orient="vertical",
            command=self.pi_order_canvas.yview,
        )
        self.pi_order_scrollbar.grid(row=0, column=1, sticky=(tk.N, tk.S))
        self.pi_order_canvas.configure(yscrollcommand=self.pi_order_scrollbar.set)
        self.pi_order_check_frame = ttk.Frame(self.pi_order_canvas)
        self._pi_order_canvas_window = self.pi_order_canvas.create_window(
            (0, 0),
            window=self.pi_order_check_frame,
            anchor="nw",
        )
        self.pi_order_check_frame.bind(
            "<Configure>",
            lambda _event: self.pi_order_canvas.configure(
                scrollregion=self.pi_order_canvas.bbox("all")
            ),
        )
        self.pi_order_canvas.bind(
            "<Configure>",
            lambda event: self.pi_order_canvas.itemconfigure(
                self._pi_order_canvas_window,
                width=event.width,
            ),
        )
        self._bind_pi_order_mousewheel(
            self.pi_order_dropdown_panel,
            self.pi_order_canvas,
            self.pi_order_scrollbar,
            self.pi_order_check_frame,
        )
        self.pi_order_vars = {}
        self.pi_order_checkbuttons = {}
        self._pi_order_invoice_nos = []
        self._pi_order_dropdown_expanded = False
        self.pi_order_dropdown_panel.grid_remove()
        self.pi_order_search_var.trace_add("write", self._on_pi_order_search_changed)
        self.pi_order_search_entry.bind(
            "<FocusIn>",
            lambda _event: self._set_pi_order_dropdown_expanded(True),
        )
        order_actions = ttk.Frame(order_selection_frame)
        order_actions.grid(row=1, column=0, columnspan=2, sticky=tk.W, padx=5, pady=(6, 0))
        ttk.Button(
            order_actions,
            text="刷新 PI 记录",
            command=self.refresh_order_list,
        ).pack(side="left")
        ttk.Button(
            order_actions,
            text="导入现有 PI",
            command=self.import_existing_pi_action,
            state='normal' if self.ctx.perm.can_all('tab.pi', 'pi.generate') else 'disabled',
        ).pack(side="left", padx=(6, 0))
        from core.permissions import CIPL_GENERATE
        from controlled.client import client_mode, get_client
        local_records = client_mode() and get_client().local_documents
        if self.ctx.perm.can(CIPL_GENERATE) and (not local_records or self.ctx.perm.role == 'admin'):
            ttk.Button(
                order_actions,
                text="删除订单",
                command=self.delete_order_action,
            ).pack(side="left", padx=(6, 0))
        self.pi_order_status_var = tk.StringVar(value="未选择订单")
        ttk.Label(order_actions, textvariable=self.pi_order_status_var).pack(side="left", padx=(12, 0))
        order_selection_frame.grid_columnconfigure(1, weight=1)

        shared_input_frame = ttk.LabelFrame(cipl_main_frame, text="CI & PL 补充信息 (Input Required)", padding="10")
        shared_input_frame.grid(row=1, column=0, sticky=(tk.W, tk.E), pady=5, padx=5)

        ttk.Label(shared_input_frame, text="目的地 (Destination):").grid(row=0, column=0, sticky=tk.W, pady=2, padx=5)
        self.cipl_destination = ttk.Entry(shared_input_frame)
        self.cipl_destination.grid(row=0, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)
        ttk.Label(shared_input_frame, text="(对应 CI 模板 B10)").configure(foreground="gray")
        shared_input_frame.grid_columnconfigure(1, weight=1)

        ttk.Label(shared_input_frame, text="货运方式 (Shipping Method):").grid(row=1, column=0, sticky=tk.W, pady=2, padx=5)
        cipl_shipping_method_values = self.ctx.dropdown_options.get("shipping_methods", [])
        self.cipl_shipping_method = ttk.Combobox(shared_input_frame, values=cipl_shipping_method_values)
        self.cipl_shipping_method.grid(row=1, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)
        if cipl_shipping_method_values:
            self.cipl_shipping_method.set(cipl_shipping_method_values[0])
        ttk.Label(shared_input_frame, text="(对应 CI 模板 F25)").configure(foreground="gray")

        order_data_frame = ttk.LabelFrame(cipl_main_frame, text="订单数据 (PI Data)", padding="10")
        order_data_frame.grid(row=2, column=0, sticky=(tk.W, tk.E), pady=5, padx=5)

        pi_info_frame = ttk.Frame(order_data_frame)
        pi_info_frame.pack(fill="x", expand=True)

        ttk.Label(pi_info_frame, text="Purchaser:").grid(row=0, column=0, sticky=tk.W, pady=2)
        self.cipl_purchaser_val = ttk.Entry(pi_info_frame, state="readonly")
        self.cipl_purchaser_val.grid(row=0, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=2, padx=5)

        ttk.Label(pi_info_frame, text="Invoice No:").grid(row=1, column=0, sticky=tk.W, pady=2)
        self.cipl_invoice_no_val = ttk.Combobox(pi_info_frame, state="readonly")
        self.cipl_invoice_no_val.grid(row=1, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)
        self.cipl_invoice_no_val.bind("<<ComboboxSelected>>", self._on_cipl_invoice_no_selected)

        ttk.Label(pi_info_frame, text="PO No:").grid(row=1, column=2, sticky=tk.W, pady=2)
        self.cipl_po_no_val = ttk.Entry(pi_info_frame, state="readonly")
        self.cipl_po_no_val.grid(row=1, column=3, sticky=(tk.W, tk.E), pady=2, padx=5)

        ttk.Label(pi_info_frame, text="Trade Term:").grid(row=2, column=0, sticky=tk.W, pady=2)
        self.cipl_trade_term_val = ttk.Entry(pi_info_frame, state="readonly")
        self.cipl_trade_term_val.grid(row=2, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)

        ttk.Label(pi_info_frame, text="Payment Term:").grid(row=2, column=2, sticky=tk.W, pady=2)
        self.cipl_payment_term_val = ttk.Entry(pi_info_frame, state="readonly")
        self.cipl_payment_term_val.grid(row=2, column=3, sticky=(tk.W, tk.E), pady=2, padx=5)

        ttk.Label(pi_info_frame, text="Date:").grid(row=3, column=0, sticky=tk.W, pady=2)
        self.cipl_date_val = ttk.Entry(pi_info_frame, state="readonly")
        self.cipl_date_val.grid(row=3, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)

        ttk.Label(pi_info_frame, text="Kulon Attn:").grid(row=3, column=2, sticky=tk.W, pady=2)
        self.cipl_kulon_attn_val = ttk.Entry(pi_info_frame, state="readonly")
        self.cipl_kulon_attn_val.grid(row=3, column=3, sticky=(tk.W, tk.E), pady=2, padx=5)

        pi_info_frame.grid_columnconfigure(1, weight=1)
        pi_info_frame.grid_columnconfigure(3, weight=1)

        edit_toolbar = ttk.Frame(order_data_frame)
        edit_toolbar.pack(fill='x', pady=(10, 4))
        ttk.Label(edit_toolbar, text='双击字段或表格单元格修改本次 CI & PL；总额自动计算，原 PI / 历史不变。',
                  style='Muted.TLabel').pack(side='left')
        ttk.Button(edit_toolbar, text='撤销本次修改', command=self._reset_cipl_draft).pack(side='right')
        ttk.Label(order_data_frame, text="产品明细:").pack(anchor="w", pady=(4, 2))
        self.cipl_products_tree = GridTreeview(order_data_frame, columns=("model", "qty", "price", "amount"), show="headings", height=5)
        self.cipl_products_tree.heading("model", text="型号")
        self.cipl_products_tree.heading("qty", text="数量")
        self.cipl_products_tree.heading("price", text="单价")
        self.cipl_products_tree.heading("amount", text="总额")
        self.cipl_products_tree.column("model", width=150, anchor="center")
        self.cipl_products_tree.column("qty", width=50, anchor="center")
        self.cipl_products_tree.column("price", width=80, anchor="center")
        self.cipl_products_tree.column("amount", width=80, anchor="center")
        self.cipl_products_tree.pack(fill="x", expand=True)

        ttk.Label(order_data_frame, text="包装明细 (Packing List):").pack(anchor="w", pady=(15, 2))
        self.cipl_pl_tree = GridTreeview(order_data_frame, columns=("model", "package", "qty", "gw", "nw", "volume"), show="headings", height=5)
        self.cipl_pl_tree.heading("model", text="型号")
        self.cipl_pl_tree.heading("package", text="箱数")
        self.cipl_pl_tree.heading("qty", text="数量")
        self.cipl_pl_tree.heading("gw", text="毛重(KGS)")
        self.cipl_pl_tree.heading("nw", text="净重(KGS)")
        self.cipl_pl_tree.heading("volume", text="体积(CBM)")
        self.cipl_pl_tree.column("model", width=120, anchor="center")
        self.cipl_pl_tree.column("package", width=68, anchor="center")
        self.cipl_pl_tree.column("qty", width=55, anchor="center")
        self.cipl_pl_tree.column("gw", width=65, anchor="center")
        self.cipl_pl_tree.column("nw", width=65, anchor="center")
        self.cipl_pl_tree.column("volume", width=65, anchor="center")
        self.cipl_pl_tree.pack(fill="x", expand=True)
        self.cipl_products_tree.bind('<Double-1>', self._edit_cipl_product)
        self.cipl_pl_tree.bind('<Double-1>', self._edit_cipl_packing)
        for attr, path in (
            ('cipl_purchaser_val', ('buyer','company_name')),
            ('cipl_po_no_val', ('invoice','po_no')),
            ('cipl_trade_term_val', ('terms','price_term')),
            ('cipl_payment_term_val', ('terms','payment_terms')),
            ('cipl_date_val', ('invoice','offering_date')),
            ('cipl_kulon_attn_val', ('invoice','kulon_attn')),
        ):
            widget = getattr(self, attr)
            widget.bind('<Double-1>', lambda e, w=widget, p=path: self._edit_cipl_header(w, p))
        self.cipl_lcl_warning_var = tk.StringVar(value="")
        self.cipl_lcl_warning_label = tk.Label(
            order_data_frame,
            textvariable=self.cipl_lcl_warning_var,
            fg="red",
            font=("Arial", 8),
            anchor="w",
            justify="left",
        )
        self.cipl_lcl_warning_label.pack(fill="x", pady=(4, 0))
        self.cipl_lcl_warning_label.bind('<Configure>', lambda event:
            self.cipl_lcl_warning_label.configure(wraplength=max(200, event.width - 12)))

        if self.ctx.perm.can(CIPL_GENERATE):
            btn_frame = ttk.Frame(cipl_main_frame)
            btn_frame.grid(row=3, column=0, pady=20)
            ttk.Button(btn_frame, text="生成 CI & PL Word", command=self.generate_cipl_action).pack(side="left", padx=5)
            ttk.Button(btn_frame, text="生成 唛头 Word", command=self.generate_shipping_mark_action).pack(side="left", padx=5)

        self.selected_pi_data = None
        self.selected_pi_orders = []
        self._cipl_order_map = {}

    def _ensure_cipl_draft(self, orders):
        selection = tuple((document_number(order, 'orders'), str(order.get('_service_revision', ''))) for order in orders)
        draft = getattr(self, '_cipl_draft', None)
        if draft is None or draft.selection != selection:
            self._cipl_draft = CIPLDraft(selection)
        return self._cipl_draft

    def _reset_cipl_draft(self):
        self._cipl_draft = None
        self.load_pi_data_for_cipl()

    def _cipl_edit_allowed(self):
        return bool(self.selected_pi_data and self.ctx.perm.can(CIPL_GENERATE))

    def _edit_cipl_header(self, widget, path):
        if not self._cipl_edit_allowed():
            return
        def save(value):
            self._cipl_draft.set_header(path, value)
            self.load_pi_data_for_cipl()
        labels = {'company_name':'客户公司名','po_no':'采购订单号','price_term':'贸易条款',
                  'payment_terms':'付款方式','offering_date':'日期','kulon_attn':'业务联系人'}
        edit_value(self.root, labels[path[1]], widget.get(), save)

    def _edit_cipl_product(self, event):
        if not self._cipl_edit_allowed():
            return
        tree = self.cipl_products_tree
        item, column = tree.identify_row(event.y), tree.identify_column(event.x)
        fields = {'#1':'model', '#2':'qty', '#3':'unit_price'}
        if not item or column not in fields:
            return
        index, field = tree.index(item), fields[column]
        product = self.selected_pi_data['products'][index]
        def save(value):
            draft = self._cipl_draft
            if field in ('model', 'qty') and (draft.packing_rows or draft.totals):
                if not messagebox.askyesno('重新核对包装', '修改型号或数量会清除本次手填的包装修订，是否继续？', parent=self.root):
                    return False
            draft.set_product(index, field, value)
            self.load_pi_data_for_cipl()
        edit_value(self.root, tree.heading(column, 'text'), product.get(field, ''), save)

    def _edit_cipl_packing(self, event):
        if not self._cipl_edit_allowed():
            return
        tree = self.cipl_pl_tree
        item, column = tree.identify_row(event.y), tree.identify_column(event.x)
        fields = {'#2':'cartons', '#4':'gw', '#5':'nw', '#6':'volume'}
        if not item or column not in fields:
            return
        values, field = tree.item(item, 'values'), fields[column]
        index = None if values[0] == 'TOTAL' else tree.index(item)
        if index is None:
            number = self._cipl_visible_totals.get(field, 0)
            if field in self._cipl_visible_totals.get('unknown_fields', []):
                number = ''
        else:
            row = self._cipl_visible_packing[index]
            number = row.get('num_ctns' if field == 'cartons' else field, 0)
            if not row.get('pcs_per_ctn') and field not in row.get('packing_known_fields', []):
                number = ''
        def save(value):
            self._cipl_draft.set_packing(index, field, value)
            self.load_pi_data_for_cipl()
        edit_value(self.root, ('合计 · ' if index is None else str(values[0]) + ' · ') + tree.heading(column, 'text'), number, save)

    def on_show(self):
        """Load PI records created in this delivery installation."""
        self.refresh_order_list()

    @staticmethod
    def _filter_pi_order_invoice_nos(invoice_nos, order_map, query):
        terms = str(query or "").strip().casefold().split()
        if not terms:
            return list(invoice_nos or [])

        matches = []
        for invoice_no in invoice_nos or []:
            order = (order_map or {}).get(invoice_no) or {}
            invoice = order.get("invoice") or {}
            buyer = order.get("buyer") or {}
            searchable = "\n".join(
                str(value or "").casefold()
                for value in (
                    invoice_no,
                    invoice.get("invoice_no"),
                    buyer.get("company_name"),
                    invoice.get("po_no"),
                )
            )
            if all(term in searchable for term in terms):
                matches.append(invoice_no)
        return matches

    def _set_pi_order_dropdown_expanded(self, expanded):
        self._pi_order_dropdown_expanded = bool(expanded)
        if self._pi_order_dropdown_expanded:
            self.pi_order_dropdown_panel.grid()
            self.pi_order_dropdown_button.configure(text="▲")
        else:
            self.pi_order_dropdown_panel.grid_remove()
            self.pi_order_dropdown_button.configure(text="▼")

    def _toggle_pi_order_dropdown(self):
        self._set_pi_order_dropdown_expanded(
            not getattr(self, "_pi_order_dropdown_expanded", False)
        )

    def _bind_pi_order_mousewheel(self, *widgets):
        for widget in widgets:
            widget.bind("<MouseWheel>", self._on_pi_order_mousewheel, add="+")

    def _on_pi_order_mousewheel(self, event):
        delta = getattr(event, "delta", 0)
        if delta:
            scroll_units = int(-delta / 120)
            if scroll_units == 0:
                scroll_units = -1 if delta > 0 else 1
            self.pi_order_canvas.yview_scroll(scroll_units, "units")
        return "break"

    def _on_pi_order_search_changed(self, *_args):
        query = self.pi_order_search_var.get()
        if query.strip():
            self._set_pi_order_dropdown_expanded(True)
        self._apply_pi_order_filter()

    def _apply_pi_order_filter(self):
        query_var = getattr(self, "pi_order_search_var", None)
        query = query_var.get() if query_var is not None else ""
        invoice_nos = getattr(
            self,
            "_pi_order_invoice_nos",
            list(getattr(self, "pi_order_checkbuttons", {})),
        )
        visible_nos = self._filter_pi_order_invoice_nos(
            invoice_nos,
            getattr(self, "_cipl_order_map", {}),
            query,
        )
        checkbuttons = getattr(self, "pi_order_checkbuttons", {})
        for checkbutton in checkbuttons.values():
            checkbutton.grid_remove()
        for row, invoice_no in enumerate(visible_nos):
            checkbutton = checkbuttons.get(invoice_no)
            if checkbutton is not None:
                checkbutton.grid(
                    row=row,
                    column=0,
                    sticky=(tk.W, tk.E),
                    padx=4,
                    pady=2,
                )

        empty_label = getattr(self, "pi_order_empty_label", None)
        if empty_label is not None:
            if visible_nos:
                empty_label.grid_remove()
            else:
                empty_label.grid(
                    row=0,
                    column=0,
                    sticky=tk.W,
                    padx=6,
                    pady=6,
                )
        canvas = getattr(self, "pi_order_canvas", None)
        if canvas is not None:
            canvas.yview_moveto(0)

    def _selected_invoice_nos(self):
        order_vars = getattr(self, "pi_order_vars", None)
        if isinstance(order_vars, dict):
            return [
                invoice_no
                for invoice_no, selected_var in order_vars.items()
                if bool(selected_var.get())
            ]

        # 兼容旧列表控件以及不创建 Tk 窗口的单元测试。
        order_selection = getattr(self, "pi_order_selection", None)
        if order_selection is None:
            return []
        return [order_selection.get(index) for index in order_selection.curselection()]

    def _set_selected_invoice_nos(self, invoice_nos):
        selected_set = set(invoice_nos or [])
        order_vars = getattr(self, "pi_order_vars", None)
        if isinstance(order_vars, dict):
            for invoice_no, selected_var in order_vars.items():
                selected_var.set(invoice_no in selected_set)
            self._sync_pi_order_check_states()
            return

        order_selection = getattr(self, "pi_order_selection", None)
        if order_selection is None:
            return
        order_selection.selection_clear(0, tk.END)
        for index in range(order_selection.size()):
            if order_selection.get(index) in selected_set:
                order_selection.selection_set(index)

    def _order_customer_id(self, order):
        clients = []
        ctx = getattr(self, "ctx", None)
        if ctx is not None:
            clients = (getattr(ctx, "clients_data", {}) or {}).get("clients", []) or []
        return resolve_order_customer_id(order, clients)

    def _buyer_key(self, order):
        customer_id = self._order_customer_id(order)
        if customer_id:
            return f"id:{customer_id.lower()}"
        buyer = (order or {}).get("buyer") or {}
        return f"legacy:{str(buyer.get('company_name') or '').strip().casefold()}"

    @staticmethod
    def _unique_join(values, sep=" / "):
        result = []
        seen = set()
        for value in values:
            text = str(value or "").strip()
            key = text.lower()
            if text and key not in seen:
                seen.add(key)
                result.append(text)
        return sep.join(result)

    @staticmethod
    def _to_amount(value):
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            text = str(value or "").replace(",", "").strip()
            for prefix in ("US$", "HK$", "A$", "C$", "S$", "$", "€", "£", "¥", "￥"):
                text = text.replace(prefix, "")
            try:
                return float(text or 0)
            except (TypeError, ValueError):
                return 0.0

    def _same_currency(self, orders):
        codes = {
            str((order.get("bank") or {}).get("currency_code") or order.get("currency_code") or "").strip().upper()
            for order in orders
        }
        codes.discard("")
        symbols = {
            str((order.get("fees") or {}).get("currency_symbol") or "").strip()
            for order in orders
        }
        symbols.discard("")
        return len(codes) <= 1 and len(symbols) <= 1

    @staticmethod
    def _invoice_recency_key(order):
        invoice = (order or {}).get("invoice") or {}
        invoice_no = str(invoice.get("invoice_no") or "")
        for part in invoice_no.split("-"):
            if len(part) == 6 and part.isdigit():
                try:
                    return datetime.strptime(part, "%y%m%d")
                except ValueError:
                    pass

        offering_date = str(invoice.get("offering_date") or "").strip()
        for date_format in ("%Y-%m-%d", "%d-%b-%y", "%d-%b-%Y", "%Y/%m/%d", "%d/%m/%Y"):
            try:
                return datetime.strptime(offering_date, date_format)
            except ValueError:
                continue
        return datetime.min

    def _order_selection_error(self, orders):
        orders = [order for order in orders if isinstance(order, dict)]
        if not orders:
            return ""
        if hasattr(self, "ctx") and len(orders) > 1 and any(not self._order_customer_id(order) for order in orders):
            return "部分 PI 没有关联唯一客户，请先在 PI 模块保存客户信息后再合并"
        if len({self._buyer_key(order) for order in orders}) > 1:
            return "只能选择同一个客户的 PI 订单"
        if not self._same_currency(orders):
            return "所选 PI 订单币种不同，不能合并生成 CI & PL"
        return ""

    def _on_pi_order_toggle(self, invoice_no):
        selected_orders = [
            self._cipl_order_map.get(no)
            for no in self._selected_invoice_nos()
        ]
        error = self._order_selection_error(selected_orders)
        selected_var = self.pi_order_vars.get(invoice_no)
        if error and selected_var is not None and selected_var.get():
            selected_var.set(False)
            messagebox.showwarning("提示", error)
        self._sync_pi_order_check_states()
        self.load_pi_data_for_cipl()

    def _sync_pi_order_check_states(self):
        order_vars = getattr(self, "pi_order_vars", {})
        checkbuttons = getattr(self, "pi_order_checkbuttons", {})
        selected_nos = self._selected_invoice_nos()
        selected_orders = [
            self._cipl_order_map.get(no)
            for no in selected_nos
            if isinstance(self._cipl_order_map.get(no), dict)
        ]

        for invoice_no, checkbutton in checkbuttons.items():
            if order_vars[invoice_no].get() or not selected_orders:
                state = "normal"
            else:
                candidate = self._cipl_order_map.get(invoice_no)
                state = "normal" if not self._order_selection_error(selected_orders + [candidate]) else "disabled"
            checkbutton.configure(state=state)

        status_var = getattr(self, "pi_order_status_var", None)
        if status_var is None:
            return
        if not selected_orders:
            status_var.set("未选择订单")
            return
        buyer_name = ((selected_orders[0].get("buyer") or {}).get("company_name") or "").strip()
        status = f"已选择 {len(selected_orders)} 份"
        status_var.set(f"{status} · {buyer_name}" if buyer_name else status)

    def _render_pi_order_checkboxes(self, invoice_nos, selected_nos=None):
        for child in self.pi_order_check_frame.winfo_children():
            child.destroy()

        invoice_nos = list(invoice_nos or [])
        selected_set = set(selected_nos or [])
        self._pi_order_invoice_nos = invoice_nos
        self.pi_order_vars = {}
        self.pi_order_checkbuttons = {}
        for row, invoice_no in enumerate(invoice_nos):
            order = self._cipl_order_map.get(invoice_no) or {}
            buyer_name = ((order.get("buyer") or {}).get("company_name") or "").strip()
            label = f"{invoice_no}  |  {buyer_name}" if buyer_name else invoice_no
            selected_var = tk.BooleanVar(value=invoice_no in selected_set)
            checkbutton = ttk.Checkbutton(
                self.pi_order_check_frame,
                text=label,
                variable=selected_var,
                command=lambda no=invoice_no: self._on_pi_order_toggle(no),
            )
            checkbutton.grid(row=row, column=0, sticky=(tk.W, tk.E), padx=4, pady=2)
            self._bind_pi_order_mousewheel(checkbutton)
            self.pi_order_vars[invoice_no] = selected_var
            self.pi_order_checkbuttons[invoice_no] = checkbutton

        self.pi_order_empty_label = ttk.Label(
            self.pi_order_check_frame,
            text="没有匹配的 PI 订单",
            foreground="gray",
        )
        self._bind_pi_order_mousewheel(self.pi_order_empty_label)
        self.pi_order_check_frame.grid_columnconfigure(0, weight=1)
        self._apply_pi_order_filter()
        self._sync_pi_order_check_states()

    def _merge_pi_orders_for_cipl(self, orders):
        orders = [deepcopy(order) for order in orders if isinstance(order, dict)]
        if not orders:
            return None
        base = max(orders, key=self._invoice_recency_key)
        invoice_nos = [(order.get("invoice") or {}).get("invoice_no", "") for order in orders]
        po_nos = [(order.get("invoice") or {}).get("po_no", "") for order in orders]
        products = []
        for order in orders:
            source_invoice = (order.get("invoice") or {}).get("invoice_no", "")
            for product in order.get("products", []) or []:
                item = deepcopy(product)
                item["source_invoice_no"] = source_invoice
                item["line_no"] = len(products) + 1
                products.append(item)

        fees = deepcopy(base.get("fees") or {})
        fees.update(merge_invoice_fees(orders))

        invoice = deepcopy(base.get("invoice") or {})
        invoice["invoice_no"] = (base.get("invoice") or {}).get("invoice_no", "")
        invoice["po_no"] = self._unique_join(po_nos)
        merged = deepcopy(base)
        merged["invoice"] = invoice
        merged["products"] = products
        merged["packing_sources"] = [
            {"invoice": deepcopy(order.get("invoice") or {}),
             "products": deepcopy(order.get("products") or []),
             "terms": deepcopy(order.get("terms") or {})}
            for order in orders
        ]
        merged["fees"] = fees
        merged["merged_invoice_nos"] = list(dict.fromkeys(no for no in invoice_nos if no))
        merged["source_pi_ids"] = list(dict.fromkeys(
            str(order.get("pi_id") or order.get("order_id") or
                f"PI_{(order.get('invoice') or {}).get('invoice_no', '')}").strip()
            for order in orders
            if str(order.get("pi_id") or order.get("order_id") or
                   f"PI_{(order.get('invoice') or {}).get('invoice_no', '')}").strip()
        ))
        resolved_customer_id = self._order_customer_id(base)
        if resolved_customer_id:
            merged.setdefault("buyer", {})["customer_id"] = resolved_customer_id
        merged["order_id"] = "CIPL_" + sanitize_filename_component(invoice["invoice_no"] or "MERGED")
        return merged

    def _source_invoice_data(self, invoice_no):
        for order in getattr(self, "selected_pi_orders", []) or []:
            invoice = (order or {}).get("invoice") or {}
            if str(invoice.get("invoice_no") or "").strip() == invoice_no:
                return invoice
        return {}

    @staticmethod
    def _set_readonly_val(widget, value):
        widget.config(state="normal")
        widget.delete(0, tk.END)
        widget.insert(0, str(value or ""))
        widget.config(state="readonly")

    def _on_cipl_invoice_no_selected(self, event=None):
        invoice_no = self.cipl_invoice_no_val.get().strip()
        source_invoice = self._source_invoice_data(invoice_no)
        if source_invoice:
            self._set_readonly_val(self.cipl_date_val, source_invoice.get("offering_date", ""))
            self._set_readonly_val(self.cipl_kulon_attn_val, source_invoice.get("kulon_attn", ""))

    def _selected_orders_for_cipl(self, warn=True):
        selected_nos = self._selected_invoice_nos()
        try:
            _, records = load_documents(ORDER_FILE, 'orders')
            orders = [find_document(records, 'orders', no, self.ctx.perm) for no in selected_nos]
        except (OSError, DocumentAccessError) as exc:
            if warn:
                messagebox.showwarning("无法读取 PI", str(exc))
            return []
        if not orders:
            return []
        error = self._order_selection_error(orders)
        if error:
            if warn:
                messagebox.showwarning("提示", error)
            return []
        return orders

    def _build_cipl_document_data(self):
        """组装 CI&PL Word 生成使用的数据。"""
        selected = self._selected_orders_for_cipl(warn=True)
        if not selected:
            self.selected_pi_orders = []
            self.selected_pi_data = None
            return None, False
        self.selected_pi_orders = selected
        self.selected_pi_data = self._merge_pi_orders_for_cipl(selected)
        data = deepcopy(self.selected_pi_data)
        invoice_widget = getattr(self, "cipl_invoice_no_val", None)
        selected_invoice_no = invoice_widget.get().strip() if invoice_widget is not None else ""
        if selected_invoice_no:
            if selected_invoice_no not in [document_number(row, 'orders') for row in selected]:
                raise DocumentAccessError('发票号不在当前有权访问的 PI 选择中，请刷新')
            invoice = data.setdefault("invoice", {})
            invoice["invoice_no"] = selected_invoice_no
            source_invoice = self._source_invoice_data(selected_invoice_no)
            for field in ("offering_date", "kulon_attn"):
                if field in source_invoice:
                    invoice[field] = source_invoice[field]
            data["order_id"] = "CIPL_" + sanitize_filename_component(selected_invoice_no)
        data["destination"] = self.cipl_destination.get().strip()
        data["shipping_method"] = self.cipl_shipping_method.get().strip()
        draft = self._ensure_cipl_draft(selected)
        data = draft.apply(data)
        products_pl, totals, needs_manual_warning = build_cipl_packing(
            data, self._build_pl_rows, catalog=getattr(self.ctx, 'products_data', {}))
        products_pl, totals = draft.apply_packing(products_pl, totals)
        data["products_pl"] = products_pl
        data.pop('packing_totals', None)
        if 'catalog_matches' in totals or totals.get('summary_invoices') or draft.packing_rows or draft.totals:
            data['packing_totals'] = totals
        return data, needs_manual_warning

    def import_existing_pi_action(self):
        """Import an existing local PI Word/Excel file into the local workflow."""
        filepaths = filedialog.askopenfilenames(
            title="选择 PI 文件（可多选）",
            filetypes=[
                ("PI Word / Excel 文件", "*.docx *.xlsx *.xlsm *.xltx *.xltm *.xls"),
                ("Word 文件", "*.docx"),
                ("Excel 文件", "*.xlsx *.xlsm *.xltx *.xltm *.xls"),
                ("所有文件", "*.*"),
            ],
        )
        if not filepaths:
            return
        try:
            with document_guard(ORDER_FILE):
                return self._import_existing_pi_action(filepaths)
        except (OSError, DocumentAccessError) as exc:
            messagebox.showerror("无法导入 PI", str(exc), parent=self.root)

    def _import_existing_pi_action(self, filepaths):
        from core.pi_importer import import_pi_from_file

        # Parse every file first: the server collection is read afterwards, so the
        # read→write window does not include document parsing.
        parsed = []
        errors = []
        for filepath in filepaths:
            try:
                order = import_pi_from_file(filepath)
                invoice_no = str((order.get("invoice") or {}).get("invoice_no") or "").strip()
                if not invoice_no:
                    errors.append(f"{os.path.basename(filepath)}: 未找到发票号")
                    continue
                order.setdefault("order_id", f"PI_{invoice_no}")
                order.setdefault("pi_id", f"PI_{invoice_no}")
                order["created_by"] = self._cipl_username()
                order.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M"))
                parsed.append((invoice_no, order))
            except Exception as exc:
                errors.append(f"{os.path.basename(filepath)}: {exc}")
        imported = []
        if parsed:
            imported, save_error = self._save_imported_orders(parsed)
            if save_error:
                errors.append(save_error)
        self.refresh_order_list()
        if imported:
            self._set_selected_invoice_nos([imported[-1]])
            self.load_pi_data_for_cipl()
        parts = []
        if imported:
            parts.append("成功导入：\n" + "\n".join(imported))
        if errors:
            parts.append("导入失败：\n" + "\n".join(errors))
        if parts:
            messagebox.showinfo("导入结果", "\n\n".join(parts), parent=self.root)

    def _save_imported_orders(self, parsed, attempts=3):
        """Save imported PI records; only a stale revision is retried."""
        from utils.json_storage import JsonConflictError

        numbers = [number for number, _ in parsed]
        for attempt in range(attempts):
            log_data, orders = load_documents(ORDER_FILE, 'orders')
            try:
                for _, order in parsed:
                    upsert_document(orders, 'orders', order, self.ctx.perm)
            except DocumentAccessError as exc:
                return [], str(exc)
            log_data["orders"] = orders
            try:
                if save_json_data(ORDER_FILE, log_data, raise_on_conflict=True):
                    return numbers, ''
            except JsonConflictError:
                # A colleague saved PI records between our read and write; the
                # record list is untouched on the server, so reread and retry.
                time.sleep(0.05 * (attempt + 1))
                continue
            return [], write_failure_text('PI 记录保存失败，请刷新后重试')
        return [], '同事同时在保存 PI 记录，请稍后重试'

    def _cipl_username(self):
        return (
            getattr(self.ctx.perm, "username", "")
            or (getattr(self.ctx, "current_user", {}) or {}).get("username", "")
        )

    def _cipl_can_view_all_orders(self):
        return is_document_admin(getattr(getattr(self, 'ctx', None), 'perm', None))

    def _cipl_order_is_visible(self, order):
        return can_access_document(getattr(getattr(self, 'ctx', None), 'perm', None), order)

    def refresh_order_list(self):
        """Refresh PI records created or imported on this installation."""
        selected_before_refresh = set(self._selected_invoice_nos())
        self._cipl_order_map = {}
        try:
            _, orders = load_documents(ORDER_FILE, 'orders')
        except (OSError, DocumentAccessError) as exc:
            orders = []
            messagebox.showwarning("无法读取 PI", str(exc))
        for order in orders:
            if not self._cipl_order_is_visible(order):
                continue
            invoice_no = str(((order.get("invoice") or {}).get("invoice_no")) or "").strip()
            if invoice_no:
                try:
                    find_document(orders, 'orders', invoice_no, self.ctx.perm)
                except DocumentAccessError:
                    continue
                self._cipl_order_map[invoice_no] = order
        invoice_nos = list(self._cipl_order_map)

        sorted_nos = sorted(invoice_nos, reverse=True)
        self._render_pi_order_checkboxes(
            sorted_nos,
            selected_nos=selected_before_refresh.intersection(sorted_nos),
        )
        self.load_pi_data_for_cipl()

    def delete_order_action(self):
        try:
            with document_guard(ORDER_FILE):
                return self._delete_order_action()
        except (OSError, DocumentAccessError) as exc:
            messagebox.showerror("无法删除 PI", str(exc), parent=self.root)

    def _delete_order_action(self):
        from controlled.client import client_mode, get_client
        server_records = client_mode() and get_client().local_documents
        if server_records and self.ctx.perm.role != 'admin':
            raise DocumentAccessError('服务器保留业务历史，业务员不能删除PI记录')
        selected = self._selected_invoice_nos()
        if not selected:
            messagebox.showwarning("提示", "请先选择要删除的 PI 记录", parent=self.root)
            return
        if not messagebox.askyesno(
            "确认删除",
            f"确定删除{'服务器' if server_records else '本机'} PI 记录：{'、'.join(selected)}？\n已生成的 Word 文件不会被删除。",
            parent=self.root,
        ):
            return
        log_data, orders = load_documents(ORDER_FILE, 'orders')
        # Authorize the entire selection before changing anything.
        for number in selected:
            find_document(orders, 'orders', number, self.ctx.perm)
        selected_set = {number_key(no, 'orders') for no in selected}
        log_data["orders"] = [order for order in orders
            if not document_number(order, 'orders') or number_key(document_number(order, 'orders'), 'orders') not in selected_set]
        if save_json_data(ORDER_FILE, log_data):
            self.refresh_order_list()
            messagebox.showinfo("成功", f"{'服务器' if server_records else '本机'} PI 记录已删除。", parent=self.root)
        else:
            messagebox.showerror("失败", "无法保存 PI 记录。", parent=self.root)

    def load_pi_data_for_cipl(self, event=None):
        selected_orders = self._selected_orders_for_cipl(warn=True)
        self.selected_pi_orders = selected_orders
        try:
            self.selected_pi_data = self._merge_pi_orders_for_cipl(selected_orders)
            draft = self._ensure_cipl_draft(selected_orders)
            if self.selected_pi_data:
                self.selected_pi_data = draft.apply(self.selected_pi_data)
        except ValueError as exc:
            self.selected_pi_data = None
            messagebox.showwarning('PI 金额异常', str(exc))

        for item in self.cipl_products_tree.get_children():
            self.cipl_products_tree.delete(item)
        for item in self.cipl_pl_tree.get_children():
            self.cipl_pl_tree.delete(item)

        if self.selected_pi_data:
            buyer = self.selected_pi_data.get("buyer", {})
            invoice = self.selected_pi_data.get("invoice", {})
            terms = self.selected_pi_data.get("terms", {})
            products = self.selected_pi_data.get("products", [])

            self._set_readonly_val(self.cipl_purchaser_val, buyer.get("company_name", ""))
            invoice_options = self.selected_pi_data.get("merged_invoice_nos", [])
            self.cipl_invoice_no_val.configure(values=invoice_options)
            self.cipl_invoice_no_val.set(invoice.get("invoice_no", ""))
            self._set_readonly_val(self.cipl_po_no_val, invoice.get("po_no", ""))
            self._set_readonly_val(self.cipl_trade_term_val, terms.get("price_term", ""))
            self._set_readonly_val(self.cipl_payment_term_val, terms.get("payment_terms", ""))
            self._set_readonly_val(self.cipl_date_val, invoice.get("offering_date", ""))
            self._set_readonly_val(self.cipl_kulon_attn_val, invoice.get("kulon_attn", ""))

            symbol = self._get_currency_symbol()
            for product in products:
                price_val = product.get("unit_price", 0)
                amount_val = product.get("line_amount", 0)
                self.cipl_products_tree.insert("", tk.END, values=(
                    product.get("model", ""),
                    product.get("qty", ""),
                    f"{symbol}{money_amount(price_val):.2f}" if isinstance(price_val, (int, float)) else price_val,
                    f"{symbol}{money_amount(amount_val):.2f}" if isinstance(amount_val, (int, float)) else amount_val,
                ))

            pl_rows, totals, needs_manual_warning = build_cipl_packing(
                self.selected_pi_data, self._build_pl_rows, catalog=getattr(self.ctx, 'products_data', {}))
            pl_rows, totals = draft.apply_packing(pl_rows, totals)
            self._cipl_visible_packing, self._cipl_visible_totals = pl_rows, totals
            summary_note = (
                (f"已识别 PI 总箱数：{totals['cartons']} 箱（见 TOTAL）；" if 'cartons' not in totals.get('unknown_fields', []) else "包装合计采用 PI 原文汇总；")
                + "原文未提供逐型号箱数、重量和体积，明细留空；可双击补充实际分配。"
                + ("净重未提供，留空待核对。" if 'nw' in totals.get('unknown_fields', []) else "")
                if totals.get('summary_invoices') else ""
            )
            if draft.packing_rows or draft.totals:
                summary_note = '包装已作本次修订；手填合计优先采用，逐型号未提供的数据保持空白。'
            catalog_note = ''
            if totals.get('catalog_matches'):
                catalog_note = ' 已按型号匹配产品库包装规格；规格完整的 PI 按原拼箱算法计算。'
            if totals.get('catalog_unmatched'):
                catalog_note += ' 未找到唯一有效包装规格：' + '、'.join(totals['catalog_unmatched']) + '；有原文合计则保留该 PI 汇总，否则待补充。'
            differences = packing_comparison_text(totals)
            if differences:
                catalog_note += '\n与原 PI 合计不一致，请核对：' + differences.replace('\n', '；')
            self.cipl_lcl_warning_var.set(
                ("提示：拼箱合计不足 1 箱，系统已按占比最大型号分配 1 箱；请核对包装。"
                 if needs_manual_warning else "") + summary_note + catalog_note
                + (' 本次商品已修改，请双击包装明细或合计核对包装数据。' if draft.products else '')
            )

            for row_data in pl_rows:
                num_ctns = row_data["num_ctns"]
                ctn_text = "Carton" if num_ctns == 1 else "Cartons"
                known = set(row_data.get('packing_known_fields') or [])
                package_text = f"{num_ctns} {ctn_text}" if row_data["pcs_per_ctn"] > 0 or 'cartons' in known else ""
                self.cipl_pl_tree.insert("", tk.END, values=(
                    row_data["model"],
                    package_text,
                    f"{self._format_display_number(row_data['qty'])} Pcs",
                    f"{row_data['gw']:.2f}" if row_data["pcs_per_ctn"] > 0 or 'gw' in known else "",
                    f"{row_data['nw']:.2f}" if row_data["pcs_per_ctn"] > 0 or 'nw' in known else "",
                    f"{row_data['volume']:.3f}" if row_data["pcs_per_ctn"] > 0 or 'volume' in known else "",
                ))

            total_ctn_text = "Carton" if totals["cartons"] == 1 else "Cartons"
            self.cipl_pl_tree.insert("", tk.END, values=(
                "TOTAL",
                f"{totals['cartons']} {total_ctn_text}" if 'cartons' not in totals.get('unknown_fields', []) else "",
                f"{self._format_display_number(totals['qty'])} PCS",
                f"{totals['gw']:.2f}" if 'gw' not in totals.get('unknown_fields', []) else "",
                f"{totals['nw']:.2f}" if 'nw' not in totals.get('unknown_fields', []) else "",
                f"{totals['volume']:.3f}" if 'volume' not in totals.get('unknown_fields', []) else "",
            ))
        else:
            self.cipl_invoice_no_val.configure(values=())
            self.cipl_invoice_no_val.set("")
            for widget in [
                self.cipl_purchaser_val, self.cipl_po_no_val,
                self.cipl_trade_term_val, self.cipl_payment_term_val, self.cipl_date_val,
                self.cipl_kulon_attn_val,
            ]:
                self._set_readonly_val(widget, "")
            self.cipl_lcl_warning_var.set("")
    def generate_cipl_action(self):
        try:
            with document_guard(ORDER_FILE):
                return self._generate_cipl_action()
        except (OSError, DocumentAccessError) as exc:
            messagebox.showerror("无法生成 CI & PL", str(exc))

    def generate_shipping_mark_action(self):
        try:
            with document_guard(ORDER_FILE):
                return self._generate_shipping_mark_action()
        except (OSError, DocumentAccessError) as exc:
            messagebox.showerror("无法生成唛头", str(exc))

    def _generate_shipping_mark_action(self):
        if not getattr(self, 'selected_pi_data', None):
            messagebox.showerror("错误", "请先选择同一客户的 PI 订单")
            return
        if not self._ensure_output_dir_selected():
            return
        try:
            data, _ = self._build_cipl_document_data()
            if not data:
                raise ValueError("未找到 PI 订单数据")
            invoice_no = (data.get("invoice") or {}).get("invoice_no", "Unknown")
            safe_no = sanitize_filename_component(invoice_no)
            authorize_output_path(
                os.path.join(self.ctx.output_dir, 'Shipping Mark For ' + safe_no + '.docx'),
                self.ctx.perm, ORDER_FILE, QUOTATION_FILE,
            )
            out_path, values = generate_shipping_mark_docx(data, self.ctx.output_dir, safe_no)
            warning = shipping_mark_warning(values)
            if warning:
                messagebox.showwarning('唛头国家代码需核对', warning + f'\n\n已生成：\n{out_path}')
            else:
                messagebox.showinfo(
                    '成功',
                    f'唛头 Word 已生成：\n{out_path}\n\n'
                    f'唛头：{values["mark"]}    共 {values["cartons"]} 箱（每页 2 个唛头）\n'
                    f'请核对后自行另存为 PDF。',
                )
            try:
                os.startfile(self.ctx.output_dir)
            except OSError:
                pass
        except Exception as e:
            messagebox.showerror("错误", f"生成唛头失败: {e}")

    def _generate_cipl_action(self):
        if not hasattr(self, 'selected_pi_data') or not self.selected_pi_data:
            messagebox.showerror("错误", "请先选择同一客户的 PI 订单")
            return

        destination = self.cipl_destination.get().strip()
        shipping_method = self.cipl_shipping_method.get().strip()

        if not shipping_method:
            messagebox.showwarning("提示", "请选择货运方式")
            return

        if not self._ensure_output_dir_selected():
            return

        try:
            data, needs_manual_warning = self._build_cipl_document_data()
            if not data:
                raise ValueError("未找到 PI 订单数据")

            differences = packing_comparison_text(data.get('packing_totals') or {})
            if differences and not messagebox.askyesno(
                '包装合计与原 PI 不一致',
                differences + '\n\n是否确认采用本次页面的包装数据生成？\n选择“否”可返回双击修改，原 PI 不会改变。',
                parent=self.root,
            ):
                return

            invoice_no = data.get("invoice", {}).get("invoice_no", "Unknown")
            safe_no = sanitize_filename_component(invoice_no)
            authorize_output_path(os.path.join(self.ctx.output_dir, 'CI & PL For ' + safe_no + '.docx'), self.ctx.perm, ORDER_FILE, QUOTATION_FILE)
            out_path = generate_cipl_docx(
                data,
                self.ctx.output_dir,
                safe_no,
                self.ctx.config_data.get("cipl_settings", {}),
            )
            
            from controlled.client import client_mode, get_client
            client = get_client() if client_mode() else None
            operation_id = None
            if client:
                from secrets import token_hex
                operation_id = token_hex(32)
                client.report_cipl_generated(
                    data, getattr(self, 'selected_pi_orders', []), invoice_no, operation_id=operation_id,
                )
            if client and not client.local_documents:
                self._last_cipl_archive_id = None
                try:
                    self._last_cipl_archive_id = client.archive_cipl(
                        self.selected_pi_orders, invoice_no, out_path, operation_id=operation_id,
                    )
                    messagebox.showinfo('成功', f'CI & PL Word 已生成：\n{out_path}\n\n服务器归档已确认。\n请核对后自行另存为 PDF。')
                except (OSError, ValueError) as exc:
                    messagebox.showwarning('CI & PL 已生成，但服务器归档未确认',
                        f'本机文件已保留：\n{out_path}\n\n{exc}\n请保留原文件并核对，未改为本机业务库。')
                try:
                    os.startfile(self.ctx.output_dir)
                except OSError:
                    pass
                return
            try:
                archive_result = archive_document_files(
                    "CI_PL",
                    (data.get("buyer") or {}).get("company_name", "") or invoice_no,
                    {
                        "docx": out_path,
                    },
                )
            except Exception as archive_exc:
                archive_result = {"archive_error": str(archive_exc)}

            archive_path = archive_result.get("archive_docx_path", "")
            if client:
                client.report_analytics_event('cipl', 'archive', {
                    'operation_id': operation_id, 'invoice_no': invoice_no,
                    'archive_status': 'succeeded' if archive_path else 'failed',
                    'archive_location': 'local',
                }, event_id=operation_id + ':local-archive')
            if needs_manual_warning:
                messagebox.showwarning(
                    "提示",
                    "当前拼箱合计不足1箱，系统已按占比最大型号分配1箱；请手动核对并修改生成后的模板箱数。"
                )
            if archive_path:
                messagebox.showinfo(
                    "成功",
                    f"CI & PL Word 已生成：\n{out_path}\n\n"
                    f"本地归档：\n{archive_path}\n\n"
                    f"请先核对原文件数据，确认无误后再自行另存为 PDF。\n\n"
                    f"产品行数: {len(data.get('products', []) or [])}",
                )
            else:
                messagebox.showwarning(
                    "CI & PL 已生成，但本地归档失败",
                    f"CI & PL 已保存在本机：\n{out_path}\n\n"
                    f"本地归档失败：{archive_result.get('archive_error') or '未生成归档路径'}",
                )
            # 自动打开存储文件夹
            try:
                os.startfile(self.ctx.output_dir)
            except Exception:
                pass
        except Exception as e:
            messagebox.showerror("错误", f"生成 CI & PL 失败: {e}")
