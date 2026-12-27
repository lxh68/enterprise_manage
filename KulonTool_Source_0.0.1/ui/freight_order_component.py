from ui.components import Canvas, Toplevel
# -*- coding: utf-8 -*-
"""运费报价单 Tab。

- 仅管理员可看到全部运费报价单。
- 其他账号只看到自己创建的运费报价单；获授权的物流账号可回填本人记录。
- 每条运费报价单保存在交付版本地 freight_inquiries.json，
  供后续积累「地区 + 重量体积 → 价格」的数据。
"""

import tkinter as tk
from ui import feedback as messagebox
from ui import components as ttk

from utils import freight_store
from core.permissions import FREIGHT_FILL_QUOTE
from ui.dialogs import fit_toplevel_to_screen
from config import (
    FREIGHT_SHIPPING_METHODS,
    FREIGHT_SHIP_TRADE_ALLOWED,
    FREIGHT_SHIP_DISABLED,
)


class FreightOrderComponent:
    """运费报价单 Tab 组件（从 FreightOrderMixin 拆出，组合替代继承）。

    注入 ctx + root + 可选回调：
    - get_creator_filter: () → str，读单据中心当前员工筛选器
      （DocCenterComponent._dc_creator_filter；None 时默认空字符串）
    """

    def __init__(self, ctx, root, get_creator_filter=None):
        self.ctx = ctx
        self.root = root
        self._get_creator_filter = get_creator_filter or (lambda: "")

    def _freight_username(self):
        return (self.ctx.current_user or {}).get("username", "")

    def setup(self, parent):
        outer = ttk.Frame(parent, padding="14")
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 10))
        ttk.Label(header, text="运费报价单", font=("TkDefaultFont", 15, "bold")).pack(side="left")
        scope = "全部（管理员视角）" if self._freight_can_view_all() else "我创建的"
        ttk.Label(header, text=f"  查看范围：{scope}", foreground="gray").pack(side="left", padx=(8, 0))
        ttk.Button(header, text="刷新", command=self.refresh_freight_order_list).pack(side="right")

        tree_frame = ttk.Frame(outer)
        tree_frame.pack(fill="both", expand=True)
        columns = ("id", "created_at", "creator", "customer", "destination",
                   "region", "weight", "volume", "trade", "status")
        self.freight_tree = ttk.Treeview(tree_frame, columns=columns, show="headings")
        headings = (
            ("id", "询价编号", 160),
            ("created_at", "时间", 120),
            ("creator", "创建人", 90),
            ("customer", "客户", 150),
            ("destination", "目的地", 110),
            ("region", "区域", 70),
            ("weight", "毛重(kg)", 80),
            ("volume", "体积(CBM)", 80),
            ("trade", "贸易方式", 130),
            ("status", "状态", 70),
        )
        for col, txt, w in headings:
            self.freight_tree.heading(col, text=txt, anchor="center")
            self.freight_tree.column(col, width=w, anchor="center")
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.freight_tree.yview)
        self.freight_tree.configure(yscrollcommand=vsb.set)
        self.freight_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.freight_tree.bind("<Double-1>", lambda e: self._open_freight_detail())

        hint = "双击查看详情" + ("并回填报价" if self._freight_can_fill() else "")
        ttk.Label(outer, text=hint, foreground="gray").pack(anchor="w", pady=(8, 0))

    # ---------- 权限 ----------
    def _freight_can_view_all(self):
        checker = getattr(self.ctx.perm, "can_view_all_business_documents", None)
        return (
            bool(checker())
            if callable(checker)
            else bool(getattr(self.ctx.perm, "is_admin", False))
        )

    def _freight_can_fill(self):
        return self.ctx.perm.can(FREIGHT_FILL_QUOTE)

    # ---------- 列表 ----------
    def refresh_freight_order_list(self):
        if not hasattr(self, "freight_tree"):
            return
        self.freight_tree.delete(*self.freight_tree.get_children())
        username = (self.ctx.current_user or {}).get("username", "")
        records = freight_store.visible_inquiries(username, self._freight_can_view_all())
        self._render_freight_records(records)

    def _render_freight_records(self, records):
        # 单据中心「按员工筛选」：由注入回调读取当前筛选器。
        dc_filter = self._get_creator_filter()
        if dc_filter:
            records = [r for r in records if str(r.get("created_by") or "") == dc_filter]
        for rec in records:
            self.freight_tree.insert("", "end", iid=rec.get("id"), values=(
                rec.get("id", ""),
                rec.get("created_at", ""),
                rec.get("created_by_name") or rec.get("created_by", ""),
                rec.get("customer", ""),
                rec.get("destination", ""),
                rec.get("region", ""),
                f"{rec.get('total_weight', 0):.2f}",
                f"{rec.get('total_volume', 0):.3f}",
                "/".join(rec.get("trade_methods", [])),
                rec.get("status", ""),
            ))

    def _selected_freight_record(self):
        sel = self.freight_tree.selection()
        if not sel:
            return None
        rec_id = sel[0]
        records = freight_store.visible_inquiries(
            self._freight_username(), self._freight_can_view_all()
        )
        return next((r for r in records if r.get("id") == rec_id), None)

    def _freight_record_visible(self, rec):
        return self._freight_can_view_all() or freight_store.inquiry_belongs_to_user(
            rec, self._freight_username()
        )

    # ---------- 详情 / 回填 ----------
    def _open_freight_detail(self):
        rec = self._selected_freight_record()
        if not rec or not self._freight_record_visible(rec):
            return

        dlg = Toplevel(self.root)
        dlg.title(f"运费报价单 {rec.get('id', '')}")
        dlg.transient(self.root)
        dlg.grab_set()

        info = ttk.LabelFrame(dlg, text="基本信息", padding="10")
        info.pack(fill="x", padx=10, pady=(10, 6))
        rows = [
            ("询价编号", rec.get("id", "")),
            ("创建时间", rec.get("created_at", "")),
            ("创建人", rec.get("created_by_name") or rec.get("created_by", "")),
            ("客户", rec.get("customer", "") or "—"),
            ("报价单号", rec.get("quote_no", "") or "—"),
            ("出发地 → 目的地", f"{rec.get('origin', '')} → {rec.get('destination', '') or '—'}"),
            ("目的区域", rec.get("region", "")),
            ("物流运输方式", "/".join(dict.fromkeys(
                q.get("shipping_method", "") for q in rec.get("quotes", [])
                if q.get("shipping_method"))) or "（待报价）"),
            ("物流贸易方式", "/".join(dict.fromkeys(
                q.get("trade_method", "") for q in rec.get("quotes", [])
                if q.get("trade_method"))) or "（待报价）"),
            ("总毛重", f"{rec.get('total_weight', 0):.2f} KGS"),
            ("总体积", f"{rec.get('total_volume', 0):.3f} CBM"),
            ("状态", rec.get("status", "")),
        ]
        for i, (k, v) in enumerate(rows):
            r, c = divmod(i, 2)
            cell = ttk.Frame(info)
            cell.grid(row=r, column=c, sticky="w", padx=6, pady=3)
            ttk.Label(cell, text=f"{k}：", foreground="gray").pack(side="left")
            ttk.Label(cell, text=str(v), font=("TkDefaultFont", 10, "bold")).pack(side="left")
        info.grid_columnconfigure(0, weight=1)
        info.grid_columnconfigure(1, weight=1)

        address_row = ttk.Frame(info)
        address_row.grid(row=(len(rows) + 1) // 2, column=0, columnspan=2,
                         sticky="ew", padx=6, pady=3)
        ttk.Label(address_row, text="目的地详细地址：", foreground="gray").pack(side="left")
        ttk.Label(
            address_row,
            text=rec.get("destination_address", "") or "—",
            font=("TkDefaultFont", 10, "bold"),
            wraplength=500,
            justify="left",
        ).pack(side="left", fill="x", expand=True)

        # 货物明细
        items_frame = ttk.LabelFrame(dlg, text="货物明细", padding="8")
        items_frame.pack(fill="both", expand=True, padx=10, pady=6)
        item_cols = ("model", "qty", "gw", "volume")
        item_tree = ttk.Treeview(items_frame, columns=item_cols, show="headings", height=5)
        for col, txt, w in (("model", "型号", 240), ("qty", "数量", 80),
                            ("gw", "毛重(kg)", 100), ("volume", "体积(CBM)", 100)):
            item_tree.heading(col, text=txt)
            item_tree.column(col, width=w, anchor="w")
        item_tree.pack(fill="both", expand=True)
        for it in rec.get("items", []):
            item_tree.insert("", "end", values=(
                it.get("model", ""), it.get("qty", ""), it.get("gw", ""), it.get("volume", "")))

        # 报价区
        if self._freight_can_fill():
            self._build_freight_fill_section(dlg, rec)
        else:
            self._build_freight_quote_readonly(dlg, rec)

        btn_bar = ttk.Frame(dlg)
        btn_bar.pack(side="bottom", fill="x", pady=(4, 10))

        # 删除按钮：管理员可删全部；其他账号只能删自己创建的
        can_delete = False
        if self._freight_can_view_all():
            can_delete = True
        else:
            creator = str(rec.get("created_by") or "").strip()
            if creator and creator == self._freight_username():
                can_delete = True

        if can_delete:
            def do_delete():
                if not messagebox.askyesno(
                        "确认删除",
                        f"确定删除这条运费报价单吗？\n\n询价编号：{rec.get('id', '')}\n\n"
                        "此操作仅从单据中心归档移除该记录，且无法撤销。",
                        parent=dlg, icon="warning"):
                    return
                try:
                    ok = freight_store.delete_inquiry(rec.get("id", ""))
                except Exception as e:
                    messagebox.showerror("错误", f"删除失败：{e}", parent=dlg)
                    return
                if ok:
                    dlg.destroy()
                    self.refresh_freight_order_list()
                    messagebox.showinfo("提示", "运费报价单已删除。")
                else:
                    messagebox.showwarning("删除未完成", "未找到记录或共享数据未能保存，请刷新核对后重试。", parent=dlg)
            ttk.Button(btn_bar, text="删除单据", command=do_delete).pack(side="left", padx=(10, 0))

        ttk.Button(btn_bar, text="关闭", command=dlg.destroy).pack(side="right", padx=(0, 10))
        fit_toplevel_to_screen(dlg, width=680, min_height=480)

    def _build_freight_quote_readonly(self, dlg, rec):
        qf = ttk.LabelFrame(dlg, text="物流报价", padding="10")
        qf.pack(fill="x", padx=10, pady=6)
        quotes = rec.get("quotes", [])
        if not quotes:
            ttk.Label(qf, text="待物流回填报价。", foreground="#e67e22").pack(anchor="w")
            return
        for q in quotes:
            cur = q.get("currency", "USD")
            sym = "¥" if cur in ("CNY", "RMB", "¥") else "$"
            line = f"{q.get('trade_method', '')}：{sym}{q.get('price', 0):.2f}"
            if q.get("forwarder"):
                line += f"  货代:{q.get('forwarder')}"
            if q.get("remark"):
                line += f"  备注:{q.get('remark')}"
            ttk.Label(qf, text=line, font=("TkDefaultFont", 10, "bold")).pack(anchor="w", pady=2)
            if q.get("filled_by_name") or q.get("filled_at"):
                ttk.Label(qf, text=f"  by {q.get('filled_by_name', '')} @ {q.get('filled_at', '')}",
                          foreground="gray").pack(anchor="w")

    def _build_freight_fill_section(self, dlg, rec):
        qf = ttk.LabelFrame(dlg, text="回填报价（物流）", padding="10")
        qf.pack(fill="x", padx=10, pady=6)

        ttk.Label(qf, text="物流根据本询价货物自行选择运输方式与贸易方式，填写最优单价。",
                  foreground="gray").grid(row=0, column=0, columnspan=6, sticky="w", padx=4, pady=(0, 6))

        ttk.Label(qf, text="运输方式", font=("TkDefaultFont", 9, "bold")).grid(row=1, column=0, padx=4, pady=3)
        ttk.Label(qf, text="贸易方式", font=("TkDefaultFont", 9, "bold")).grid(row=1, column=1, padx=4, pady=3)
        ttk.Label(qf, text="单价", font=("TkDefaultFont", 9, "bold")).grid(row=1, column=2, padx=4, pady=3)
        ttk.Label(qf, text="币种", font=("TkDefaultFont", 9, "bold")).grid(row=1, column=3, padx=4, pady=3)
        ttk.Label(qf, text="货代", font=("TkDefaultFont", 9, "bold")).grid(row=1, column=4, padx=4, pady=3)
        ttk.Label(qf, text="备注", font=("TkDefaultFont", 9, "bold")).grid(row=1, column=5, padx=4, pady=3)

        # 物流可选的运输方式（排除停用的陆运）
        ship_options = [m for m in FREIGHT_SHIPPING_METHODS if m not in FREIGHT_SHIP_DISABLED]
        # 预填：取已有的首条报价（单行回填）
        ex = (rec.get("quotes") or [{}])[0]

        ship_var = tk.StringVar(value=ex.get("shipping_method") or (ship_options[0] if ship_options else ""))
        ship_cb = ttk.Combobox(qf, textvariable=ship_var, values=ship_options, state="readonly", width=10)
        ship_cb.grid(row=2, column=0, padx=4, pady=3)

        trade_var = tk.StringVar(value=ex.get("trade_method", ""))
        trade_cb = ttk.Combobox(qf, textvariable=trade_var, state="readonly", width=10)
        trade_cb.grid(row=2, column=1, padx=4, pady=3)

        def _sync_trade_options(*_):
            allowed = FREIGHT_SHIP_TRADE_ALLOWED.get(ship_var.get(), []) or []
            trade_cb["values"] = allowed
            if trade_var.get() not in allowed:
                trade_var.set(allowed[0] if allowed else "")

        ship_cb.bind("<<ComboboxSelected>>", _sync_trade_options)
        _sync_trade_options()

        price_var = tk.StringVar(value=(f"{ex.get('price')}" if ex.get("price") not in (None, "") else ""))
        ttk.Entry(qf, textvariable=price_var, width=12).grid(row=2, column=2, padx=4, pady=3)

        cur_var = tk.StringVar(value=ex.get("currency") or "USD")
        ttk.Combobox(qf, textvariable=cur_var, values=["USD", "CNY"], state="readonly", width=6).grid(
            row=2, column=3, padx=4, pady=3)

        fwd_var = tk.StringVar(value=ex.get("forwarder", ""))
        ttk.Entry(qf, textvariable=fwd_var, width=14).grid(row=2, column=4, padx=4, pady=3)

        rmk_var = tk.StringVar(value=ex.get("remark", ""))
        ttk.Entry(qf, textvariable=rmk_var, width=16).grid(row=2, column=5, padx=4, pady=3)

        def save_quotes():
            ship = ship_var.get().strip()
            trade = trade_var.get().strip()
            if not ship:
                messagebox.showwarning("提示", "请选择运输方式。", parent=dlg)
                return
            if not trade:
                messagebox.showwarning("提示", "请选择贸易方式。", parent=dlg)
                return
            price_text = (price_var.get() or "").strip()
            if not price_text:
                messagebox.showwarning("提示", "请填写单价。", parent=dlg)
                return
            try:
                price = float(price_text)
            except ValueError:
                messagebox.showerror("错误", f"单价“{price_text}”不是有效数字。", parent=dlg)
                return
            quotes = [{
                "shipping_method": ship,
                "trade_method": trade,
                "price": price,
                "currency": cur_var.get().strip() or "USD",
                "forwarder": fwd_var.get().strip(),
                "remark": rmk_var.get().strip(),
            }]
            user = self.ctx.current_user or {}
            try:
                saved = freight_store.set_quotes(
                    rec.get("id"),
                    quotes,
                    filled_by=user.get("username", ""),
                    filled_by_name=user.get("display_name") or user.get("username", ""),
                )
                if saved is None:
                    raise freight_store.FreightStoreError("记录已不存在，请刷新核对")
            except Exception as exc:
                messagebox.showerror("保存失败", f"运费报价未确认保存：{exc}", parent=dlg)
                return
            messagebox.showinfo("已保存", "运费报价已回填，状态更新为「已报价」。", parent=dlg)
            dlg.destroy()
            self.refresh_freight_order_list()

        ttk.Button(qf, text="保存报价", command=save_quotes).grid(
            row=3, column=0, columnspan=6, pady=(10, 2))
