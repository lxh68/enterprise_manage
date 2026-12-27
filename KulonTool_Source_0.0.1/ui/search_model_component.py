from ui.components import Canvas, Toplevel
import os
import subprocess
import threading

import tkinter as tk
from ui import feedback as messagebox
from ui import components as ttk
from PIL import Image, ImageTk

try:
    import fitz
except ImportError:
    try:
        # PyMuPDF 1.24+ 把主模块名改为 pymupdf，fitz 仅为兼容别名；
        # 打包时别名包可能未收齐，这里直接回退到 pymupdf（API 完全一致）。
        import pymupdf as fitz
    except ImportError:
        fitz = None


def _existing_file_path(path):
    """Return an absolute path only while the selected cache file still exists."""
    if not path:
        return None
    resolved = os.path.abspath(os.path.normpath(os.fspath(path)))
    return resolved if os.path.isfile(resolved) else None


def reveal_file_in_explorer(path):
    """Open Windows Explorer with ``path`` selected."""
    resolved = _existing_file_path(path)
    if not resolved:
        raise FileNotFoundError(os.fspath(path) if path else "")
    subprocess.Popen(["explorer.exe", "/select,", resolved])
    return resolved


class SearchModelComponent:
    """型号搜索 / 规格书预览组件（从 SearchModelMixin 拆出，组合替代继承）。

    构造注入 ctx + root + 两个建议下拉回调（_show/_hide_suggestion_popup
    来自 PITabMixin，被 search/quotation/pi/calc 四处共享，不能搬走）。
    """

    def __init__(self, ctx, root, show_suggestion_popup, hide_suggestion_popup):
        self.ctx = ctx
        self.root = root
        # 注入 InvoiceApp 的绑定方法；其内部 self._suggestion_popups 仍指向
        # InvoiceApp 实例，正常工作，本组件内所有调用无需改。
        self._show_suggestion_popup = show_suggestion_popup
        self._hide_suggestion_popup = hide_suggestion_popup
        # 运行期状态（迁自 main_window.__init__ @162-170）
        self.search_preview_doc = None
        self.search_preview_path = ""
        self.search_preview_model = ""
        self.search_preview_photo = None
        self.search_preview_photos = []
        self.search_zoom = 1.2
        self.search_result_meta = {}
        self.model_catalog_syncing = False
        self._preview_requests = set()
        self.all_pdfs_downloading = False
        self._visible = False
        self._on_show_after_ids = set()

    def _default_product_page_url(self, model):
        # 按当前激活品牌生成产品页入口地址
        return self.ctx.model_searcher.default_product_page_url(model)

    def _on_brand_changed(self, event=None):
        """切换品牌：换用对应 searcher，重载缓存列表，目录为空则后台同步。"""
        key = self._brand_key_by_label.get(self._brand_var.get())
        if not key or key == self.ctx.current_brand:
            return
        self.ctx.current_brand = key
        self.ctx.model_searcher = self.ctx.model_searchers[key]
        if getattr(self.ctx.model_searcher, 'server_owned', False):
            self.ctx.model_searcher.preview_kind = 'image' if self._asset_kind_var.get() == '产品图片' else 'pdf'
        self.search_entry.delete(0, tk.END)
        if hasattr(self, "_hide_suggestion_popup"):
            self._hide_suggestion_popup(self.search_entry)
        self._clear_search_preview("请选择型号查看资料")
        if getattr(self.ctx.model_searcher, 'server_owned', False):
            self._refresh_model_catalog_async(silent=False)
            return
        self._load_cached_search_results()
        if not self.ctx.model_searcher.get_catalog_models():
            self._refresh_model_catalog_async(silent=True)

    def _on_asset_kind_changed(self, event=None):
        self.ctx.model_searcher.preview_kind = 'image' if self._asset_kind_var.get() == '产品图片' else 'pdf'
        self._close_search_preview_document()
        self._clear_search_preview('请选择型号查看资料')
        self._load_cached_search_results()

    def _build_search_result_rows(self, query=""):
        if getattr(self.ctx.model_searcher, 'server_owned', False):
            searcher = self.ctx.model_searcher
            models = searcher.get_catalog_models()
            return [{'model': model, 'url': searcher.default_product_page_url(model),
                     'local': searcher.get_local_path(model),
                     'server': bool(searcher.default_product_page_url(model))} for model in models]
        # We no longer filter by query here to keep the full list visible
        cached_results = self.ctx.model_searcher.list_cached_pdfs()
        cached_by_key = {
            self.ctx.model_searcher._normalize_model(item.get("model", "")): item
            for item in cached_results
            if str(item.get("model", "")).strip()
        }
        catalog_models = self.ctx.model_searcher.get_catalog_models()

        merged = {}
        for result in cached_results:
            model = str(result.get("model", "")).strip()
            if not model:
                continue
            key = self.ctx.model_searcher._normalize_model(model)
            merged[key] = {
                "model": model,
                "url": result.get("url") or self._default_product_page_url(model),
                "local": result.get("local"),
            }

        for model in catalog_models:
            display_model = str(model or "").strip()
            if not display_model:
                continue
            key = self.ctx.model_searcher._normalize_model(display_model)
            if key in merged:
                if not merged[key].get("url"):
                    merged[key]["url"] = self._default_product_page_url(display_model)
                continue
            cached = cached_by_key.get(key)
            if cached:
                merged[key] = {
                    "model": display_model,
                    "url": cached.get("url") or self._default_product_page_url(display_model),
                    "local": cached.get("local"),
                }
                continue
            # 雷特/英飞特：从映射表（一次性读入内存并缓存）查 PDF 地址。
            # 绝不能对每个型号调 find_online——那会逐个重读文件+写index(T盘网络共享)+HEAD，
            # 数百型号时把 UI 线程卡死(实测804型号需~16分钟，网络盘则永久无响应)。
            # 走到这里说明该型号不在上面的已缓存集合里=未下载，local 直接置 None，
            # 也省掉对每个型号 stat 网络盘。
            if self.ctx.model_searcher.brand in ("ltech", "inventronics"):
                url = self.ctx.model_searcher.get_catalog_pdf_map().get(key)
                if url:
                    merged[key] = {
                        "model": display_model,
                        "url": url,
                        "local": None,
                    }
                    continue
            merged[key] = {
                "model": display_model,
                "url": self._default_product_page_url(display_model),
                # Avoid one network-drive stat per catalog model on the UI thread.
                "local": None,
            }

        results = list(merged.values())
        results.sort(key=lambda item: (
            0 if item.get("local") else 1,
            self.ctx.model_searcher._normalize_model(item.get("model", "")),
        ))
        return results

    def _populate_search_results_tree(self, results, status_message, empty_message, select_first=True):
        self.search_results_tree.delete(*self.search_results_tree.get_children())
        self.search_result_meta = {}

        for result in results:
            model = str(result.get("model", "")).strip()
            if not model:
                continue
            status = ('服务器可用' if result.get('server') else '待上传') if getattr(self.ctx.model_searcher, 'server_owned', False) else ("✅ 已缓存" if result.get("local") else "❌ 未缓存")
            item_id = self.search_results_tree.insert("", "end", values=(model, status))
            self.search_result_meta[item_id] = {
                "url": result.get("url"),
                "local": result.get("local"),
            }

        if results:
            self.search_status_var.set(status_message)
            if select_first:
                first_item = self.search_results_tree.get_children()[0]
                self.search_results_tree.selection_set(first_item)
                self.search_results_tree.focus(first_item)
                self.search_results_tree.see(first_item)
        else:
            self.search_status_var.set(empty_message)
            self._clear_search_preview("未找到可用的规格书")

    def setup(self, parent):
        frame = ttk.Frame(parent, padding="10")
        frame.pack(fill="both", expand=True)

        # Top section: Search area (Left aligned, 50% width)
        search_container = ttk.Frame(frame)
        search_container.pack(fill="x", pady=(0, 10))
        
        # Create a left-aligned frame for search controls
        search_left_area = ttk.Frame(search_container)
        search_left_area.pack(side="left", fill="x", expand=True)
        # Empty frame on the right to keep search_left_area to the left 50%
        ttk.Frame(search_container).pack(side="left", fill="x", expand=True)

        # 品牌下拉框（代码内固定 MEAN WELL + 金升阳；切换后列表/下载/预览均按该品牌）
        from config import BRANDS, DEFAULT_BRAND
        self._brand_key_by_label = {b["name"]: b["key"] for b in BRANDS}
        self._brand_label_by_key = {b["key"]: b["name"] for b in BRANDS}
        ttk.Label(search_left_area, text="品牌:").pack(side="left", padx=(0, 5))
        self._brand_var = tk.StringVar(
            value=self._brand_label_by_key.get(self.ctx.current_brand or DEFAULT_BRAND))
        self._brand_combo = ttk.Combobox(
            search_left_area, textvariable=self._brand_var, state="readonly",
            width=16, values=[b["name"] for b in BRANDS])
        self._brand_combo.pack(side="left", padx=(0, 10))
        self._brand_combo.bind("<<ComboboxSelected>>", self._on_brand_changed)
        if getattr(self.ctx.model_searcher, 'server_owned', False):
            self._asset_kind_var = tk.StringVar(value='规格书PDF')
            asset_combo = ttk.Combobox(search_left_area, state='readonly', width=12,
                textvariable=self._asset_kind_var, values=['规格书PDF', '产品图片'])
            asset_combo.pack(side='left', padx=(0, 8))
            asset_combo.bind('<<ComboboxSelected>>', self._on_asset_kind_changed)

        ttk.Label(search_left_area, text="型号:").pack(side="left", padx=(0, 5))
        
        # Use Combobox for dropdown style suggestions
        self.search_entry = ttk.Combobox(search_left_area)
        self.search_entry.pack(side="left", fill="x", expand=True, padx=(0, 5))
        self.search_entry.bind("<KeyRelease>", self._update_model_search_suggestions)
        self.search_entry.bind("<Return>", lambda e: self.search_model_action())
        self.search_entry.bind("<<ComboboxSelected>>", lambda e: self.search_model_action())
        
        from core.permissions import SEARCH_DOWNLOAD_PDF, SEARCH_REFRESH_CATALOG
        # 搜索按钮（基础功能，所有有 Tab 权限的用户都能用）
        ttk.Button(search_left_area, text="搜索", command=self.search_model_action).pack(side="left", padx=(0, 5))
        if self.ctx.perm.can(SEARCH_REFRESH_CATALOG):
            ttk.Button(search_left_area, text="同步目录", command=lambda: self._refresh_model_catalog_async(silent=False)).pack(side="left", padx=(0, 5))
        # 下载全部（无权限时设置一个占位按钮防止其他代码引用报错）
        if self.ctx.perm.can(SEARCH_DOWNLOAD_PDF) and not getattr(self.ctx.model_searcher, 'server_owned', False):
            self.download_all_btn = ttk.Button(search_left_area, text="下载全部", command=self.download_all_pdfs_action)
            self.download_all_btn.pack(side="left")
        else:
            # 占位按钮（隐藏 + 禁用），保证后续 .config() 调用不报错
            self.download_all_btn = ttk.Button(search_left_area, text="下载全部", state="disabled")

        # Content pane (Split between Results and Preview)
        self.search_content_pane = tk.PanedWindow(
            frame,
            orient=tk.HORIZONTAL,
            sashwidth=6,
            bd=0,
            relief="flat",
        )
        self.search_content_pane.pack(fill="both", expand=True)

        self.search_left_frame = ttk.LabelFrame(self.search_content_pane, text="搜索结果", padding="10", width=300)
        self.search_right_frame = ttk.LabelFrame(self.search_content_pane, text="PDF 预览", padding="10", width=800)
        self.search_left_frame.pack_propagate(False)
        self.search_right_frame.pack_propagate(False)
        self.search_content_pane.add(self.search_left_frame, minsize=280, width=300)
        self.search_content_pane.add(self.search_right_frame, minsize=360, width=800, stretch="always")

        tree_frame = ttk.Frame(self.search_left_frame)
        tree_frame.pack(fill="both", expand=True)
        self.search_results_tree = ttk.Treeview(tree_frame, columns=("model", "status"), show="headings")
        self.search_results_tree.heading("model", text="型号")
        self.search_results_tree.heading("status", text="状态")
        self.search_results_tree.column("model", width=100)
        self.search_results_tree.column("status", width=80)
        self.search_results_tree.pack(side="left", fill="both", expand=True)

        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.search_results_tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.search_results_tree.configure(yscrollcommand=scrollbar.set)
        self.search_results_tree.bind("<<TreeviewSelect>>", self._on_search_result_selected)
        self.search_results_tree.bind("<Double-1>", self._on_search_result_double_click)
        self.search_results_tree.bind("<Button-3>", self._on_search_result_right_click)

        self.search_result_context_menu = tk.Menu(self.search_results_tree, tearoff=False)
        self.search_result_context_menu.add_command(label="打开 PDF", command=self.view_pdf_action)
        self.search_result_context_menu.add_command(label="在文件夹中显示", command=self.reveal_pdf_action)
        self.search_result_context_menu.add_command(label="复制文件路径", command=self.copy_pdf_path_action)

        if getattr(self.ctx.model_searcher, 'server_owned', False):
            self.search_result_context_menu.delete(0, tk.END)
            self.search_result_context_menu.add_command(label='查看服务器资料', command=self.download_pdf_action)

        btn_frame = ttk.Frame(self.search_left_frame)
        btn_frame.pack(fill="x", pady=(10, 0))
        # 下载按钮按权限显示（无权限时仍创建但不 pack，保证 .config() 调用不报错）
        self.download_btn = ttk.Button(btn_frame, text="下载并缓存", command=self.download_pdf_action, state="disabled")
        if self.ctx.perm.can(SEARCH_DOWNLOAD_PDF) or getattr(self.ctx.model_searcher, 'server_owned', False):
            self.download_btn.pack(side="left", padx=(0, 5))
        # 外部打开 PDF（业务员都能用）
        self.external_open_btn = ttk.Button(btn_frame, text="外部打开 PDF", command=self.view_pdf_action, state="disabled")
        if not getattr(self.ctx.model_searcher, 'server_owned', False):
            self.external_open_btn.pack(side="left")

        preview_toolbar = ttk.Frame(self.search_right_frame)
        preview_toolbar.pack(fill="x", pady=(0, 8))
        self.preview_zoom_out_btn = ttk.Button(preview_toolbar, text="缩小", command=lambda: self._change_preview_zoom(1 / 1.2), state="disabled")
        self.preview_zoom_out_btn.pack(side="left", padx=(0, 5))
        self.preview_zoom_in_btn = ttk.Button(preview_toolbar, text="放大", command=lambda: self._change_preview_zoom(1.2), state="disabled")
        self.preview_zoom_in_btn.pack(side="left")

        self.preview_info_var = tk.StringVar(value="请选择型号并下载 PDF 后在这里预览")
        ttk.Label(self.search_right_frame, textvariable=self.preview_info_var, foreground="gray").pack(anchor="w", pady=(0, 8))

        preview_canvas_frame = ttk.Frame(self.search_right_frame)
        preview_canvas_frame.pack(fill="both", expand=True)
        self.search_preview_canvas = Canvas(preview_canvas_frame, bg="#f5f5f5")
        preview_y = ttk.Scrollbar(preview_canvas_frame, orient="vertical", command=self.search_preview_canvas.yview)
        preview_x = ttk.Scrollbar(preview_canvas_frame, orient="horizontal", command=self.search_preview_canvas.xview)
        self.search_preview_canvas.configure(yscrollcommand=preview_y.set, xscrollcommand=preview_x.set)
        self.search_preview_canvas.bind("<Enter>", self._focus_search_preview_canvas)
        self.search_preview_canvas.bind("<MouseWheel>", self._on_search_preview_mousewheel)
        preview_y.pack(side="right", fill="y")
        preview_x.pack(side="bottom", fill="x")
        self.search_preview_canvas.pack(side="left", fill="both", expand=True)
        self.search_status_var = tk.StringVar(value="准备就绪")
        ttk.Label(frame, textvariable=self.search_status_var, foreground="gray").pack(anchor="w", pady=(5, 0))

    def _schedule_on_show(self, delay_ms, callback):
        after_id = None

        def run():
            self._on_show_after_ids.discard(after_id)
            if self._visible:
                callback()

        after_id = self.root.after(delay_ms, run)
        self._on_show_after_ids.add(after_id)

    def on_show(self):
        # 本地缓存目录可能位于共享盘，只在用户真正打开本页后读取。
        self.on_hide()
        self._visible = True
        self._schedule_on_show(50, self._set_search_pane_layout)
        if getattr(self.ctx.model_searcher, 'server_owned', False):
            self._schedule_on_show(80, lambda: self._refresh_model_catalog_async(silent=False))
            return
        if not (self.search_entry.get() or "").strip():
            self._schedule_on_show(80, self._load_cached_search_results)
        if not self.ctx.model_searcher.get_catalog_models():
            self._schedule_on_show(
                120, lambda: self._refresh_model_catalog_async(silent=True)
            )

    def on_hide(self):
        self._visible = False
        for after_id in tuple(self._on_show_after_ids):
            try:
                self.root.after_cancel(after_id)
            except (RuntimeError, tk.TclError):
                pass
        self._on_show_after_ids.clear()

    def _on_search_result_selected(self, event):
        selected = self.search_results_tree.selection()
        if not selected:
            self.download_btn.config(state="disabled")
            self.external_open_btn.config(state="disabled")
            self._clear_search_preview()
            return

        item_id = selected[0]
        item = self.search_results_tree.item(item_id)
        model = item["values"][0]
        status = item["values"][1]
        meta = self.search_result_meta.get(item_id, {})
        has_url = bool(meta.get("url"))

        self.download_btn.config(state="normal" if has_url else "disabled", text='查看服务器资料' if getattr(self.ctx.model_searcher, 'server_owned', False) else ("重新下载" if "已缓存" in status else "下载并缓存"))
        has_local = bool(meta.get("local") and _existing_file_path(meta.get("local")))
        self.external_open_btn.config(state="normal" if has_local else "disabled")
        if getattr(self.ctx.model_searcher, 'server_owned', False):
            has_local = bool(self.ctx.model_searcher.get_preview_data(model))
        if getattr(self.ctx.model_searcher, 'server_owned', False) and has_url and not has_local:
            self._close_search_preview_document()
            self._clear_search_preview('正在从服务器读取资料...')
            self._download_search_result_item(item_id, show_success_popup=False)
        else:
            self._load_pdf_preview(model)

    def _set_search_pane_layout(self):
        try:
            self.search_content_pane.sash_place(0, 300, 0)
        except Exception:
            pass

    def _focus_search_preview_canvas(self, event=None):
        try:
            self.search_preview_canvas.focus_set()
        except Exception:
            pass

    def _on_search_preview_mousewheel(self, event):
        if self.search_preview_doc is None:
            return "break"
        delta = getattr(event, "delta", 0)
        if delta == 0:
            return "break"
        self.search_preview_canvas.yview_scroll(int(-1 * (delta / 120)), "units")
        return "break"

    def _load_cached_search_results(self):
        results = self._build_search_result_rows()
        cached_count = sum(1 for item in results if item.get("local"))
        total_count = len(results)
        if results:
            self._populate_search_results_tree(
                results,
                (f"服务器产品目录，共 {total_count} 个；选择型号按需查看资料" if getattr(self.ctx.model_searcher, 'server_owned', False) else f"已加载全部型号，共 {total_count} 个；其中已缓存 {cached_count} 个"),
                "当前没有可显示的型号目录",
            )
        else:
            self.search_results_tree.delete(*self.search_results_tree.get_children())
            self.search_result_meta = {}
            self.search_status_var.set("当前没有可显示的型号目录")
            self._clear_search_preview("当前没有可显示的型号目录")

    def _update_model_search_suggestions(self, event=None):
        if event and event.keysym in ("Return", "Escape", "Up", "Down"):
            return

        query = (self.search_entry.get() or "").strip()
        if not query:
            if hasattr(self, "_hide_suggestion_popup"):
                self._hide_suggestion_popup(self.search_entry)
            return

        suggestions = self.ctx.model_searcher.suggest_models(query)
        # Filter out empty suggestions just in case
        suggestions = [s for s in suggestions if s.strip()]
        
        if suggestions:
            if hasattr(self, "_show_suggestion_popup"):
                self._show_suggestion_popup(self.search_entry, suggestions, lambda val: self.search_model_action())
        else:
            if hasattr(self, "_hide_suggestion_popup"):
                self._hide_suggestion_popup(self.search_entry)

    def _refresh_model_catalog_async(self, silent=False):
        if self.model_catalog_syncing:
            return
        self.model_catalog_syncing = True
        if not silent:
            self.search_status_var.set("正在刷新服务器产品目录..." if getattr(self.ctx.model_searcher, 'server_owned', False) else "正在同步官网型号目录，请稍候...")

        searcher = self.ctx.model_searcher
        def complete(models, reason):
            if self.ctx.model_searcher is not searcher:
                self.model_catalog_syncing = False
                if self._visible:
                    self._refresh_model_catalog_async(silent=False)
                return
            self._on_model_catalog_synced(models, reason, silent)
        def run_sync():
            models, reason = searcher.sync_model_catalog()
            self.ctx.post_to_ui(lambda: complete(models, reason))

        threading.Thread(target=run_sync, daemon=True).start()

    def _on_model_catalog_synced(self, models, reason, silent):
        self.model_catalog_syncing = False
        if not self._visible:
            return
        if getattr(self.ctx.model_searcher, 'server_owned', False) and not models:
            self.search_results_tree.delete(*self.search_results_tree.get_children())
            self.search_result_meta = {}
            self.search_status_var.set(reason)
            self._clear_search_preview(reason)
            return
        query = (self.search_entry.get() or "").strip()
        if query:
            self._update_model_search_suggestions()
            if not silent:
                self.search_status_var.set(reason)
            return
        # 无搜索词时，用最新目录重建左侧列表，否则列表仍显示同步前的旧型号。
        self._load_cached_search_results()
        if not silent:
            self.search_status_var.set(reason)

    def _accept_model_search_suggestion(self, event=None):
        # This is now handled by the suggestion popup's commit logic
        pass

    def search_model_action(self, event=None):
        query = (self.search_entry.get() or "").strip()
        if not query:
            self._load_cached_search_results()
            return

        self.search_status_var.set(f"正在搜索 {query}...")
        self._clear_search_preview("正在搜索型号，请稍候...")

        def run_search():
            online_model, online_url, reason = self.ctx.model_searcher.find_online(query)
            results = self._build_search_result_rows(query)
            self.ctx.post_to_ui(
                lambda: self._update_search_results(
                    query, results, online_model, online_url, reason
                )
            )

        threading.Thread(target=run_search, daemon=True).start()

    def _update_search_results(self, query, results, online_model, online_url, reason=""):
        normalized_online = self.ctx.model_searcher._normalize_model(online_model)
        normalized_query = self.ctx.model_searcher._normalize_model(query)
        
        if online_url and online_model and normalized_online:
            existing = {
                self.ctx.model_searcher._normalize_model(item["model"])
                for item in results
            }
            if normalized_online not in existing:
                results.append({
                    "model": online_model,
                    "url": online_url,
                    "local": self.ctx.model_searcher.get_local_path(online_model),
                })
                results.sort(key=lambda item: (
                    0 if item.get("local") else 1,
                    self.ctx.model_searcher._normalize_model(item.get("model", "")),
                ))

        if not results:
            detail = f" 原因：{reason}" if reason else ""
            self.search_status_var.set(f"未找到型号 {query} 的规格书。{detail}".strip())
            self._clear_search_preview("未找到可用的规格书")
        else:
            extra = f" | {reason}" if reason and online_url else ""
            cached_count = sum(1 for item in results if item.get("local"))
            status_msg = f"搜索完成：{query}，共 {len(results)} 个结果，已缓存 {cached_count} 个{extra}"
            
            # Repopulate the tree with full results
            self._populate_search_results_tree(
                results,
                status_msg,
                f"未找到型号 {query} 的规格书",
                select_first=False
            )
            
            # Find the best match and scroll to it
            target_key = normalized_online or normalized_query
            best_item = None
            
            for child in self.search_results_tree.get_children():
                item_values = self.search_results_tree.item(child)["values"]
                if not item_values:
                    continue
                model_name = str(item_values[0])
                model_key = self.ctx.model_searcher._normalize_model(model_name)
                
                if model_key == target_key:
                    best_item = child
                    break
                
            if best_item:
                self.search_results_tree.selection_set(best_item)
                self.search_results_tree.focus(best_item)
                self.search_results_tree.see(best_item)
                # Manually trigger the selection event to update preview
                self._on_search_result_selected(None)
            
            # Clear the search entry after the results are updated
            self.search_entry.delete(0, tk.END)

    def view_pdf_action(self):
        model, local_path = self._get_selected_pdf()
        if not model:
            messagebox.showinfo("提示", "请先选择一个型号")
            return
        if not local_path:
            self._show_pdf_unavailable(model)
            return
        try:
            opened = self.ctx.model_searcher.open_pdf(model)
        except OSError:
            messagebox.showerror("打开失败", "无法打开 PDF，请确认系统已安装 PDF 阅读器。")
            return
        if not opened:
            self._show_pdf_unavailable(model)

    def _get_selected_pdf(self):
        selected = self.search_results_tree.selection()
        if not selected:
            return None, None
        values = self.search_results_tree.item(selected[0]).get("values") or ()
        if not values:
            return None, None
        model = str(values[0]).strip()
        if not model:
            return None, None
        try:
            local_path = self.ctx.model_searcher.get_local_path(model)
        except OSError:
            local_path = None
        return model, _existing_file_path(local_path)

    @staticmethod
    def _show_pdf_unavailable(model):
        messagebox.showwarning(
            "文件不可用",
            f"型号 {model} 的 PDF 尚未缓存或文件已不存在，请先下载。",
        )

    def reveal_pdf_action(self):
        model, local_path = self._get_selected_pdf()
        if not model:
            messagebox.showinfo("提示", "请先选择一个型号")
            return
        if not local_path:
            self._show_pdf_unavailable(model)
            return
        try:
            reveal_file_in_explorer(local_path)
            self.search_status_var.set(f"已在文件夹中定位：{model}")
        except FileNotFoundError:
            self._show_pdf_unavailable(model)
        except OSError:
            messagebox.showerror("打开失败", "无法打开文件所在位置，请稍后重试。")

    def copy_pdf_path_action(self):
        model, local_path = self._get_selected_pdf()
        if not model:
            messagebox.showinfo("提示", "请先选择一个型号")
            return
        if not local_path:
            self._show_pdf_unavailable(model)
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(local_path)
            self.search_status_var.set(f"已复制文件路径：{model}")
        except tk.TclError:
            messagebox.showerror("复制失败", "无法复制文件路径，请稍后重试。")

    def _on_search_result_right_click(self, event):
        item_id = self.search_results_tree.identify_row(event.y)
        if not item_id:
            return "break"

        self.search_results_tree.selection_set(item_id)
        self.search_results_tree.focus(item_id)
        try:
            self.search_result_context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.search_result_context_menu.grab_release()
        return "break"

    def download_pdf_action(self):
        selected = self.search_results_tree.selection()
        if not selected:
            return
        self._download_search_result_item(selected[0], show_success_popup=True)

    def download_all_pdfs_action(self):
        if self.all_pdfs_downloading:
            return

        if not messagebox.askyesno("确认", "确定要下载所有缺失的官网规格书吗？\n由于型号较多，这可能需要较长时间。"):
            return

        self.all_pdfs_downloading = True
        self.download_all_btn.config(state="disabled")
        self.search_status_var.set("准备开始下载所有规格书...")

        def run_all_download():
            def progress(current, total, msg):
                self.ctx.post_to_ui(lambda: self.search_status_var.set(msg))

            summary = self.ctx.model_searcher.download_all_catalog_pdfs(progress_callback=progress)
            self.ctx.post_to_ui(lambda: self._on_all_downloads_finished(summary))

        threading.Thread(target=run_all_download, daemon=True).start()

    def _on_all_downloads_finished(self, summary):
        self.all_pdfs_downloading = False
        self.download_all_btn.config(state="normal")
        
        total = summary.get("total", 0)
        downloaded = summary.get("downloaded", 0)
        skipped = summary.get("skipped", 0)
        failed = summary.get("failed", 0)
        
        msg = f"全部下载任务已完成。\n总计: {total}\n新下载: {downloaded}\n跳过(已缓存): {skipped}\n失败: {failed}"
        if failed > 0:
            errors_str = "\n".join(summary.get("errors", []))
            msg += f"\n\n部分失败型号:\n{errors_str}"
            if len(summary.get("errors", [])) >= 20:
                msg += "\n... (更多错误请查看日志)"
        
        messagebox.showinfo("下载完成", msg)
        self._load_cached_search_results()

    def _on_search_result_double_click(self, event=None):
        selected = self.search_results_tree.selection()
        if not selected:
            return
        item_id = selected[0]
        item = self.search_results_tree.item(item_id)
        model = item["values"][0]
        _selected_model, local_path = self._get_selected_pdf()

        if local_path:
            self._load_pdf_preview(model, force_reload=True)
            self.external_open_btn.config(state="normal")
            self.search_status_var.set(f"已打开预览：{model}")
            return

        self._download_search_result_item(item_id, show_success_popup=False)

    def _download_search_result_item(self, item_id, show_success_popup=True):
        item = self.search_results_tree.item(item_id)
        model = item["values"][0]
        meta = self.search_result_meta.get(item_id) or {}
        url = meta.get("url")
        if not url:
            messagebox.showwarning("提示", "当前结果没有可用的 PDF 链接")
            return

        searcher = self.ctx.model_searcher
        asset_kind = getattr(searcher, 'preview_kind', None)
        request_key = (id(searcher), asset_kind, model)
        if request_key in self._preview_requests:
            return
        self._preview_requests.add(request_key)
        self.download_btn.config(state="disabled")
        self.search_status_var.set(f"正在获取 {model}...")

        def run_download():
            try:
                def progress(pct):
                    self.ctx.post_to_ui(
                        lambda: self.search_status_var.set(f"服务器资料读取中: {pct:.1%}" if getattr(searcher, 'server_owned', False) else f"下载进度: {pct:.1%}")
                    )

                if getattr(searcher, 'server_owned', False):
                    searcher.fetch_preview(model, asset_kind, progress_callback=progress)
                else:
                    searcher.download_pdf(url, model, progress_callback=progress)
                self.ctx.post_to_ui(
                    lambda: self._on_download_success(model, url, show_success_popup) if (
                        self.ctx.model_searcher is searcher and self._get_selected_pdf()[0] == model
                        and getattr(searcher, 'preview_kind', None) == asset_kind) else None
                )
            except Exception as e:
                error = str(e)
                self.ctx.post_to_ui(lambda: self._on_download_failed(model, error) if self.ctx.model_searcher is searcher else None)
            finally:
                self.ctx.post_to_ui(lambda: self._preview_requests.discard(request_key))

        threading.Thread(target=run_download, daemon=True).start()

    def _on_download_success(self, model, url, show_success_popup=True):
        server_owned = getattr(self.ctx.model_searcher, 'server_owned', False)
        self.search_status_var.set(f"{'服务器资料已就绪' if server_owned else '下载成功'}: {model}")
        self.download_btn.config(state="normal")
        for child in self.search_results_tree.get_children():
            item = self.search_results_tree.item(child)
            if item["values"][0] == model:
                self.search_results_tree.item(child, values=(model, '服务器可用' if server_owned else "✅ 已缓存"))
                self.search_result_meta[child] = {"url": url, "local": self.ctx.model_searcher.get_local_path(model)}
                self.search_results_tree.selection_set(child)
                self.search_results_tree.focus(child)
                break
        self.external_open_btn.config(state="normal")
        self._load_pdf_preview(model, force_reload=True)
        if show_success_popup:
            messagebox.showinfo("成功", f"型号 {model} 的资料已按需获取" if server_owned else f"型号 {model} 的规格书已下载并缓存")

    def _on_download_failed(self, model, error_msg):
        server_owned = getattr(self.ctx.model_searcher, 'server_owned', False)
        self.search_status_var.set(f"{'资料读取失败' if server_owned else '下载失败'}: {model}")
        self.download_btn.config(state="normal")
        messagebox.showerror('资料读取失败' if server_owned else '下载失败', f"无法读取 {model} 的服务器资料: {error_msg}" if server_owned else f"无法下载 {model} 的规格书: {error_msg}")

    def _clear_search_preview(self, message="请选择型号并下载 PDF 后在这里预览"):
        self.search_preview_canvas.delete("all")
        self.search_preview_canvas.configure(scrollregion=(0, 0, 0, 0))
        self.search_preview_photo = None
        self.search_preview_photos = []
        self.preview_info_var.set(message)
        self.preview_zoom_in_btn.config(state="disabled")
        self.preview_zoom_out_btn.config(state="disabled")

    def _close_search_preview_document(self):
        if self.search_preview_doc is not None:
            try:
                self.search_preview_doc.close()
            except Exception:
                pass
        self.search_preview_doc = None
        self.search_preview_path = ""
        self.search_preview_model = ""
        self.search_preview_photo = None
        self.search_preview_photos = []

    def _load_pdf_preview(self, model, force_reload=False):
        searcher = self.ctx.model_searcher
        preview = getattr(searcher, 'get_preview_data', lambda model: None)(model) if getattr(searcher, 'server_owned', False) else None
        local_path = ('server:' + preview['sha256']) if preview else searcher.get_local_path(model)
        if not local_path:
            self._close_search_preview_document()
            self._clear_search_preview(
                '服务器暂无此型号的资料，请联系管理员补充或关联规格书' if getattr(self.ctx.model_searcher, 'server_owned', False)
                else "本地还没有 PDF，请先点击“下载并缓存”")
            return
        if fitz is None:
            self._clear_search_preview("当前环境未安装 PDF 预览库 PyMuPDF")
            return

        try:
            if force_reload or self.search_preview_path != local_path or self.search_preview_doc is None:
                self._close_search_preview_document()
                if preview:
                    filetype = {'application/pdf': 'pdf', 'image/png': 'png', 'image/jpeg': 'jpeg'}[preview['mime']]
                    self.search_preview_doc = fitz.open(stream=preview['data'], filetype=filetype)
                else:
                    self.search_preview_doc = fitz.open(local_path)
                self.search_preview_path = local_path
                self.search_preview_model = model
                self.search_zoom = 1.2
            self._render_search_preview()
        except Exception as e:
            self._close_search_preview_document()
            self._clear_search_preview(f"预览加载失败：{e}")

    def _render_search_preview(self):
        if self.search_preview_doc is None:
            self._clear_search_preview()
            return

        page_count = len(self.search_preview_doc)
        if page_count <= 0:
            self._clear_search_preview("PDF 没有可显示的页面")
            return

        self.search_preview_canvas.delete("all")
        self.search_preview_photos = []
        canvas_width = 0
        current_y = 0
        page_gap = 14
        matrix = fitz.Matrix(self.search_zoom, self.search_zoom)

        for page_index in range(page_count):
            page = self.search_preview_doc.load_page(page_index)
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            photo = ImageTk.PhotoImage(image)
            self.search_preview_photos.append(photo)
            self.search_preview_canvas.create_image(0, current_y, anchor="nw", image=photo)
            current_y += image.height + page_gap
            canvas_width = max(canvas_width, image.width)

        total_height = max(0, current_y - page_gap)
        self.search_preview_canvas.configure(scrollregion=(0, 0, canvas_width, total_height))
        self.search_preview_canvas.yview_moveto(0)
        self.preview_info_var.set(
            f"{self.search_preview_model} | 共 {page_count} 页 | 缩放 {self.search_zoom:.1f}x | 右侧可上下滚动查看整份 PDF"
        )

        self.preview_zoom_in_btn.config(state="normal")
        self.preview_zoom_out_btn.config(state="normal")

    def _change_preview_zoom(self, factor):
        if self.search_preview_doc is None:
            return
        self.search_zoom = max(0.5, min(3.0, self.search_zoom * factor))
        self._render_search_preview()
