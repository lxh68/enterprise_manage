from ui.components import Canvas, Toplevel
# -*- coding: utf-8 -*-
"""运费计算器 Tab。

流程：
1. 货物来源：① 从已生成的报价单导入（带出重量/体积/客户/目的地）
            ② 批量识别产品型号（与报价单/PI 相同）
2. 选择运输方式（海运/空运/快递/陆运）与贸易方式（国内交货/FOB/DDP）
3. 出发地固定 HangZhou，目的地 + 目的区域
4. 点「询价」生成并保存一张「运费报价单」（半自动：物流随后在
   「运费报价单」Tab 回填价格）
5. 底部按勾选的贸易方式分列对比：国内交货可直接按 长三角¥2/kg、
   珠三角¥3/kg 算出；FOB/DDP 在物流回填前显示「待报价」。
"""

import queue
import re
import math
import threading
import tkinter as tk
from ui import feedback as messagebox
from ui import components as ttk

from config import (
    CUFT_TO_CBM,
    FREIGHT_SHIPPING_METHODS,
    FREIGHT_ORIGIN,
    FREIGHT_REGIONS,
    FREIGHT_DOMESTIC_REGIONS,
    FREIGHT_DOMESTIC_RATES,
    FREIGHT_DELIVERY_DOMESTIC,
    FREIGHT_DELIVERY_OVERSEAS,
    FREIGHT_OVERSEAS_TRADE_METHODS,
    FREIGHT_SHIP_TRADE_ALLOWED,
    FREIGHT_SHIP_TRADE_LOCKED,
    FREIGHT_SHIP_DISABLED,
    FREIGHT_INSURANCE_TRADE_METHODS,
    FREIGHT_EXTRA_ITEMS,
    FREIGHT_COUNTRY_REGION,
)
from utils.calculations import calculate_gross_weight_with_buffer, round_up_cbm, parse_packing_components
from utils import freight_store
from utils.app_logger import get_logger
from utils.freight_rates import get_cached_rates, load_rates, get_exchange_rate
from ui.dialogs import fit_toplevel_to_screen


# 货值输入框禁用态（非 DDP/CIF）显示的灰色提示占位文字。
# 读取货值时遇到此值视同空（不当作真实货值），避免误存进 record / 误算保费。
FREIGHT_CARGO_DISABLED_HINT = "当前不需要货值"
log = get_logger("calc_tab")


class CalcTabComponent:
    """运费计算器 Tab 组件（从 CalcTabMixin 拆出，组合替代继承）。

    注入 ctx + root + 两个建议下拉回调（共享自 PITabMixin，同 SearchModel 模式）。
    """

    def __init__(self, ctx, root, show_suggestion_popup, hide_suggestion_popup):
        self.ctx = ctx
        self.root = root
        self._show_suggestion_popup = show_suggestion_popup
        self._hide_suggestion_popup = hide_suggestion_popup
        self._freight_rates_snapshot = get_cached_rates()
        self._freight_rates_result_queue = queue.Queue(maxsize=1)
        self._freight_rates_loading = False
        self._freight_rates_loaded = False
        self._freight_rates_poll_id = None
        self._freight_rates_thread = None
        self._freight_inquiry_result_queue = None
        self._freight_inquiry_poll_id = None
        self._freight_inquiry_thread = None
        self._freight_inquiry_submitting = False

    def setup(self, parent):
        # 运行期状态
        self.calc_rows = []
        self.calc_row_counter = 1
        self._calc_total_gw = 0.0
        self._calc_total_volume = 0.0
        self._freight_current_inquiry_id = None
        self._freight_source_var = tk.StringVar(value="手动输入")

        outer = ttk.Frame(parent, padding="14")
        outer.pack(fill="both", expand=True)

        # 滚动画布（内容较多，避免小窗口放不下）
        canvas = Canvas(outer, highlightthickness=0)
        vsb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        frame = ttk.Frame(canvas)
        frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=frame, anchor="nw", tags="calc_inner")
        # 让内容宽度随画布宽度自适应（否则内容固定窄、不随窗口宽度变化）
        canvas.bind("<Configure>", lambda e: canvas.itemconfig("calc_inner", width=e.width))
        canvas.configure(yscrollcommand=vsb.set)
        from ui.scrolling import bind_form_canvas
        bind_form_canvas(canvas, frame, "calc_inner")
        canvas.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self._calc_canvas = canvas

        # ---------- 标题 ----------
        header_frame = ttk.Frame(frame)
        header_frame.pack(fill="x", pady=(0, 12))
        ttk.Label(header_frame, text="运费计算器", font=("TkDefaultFont", 15, "bold")).pack(side="left")
        ttk.Button(header_frame, text="清空所有", command=self._reset_freight_form).pack(side="right")

        # ---------- 货物来源 ----------
        source_frame = ttk.LabelFrame(frame, text="货物来源", padding="10")
        source_frame.pack(fill="x", pady=(0, 12))
        top_row = ttk.Frame(source_frame)
        top_row.pack(fill="x")
        ttk.Label(top_row, text="当前来源：").pack(side="left", padx=(12, 0))
        ttk.Label(top_row, textvariable=self._freight_source_var,
                  foreground="#2c3e50", font=("TkDefaultFont", 10, "bold")).pack(side="left")

        ttk.Label(source_frame, text="或批量识别产品型号（每行：型号 数量pcs）：",
                  foreground="gray").pack(anchor="w", pady=(8, 4))
        self.calc_bulk_text = tk.Text(source_frame, height=4, wrap="word")
        self.calc_bulk_text.pack(fill="x", expand=True)
        bulk_btn_frame = ttk.Frame(source_frame)
        bulk_btn_frame.pack(fill="x", pady=(6, 0))
        ttk.Button(bulk_btn_frame, text="识别并填充", command=self._import_calc_bulk_text).pack(side="left")
        ttk.Button(bulk_btn_frame, text="清空文本",
                   command=lambda: self.calc_bulk_text.delete("1.0", tk.END)).pack(side="left", padx=(8, 0))

        # ---------- 货物明细表 ----------
        self.calc_table_frame = ttk.LabelFrame(frame, text="货物明细", padding="10")
        self.calc_table_frame.pack(fill="both", expand=True, pady=(0, 12))
        headers = ["型号 (Model)", "数量 (Qty)", "箱数 (Cartons)", "毛重 (G.W. KGS)", "体积 (Volume CBM)", "操作"]
        for i, h in enumerate(headers):
            ttk.Label(self.calc_table_frame, text=h, style="TableHeader.TLabel", anchor="center").grid(
                row=0, column=i, padx=1, pady=(0, 5), sticky="ew")
        for i in range(6):
            self.calc_table_frame.grid_columnconfigure(i, weight=1)
        self._add_calc_row()
        ttk.Button(frame, text="+ 添加产品行", command=self._add_calc_row).pack(anchor="w", pady=(0, 12))

        # ---------- 运输 / 贸易方式 ----------
        method_frame = ttk.LabelFrame(frame, text="运输与贸易方式", padding="10")
        method_frame.pack(fill="x", pady=(0, 12))

        # 第一排：交货性质（互斥单选）国内交货 / 国外交货
        ttk.Label(method_frame, text="交货性质：", width=10).grid(row=0, column=0, sticky="w", pady=4)
        delivery_box = ttk.Frame(method_frame)
        delivery_box.grid(row=0, column=1, sticky="w")
        self.freight_delivery_var = tk.StringVar(value=FREIGHT_DELIVERY_OVERSEAS)
        for i, name in enumerate((FREIGHT_DELIVERY_DOMESTIC, FREIGHT_DELIVERY_OVERSEAS)):
            ttk.Radiobutton(delivery_box, text=name, value=name,
                            variable=self.freight_delivery_var,
                            command=self._on_freight_delivery_changed).grid(row=0, column=i, padx=(0, 18))

        # 第二排：运输方式（复选；陆运灰掉；勾选联动贸易方式可选集 + 锁定项）
        ttk.Label(method_frame, text="运输方式：", width=10).grid(row=1, column=0, sticky="w", pady=4)
        ship_box = ttk.Frame(method_frame)
        ship_box.grid(row=1, column=1, sticky="w")
        self.freight_ship_vars = {}
        self.freight_ship_checks = {}
        for i, name in enumerate(FREIGHT_SHIPPING_METHODS):
            var = tk.BooleanVar(value=False)
            self.freight_ship_vars[name] = var
            chk = ttk.Checkbutton(ship_box, text=name, variable=var,
                                  command=self._on_freight_ship_changed)
            chk.grid(row=0, column=i, padx=(0, 14))
            if name in FREIGHT_SHIP_DISABLED:
                chk.configure(state="disabled")
            self.freight_ship_checks[name] = chk

        # 第三排：贸易方式（复选；按运输方式可选集启用/禁用；锁定项不可取消）
        ttk.Label(method_frame, text="贸易方式：", width=10).grid(row=2, column=0, sticky="w", pady=4)
        trade_box = ttk.Frame(method_frame)
        trade_box.grid(row=2, column=1, sticky="w")
        self.freight_trade_vars = {}
        self.freight_trade_checks = {}
        for i, name in enumerate(FREIGHT_OVERSEAS_TRADE_METHODS):
            var = tk.BooleanVar(value=False)
            self.freight_trade_vars[name] = var
            chk = ttk.Checkbutton(trade_box, text=name, variable=var,
                                  command=self._on_freight_trade_changed)
            chk.grid(row=0, column=i, padx=(0, 14))
            self.freight_trade_checks[name] = chk

        # 第四排：额外增项（正本提单 / 保费(DDP/CIF)）
        ttk.Label(method_frame, text="额外增项：", width=10).grid(row=3, column=0, sticky="w", pady=4)
        extra_box = ttk.Frame(method_frame)
        extra_box.grid(row=3, column=1, sticky="w")
        self.freight_extra_vars = {}
        self.freight_extra_checks = {}
        for i, name in enumerate(FREIGHT_EXTRA_ITEMS):
            var = tk.BooleanVar(value=False)
            self.freight_extra_vars[name] = var
            chk = ttk.Checkbutton(extra_box, text=name, variable=var,
                                  command=self._refresh_freight_estimate)
            chk.grid(row=0, column=i, padx=(0, 14))
            self.freight_extra_checks[name] = chk

        # ---------- 出发地 / 目的地 ----------
        route_frame = ttk.LabelFrame(frame, text="出发地 / 目的地", padding="10")
        route_frame.pack(fill="x", pady=(0, 12))
        ttk.Label(route_frame, text="出发地：").grid(row=0, column=0, sticky="w", pady=4)
        origin_ent = ttk.Entry(route_frame)
        origin_ent.insert(0, FREIGHT_ORIGIN)
        origin_ent.configure(state="disabled")
        origin_ent.grid(row=0, column=1, sticky="ew", padx=(0, 18), pady=4)

        # 客户目的国：可输入的下拉框（可打字、可选已知国家），填国家自动匹配目的区域
        # 下拉候选只列中文国家名（过滤掉中英双键里的英文键）；英文仍可手动输入并匹配区域
        ttk.Label(route_frame, text="客户目的国：").grid(row=0, column=2, sticky="w", pady=4)
        self.freight_dest_var = tk.StringVar()
        self._freight_dest_country_values = sorted(
            k for k in FREIGHT_COUNTRY_REGION if any(ord(ch) > 0x7F for ch in k))
        self.freight_dest_cb = ttk.Combobox(route_frame, textvariable=self.freight_dest_var,
                                            values=self._freight_dest_country_values, state="normal")
        self.freight_dest_cb.grid(row=0, column=3, sticky="ew", pady=4)
        self.freight_dest_cb.bind("<<ComboboxSelected>>", lambda e: self._on_freight_dest_changed())
        self.freight_dest_cb.bind("<KeyRelease>", lambda e: self._on_freight_dest_changed())

        # 目的区域：只读，由目的地国家自动映射；国内交货时只允许 长三角/珠三角
        ttk.Label(route_frame, text="目的区域：").grid(row=1, column=0, sticky="w", pady=4)
        self.freight_region_var = tk.StringVar()
        self.freight_region_cb = ttk.Combobox(route_frame, textvariable=self.freight_region_var,
                                              values=FREIGHT_REGIONS, state="readonly")
        self.freight_region_cb.grid(row=1, column=1, sticky="ew", padx=(0, 18), pady=4)
        self.freight_region_cb.bind("<<ComboboxSelected>>", lambda e: self._refresh_freight_all())

        ttk.Label(route_frame, text="货值(USD)：").grid(row=1, column=2, sticky="w", pady=4)
        self.freight_cargo_value_var = tk.StringVar()
        self.freight_cargo_ent = ttk.Entry(route_frame, textvariable=self.freight_cargo_value_var)
        self.freight_cargo_ent.grid(row=1, column=3, sticky="ew", pady=4)
        self.freight_cargo_ent.bind("<KeyRelease>", lambda e: self._refresh_freight_estimate())

        ttk.Label(route_frame, text="目的地详细地址：").grid(row=2, column=0, sticky="w", pady=4)
        self.freight_dest_address_var = tk.StringVar()
        self.freight_dest_address_ent = ttk.Entry(
            route_frame, textvariable=self.freight_dest_address_var)
        self.freight_dest_address_ent.grid(
            row=2, column=1, columnspan=3, sticky="ew", pady=4)
        ttk.Label(route_frame, text="（国内交货请选 长三角/珠三角；货值仅 DDP/CIF 可填，用于保费估算）",
                  foreground="gray").grid(row=3, column=0, columnspan=4, sticky="w", pady=4)
        route_frame.grid_columnconfigure(1, weight=1)
        route_frame.grid_columnconfigure(3, weight=1)

        # 初始化各联动状态（默认国外交货）
        self._on_freight_delivery_changed()

        # ---------- 汇总 ----------
        summary_frame = ttk.LabelFrame(frame, text="货物汇总", padding="12")
        summary_frame.pack(fill="x", pady=(0, 12))
        self.total_qty_var = tk.StringVar(value="0 PCS")
        self.total_cartons_var = tk.StringVar(value="0 CTNS")
        self.total_gw_var = tk.StringVar(value="0.00 KGS")
        self.total_volume_var = tk.StringVar(value="0.000 CBM")
        gp = {"padx": 18, "pady": 4, "sticky": "w"}
        ttk.Label(summary_frame, text="总数量:").grid(row=0, column=0, **gp)
        ttk.Label(summary_frame, textvariable=self.total_qty_var, font=("TkDefaultFont", 11, "bold"),
                  foreground="#2c3e50").grid(row=0, column=1, **gp)
        ttk.Label(summary_frame, text="总箱数:").grid(row=0, column=2, **gp)
        ttk.Label(summary_frame, textvariable=self.total_cartons_var, font=("TkDefaultFont", 11, "bold"),
                  foreground="#2c3e50").grid(row=0, column=3, **gp)
        ttk.Label(summary_frame, text="总毛重:").grid(row=1, column=0, **gp)
        ttk.Label(summary_frame, textvariable=self.total_gw_var, font=("TkDefaultFont", 11, "bold"),
                  foreground="#e67e22").grid(row=1, column=1, **gp)
        ttk.Label(summary_frame, text="总体积:").grid(row=1, column=2, **gp)
        ttk.Label(summary_frame, textvariable=self.total_volume_var, font=("TkDefaultFont", 11, "bold"),
                  foreground="#27ae60").grid(row=1, column=3, **gp)

        # ---------- 询价按钮 ----------
        action_frame = ttk.Frame(frame)
        action_frame.pack(fill="x", pady=(0, 10))
        self._freight_inquiry_btn = ttk.Button(
            action_frame,
            text="📨 询价（生成运费报价单）",
            command=self._freight_submit_inquiry,
        )
        self._freight_inquiry_btn.pack(side="left")
        if not self.ctx.perm.can('freight.inquiry'):
            self._freight_inquiry_btn.configure(state='disabled')
        if self.ctx.perm.can_any('freight.inquiry', 'freight.fill_quote'):
            ttk.Button(action_frame, text="刷新报价状态",
                       command=self._refresh_current_inquiry_quotes).pack(side="left", padx=(8, 0))
        self._freight_status_var = tk.StringVar(value="")
        ttk.Label(action_frame, textvariable=self._freight_status_var,
                  foreground="#2980b9").pack(side="left", padx=(12, 0))

        # ---------- 本地估算（按运输方式） ----------
        self.freight_estimate_frame = ttk.LabelFrame(
            frame, text="本地估算（按运输方式，参考价）", padding="12")
        self.freight_estimate_frame.pack(fill="x", pady=(0, 6))
        self._refresh_freight_estimate()

    # ==================================================================
    # 货物明细行
    # ==================================================================
    def _add_calc_row(self):
        row_idx = self.calc_row_counter
        row_data = {}

        model_cb = ttk.Combobox(self.calc_table_frame)
        model_cb.grid(row=row_idx, column=0, padx=5, pady=2, sticky="ew")
        model_cb.bind('<KeyRelease>', self._update_calc_suggestions)
        model_cb.bind('<<ComboboxSelected>>', lambda e: self._on_calc_model_selected(model_cb, row_data))
        model_cb.bind('<FocusOut>', lambda e: self._on_calc_model_selected(model_cb, row_data))
        model_cb.bind('<Return>', lambda e: self._on_calc_model_selected(model_cb, row_data))

        qty_ent = ttk.Entry(self.calc_table_frame)
        qty_ent.grid(row=row_idx, column=1, padx=5, pady=2, sticky="ew")
        qty_ent.bind('<KeyRelease>', lambda e: self._calculate_all_totals())
        qty_ent.bind('<FocusOut>', lambda e: self._calculate_all_totals())

        ctn_lbl = ttk.Label(self.calc_table_frame, text="0")
        ctn_lbl.grid(row=row_idx, column=2, padx=5, pady=2)
        gw_lbl = ttk.Label(self.calc_table_frame, text="0.00")
        gw_lbl.grid(row=row_idx, column=3, padx=5, pady=2)
        vol_lbl = ttk.Label(self.calc_table_frame, text="0.000")
        vol_lbl.grid(row=row_idx, column=4, padx=5, pady=2)

        del_btn = ttk.Button(self.calc_table_frame, text="删除", command=lambda: self._delete_calc_row(row_data))
        del_btn.grid(row=row_idx, column=5, padx=5, pady=2)

        row_data.update({
            "model_cb": model_cb,
            "qty_ent": qty_ent,
            "ctn_lbl": ctn_lbl,
            "gw_lbl": gw_lbl,
            "vol_lbl": vol_lbl,
            "del_btn": del_btn,
            "packing": None,
        })
        self.calc_rows.append(row_data)
        self.calc_row_counter += 1

    def _delete_calc_row(self, row_data):
        if len(self.calc_rows) <= 1:
            return
        for widget in row_data.values():
            if isinstance(widget, tk.Widget):
                widget.destroy()
        self.calc_rows.remove(row_data)
        self._calculate_all_totals()

    def _reset_calc_rows(self):
        for row in self.calc_rows:
            for widget in row.values():
                if isinstance(widget, tk.Widget):
                    widget.destroy()
        self.calc_rows = []
        self.calc_row_counter = 1
        self._add_calc_row()
        self._calculate_all_totals()

    def _reset_freight_form(self):
        """清空整个运费计算器表单。"""
        self._reset_calc_rows()
        if hasattr(self, "calc_bulk_text"):
            self.calc_bulk_text.delete("1.0", tk.END)
        if hasattr(self, "freight_delivery_var"):
            self.freight_delivery_var.set(FREIGHT_DELIVERY_OVERSEAS)
        for var in getattr(self, "freight_ship_vars", {}).values():
            var.set(False)
        for var in getattr(self, "freight_trade_vars", {}).values():
            var.set(False)
        for var in getattr(self, "freight_extra_vars", {}).values():
            var.set(False)
        if hasattr(self, "freight_dest_var"):
            self.freight_dest_var.set("")
        if hasattr(self, "freight_dest_address_var"):
            self.freight_dest_address_var.set("")
        if hasattr(self, "freight_region_var"):
            self.freight_region_var.set("")
        if hasattr(self, "freight_cargo_value_var"):
            self.freight_cargo_value_var.set("")
        self._freight_source_var.set("手动输入")
        self._freight_quote_no = ""
        self._freight_customer = ""
        self._freight_customer_id = ""
        self._freight_current_inquiry_id = None
        if hasattr(self, "_freight_status_var"):
            self._freight_status_var.set("")
        # 复位各联动控件状态（默认国外交货）
        if hasattr(self, "freight_delivery_var"):
            self._on_freight_delivery_changed()
        self._refresh_freight_estimate()

    # ==================================================================
    # 主页交互联动（交货性质 / 运输方式 ↔ 贸易方式 / 目的地 → 区域 / 货值启用）
    # ==================================================================
    def _on_freight_delivery_changed(self):
        """交货性质切换：国内交货禁用运输/贸易/额外增项，目的区域限长三角/珠三角；
        国外交货则启用并恢复 10 区映射。"""
        is_domestic = (getattr(self, "freight_delivery_var", None) is not None
                       and self.freight_delivery_var.get() == FREIGHT_DELIVERY_DOMESTIC)
        if is_domestic:
            # 运输方式、贸易方式、额外增项全部清空并禁用
            for name, var in getattr(self, "freight_ship_vars", {}).items():
                var.set(False)
                self.freight_ship_checks[name].configure(state="disabled")
            for name, var in getattr(self, "freight_trade_vars", {}).items():
                var.set(False)
                self.freight_trade_checks[name].configure(state="disabled")
            for name, var in getattr(self, "freight_extra_vars", {}).items():
                var.set(False)
                self.freight_extra_checks[name].configure(state="disabled")
            # 国内交货：目的地下拉也限「长三角/珠三角」（不再是国家），与目的区域一致联动
            if hasattr(self, "freight_dest_cb"):
                cur_dest = self.freight_dest_var.get()
                self.freight_dest_cb.configure(values=FREIGHT_DOMESTIC_REGIONS, state="readonly")
                if cur_dest not in FREIGHT_DOMESTIC_REGIONS:
                    self.freight_dest_var.set("")
            if hasattr(self, "freight_region_cb"):
                cur = self.freight_region_var.get()
                self.freight_region_cb.configure(values=FREIGHT_DOMESTIC_REGIONS, state="readonly")
                if cur not in FREIGHT_DOMESTIC_REGIONS:
                    self.freight_region_var.set("")
            # 货值禁用：填灰色占位提示，禁用态由主题渲染为暗灰字
            if hasattr(self, "freight_cargo_ent"):
                self.freight_cargo_ent.configure(state="normal")
                self.freight_cargo_value_var.set(FREIGHT_CARGO_DISABLED_HINT)
                self.freight_cargo_ent.configure(state="disabled")
        else:
            # 启用运输方式（陆运仍灰）
            for name in getattr(self, "freight_ship_checks", {}):
                state = "disabled" if name in FREIGHT_SHIP_DISABLED else "normal"
                self.freight_ship_checks[name].configure(state=state)
            # 启用额外增项中的正本提单，保费按贸易方式再判
            for name, chk in getattr(self, "freight_extra_checks", {}).items():
                chk.configure(state="normal")
            # 目的地恢复可输入国家名；目的区域恢复 10 区
            if hasattr(self, "freight_dest_cb"):
                cur_dest = self.freight_dest_var.get()
                self.freight_dest_cb.configure(
                    values=getattr(self, "_freight_dest_country_values", []), state="normal")
                # 从国内区域切回国外时，残留的「长三角/珠三角」清掉
                if cur_dest in FREIGHT_DOMESTIC_REGIONS:
                    self.freight_dest_var.set("")
            if hasattr(self, "freight_region_cb"):
                cur = self.freight_region_var.get()
                self.freight_region_cb.configure(values=FREIGHT_REGIONS, state="readonly")
                if cur not in FREIGHT_REGIONS:
                    self.freight_region_var.set("")
            # 贸易方式可选集随运输方式刷新
            self._on_freight_ship_changed()
        self._refresh_freight_all()

    def _on_freight_ship_changed(self):
        """运输方式勾选变化：按所选运输方式取并集计算允许的贸易方式，
        禁用不允许的，自动勾上锁定项且锁死不可取消。"""
        if getattr(self, "freight_delivery_var", None) is not None \
                and self.freight_delivery_var.get() == FREIGHT_DELIVERY_DOMESTIC:
            return
        selected_ships = [n for n, v in getattr(self, "freight_ship_vars", {}).items() if v.get()]
        allowed = set()
        locked = set()
        for s in selected_ships:
            allowed.update(FREIGHT_SHIP_TRADE_ALLOWED.get(s, []))
            locked.update(FREIGHT_SHIP_TRADE_LOCKED.get(s, []))
        for name, chk in getattr(self, "freight_trade_checks", {}).items():
            var = self.freight_trade_vars[name]
            if name in locked:
                # 锁定项：强制勾上，禁用（不可取消）
                var.set(True)
                chk.configure(state="disabled")
            elif name in allowed:
                chk.configure(state="normal")
            else:
                # 不允许：取消勾选并禁用
                var.set(False)
                chk.configure(state="disabled")
        self._on_freight_trade_changed()

    def _on_freight_trade_changed(self):
        """贸易方式勾选变化：仅 DDP/CIF 被选中时启用「保费」额外增项 + 货值输入，
        否则禁用并清空。"""
        selected_trades = [n for n, v in getattr(self, "freight_trade_vars", {}).items() if v.get()]
        insurance_eligible = any(t in FREIGHT_INSURANCE_TRADE_METHODS for t in selected_trades)
        # 找到「保费」额外增项的 key（包含「保费」字样）
        for name, chk in getattr(self, "freight_extra_checks", {}).items():
            if "保费" in name:
                if insurance_eligible:
                    chk.configure(state="normal")
                else:
                    self.freight_extra_vars[name].set(False)
                    chk.configure(state="disabled")
        # 货值输入：仅 DDP/CIF 可填
        if hasattr(self, "freight_cargo_ent"):
            if insurance_eligible:
                self.freight_cargo_ent.configure(state="normal")
                # 从禁用态切回可填：清掉占位提示，留空给用户输入
                if self.freight_cargo_value_var.get() == FREIGHT_CARGO_DISABLED_HINT:
                    self.freight_cargo_value_var.set("")
            else:
                self.freight_cargo_ent.configure(state="normal")
                self.freight_cargo_value_var.set(FREIGHT_CARGO_DISABLED_HINT)
                self.freight_cargo_ent.configure(state="disabled")
        self._refresh_freight_all()

    def _on_freight_dest_changed(self):
        """目的地变化：
        - 国内交货：目的地只有长三角/珠三角，直接同步给目的区域（两者一致）。
        - 国外交货：按 FREIGHT_COUNTRY_REGION 自动匹配目的区域（只读填入）；
          匹配不到则保留人工已选区域（不强行清空）。"""
        if getattr(self, "freight_delivery_var", None) is not None \
                and self.freight_delivery_var.get() == FREIGHT_DELIVERY_DOMESTIC:
            dest = (self.freight_dest_var.get() or "").strip()
            if dest in FREIGHT_DOMESTIC_REGIONS:
                self.freight_region_var.set(dest)
                self._refresh_freight_all()
            return
        raw = (self.freight_dest_var.get() or "").strip()
        if not raw:
            return
        region = FREIGHT_COUNTRY_REGION.get(raw.upper()) or FREIGHT_COUNTRY_REGION.get(raw)
        if region and region in FREIGHT_REGIONS:
            self.freight_region_var.set(region)
            self._refresh_freight_all()

    # ==================================================================
    # 批量识别（与原计算器一致）
    # ==================================================================
    def _parse_calc_bulk_lines(self, raw_text):
        parsed_items = []
        invalid_lines = []
        for line in (raw_text or "").splitlines():
            text = line.strip()
            if not text:
                continue
            match = re.match(r"^\s*(.+?)(?:[\s,，]+)(\d+(?:\.\d+)?)\s*(?:pcs?|pc|qty|台|个|支)?\s*$", text, re.IGNORECASE)
            if not match:
                if len(text) > 2:
                    parsed_items.append((text, "1"))
                else:
                    invalid_lines.append(text)
                continue
            parsed_items.append((match.group(1).strip(), match.group(2).strip()))
        return parsed_items, invalid_lines

    def _import_calc_bulk_text(self):
        raw_text = self.calc_bulk_text.get("1.0", tk.END).strip()
        if not raw_text:
            messagebox.showwarning("提示", "请先输入要识别的产品文本。")
            return
        parsed_items, invalid_lines = self._parse_calc_bulk_lines(raw_text)
        if not parsed_items:
            messagebox.showwarning("提示", "未识别到有效内容，请按“型号 数量pcs”的格式输入。")
            return

        self._reset_calc_rows()
        while len(self.calc_rows) < len(parsed_items):
            self._add_calc_row()

        missing_models = []
        for row_data, (model_name, qty_text) in zip(self.calc_rows, parsed_items):
            row_data["model_cb"].delete(0, tk.END)
            row_data["model_cb"].insert(0, model_name)
            row_data["qty_ent"].delete(0, tk.END)
            row_data["qty_ent"].insert(0, qty_text)
            self._on_calc_model_selected(row_data["model_cb"], row_data)
            if not row_data.get("packing"):
                missing_models.append(model_name)

        self._calculate_all_totals()
        self._freight_source_var.set("批量识别")

        messages = [f"已识别 {len(parsed_items)} 条产品。"]
        if invalid_lines:
            preview = "；".join(invalid_lines[:5])
            suffix = "..." if len(invalid_lines) > 5 else ""
            messages.append(f"以下内容未识别：{preview}{suffix}")
        if missing_models:
            preview = "；".join(missing_models[:5])
            suffix = "..." if len(missing_models) > 5 else ""
            messages.append(f"以下型号未匹配到 packing：{preview}{suffix}")
        messagebox.showinfo("识别完成", "\n".join(messages))

    def _update_calc_suggestions(self, event=None):
        if event and event.keysym in ("Return", "Escape", "Up", "Down"):
            return
        combobox = event.widget
        query = combobox.get().strip()
        if not query:
            self._hide_suggestion_popup(combobox)
            return
        product_names = [
            product.get("name", "")
            for product in self.ctx.products_data.get("products", [])
            if product.get("name")
        ]
        suggestions = self.ctx.model_searcher.suggest_models(query, source_models=product_names)
        suggestions = [s for s in suggestions if s.strip()]
        if suggestions:
            row_data = next((r for r in self.calc_rows if r["model_cb"] == combobox), None)
            if row_data:
                self._show_suggestion_popup(combobox, suggestions, lambda val: self._on_calc_model_selected(combobox, row_data))
        else:
            self._hide_suggestion_popup(combobox)

    def _on_calc_model_selected(self, combobox, row_data):
        model_name = combobox.get().strip()
        if not model_name:
            row_data["packing"] = None
            self._calculate_all_totals()
            return
        packing_info_dict = self.ctx.model_searcher.find_product_packing(model_name, self.ctx.products_data)
        row_data["packing"] = packing_info_dict if packing_info_dict else None
        if hasattr(self, "_hide_suggestion_popup"):
            self._hide_suggestion_popup(combobox)
        self._calculate_all_totals()

    def _calculate_all_totals(self, event=None):
        total_qty = 0
        total_cartons = 0.0
        total_gw = 0.0
        total_volume = 0.0

        for row in self.calc_rows:
            try:
                qty_str = row["qty_ent"].get().strip()
                qty = int(qty_str) if qty_str else 0
            except ValueError:
                qty = 0

            packing_raw = row.get("packing")
            packing = parse_packing_components(packing_raw) if isinstance(packing_raw, str) else packing_raw

            if packing and qty > 0:
                pcs_per_ctn = packing.get("pcs_per_carton", 1)
                ctn_kg = packing.get("ctn_kg", 0)
                ctn_cuft = packing.get("cuft", 0)
                row_cartons = math.ceil(qty / pcs_per_ctn) if pcs_per_ctn > 0 else 0
                row_gw = calculate_gross_weight_with_buffer(ctn_kg, pcs_per_ctn, qty)
                row_vol = (ctn_cuft / pcs_per_ctn) * qty * CUFT_TO_CBM if pcs_per_ctn > 0 else 0
                row["ctn_lbl"].config(text=str(row_cartons))
                row["gw_lbl"].config(text=f"{row_gw:.2f}")
                row["vol_lbl"].config(text=f"{row_vol:.3f}")
                total_qty += qty
                total_cartons += (qty / pcs_per_ctn) if pcs_per_ctn > 0 else 0
                total_gw += row_gw
                total_volume += round_up_cbm(row_vol)
            else:
                row["ctn_lbl"].config(text="0")
                row["gw_lbl"].config(text="0.00")
                row["vol_lbl"].config(text="0.000")
                total_qty += qty

        self._calc_total_gw = total_gw
        self._calc_total_volume = total_volume
        self.total_qty_var.set(f"{total_qty} PCS")
        self.total_cartons_var.set(f"{math.ceil(total_cartons)} CTNS")
        self.total_gw_var.set(f"{total_gw:.2f} KGS")
        self.total_volume_var.set(f"{total_volume:.3f} CBM")
        self._refresh_freight_estimate()

    # ==================================================================
    # 从报价单导入
    # ==================================================================
    def _freight_import_from_quotation(self):
        messagebox.showinfo("不可用", "交付版不保存本地报价历史。")
        return
        perm = self.ctx.perm
        quotations = doc_store.visible_quotations(
            getattr(perm, "username", "") or "",
            perm.can_view_all_business_documents(),
        )
        if not quotations:
            messagebox.showinfo("提示", "暂无报价单记录。请先在「报价单」Tab 生成报价单。")
            return

        self._show_quotation_import_dialog(quotations)

    def _show_quotation_import_dialog(self, quotations):

        sorted_quotes = sorted(quotations, key=lambda q: q.get("quote_no", ""), reverse=True)

        dialog = Toplevel(self.root)
        dialog.title("选择报价单")
        dialog.transient(self.root)
        dialog.grab_set()

        ttk.Label(dialog, text="选择要导入的报价单（双击或选中后点「确认」）：", padding=8).pack(anchor="w")
        tree_frame = ttk.Frame(dialog, padding=(8, 0))
        tree_frame.pack(fill="both", expand=True)
        columns = ("quote_no", "date", "client", "items", "country")
        tree = ttk.Treeview(tree_frame, columns=columns, show="headings", height=12)
        for col, txt, w, anc in (
            ("quote_no", "报价单号", 170, "w"),
            ("date", "日期", 90, "center"),
            ("client", "客户", 210, "w"),
            ("items", "型号数", 70, "center"),
            ("country", "国家", 140, "w"),
        ):
            tree.heading(col, text=txt)
            tree.column(col, width=w, anchor=anc)
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        for q in sorted_quotes:
            client = q.get("client") or {}
            client_display = client.get("company_name", "") if isinstance(client, dict) else str(client)
            country = client.get("address_country", "") if isinstance(client, dict) else ""
            tree.insert("", "end", values=(
                q.get("quote_no", ""),
                q.get("quote_date", ""),
                client_display,
                len(q.get("products", [])),
                country,
            ))

        btn_bar = ttk.Frame(dialog, padding=8)
        btn_bar.pack(fill="x")

        def do_import():
            sel = tree.selection()
            if not sel:
                messagebox.showwarning("提示", "请先选择一条报价单", parent=dialog)
                return
            quote_no = tree.item(sel[0])["values"][0]
            quote = next((q for q in sorted_quotes if str(q.get("quote_no")) == str(quote_no)), None)
            if not quote:
                messagebox.showerror("错误", "未找到对应报价单数据", parent=dialog)
                return
            dialog.destroy()
            self._apply_quotation_to_freight(quote)

        ttk.Button(btn_bar, text="确认导入", command=do_import).pack(side="right", padx=(4, 0))
        ttk.Button(btn_bar, text="取消", command=dialog.destroy).pack(side="right")
        tree.bind("<Double-1>", lambda e: do_import())
        fit_toplevel_to_screen(dialog, width=760, min_height=420)

    def _apply_quotation_to_freight(self, quote):
        """把报价单的货物明细、客户、国家和详细地址回填到运费计算器。"""
        products = quote.get("products", []) or []
        self._reset_calc_rows()
        while len(self.calc_rows) < max(1, len(products)):
            self._add_calc_row()

        for row_data, p in zip(self.calc_rows, products):
            model = p.get("model", "")
            qty = p.get("qty", 0)
            row_data["model_cb"].delete(0, tk.END)
            row_data["model_cb"].insert(0, model)
            row_data["qty_ent"].delete(0, tk.END)
            row_data["qty_ent"].insert(0, str(qty))
            # 优先用报价单里已存的 packing；否则按型号查
            packing = p.get("packing")
            if packing:
                row_data["packing"] = packing
            else:
                self._on_calc_model_selected(row_data["model_cb"], row_data)

        self._calculate_all_totals()

        client = quote.get("client") or {}
        customer = client.get("company_name", "") if isinstance(client, dict) else str(client)
        country = client.get("address_country", "") if isinstance(client, dict) else ""
        address = ""
        if isinstance(client, dict):
            address = ", ".join(
                str(client.get(key) or "").strip()
                for key in ("address_detail", "address_province_city", "address_country")
                if str(client.get(key) or "").strip()
            )
        self.freight_dest_var.set(country)
        if country:
            self._on_freight_dest_changed()
        else:
            self.freight_region_var.set("")
        self.freight_dest_address_var.set(address)
        quote_no = quote.get("quote_no", "")
        self._freight_source_var.set(f"报价单 {quote_no}" + (f" / {customer}" if customer else ""))
        self._freight_quote_no = quote_no
        self._freight_customer = customer
        self._freight_customer_id = client.get("customer_id", "") if isinstance(client, dict) else ""
        messagebox.showinfo("导入完成", f"已从报价单 {quote_no} 导入 {len(products)} 条货物。")

    # ==================================================================
    # 询价 / 报价对比
    # ==================================================================
    def _freight_collect_items(self):
        items = []
        for row in self.calc_rows:
            model = row["model_cb"].get().strip()
            if not model:
                continue
            try:
                qty = int((row["qty_ent"].get() or "0").strip() or 0)
            except ValueError:
                qty = 0
            gw = row["gw_lbl"].cget("text")
            vol = row["vol_lbl"].cget("text")
            items.append({"model": model, "qty": qty, "gw": gw, "volume": vol})
        return items

    def _freight_submit_inquiry(self):
        if not self.ctx.perm.can('freight.inquiry'):
            messagebox.showerror('权限不足', '所属部门未开放运费询价。')
            return
        if self._freight_inquiry_submitting:
            return
        self._calculate_all_totals()
        items = self._freight_collect_items()
        if not items:
            messagebox.showwarning("提示", "请先添加/识别货物（至少一条带型号的明细）。")
            return

        # 点3a（Leo 2026-06 拍板）：估算页两组复选框仅供发起方本地试算，
        # 提交询价不再写入 record、也不强制必勾——运输/贸易方式由物流回填时自选。
        extra_items = [k for k, v in getattr(self, "freight_extra_vars", {}).items() if v.get()]
        delivery = (getattr(self, "freight_delivery_var", None) and self.freight_delivery_var.get()) \
            or FREIGHT_DELIVERY_OVERSEAS

        destination = (self.freight_dest_var.get() or "").strip()
        destination_address = (self.freight_dest_address_var.get() or "").strip()
        region = (self.freight_region_var.get() or "").strip()
        if not destination:
            messagebox.showwarning("提示", "请填写客户目的国。")
            return
        if not destination_address:
            messagebox.showwarning("提示", "请填写目的地详细地址。")
            return
        if not region:
            messagebox.showwarning("提示", "请选择目的区域。")
            return

        # 货值（仅 DDP/CIF 启用，可选填）；禁用态占位提示不算真实货值
        cargo_value = (getattr(self, "freight_cargo_value_var", None)
                       and self.freight_cargo_value_var.get().strip()) or ""
        if cargo_value == FREIGHT_CARGO_DISABLED_HINT:
            cargo_value = ""

        user = self.ctx.current_user or {}
        record = {
            "created_by": user.get("username", ""),
            "created_by_name": user.get("display_name") or user.get("username", ""),
            "source": "quotation" if getattr(self, "_freight_quote_no", "") else "manual",
            "quote_no": getattr(self, "_freight_quote_no", "") or "",
            "customer_id": getattr(self, "_freight_customer_id", "") or "",
            "customer": getattr(self, "_freight_customer", "") or "",
            "origin": FREIGHT_ORIGIN,
            "destination": destination,
            "destination_address": destination_address,
            "region": region,
            "delivery": delivery,
            "extra_items": extra_items,
            "cargo_value": cargo_value,
            "total_weight": round(self._calc_total_gw, 2),
            "total_volume": round(self._calc_total_volume, 3),
            "items": items,
            "remark": "",
        }
        self._start_freight_inquiry_submit(record)

    def _start_freight_inquiry_submit(self, record):
        """Persist an inquiry to the local/shared JSON store off the Tk thread."""
        result_queue = queue.Queue(maxsize=1)
        self._freight_inquiry_result_queue = result_queue
        self._freight_inquiry_submitting = True
        button = getattr(self, "_freight_inquiry_btn", None)
        if button is not None:
            button.configure(state="disabled")
        self._freight_status_var.set("正在提交运费询价...")

        def worker():
            try:
                saved = freight_store.add_inquiry(record)
            except Exception as exc:
                result_queue.put((False, None, exc))
                return
            result_queue.put((True, saved, None))

        self._freight_inquiry_thread = threading.Thread(
            target=worker,
            name="freight-inquiry-submit",
            daemon=True,
        )
        self._freight_inquiry_thread.start()
        self._schedule_freight_inquiry_poll(result_queue)

    def _schedule_freight_inquiry_poll(self, result_queue):
        if result_queue is not self._freight_inquiry_result_queue:
            return
        try:
            self._freight_inquiry_poll_id = self.root.after(
                50,
                lambda: self._poll_freight_inquiry_submit(result_queue),
            )
        except (AttributeError, RuntimeError, tk.TclError):
            self._freight_inquiry_poll_id = None

    def _poll_freight_inquiry_submit(self, result_queue):
        if result_queue is not self._freight_inquiry_result_queue:
            return
        self._freight_inquiry_poll_id = None
        try:
            ok, saved, error = result_queue.get_nowait()
        except queue.Empty:
            self._schedule_freight_inquiry_poll(result_queue)
            return

        self._freight_inquiry_result_queue = None
        self._freight_inquiry_submitting = False
        button = getattr(self, "_freight_inquiry_btn", None)
        if button is not None:
            button.configure(state="normal")
        if not ok:
            log.warning(
                "运费询价保存失败: error_type=%s",
                type(error).__name__ if error is not None else "unknown",
            )
            self._freight_status_var.set("询价提交失败：本地数据不可写")
            messagebox.showerror(
                "询价提交失败",
                "无法保存运费询价。请确认数据目录可用，并联系管理员检查写入权限。",
            )
            return

        self._freight_current_inquiry_id = saved.get("id")
        self._freight_status_var.set(f"已生成运费报价单：{saved.get('id')}（待物流回填）")
        messagebox.showinfo(
            "询价已提交",
            f"运费报价单 {saved.get('id')} 已生成并保存。\n物流人员可在「运费报价单」Tab 看到并回填价格。",
        )

    def _refresh_current_inquiry_quotes(self):
        """重新从存储加载当前询价单，刷新状态文案（看物流是否已回填）。"""
        if self._freight_current_inquiry_id:
            rec = next((r for r in freight_store.load_inquiries()
                        if r.get("id") == self._freight_current_inquiry_id), None)
            if rec and rec.get("status") == freight_store.STATUS_QUOTED:
                self._freight_status_var.set(f"{rec.get('id')}：物流已回填报价")
            elif rec:
                self._freight_status_var.set(f"{rec.get('id')}：待物流回填")

    def _refresh_freight_all(self):
        """区域/货物变化时刷新本地估算（点3c 已去掉运费对比卡片）。"""
        self._refresh_freight_estimate()

    def _start_freight_rates_load(self):
        """首次需要国际费率时在后台读取本地配置，绝不阻塞 Tk 主线程。"""
        if self._freight_rates_loading or self._freight_rates_loaded:
            return

        self._freight_rates_loading = True
        result_queue = self._freight_rates_result_queue

        def _worker():
            try:
                result = (load_rates(), None)
            except Exception as exc:
                result = (None, exc)
            try:
                result_queue.put_nowait(result)
            except queue.Full:
                pass

        self._freight_rates_thread = threading.Thread(
            target=_worker,
            name="freight-rates-loader",
            daemon=True,
        )
        self._freight_rates_thread.start()
        self._schedule_freight_rates_poll()

    def _schedule_freight_rates_poll(self):
        try:
            self._freight_rates_poll_id = self.root.after(
                100, self._poll_freight_rates_load
            )
        except (AttributeError, RuntimeError, tk.TclError):
            self._freight_rates_poll_id = None

    def _poll_freight_rates_load(self):
        self._freight_rates_poll_id = None
        try:
            rates, error = self._freight_rates_result_queue.get_nowait()
        except queue.Empty:
            if self._freight_rates_loading:
                self._schedule_freight_rates_poll()
            return

        self._freight_rates_loading = False
        self._freight_rates_loaded = True
        if rates is not None:
            self._freight_rates_snapshot = rates

        frame = getattr(self, "freight_estimate_frame", None)
        try:
            frame_exists = frame is not None and frame.winfo_exists()
        except (AttributeError, RuntimeError, tk.TclError):
            frame_exists = False
        if frame_exists:
            self._refresh_freight_estimate()

    # ==================================================================
    # 本地估算（按运输方式）
    # ==================================================================
    @staticmethod
    def _express_cost(rates, region, gw):
        """快递运费（不含报关附加）。返回 (price, detail) 或 (None, reason)。"""
        if gw <= 0:
            return None, "无货物"
        ex = rates.get("express", {})
        first = ex.get("first_0_5kg", {}).get(region)
        add = ex.get("additional_per_0_5kg", {}).get(region)
        cont_max = ex.get("continuation_max_kg", 21)
        if gw <= cont_max:
            if first is None or add is None:
                return None, "该区域无快递费率"
            steps = max(0, math.ceil((gw - 0.5) / 0.5))
            price = first + steps * add
            return price, f"首重¥{first:.0f} + 续重{steps}×¥{add:.0f}（{gw:.2f}kg）"
        # 高重量段：元/公斤
        if gw <= 50:
            key, label = "21_50kg_per_kg", "21-50kg"
        elif gw <= 100:
            key, label = "50_100kg_per_kg", "50-100kg"
        else:
            key, label = "100kg_plus_per_kg", "100kg+"
        per = ex.get(key, {}).get(region)
        if per is None:
            return None, "该区域无快递费率"
        return per * gw, f"{label} ¥{per:.0f}/kg × {gw:.2f}kg"

    @staticmethod
    def _air_ddp_cost(rates, region, gw):
        """空派 DDP 运费（不含报关附加）。返回 (price, detail) 或 (None, reason)。"""
        if gw <= 0:
            return None, "无货物"
        air = rates.get("air_ddp", {})
        if gw <= 5:
            key, label = "1_5kg", "1-5kg"
        elif gw <= 21:
            key, label = "5_21kg", "5-21kg"
        elif gw <= 70:
            key, label = "21_70kg", "21-70kg"
        elif gw <= 120:
            key, label = "70_120kg", "70-120kg"
        elif gw <= 200:
            key, label = "120_200kg", "120-200kg"
        else:
            key, label = "200kg_plus", "200kg+"
        per = air.get(key, {}).get(region)
        if per is None:
            return None, "该区域不可达"
        return per * gw, f"{label} ¥{per:.0f}/kg × {gw:.2f}kg"

    def _refresh_freight_estimate(self):
        frame = getattr(self, "freight_estimate_frame", None)
        if frame is None:
            return
        for child in frame.winfo_children():
            child.destroy()

        region = (self.freight_region_var.get() or "").strip() if hasattr(self, "freight_region_var") else ""
        total_gw = getattr(self, "_calc_total_gw", 0.0)

        # 国内交货：运输/贸易方式全禁用，直接按长三角/珠三角费率估算国内陆运费
        is_domestic = (getattr(self, "freight_delivery_var", None) is not None
                       and self.freight_delivery_var.get() == FREIGHT_DELIVERY_DOMESTIC)
        if is_domestic:
            cols = ttk.Frame(frame)
            cols.pack(fill="x")
            cols.grid_columnconfigure(0, weight=1)
            card = ttk.LabelFrame(cols, text="国内交货（陆运）", padding="10")
            card.grid(row=0, column=0, padx=6, pady=4, sticky="nsew")
            if region in FREIGHT_DOMESTIC_RATES and total_gw > 0:
                rate = FREIGHT_DOMESTIC_RATES[region]
                price = rate * total_gw
                ttk.Label(card, text=f"人民币 ¥{price:.2f}",
                          font=("TkDefaultFont", 13, "bold"), foreground="#c0392b").pack(anchor="w")
                ttk.Separator(card, orient="horizontal").pack(fill="x", pady=3)
                ttk.Label(card, text=f"• 国内陆运：{region}¥{rate:.0f}/kg × {total_gw:.2f}kg = ¥{price:.2f}",
                          foreground="gray").pack(anchor="w")
            else:
                ttk.Label(card, text="—", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
                ttk.Label(card, text="请选长三角/珠三角并填货物",
                          foreground="gray").pack(anchor="w")
            return

        ship_methods = [k for k, v in getattr(self, "freight_ship_vars", {}).items() if v.get()]
        if not ship_methods:
            ttk.Label(frame, text="请勾选运输方式后查看本地估算。", foreground="gray").pack(anchor="w")
            return

        if not region:
            ttk.Label(frame, text="请先选择目的区域。", foreground="gray").pack(anchor="w")
            return
        if region in FREIGHT_DOMESTIC_REGIONS:
            ttk.Label(frame, text="国内区域（长三角/珠三角）请切到「国内交货」查看陆运估算；"
                              "快递/空派/海运估算仅适用于国际区域。",
                      foreground="gray").pack(anchor="w")
            return

        # 当前刷新只使用内存快照，并在
        # 首次需要国际费率时异步加载；加载完成后会自动重绘最新费率。
        self._start_freight_rates_load()
        rates = self._freight_rates_snapshot
        if self._freight_rates_loading:
            ttk.Label(
                frame,
                text="本地费率正在后台加载，当前暂用内置费率。",
                foreground="#8a6d3b",
            ).pack(anchor="w", pady=(0, 4))

        total_vol = getattr(self, "_calc_total_volume", 0.0)
        surch = rates.get("surcharges", {})

        # 只展示「快递 / 空运 / 海运」三种已勾选的方式（陆运不在费率表内）
        show = [m for m in ("快递", "空运", "海运") if m in ship_methods]
        if not show:
            ttk.Label(frame, text="本地估算支持 快递 / 空运（空派DDP）/ 海运。"
                              "陆运暂无费率表，请走询价。", foreground="gray").pack(anchor="w")
            return

        cols = ttk.Frame(frame)
        cols.pack(fill="x")
        for i, method in enumerate(show):
            cols.grid_columnconfigure(i, weight=1)
            card = ttk.LabelFrame(cols, text=method, padding="10")
            card.grid(row=0, column=i, padx=6, pady=4, sticky="nsew")

            if method == "快递":
                self._render_express_card(card, rates, region, total_gw, surch)
            elif method == "空运":
                self._render_air_card(card, rates, region, total_gw, surch)
            else:
                self._render_sea_card(card, rates, region, total_gw, total_vol)

        ttk.Label(frame, text="注：快递/空派按实际毛重估算，泡货请自行核对体积重；"
                          "海运美元主运费与人民币杂费分列、报关费显区间，均为参考价。",
                  foreground="gray").pack(anchor="w", pady=(6, 0))

    def _render_express_card(self, card, rates, region, gw, surch):
        price, detail = self._express_cost(rates, region, gw)
        add = surch.get("express_customs_add", 150)  # 2026-06 Leo 拍板：50→150
        if price is None:
            ttk.Label(card, text="—", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
            ttk.Label(card, text=detail, foreground="gray").pack(anchor="w")
            return
        total = price + add
        ttk.Label(card, text=f"¥ {total:.2f}",
                  font=("TkDefaultFont", 14, "bold"), foreground="#c0392b").pack(anchor="w")
        rate = get_exchange_rate(rates)
        ttk.Label(card, text=f"美元参考 $ {total / rate:.2f}（¥÷{rate:g}，仅供参考）",
                  foreground="#2980b9").pack(anchor="w")
        ttk.Label(card, text=f"运费 ¥{price:.2f}（{detail}） + 报关 ¥{add:.0f}",
                  foreground="gray").pack(anchor="w")

    def _render_air_card(self, card, rates, region, gw, surch):
        price, detail = self._air_ddp_cost(rates, region, gw)
        add = surch.get("air_ddp_customs_add", 350)
        if price is None:
            ttk.Label(card, text="—", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
            ttk.Label(card, text=f"空派DDP：{detail}", foreground="gray").pack(anchor="w")
            return
        total = price + add
        ttk.Label(card, text=f"¥ {total:.2f}",
                  font=("TkDefaultFont", 14, "bold"), foreground="#c0392b").pack(anchor="w")
        rate = get_exchange_rate(rates)
        ttk.Label(card, text=f"美元参考 $ {total / rate:.2f}（¥÷{rate:g}，仅供参考）",
                  foreground="#2980b9").pack(anchor="w")
        ttk.Label(card, text=f"空派DDP 运费 ¥{price:.2f}（{detail}） + 报关 ¥{add:.0f}",
                  foreground="gray").pack(anchor="w")

    def _render_sea_card(self, card, rates, region, gw, vol):
        """海运估算：按勾选的贸易条款（FOB/DDP/DAP）分别组合算总价。

        组件（Leo 2026-06 拍板口径）：
          国内陆运费 = 长三角¥2/kg × 毛重（出发地杭州属长三角，固定取长三角费率）
          进仓费     = ¥300起 + ¥100/方 × 计费方数
          报关费     = ¥350~500（区间，总价随之呈区间）
          资料费     = ¥100
          海运运输费 = 主运费$/方 × 计费方数（不足1方按1方）
          DDP税费    = 近程¥7 / 远程¥10 /kg × 毛重
          DDP派送费  = 近程¥2 / 远程¥4 /kg × 毛重
          海运保险   = 货值 × 1.5%（仅 DDP 勾了「保费」额外增项时计入）
        组合：
          FOB = 国内陆运 + 进仓 + 报关 + 资料
          DDP = FOB + DDP税费 + 海运运输费 + DDP派送费（+保费 if 勾）
          DAP = FOB + 海运运输费 + DDP税费
        正本提单（¥500/票）不在公式内，勾了就额外加在总价之外。
        美元主运费/保险绝不折算合并进人民币，分币种列示。
        """
        sea = rates.get("sea", {})
        if gw <= 0 and vol <= 0:
            ttk.Label(card, text="—", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
            ttk.Label(card, text="请先填货物", foreground="gray").pack(anchor="w")
            return

        # 勾选的、属于海运允许集（FOB/DDP/DAP）的贸易条款
        trade_sel = [k for k, v in getattr(self, "freight_trade_vars", {}).items() if v.get()]
        sea_trades = [t for t in FREIGHT_SHIP_TRADE_ALLOWED.get("海运", []) if t in trade_sel]
        if not sea_trades:
            ttk.Label(card, text="请勾选 FOB / DDP / DAP 贸易方式", foreground="gray").pack(anchor="w")
            return

        # ---- 公用组件 ----
        min_cbm = sea.get("min_cbm", 1)
        billable_cbm = max(min_cbm, math.ceil(vol)) if vol > 0 else min_cbm
        main_per = sea.get("main_freight_usd_per_cbm", {}).get(region)
        main_usd = main_per * billable_cbm if main_per is not None else None

        # 国内陆运：出发地杭州=长三角，固定取长三角费率
        d_rate = FREIGHT_DOMESTIC_RATES.get("长三角", 2.0)
        inland = d_rate * gw

        wh_base = sea.get("warehouse_fee_base", 300)
        wh_per = sea.get("warehouse_fee_per_cbm", 100)
        wh = wh_base + wh_per * billable_cbm

        c_min = sea.get("customs_fee_min", 350)
        c_max = sea.get("customs_fee_max", 500)
        doc = sea.get("doc_fee", 100)

        fob_min = inland + wh + c_min + doc
        fob_max = inland + wh + c_max + doc

        near = region in sea.get("near_regions", [])
        tax_per = sea.get("ddp_tax_per_kg_near" if near else "ddp_tax_per_kg_far", 7 if near else 10)
        dlv_per = sea.get("ddp_delivery_per_kg_near" if near else "ddp_delivery_per_kg_far", 2 if near else 4)
        tax = tax_per * gw
        dlv = dlv_per * gw

        # 正本提单：额外增项勾选时，在总价之外另加（不进各公式）
        bl_fee = sea.get("original_bl_fee", 500)
        bl_on = any(("正本提单" in n) and v.get()
                    for n, v in getattr(self, "freight_extra_vars", {}).items())

        # 海运保险（仅 DDP 勾了保费时计入，货值 × 1.5%，美元）
        ins_rate = sea.get("insurance_rate", 0.015)
        ins_on = any(("保费" in n) and v.get()
                     for n, v in getattr(self, "freight_extra_vars", {}).items())
        cargo_val = 0.0
        try:
            _cv_raw = (self.freight_cargo_value_var.get() or "").strip() \
                if hasattr(self, "freight_cargo_value_var") else ""
            if _cv_raw and _cv_raw != FREIGHT_CARGO_DISABLED_HINT:
                cargo_val = float(_cv_raw)
        except (ValueError, AttributeError):
            cargo_val = 0.0
        ins_usd = cargo_val * ins_rate if cargo_val > 0 else 0.0

        def _cny(lo, hi):
            """人民币区间格式化：相等显单值，否则显区间。"""
            return f"¥{lo:.2f}" if abs(lo - hi) < 0.005 else f"¥{lo:.2f} ~ ¥{hi:.2f}"

        # ---- 逐贸易条款出子块 ----
        for tm in sea_trades:
            sub = ttk.LabelFrame(card, text=tm, padding="8")
            sub.pack(fill="x", pady=(0, 6))

            # 人民币合计（区间）+ 美元部分分列
            cny_lo, cny_hi = fob_min, fob_max
            parts = [
                f"陆运¥{inland:.0f}",
                f"进仓¥{wh:.0f}",
                f"报关¥{c_min:.0f}~{c_max:.0f}",
                f"资料¥{doc:.0f}",
            ]
            usd_parts = []
            if tm in ("DDP", "DAP"):
                cny_lo += tax
                cny_hi += tax
                parts.append(f"DDP税费¥{tax:.0f}")
            if tm == "DDP":
                cny_lo += dlv
                cny_hi += dlv
                parts.append(f"派送¥{dlv:.0f}")
            if tm in ("DDP", "DAP"):
                if main_usd is not None:
                    usd_parts.append(f"运输费${main_usd:.0f}（${main_per:.0f}/方×{billable_cbm}方）")
                else:
                    usd_parts.append("运输费—（该区域无主运费）")
            # DDP 勾了保费才加海运保险
            usd_ins = 0.0
            if tm == "DDP" and ins_on:
                if ins_usd > 0:
                    usd_ins = ins_usd
                    usd_parts.append(f"保险${ins_usd:.0f}（货值×{ins_rate * 100:.1f}%）")
                else:
                    usd_parts.append(f"保险（货值×{ins_rate * 100:.1f}%，填货值后估算）")
            # 正本提单额外加在总价之外
            if bl_on:
                cny_lo += bl_fee
                cny_hi += bl_fee
                parts.append(f"正本提单¥{bl_fee:.0f}")

            # 总价（人民币区间 + 美元单列）
            ttk.Label(sub, text=f"人民币 {_cny(cny_lo, cny_hi)}",
                      font=("TkDefaultFont", 13, "bold"), foreground="#c0392b").pack(anchor="w")
            usd_total = (main_usd or 0.0) + usd_ins
            if usd_parts:
                if main_usd is not None:
                    ttk.Label(sub, text=f"美元 $ {usd_total:.2f}",
                              font=("TkDefaultFont", 13, "bold"), foreground="#2980b9").pack(anchor="w")
                else:
                    ttk.Label(sub, text="美元 —（该区域无主运费）",
                              foreground="#2980b9").pack(anchor="w")
            # 杂费明细压成一行（人民币 / 美元各一行）
            ttk.Label(sub, text="人民币杂费：" + " + ".join(parts),
                      foreground="gray", wraplength=560, justify="left").pack(anchor="w")
            if usd_parts:
                ttk.Label(sub, text="美元：" + " + ".join(usd_parts),
                          foreground="gray", wraplength=560, justify="left").pack(anchor="w")
            ttk.Label(sub, text="（美元运费与人民币杂费分列，不折算合并）",
                      foreground="gray").pack(anchor="w")
