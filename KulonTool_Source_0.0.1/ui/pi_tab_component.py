from ui.components import Canvas, Toplevel
import os
import re
import math
import hashlib
import json
import zipfile
from datetime import datetime, date
from decimal import Decimal, InvalidOperation

import tkinter as tk
from tkinter import filedialog
from ui import feedback as messagebox
from ui import components as ttk
from config import CUFT_TO_CBM, CLIENTS_FILE, ORDER_FILE, QUOTATION_FILE
from utils.document_archive import archive_document_files
from utils.app_logger import get_logger
from utils.customer_search import customer_document_code, search_clients
from utils.data_handler import load_json_data, save_json_data
from core.document_access import (
    DocumentAccessError, document_guard, load_documents, find_document,
    prepare_document, upsert_document, can_access_document,
    authorize_output_path,
    document_number, number_key,
)
from utils.calculations import (
    parse_amount, normalize_packing_input, parse_packing_components,
    calculate_quotation_valid_date, calculate_gross_weight_with_buffer, round_up_cbm,
    money_amount, line_amount, money_total, fee_display_and_amount,
)
from core.excel_generator import get_buyer_address, sanitize_filename_component
from core.pi_word_generator import generate_pi_docx
from ui.dialogs import fit_toplevel_to_screen, open_add_client_window, prompt_for_packing
from ui.fumamx_customer_adapter import (
    load_customer_contacts_async,
    refresh_customers_async,
)


log = get_logger("pi_tab")

# Currencies offered in the PI bank dropdown even when no bank account is
# configured for them yet; configured bank currencies are added on top.
PI_DEFAULT_CURRENCIES = ("USD", "EUR", "RMB")


class PITabComponent:
    """PI 形式发票 Tab 组件（从 PITabMixin 拆出，组合替代继承）。

    注入：ctx + root + ensure_output_dir + load_order_log + refresh_cipl_order_list。
    _show/_hide_suggestion_popup 在本组件内定义（原来在 PITabMixin），
    供 Quotation/Calc/SearchModel 组件注入使用。
    _suggestion_popups 状态从 main_window.__init__ 迁入本组件。
    current_currency_symbol 在本组件内维护（PI 选择货币时更新）。
    """

    def __init__(self, ctx, root, ensure_output_dir, load_order_log,
                 refresh_cipl_order_list=None, output_dir_var=None,
                 change_output_dir=None, reload_products_data=None,
                 refresh_all_client_dropdowns=None, load_pi_data_for_cipl=None,
                 user_settings=None):
        self.ctx = ctx
        self.root = root
        self._ensure_output_dir_selected = ensure_output_dir
        self._load_order_log = load_order_log
        self._refresh_cipl_order_list = refresh_cipl_order_list or (lambda: None)
        # 原 main_window.__init__ @140 的状态，迁入本组件管理
        self._suggestion_popups = {}
        # 货币符号（PI 选择货币时更新，供 CIPL/Customs/Calc 组件注入读取）
        self.current_currency_symbol = "$"
        self.current_currency_code = "USD"
        # PI 内部状态（原在 main_window.__init__，setup 之前即需存在）
        self.total_amount_text = tk.StringVar(value="TOTAL AMOUNT (USD)")
        self.selected_bank = None
        # 导出目录显示（由 main_window 维护，注入 StringVar 引用）
        self.output_dir_var = output_dir_var or tk.StringVar(value="未设置（首次生成会提示选择）")
        # main_window / 其他组件方法注入（原通过继承拿到，现改为显式传入）
        self.change_output_dir_action = change_output_dir or (lambda: None)
        self.reload_products_data = reload_products_data or (lambda: None)
        self.refresh_all_client_dropdowns = refresh_all_client_dropdowns or (lambda: None)
        self.load_pi_data_for_cipl = load_pi_data_for_cipl or (lambda e=None: None)
        self._selected_client_customer_id = ""

    def _upsert_client_record(self, record, original_name="", bill_code=""):
        return False, "交付版客户资料只能从孚盟只读加载"

    def _upsert_client_record_local(self, record, original_name="", bill_code=""):
        return False, "交付版客户资料只能从孚盟只读加载"

    def _delete_client_record(self, company_name):
        return False, "交付版客户资料只能从孚盟只读加载"

    def setup(self, parent):
        main_container = ttk.Frame(parent)
        main_container.pack(fill="both", expand=True, padx=8, pady=8)

        left_panel = ttk.Frame(main_container, width=760)
        left_panel.pack(fill="both", expand=True)
        self.canvas = Canvas(left_panel, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(left_panel, orient="vertical", command=self.canvas.yview)
        self.scrollable_frame = ttk.Frame(self.canvas)
        self.canvas.create_window((0, 0), window=self.scrollable_frame, anchor="nw", tags="self.scrollable_frame")

        self.scrollable_frame.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind('<Configure>', lambda e: self.canvas.itemconfig("self.scrollable_frame", width=e.width))
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        from ui.scrolling import bind_form_canvas
        bind_form_canvas(self.canvas, self.scrollable_frame, "self.scrollable_frame")

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        main_frame = ttk.Frame(self.scrollable_frame, padding="10")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        self.scrollable_frame.grid_columnconfigure(0, weight=1)

        buyer_frame = ttk.LabelFrame(main_frame, text="买家信息 (Buyer Information)", padding="10")
        buyer_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N), pady=5, padx=5)
        main_frame.grid_columnconfigure(0, weight=3)
        main_frame.grid_columnconfigure(1, weight=2)

        # 孚盟只提供客户资料；PI 内容仍在本页面录入。
        btn_container = ttk.Frame(buyer_frame)
        btn_container.grid(row=0, column=0, columnspan=4, sticky=(tk.W, tk.E), pady=(0, 5), padx=2)
        actions_frame = ttk.Frame(btn_container)
        actions_frame.grid(row=0, column=0, sticky='ew')
        btn_container.grid_columnconfigure(0, weight=1)
        buyer_actions = [
            ("刷新孚盟客户", self.refresh_fumamx_customers_action),
            ("客户维护说明", self.add_client_action),
            ("从报价单导入", self.import_from_quotation_action),
            ("本地导入", self.import_local_quotation_action),
        ]
        for index, (text, command) in enumerate(buyer_actions):
            if text == '从报价单导入' and not self.ctx.perm.can_all('client.import_quote', 'quote.convert_to_pi', 'pi.generate'):
                continue
            if text == '本地导入' and not self.ctx.perm.can_all('client.import_quote', 'pi.generate'):
                continue
            button = ttk.Button(actions_frame, text=text, command=command, width=10)
            button.grid(
                row=0,
                column=index,
                sticky=(tk.W, tk.E),
                padx=2,
                pady=2,
            )
        for column in range(len(buyer_actions)):
            actions_frame.grid_columnconfigure(column, weight=1, uniform='buyer_action')

        self.customer_source_label = ttk.Label(btn_container, text=getattr(self.ctx, 'customer_cache_status', '客户来源：尚未加载'), wraplength=300)
        self.customer_source_label.grid(row=1, column=0, sticky='ew', padx=2, pady=(3, 0))
        btn_container.bind('<Configure>', lambda event: self.customer_source_label.configure(wraplength=max(100, event.width - 4)))

        # Select Customer Row (Row 1)
        ttk.Label(buyer_frame, text="选择客户:").grid(row=1, column=0, sticky=tk.W, pady=1, padx=2)
        self.client_selection = ttk.Combobox(buyer_frame)
        self.client_selection.grid(row=1, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=1, padx=2)
        self.client_selection.bind("<<ComboboxSelected>>", self.load_client_info)
        self.client_selection.bind('<KeyRelease>', self._update_client_suggestions)
        self.client_selection.bind('<Return>', self._on_client_name_committed)
        self.client_selection.bind('<FocusOut>', self._on_client_name_committed)

        # Other fields (Shifted row indices)
        ttk.Label(buyer_frame, text="客户公司名:").grid(row=2, column=0, sticky=tk.W, pady=1, padx=2)
        self.client_company_name = ttk.Entry(buyer_frame)
        self.client_company_name.grid(row=2, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=1, padx=2)

        ttk.Label(buyer_frame, text="详细地址:").grid(row=3, column=0, sticky=tk.W, pady=1, padx=2)
        self.client_address_detail = ttk.Entry(buyer_frame)
        self.client_address_detail.grid(row=3, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=1, padx=2)

        ttk.Label(buyer_frame, text="省市:").grid(row=4, column=0, sticky=tk.W, pady=1, padx=2)
        self.client_address_province_city = ttk.Entry(buyer_frame)
        self.client_address_province_city.grid(row=4, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=1, padx=2)

        ttk.Label(buyer_frame, text="国家:").grid(row=5, column=0, sticky=tk.W, pady=1, padx=2)
        self.client_address_country = ttk.Entry(buyer_frame)
        self.client_address_country.grid(row=5, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=1, padx=2)

        # New PI workflow uses one complete detailed address.  Keep the two
        # legacy widgets alive (hidden) so old callers/tests and migrated data
        # remain compatible, but do not expose duplicate fields to users.
        for widget in (
            self.client_address_province_city,
            self.client_address_country,
        ):
            widget.grid_remove()
        for row_widget in buyer_frame.grid_slaves(row=4) + buyer_frame.grid_slaves(row=5):
            row_widget.grid_remove()

        ttk.Label(buyer_frame, text="Attn:").grid(row=4, column=0, sticky=tk.W, pady=1, padx=2)
        self.client_attn = ttk.Combobox(buyer_frame)
        self.client_attn.grid(row=4, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=1, padx=2)
        self.client_attn.bind("<<ComboboxSelected>>", self._on_client_attn_selected)
        self._client_contacts_map = {}

        ttk.Label(buyer_frame, text="TEL:").grid(row=5, column=0, sticky=tk.W, pady=1, padx=2)
        self.client_tel = ttk.Entry(buyer_frame)
        self.client_tel.grid(row=5, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=1, padx=2)

        ttk.Label(buyer_frame, text="Email:").grid(row=6, column=0, sticky=tk.W, pady=1, padx=2)
        self.client_email = ttk.Entry(buyer_frame)
        self.client_email.grid(row=6, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=1, padx=2)

        ttk.Label(buyer_frame, text="WhatsApp:").grid(row=7, column=0, sticky=tk.W, pady=1, padx=2)
        self.client_whatsapp = ttk.Entry(buyer_frame)
        self.client_whatsapp.grid(row=7, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=1, padx=2)

        buyer_frame.grid_columnconfigure(1, weight=3)
        buyer_frame.grid_columnconfigure(2, weight=1)
        buyer_frame.grid_columnconfigure(3, weight=1)

        right_info_frame = ttk.Frame(main_frame)
        right_info_frame.grid(row=0, column=1, sticky=(tk.W, tk.E, tk.N), pady=5, padx=5)
        right_info_frame.grid_columnconfigure(0, weight=1)

        invoice_frame = ttk.LabelFrame(right_info_frame, text="发票详情 (Invoice Details)", padding="10")
        invoice_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N), pady=(0, 5))

        ttk.Label(invoice_frame, text="Invoice No.:").grid(row=0, column=0, sticky=tk.W, pady=2, padx=5)
        self.invoice_no = ttk.Entry(invoice_frame)
        self.invoice_no.grid(row=0, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)
        self.invoice_no.insert(0, self._generate_default_invoice_no())

        ttk.Label(invoice_frame, text="P.O. No.:").grid(row=1, column=0, sticky=tk.W, pady=2, padx=5)
        self.po_no = ttk.Entry(invoice_frame)
        self.po_no.grid(row=1, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)

        ttk.Label(invoice_frame, text="Offering Date:").grid(row=2, column=0, sticky=tk.W, pady=2, padx=5)
        self.offering_date = ttk.Entry(invoice_frame, state="readonly")
        self.offering_date.grid(row=2, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)

        ttk.Label(invoice_frame, text="Kulon Attn:").grid(row=3, column=0, sticky=tk.W, pady=2, padx=5)
        # Kulon Attn 下拉：显示当前用户可操作的业务员
        self.kulon_attn = ttk.Combobox(invoice_frame, state="readonly")
        self.kulon_attn.grid(row=3, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)
        self._build_kulon_attn_options()

        for i in range(2):
            invoice_frame.grid_columnconfigure(i, weight=1)

        self.products_frame = ttk.LabelFrame(main_frame, text="商品信息 (Product Information)", padding="10")
        self.products_frame.grid(row=2, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=5, padx=5)

        # ── 批量粘贴输入表单（放在商品列表上方，可折叠） ──
        # row 0: 粘贴输入区（默认隐藏）
        # row 1: 标题行（切换按钮 + 提示）
        # row 2: 商品列表表头
        # row 3+: 产品行

        # 可折叠的粘贴输入区（默认隐藏，不 grid）
        self._batch_paste_area = ttk.Frame(self.products_frame)

        paste_text_frame = ttk.Frame(self._batch_paste_area)
        paste_text_frame.pack(fill="both", expand=True, pady=(2, 4))

        self._batch_paste_text = tk.Text(paste_text_frame, wrap="none",
                                         font=("Consolas", 10), height=6)
        paste_scroll = ttk.Scrollbar(paste_text_frame, orient="vertical",
                                     command=self._batch_paste_text.yview)
        self._batch_paste_text.configure(yscrollcommand=paste_scroll.set)
        self._batch_paste_text.pack(side="left", fill="both", expand=True)
        paste_scroll.pack(side="right", fill="y")

        self._batch_paste_status = tk.StringVar(value="")
        ttk.Label(self._batch_paste_area, textvariable=self._batch_paste_status,
                  foreground="gray").pack(anchor="w")

        btn_row = ttk.Frame(self._batch_paste_area)
        btn_row.pack(fill="x", pady=(2, 0))
        ttk.Button(btn_row, text="识别并填入", command=self._do_batch_paste_import).pack(side="left", padx=(0, 8))
        ttk.Button(btn_row, text="清空", command=lambda: self._batch_paste_text.delete("1.0", tk.END)).pack(side="left")

        self._batch_paste_expanded = False

        # 标题行：切换按钮 + 提示（始终显示在 row 1）
        self._batch_paste_frame = ttk.Frame(self.products_frame)
        self._batch_paste_frame.grid(row=1, column=0, columnspan=5, sticky=(tk.W, tk.E), pady=(0, 5))

        self._batch_paste_toggle_btn = ttk.Button(
            self._batch_paste_frame, text="▼ 批量粘贴识别",
            command=self._toggle_batch_paste_area)
        self._batch_paste_toggle_btn.pack(side="left", padx=(0, 8))
        ttk.Label(self._batch_paste_frame,
                  text="格式: 型号 数量 单价  (Tab/逗号/空格分隔)",
                  foreground="gray").pack(side="left")

        # ── 商品列表表头 ──
        _header_row = 2
        ttk.Label(self.products_frame, text="产品名称", style="TableHeader.TLabel", anchor="center").grid(row=_header_row, column=0, sticky=(tk.W, tk.E), padx=1, pady=(0, 4))
        ttk.Label(self.products_frame, text="数量", style="TableHeader.TLabel", anchor="center").grid(row=_header_row, column=1, sticky=(tk.W, tk.E), padx=1, pady=(0, 4))
        self.unit_price_header = ttk.Label(self.products_frame, text="单价 USD", style="TableHeader.TLabel", anchor="center")
        self.unit_price_header.grid(row=_header_row, column=2, sticky=(tk.W, tk.E), padx=1, pady=(0, 4))
        self.total_price_header = ttk.Label(self.products_frame, text="总价 USD", style="TableHeader.TLabel", anchor="center")
        self.total_price_header.grid(row=_header_row, column=3, sticky=(tk.W, tk.E), padx=1, pady=(0, 4))
        ttk.Label(self.products_frame, text="删除", style="TableHeader.TLabel", anchor="center").grid(row=_header_row, column=4, sticky=(tk.W, tk.E), padx=1, pady=(0, 4))

        self.product_entries = []
        self.product_first_row = 3  # row 0=粘贴区(隐藏), row 1=标题行, row 2=表头, row 3+=产品行
        self.product_row_counter = self.product_first_row

        for i in range(5):
            self.products_frame.grid_columnconfigure(i, weight=1)

        fees_frame = ttk.LabelFrame(main_frame, text="费用和总计 (Fees and Totals)", padding="10")
        fees_frame.grid(row=3, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=5, padx=5)
        fees_config = self.ctx.config_data.get("default_fees", {})

        ttk.Label(fees_frame, text="Bank Fee:").grid(row=0, column=0, sticky=tk.W, pady=2, padx=5)
        self.bank_fee_entry = ttk.Entry(fees_frame)
        self.bank_fee_entry.insert(0, f"{fees_config.get('bank_fee', 20.0):.2f}")
        self.bank_fee_entry.grid(row=1, column=0, sticky=(tk.W, tk.E), pady=2, padx=5)
        self.bank_fee_entry.bind("<KeyRelease>", self.calculate_total_price)

        ttk.Label(fees_frame, text="运费:").grid(row=0, column=1, sticky=tk.W, pady=2, padx=5)
        self.freight_entry = ttk.Entry(fees_frame)
        self.freight_entry.insert(0, f"{fees_config.get('freight', 0.0):.2f}")
        self.freight_entry.grid(row=1, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)
        self.freight_entry.bind("<KeyRelease>", self.calculate_total_price)

        ttk.Label(fees_frame, text="CO & B/L Fee:").grid(row=0, column=2, sticky=tk.W, pady=2, padx=5)
        self.co_bl_fee_entry = ttk.Entry(fees_frame)
        self.co_bl_fee_entry.insert(0, f"{fees_config.get('co_bl_fee', 55.0):.2f}")
        self.co_bl_fee_entry.grid(row=1, column=2, sticky=(tk.W, tk.E), pady=2, padx=5)
        self.co_bl_fee_entry.bind("<KeyRelease>", self.calculate_total_price)

        self.total_amount_label = ttk.Label(fees_frame, textvariable=self.total_amount_text)
        self.total_amount_label.grid(row=0, column=3, sticky=tk.W, pady=2, padx=5)
        self.total_amount_value = ttk.Entry(fees_frame, state="readonly")
        self.total_amount_value.grid(row=1, column=3, sticky=(tk.W, tk.E), pady=2, padx=5)

        for i in range(4):
            fees_frame.grid_columnconfigure(i, weight=1)

        terms_frame = ttk.LabelFrame(main_frame, text="条款与条件 (Terms & Conditions)", padding="10")
        terms_frame.grid(row=1, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=5, padx=5)

        ttk.Label(terms_frame, text="报价有效期:").grid(row=0, column=0, sticky=tk.W, pady=2, padx=5)
        self.quotation_valid = ttk.Entry(terms_frame, state="readonly")
        self.quotation_valid.grid(row=0, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)

        ttk.Label(terms_frame, text="付款方式:").grid(row=0, column=2, sticky=tk.W, pady=2, padx=5)
        payment_terms_values = self.ctx.dropdown_options.get("payment_terms", [])
        self.payment_terms = ttk.Combobox(terms_frame, values=payment_terms_values)
        self.payment_terms.grid(row=0, column=3, sticky=(tk.W, tk.E), pady=2, padx=5)
        if payment_terms_values:
            self.payment_terms.set(payment_terms_values[0])

        ttk.Label(terms_frame, text="Price Term:").grid(row=1, column=0, sticky=tk.W, pady=2, padx=5)
        price_term_values = self.ctx.dropdown_options.get("price_terms", [])
        self.price_term = ttk.Combobox(terms_frame, values=price_term_values)
        self.price_term.grid(row=1, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)
        if price_term_values:
            self.price_term.set(price_term_values[0])

        ttk.Label(terms_frame, text="交货期:").grid(row=1, column=2, sticky=tk.W, pady=2, padx=5)
        lead_time_values = self.ctx.dropdown_options.get("lead_times", [])
        self.lead_time = ttk.Combobox(terms_frame, values=lead_time_values)
        self.lead_time.grid(row=1, column=3, sticky=(tk.W, tk.E), pady=2, padx=5)
        if lead_time_values:
            self.lead_time.set(lead_time_values[0])

        ttk.Label(terms_frame, text="运输方式:").grid(row=2, column=0, sticky=tk.W, pady=2, padx=5)
        shipping_method_values = self.ctx.dropdown_options.get("shipping_methods", [])
        self.shipping_method = ttk.Combobox(terms_frame, values=shipping_method_values)
        self.shipping_method.grid(row=2, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)
        if shipping_method_values:
            self.shipping_method.set(shipping_method_values[0])

        ttk.Label(terms_frame, text="Packing (数量和箱数):").grid(row=2, column=2, sticky=tk.W, pady=2, padx=5)
        self.packing_qty_cartons = ttk.Entry(terms_frame, state="readonly")
        self.packing_qty_cartons.grid(row=2, column=3, sticky=(tk.W, tk.E), pady=2, padx=5)

        ttk.Label(terms_frame, text="Packing (重量和体积):").grid(row=3, column=0, sticky=tk.W, pady=2, padx=5)
        self.packing_gw_volume = ttk.Entry(terms_frame, state="readonly")
        self.packing_gw_volume.grid(row=3, column=1, columnspan=3, sticky=(tk.W, tk.E), pady=2, padx=5)

        terms_frame.grid_columnconfigure(1, weight=1)
        terms_frame.grid_columnconfigure(3, weight=1)

        bank_info_frame = ttk.LabelFrame(right_info_frame, text="银行信息 (Bank Information)", padding="10")
        bank_info_frame.grid(row=1, column=0, sticky=(tk.W, tk.E, tk.N))

        ttk.Label(bank_info_frame, text="币种:").grid(row=0, column=0, sticky=tk.W, pady=2, padx=5)
        self.currency_selection = ttk.Combobox(bank_info_frame, state="readonly")
        self.currency_selection.grid(row=0, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)
        self.currency_selection.bind("<<ComboboxSelected>>", self.load_bank_info)

        for i in range(3):
            bank_info_frame.grid_columnconfigure(i, weight=1)

        self.add_product_row_widgets()
        # 产品区底部按钮栏（仅保留添加按钮）
        self._product_footer_frame = ttk.Frame(self.products_frame)
        self.add_product_button = ttk.Button(self._product_footer_frame, text="添加新商品", command=self.add_product_row_widgets)
        self.add_product_button.pack(side="left", padx=(0, 8))
        self._reposition_product_footer()

        output_frame = ttk.LabelFrame(main_frame, text="保存设置 (Save Settings)", padding="10")
        output_frame.grid(row=4, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=5, padx=5)
        output_frame.grid_columnconfigure(1, weight=1)
        ttk.Label(output_frame, text="保存目录:").grid(row=0, column=0, sticky=tk.W, pady=2, padx=5)
        ttk.Label(output_frame, textvariable=self.output_dir_var).grid(row=0, column=1, sticky=(tk.W, tk.E), pady=2, padx=5)
        from core.permissions import PI_CHANGE_OUTPUT, PI_GENERATE
        if self.ctx.perm.can(PI_CHANGE_OUTPUT):
            ttk.Button(output_frame, text="更改保存路径", command=self.change_output_dir_action).grid(row=0, column=2, sticky=tk.E, pady=2, padx=5)

        if self.ctx.perm.can(PI_GENERATE):
            ttk.Button(main_frame, text="生成发票 (Generate Invoice)", command=self.generate_invoice_action).grid(row=5, column=0, columnspan=2, pady=10)

        self.calculate_total_price()
        self.calculate_packing_summary()

    def refresh_fumamx_customers_action(self):
        """Refresh customer master data without reading any Fumamx orders."""

        def success(customer_count):
            self.refresh_all_client_dropdowns()
            messagebox.showinfo(
                "孚盟客户已刷新",
                f"已载入 {customer_count} 个客户。\n\n"
                "客户资料只读；离线缓存是否保存成功请查看页面客户来源状态。",
                parent=self.root,
            )

        refresh_customers_async(self.ctx, self.root, on_success=success)

    def add_client_action(self):
        """Open the customer editor and refresh both document tabs."""
        open_add_client_window(
            self.root,
            self.ctx.clients_data,
            CLIENTS_FILE,
            self.refresh_all_client_dropdowns,
            current_user_region=getattr(self.ctx.perm, "region", ""),
        )

    def update_client_dropdown(self):
        if hasattr(self, 'customer_source_label'):
            self.customer_source_label.configure(text=getattr(self.ctx, 'customer_cache_status', '客户来源：尚未加载'))
        # PI 标签页按权限构建，无 PI 权限的账号下该控件不存在，直接跳过
        if not hasattr(self, "client_selection"):
            return
        # 按当前登录用户的 region 过滤客户
        visible_clients = self.ctx.perm.filter_clients(self.ctx.clients_data.get('clients', []))
        client_names = [c.get('company_name', '') for c in visible_clients if c.get('company_name')]
        # Keep the full list in memory for search, but do not serialize thousands
        # of values into Tcl while the main window is opening.
        self.client_selection['values'] = client_names[:80]
        # Do not default select any client
        self.client_selection.set("")
        self.clear_client_info_fields()

    def import_pi_client_action(self):
        messagebox.showinfo("不可用", "交付版客户资料只从孚盟只读加载。")
        return
        file_path = filedialog.askopenfilename(
            title="选择已有的 PI Excel 文件",
            filetypes=[("Excel 文件", "*.xlsx *.xlsm *.xltx *.xltm"), ("所有文件", "*.*")],
        )
        if not file_path:
            return

        try:
            workbook = load_workbook(file_path, data_only=True)
            sheet = workbook.active

            def cell_text(address):
                return str(sheet[address].value or "").strip()

            client_info = {
                "company_name": cell_text("C10"),
                "address_detail": cell_text("B11"),
                "address_province_city": cell_text("B12"),
                "address_country": cell_text("B13"),
                "attn": cell_text("C15"),
                "tel": cell_text("C16"),
                "email": cell_text("C17"),
            }
            client_info["address_detail"] = get_buyer_address(client_info)
            # New records use a single address value.  Keep the source
            # country/city in memory only for compatibility with old callers.
            client_info["address_province_city"] = ""
            client_info["address_country"] = ""

            if not client_info["company_name"]:
                messagebox.showwarning("提示", "未能从该文件识别客户公司名，PI 模板中的 C10 为空。")
                return

            clients = self.ctx.clients_data.get("clients", [])
            existing_index = next(
                (i for i, client in enumerate(clients) if client.get("company_name", "").strip() == client_info["company_name"]),
                -1,
            )

            if existing_index >= 0:
                should_update = messagebox.askyesno(
                    "提示",
                    f"客户“{client_info['company_name']}”已存在，是否用当前 PI 中的信息覆盖？",
                )
                if not should_update:
                    return
                action_text = "更新"
            else:
                action_text = "导入"

            ok, msg = self._upsert_client_record(client_info, original_name=client_info["company_name"])
            if not ok:
                messagebox.showerror("保存失败", msg)
                return
            self.update_client_dropdown()
            self.client_selection.set(client_info["company_name"])
            self.load_client_info()

            messagebox.showinfo("成功", f"客户已{action_text}：{client_info['company_name']}")
        except Exception as e:
            messagebox.showerror("错误", f"导入 PI 客户失败：{e}")

    # ---------- 从报价单导入 ----------
    def import_local_quotation_action(self):
        if not self.ctx.perm.can_all('tab.pi','client.import_quote','pi.generate'):
            messagebox.showerror('权限不足','所属部门未开放本地报价导入。')
            return
        filename=filedialog.askopenfilename(title='选择本地报价单',filetypes=[('报价单DOCX/PDF','*.docx *.pdf'),('Word报价单','*.docx'),('PDF报价单','*.pdf')])
        if not filename:
            return
        try:
            from core.local_quotation_import import import_local_quotation
            quote=import_local_quotation(filename)
            limit = self.ctx.extended_max_product_rows
            if len(quote['products']) > limit:
                raise ValueError(f'报价明细共 {len(quote["products"])} 行，超过 {limit} 行安全上限，请拆分后导入')
            preview='\n'.join(f"{p['model']}  × {p['qty']}  单价 {p['unit_price']}" for p in quote['products'])
            fees_line = (
                f"运费 {quote.get('shipping_costs') or '0.00'}　"
                f"CO.&B/L {quote.get('co_bl_fee') or '0.00'}　"
                f"合计 {quote.get('total_amount_with_shipping') or '—'}（从报价单文字读取）"
            )
            if not messagebox.askyesno('确认本地导入',f"报价单：{quote['quote_no']}\n客户：{quote['client']['company_name'] or '未识别，请手工补全'}\n币种：{quote['currency_code']}\n{fees_line}\n\n{preview}\n\n将替换当前PI商品明细。请与原件核对；本地导入不会登记报价或更新服务器报价状态。"):
                return
            self._fill_quotation_draft(quote,local=True)
        except (OSError,ValueError,TypeError,KeyError,zipfile.BadZipFile) as exc:
            messagebox.showerror('无法导入本地报价',str(exc))
        except Exception:
            log.exception('Local quotation file could not be parsed')
            messagebox.showerror('无法导入本地报价','文件损坏、已加密或版式不支持，请选择原始报价DOCX或联系管理员核对。')

    def import_from_quotation_action(self):
        """打开「选择报价单」对话框，让用户选一份未转 PI 的报价单导入。"""
        try:
            _, records = load_documents(QUOTATION_FILE, 'quotations')
        except (OSError, DocumentAccessError) as exc:
            messagebox.showerror("无法读取报价", str(exc))
            return
        quotations = []
        for quote in records:
            if not can_access_document(self.ctx.perm, quote):
                continue
            try:
                find_document(records, 'quotations', quote.get('quote_no'), self.ctx.perm)
            except DocumentAccessError:
                continue
            quotations.append(quote)
        if not quotations:
            messagebox.showinfo("提示", "暂无报价单记录。请先在「报价单」Tab 生成报价单。")
            return

        # 倒序：最新报价在最上面
        sorted_quotes = sorted(quotations, key=lambda q: q.get("quote_no", ""), reverse=True)

        dialog = Toplevel(self.root)
        dialog.title("选择报价单")
        dialog.transient(self.root)
        dialog.grab_set()
        fit_toplevel_to_screen(dialog, width=760, height=580, min_height=420)

        ttk.Label(dialog, text="选择要导入的报价单（双击或选中后点「确认」）：",
                  padding=8).pack(anchor="w")

        tree_frame = ttk.Frame(dialog, padding=(8, 0))
        tree_frame.pack(fill="both", expand=True)

        columns = ("quote_no", "date", "client", "items", "amount", "status")
        tree = ttk.Treeview(tree_frame, columns=columns, show="headings", height=12)
        tree.heading("quote_no", text="报价单号")
        tree.heading("date", text="日期")
        tree.heading("client", text="客户")
        tree.heading("items", text="型号数")
        tree.heading("amount", text="总金额(USD)")
        tree.heading("status", text="状态")
        tree.column("quote_no", width=160, anchor="w")
        tree.column("date", width=90, anchor="center")
        tree.column("client", width=200, anchor="w")
        tree.column("items", width=70, anchor="center")
        tree.column("amount", width=110, anchor="e")
        tree.column("status", width=80, anchor="center")

        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        for q in sorted_quotes:
            client = q.get("client") or {}
            client_display = client.get("company_name", "") if isinstance(client, dict) else str(client)
            total_amount = sum((p.get("amount", 0) or 0) for p in q.get("products", []))
            status = q.get("status", "pending")
            status_disp = "已转PI" if status == "converted" else "待转"
            tree.insert("", "end", values=(
                q.get("quote_no", ""),
                q.get("quote_date", ""),
                client_display,
                len(q.get("products", [])),
                f"{total_amount:.2f}",
                status_disp,
            ))

        # 操作按钮
        btn_bar = ttk.Frame(dialog, padding=8)
        btn_bar.pack(fill="x")

        def do_import():
            sel = tree.selection()
            if not sel:
                messagebox.showwarning("提示", "请先选择一条报价单", parent=dialog)
                return
            quote_no = tree.item(sel[0])["values"][0]
            quote = next((q for q in sorted_quotes if q.get("quote_no") == quote_no), None)
            if not quote:
                messagebox.showerror("错误", "未找到对应报价单数据", parent=dialog)
                return
            dialog.destroy()
            self._apply_quotation_to_pi(quote)

        ttk.Button(btn_bar, text="确认导入", command=do_import).pack(side="right", padx=(4, 0))
        ttk.Button(btn_bar, text="取消", command=dialog.destroy).pack(side="right")

        tree.bind("<Double-1>", lambda e: do_import())
        fit_toplevel_to_screen(dialog, width=760, min_height=420)

    def _apply_quotation_to_pi(self, quote):
        try:
            with document_guard(QUOTATION_FILE):
                return self._apply_quotation_to_pi_checked(quote)
        except (OSError, ValueError, TypeError) as exc:
            messagebox.showerror("无法导入", str(exc))
            return False

    def _apply_quotation_to_pi_checked(self, quote):
        """把选中的报价单数据回填到 PI Tab 各控件。"""
        try:
            _, records = load_documents(QUOTATION_FILE, 'quotations')
            quote = find_document(records, 'quotations', quote.get('quote_no'), self.ctx.perm)
        except (OSError, DocumentAccessError, AttributeError):
            messagebox.showerror("无法导入", "报价不存在、已变更或无权访问，请刷新后重试")
            return False
        source_revision = self._quotation_source_revision(quote)
        return self._fill_quotation_draft(quote,source_revision=source_revision)

    def _fill_quotation_draft(self,quote,*,source_revision='',local=False):
        quote_no = quote.get("quote_no", "")
        quote_products = quote.get("products", []) or []
        limit = self.ctx.extended_max_product_rows
        # Reject an oversized import before touching any widget. Previously the
        # per-row add loop kept retrying a capped add forever, showing a modal
        # dialog on every iteration and locking the whole UI.
        if len(quote_products) > limit:
            messagebox.showerror(
                "无法导入",
                f"报价单包含 {len(quote_products)} 行商品，超过 {limit} 行安全上限，请拆分后再导入。",
            )
            return False
        # A partially applied import must not retain the previous quote source.
        self._imported_quote_no = ''
        self._imported_quotation_id = ''
        self._imported_quote_revision = ''
        self._local_quote_source = None
        if local:
            code=quote['currency_code']
            values=list(self.currency_selection['values'])
            if code not in values:
                self.currency_selection['values']=values+[code]
            self.currency_selection.set(code)
            self.load_bank_info()

        # 1. 客户处理 ---------------------------------------------
        client = quote.get("client") or {}
        client_name = (client.get("company_name", "") if isinstance(client, dict) else str(client)).strip()
        is_temp_client = isinstance(client, dict) and not client.get("from_library", True)

        if client_name:
            existing = next(
                (c for c in self.ctx.clients_data.get("clients", [])
                 if c.get("company_name", "").strip() == client_name),
                None,
            )
            if existing:
                # 已在客户库 → 选中下拉，自动带出地址等；本地导入时再用
                # 文档中非空的买家字段覆盖，仅本张单据生效。
                self.client_selection.set(client_name)
                self.load_client_info()
                if local and isinstance(client, dict):
                    self._overlay_local_client_fields(client)
            else:
                # 临时客户 / 客户不在库
                from utils.text_utils import strip_background_check
                self.client_selection.set(client_name)
                self.clear_client_info_fields()
                self.client_company_name.insert(0, strip_background_check(client_name))
                # 报价时已存的部分字段也带回（可能为空）
                if isinstance(client, dict):
                    address = get_buyer_address(client)
                    if address:
                        self.client_address_detail.insert(0, address)
                    if client.get("attn"):
                        self.client_attn.insert(0, client["attn"])
                    if client.get("tel"):
                        self.client_tel.insert(0, client["tel"])
                    if client.get("email"):
                        self.client_email.insert(0, client["email"])
                    if client.get("whatsapp") and hasattr(self, "client_whatsapp"):
                        self.client_whatsapp.insert(0, client["whatsapp"])
                # 报价单中的临时客户不在孚盟客户列表中，也要按公司名生成 PI 简码。
                self._refresh_invoice_no()
                messagebox.showinfo(
                    "提示",
                    f"客户「{client_name}」尚未在客户库中。\n"
                    "请在「买家信息」分组手动补全资料，仅随单据保存；客户主档请在孚盟维护。"
                )
        else:
            # 报价单没存客户名 → 不动客户区
            pass

        # 2. 清空并重建产品行 -------------------------------------
        # 删掉除第一行外的所有
        while len(self.product_entries) > 1:
            self.delete_product_row(len(self.product_entries) - 1)
        # 清空第一行
        if self.product_entries:
            first = self.product_entries[0]
            try:
                first["name"].set("")
            except Exception:
                pass
            first["qty"].delete(0, tk.END)
            first["unit_price"].delete(0, tk.END)
            try:
                first["packing_info"].set("")
            except Exception:
                pass

        # 填入产品：一次性扩展到所需行数，不做逐行重试，避免死循环
        if not self._ensure_product_rows(len(quote_products)):
            messagebox.showerror("无法导入", f"商品行添加失败（上限 {limit} 行），导入已中止。")
            return False
        for i, p in enumerate(quote_products):
            row = self.product_entries[i]

            model = str(p.get("model", "") or "")
            qty = p.get("qty", "")
            unit_price = p.get("unit_price", "")
            quote_packing = str(p.get("packing", "") or "")

            try:
                row["name"].set(model)
            except Exception:
                pass
            row["qty"].delete(0, tk.END)
            if qty != "" and qty is not None:
                row["qty"].insert(0, str(qty))
            row["unit_price"].delete(0, tk.END)
            if unit_price != "" and unit_price is not None:
                row["unit_price"].insert(0, str(unit_price))

            # packing：优先用 PI 自己的 products_backen 查询（格式更规范）；查不到时用报价单存的
            packing_dict = None
            if self.ctx.model_searcher and model:
                try:
                    packing_dict = self.ctx.model_searcher.find_product_packing(model, self.ctx.products_data)
                except Exception:
                    packing_dict = None
            if packing_dict:
                self._apply_product_packing_to_row(row, packing_dict)
            elif quote_packing:
                try:
                    row["packing_info"].set(quote_packing)
                except Exception:
                    pass

        # 3. 费用：运费 / CO.&B/L 从报价单带回，银行费报价单没有对应字段
        fee_notices = self._apply_quote_fees(quote)

        # 4. 重新计算总价、包装合计 -------------------------------
        try:
            self.calculate_item_total()
        except Exception:
            pass
        try:
            self.calculate_total_price()
        except Exception:
            pass
        try:
            self.calculate_packing_summary()
        except Exception:
            pass

        # Import only prepares a PI draft; it does not commit conversion.
        # 记录到实例属性，便于后续生成 PI 时把 quote_no 写进 order.json 做追溯
        self._imported_quote_no = '' if local else quote_no
        self._imported_quotation_id = '' if local else quote.get("quotation_id") or (
            f"QUOTATION_{quote_no}" if quote_no else ""
        )
        self._imported_quote_revision = source_revision
        self._local_quote_source = quote.get('local_source') if local else None

        # 5. 与报价单存档总额交叉校验（差额 > 0.01 才提示，避免打扰）
        expected_total = self._stored_total_amount(quote)
        actual_total = self._parse_display_amount(
            self.total_amount_value.get() if hasattr(self, "total_amount_value") else ""
        )
        total_warning = ""
        if expected_total is not None and actual_total is not None:
            if abs(expected_total - actual_total) > Decimal("0.01"):
                total_warning = (
                    f"报价单存档总额 {expected_total:.2f}，"
                    f"PI 当前总额 {actual_total:.2f}，相差 {expected_total - actual_total:+.2f}。"
                )

        lines = [
            f"报价单「{quote_no}」已导入 PI Tab。",
            f"共 {len(quote_products)} 个型号。",
            f"运费 {self.freight_entry.get()} / CO.&B/L {self.co_bl_fee_entry.get()}"
            "（取自报价单，不取 PDF 外观）。",
        ]
        lines.extend(fee_notices)
        if total_warning:
            lines.append("⚠ " + total_warning)
        lines.append("请核对客户、币种、数量、单价、付款条件后生成PI。")
        messagebox.showinfo("导入完成", "\n".join(lines))
        if total_warning:
            messagebox.showwarning("金额需要核对", total_warning + "\n如报价单确实已改过，请以本单实际成交金额为准。")
        return True

    def _apply_quote_fees(self, quote):
        """把报价单的运费 / CO.&B/L 写进 PI 表单。

        报价单存的是字符串：数字按两位小数带入；``TBD`` 与非法文本一律按 0
        写入并返回提示，绝不静默当成 0 而不告知业务员。银行费报价单没有对应
        字段，保持 0。
        """
        notices = []
        for entry, field, label in (
            (self.freight_entry, "shipping_costs", "运费"),
            (self.co_bl_fee_entry, "co_bl_fee", "CO.&B/L"),
        ):
            raw = quote.get(field)
            entry.delete(0, tk.END)
            entry.insert(0, "0")
            if raw is None or str(raw).strip() == "":
                continue
            try:
                display, _amount, numeric = fee_display_and_amount(raw)
            except (ValueError, TypeError):
                notices.append(f"{label}“{raw}”无法识别为金额，已按 0 计，请核对。")
                continue
            if numeric:
                entry.delete(0, tk.END)
                entry.insert(0, display)
            elif display.casefold() == "tbd":
                notices.append(f"{label}为 TBD，PI 中按 0 计，请确认后在费用处填写实际金额。")
            else:
                notices.append(f"{label}“{raw}”无法识别为金额，已按 0 计，请核对。")
        if hasattr(self, "bank_fee_entry"):
            self.bank_fee_entry.delete(0, tk.END)
            self.bank_fee_entry.insert(0, "0")
        return notices

    @staticmethod
    def _stored_total_amount(quote):
        """Read ``total_amount_with_shipping`` as a Decimal, or None if absent."""
        raw = quote.get("total_amount_with_shipping") if isinstance(quote, dict) else None
        if raw is None or str(raw).strip() == "":
            return None
        try:
            return Decimal(str(raw).replace(",", "").strip())
        except (InvalidOperation, ValueError):
            return None

    @staticmethod
    def _parse_display_amount(text):
        """Turn '$159.60' back into a Decimal for comparison."""
        cleaned = re.sub(r"[^0-9.\-]", "", str(text or ""))
        if not cleaned:
            return None
        try:
            return Decimal(cleaned)
        except InvalidOperation:
            return None

    @staticmethod
    def _quotation_source_revision(quote):
        if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
            revision = quote.get('_service_revision')
            if not isinstance(revision, str) or len(revision) != 64:
                raise ValueError('缺少服务端报价来源版本，请刷新')
            return revision
        # Other clients may convert the same unchanged quote. Status alone
        # must not invalidate an otherwise identical imported source.
        source = {key: value for key, value in quote.items() if key != 'status'}
        return hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()

    def _mark_quotation_converted(self, quote_no, order_data=None):
        """After confirmed PI commit, verify persisted link and imported source."""
        try:
            with document_guard(QUOTATION_FILE):
                if not isinstance(order_data, dict) or not getattr(self, '_imported_quote_revision', ''):
                    return False
                perm = getattr(getattr(self, 'ctx', None), 'perm', None)
                _, orders = load_documents(ORDER_FILE, 'orders')
                persisted = find_document(orders, 'orders', document_number(order_data, 'orders'), perm)
                invoice = persisted.get('invoice') or {}
                if number_key(invoice.get('from_quote_no'), 'quotations') != number_key(quote_no, 'quotations'):
                    return False
                quotation_data, quotations = load_documents(QUOTATION_FILE, 'quotations')
                quotation = find_document(quotations, 'quotations', quote_no, perm)
                if quotation.get('status', 'pending') not in ('pending', 'converted'):
                    return False
                identifier = quotation.get('quotation_id') or f"QUOTATION_{quotation['quote_no']}"
                if invoice.get('quotation_id') != identifier or getattr(self, '_imported_quotation_id', '') != identifier:
                    return False
                if self._quotation_source_revision(quotation) != self._imported_quote_revision:
                    return False
                path = persisted.get('docx_path')
                if not isinstance(path, str) or not path or not os.path.isfile(path):
                    return False
                if quotation.get('status') == 'converted':
                    return True
                quotation['status'] = 'converted'
                return save_json_data(QUOTATION_FILE, quotation_data)
        except (OSError, ValueError, TypeError):
            return False

    def load_client_info(self, event=None, customer_id=None):
        """Load a visible client, preferring a stable ID when one is supplied."""
        selected_client_name = self.client_selection.get()
        try:
            visible = self.ctx.perm.filter_clients(
                self.ctx.clients_data.get('clients', [])
            )
            stable_id = str(customer_id or "").strip()
            if stable_id:
                client = next(
                    (
                        item for item in visible
                        if str(item.get("customer_id") or "").strip() == stable_id
                    ),
                    None,
                )
            else:
                client = next(
                    (
                        item for item in visible
                        if item.get('company_name') == selected_client_name
                    ),
                    None,
                )
            if client:
                self._selected_client_customer_id = str(
                    client.get("customer_id") or ""
                ).strip()
                self.client_selection.set(
                    (client.get("company_name") or selected_client_name).strip()
                )
                self._fill_client_fields(client)
                # 选中客户后刷新 Invoice No（带入客户简码）
                self._refresh_invoice_no()
                expected_id = self._selected_client_customer_id

                def contacts_loaded(contacts):
                    if expected_id != self._selected_client_customer_id:
                        return
                    client["contacts"] = list(contacts or [])
                    self._apply_client_contacts(client)

                load_customer_contacts_async(
                    self.ctx, self.root, client, contacts_loaded
                )
                return
            self.clear_client_info_fields()
        except Exception:
            log.exception("Failed to load local client information")

    def _fill_client_fields(self, client):
        """用客户字典填充 UI 表单字段"""
        def _set(entry, value):
            entry.delete(0, tk.END)
            if value:
                entry.insert(0, str(value))
        from utils.text_utils import strip_background_check
        _set(self.client_company_name, strip_background_check(client.get('company_name', '')))
        address_source = dict(client or {})
        # Legacy fields remain available for compatibility but are hidden from
        # the PI form now that address_detail contains the complete address.
        _set(self.client_address_province_city, "")
        _set(self.client_address_detail, get_buyer_address(address_source))
        _set(self.client_address_country, "")
        _set(self.client_attn, client.get('attn', ''))
        _set(self.client_tel, client.get('tel', ''))
        _set(self.client_email, client.get('email', ''))
        if hasattr(self, "client_whatsapp"):
            _set(self.client_whatsapp, client.get('whatsapp', ''))
        self._apply_client_contacts(client)

    def _overlay_local_client_fields(self, client):
        """本地报价单导入：文档中的非空买家字段优先于客户库带出的值。

        公司名不重写（它已用来匹配客户库，重复写入会与 PI 简码/下拉不一致）。
        只改当前单据的界面字段，绝不写回客户库、孚盟或任何共享数据。
        """
        def put(entry, value):
            value = str(value or '').strip()
            if not value:
                return False
            entry.delete(0, tk.END)
            entry.insert(0, value)
            return True

        changed = False
        address = get_buyer_address(dict(client or {}))
        if address:
            changed |= put(self.client_address_detail, address)
        for field, entry in (('attn', self.client_attn), ('tel', self.client_tel),
                             ('email', self.client_email)):
            changed |= put(entry, client.get(field))
        if hasattr(self, 'client_whatsapp'):
            changed |= put(self.client_whatsapp, client.get('whatsapp'))
        if changed:
            messagebox.showinfo(
                '本地导入',
                '买家信息已按本地文档中的非空字段覆盖；仅本张单据生效，不写回客户库或孚盟。'
            )
        return changed

    def _apply_client_contacts(self, client):
        contacts = [
            dict(item)
            for item in ((client or {}).get("contacts") or [])
            if isinstance(item, dict) and str(item.get("contact_name") or "").strip()
        ]
        primary_name = str((client or {}).get("attn") or "").strip()
        self._client_contacts_map = {
            str(item.get("contact_name") or "").strip(): item for item in contacts
        }
        names = list(self._client_contacts_map)
        if primary_name and primary_name not in names:
            names.insert(0, primary_name)
        self.client_attn.configure(values=names)
        if not self.client_attn.get() and names:
            self.client_attn.set(primary_name or names[0])

    def _on_client_attn_selected(self, event=None):
        contact = self._client_contacts_map.get((self.client_attn.get() or "").strip())
        if not contact:
            return

        def replace(entry, value):
            entry.delete(0, tk.END)
            if value:
                entry.insert(0, str(value))

        replace(self.client_tel, contact.get("mobile") or contact.get("tel"))
        replace(self.client_email, contact.get("email"))
        replace(self.client_whatsapp, contact.get("whatsapp"))

    def clear_client_info_fields(self):
        self._selected_client_customer_id = ""
        self._client_contacts_map = {}
        self.client_company_name.delete(0, tk.END)
        self.client_address_detail.delete(0, tk.END)
        self.client_address_province_city.delete(0, tk.END)
        self.client_address_country.delete(0, tk.END)
        self.client_attn.delete(0, tk.END)
        self.client_attn.configure(values=[])
        self.client_tel.delete(0, tk.END)
        self.client_email.delete(0, tk.END)
        if hasattr(self, "client_whatsapp"):
            self.client_whatsapp.delete(0, tk.END)
        if hasattr(self, "invoice_no"):
            self._refresh_invoice_no()

    def update_bank_dropdown(self):
        if not hasattr(self, "currency_selection"):
            return
        currency_codes = {str(bank.get("currency_code", "")).upper()
                          for bank in self.ctx.banks_data.get("banks", [])
                          if bank.get("currency_code")}
        currency_codes.update(PI_DEFAULT_CURRENCIES)
        order = {code: index for index, code in enumerate(PI_DEFAULT_CURRENCIES)}
        currency_codes = sorted(currency_codes,
                                key=lambda code: (order.get(code, len(order)), code))
        self.currency_selection["values"] = currency_codes
        if self.current_currency_code in currency_codes:
            self.currency_selection.set(self.current_currency_code)
        else:
            self.currency_selection.set(currency_codes[0])
        self.load_bank_info()

    def load_bank_info(self, event=None):
        selected_currency = (self.currency_selection.get() or "USD").upper()
        bank = next((b for b in self.ctx.banks_data.get("banks", []) if str(b.get("currency_code", "")).upper() == selected_currency), None)
        self.selected_bank = bank
        symbol_map = {"USD": "$", "RMB": "￥", "EUR": "€"}
        symbol = symbol_map.get(selected_currency, "$")
        if bank and bank.get("currency_symbol"):
            symbol = bank.get("currency_symbol")
        self.update_currency_display(selected_currency, symbol)

    def set_initial_dates(self):
        if not hasattr(self, "offering_date"):
            return
        today = datetime.now().strftime("%d-%b-%y").replace(" ", "-")
        self.offering_date.config(state="normal")
        self.offering_date.delete(0, tk.END)
        self.offering_date.insert(0, today)
        self.offering_date.config(state="readonly")
        quotation_valid_date_str = calculate_quotation_valid_date()
        self.quotation_valid.config(state="normal")
        self.quotation_valid.delete(0, tk.END)
        self.quotation_valid.insert(0, quotation_valid_date_str)
        self.quotation_valid.config(state="readonly")

    def update_currency_display(self, code, symbol):
        self.current_currency_code = code
        self.current_currency_symbol = symbol
        self.unit_price_header.config(text=f"单价 {symbol}")
        self.total_price_header.config(text=f"总价 {symbol}")
        self.total_amount_text.set(f"TOTAL AMOUNT ({code})")

        # Update CI/PL tab if needed
        if hasattr(self, "pi_order_selection"):
            # If an order is currently loaded in CI/PL, refresh its display
            if self.pi_order_selection.get():
                self.load_pi_data_for_cipl()

        # Update symbol in all fees entries
        for entry in [self.bank_fee_entry, self.freight_entry, self.co_bl_fee_entry]:
            val = parse_amount(entry.get())
            entry.delete(0, tk.END)
            entry.insert(0, f"{self.current_currency_symbol}{val:.2f}")

        # Update symbol in all product rows
        for row in self.product_entries:
            try:
                # Update total price display
                total_val = parse_amount(row['total_price'].get())
                row['total_price'].config(state="normal")
                row['total_price'].delete(0, tk.END)
                row['total_price'].insert(0, f"{self.current_currency_symbol}{total_val:.2f}")
                row['total_price'].config(state="readonly")
            except Exception:
                pass

        try:
            if code.upper() in ("RMB", "CNY"):
                self.bank_fee_entry.config(state="normal")
                self.bank_fee_entry.delete(0, tk.END)
                self.bank_fee_entry.insert(0, "0.00")
                self.bank_fee_entry.config(state="readonly")
            else:
                self.bank_fee_entry.config(state="normal")
                current_fee = parse_amount(self.bank_fee_entry.get())
                if current_fee == 0.0:
                    default_fee = float(self.ctx.config_data.get("default_fees", {}).get("bank_fee", 20.0))
                    self.bank_fee_entry.delete(0, tk.END)
                    self.bank_fee_entry.insert(0, f"{default_fee:.2f}")
        except Exception:
            pass
        self.calculate_total_price()

    def calculate_item_total_wrapper(self, event=None):
        self.calculate_item_total()
        self.calculate_total_price()
        self.calculate_packing_summary()

    def calculate_item_total(self):
        for row_entries in self.product_entries:
            try:
                item_total = line_amount(row_entries['qty'].get(), row_entries['unit_price'].get())
                row_entries['total_price'].config(state="normal")
                row_entries['total_price'].delete(0, tk.END)
                row_entries['total_price'].insert(0, f"{self.current_currency_symbol}{item_total:.2f}")
                row_entries['total_price'].config(state="readonly")
            except ValueError:
                row_entries['total_price'].config(state="normal")
                row_entries['total_price'].delete(0, tk.END)
                row_entries['total_price'].insert(0, f"{self.current_currency_symbol}0.00")
                row_entries['total_price'].config(state="readonly")

    def calculate_total_price(self, event=None):
        if not hasattr(self, 'total_amount_value'):
            return
        amounts = []
        for row_entries in self.product_entries:
            try:
                item_total_str = row_entries['total_price'].get()
                if item_total_str:
                    amounts.append(item_total_str)
            except ValueError:
                pass
        total = money_total(amounts + [self.bank_fee_entry.get(), self.freight_entry.get(), self.co_bl_fee_entry.get()])
        self.total_amount_value.config(state="normal")
        self.total_amount_value.delete(0, tk.END)
        self.total_amount_value.insert(0, f"{self.current_currency_symbol}{total:.2f}")
        self.total_amount_value.config(state="readonly")

    def calculate_packing_summary(self, event=None):
        if not hasattr(self, 'packing_qty_cartons') or not hasattr(self, 'packing_gw_volume'):
            return
        total_qty, total_gw, total_volume_cbm = 0, 0.0, 0.0
        total_carton_fraction = 0.0
        for row_entries in self.product_entries:
            qty_str = row_entries['qty'].get()
            try:
                current_qty = float(qty_str) if qty_str else 0.0
            except ValueError:
                current_qty = 0.0
            total_qty += current_qty
            packing_info_str = row_entries['packing_info'].get()
            normalized = normalize_packing_input(packing_info_str) if packing_info_str else None

            if normalized and current_qty > 0:
                packing = parse_packing_components(normalized)
                if packing and packing["pcs_per_carton"] > 0:
                    pcs_per_ctn = packing["pcs_per_carton"]
                    ctn_kg = packing["ctn_kg"]
                    ctn_cuft = packing["cuft"]
                    total_carton_fraction += current_qty / pcs_per_ctn
                    total_gw += calculate_gross_weight_with_buffer(ctn_kg, pcs_per_ctn, current_qty)
                    item_volume_cbm = (ctn_cuft / pcs_per_ctn) * current_qty * CUFT_TO_CBM
                    total_volume_cbm += round_up_cbm(item_volume_cbm)
        total_cartons = math.ceil(total_carton_fraction) if total_carton_fraction > 0 else 0
        self.packing_qty_cartons.config(state="normal")
        self.packing_qty_cartons.delete(0, tk.END)
        cartons_unit = "Carton" if int(total_cartons) == 1 else "Cartons"
        self.packing_qty_cartons.insert(0, f"{int(total_qty)} PCS / {int(total_cartons)} {cartons_unit}")
        self.packing_qty_cartons.config(state="readonly")
        self.packing_gw_volume.config(state="normal")
        self.packing_gw_volume.delete(0, tk.END)
        self.packing_gw_volume.insert(0, f"G.W.: {total_gw:.2f} KGS Volume: {total_volume_cbm:.3f} CBM")
        self.packing_gw_volume.config(state="readonly")

    def add_product_row_widgets(self, *, warn: bool = True) -> bool:
        """Add one product row; return False when the safety cap is reached.

        The PI Word template expands its product table automatically, so the cap
        only guards against runaway paste/import loops. Callers that add rows in
        a loop must pass ``warn=False`` and check the return value: a failed add
        otherwise leaves the loop spinning forever and re-shows a modal dialog
        on every iteration.
        """
        if len(self.product_entries) >= self.ctx.extended_max_product_rows:
            if warn:
                messagebox.showwarning(
                    "提示",
                    f"已达到 {self.ctx.extended_max_product_rows} 行商品的安全上限，请拆分单据后再继续。",
                )
            return False
        row_entries = {}
        current_row = self.product_row_counter
        row_entries['name'] = ttk.Combobox(self.products_frame)
        row_entries['name'].grid(row=current_row, column=0, sticky=(tk.W, tk.E), padx=5, pady=2)
        packing_var = tk.StringVar(value="")
        row_entries['name'].bind('<KeyRelease>', lambda e, c=row_entries['name'], pv=packing_var, r=row_entries: self._update_product_suggestions(e, c, pv, r))
        row_entries['name'].bind('<Return>', lambda e, c=row_entries['name'], pv=packing_var, r=row_entries: self._on_product_name_committed(e, c, pv, r))
        row_entries['name'].bind('<FocusOut>', lambda e, c=row_entries['name'], pv=packing_var, r=row_entries: self._on_product_name_committed(e, c, pv, r))
        row_entries['name'].bind('<<ComboboxSelected>>', lambda e, c=row_entries['name'], pv=packing_var, r=row_entries: self._on_product_selected(e, c, pv, r))
        row_entries['packing_info'] = packing_var

        row_entries['qty'] = ttk.Entry(self.products_frame)
        row_entries['qty'].grid(row=current_row, column=1, sticky=(tk.W, tk.E), padx=5, pady=2)
        row_entries['qty'].bind("<KeyRelease>", self.calculate_item_total_wrapper)

        row_entries['unit_price'] = ttk.Entry(self.products_frame)
        row_entries['unit_price'].grid(row=current_row, column=2, sticky=(tk.W, tk.E), padx=5, pady=2)
        row_entries['unit_price'].bind("<KeyRelease>", self.calculate_item_total_wrapper)

        row_entries['total_price'] = ttk.Entry(self.products_frame, state="readonly")
        row_entries['total_price'].grid(row=current_row, column=3, sticky=(tk.W, tk.E), padx=5, pady=2)

        delete_button = ttk.Button(self.products_frame, text="删除", command=lambda idx=len(self.product_entries): self.delete_product_row(idx))
        delete_button.grid(row=current_row, column=4, padx=5, pady=2)
        row_entries['delete_button'] = delete_button
        self.product_entries.append(row_entries)
        self.product_row_counter += 1
        if hasattr(self, 'add_product_button'):
            self._reposition_product_footer()
        self.calculate_packing_summary()
        return True

    def _ensure_product_rows(self, count: int) -> bool:
        """Make sure at least ``count`` product rows exist.

        Rows are added in one bounded pass. Any failed add returns immediately
        instead of retrying forever, which is what used to lock the UI when a
        quotation had more products than the old hard-coded cap.
        """
        count = max(0, int(count))
        if count > self.ctx.extended_max_product_rows:
            return False
        while len(self.product_entries) < count:
            if not self.add_product_row_widgets(warn=False):
                return False
        return True

    def delete_product_row(self, index):
        if 0 <= index < len(self.product_entries):
            for widget in self.product_entries[index].values():
                if isinstance(widget, tk.Widget):
                    widget.destroy()
            del self.product_entries[index]
            for i, row_entries in enumerate(self.product_entries):
                row_num = i + self.product_first_row
                row_entries['name'].grid(row=row_num, column=0, sticky=(tk.W, tk.E), padx=5, pady=2)
                row_entries['qty'].grid(row=row_num, column=1, sticky=(tk.W, tk.E), padx=5, pady=2)
                row_entries['unit_price'].grid(row=row_num, column=2, sticky=(tk.W, tk.E), padx=5, pady=2)
                row_entries['total_price'].grid(row=row_num, column=3, sticky=(tk.W, tk.E), padx=5, pady=2)
                row_entries['delete_button'].grid(row=row_num, column=4, padx=5, pady=2)
                row_entries['delete_button'].configure(command=lambda idx=i: self.delete_product_row(idx))
            self.product_row_counter -= 1
            if hasattr(self, 'add_product_button'):
                self._reposition_product_footer()
            self.calculate_total_price()
            self.calculate_packing_summary()

    def _reposition_product_footer(self):
        if hasattr(self, "_product_footer_frame"):
            self._product_footer_frame.grid(row=self.product_row_counter, column=0, columnspan=5, pady=5)

    def _toggle_batch_paste_area(self):
        """切换批量粘贴输入区的展开/折叠"""
        if self._batch_paste_expanded:
            # 折叠：隐藏粘贴区，其他行位置不变
            self._batch_paste_area.grid_forget()
            self._batch_paste_toggle_btn.configure(text="▼ 批量粘贴识别")
            self._batch_paste_expanded = False
        else:
            # 展开：在 row 0 显示粘贴区，其他行位置不变
            self._batch_paste_area.grid(row=0, column=0, columnspan=5,
                                        sticky=(tk.W, tk.E), pady=(0, 5))
            self._batch_paste_toggle_btn.configure(text="▲ 批量粘贴识别")
            self._batch_paste_expanded = True
            self._batch_paste_text.focus_set()

    def _do_batch_paste_import(self):
        """从内联粘贴框读取文本，解析并填入产品行"""
        raw = self._batch_paste_text.get("1.0", tk.END).strip()
        if not raw:
            self._batch_paste_status.set("请先粘贴内容")
            return
        rows = self._parse_batch_product_text(raw)
        if not rows:
            self._batch_paste_status.set("未识别到有效产品行")
            return
        # 填入产品行
        filled = 0
        missing_packing = []
        truncated = 0
        for model, qty, price in rows:
            target = None
            for entry in self.product_entries:
                if not (entry["name"].get() or "").strip():
                    target = entry
                    break
            if target is None:
                if not self.add_product_row_widgets(warn=False):
                    truncated = len(rows) - filled
                    break
                target = self.product_entries[-1]
            target["name"].set(model)
            target["qty"].delete(0, tk.END)
            target["qty"].insert(0, str(qty) if qty else "")
            target["unit_price"].delete(0, tk.END)
            target["unit_price"].insert(0, f"{price:.2f}" if price else "")
            # 查 packing 并填充 packing_info（silent：查不到不弹窗，留空待业务员手填）
            has_packing = self._handle_product_selection(model, target["packing_info"], target, silent=True)
            if not has_packing:
                missing_packing.append(model)
            filled += 1
        self.calculate_item_total()
        self.calculate_total_price()
        self.calculate_packing_summary()
        if missing_packing:
            self._batch_paste_status.set(
                f"已填入 {filled} 行，其中 {len(missing_packing)} 个型号无装箱数据，请手动填写 packing"
            )
        else:
            self._batch_paste_status.set(f"已填入 {filled} 行产品")
        if truncated:
            self._batch_paste_status.set(
                f"{self._batch_paste_status.get()}；另有 {truncated} 行因超过 "
                f"{self.ctx.extended_max_product_rows} 行安全上限未导入"
            )

    @staticmethod
    def _parse_batch_product_text(raw_text: str) -> list:
        """解析粘贴的多行文本，返回 [(model, qty, unit_price), ...]

        支持的格式：
        - Tab 分隔（从 Excel 复制）：  model\tqty\tprice
        - 逗号分隔：              model, qty, price
        - 空格分隔：              model qty price
        - 仅型号：                model
        """
        import re
        results = []
        for line in raw_text.splitlines():
            line = line.strip()
            if not line:
                continue
            # 跳过明显的表头行
            lower = line.lower()
            if any(kw in lower for kw in ["model", "型号", "product", "产品", "qty", "数量", "price", "单价"]):
                continue

            # 尝试按 tab、逗号、多空格 拆分
            if "\t" in line:
                parts = [p.strip() for p in line.split("\t") if p.strip()]
            elif "," in line:
                parts = [p.strip() for p in line.split(",") if p.strip()]
            else:
                parts = line.split()

            if not parts:
                continue

            model = parts[0]
            qty = None
            price = None

            # 第二列尝试解析为数量
            if len(parts) >= 2:
                try:
                    qty = int(float(re.sub(r"[^\d.]", "", parts[1])))
                except (ValueError, IndexError):
                    pass
            # 第三列尝试解析为单价
            if len(parts) >= 3:
                try:
                    price = float(re.sub(r"[^\d.]", "", parts[2]))
                except (ValueError, IndexError):
                    pass

            results.append((model, qty, price))
        return results

    def _build_kulon_attn_options(self):
        """根据当前用户的 assigned_operators 构建 Kulon Attn 下拉选项"""
        from core.auth import load_operators
        assigned = getattr(self.ctx.perm, "assigned_operators", [])
        operators_by_username = {
            str(operator.get("username") or "").strip().casefold(): operator
            for operator in load_operators()
            if isinstance(operator, dict) and operator.get("username")
        }
        options = []
        # 缓存 operator 信息供后续使用（选中时获取 phone/email）
        self._kulon_attn_operator_map = {}
        # Admin 负责维护全部业务员身份，应能在 PI 的 Kulon Attn 中选择
        # Allen、Brown、Beatty 等业务员；assigned_operators 只约束普通登录员工。
        if getattr(self.ctx.perm, "is_admin", False):
            assigned = list(operators_by_username)
        for op_username in assigned:
            op = operators_by_username.get(str(op_username or "").strip().casefold())
            if op:
                name = op.get("display_name") or op.get("username", "")
                options.append(name)
                self._kulon_attn_operator_map[name] = op
        # 普通员工没有分配身份时回退到 config 中的 kulon_attn 选项
        if not options:
            options = self.ctx.dropdown_options.get("kulon_attn", [])
        # 保留兼容兜底：没有业务员身份时使用当前登录账号名称。
        if not options:
            current_name = (
                getattr(self.ctx.perm, "display_name", "")
                or getattr(self.ctx.perm, "username", "")
            )
            if current_name:
                options = [current_name]
        self.kulon_attn["values"] = options
        # 默认选中第一个
        if options:
            self.kulon_attn.set(options[0])

    def _generate_default_invoice_no(self, client_key=""):
        """格式：KL-操作员简称-YYMMDD-客户简码
        操作员简称取所属员工中文姓名的拼音首字母。"""
        invoice_settings = self.ctx.config_data.get("invoice_settings", {})
        prefix = (invoice_settings.get("invoice_prefix", "KL") or "KL").strip().rstrip("-")
        from core.document_naming import document_initials
        owner = dict(getattr(self.ctx.perm, 'user', {}) or {})
        owner.setdefault('username', getattr(self.ctx.perm, 'username', ''))
        owner.setdefault('display_name', getattr(self.ctx.perm, 'display_name', ''))
        operator = document_initials(owner)
        dt = date.today().strftime("%y%m%d")
        parts = [prefix, operator, dt]
        if client_key:
            parts.append(client_key)
        return "-".join(p for p in parts if p)

    def _refresh_invoice_no(self):
        """根据当前选中客户刷新 Invoice No"""
        client_name = (self.client_selection.get() or "").strip()
        client = self._find_local_client(client_name) if client_name else None
        key = customer_document_code(client)
        if not key:
            fallback_name = client_name
            if hasattr(self, "client_company_name"):
                fallback_name = (self.client_company_name.get() or client_name).strip()
            key = customer_document_code({"company_name": fallback_name})
        self.invoice_no.delete(0, tk.END)
        self.invoice_no.insert(0, self._generate_default_invoice_no(key))

    def _normalize_product_lookup_name(self, value):
        return str(value or "").strip().upper()

    def _apply_product_packing_to_row(self, row_entries, packing_info_dict):
        packing_str = ""
        if packing_info_dict:
            unit_kg = packing_info_dict.get("unit_kg", 0)
            pcs_per_ctn = packing_info_dict.get("pcs_per_carton", 0)
            ctn_kg = packing_info_dict.get("ctn_kg", 0)
            # 沿用 packing 的原始体积单位（CBM 或 CUFT），避免来回换算引入误差
            vol_unit = (packing_info_dict.get("volume_unit") or "CUFT").upper()
            if vol_unit == "CBM":
                vol_value = packing_info_dict.get("ctn_cbm", 0)
                vol_str = f"{vol_value:.4f}".rstrip("0").rstrip(".") or "0"
            else:
                vol_value = packing_info_dict.get("cuft", 0)
                vol_str = f"{vol_value:.2f}"
            packing_str = f"{unit_kg:.2f}Kg;{pcs_per_ctn}pcs/{ctn_kg:.2f}Kg/{vol_str}{vol_unit}"
        row_entries["packing_info"].set(packing_str)

    def _get_suggestion_popup(self, combobox):
        popup = self._suggestion_popups.get(combobox)
        if popup:
            return popup
        win = Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        listbox = tk.Listbox(win, activestyle="dotbox")
        listbox.pack(fill="both", expand=True)
        popup = (win, listbox)
        self._suggestion_popups[combobox] = popup
        return popup

    def _hide_suggestion_popup(self, combobox):
        popup = self._suggestion_popups.get(combobox)
        if popup:
            try:
                popup[0].withdraw()
            except Exception:
                pass

    def _show_suggestion_popup(self, combobox, options, on_commit):
        if not options:
            self._hide_suggestion_popup(combobox)
            return
        win, listbox = self._get_suggestion_popup(combobox)
        listbox.delete(0, tk.END)
        for option in options[:50]:
            if str(option).strip():
                listbox.insert(tk.END, option)
        
        if listbox.size() == 0:
            self._hide_suggestion_popup(combobox)
            return

        listbox.selection_clear(0, tk.END)
        listbox.selection_set(0)
        listbox.activate(0)

        try:
            x = combobox.winfo_rootx()
            y = combobox.winfo_rooty() + combobox.winfo_height()
            width = combobox.winfo_width()
            height = min(220, 22 * max(1, min(listbox.size(), 10)))
            win.geometry(f"{width}x{height}+{x}+{y}")
        except Exception:
            pass

        def commit(event=None):
            try:
                selection = listbox.curselection()
                if not selection:
                    return
                value = listbox.get(selection[0])
                combobox.set(value)
                self._hide_suggestion_popup(combobox)
                if on_commit:
                    on_commit(value)
                combobox.focus_set()
                combobox.icursor(tk.END)
            except Exception:
                pass

        listbox.bind("<ButtonRelease-1>", commit)
        listbox.bind("<Return>", commit)
        listbox.bind("<Escape>", lambda e: self._hide_suggestion_popup(combobox))

        # Handle keyboard navigation from combobox to listbox
        def on_combobox_key(event):
            if not win.winfo_viewable():
                return
            if event.keysym == "Down":
                current = listbox.curselection()
                next_idx = (current[0] + 1) if current else 0
                if next_idx < listbox.size():
                    listbox.selection_clear(0, tk.END)
                    listbox.selection_set(next_idx)
                    listbox.activate(next_idx)
                    listbox.see(next_idx)
                return "break"
            elif event.keysym == "Up":
                current = listbox.curselection()
                prev_idx = (current[0] - 1) if current else 0
                if prev_idx >= 0:
                    listbox.selection_clear(0, tk.END)
                    listbox.selection_set(prev_idx)
                    listbox.activate(prev_idx)
                    listbox.see(prev_idx)
                return "break"
            elif event.keysym == "Return":
                commit()
                return "break"

        # Use a tag to avoid multiple bindings
        combobox.bind("<Down>", on_combobox_key)
        combobox.bind("<Up>", on_combobox_key)
        combobox.bind("<Return>", on_combobox_key)

        win.deiconify()
        try:
            win.lift()
        except Exception:
            pass

    def _on_client_name_committed(self, event=None):
        name = (self.client_selection.get() or "").strip()
        self._hide_suggestion_popup(self.client_selection)
        # 仅当客户在当前用户可见范围内时才自动加载
        visible = self.ctx.perm.filter_clients(self.ctx.clients_data.get("clients", []))
        if any(client.get("company_name") == name for client in visible):
            self.load_client_info()
        else:
            # 用户可直接输入新客户名；即使尚未入库，也要按输入名称刷新简码。
            self._refresh_invoice_no()

    # 方向键等导航键不应触发搜索建议刷新
    _NAV_KEYS = frozenset(("Up", "Down", "Left", "Right", "Return", "Escape", "Tab",
                           "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R"))

    def _update_client_suggestions(self, event=None):
        if event and getattr(event, 'keysym', '') in self._NAV_KEYS:
            return
        # 按区域过滤后再做搜索建议
        visible = self.ctx.perm.filter_clients(self.ctx.clients_data.get("clients", []))
        all_names = [c.get("company_name", "") for c in visible if c.get("company_name")]
        exact = (self.client_selection.get() or "").strip()
        # 完全匹配 → 加载客户信息并关闭建议
        if exact and any(name == exact for name in all_names):
            self._hide_suggestion_popup(self.client_selection)
            self.load_client_info()
            return
        search = exact.lower()
        if search:
            # 同时按公司名和客户简码匹配
            matched_clients = self._search_clients_by_query(visible, search)
            filtered = [c.get("company_name", "") for c in matched_clients if c.get("company_name")]
            filtered = filtered[:80]
            self.client_selection["values"] = filtered
            self._show_suggestion_popup(self.client_selection, filtered, lambda value: self.load_client_info())
        else:
            self.client_selection["values"] = all_names[:80]
            self._hide_suggestion_popup(self.client_selection)

    def _search_clients_by_query(self, clients, query):
        """按公司名或本地客户编号字段搜索客户。"""
        return search_clients(clients, query)

    def _on_product_selected(self, event, combobox, packing_var, row_entries=None):
        name = combobox.get()
        self._handle_product_selection(name, packing_var, row_entries)
        self._hide_suggestion_popup(combobox)

    def _on_product_name_committed(self, event, combobox, packing_var, row_entries=None):
        name = (combobox.get() or "").strip()
        if not name:
            return
        normalized_name = self.ctx.model_searcher._normalize_model(name)
        exact_product_exists = any(
            self.ctx.model_searcher._normalize_model(product.get("name", "")) == normalized_name
            for product in self.ctx.products_data.get("products", [])
        )
        if getattr(event, "type", None) == tk.EventType.FocusOut and not exact_product_exists:
            self._hide_suggestion_popup(combobox)
            return
        self._handle_product_selection(name, packing_var, row_entries)
        self._hide_suggestion_popup(combobox)

    def _handle_product_selection(self, name, packing_var, row_entries, silent=False):
        """处理型号选中，查 packing 并填入行。

        silent=True 时（批量识别场景）：查不到 packing 不弹窗、不报错，
        留空即可，返回 False 表示缺装箱数据，由调用方汇总提示。
        返回 True 表示已成功获取 packing。
        """
        if not name:
            packing_var.set("")
            if row_entries:
                self._apply_product_packing_to_row(row_entries, None) # Clear packing display
            self.calculate_packing_summary()
            return True

        packing_info_dict = self.ctx.model_searcher.find_product_packing(name, self.ctx.products_data)

        if not packing_info_dict:
            if silent:
                # 批量识别：查不到就留空，不弹窗，交由调用方汇总提示
                if row_entries:
                    self._apply_product_packing_to_row(row_entries, None)
                self.calculate_packing_summary()
                return False
            packing_text = prompt_for_packing(
                self.root, name, normalize_packing_input
            )
            if packing_text:
                packing_info_dict = parse_packing_components(packing_text)
            elif row_entries:
                self._apply_product_packing_to_row(row_entries, None)
            
        if row_entries:
            self._apply_product_packing_to_row(row_entries, packing_info_dict)
        
        self.calculate_packing_summary()
        return bool(packing_info_dict)

    def _update_product_suggestions(self, event, combobox, packing_var, row_entries=None):
        if event and event.keysym in ("Return", "Escape", "Up", "Down"):
            return

        search = combobox.get().lower()
        names = [product.get("name", "") for product in self.ctx.products_data.get("products", []) if product.get("name")]

        if search:
            filtered = [name for name in names if search in name.lower() or name.lower() in search]
            combobox['values'] = filtered
            self._show_suggestion_popup(combobox, filtered, lambda value: self._on_product_selected(None, combobox, packing_var, row_entries))
        else:
            combobox['values'] = names
            self._hide_suggestion_popup(combobox)

    def generate_invoice_action(self):
        try:
            with document_guard(ORDER_FILE):
                return self._generate_invoice_action()
        except (OSError, ValueError) as exc:
            messagebox.showerror("PI 未保存", str(exc))

    def _generate_invoice_action(self):
        # The PI Word template expands its product table on demand, so there is
        # no fixed row limit here. add_product_row_widgets() already enforces a
        # generous safety cap while rows are being added.
        if not self._ensure_output_dir_selected():
            return
        os.makedirs(self.ctx.output_dir, exist_ok=True)

        data = self._collect_invoice_data()
        _, records = load_documents(ORDER_FILE, 'orders')
        prepare_document(records, 'orders', {'invoice': data.get('invoice', {})}, self.ctx.perm)
        safe_no = sanitize_filename_component(self.invoice_no.get() or "Untitled")
        authorize_output_path(os.path.join(self.ctx.output_dir, safe_no + '.docx'), self.ctx.perm, ORDER_FILE, QUOTATION_FILE)

        try:
            out_path = generate_pi_docx(data, self.ctx.output_dir, safe_no)
            order_data = self._build_order_record()
            if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client' and getattr(self, '_imported_quote_revision', ''):
                order_data['_service_quote_revision'] = self._imported_quote_revision
            order_data["docx_path"] = out_path
            archive_result = archive_document_files(
                "PI",
                (order_data.get("buyer") or {}).get("company_name", "") or self.invoice_no.get(),
                {
                    "docx": out_path,
                },
            )
            order_data.update(archive_result)
            archive_path = archive_result.get("archive_docx_path", "")
            archive_error = archive_result.get("archive_error", "")
            history_saved = self._append_order_to_log(order_data)
            source_no = (order_data.get('invoice') or {}).get('from_quote_no')
            conversion_saved = not source_no
            if history_saved and source_no:
                try:
                    conversion_saved = self._mark_quotation_converted(source_no, order_data)
                except Exception:
                    conversion_saved = False
                    log.exception('PI history saved but quotation completion failed')
            if not history_saved:
                messagebox.showwarning(
                    "PI 已生成，但历史登记失败",
                    f"Word 文件：\n{out_path}\n\n"
                    "PI 历史记录保存失败或存在并发冲突，请刷新核对后重试。\n"
                    "本次 PI 尚未确认可供 CI&PL 读取。\n\n"
                    + (f"归档文件：\n{archive_path}" if archive_path else
                       f"归档也未完成：{archive_error or '未生成归档路径'}"),
                )
            elif not conversion_saved:
                messagebox.showwarning(
                    'PI 已保存，但报价状态未更新',
                    f'Word 文件：\n{out_path}\n\n'
                    'PI 历史已保存；来源报价可能已变更、无权访问或状态写入未确认。\n'
                    '请刷新核对报价与 PI；勿因状态未更新而重复创建新编号的 PI。\n'
                    '需要重试时，请重新导入确认后的报价，并使用同一 PI 编号保存。\n\n'
                    + (f'归档文件：\n{archive_path}' if archive_path else f'归档也未完成：{archive_error or "未生成归档路径"}'),
                )
            elif not archive_path:
                messagebox.showwarning(
                    "PI 已生成，但本地归档失败",
                    f"PI 已保存在本机：\n{out_path}\n\n"
                    + f"本地归档失败：{archive_error or '未生成归档路径'}",
                )
            else:
                messagebox.showinfo(
                    "成功",
                    f"发票 Word 已生成：\n{out_path}\n\n"
                    f"本地归档：\n{archive_path}\n\n"
                    f"请先核对原文件数据，确认无误后再自行另存为 PDF。\n\n"
                    "本次 PI 已保存到本机记录，可继续生成 CI&PL。\n"
                    f"产品行数: {len(data.get('products', []))}",
                )
            # 自动打开存储文件夹
            try:
                os.startfile(self.ctx.output_dir)
            except Exception:
                pass
        except Exception as e:
            messagebox.showerror("错误", f"保存错误: {e}")

    def _collect_invoice_data(self):
        products = []
        for product_row_data in self.product_entries:
            name = product_row_data['name'].get()
            qty = product_row_data['qty'].get()
            unit_price = product_row_data['unit_price'].get()
            if not any(str(value or "").strip() for value in (name, qty, unit_price)):
                continue
            parse_amount(qty, strict=True)
            parse_amount(unit_price, strict=True)
            products.append(
                {
                    "name": name,
                    "qty": qty,
                    "unit_price": unit_price,
                    "total_price": f"{line_amount(qty, unit_price, strict=True):.2f}",
                    "packing": product_row_data.get("packing_info").get() if product_row_data.get("packing_info") else "",
                }
            )

        bank_fee = float(money_amount(self.bank_fee_entry.get(), strict=True))
        freight_fee = float(money_amount(self.freight_entry.get(), strict=True))
        co_bl_fee = float(money_amount(self.co_bl_fee_entry.get(), strict=True))
        total_price = float(money_total([p['total_price'] for p in products] + [bank_fee, freight_fee, co_bl_fee], strict=True))

        bank = self.selected_bank or {}
        bank_details_str = (
            f"Beneficiary: {bank.get('beneficiary', '')}\n"
            f"Account No: {bank.get('account_no', '')}\n"
            f"Bank Name: {bank.get('bank_name', '')}\n"
            f"Bank Address: {bank.get('bank_address', '')}\n"
            f"Swift Code: {bank.get('swift_code', '')}"
        )

        from utils.text_utils import strip_background_check, extract_customer_code_from_invoice_no
        # 单号后缀的来源要随单据存档，事后才能复盘“这单为什么是 NUV 而不是 NV”。
        buyer_source = (
            self._find_local_client(self.client_selection.get())
            or self._find_local_client(self.client_company_name.get())
            or {}
        )
        return {
            "buyer": {
                "company_name": strip_background_check(self.client_company_name.get()),
                "address_detail": self.client_address_detail.get(),
                "address_province_city": "",
                "address_country": "",
                "attn": self.client_attn.get(),
                "tel": self.client_tel.get(),
                "email": self.client_email.get(),
                "whatsapp": self.client_whatsapp.get() if hasattr(self, "client_whatsapp") else "",
                "short_name": str(buyer_source.get("short_name") or ""),
                "short_code": str(buyer_source.get("short_code") or ""),
                "document_code": extract_customer_code_from_invoice_no(self.invoice_no.get()),
            },
            "invoice": {
                "invoice_no": self.invoice_no.get(),
                "po_no": self.po_no.get(),
                "offering_date": self.offering_date.get(),
                "kulon_attn": self.kulon_attn.get(),
            },
            "products": products,
            "fees": {
                "currency_symbol": self.current_currency_symbol,
                "bank_fee": bank_fee,
                "freight_fee": freight_fee,
                "co_bl_fee": co_bl_fee,
                "total_price": total_price,
                "total_label": self.total_amount_text.get(),
            },
            "terms": {
                "quotation_valid": self.quotation_valid.get(),
                "payment_terms": self.payment_terms.get(),
                "price_term": self.price_term.get(),
                "packing_qty_cartons": self.packing_qty_cartons.get(),
                "packing_gw_volume": self.packing_gw_volume.get(),
                "lead_time": self.lead_time.get(),
                "shipping_method": self.shipping_method.get(),
            },
            "bank": dict(bank),
            "bank_details": bank_details_str,
            "currency_code": self.current_currency_code,
        }

    def _build_order_record(self):
        from utils.text_utils import extract_customer_code_from_invoice_no
        selected_client = self._find_local_client(
            (self.client_selection.get() or self.client_company_name.get() or "").strip()
        ) or {}

        def parse_qty(value):
            raw = str(value or "").strip()
            if not raw:
                return 0
            try:
                parsed = float(raw)
            except ValueError:
                return 0
            if parsed.is_integer():
                return int(parsed)
            return parsed

        packing_qty_cartons = (self.packing_qty_cartons.get() or "").strip()
        cartons = packing_qty_cartons.split("/", 1)[1].strip() if "/" in packing_qty_cartons else packing_qty_cartons

        packing_gw_volume = (self.packing_gw_volume.get() or "").strip()
        gw_value = ""
        cbm_value = ""
        match_gw = re.search(r"G\.W\.\:\s*([0-9.]+)\s*KGS", packing_gw_volume, re.IGNORECASE)
        if match_gw:
            try:
                gw_value = f"{float(match_gw.group(1)):.2f} KGS"
            except ValueError:
                gw_value = ""
        match_cbm = re.search(r"Volume:\s*([0-9.]+)\s*CBM", packing_gw_volume, re.IGNORECASE)
        if match_cbm:
            try:
                cbm_value = f"{float(match_cbm.group(1)):.3f} CBM"
            except ValueError:
                cbm_value = ""

        products = []
        for idx, row_entries in enumerate(self.product_entries, 1):
            model = (row_entries.get("name").get() or "").strip()
            if not model:
                continue
            products.append(
                {
                    "line_no": idx,
                    "category": "Switching Power Supply",
                    "model": model,
                    "qty": parse_qty(row_entries.get("qty").get()),
                    "unit_price": parse_amount(row_entries.get("unit_price").get(), strict=True),
                    "line_amount": float(line_amount(row_entries['qty'].get(), row_entries['unit_price'].get(), strict=True)),
                    "packing": (row_entries.get("packing_info").get() or "").strip() if row_entries.get("packing_info") else "",
                }
            )

        invoice_no = (self.invoice_no.get() or "").strip()
        order_id = f"PI_{invoice_no}" if invoice_no else "PI_"
        bank = dict(self.selected_bank or {})
        bank["currency_code"] = self.current_currency_code

        return {
            "order_id": order_id,
            "pi_id": order_id,
            # 创建人 + 时间（用于「单据中心」可见范围过滤）
            "created_by": getattr(self.ctx.perm, "username", "") or "",
            "created_by_name": getattr(self.ctx.perm, "display_name", "") or "",
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "buyer": {
                "customer_id": selected_client.get("customer_id", ""),
                "bill_code": selected_client.get("bill_code", ""),
                "company_name": self.client_company_name.get(),
                "address_detail": self.client_address_detail.get(),
                "address_province_city": "",
                "address_country": "",
                "attn": self.client_attn.get(),
                "tel": self.client_tel.get(),
                "email": self.client_email.get(),
                "whatsapp": self.client_whatsapp.get() if hasattr(self, "client_whatsapp") else "",
                # 单号后缀来源快照：事后复盘“这单为什么用这个后缀”
                "short_name": str(selected_client.get("short_name") or ""),
                "short_code": str(selected_client.get("short_code") or ""),
                "document_code": extract_customer_code_from_invoice_no(invoice_no),
            },
            "invoice": {
                "invoice_no": invoice_no,
                "po_no": self.po_no.get(),
                "offering_date": self.offering_date.get(),
                "kulon_attn": self.kulon_attn.get(),
                # 来源报价单号（如果是从报价单导入的）：建立 Quotation→PI 追溯链
                "from_quote_no": getattr(self, "_imported_quote_no", "") or "",
                "quotation_id": getattr(self, "_imported_quotation_id", "") or "",
                "local_quote_source": getattr(self, '_local_quote_source', None),
            },
            "bank": bank,
            "products": products,
            "fees": {
                "currency_symbol": self.current_currency_symbol,
                "bank_fee": float(money_amount(self.bank_fee_entry.get(), strict=True)),
                "freight": float(money_amount(self.freight_entry.get(), strict=True)),
                "co_bl_fee": float(money_amount(self.co_bl_fee_entry.get(), strict=True)),
                "total_label": self.total_amount_text.get(),
                "total_amount": float(money_total([p['line_amount'] for p in products] + [self.bank_fee_entry.get(), self.freight_entry.get(), self.co_bl_fee_entry.get()], strict=True)),
            },
            "terms": {
                "quotation_valid": self.quotation_valid.get(),
                "payment_terms": self.payment_terms.get(),
                "price_term": self.price_term.get(),
                "lead_time": self.lead_time.get(),
                "shipping_method": self.shipping_method.get(),
                "packing_summary": {"cartons": cartons, "gw": gw_value, "cbm": cbm_value},
            },
        }

    def _append_order_to_log(self, order_data):
        """Store a PI created locally so CI&PL can consume it."""
        if not isinstance(order_data, dict):
            return False
        try:
            with document_guard(ORDER_FILE):
                log_data, orders = load_documents(ORDER_FILE, 'orders')
                upsert_document(orders, 'orders', order_data, getattr(getattr(self, 'ctx', None), 'perm', None))
                if not save_json_data(ORDER_FILE, log_data):
                    return False
        except (OSError, DocumentAccessError):
            return False
        try:
            self._refresh_cipl_order_list()
        except Exception:
            # A UI refresh failure cannot undo a confirmed durable PI commit.
            log.exception('PI history saved but CI/PL list refresh failed')
        return True

    def delete_current_client_action(self):
        client_name = self.client_selection.get().strip()
        if not client_name:
            messagebox.showwarning("提示", "请先从下拉框中选择一个要删除的客户。")
            return
        
        if not messagebox.askyesno("确认删除", f"确定要永久删除客户 '{client_name}' 吗？\n此操作不可恢复。"):
            return
            
        ok, msg = self._delete_client_record(client_name)
        if ok:
            messagebox.showinfo("成功", f"客户 '{client_name}' 已成功删除。")
            self.update_client_dropdown()
            # Clear fields
            self.client_selection.set("")
            self.clear_client_info_fields()
        else:
            messagebox.showerror("错误", f"删除失败：{msg}")

    # ---------- 本地客户辅助方法 ----------
    def _find_local_client(self, company_name):
        """按公司名（忽略大小写/前后空格）在本地 clients_data 中查找客户记录"""
        target = (company_name or "").strip().lower()
        if not target:
            return None
        clients = self.ctx.clients_data.get("clients", [])
        perm = getattr(self.ctx, "perm", None)
        visible = perm.filter_clients(clients) if perm is not None else list(clients)
        stable_id = str(getattr(self, "_selected_client_customer_id", "") or "").strip()
        if stable_id:
            selected = next(
                (
                    c for c in visible
                    if str(c.get("customer_id") or "").strip() == stable_id
                ),
                None,
            )
            if selected and (selected.get("company_name") or "").strip().lower() == target:
                return selected
            self._selected_client_customer_id = ""
        for c in visible:
            if (c.get("company_name") or "").strip().lower() == target:
                return c
        return None

    def save_current_client_to_local(self):
        messagebox.showinfo("客户资料只读", "客户主档请在孚盟维护；本页面手填资料仅随单据保存。", parent=self.root)
