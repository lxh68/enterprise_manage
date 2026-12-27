from ui.components import Canvas, Toplevel
from ui.design_styles import current_palette
# -*- coding: utf-8 -*-
"""
报价单 (Quotation) 标签页（customtkinter 版本）：
- 选择型号 -> 自动带出 packing -> 自动算 G.Weight / Volume
- 输入数量、单价 -> 自动算 Amount
- 支持批量文本识别（同 Calc Tab）
- 生成时填模板并保留 Word 原文件
- 商品图片按型号对应的 billCode 从孚盟读取并缓存
"""
import os
import re
import math
import threading
import tkinter as tk
from datetime import date
from ui import components as ttk
from ui import feedback as messagebox

import customtkinter as ctk

from config import (
    CLIENTS_FILE,
    CUFT_TO_CBM,
    TEMPLATE_QUOTE_WORD_DETAILED, TEMPLATE_QUOTE_WORD_SIMPLE,
    QUOTATION_FILE,
    ORDER_FILE,
)
from utils.calculations import (
    parse_amount, parse_packing_components,
    calculate_gross_weight_with_buffer, round_up_cbm,
    money_amount, line_amount, money_total, fee_display_and_amount,
)
from utils.customer_search import customer_document_code, search_clients
from utils.quote_currency import quote_currency_options, quote_currency_symbol
from utils.data_handler import load_json_data, save_json_data
from utils.app_logger import get_logger
from core.document_access import (
    DocumentAccessError, document_guard, document_guard_held, load_documents,
    prepare_document, upsert_document, is_document_admin,
    authorize_output_path, quote_version_number,
)
from core.excel_generator import get_buyer_address, sanitize_filename_component
from core.word_quotation_generator import (
    DEFAULT_QUOTATION_INTRO,
    generate_word_quotation,
    normalize_quotation_date,
)
from ui.dialogs import fit_toplevel_to_screen, open_add_client_window
from ui.fumamx_customer_adapter import (
    load_customer_contacts_async,
    refresh_customers_async,
)
from ui.theme_setup import (
    CTkLabelFrame,
    DUAL_BG_3, DUAL_FG, DUAL_FG_DIM, DUAL_BORDER_DIM, DUAL_HOVER_BG,
    COLOR_PRIMARY, COLOR_PRIMARY_HOVER, COLOR_HIGHLIGHT,
    COLOR_TABLE_HEADER,
    COLOR_DANGER, COLOR_DANGER_HOVER,
)

log = get_logger("quotation_tab")


def versioned_quote_number(quote_no, marker):
    """Insert/replace a quotation version marker immediately after YYMMDD.

    Users sometimes type ``F``/``S`` into the editable quotation number.  The
    previous implementation only matched a date followed directly by a
    separator, so an existing marker made the regex miss and the new marker
    was appended to the customer code (``...-AVAS``).  Preserve every other
    character and normalize the marker in place.
    """
    return quote_version_number(quote_no, marker)


class QuotationTabComponent:
    """报价单 Tab 组件（从 QuotationTabMixin 拆出，组合替代继承）。

    注入：ctx + root + _show/_hide_suggestion_popup（共享自 PITabMixin）+ ensure_output_dir。
    """

    _NAV_KEYS = frozenset(("Up", "Down", "Left", "Right", "Return", "Escape", "Tab",
                           "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R"))

    def __init__(self, ctx, root, show_suggestion_popup, hide_suggestion_popup, ensure_output_dir,
                 refresh_all_client_dropdowns=None, user_settings=None):
        self.ctx = ctx
        self.root = root
        self._show_suggestion_popup = show_suggestion_popup
        self._hide_suggestion_popup = hide_suggestion_popup
        self._ensure_output_dir_selected = ensure_output_dir
        self.refresh_all_client_dropdowns = refresh_all_client_dropdowns or (lambda: None)
        self._selected_quote_customer_id = ""

    # ---------- UI 构建 ----------
    def setup(self, parent):
        main_container = ttk.Frame(parent)
        main_container.pack(fill="both", expand=True, padx=8, pady=8)

        left_panel = ttk.Frame(main_container, width=760)
        left_panel.pack(fill="both", expand=True)
        # 显式双模式背景，避免从 ttk 父容器继承创建时的单色背景。
        from ui.design_tokens import palette
        scroll = ctk.CTkScrollableFrame(left_panel, fg_color=[palette('kulon',False).background, palette('kulon',True).background],
                                         scrollbar_button_color=DUAL_BG_3,
                                         scrollbar_button_hover_color=COLOR_PRIMARY)
        scroll.pack(fill="both", expand=True, padx=4, pady=4)
        from ui.scrolling import bind_form_canvas
        bind_form_canvas(scroll._parent_canvas,scroll,scroll._create_window_id)
        # 暴露给主窗口的滚轮分发逻辑用（兼容旧代码）
        self.quote_canvas = scroll._parent_canvas if hasattr(scroll, "_parent_canvas") else None

        main = ctk.CTkFrame(scroll, fg_color="transparent")
        main.pack(fill="both", expand=True, padx=6, pady=6)

        # ===== 客户信息（与 PI 共用客户库） =====
        client_section = CTkLabelFrame(main, text="客户信息 (Customer)", padding=10)
        client_section.pack(fill="x", pady=6)
        cbody = client_section.body
        # 联系人标签比“选择客户”更长；为标签列保留固定最小宽度，
        # 避免 Windows 缩放或字体度量变化时文字伸入右侧下拉框。
        cbody.grid_columnconfigure(0, minsize=112)
        cbody.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(cbody, text="选择客户:", anchor="w", width=80).grid(
            row=0, column=0, sticky="w", padx=4, pady=4)
        # 客户下拉：用 ttk.Combobox 配合 PI Tab 的搜索建议弹窗（支持公司名+客户简码搜索）
        self.quote_client_combo = ttk.Combobox(cbody)
        self.quote_client_combo.grid(row=0, column=1, sticky="ew", padx=4, pady=4)
        self.quote_client_combo.bind("<<ComboboxSelected>>",
                                     lambda e: self._on_quote_client_selected())
        self.quote_client_combo.bind("<KeyRelease>",
                                     lambda e: self._update_quote_client_suggestions(e))
        self.quote_client_combo.bind("<Return>",
                                     lambda e: self._on_quote_client_committed())
        self.quote_client_combo.bind("<FocusOut>",
                                     lambda e: self._on_quote_client_committed())

        # 操作按钮
        cli_btns = ctk.CTkFrame(cbody, fg_color="transparent")
        cli_btns.grid(row=0, column=2, padx=(8, 4), pady=4)
        # 给按钮列预留最小宽度：否则首帧按钮尚未完成测量时该列宽≈0，
        # 让带 weight 的下拉框列把按钮挤出可视区（选客户重排后才恢复）。
        # 孚盟客户主档只读；维护说明入口不写入本地主档。
        button_column_width = 330
        cbody.grid_columnconfigure(2, minsize=button_column_width)
        ctk.CTkButton(
            cli_btns,
            text="刷新孚盟客户",
            width=126,
            command=self.refresh_fumamx_customers_action,
        ).pack(side="left", padx=(0, 4))
        ctk.CTkButton(
            cli_btns,
            text="客户维护说明",
            width=90,
            command=self.add_client_action,
        ).pack(side="left", padx=(0, 4))
        ctk.CTkButton(
            cli_btns, text="清空", width=70, fg_color="transparent",
            border_width=1, border_color=DUAL_BORDER_DIM,
            text_color=DUAL_FG, hover_color=DUAL_HOVER_BG,
            command=self._clear_quote_client,
        ).pack(side="left")

        self.customer_source_label = ctk.CTkLabel(cbody, text=getattr(self.ctx, 'customer_cache_status', '客户来源：尚未加载'), text_color=DUAL_FG_DIM, anchor='w', wraplength=680)
        # 来源提示必须独占一行，不能与联系人输入框共用 row=1。
        self.customer_source_label.grid(row=2, column=0, columnspan=3, sticky='w', padx=4)

        # 客户附加信息提示（只显示，不可改；新客户为空）
        self.quote_client_info_var = tk.StringVar(value="")
        ctk.CTkLabel(
            cbody, textvariable=self.quote_client_info_var,
            text_color=DUAL_FG_DIM, anchor="w", justify="left",
            wraplength=680,
        ).grid(row=3, column=0, columnspan=3, sticky="w", padx=4, pady=(0, 4))

        # 联系人 (Attn) 下拉：使用本地客户资料中的联系人。
        ctk.CTkLabel(cbody, text="联系人 (Attn):", anchor="w", width=108).grid(
            row=1, column=0, sticky="w", padx=4, pady=4)
        self.quote_attn_combo = ttk.Combobox(cbody)
        self.quote_attn_combo.grid(row=1, column=1, sticky="ew", padx=4, pady=4)
        # 联系人姓名 -> 本地客户资料，便于选中时联动 email / whatsapp 提示。
        self._quote_contacts_map = {}
        self.quote_attn_combo.bind("<<ComboboxSelected>>",
                                   lambda e: self._on_quote_attn_selected())

        # ===== 顶部基本信息 =====
        info = CTkLabelFrame(main, text="报价单基本信息", padding=10)
        info.pack(fill="x", pady=6)
        body = info.body
        body.grid_columnconfigure(1, weight=1)
        body.grid_columnconfigure(3, weight=1)

        info_row = 0
        if self._can_act_for_other_users():
            acting_labels, current_label = self._quote_acting_user_options()

            self.quote_acting_user_var = tk.StringVar(
                value=current_label or (acting_labels[0] if acting_labels else "")
            )
            ctk.CTkLabel(body, text="制单员工:", anchor="w", width=80).grid(
                row=info_row, column=0, sticky="w", padx=4, pady=4
            )
            self.quote_acting_user_combo = ttk.Combobox(
                body,
                textvariable=self.quote_acting_user_var,
                values=acting_labels,
                state="readonly",
            )
            self.quote_acting_user_combo.grid(
                row=info_row, column=1, sticky="ew", padx=4, pady=4
            )
            self.quote_acting_user_combo.bind(
                "<<ComboboxSelected>>",
                lambda _event: self._on_quote_acting_user_changed(),
            )
            ctk.CTkLabel(
                body,
                text="单号和单据归属按所选员工记录",
                anchor="w",
                text_color=DUAL_FG_DIM,
            ).grid(row=info_row, column=2, columnspan=2, sticky="w", padx=(12, 4), pady=4)
            info_row += 1

        ctk.CTkLabel(body, text="报价单号:", anchor="w", width=80).grid(row=info_row, column=0, sticky="w", padx=4, pady=4)
        self.quote_no_var = tk.StringVar(value=self._generate_quote_no())
        ctk.CTkEntry(body, textvariable=self.quote_no_var
                    ).grid(row=info_row, column=1, sticky="ew", padx=4, pady=4)

        ctk.CTkLabel(body, text="日期:", anchor="w", width=80).grid(row=info_row, column=2, sticky="w", padx=(12, 4), pady=4)
        self.quote_date_var = tk.StringVar(value=normalize_quotation_date(date.today()))
        ctk.CTkEntry(body, textvariable=self.quote_date_var, state="disabled",
                    fg_color=DUAL_BG_3, text_color=DUAL_FG_DIM, border_color=DUAL_BORDER_DIM
                    ).grid(row=info_row, column=3, sticky="ew", padx=4, pady=4)

        ctk.CTkLabel(body, text="Served by:", anchor="w", width=80).grid(row=info_row + 1, column=0, sticky="w", padx=4, pady=4)
        self.quote_served_by_var = tk.StringVar()
        # Served by 下拉：可选当前员工分配的业务员
        self.quote_served_by_combo = ttk.Combobox(
            body, textvariable=self.quote_served_by_var, values=[],
        )
        self.quote_served_by_combo.grid(row=info_row + 1, column=1, sticky="ew", padx=4, pady=4)
        self.quote_served_by_combo.bind("<<ComboboxSelected>>", lambda e: self._on_quote_served_by_changed())

        ctk.CTkLabel(body, text="Whatsapp/M.P.:", anchor="w", width=80).grid(row=info_row + 1, column=2, sticky="w", padx=(12, 4), pady=4)
        self.quote_whatsapp_var = tk.StringVar()
        ctk.CTkEntry(body, textvariable=self.quote_whatsapp_var, state="disabled",
                    fg_color=DUAL_BG_3, text_color=DUAL_FG_DIM, border_color=DUAL_BORDER_DIM
                    ).grid(row=info_row + 1, column=3, sticky="ew", padx=4, pady=4)

        ctk.CTkLabel(body, text="E-mail:", anchor="w", width=80).grid(row=info_row + 2, column=0, sticky="w", padx=4, pady=4)
        self.quote_email_var = tk.StringVar()
        ctk.CTkEntry(body, textvariable=self.quote_email_var, state="disabled",
                    fg_color=DUAL_BG_3, text_color=DUAL_FG_DIM, border_color=DUAL_BORDER_DIM
                    ).grid(row=info_row + 2, column=1, sticky="ew", padx=4, pady=4)

        ctk.CTkLabel(body, text="币种:", anchor="w", width=80).grid(row=info_row + 2, column=2, sticky="w", padx=(12, 4), pady=4)
        self.quote_currency_var = tk.StringVar()
        self.quote_currency_combo = ttk.Combobox(
            body, textvariable=self.quote_currency_var, values=quote_currency_options(), state='readonly',
        )
        self.quote_currency_combo.grid(row=info_row + 2, column=3, sticky="ew", padx=4, pady=4)
        self.quote_currency_combo.bind("<<ComboboxSelected>>", lambda e: self._on_quote_currency_changed())

        # ===== 客户化开场白（模板中位于商品表上方） =====
        intro = CTkLabelFrame(main, text="客户化开场白（详细版/简洁版报价单均使用）", padding=10)
        intro.pack(fill="x", pady=6)
        ibody = intro.body
        ibody.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(ibody,
                     text='这段文字会出现在 Word 报价单中"Dear Mr. XXX"下方，可根据客户场景调整：',
                     anchor="w", text_color=DUAL_FG_DIM,
                     wraplength=680).grid(row=0, column=0, sticky="w", padx=2, pady=(0, 4))

        self.quote_intro_text = ctk.CTkTextbox(
            ibody, height=80,
            fg_color=DUAL_BG_3, border_width=1, border_color=DUAL_BORDER_DIM,
            corner_radius=6,
            wrap="word",
        )
        self.quote_intro_text.grid(row=1, column=0, sticky="ew", padx=2, pady=4)
        # 默认填模板里的开场白
        self.quote_intro_text.insert("1.0", self._default_quote_intro_text())

        intro_btns = ctk.CTkFrame(ibody, fg_color="transparent")
        intro_btns.grid(row=2, column=0, sticky="w", pady=2)
        ctk.CTkButton(intro_btns, text="恢复默认", width=100, fg_color="transparent",
                      border_width=1, border_color=DUAL_BORDER_DIM,
                      text_color=DUAL_FG, hover_color=DUAL_HOVER_BG,
                      command=self._reset_quote_intro).pack(side="left", padx=(0, 8))

        # ===== 批量识别区 =====
        bulk = CTkLabelFrame(main, text='批量识别（粘贴"型号 数量"或"型号 数量 单价"）', padding=10)
        bulk.pack(fill="x", pady=6)
        bbody = bulk.body
        bbody.grid_columnconfigure(0, weight=1)

        self.quote_bulk_text = ctk.CTkTextbox(bbody, height=70, fg_color=DUAL_BG_3,
                                              border_width=1, border_color=DUAL_BORDER_DIM,
                                              corner_radius=6)
        self.quote_bulk_text.grid(row=0, column=0, sticky="ew", padx=2, pady=4)

        from core.permissions import QUOTE_BULK_IMPORT, QUOTE_GENERATE
        bulk_btns = ctk.CTkFrame(bbody, fg_color="transparent")
        bulk_btns.grid(row=1, column=0, sticky="w", pady=4)
        if self.ctx.perm.can(QUOTE_BULK_IMPORT):
            ctk.CTkButton(bulk_btns, text="识别并填充", width=100,
                          command=self._import_quote_bulk_text).pack(side="left", padx=(0, 8))
        ctk.CTkButton(bulk_btns, text="清空", width=80, fg_color="transparent",
                      border_width=1, border_color=DUAL_BORDER_DIM,
                      text_color=DUAL_FG, hover_color=DUAL_HOVER_BG,
                      command=lambda: self.quote_bulk_text.delete("1.0", "end")).pack(side="left")

        # ===== 商品列表 =====
        products = CTkLabelFrame(main, text="商品明细", padding=10)
        products.pack(fill="both", expand=True, pady=6)
        pbody = products.body
        pbody.grid_columnconfigure(0, weight=1)

        # 表头 + 数据行共用同一个 grid，确保列宽完全对齐
        self.quote_rows_frame = ctk.CTkFrame(pbody, fg_color="transparent")
        self.quote_rows_frame.grid(row=0, column=0, sticky="ew", pady=2)
        # 列宽配置（表头与所有数据行共用）
        col_configs = [
            (0, 0, 30),   # No.
            (1, 3, 120),  # 型号
            (2, 1, 48),   # 数量
            (3, 1, 64),   # 单价
            (4, 1, 68),   # 总额
            (5, 1, 58),   # 毛重
            (6, 1, 58),   # 体积
            (7, 0, 54),   # 图片
            (8, 1, 78),   # 交期
            (9, 0, 54),   # 操作
        ]
        for col, weight, minsize in col_configs:
            self.quote_rows_frame.grid_columnconfigure(col, weight=weight, minsize=minsize)

        # 表头单元格（row=0）
        header_texts = ["No.", "型号", "数量", "单价\nUSD", "总额",
                        "毛重\nKGS", "体积\nCBM", "图片", "交期", "操作"]
        for col, txt in enumerate(header_texts):
            lbl = ctk.CTkLabel(self.quote_rows_frame, text=txt,
                               font=("微软雅黑", 10, "bold"),
                               text_color=current_palette().accent_text,
                               fg_color=COLOR_TABLE_HEADER,
                               corner_radius=4,
                               anchor="center", height=32)
            lbl.grid(row=0, column=col, sticky="ew", padx=2, pady=(0, 4))
            lbl._kulon_role='table_header'
            if col == 3:
                self._quote_price_header_lbl = lbl

        # 数据行从 row=1 开始
        self.quote_rows = []
        self._add_quote_row()

        # 添加按钮
        add_frame = ctk.CTkFrame(pbody, fg_color="transparent")
        add_frame.grid(row=2, column=0, sticky="w", pady=8)
        ctk.CTkButton(add_frame, text="+ 添加一行", width=100,
                      command=self._add_quote_row).pack(side="left", padx=(0, 8))
        ctk.CTkButton(add_frame, text="清空所有行", width=100, fg_color="transparent",
                      border_width=1, border_color=DUAL_BORDER_DIM,
                      text_color=DUAL_FG, hover_color=DUAL_HOVER_BG,
                      command=self._reset_quote_rows).pack(side="left")

        # ===== 运输方式和运费 (Shipping Methods & Costs) =====
        ship = CTkLabelFrame(main, text="运输方式和运费 (Shipping Methods & Costs)", padding=10)
        ship.pack(fill="x", pady=6)
        sbody = ship.body
        sbody.grid_columnconfigure(1, weight=1)
        sbody.grid_columnconfigure(3, weight=1)

        # 贸易方式 (Terms of Trade)
        ctk.CTkLabel(sbody, text="贸易方式:", anchor="w", width=90).grid(row=0, column=0, sticky="w", padx=4, pady=4)
        self.quote_price_term_var = tk.StringVar(value="EXW")
        self.quote_price_term_combo = ttk.Combobox(
            sbody, textvariable=self.quote_price_term_var,
            values=["EXW", "FOB", "CNF", "CIF", "DDP", "DDU"],
        )
        self.quote_price_term_combo.grid(row=0, column=1, sticky="ew", padx=4, pady=4)

        # 运费 (Shipping Costs)
        ctk.CTkLabel(sbody, text="运费:", anchor="w", width=90).grid(row=0, column=2, sticky="w", padx=(12, 4), pady=4)
        self.quote_shipping_costs_var = tk.StringVar(value="")
        ctk.CTkEntry(sbody, textvariable=self.quote_shipping_costs_var,
                    border_color=DUAL_BORDER_DIM, border_width=1
                    ).grid(row=0, column=3, sticky="ew", padx=4, pady=4)

        # File: Revert File (Delivery Method)
        ctk.CTkLabel(sbody, text="交货方式:", anchor="w", width=90).grid(row=1, column=0, sticky="w", padx=4, pady=4)
        self.quote_delivery_method_var = tk.StringVar(value="By SEA")
        self.quote_delivery_method_combo = ttk.Combobox(
            sbody, textvariable=self.quote_delivery_method_var,
            values=["By SEA", "By AIR", "By Express", "By Train", "By Truck","SELF DELIVERY"],
        )
        self.quote_delivery_method_combo.grid(row=1, column=1, sticky="ew", padx=4, pady=4)

        # CO. & B/L 费用 (CO. & B/L Fees)
        ctk.CTkLabel(sbody, text="CO.&B/L 费用:", anchor="w", width=90).grid(row=1, column=2, sticky="w", padx=(12, 4), pady=4)
        self.quote_co_bl_fee_var = tk.StringVar(value="")
        ctk.CTkEntry(sbody, textvariable=self.quote_co_bl_fee_var,
                    border_color=DUAL_BORDER_DIM, border_width=1
                    ).grid(row=1, column=3, sticky="ew", padx=4, pady=4)

        # ===== 合计区（置于运输方式和运费之下） =====
        total = CTkLabelFrame(main, text="合计", padding=10)
        total.pack(fill="x", pady=6)
        tbody = total.body
        for c in range(8):
            tbody.grid_columnconfigure(c, weight=1)

        self.quote_total_qty_var = tk.StringVar(value="0 PCS")
        self.quote_total_amount_var = tk.StringVar(value="US$0.00")
        self.quote_total_gw_var = tk.StringVar(value="0.00 KGS")
        self.quote_total_vol_var = tk.StringVar(value="0.000 CBM")

        ctk.CTkLabel(tbody, text="总数量:", anchor="e", text_color=DUAL_FG_DIM).grid(row=0, column=0, sticky="e", padx=4, pady=6)
        ctk.CTkLabel(tbody, textvariable=self.quote_total_qty_var, text_color=COLOR_PRIMARY,
                     font=("微软雅黑", 12, "bold")).grid(row=0, column=1, sticky="w", padx=4, pady=6)
        ctk.CTkLabel(tbody, text="总金额:", anchor="e", text_color=DUAL_FG_DIM).grid(row=0, column=2, sticky="e", padx=4, pady=6)
        ctk.CTkLabel(tbody, textvariable=self.quote_total_amount_var, text_color=COLOR_PRIMARY,
                     font=("微软雅黑", 12, "bold")).grid(row=0, column=3, sticky="w", padx=4, pady=6)
        ctk.CTkLabel(tbody, text="总毛重:", anchor="e", text_color=DUAL_FG_DIM).grid(row=0, column=4, sticky="e", padx=4, pady=6)
        ctk.CTkLabel(tbody, textvariable=self.quote_total_gw_var, text_color=COLOR_PRIMARY,
                     font=("微软雅黑", 12, "bold")).grid(row=0, column=5, sticky="w", padx=4, pady=6)
        ctk.CTkLabel(tbody, text="总体积:", anchor="e", text_color=DUAL_FG_DIM).grid(row=0, column=6, sticky="e", padx=4, pady=6)
        ctk.CTkLabel(tbody, textvariable=self.quote_total_vol_var, text_color=COLOR_PRIMARY,
                     font=("微软雅黑", 12, "bold")).grid(row=0, column=7, sticky="w", padx=4, pady=6)

        # ===== 操作按钮 =====
        action = ctk.CTkFrame(main, fg_color="transparent")
        action.pack(fill="x", pady=10)
        # 简洁版（给老客户，不带公司介绍）
        if self.ctx.perm.can(QUOTE_GENERATE):
            ctk.CTkButton(action, text="生成报价单 - 简洁版 (Word)", height=40, width=200,
                          font=("微软雅黑", 11, "bold"),
                          fg_color=DUAL_BG_3, text_color=DUAL_FG, hover_color=DUAL_HOVER_BG,
                          border_width=1, border_color=DUAL_BORDER_DIM,
                          command=lambda: self.generate_quotation_action(version="simple")
                          ).pack(side="right", padx=4)
            # 详细版（给新客户，含公司介绍 + 服务展示）
            ctk.CTkButton(action, text="生成报价单 - 详细版 (Word)", height=40, width=200,
                          font=("微软雅黑", 11, "bold"),
                          command=lambda: self.generate_quotation_action(version="detailed")
                          ).pack(side="right", padx=4)

        # 状态提示
        self.quote_status_var = tk.StringVar(
            value='提示：详细版含公司介绍/资质/物流/服务，适合新客户；简洁版只有商品表，适合老客户。')
        ctk.CTkLabel(main, textvariable=self.quote_status_var,
                     text_color=DUAL_FG_DIM, anchor="w", justify="left",
                     wraplength=680).pack(fill="x", padx=8, pady=(4, 8))

    # ---------- 报价单号生成 ----------
    def _can_act_for_other_users(self):
        return is_document_admin(getattr(self.ctx, "perm", None))

    def _quote_acting_user_options(self):
        from core.auth import load_users

        self._quote_acting_user_map = {}
        labels = []
        current_username = (getattr(self.ctx.perm, "username", "") or "").strip()
        current_label = ""
        for user in load_users():
            if not isinstance(user, dict) or not user.get("username"):
                continue
            username = str(user.get("username") or "").strip()
            display_name = str(user.get("display_name") or username).strip()
            label = username.upper()
            if display_name.casefold() != username.casefold():
                label = f"{label} - {display_name}"
            labels.append(label)
            self._quote_acting_user_map[label] = dict(user)
            if username.casefold() == current_username.casefold():
                current_label = label
        return labels, current_label

    def _quote_acting_user(self):
        checker = getattr(self.ctx, "perm", None)
        current = dict(getattr(checker, "user", {}) or {})
        current.setdefault("username", getattr(checker, "username", "") or "")
        current.setdefault("display_name", getattr(checker, "display_name", "") or "")
        if not self._can_act_for_other_users():
            return current
        selected = (
            self.quote_acting_user_var.get().strip()
            if hasattr(self, "quote_acting_user_var") else ""
        )
        return dict((getattr(self, "_quote_acting_user_map", {}) or {}).get(selected) or current)

    def _quote_acting_username(self):
        return str(self._quote_acting_user().get("username") or "").strip()

    def _quote_acting_display_name(self):
        user = self._quote_acting_user()
        return str(user.get("display_name") or user.get("username") or "").strip()

    def _on_quote_acting_user_changed(self):
        self._refresh_quote_no()

    def _generate_quote_no(self, client_key=""):
        """格式：前缀-操作员简称-YYMMDD-客户简码
        前缀从 config quotation_settings.quote_prefix 读取，默认 KLQ。
        使用单据所属员工中文姓名的拼音首字母。"""
        prefix = ((self.ctx.config_data.get("quotation_settings", {}) or {})
                  .get("quote_prefix", "KLQ")).strip()
        from core.document_naming import document_initials
        operator = document_initials(self._quote_acting_user())
        dt = date.today().strftime("%y%m%d")
        parts = [prefix, operator, dt]
        if client_key:
            parts.append(client_key)
        return "-".join(p for p in parts if p)

    def _refresh_quote_no(self):
        """根据当前选中客户刷新报价单号"""
        client = self._get_selected_quote_client() if hasattr(self, "_get_selected_quote_client") else None
        key = customer_document_code(client)
        if not key and hasattr(self, "quote_client_combo"):
            key = customer_document_code(
                {"company_name": self.quote_client_combo.get()}
            )
        self.quote_no_var.set(self._generate_quote_no(key))

    # ---------- 客户化开场白 ----------
    def _default_quote_intro_text(self):
        """Word 报价单默认开场白（详细版/简洁版共用，业务员可改）。"""
        return DEFAULT_QUOTATION_INTRO

    def _reset_quote_intro(self):
        """把开场白还原为默认文本"""
        if hasattr(self, "quote_intro_text"):
            self.quote_intro_text.delete("1.0", "end")
            self.quote_intro_text.insert("1.0", self._default_quote_intro_text())

    def _apply_quotation_defaults(self):
        """根据当前登录员工的 assigned_operators 填充业务员下拉，默认选中第一个"""
        # 报价单标签页按权限构建，无报价单权限的账号下相关控件不存在，直接跳过
        if not hasattr(self, "quote_served_by_var"):
            return
        from core.auth import get_operator_title, load_operators
        assigned = getattr(self.ctx.perm, "assigned_operators", [])
        operators = [
            operator for operator in load_operators() if isinstance(operator, dict)
        ]
        if self._can_act_for_other_users():
            assigned = [
                operator.get("username")
                for operator in operators
                if operator.get("username")
            ]
        operators_by_username = {
            str(operator.get("username") or "").strip().casefold(): operator
            for operator in operators
            if operator.get("username")
        }
        self._quote_operator_map = {}  # "Mr. Allen" / "Ms. Amanda" → operator dict
        labels = []
        for op_username in assigned:
            op = operators_by_username.get(str(op_username or "").strip().casefold())
            if op:
                title = get_operator_title(op)
                label = f"{title} {op.get('display_name') or op.get('username', '')}"
                labels.append(label)
                self._quote_operator_map[label] = op

        # Local delivery accounts may not have a matching business-operator
        # assignment (for example legacy employee usernames such as YLP/XRJ).
        # They must still be able to create a quotation, so use the logged-in
        # account as a local Served by identity without widening customer scope.
        if not labels:
            current_user = dict(getattr(getattr(self.ctx, "perm", None), "user", {}) or {})
            username = str(current_user.get("username") or getattr(self.ctx.perm, "username", "") or "").strip()
            display_name = str(current_user.get("display_name") or username).strip()
            if username:
                fallback_operator = {
                    "username": username,
                    "display_name": display_name or username,
                    "gender": current_user.get("gender") or "M",
                    "phone": current_user.get("phone") or "",
                    "email": current_user.get("email") or "",
                }
                title = get_operator_title(fallback_operator)
                label = f"{title} {fallback_operator['display_name']}"
                labels.append(label)
                self._quote_operator_map[label] = fallback_operator
        if hasattr(self, "quote_served_by_combo"):
            self.quote_served_by_combo.configure(
                values=labels,
                state="readonly" if labels else "disabled",
            )
        first_label = labels[0] if labels else ""
        self.quote_served_by_var.set(first_label)
        self._on_quote_served_by_changed(first_label)

        # 初始化币种下拉框
        self._init_quote_currency_dropdown()

    def _on_quote_served_by_changed(self, value=None):
        """切换 Served by 业务员时，同步 WhatsApp 和 Email"""
        selected = (value or self.quote_served_by_var.get() or "").strip()
        op = (getattr(self, "_quote_operator_map", {}) or {}).get(selected)
        if op:
            self.quote_whatsapp_var.set(op.get("phone") or "")
            self.quote_email_var.set(op.get("email") or "")
        else:
            self.quote_whatsapp_var.set("")
            self.quote_email_var.set("")

    def _on_quote_currency_changed(self, value=None):
        """切换币种时，更新报价单表头和合计行的币种显示"""
        selected = ((value or self.quote_currency_var.get() or "USD").strip()).upper()
        symbol = quote_currency_symbol(selected, self.ctx.banks_data.get('banks', []))
        self._quote_currency_code = selected
        self._quote_currency_symbol = symbol
        # 更新表头"单价"列显示币种
        if hasattr(self, "_quote_price_header_lbl"):
            self._quote_price_header_lbl.configure(text=f"单价\n{selected}")
        # 更新合计行
        self._calculate_quote_totals()

    def _init_quote_currency_dropdown(self):
        """币种独立于银行配置，刷新选项时保留当前选择。"""
        current = (self.quote_currency_var.get() or getattr(self, '_quote_currency_code', 'USD') or 'USD').strip().upper()
        currency_codes = quote_currency_options(self.ctx.banks_data.get('banks', []), current)
        if current not in currency_codes:
            current = 'USD'
        if hasattr(self, "quote_currency_combo"):
            self.quote_currency_combo.configure(values=currency_codes)
        self.quote_currency_var.set(current)
        self._on_quote_currency_changed()

    def _get_quote_selected_operator_name(self):
        """获取当前 Served by 选中的业务员显示名（不含 Mr./Ms. 前缀）"""
        label = (self.quote_served_by_var.get() or "").strip()
        op = (getattr(self, "_quote_operator_map", {}) or {}).get(label)
        if op:
            return op.get("display_name") or op.get("username", "")
        # 回退：如果不在映射里，去掉 "Mr. " 或 "Ms. " 前缀
        low = label.lower()
        if low.startswith("mr. ") or low.startswith("ms. "):
            return label[4:].strip()
        return label

    # ---------- 客户选择 ----------
    def _update_quote_client_dropdown(self):
        """从 clients_data 刷新报价单客户下拉（按当前用户 region 过滤）。"""
        if hasattr(self, 'customer_source_label'):
            self.customer_source_label.configure(text=getattr(self.ctx, 'customer_cache_status', '客户来源：尚未加载'))
        if not hasattr(self, "quote_client_combo"):
            return
        visible = self.ctx.perm.filter_clients(self.ctx.clients_data.get("clients", []))
        client_names = [c.get("company_name", "") for c in visible if c.get("company_name")]
        try:
            self.quote_client_combo["values"] = client_names[:80]
        except Exception:
            pass
        self.quote_client_combo.set("")
        self._selected_quote_customer_id = ""
        self._set_quote_client_info_text(None)

    def _update_quote_client_suggestions(self, event=None):
        """根据用户输入实时筛选下拉建议（支持公司名 + 客户简码搜索）。"""
        # 方向键等导航键不触发刷新（避免弹窗回弹）
        if event and getattr(event, 'keysym', '') in self._NAV_KEYS:
            return
        if not hasattr(self, "quote_client_combo"):
            return
        query = (self.quote_client_combo.get() or "").strip().lower()
        visible = self.ctx.perm.filter_clients(self.ctx.clients_data.get("clients", []))
        # 如果输入完全匹配某客户公司名，直接关闭建议并显示客户信息
        exact_match = next(
            (c for c in visible if (c.get("company_name") or "").strip().lower() == query),
            None,
        ) if query else None
        if exact_match:
            self._selected_quote_customer_id = str(
                exact_match.get("customer_id") or ""
            ).strip()
            self._hide_suggestion_popup(self.quote_client_combo)
            self._set_quote_client_info_text(exact_match)
            self._refresh_quote_no()
            return
        if not query:
            self.quote_client_combo["values"] = [
                c.get("company_name", "") for c in visible if c.get("company_name")
            ]
            self._hide_suggestion_popup(self.quote_client_combo)
            self._set_quote_client_info_text(None)
            return
        # 同时按 company_name 和 customer_key_id 过滤
        filtered = self._search_clients_by_query(visible, query)
        names = [c.get("company_name", "") for c in filtered[:30]]
        if names:
            self.quote_client_combo["values"] = names
            self._show_suggestion_popup(
                self.quote_client_combo, names,
                lambda value: self._on_quote_client_selected(),
            )
        else:
            self._hide_suggestion_popup(self.quote_client_combo)
        self._set_quote_client_info_text(None)

    def _search_clients_by_query(self, clients, query):
        """与 PI 使用同一规则搜索本地客户及客户简码。"""
        return search_clients(clients, query)

    def _on_quote_client_selected(self, value=None, customer_id=None):
        """用户从下拉中选中本地客户后，显示其地址和联系人等信息。"""
        client_name = (value or self.quote_client_combo.get() or "").strip()
        self._hide_suggestion_popup(self.quote_client_combo)
        visible = self.ctx.perm.filter_clients(self.ctx.clients_data.get("clients", []))
        stable_id = str(customer_id or "").strip()
        if stable_id:
            match = next(
                (
                    c for c in visible
                    if str(c.get("customer_id") or "").strip() == stable_id
                ),
                None,
            )
        else:
            match = next(
                (c for c in visible if c.get("company_name", "").strip() == client_name),
                None,
            )
        self._selected_quote_customer_id = str(
            (match or {}).get("customer_id") or ""
        ).strip()
        if match:
            self.quote_client_combo.set((match.get("company_name") or client_name).strip())
        self._set_quote_client_info_text(match)
        # 选中客户后刷新报价单号（带入客户简码）
        self._refresh_quote_no()
        self._reset_quote_attn_combo(match)
        if match and bool(
            (self.ctx.config_data.get("fumamx_api_settings", {}) or {}).get("enabled")
        ):
            expected_id = self._selected_quote_customer_id

            def contacts_loaded(contacts):
                if expected_id != self._selected_quote_customer_id:
                    return
                match["contacts"] = list(contacts or [])
                self._reset_quote_attn_combo(match)

            load_customer_contacts_async(
                self.ctx, self.root, match, contacts_loaded
            )

    def _on_quote_client_committed(self):
        """回车或失焦时确认输入：如果是已有客户则加载附加信息。"""
        name = (self.quote_client_combo.get() or "").strip()
        self._hide_suggestion_popup(self.quote_client_combo)
        visible = self.ctx.perm.filter_clients(self.ctx.clients_data.get("clients", []))
        match = next(
            (c for c in visible if (c.get("company_name") or "").strip() == name),
            None,
        )
        self._selected_quote_customer_id = str(
            (match or {}).get("customer_id") or ""
        ).strip()
        self._set_quote_client_info_text(match)
        self._reset_quote_attn_combo(match)
        # 手动输入后按回车或离开输入框，也必须刷新报价单号。
        self._refresh_quote_no()

    def _reset_quote_attn_combo(self, client=None):
        """用当前内存客户资料刷新联系人下拉。"""
        local_attn = str((client or {}).get("attn") or "").strip()
        contacts = [
            dict(item)
            for item in ((client or {}).get("contacts") or [])
            if isinstance(item, dict) and str(item.get("contact_name") or "").strip()
        ]
        if local_attn and not any(
            str(item.get("contact_name") or "").strip() == local_attn
            for item in contacts
        ):
            contacts.insert(0, {
                "contact_name": local_attn,
                "tel": (client or {}).get("tel", ""),
                "email": (client or {}).get("email", ""),
                "whatsapp": (client or {}).get("whatsapp", ""),
                "is_primary": True,
            })
        self._quote_contacts_map = {
            str(item.get("contact_name") or "").strip(): item
            for item in contacts
        }
        contact_names = list(self._quote_contacts_map)
        selected_name = local_attn or (contact_names[0] if contact_names else "")
        if hasattr(self, "quote_attn_combo"):
            self.quote_attn_combo.set(selected_name)
            try:
                self.quote_attn_combo["values"] = contact_names
            except Exception:
                pass

    def _set_quote_client_info_text(self, client_dict):
        """根据当前选中客户更新提示文本。临时客户(不在库)用红色提示。"""
        if not hasattr(self, "quote_client_info_var"):
            return
        if not client_dict:
            text = (self.quote_client_combo.get() or "").strip()
            if text:
                self.quote_client_info_var.set(
                    f"⚠ 临时客户：「{text}」尚未加入客户库；转 PI 时可在 PI Tab 补全资料并入库。"
                )
            else:
                self.quote_client_info_var.set("")
            return
        parts = []
        attn = client_dict.get("attn", "")
        if attn:
            parts.append(f"Attn: {attn}")
        tel = client_dict.get("tel", "")
        if tel:
            parts.append(f"Tel: {tel}")
        email = client_dict.get("email", "")
        if email:
            parts.append(f"Email: {email}")
        whatsapp = client_dict.get("whatsapp", "")
        if whatsapp:
            parts.append(f"WhatsApp: {whatsapp}")
        country = client_dict.get("address_country", "")
        if country:
            parts.append(f"Country: {country}")
        addr = client_dict.get("address_detail", "")
        if addr:
            parts.append(f"Addr: {addr}")
        self.quote_client_info_var.set("  ·  ".join(parts) if parts else "已选客户库中的客户")

    def _clear_quote_client(self):
        """清空客户选择"""
        if hasattr(self, "quote_client_combo"):
            self.quote_client_combo.set("")
        self._selected_quote_customer_id = ""
        self._set_quote_client_info_text(None)
        # 同时清空联系人下拉
        self._quote_contacts_map = {}
        if hasattr(self, "quote_attn_combo"):
            self.quote_attn_combo.set("")
            try:
                self.quote_attn_combo["values"] = []
            except Exception:
                pass
        if hasattr(self, "quote_no_var"):
            self._refresh_quote_no()

    # ---------- 联系人 (Attn) 下拉 ----------
    def _on_quote_attn_selected(self, event=None):
        """选中本地联系人后联动 info 行的 Email / WhatsApp 提示。"""
        name = (self.quote_attn_combo.get() or "").strip()
        contact = (self._quote_contacts_map or {}).get(name)
        if not contact:
            return
        # 选中后刷新提示行：把当前选中联系人的信息显示出来
        match = self._get_selected_quote_client()
        if match:
            merged = dict(match)
            merged["attn"] = name
            if contact.get("email"):
                merged["email"] = contact.get("email")
            if contact.get("whatsapp"):
                merged["whatsapp"] = contact.get("whatsapp")
            phone = contact.get("mobile") or contact.get("tel")
            if phone:
                merged["tel"] = phone
            self._set_quote_client_info_text(merged)

    def _get_selected_quote_client(self):
        """返回当前选中的客户字典（在客户库中且当前用户可见）；否则返回 None。"""
        client_name = (self.quote_client_combo.get() or "").strip() if hasattr(self, "quote_client_combo") else ""
        if not client_name:
            return None
        target = client_name.lower()
        visible = self.ctx.perm.filter_clients(self.ctx.clients_data.get("clients", []))
        stable_id = str(getattr(self, "_selected_quote_customer_id", "") or "").strip()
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
            self._selected_quote_customer_id = ""
        return next(
            (c for c in visible if c.get("company_name", "").strip().lower() == target),
            None,
        )

    def refresh_fumamx_customers_action(self):
        """Refresh only customer/contact reference data from Fumamx."""

        def success(customer_count):
            self.refresh_all_client_dropdowns()
            messagebox.showinfo(
                "孚盟客户已刷新",
                f"已载入 {customer_count} 个客户。\n\n"
                "客户资料仅保存在当前运行内存中；报价内容仍由本页面录入。",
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

    # ---------- 行操作 ----------
    def _add_quote_row(self):
        row_idx = len(self.quote_rows)
        row_num = row_idx + 1   # row=0 是表头，数据行从 row=1 开始
        row_data = {}

        # 行高保持一致
        ROW_H = 32

        # No. 序号
        no_lbl = ctk.CTkLabel(self.quote_rows_frame, text=str(row_idx + 1),
                              anchor="center", text_color=DUAL_FG_DIM,
                              width=20, height=ROW_H)
        no_lbl.grid(row=row_num, column=0, sticky="ew", padx=2, pady=2)

        # 型号 (ttk.Combobox)
        model_cb = ttk.Combobox(self.quote_rows_frame, values=[])
        model_cb.grid(row=row_num, column=1, sticky="ew", padx=2, pady=2)
        model_cb.bind("<<ComboboxSelected>>",
                         lambda e, c=model_cb, rd=row_data: self._on_quote_model_selected(c, rd))
        model_cb.bind("<KeyRelease>",
                         lambda e, c=model_cb, rd=row_data: self._update_quote_model_suggestions(e, c, rd))
        model_cb.bind("<FocusOut>",
                         lambda e, c=model_cb, rd=row_data: self._on_quote_model_selected(c, rd))
        model_cb.bind("<Return>",
                         lambda e, c=model_cb, rd=row_data: self._on_quote_model_selected(c, rd))

        # 数量
        qty_ent = ctk.CTkEntry(self.quote_rows_frame, justify="right", width=10, height=ROW_H)
        qty_ent.grid(row=row_num, column=2, sticky="ew", padx=2, pady=2)
        qty_ent.bind("<KeyRelease>", lambda e: self._calculate_quote_totals())
        qty_ent.bind("<FocusOut>", lambda e: self._calculate_quote_totals())

        # 单价
        price_ent = ctk.CTkEntry(self.quote_rows_frame, justify="right", width=10, height=ROW_H)
        price_ent.grid(row=row_num, column=3, sticky="ew", padx=2, pady=2)
        price_ent.bind("<KeyRelease>", lambda e: self._calculate_quote_totals())
        price_ent.bind("<FocusOut>", lambda e: self._calculate_quote_totals())

        # 总额
        amount_lbl = ctk.CTkLabel(self.quote_rows_frame, text="0.00",
                                  anchor="e", fg_color=DUAL_BG_3,
                                  corner_radius=4, text_color=DUAL_FG,
                                  width=10, height=ROW_H)
        amount_lbl.grid(row=row_num, column=4, sticky="ew", padx=2, pady=2)

        # 毛重（可手动输入：有装箱数据自动算，手改后不被自动覆盖）
        gw_ent = ctk.CTkEntry(self.quote_rows_frame, justify="right", width=10, height=ROW_H)
        gw_ent.grid(row=row_num, column=5, sticky="ew", padx=2, pady=2)
        gw_ent.bind("<KeyRelease>", lambda e, rd=row_data: self._on_quote_gw_edited(rd))
        gw_ent.bind("<FocusOut>", lambda e, rd=row_data: self._on_quote_gw_edited(rd))

        # 体积（可手动输入）
        vol_ent = ctk.CTkEntry(self.quote_rows_frame, justify="right", width=10, height=ROW_H)
        vol_ent.grid(row=row_num, column=6, sticky="ew", padx=2, pady=2)
        vol_ent.bind("<KeyRelease>", lambda e, rd=row_data: self._on_quote_vol_edited(rd))
        vol_ent.bind("<FocusOut>", lambda e, rd=row_data: self._on_quote_vol_edited(rd))

        # 图片由孚盟商品详情接口按 billCode 获取；按钮用于手动刷新。
        img_btn = ctk.CTkButton(self.quote_rows_frame, text="孚盟图片", width=10, height=ROW_H,
                                fg_color="transparent", border_width=1,
                                border_color=DUAL_BORDER_DIM, text_color=DUAL_FG,
                                hover_color=DUAL_HOVER_BG,
                                command=lambda rd=row_data: self._refresh_quote_image(rd, force=True))
        img_btn.grid(row=row_num, column=7, sticky="ew", padx=2, pady=2)

        # Lead Time（下拉框）
        lead_options = ["In stock", "3 days", "5 days", "7 days", "15 days", "30 days", "60 days"]
        lead_default = (self.ctx.config_data.get("quotation_settings", {}) or {}).get("default_lead_time", "In stock")
        lead_var = tk.StringVar(value=lead_default)
        lead_ent = ttk.Combobox(self.quote_rows_frame, values=lead_options,
                                 textvariable=lead_var)
        lead_ent.grid(row=row_num, column=8, sticky="ew", padx=2, pady=2)

        # 删除按钮
        del_btn = ctk.CTkButton(self.quote_rows_frame, text="删除", width=10, height=ROW_H,
                                fg_color=COLOR_DANGER, hover_color=COLOR_DANGER_HOVER,
                                command=lambda rd=row_data: self._delete_quote_row(rd))
        del_btn.grid(row=row_num, column=9, sticky="ew", padx=2, pady=2)

        row_data.update({
            "no_lbl": no_lbl,
            "model_cb": model_cb,
            "qty_ent": qty_ent,
            "price_ent": price_ent,
            "amount_lbl": amount_lbl,
            "gw_ent": gw_ent,
            "vol_ent": vol_ent,
            "img_btn": img_btn,
            "lead_var": lead_var,
            "lead_ent": lead_ent,
            "del_btn": del_btn,
            "packing": None,
            "image_path": None,
            "image_manual": False,
            "gw_manual": False,
            "vol_manual": False,
        })
        self.quote_rows.append(row_data)
        self._refresh_quote_row_numbers()

    def _delete_quote_row(self, row_data):
        if len(self.quote_rows) <= 1:
            self._clear_quote_row(row_data)
            self._calculate_quote_totals()
            return
        for w in row_data.values():
            if isinstance(w, (tk.Widget, ctk.CTkBaseClass)):
                try:
                    w.destroy()
                except Exception:
                    pass
        self.quote_rows.remove(row_data)
        # 重新摆放剩余行（row=0 是表头，数据行从 row=1 开始）
        for i, rd in enumerate(self.quote_rows):
            for key in ("no_lbl", "model_cb", "qty_ent", "price_ent",
                        "amount_lbl", "gw_ent", "vol_ent", "img_btn",
                        "lead_ent", "del_btn"):
                w = rd.get(key)
                if w is not None:
                    try:
                        w.grid_configure(row=i + 1)
                    except Exception:
                        pass
        self._refresh_quote_row_numbers()
        self._calculate_quote_totals()

    def _clear_quote_row(self, row_data):
        try:
            row_data["model_cb"].set("")
        except Exception:
            pass
        try:
            row_data["qty_ent"].delete(0, "end")
        except Exception:
            pass
        try:
            row_data["price_ent"].delete(0, "end")
        except Exception:
            pass
        for k in ("gw_ent", "vol_ent"):
            try:
                row_data[k].delete(0, "end")
            except Exception:
                pass
        try:
            row_data["img_btn"].configure(text="孚盟图片")
        except Exception:
            pass
        row_data["packing"] = None
        row_data["image_path"] = None
        row_data["image_manual"] = False
        row_data["_image_fetching"] = False
        row_data["_image_request_id"] = int(row_data.get("_image_request_id", 0) or 0) + 1
        row_data["_image_fetching"] = False
        row_data["gw_manual"] = False
        row_data["vol_manual"] = False

    def _reset_quote_rows(self):
        for rd in list(self.quote_rows):
            for w in rd.values():
                if isinstance(w, (tk.Widget, ctk.CTkBaseClass)):
                    try:
                        w.destroy()
                    except Exception:
                        pass
        self.quote_rows = []
        self._add_quote_row()
        self._calculate_quote_totals()

    def _refresh_quote_row_numbers(self):
        for i, rd in enumerate(self.quote_rows):
            try:
                rd["no_lbl"].configure(text=str(i + 1))
            except Exception:
                pass

    # ---------- 型号联想 / 选中 ----------
    def _update_quote_model_suggestions(self, event, combobox, row_data):
        # 方向键 / 回车 / Esc 不刷新建议
        if event and getattr(event, "keysym", "") in ("Return", "Escape", "Up", "Down", "Tab"):
            return
        query = (combobox.get() or "").strip()
        if not query:
            if hasattr(self, "_hide_suggestion_popup"):
                self._hide_suggestion_popup(combobox)
            return
        product_names = [p.get("name", "") for p in self.ctx.products_data.get("products", []) if p.get("name")]
        if self.ctx.model_searcher:
            suggestions = self.ctx.model_searcher.suggest_models(query, source_models=product_names)
        else:
            ql = query.lower()
            suggestions = [n for n in product_names if ql in n.lower()][:20]
        suggestions = [s for s in suggestions if s.strip()][:20]
        if not suggestions:
            if hasattr(self, "_hide_suggestion_popup"):
                self._hide_suggestion_popup(combobox)
            return
        try:
            combobox.configure(values=suggestions)
        except Exception:
            pass
        # 主动弹出建议浮层
        if hasattr(self, "_show_suggestion_popup"):
            self._show_suggestion_popup(
                combobox, suggestions,
                lambda value, c=combobox, rd=row_data: self._on_quote_model_selected(c, rd),
            )

    def _on_quote_model_selected(self, combobox, row_data):
        # 选中/确认后关闭建议弹层
        if hasattr(self, "_hide_suggestion_popup"):
            try:
                self._hide_suggestion_popup(combobox)
            except Exception:
                pass
        model_name = (combobox.get() or "").strip()
        if not model_name:
            row_data["packing"] = None
            if not row_data.get("image_manual"):
                row_data["image_path"] = None
            self._calculate_quote_totals()
            return
        packing = None
        if self.ctx.model_searcher:
            packing = self.ctx.model_searcher.find_product_packing(model_name, self.ctx.products_data)
        row_data["packing"] = packing
        # 选中有装箱数据的型号 → 重新启用自动计算（覆盖之前的手填）
        if packing:
            row_data["gw_manual"] = False
            row_data["vol_manual"] = False
        # A row may have held an image for the previously selected model.
        # Clear that path before resolving the newly selected model's image.
        row_data["image_path"] = None
        row_data["image_manual"] = False
        try:
            row_data["img_btn"].configure(text="获取中")
        except Exception:
            pass
        self._refresh_quote_image(row_data)
        self._calculate_quote_totals()

    def _find_product_bill_code(self, model_name):
        normalized = (model_name or "").strip().casefold()
        if not normalized:
            return ""
        for product in self.ctx.products_data.get("products", []):
            if not isinstance(product, dict):
                continue
            if str(product.get("name") or "").strip().casefold() == normalized:
                return str(product.get("bill_code") or "").strip()
        return ""

    def _set_quote_image_state(self, row_data, path=None, status=""):
        if row_data not in getattr(self, "quote_rows", []):
            return
        row_data["image_path"] = path or None
        row_data["image_manual"] = False
        button = row_data.get("img_btn")
        if button is not None:
            try:
                button.configure(text="已获取" if path else "孚盟图片")
            except Exception:
                pass
        if status and hasattr(self, "quote_status_var"):
            self.quote_status_var.set(status)

    def _refresh_quote_image(self, row_data, force=False):
        """Fetch one product image from Fumamx in the background."""
        model = (row_data.get("model_cb").get() or "").strip()
        if not model:
            return
        bill_code = self._find_product_bill_code(model)
        client = getattr(self.ctx, "fumamx_client", None)
        if not bill_code:
            self._set_quote_image_state(row_data, None, f"{model} 没有产品 billCode")
            return
        if client is None or not client.enabled:
            self._set_quote_image_state(
                row_data,
                None,
                "孚盟图片未启用，请在设置中配置 App ID/App Secret",
            )
            return
        if row_data.get("_image_fetching"):
            return
        if row_data.get("image_path") and not force:
            return
        request_id = int(row_data.get("_image_request_id", 0) or 0) + 1
        row_data["_image_request_id"] = request_id
        row_data["_image_fetching"] = True
        try:
            row_data["img_btn"].configure(text="获取中")
        except Exception:
            pass

        def worker():
            try:
                path, message = client.fetch_product_image(
                    model, bill_code, force_refresh=bool(force)
                )
            except Exception as exc:
                path, message = None, f"图片获取失败：{type(exc).__name__}"

            def finish():
                current_model = (row_data.get("model_cb").get() or "").strip()
                if current_model != model or row_data.get("_image_request_id") != request_id:
                    return
                row_data["_image_fetching"] = False
                if path:
                    self._set_quote_image_state(row_data, path, f"{model} 图片已从孚盟获取")
                else:
                    self._set_quote_image_state(row_data, None, f"{model} 图片未获取：{message}")

            post = getattr(self.ctx, "post_to_ui", None)
            if callable(post):
                post(finish)
            else:
                self.root.after(0, finish)

        threading.Thread(target=worker, daemon=True, name="fumamx-product-image").start()

    def _ensure_quote_images_before_generate(self):
        """Finish missing image downloads before writing the quotation file."""
        client = getattr(self.ctx, "fumamx_client", None)
        if client is None or not client.enabled:
            return
        for row_data in self.quote_rows:
            model = (row_data.get("model_cb").get() or "").strip()
            if not model or row_data.get("image_path"):
                continue
            bill_code = self._find_product_bill_code(model)
            if not bill_code:
                continue
            try:
                path, message = client.fetch_product_image(model, bill_code)
            except Exception as exc:
                path, message = None, f"图片获取失败：{type(exc).__name__}"
            if path:
                self._set_quote_image_state(row_data, path)
            elif hasattr(self, "quote_status_var"):
                self.quote_status_var.set(f"{model} 图片未获取：{message}")

    # ---------- 批量识别 ----------
    def _parse_quote_bulk_lines(self, raw_text):
        items = []
        invalid = []
        for line in (raw_text or "").splitlines():
            text = line.strip()
            if not text:
                continue
            m3 = re.match(r"^\s*(.+?)[\s,，]+(\d+(?:\.\d+)?)\s*(?:pcs?|台|个|支)?\s*[,，\s]+\$?(\d+(?:\.\d+)?)\s*(?:USD|美元)?\s*$",
                          text, re.IGNORECASE)
            if m3:
                items.append((m3.group(1).strip(), m3.group(2).strip(), m3.group(3).strip()))
                continue
            m2 = re.match(r"^\s*(.+?)[\s,，]+(\d+(?:\.\d+)?)\s*(?:pcs?|台|个|支)?\s*$",
                          text, re.IGNORECASE)
            if m2:
                items.append((m2.group(1).strip(), m2.group(2).strip(), ""))
                continue
            if len(text) > 2:
                items.append((text, "1", ""))
            else:
                invalid.append(text)
        return items, invalid

    def _import_quote_bulk_text(self):
        raw = self.quote_bulk_text.get("1.0", "end").strip()
        if not raw:
            messagebox.showwarning("提示", "请先在文本框中粘贴内容。")
            return
        items, invalid = self._parse_quote_bulk_lines(raw)
        if not items:
            messagebox.showwarning("提示", "未识别到有效内容。")
            return

        self._reset_quote_rows()
        while len(self.quote_rows) < len(items):
            self._add_quote_row()

        for rd, (model, qty, price) in zip(self.quote_rows, items):
            rd["model_cb"].set(model)
            rd["qty_ent"].delete(0, "end")
            rd["qty_ent"].insert(0, qty)
            if price:
                rd["price_ent"].delete(0, "end")
                rd["price_ent"].insert(0, price)
            self._on_quote_model_selected(rd["model_cb"], rd)

        self._calculate_quote_totals()

        msg_parts = [f"已识别 {len(items)} 条商品。"]
        if invalid:
            msg_parts.append(f"未识别行: {len(invalid)} 条")
        messagebox.showinfo("识别完成", "\n".join(msg_parts))

    # ---------- 毛重/体积手动输入 ----------
    @staticmethod
    def _set_quote_entry(entry, text):
        """程序化写入输入框（不触发用户编辑事件）。仅当内容变化时才改写，避免打断光标。"""
        if entry is None:
            return
        try:
            if (entry.get() or "").strip() == str(text).strip():
                return
            entry.delete(0, "end")
            entry.insert(0, str(text))
        except Exception:
            pass

    @staticmethod
    def _parse_quote_float(entry):
        """解析毛重/体积输入框为 float，空或非法返回 0.0。"""
        if entry is None:
            return 0.0
        try:
            s = (entry.get() or "").strip()
        except Exception:
            return 0.0
        if not s:
            return 0.0
        for ch in "$￥€£":
            if s.startswith(ch):
                s = s[1:].strip()
                break
        s = re.sub(r"[^0-9.\-]", "", s)
        try:
            return float(s or 0)
        except ValueError:
            return 0.0

    def _on_quote_gw_edited(self, row_data):
        """用户手改毛重 → 标记为手动，自动计算不再覆盖。"""
        row_data["gw_manual"] = bool((self._safe_entry_text(row_data.get("gw_ent"))).strip())
        self._calculate_quote_totals()

    def _on_quote_vol_edited(self, row_data):
        """用户手改体积 → 标记为手动，自动计算不再覆盖。"""
        row_data["vol_manual"] = bool((self._safe_entry_text(row_data.get("vol_ent"))).strip())
        self._calculate_quote_totals()

    @staticmethod
    def _safe_entry_text(entry):
        if entry is None:
            return ""
        try:
            return entry.get() or ""
        except Exception:
            return ""

    # ---------- 计算合计 ----------
    def _calculate_quote_totals(self):
        total_qty = 0.0
        total_amount = money_amount(0)
        total_gw = 0.0
        total_vol = 0.0

        for rd in self.quote_rows:
            qty = parse_amount(rd["qty_ent"].get())
            amount = line_amount(rd['qty_ent'].get(), rd['price_ent'].get())
            packing = rd.get("packing")
            if isinstance(packing, str):
                packing = parse_packing_components(packing)

            # 有装箱数据且未被手动改写 → 自动算并写入输入框；否则保留输入框现值（含手填）
            if packing and qty > 0:
                pcs_per_ctn = packing.get("pcs_per_carton", 0) or 0
                ctn_kg = packing.get("ctn_kg", 0) or 0
                cuft = packing.get("cuft", 0) or 0
                if pcs_per_ctn > 0:
                    if not rd.get("gw_manual"):
                        self._set_quote_entry(
                            rd.get("gw_ent"),
                            f"{calculate_gross_weight_with_buffer(ctn_kg, pcs_per_ctn, qty):.2f}")
                    if not rd.get("vol_manual"):
                        self._set_quote_entry(
                            rd.get("vol_ent"),
                            f"{round_up_cbm((cuft / pcs_per_ctn) * qty * CUFT_TO_CBM):.3f}")

            # 汇总按输入框实际值（含手填）
            row_gw = self._parse_quote_float(rd.get("gw_ent"))
            row_vol = self._parse_quote_float(rd.get("vol_ent"))

            try:
                rd["amount_lbl"].configure(text=f"{getattr(self, '_quote_currency_symbol', '$')}{amount:.2f}")
            except Exception:
                pass

            total_qty += qty
            total_amount += amount
            total_gw += row_gw
            total_vol += row_vol

        qty_disp = int(total_qty) if total_qty == int(total_qty) else total_qty
        self.quote_total_qty_var.set(f"{qty_disp} PCS")
        self.quote_total_amount_var.set(f"{getattr(self, '_quote_currency_symbol', '$')}{total_amount:.2f}")
        self.quote_total_gw_var.set(f"{total_gw:.2f} KGS")
        self.quote_total_vol_var.set(f"{total_vol:.3f} CBM")

    def _quote_show_progress(self):
        """显示独立进度条窗口。"""
        try:
            if hasattr(self, "_quote_progress_dialog") and self._quote_progress_dialog:
                return
            
            dialog = Toplevel(self.root)
            dialog.title("生成报价单")
            dialog.transient(self.root)
            fit_toplevel_to_screen(
                dialog,
                width=380,
                height=160,
                min_width=340,
                min_height=140,
                resizable=False,
            )
            
            # 居中显示
            dialog.update_idletasks()
            x = self.root.winfo_x() + (self.root.winfo_width() - dialog.winfo_width()) // 2
            y = self.root.winfo_y() + (self.root.winfo_height() - dialog.winfo_height()) // 2
            dialog.geometry(f"+{x}+{y}")
            
            # 进度条
            progress_frame = ctk.CTkFrame(dialog, fg_color="transparent")
            progress_frame.pack(fill="both", expand=True, padx=20, pady=20)
            
            self._quote_progress_bar = ctk.CTkProgressBar(progress_frame, width=320, height=20)
            self._quote_progress_bar.set(0)
            self._quote_progress_bar.pack(pady=(10, 15))
            
            # 百分比和状态文字
            self._quote_progress_label = ctk.CTkLabel(progress_frame, text="0%",
                                                       font=("Microsoft YaHei UI", 14))
            self._quote_progress_label.pack()

            fit_toplevel_to_screen(
                dialog,
                width=380,
                min_width=340,
                min_height=140,
                resizable=False,
            )

            self._quote_progress_dialog = dialog
        except Exception:
            pass

    def _quote_hide_progress(self):
        """关闭独立进度条窗口。"""
        try:
            if hasattr(self, "_quote_progress_dialog") and self._quote_progress_dialog:
                self._quote_progress_dialog.destroy()
                self._quote_progress_dialog = None
            if hasattr(self, "_quote_progress_bar"):
                self._quote_progress_bar = None
            if hasattr(self, "_quote_progress_label"):
                self._quote_progress_label = None
        except Exception:
            pass

    def _quote_set_progress(self, frac, text=None):
        """更新独立进度条窗口的进度（frac: 0~1）和百分比显示。"""
        try:
            if hasattr(self, "_quote_progress_bar") and self._quote_progress_bar:
                self._quote_progress_bar.set(max(0.0, min(1.0, frac)))
            if hasattr(self, "_quote_progress_label") and self._quote_progress_label:
                percent = int(frac * 100)
                display_text = f"{percent}%"
                if text:
                    display_text = f"{percent}% - {text}"
                self._quote_progress_label.configure(text=display_text)
            self.root.update_idletasks()
        except Exception:
            pass

    def _collect_quote_products(self):
        """采集当前有效商品行，供预览、Word 和报价记录共同使用。"""
        products = []
        for row in self.quote_rows:
            model = (row["model_cb"].get() or "").strip()
            qty_str = (row["qty_ent"].get() or "").strip()
            if not model or not qty_str:
                continue
            qty = parse_amount(qty_str, strict=True)
            price = parse_amount(row["price_ent"].get(), strict=True)
            gw = parse_amount(self._safe_entry_text(row.get('gw_ent')), strict=True)
            volume = parse_amount(self._safe_entry_text(row.get('vol_ent')), strict=True)
            if gw < 0 or volume < 0:
                raise ValueError('毛重和体积不能为负数')

            raw_packing = row.get("packing")
            packing_text = ""
            if isinstance(raw_packing, str):
                packing_text = raw_packing
            elif isinstance(raw_packing, dict):
                pcs_per_carton = raw_packing.get("pcs_per_carton", 0) or 0
                carton_kg = raw_packing.get("ctn_kg", 0) or 0
                volume_unit = (raw_packing.get("volume_unit") or "CUFT").upper()
                if volume_unit == "CBM":
                    carton_volume = raw_packing.get("ctn_cbm", 0) or 0
                else:
                    carton_volume = raw_packing.get("cuft", 0) or 0
                packing_text = (
                    f"{pcs_per_carton}/CTN, {carton_kg} KGS, "
                    f"{carton_volume} {volume_unit}"
                )

            products.append({
                "model": model,
                "qty": qty,
                "unit_price": price,
                "amount": float(line_amount(qty_str, row['price_ent'].get(), strict=True)),
                "gw": gw,
                "volume": volume,
                "packing": packing_text,
                "lead_time": (row["lead_var"].get() or "").strip() or "Available Inventory",
                "image_path": row.get("image_path"),
                "brand": "MEANWELL POWER SUPPLY",
            })
        return products

    def _collect_quotation_data(self):
        """组装预览和 Word 生成共同使用的完整报价单数据。"""
        products = self._collect_quote_products()
        client_name_input = (
            (self.quote_client_combo.get() or "").strip()
            if hasattr(self, "quote_client_combo") else ""
        )
        matched_client = self._get_selected_quote_client()
        if matched_client:
            province_city = matched_client.get("address_province_city", "")
            country = matched_client.get("address_country", "")
            client_record = {
                "customer_id": matched_client.get("customer_id", ""),
                "bill_code": matched_client.get("bill_code", ""),
                "company_name": matched_client.get("company_name", ""),
                "address_detail": matched_client.get("address_detail", ""),
                "address": matched_client.get("address", ""),
                "address_province_city": province_city,
                "address_country": country,
                "attn": matched_client.get("attn", ""),
                "tel": matched_client.get("tel", ""),
                "email": matched_client.get("email", ""),
                "whatsapp": matched_client.get("whatsapp", ""),
                # 单号后缀来源快照：事后复盘“这单为什么用这个后缀”
                "short_name": str(matched_client.get("short_name") or ""),
                "short_code": str(matched_client.get("short_code") or ""),
                "from_library": True,
            }
            selected_attn = (
                (self.quote_attn_combo.get() or "").strip()
                if hasattr(self, "quote_attn_combo") else ""
            )
            if selected_attn:
                client_record["attn"] = selected_attn
                contact = (getattr(self, "_quote_contacts_map", {}) or {}).get(selected_attn)
                if contact:
                    if contact.get("email"):
                        client_record["email"] = contact.get("email")
                    if contact.get("whatsapp"):
                        client_record["whatsapp"] = contact.get("whatsapp")
                    phone = contact.get("mobile") or contact.get("tel")
                    if phone:
                        client_record["tel"] = phone
        else:
            client_record = {
                "company_name": client_name_input,
                "attn": (self.quote_attn_combo.get() or "").strip()
                if hasattr(self, "quote_attn_combo") else "",
                "from_library": False,
            }

        from utils.text_utils import strip_background_check
        purchaser = strip_background_check(client_record.get("company_name", ""))
        address = get_buyer_address(client_record, include_legacy_parts=False)

        operator_label = (self.quote_served_by_var.get() or "").strip()
        operator = (getattr(self, "_quote_operator_map", {}) or {}).get(operator_label) or {}
        operator_name = self._get_quote_selected_operator_name()
        try:
            from core.auth import get_operator_title
            operator_title = get_operator_title(operator) if operator else "Mr."
        except Exception:
            operator_title = "Mr."
        operator_phone = (operator.get("phone") or self.quote_whatsapp_var.get() or "").strip()
        operator_email = (operator.get("email") or self.quote_email_var.get() or "").strip()

        from utils.text_utils import extract_customer_code_from_invoice_no
        client_record["document_code"] = extract_customer_code_from_invoice_no(
            self.quote_no_var.get() if hasattr(self, "quote_no_var") else ""
        )

        data = {
            "products": products,
            "quote_no": (self.quote_no_var.get() or "").strip() or "Quotation",
            "quote_date": (self.quote_date_var.get() or "").strip(),
            "served_by": operator_label,
            "whatsapp": (self.quote_whatsapp_var.get() or "").strip(),
            "email": (self.quote_email_var.get() or "").strip(),
            "address_line1": ((self.ctx.config_data.get("quotation_settings", {}) or {})
                              .get("address_line1", "")),
            "address_line2": ((self.ctx.config_data.get("quotation_settings", {}) or {})
                              .get("address_line2", "")),
            "client": client_record,
            "purchaser": purchaser,
            "address": address,
            "attn": client_record.get("attn", ""),
            "kulon_attn": operator_name,
            "operator_title": operator_title,
            "operator_name": operator_name,
            "operator_phone": operator_phone,
            "operator_email": operator_email,
            "currency_code": getattr(self, "_quote_currency_code", "USD"),
            "currency_symbol": getattr(self, "_quote_currency_symbol", "$"),
            "price_term": (self.quote_price_term_var.get() or "").strip(),
            "shipping_costs": (self.quote_shipping_costs_var.get() or "").strip(),
            "delivery_method": (self.quote_delivery_method_var.get() or "").strip(),
            "co_bl_fee": (self.quote_co_bl_fee_var.get() or "").strip(),
            "created_by": self._quote_acting_username(),
            "created_by_name": self._quote_acting_display_name(),
        }
        # 运费 / CO.&B/L 支持待定文字（如 TBD）：数字才计入合计，文字原样保存。
        fee_amounts = []
        for field in ('shipping_costs', 'co_bl_fee'):
            text, amount, _numeric = fee_display_and_amount(data[field])
            data[field] = text
            fee_amounts.append(amount)
        total_amount = money_total([product.get('amount', 0) for product in products] + fee_amounts, strict=True)
        data["total_amount_with_shipping"] = f"{total_amount:.2f}"
        data["customer_email"] = client_record.get("email", "")
        data["customer_whatsapp"] = (
            client_record.get("whatsapp", "") or client_record.get("tel", "")
        )

        intro_text = ""
        if hasattr(self, "quote_intro_text"):
            intro_text = self.quote_intro_text.get("1.0", "end").strip()
        if not intro_text:
            intro_text = self._default_quote_intro_text()
        data["intro_text"] = intro_text

        filler_data = dict(data)
        filler_data["email"] = data["customer_email"]
        filler_data["whatsapp"] = data["customer_whatsapp"]
        return data, filler_data

    # ---------- 生成报价单 ----------
    def generate_quotation_action(self, version="detailed"):
        try:
            with document_guard(QUOTATION_FILE):
                return self._generate_quotation_action(version)
        except (OSError, ValueError) as exc:
            messagebox.showerror("报价未保存", str(exc))

    def _generate_quotation_action(self, version="detailed"):
        """
        version: "detailed" (含公司介绍) | "simple" (只有商品表)
        """
        selected_operator = (self.quote_served_by_var.get() or "").strip()
        if not (getattr(self, "_quote_operator_map", {}) or {}).get(selected_operator):
            messagebox.showwarning(
                "未分配业务员",
                "当前账号尚未分配业务员，请联系管理员完成分配后再生成报价单。",
            )
            return

        # 确保毛重/体积输入框已按最新数量自动填好（手填值保留）
        try:
            self._calculate_quote_totals()
        except Exception:
            pass

        self._ensure_quote_images_before_generate()
        data, data_for_filler = self._collect_quotation_data()
        _, records = load_documents(QUOTATION_FILE, 'quotations')
        prepare_document(records, 'quotations', data, self.ctx.perm)
        products = data["products"]

        if not products:
            messagebox.showwarning("提示", "请至少录入一条有效商品（型号 + 数量）。")
            return

        # Word 模板动态行数，无需限制商品上限（实测 20+ 行也没问题）
        if version == "detailed":
            template_path = TEMPLATE_QUOTE_WORD_DETAILED
            version_label = "详细版"
        else:
            template_path = TEMPLATE_QUOTE_WORD_SIMPLE
            version_label = "简洁版"

        if not os.path.isfile(template_path):
            messagebox.showerror("缺少模板",
                                 f"未找到 {version_label} Word 模板:\n{template_path}\n\n"
                                 "请确认 templates 目录下存在 Quote from Kulon.docx 和 "
                                 "Quote from Kulon (Simple).docx。")
            return

        if not self._ensure_output_dir_selected():
            return
        os.makedirs(self.ctx.output_dir, exist_ok=True)

        quote_no = data["quote_no"]
        # 文件名在日期后追加版本标记：简洁版 S / 详细版 F
        # 如 KLQ-LXW-260604-ABC → 简洁 KLQ-LXW-260604S-ABC / 详细 KLQ-LXW-260604F-ABC
        version_marker = "F" if version == "detailed" else "S"
        file_no = versioned_quote_number(quote_no, version_marker)
        safe_no = sanitize_filename_component(file_no)
        out_docx = os.path.join(self.ctx.output_dir, f"{safe_no}.docx")
        authorize_output_path(out_docx, self.ctx.perm, ORDER_FILE, QUOTATION_FILE)

        # 整个生成过程都显示进度条，让用户直观看到进度（生成 Word → 完成）
        self.quote_status_var.set(f"正在生成 {version_label} Word 报价单...")
        self._quote_show_progress()
        self._quote_set_progress(0.10, f"生成 {version_label} Word  10%")

        # Keep the version marker consistent between the filename and Word body.
        data_for_filler = dict(data_for_filler)
        data_for_filler["quote_no"] = file_no
        result = generate_word_quotation(template_path, out_docx, data_for_filler)

        if result.get("error"):
            self.quote_status_var.set("生成失败")
            self._quote_hide_progress()
            messagebox.showerror("失败", result["error"])
            return

        result["pdf"] = ""
        self._quote_set_progress(1.0, "✓ 生成完成  100%")
        # 生成结束后稍作停留再隐藏进度条
        self.root.after(2500, self._quote_hide_progress)

        # 保存本次在 KulonTool 内创建的报价，供“报价转 PI”继续使用。
        self._append_quotation_log_async(data, result)

        totals = result.get("totals", {})
        self.quote_status_var.set(
            f"{version_label} Word 已生成：{os.path.basename(result['docx'])} "
            f"（{totals.get('items', 0)} 项，合计 {getattr(self, '_quote_currency_symbol', '$')}{totals.get('amount', 0):.2f}）"
        )
        messagebox.showinfo("成功",
                            f"{version_label} 报价单 Word 已生成:\n"
                            f"{result['docx']}\n\n"
                            f"请先核对原文件数据，确认无误后再自行另存为 PDF。\n\n"
                            f"商品数: {totals.get('items', 0)}\n"
                            f"合计金额: {getattr(self, '_quote_currency_symbol', '$')}{totals.get('amount', 0):.2f}\n"
                            f"总毛重: {totals.get('gw', 0):.2f} KGS\n"
                            f"总体积: {totals.get('vol', 0):.3f} CBM")
        # 自动打开存储文件夹
        try:
            os.startfile(self.ctx.output_dir)
        except Exception:
            pass

    def _append_quotation_log_async(self, data, result):
        data_snapshot = dict(data or {})
        data_snapshot["products"] = [
            dict(item) for item in data_snapshot.get("products", [])
        ]
        data_snapshot["client"] = dict(data_snapshot.get("client") or {})
        result_snapshot = dict(result or {})

        def worker():
            try:
                saved = self._append_quotation_log(data_snapshot, result_snapshot)
            except Exception:
                log.exception("Quotation history save failed")
                saved = False
            if not saved:
                log.warning(
                    "Quotation generated but local history save failed: quote_no=%s",
                    data_snapshot.get("quote_no", ""),
                )
                def warn():
                    messagebox.showwarning(
                        "报价文件已生成，但历史登记失败",
                        "报价历史保存失败或存在并发冲突，请刷新核对后重试。\n"
                        "Word 文件仍保留，但尚未确认可从历史导入 PI。\n\n"
                        + str(result_snapshot.get("docx", "")),
                    )
                post = getattr(self.ctx, "post_to_ui", None)
                if callable(post):
                    post(warn)

        if document_guard_held(QUOTATION_FILE):
            worker()
        else:
            threading.Thread(target=worker, daemon=True).start()

    def _append_quotation_log(self, data, result):
        """Store user-created quotations locally; no Fumamx order data is used."""
        try:
            with document_guard(QUOTATION_FILE):
                quotation_log, quotations = load_documents(QUOTATION_FILE, 'quotations')
                quote_no = str(data.get("quote_no") or "").strip()
                record = dict(data)
                record["quotation_id"] = data.get("quotation_id") or f"QUOTATION_{quote_no}"
                record["docx_path"] = result.get("docx", "")
                record["pdf_path"] = result.get("pdf", "")
                record["status"] = data.get("status") or "pending"
                upsert_document(quotations, 'quotations', record, getattr(getattr(self, 'ctx', None), 'perm', None))
                return save_json_data(QUOTATION_FILE, quotation_log)
        except (OSError, DocumentAccessError):
            return False
