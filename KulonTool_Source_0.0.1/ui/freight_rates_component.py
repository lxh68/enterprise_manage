from ui.components import TableHeaderLabel
from ui.components import Canvas, Toplevel
# -*- coding: utf-8 -*-
"""运费费率维护页（工作台·费率维护）。

把外置的 freight_rates.json 用可编辑表格暴露给有权限的人（管理员或被授权的
物流），改完点保存写回 JSON（带 version/updated_at/updated_by 元数据），共享盘
上所有人下次启动生效，不用重新打包发版。

费率结构与加载/持久化见 utils/freight_rates.py（load_rates / save_rates）。
列序严格按 REGIONS（东亚/东南亚/澳洲/南亚/中东/非洲/东欧/西欧/北美/南美）。

数据保真纪律（见 skill kulontool-freight-calculator）：
- 费率格子空 = None（不可达），绝不替用户填估值。
- 这个页面只负责把 owner 手里的真实数字录进去 / 改掉，不做任何"智能"推算。
"""

import copy
import tkinter as tk
from ui import feedback as messagebox
from ui import components as ttk

from core.permissions import FREIGHT_EDIT_RATES
from utils.packing_policy import (GROSS_WEIGHT_BUFFER_KEY, gross_weight_buffer_from_rates,
                                  validate_gross_weight_buffer_rate)
from utils.freight_rates import (
    REGIONS,
    SCHEMA_VERSION,
    load_rates,
    save_rates,
    rates_mtime,
    DEFAULT_FREIGHT_RATES,
    DEFAULT_EXCHANGE_RATE,
)


# 视觉风格（与运费计算器/工作台统一的浅色卡片）
_FR_HEADER_BG = "#2f4a63"
_FR_HEADER_FG = "#f2f7fb"
_FR_ENTRY_W = 6          # 每个费率格输入框宽度（字符）
_FR_NA_TOKENS = {"", "-", "—", "—", "/", "n/a", "na", "none", "null"}


class FreightRatesComponent:
    """工作台「费率维护」独立组件（P2 深层注入试点）。

    依赖通过构造函数注入（ctx + root），不再靠继承 god-object 共享状态；
    由 InvoiceApp 组合（持有）而非继承。需 FREIGHT_EDIT_RATES 权限才出现在导航里。
    """

    def __init__(self, ctx, root):
        self.ctx = ctx
        self.root = root

    # 每段「按区域」的费率行：(section, key, 中文标签)
    _FR_EXPRESS_ROWS = [
        ("express", "first_0_5kg", "首重 0.5kg 起步(元)"),
        ("express", "additional_per_0_5kg", "续重 每0.5kg(元)"),
        ("express", "21_50kg_per_kg", "21-50kg (元/kg)"),
        ("express", "50_100kg_per_kg", "50-100kg (元/kg)"),
        ("express", "100kg_plus_per_kg", "100kg以上 (元/kg)"),
    ]
    _FR_AIR_ROWS = [
        ("air_ddp", "1_5kg", "1-5kg (元/kg)"),
        ("air_ddp", "5_21kg", "5-21kg (元/kg)"),
        ("air_ddp", "21_70kg", "21-70kg (元/kg)"),
        ("air_ddp", "70_120kg", "70-120kg (元/kg)"),
        ("air_ddp", "120_200kg", "120-200kg (元/kg)"),
        ("air_ddp", "200kg_plus", "200kg以上 (元/kg)"),
    ]
    _FR_SEA_REGION_ROWS = [
        ("sea", "main_freight_usd_per_cbm", "海运主运费 (美元/方)"),
    ]
    # 海运标量杂费常量：(key, 标签)
    _FR_SEA_SCALARS = [
        ("min_cbm", "计费最小方数 (不足按几方)"),
        ("warehouse_fee_base", "进仓费起步 (元)"),
        ("warehouse_fee_per_cbm", "进仓费 每方加 (元)"),
        ("customs_fee_min", "报关费下限 (元)"),
        ("customs_fee_max", "报关费上限 (元)"),
        ("doc_fee", "资料费 (元)"),
        ("original_bl_fee", "正本提单费 (元/票)"),
        ("insurance_rate", "海运保险费率 (小数, 0.015=1.5%)"),
        ("ddp_tax_per_kg_near", "DDP税费·近程白底 (元/kg)"),
        ("ddp_tax_per_kg_far", "DDP税费·远程灰底 (元/kg)"),
        ("ddp_delivery_per_kg_near", "DDP派送·近程白底 (元/kg)"),
        ("ddp_delivery_per_kg_far", "DDP派送·远程灰底 (元/kg)"),
    ]
    _FR_SURCHARGE_SCALARS = [
        ("express_customs_add", "快递 报关附加 (元)"),
        ("air_ddp_customs_add", "空派DDP 报关附加 (元)"),
    ]

    # ------------------------------------------------------------------
    # 页面构建
    # ------------------------------------------------------------------
    def setup(self, parent):
        # 运行期状态
        self._fr_region_vars = {}     # (section, key, region) -> StringVar
        self._fr_scalar_vars = {}     # (section, key) -> StringVar
        self._fr_continuation_var = tk.StringVar()
        self._fr_near_vars = {}       # region -> BooleanVar（海运白底/近程）
        self._fr_version_var = tk.StringVar()
        self._fr_exchange_var = tk.StringVar()  # 美元→人民币汇率
        self._fr_weight_buffer_var = tk.StringVar(value='3')
        self._fr_meta_var = tk.StringVar()
        self._fr_rates_snapshot = None  # 加载时的完整 dict（保留未编辑字段）

        outer = ttk.Frame(parent, padding="14")
        outer.pack(fill="both", expand=True)

        # 滚动画布（内容很高很宽）
        canvas = Canvas(outer, highlightthickness=0)
        vsb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        hsb = ttk.Scrollbar(outer, orient="horizontal", command=canvas.xview)
        frame = ttk.Frame(canvas)
        frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=frame, anchor="nw", tags="fr_inner")
        canvas.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        outer.grid_rowconfigure(0, weight=1)
        outer.grid_columnconfigure(0, weight=1)
        self._fr_canvas = canvas
        self._fr_body = frame

        # ---------- 标题 + 操作条 ----------
        header = ttk.Frame(frame)
        header.pack(fill="x", pady=(0, 10))
        ttk.Label(header, text="运费费率维护", font=("TkDefaultFont", 15, "bold")).pack(side="left")
        ttk.Button(header, text="重新载入", command=self._fr_reload).pack(side="right")
        ttk.Button(header, text="保存费率", command=self._fr_save,
                   style="Accent.TButton").pack(side="right", padx=(0, 8))
        ttk.Button(header, text="恢复内置默认", command=self._fr_restore_defaults).pack(side="right", padx=(0, 8))

        # ---------- 元信息条 ----------
        meta = ttk.LabelFrame(frame, text="费率版本", padding="8")
        meta.pack(fill="x", pady=(0, 10))
        ttk.Label(meta, text="版本号：").grid(row=0, column=0, sticky="w")
        ttk.Entry(meta, textvariable=self._fr_version_var, width=20).grid(row=0, column=1, sticky="w", padx=(0, 16))
        ttk.Label(meta, text="美元汇率：").grid(row=0, column=2, sticky="w")
        ttk.Entry(meta, textvariable=self._fr_exchange_var, width=8).grid(row=0, column=3, sticky="w", padx=(0, 4))
        ttk.Label(meta, text="（1 美元 = ? 人民币，仅用于双币种参考换算，不并入人民币合计）",
                  foreground="gray").grid(row=0, column=4, sticky="w", padx=(0, 16))
        ttk.Label(meta, textvariable=self._fr_meta_var, foreground="gray").grid(row=1, column=0, columnspan=5, sticky="w", pady=(6, 0))
        ttk.Label(meta, text="毛重余量（%）：").grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(meta, textvariable=self._fr_weight_buffer_var, width=8,
                  state='normal' if self.ctx.perm.is_admin else 'readonly').grid(
                      row=2, column=1, sticky="w", pady=(8, 0))
        ttk.Label(meta, text="仅管理员可修改，0–100；填 3 表示增加 3%，填 0 不加余量。",
                  foreground="gray").grid(row=2, column=2, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Label(meta, text="保存后用于本机后续自动计算；其他电脑重新登录后同步。已保存历史及手填毛重不变。",
                  foreground="gray").grid(row=3, column=0, columnspan=5, sticky="w", pady=(4, 0))

        ttk.Label(frame,
                  text="说明：留空 = 该区域不可达（None），不会替你填估值；"
                       "数字按区域列填。改完点「保存费率」保存到当前数据配置。",
                  foreground="gray", wraplength=1180, justify="left").pack(anchor="w", pady=(0, 10))

        # ---------- 一、快递 ----------
        ex_card = ttk.LabelFrame(frame, text="一、快递（首重+续重混合模型，约到 21kg；超过走高重量段元/kg）", padding="10")
        ex_card.pack(fill="x", pady=(0, 10))
        cont_row = ttk.Frame(ex_card)
        cont_row.pack(fill="x", pady=(0, 6))
        ttk.Label(cont_row, text="首重+续重模型适用上限 (kg)：").pack(side="left")
        ttk.Entry(cont_row, textvariable=self._fr_continuation_var, width=6).pack(side="left")
        ttk.Label(cont_row, text="（超过此重量改按下方 21-50/50-100/100以上 元/kg 计）",
                  foreground="gray").pack(side="left", padx=(8, 0))
        self._fr_build_region_grid(ex_card, self._FR_EXPRESS_ROWS)

        # ---------- 二、空派 DDP ----------
        air_card = ttk.LabelFrame(frame, text="二、空派 DDP（纯重量段 × 元/kg；空格=不可达）", padding="10")
        air_card.pack(fill="x", pady=(0, 10))
        self._fr_build_region_grid(air_card, self._FR_AIR_ROWS)

        # ---------- 三、海运主运费 + 杂费 ----------
        sea_card = ttk.LabelFrame(frame, text="三、海运 = 主运费(美元/方) + 杂费(人民币)", padding="10")
        sea_card.pack(fill="x", pady=(0, 10))
        self._fr_build_region_grid(sea_card, self._FR_SEA_REGION_ROWS)

        # 近程白底区域勾选
        near_row = ttk.Frame(sea_card)
        near_row.pack(fill="x", pady=(8, 4))
        ttk.Label(near_row, text="近程白底区域（DDP税7/派2，其余区为远程灰底 税10/派4）：",
                  font=("TkDefaultFont", 9, "bold")).pack(anchor="w")
        near_box = ttk.Frame(sea_card)
        near_box.pack(fill="x")
        for i, region in enumerate(REGIONS):
            var = tk.BooleanVar(value=False)
            self._fr_near_vars[region] = var
            ttk.Checkbutton(near_box, text=region, variable=var).grid(
                row=i // 5, column=i % 5, sticky="w", padx=6, pady=2)

        # 海运标量杂费
        ttk.Separator(sea_card, orient="horizontal").pack(fill="x", pady=8)
        ttk.Label(sea_card, text="海运杂费常量：", font=("TkDefaultFont", 9, "bold")).pack(anchor="w")
        self._fr_build_scalar_grid(sea_card, "sea", self._FR_SEA_SCALARS)

        # ---------- 四、报关附加费 ----------
        sur_card = ttk.LabelFrame(frame, text="四、报关附加费（按运输方式不同）", padding="10")
        sur_card.pack(fill="x", pady=(0, 10))
        self._fr_build_scalar_grid(sur_card, "surcharges", self._FR_SURCHARGE_SCALARS)

        # ---------- 五、国内陆运（长三角/珠三角，元/kg） ----------
        dom_card = ttk.LabelFrame(frame, text="五、国内陆运费率（工厂→港口段，元/kg）", padding="10")
        dom_card.pack(fill="x", pady=(0, 10))
        self._fr_dom_box = ttk.Frame(dom_card)
        self._fr_dom_box.pack(fill="x")

    def _fr_build_region_grid(self, parent, rows):
        """构建一张「区域为列、费率段为行」的输入网格。"""
        grid = ttk.Frame(parent)
        grid.pack(fill="x", pady=(4, 0))
        # 表头：第 0 列空（行标签），之后每个区域一列
        ttk.Label(grid, text="", width=20).grid(row=0, column=0, sticky="w")
        for c, region in enumerate(REGIONS):
            lbl = TableHeaderLabel(grid, text=region,
                           width=_FR_ENTRY_W, anchor="center")
            lbl.grid(row=0, column=c + 1, padx=1, pady=(0, 3), sticky="ew")
        for r, (section, key, label) in enumerate(rows):
            ttk.Label(grid, text=label, width=20, anchor="w").grid(
                row=r + 1, column=0, sticky="w", pady=1)
            for c, region in enumerate(REGIONS):
                var = tk.StringVar()
                self._fr_region_vars[(section, key, region)] = var
                ttk.Entry(grid, textvariable=var, width=_FR_ENTRY_W, justify="center").grid(
                    row=r + 1, column=c + 1, padx=1, pady=1)

    def _fr_build_scalar_grid(self, parent, section, scalars):
        """构建一组「标签 + 单值输入框」（每行 2 个，省空间）。"""
        grid = ttk.Frame(parent)
        grid.pack(fill="x", pady=(4, 0))
        for i, (key, label) in enumerate(scalars):
            r, col = divmod(i, 2)
            cell = ttk.Frame(grid)
            cell.grid(row=r, column=col, sticky="w", padx=(0, 24), pady=2)
            ttk.Label(cell, text=label, width=28, anchor="w").pack(side="left")
            var = tk.StringVar()
            self._fr_scalar_vars[(section, key)] = var
            ttk.Entry(cell, textvariable=var, width=10).pack(side="left")

    # ------------------------------------------------------------------
    # 数据：JSON <-> 表单
    # ------------------------------------------------------------------
    @staticmethod
    def _fr_fmt(value):
        """把费率值格式化进输入框：None -> 空串；整数去 .0；其余原样。"""
        if value is None:
            return ""
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)

    def _fr_apply_rates_to_form(self, rates, *, mtime=None):
        """Apply a validated snapshot to the existing controls."""
        if not isinstance(rates, dict):
            rates = copy.deepcopy(DEFAULT_FREIGHT_RATES)
        self._fr_rates_snapshot = copy.deepcopy(rates)
        # 记录本次加载时的文件时间戳，供 on_show 脏检查（避免没变也重读重建）
        self._fr_last_mtime = rates_mtime() if mtime is None else mtime

        self._fr_version_var.set(rates.get("version", ""))
        self._fr_exchange_var.set(self._fr_fmt(rates.get("exchange_rate", DEFAULT_EXCHANGE_RATE)))
        self._fr_weight_buffer_var.set(self._fr_fmt(round(gross_weight_buffer_from_rates(rates) * 100, 8)))
        self._fr_meta_var.set(
            "最后修改：{}  by {}  (schema v{})".format(
                rates.get("updated_at") or "—",
                rates.get("updated_by") or "—",
                rates.get("schema_version", SCHEMA_VERSION),
            )
        )

        # 按区域格
        for (section, key, region), var in self._fr_region_vars.items():
            seg = rates.get(section, {}).get(key, {})
            var.set(self._fr_fmt(seg.get(region) if isinstance(seg, dict) else None))

        # 快递续重上限
        self._fr_continuation_var.set(
            self._fr_fmt(rates.get("express", {}).get("continuation_max_kg", 21)))

        # 标量
        for (section, key), var in self._fr_scalar_vars.items():
            var.set(self._fr_fmt(rates.get(section, {}).get(key)))

        # 近程白底
        near = set(rates.get("sea", {}).get("near_regions", []))
        for region, var in self._fr_near_vars.items():
            var.set(region in near)

        # 国内陆运（动态：键来自数据，长三角/珠三角）
        self._fr_dom_vars = {}
        for child in self._fr_dom_box.winfo_children():
            child.destroy()
        dom = rates.get("domestic", {}) or {}
        for i, (name, val) in enumerate(dom.items()):
            cell = ttk.Frame(self._fr_dom_box)
            cell.grid(row=0, column=i, sticky="w", padx=(0, 24))
            ttk.Label(cell, text=f"{name}：").pack(side="left")
            var = tk.StringVar(value=self._fr_fmt(val))
            self._fr_dom_vars[name] = var
            ttk.Entry(cell, textvariable=var, width=8).pack(side="left")
            ttk.Label(cell, text="元/kg", foreground="gray").pack(side="left", padx=(2, 0))

    def _fr_load_into_form(self):
        """Load rates from the local/shared JSON store."""
        self._fr_apply_rates_to_form(load_rates())

    @staticmethod
    def _fr_parse_cell(text, allow_none=True):
        """解析一个费率格。返回 (ok, value)。
        空/占位符 -> None（allow_none=True 时）；否则当作错误。
        非数字 -> 错误。"""
        s = (text or "").strip()
        if s.lower() in _FR_NA_TOKENS:
            return (True, None) if allow_none else (False, None)
        try:
            return True, float(s)
        except ValueError:
            return False, None

    def _fr_collect_from_form(self):
        """把表单读回成完整费率 dict（在加载快照上覆盖编辑字段）。
        返回 (data, errors)；errors 非空则不应保存。"""
        data = copy.deepcopy(self._fr_rates_snapshot or DEFAULT_FREIGHT_RATES)
        errors = []
        if self.ctx.perm.is_admin:
            try:
                data[GROSS_WEIGHT_BUFFER_KEY] = validate_gross_weight_buffer_rate(
                    float(self._fr_weight_buffer_var.get().strip()) / 100)
            except (ValueError, TypeError):
                errors.append('毛重余量必须填写 0 至 100 的百分数，例如 3 表示 3%')

        # 按区域格（费率，允许 None）
        for (section, key, region), var in self._fr_region_vars.items():
            ok, val = self._fr_parse_cell(var.get(), allow_none=True)
            if not ok:
                errors.append(f"{section}/{key}/{region}：「{var.get().strip()}」不是有效数字")
                continue
            data.setdefault(section, {}).setdefault(key, {})[region] = val

        # 快递续重上限（标量，不许空）
        ok, val = self._fr_parse_cell(self._fr_continuation_var.get(), allow_none=False)
        if not ok or val is None:
            errors.append("快递·续重模型适用上限(kg) 必须是数字")
        else:
            data.setdefault("express", {})["continuation_max_kg"] = val

        # 标量（不许空）
        for (section, key), var in self._fr_scalar_vars.items():
            ok, val = self._fr_parse_cell(var.get(), allow_none=False)
            if not ok or val is None:
                errors.append(f"{section}/{key} 必须是数字（当前「{var.get().strip()}」）")
                continue
            data.setdefault(section, {})[key] = val

        # 近程白底
        data.setdefault("sea", {})["near_regions"] = [
            region for region, var in self._fr_near_vars.items() if var.get()]

        # 国内陆运
        for name, var in getattr(self, "_fr_dom_vars", {}).items():
            ok, val = self._fr_parse_cell(var.get(), allow_none=False)
            if not ok or val is None:
                errors.append(f"国内陆运·{name} 必须是数字")
                continue
            data.setdefault("domestic", {})[name] = val

        # 美元汇率（标量，不许空、必须正数）
        ok, val = self._fr_parse_cell(self._fr_exchange_var.get(), allow_none=False)
        if not ok or val is None or val <= 0:
            errors.append(f"美元汇率 必须是正数（当前「{self._fr_exchange_var.get().strip()}」）")
        else:
            data["exchange_rate"] = val

        # 版本号
        data["version"] = (self._fr_version_var.get() or "").strip() or data.get("version", "")
        return data, errors

    # ------------------------------------------------------------------
    # 操作
    # ------------------------------------------------------------------
    def _fr_can_edit(self):
        return self.ctx.perm.can(FREIGHT_EDIT_RATES)

    def _fr_reload(self):
        self._fr_load_into_form()
        messagebox.showinfo("费率维护", "已重新载入当前费率。", parent=self.root)

    def _fr_save(self):
        if not self._fr_can_edit():
            messagebox.showwarning("费率维护", "你没有维护运费费率的权限。", parent=self.root)
            return
        data, errors = self._fr_collect_from_form()
        if errors:
            preview = "\n".join(errors[:12])
            more = f"\n…等共 {len(errors)} 处" if len(errors) > 12 else ""
            messagebox.showerror("费率有误，未保存", preview + more, parent=self.root)
            return
        if not messagebox.askyesno(
                "确认保存费率",
                "确定保存当前费率及毛重余量吗？服务器版将保存到服务器，其他电脑重新登录后同步。",
                parent=self.root):
            return
        username = self.ctx.current_user.get("username", "")
        ok = save_rates(data, updated_by=username)
        if ok:
            self._fr_load_into_form()  # 重读以刷新元信息条
            messagebox.showinfo("费率维护", "费率已保存；毛重余量用于后续自动计算，其他电脑重新登录后同步。", parent=self.root)
        else:
            messagebox.showerror(
                "保存失败",
                "费率保存失败，请检查服务连接、维护权限或当前数据目录写入权限。",
                parent=self.root)

    def _fr_restore_defaults(self):
        if not self._fr_can_edit():
            messagebox.showwarning("费率维护", "你没有维护运费费率的权限。", parent=self.root)
            return
        if not messagebox.askyesno(
                "恢复内置默认费率",
                "确定用程序内置的默认费率覆盖当前所有费率吗？\n"
                "（内置默认来自《货物出口运费估算表》逐格抽取的地面真值）\n"
                + ("管理员操作同时将毛重余量恢复为 3%。\n" if self.ctx.perm.is_admin else "毛重余量保留当前管理员设置。\n") +
                "此操作会覆盖当前费率，请确认。",
                parent=self.root):
            return
        username = self.ctx.current_user.get("username", "")
        defaults = copy.deepcopy(DEFAULT_FREIGHT_RATES)
        if not self.ctx.perm.is_admin:
            defaults[GROSS_WEIGHT_BUFFER_KEY] = gross_weight_buffer_from_rates(self._fr_rates_snapshot or {})
        ok = save_rates(defaults, updated_by=username)
        if ok:
            self._fr_load_into_form()
            messagebox.showinfo("费率维护", "已恢复为内置默认费率并保存。", parent=self.root)
        else:
            messagebox.showerror("保存失败", "保存失败，请检查本地数据目录写权限。", parent=self.root)

    def on_show(self):
        """切到费率维护页时，仅当费率文件变化过才刷新（脏检查）。

        费率表很少改动；用文件 mtime 比对，
        没变就直接跳过，避免每次切页都卡。别人改了费率（mtime 变化）时仍会重载。
        """
        try:
            if self._fr_rates_snapshot is None:
                self._fr_load_into_form()
                return
            if rates_mtime() == getattr(self, "_fr_last_mtime", None):
                return
            self._fr_load_into_form()
        except Exception:
            pass
