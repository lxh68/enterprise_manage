from ui.components import Canvas, Toplevel
import json
import math
import os
import queue
import shutil
import sys
import threading
import time
import tkinter as tk
from copy import deepcopy
from tkinter import filedialog
from ui import feedback as messagebox
from ui import components as ttk

from version import APP_VERSION, RELEASE_NOTES

import customtkinter as ctk

from config import (
    DATA_DIR, CONFIG_FILE,
    FUMAMX_SHARED_CONFIG_FILE,
    ORDER_FILE, PRODUCTS_BACKEN_FILE,
    MODEL_INDEX_FILE, DATASHEET_DIR, DATASHEET_DIR_MEANWELL, DATASHEET_DIR_MORNSUN, BRANDS, DEFAULT_BRAND,
    BUNDLED_MODEL_INDEX_FILE, BUNDLED_PRODUCTS_BACKEN_FILE,
    CUFT_TO_CBM, DEFAULT_CONFIG, APP_ICON_ICO,
    load_user_settings, save_user_settings, sanitize_delivery_config,
)
from utils.data_handler import (
    load_json_data,
    save_json_data,
    normalize_banks_data,
    normalize_products_data,
)
from utils.calculations import normalize_packing_input, parse_packing_components, calculate_gross_weight_with_buffer, round_up_cbm, calculate_lcl_carton_adjustments
from utils.model_search import ModelSearcher
from utils.fumamx_client import FumamxClient
from utils.customer_cache import restore_customer_cache, customer_scope
from utils.fumamx_credentials import (
    load_app_secret,
    load_shared_fumamx_settings,
    save_shared_fumamx_settings,
    store_shared_app_secret,
)
from utils.customer_identity import normalize_customer_id
from utils.app_logger import get_logger
from utils.system_tray import SystemTray
from core.permissions import (
    PermissionChecker,
    TAB_CIPL,
    TAB_PI,
    TAB_QUOTE,
)
from ui.pi_tab_component import PITabComponent
from ui.cipl_tab_component import CIPLTabComponent
from ui.search_model_component import SearchModelComponent
from ui.calc_tab_component import CalcTabComponent
from ui.freight_order_component import FreightOrderComponent
from ui.quotation_tab_component import QuotationTabComponent
from ui.freight_rates_component import FreightRatesComponent
from ui.app_context import AppContext
from ui.input_undo import install_global_undo
from ui.dialogs import fit_toplevel_to_screen
from ui.fumamx_customer_adapter import (
    refresh_customers_async,
)


log = get_logger("main_window")


def _patch_ctk_scrollable_frame_mousewheel():
    """Guard customtkinter's global wheel handler against stale Tk widgets."""
    try:
        from customtkinter.windows.widgets.ctk_scrollable_frame import CTkScrollableFrame
    except Exception:
        return
    if getattr(CTkScrollableFrame, "_kulon_mousewheel_guarded", False):
        return

    def safe_check_if_master_is_canvas(self, widget):
        if widget == getattr(self, "_parent_canvas", None):
            return True
        try:
            master = getattr(widget, "master", None)
        except Exception:
            return False
        if master is not None:
            return safe_check_if_master_is_canvas(self, master)
        return False

    CTkScrollableFrame.check_if_master_is_canvas = safe_check_if_master_is_canvas
    CTkScrollableFrame._kulon_mousewheel_guarded = True


_patch_ctk_scrollable_frame_mousewheel()


# —— 工作台父 Tab 左侧竖排导航配色（与报关 Tab 统一）——
_WB_SIDE_BG = "#2f4a63"
_WB_SIDE_FG = "#f2f7fb"
_WB_SIDE_SUB = "#aebfd0"
_WB_ACTIVE_BG = "#ffffff"
_WB_ACTIVE_FG = "#1b4a73"
_WB_ACTIVE_SUB = "#6b7d8f"
_WB_ACCENT = "#1f9d57"
_WB_NAV_TITLE_FONT = ("Microsoft YaHei UI", 11, "bold")
_WB_NAV_SUB_FONT = ("Microsoft YaHei UI", 8)


def _ctx_prop(_name):
    """生成一对委托到 self.ctx.<_name> 的 getter/setter（P2-5：共享状态收口到 AppContext）。"""
    return property(lambda self: getattr(self.ctx, _name),
                    lambda self, v: setattr(self.ctx, _name, v))


class InvoiceApp:
    # —— 共享状态委托到 self.ctx（见 ui/app_context.py）。property 是 data descriptor，
    #    优先于实例 __dict__，现有 self.xxx 读写全部透明转发到 ctx，调用点无需改动。——
    current_user = _ctx_prop("current_user")
    perm = _ctx_prop("perm")
    clients_data = _ctx_prop("clients_data")
    banks_data = _ctx_prop("banks_data")
    products_data = _ctx_prop("products_data")
    config_data = _ctx_prop("config_data")
    dropdown_options = _ctx_prop("dropdown_options")
    model_searchers = _ctx_prop("model_searchers")
    model_searcher = _ctx_prop("model_searcher")
    current_brand = _ctx_prop("current_brand")
    output_dir = _ctx_prop("output_dir")
    template_max_product_rows = _ctx_prop("template_max_product_rows")
    extended_max_product_rows = _ctx_prop("extended_max_product_rows")

    def __init__(self, root, current_user=None):
        self.ctx = AppContext()  # 必须第一行：后续 self.<受管属性> 赋值要走 setter→ctx
        self.root = root
        self._tab_transition_after_id = None
        self._tab_transition_serial = 0
        self._initial_resize_after_id = None
        self._initial_resize_serial = 0
        self._quote_layout_after_id = None
        self._quote_layout_serial = 0
        self._ui_callback_queue = queue.Queue()
        self._ui_callback_poll_after_id = None
        self._ui_callback_dispatch_closed = False
        self.ctx.post_to_ui = self._post_to_ui
        install_global_undo(root)
        # 当前登录用户 + 权限检查器
        self.current_user = current_user or {}
        self.perm = PermissionChecker(self.current_user)
        self._request_relogin = False  # 用户点"登出"时置 True，main.py 会重新弹登录窗口
        self._request_restart = False  # 需要重建主窗口（主题/Tab 偏好）时置 True，main.py 复用当前用户重建
        # 标题加用户名
        title = "KULON Tool"
        if self.perm.display_name:
            role_tag = "管理员" if self.perm.is_admin else "员工"
            title = f"KULON Tool  -  {role_tag}: {self.perm.display_name}"
        if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
            from controlled.client import get_client
            get_client().set_reauth_callback(self._credentials_for_reauth)
            if os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server':
                title = title.replace('KULON Tool', f'Kulon Tool {APP_VERSION}', 1)
            else:
                title += ' — 受控服务测试版（独立数据）'
        self.root.title(title)
        # 主窗口允许自由缩放和最大化；各模块只参与首次打开尺寸计算。
        self.root.geometry("900x900")
        self.root.minsize(900, 600)
        self.root.resizable(True, True)
        self._initial_window_size_applied = False
        self.root.update_idletasks()
        # 每个 Tab 的建议初始尺寸；不会覆盖用户后续拖动或最大化后的尺寸。
        self.tab_window_sizes = {
            # 工作台基础宽度；需要双栏预览的模块可在 workbench_page_widths 单独覆盖。
            "工作台": (1330, 1250),
            "设置": (650, 780),
        }
        # 同时显示完整表单和 A4 预览的模块使用独立宽度。
        self.workbench_page_widths = {
            "邮件生成器": 1680,
            "报价单": 1680,
            "PI 形式发票": 1680,
            "CI & PL": 1680,
        }

        self._prepare_storage()
        self._load_runtime_data()
        self._close_behavior_options = (
            ("直接关闭程序", "exit"),
            ("最小化到系统托盘", "tray"),
        )
        configured_close_behavior = str(
            (self._user_settings or {}).get("close_behavior") or ""
        ).strip().casefold()
        valid_close_behaviors = {
            value for _label, value in self._close_behavior_options
        }
        self._close_behavior_configured = (
            configured_close_behavior in valid_close_behaviors
        )
        self._close_behavior = (
            configured_close_behavior
            if self._close_behavior_configured
            else "tray"
        )
        self._system_tray = None
        self._tray_hidden = False
        self._tray_watch_after_id = None
        self._closing = False
        self.output_dir_var = tk.StringVar(value=self.output_dir or "未设置（首次生成会提示选择）")
        self.pi_prefix_var = tk.StringVar()
        self.operator_name_var = tk.StringVar()
        self._suggestion_popups = {}
        self.selected_bank = None
        self.current_currency_symbol = "$"
        self.current_currency_code = "USD"
        self.total_amount_text = tk.StringVar(value="TOTAL AMOUNT (USD)")
        # 多品牌：每个品牌一个独立 searcher（独立缓存目录/索引），current_brand 指向当前激活的。
        searcher_class = ModelSearcher
        if (os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client'
                and os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server'):
            from utils.server_products import ServerModelSearcher
            searcher_class = ServerModelSearcher
        self.model_searchers = {
            b["key"]: searcher_class(brand=b["key"]) for b in BRANDS
        }
        self.current_brand = DEFAULT_BRAND
        self.model_searcher = self.model_searchers[self.current_brand]
        # One fixed-endpoint, read-only Fumamx client is shared by customer
        # refresh and product-image lookup. Product images are resolved by
        # billCode only; product/order listing APIs remain disabled.
        self.ctx.fumamx_client = FumamxClient(
            self.config_data.get("fumamx_api_settings", {})
        )
        self.root.protocol("WM_DELETE_WINDOW", self._close_application)
        # P2 深层注入试点：费率维护改为组合的独立组件（ctx+root 注入，不再继承）
        self.freight_rates_component = FreightRatesComponent(self.ctx, self.root)
        # PI 组件最先实例化：它定义 _show/_hide_suggestion_popup，
        # 后续各组件（Quotation/Calc/SearchModel）的 popup 回调均指向 PI 组件方法。
        # CI&PL 刷新由 PI 通过注入回调触发（lambda 延迟求值，cipl_component 此时尚未存在）。
        self.pi_component = PITabComponent(
            self.ctx, self.root,
            ensure_output_dir=self._ensure_output_dir_selected,
            load_order_log=self._load_order_log,
            refresh_cipl_order_list=lambda: getattr(
                getattr(self, "cipl_component", None),
                "refresh_order_list", lambda: None)(),
            output_dir_var=self.output_dir_var,
            change_output_dir=self.change_output_dir_action,
            reload_products_data=self.reload_products_data,
            refresh_all_client_dropdowns=self.refresh_all_client_dropdowns,
            load_pi_data_for_cipl=lambda e=None: getattr(
                getattr(self, "cipl_component", None),
                "load_pi_data_for_cipl", lambda e=None: None)(e),
            user_settings=self._user_settings,
        )
        # 报价单组件：注入两个建议下拉回调（来自 PI 组件）+ ensure_output_dir + 客户下拉刷新
        self.quotation_component = QuotationTabComponent(
            self.ctx, self.root,
            self.pi_component._show_suggestion_popup,
            self.pi_component._hide_suggestion_popup,
            self._ensure_output_dir_selected,
            refresh_all_client_dropdowns=self.refresh_all_client_dropdowns,
            user_settings=self._user_settings,
        )
        # 运费计算器：注入两个建议下拉回调（来自 PI 组件）
        self.calc_component = CalcTabComponent(
            self.ctx, self.root,
            self.pi_component._show_suggestion_popup,
            self.pi_component._hide_suggestion_popup)
        # 型号搜索/规格书预览；注入两个建议下拉回调（来自 PI 组件）。
        # 运行期状态（search_preview_*/search_zoom/search_result_meta/*_syncing 等）已迁入组件 __init__。
        self.search_model_component = SearchModelComponent(
            self.ctx, self.root,
            self.pi_component._show_suggestion_popup,
            self.pi_component._hide_suggestion_popup)
        # CI & PL 组件：注入读订单/计算装箱/确认输出目录/货币符号
        self.cipl_component = CIPLTabComponent(
            self.ctx, self.root,
            self._load_order_log,
            self._build_pl_rows,
            self._ensure_output_dir_selected,
            lambda: self.pi_component.current_currency_symbol,
            self._user_settings,
        )
        self.freight_order_component = FreightOrderComponent(
            self.ctx, self.root,
            get_creator_filter=lambda: "",
        )

        from ui.bug_report_component import BugReportComponent
        self.bug_report_component = BugReportComponent(self)
        self.create_widgets()
        self._poll_ui_callbacks()
        # ttk.Combobox 的类绑定 "TCombobox" tag 自带 <MouseWheel> →
        # ttk::combobox::Scroll，导致鼠标悬停在任意（未展开的）下拉框上滚轮
        # 就会循环切换它的值——按 bindtag 顺序(widget→TCombobox→toplevel→all)
        # 该类绑定还先于下面的守门/分发器执行，守不住。这里一处清空该类级
        # MouseWheel 绑定即全局禁掉“悬停换值”；展开态的列表滚动走 popdown 内
        # Listbox 的原生绑定，与此无关，不受影响。
        try:
            self.root.unbind_class("TCombobox", "<MouseWheel>")
        except Exception:
            pass
        # 前置滚轮守门：绑在 root 的 toplevel bindtag 上，按 Tk 的 bindtag
        # 优先级（widget→class→toplevel→all）它先于任何 "all" 级绑定执行
        # （含本类的全局分发器、以及 CTkScrollableFrame 自带的 _mouse_wheel_all）。
        # 任意 ttk.Combobox 下拉展开时，Tk 对其 popdown 窗口设 grab（路径含
        # "popdown"），此时 return "break" 吞掉滚轮，阻止整页滚动，避免下拉
        # 浮层与输入框错位“飘走”。一处覆盖全软件所有页（含报价单 CTk 页）。
        self.root.bind("<MouseWheel>", self._guard_dropdown_mousewheel, add="+")
        self.root.bind_all("<MouseWheel>", self._dispatch_global_mousewheel, add="+")
        self.root.bind("<Configure>", self._on_window_configure, add="+")
        self._configure_styles()
        self._apply_runtime_data_to_widgets()
        self.set_initial_dates()
        self._schedule_initial_resize(0)
        # 首次登录强制修改密码优先；否则弹启动提示（本次更新说明 + 使用前提醒）
        if self.current_user.get("must_change_password"):
            self.root.after(300, self._force_change_password_if_needed)
        else:
            self.root.after(200, self._show_startup_dialogs)
        if os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server':
            from ui.acquisition_reminder import AcquisitionReminder
            self.acquisition_reminder = AcquisitionReminder(self)

    def _post_to_ui(self, callback):
        """Queue a callback without entering Tcl from a background thread."""
        if not callable(callback) or getattr(
                self, "_ui_callback_dispatch_closed", False):
            return False
        callback_queue = getattr(self, "_ui_callback_queue", None)
        if callback_queue is None:
            return False
        callback_queue.put(callback)
        return True

    def _poll_ui_callbacks(self):
        """Drain worker results on the Tk owner thread and reschedule polling."""
        self._ui_callback_poll_after_id = None
        if getattr(self, "_ui_callback_dispatch_closed", False):
            return
        callback_queue = getattr(self, "_ui_callback_queue", None)
        if callback_queue is None:
            return

        for _ in range(100):
            try:
                callback = callback_queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except (RuntimeError, tk.TclError):
                log.debug("Discarding stale background UI callback", exc_info=True)
            except Exception:
                log.exception("Background UI callback failed")

        try:
            self._ui_callback_poll_after_id = self.root.after(
                25, self._poll_ui_callbacks
            )
        except (RuntimeError, tk.TclError):
            self._ui_callback_poll_after_id = None

    def _credentials_for_reauth(self):
        """Provide the already in-memory login credentials for transparent recovery.

        No password is read from disk or written to a new file here. This is the
        same value the login window keeps only while the application is running.
        """
        if getattr(self, '_closing', False) or getattr(self, '_request_relogin', False):
            return None
        user = self.current_user or {}
        username = str(user.get('username') or '').strip()
        password = str(user.get('_login_password') or '')
        if not username or not password:
            return None
        return username, password

    def _clear_client_reauth_callback(self):
        if os.environ.get('KULONTOOL_CONTROLLED_ROLE') != 'client':
            return
        try:
            from controlled.client import get_client
            get_client().set_reauth_callback(None)
        except Exception:
            log.exception('Clearing session recovery callback failed')

    def _force_change_password_if_needed(self):
        """首次登录后强制弹出修改密码对话框，未修改则关闭程序"""
        from ui.password_dialogs import force_change_password_dialog
        ok = force_change_password_dialog(
            self.root,
            self.current_user.get("username", ""),
            self.current_user.get("display_name", ""),
            self.current_user.get("_login_password", ""),
            on_changed=self._remember_current_login_password,
        )
        if not ok:
            # 用户取消 → 关闭主窗口
            self._cancel_tab_lifecycle_jobs()
            self.root.destroy()
            return
        # 改密后回到登录页，避免主窗口继续保留旧账号状态。
        self._request_relogin = True
        self._close_application()

    def _on_window_configure(self, event=None):
        """Hide suggestion popups when the main window moves or resizes.
        只处理根窗口自身的 Configure 事件，忽略子控件传播上来的事件，
        避免输入搜索时子控件 Configure 把弹窗意外隐藏。"""
        if event and event.widget is not self.root:
            return
        self._hide_suggestion_popups()

    def _hide_suggestion_popups(self):
        """Withdraw custom Combobox suggestion windows before page changes."""
        for popup in getattr(getattr(self, "pi_component", None), "_suggestion_popups", {}).values():
            try:
                popup[0].withdraw()
            except (AttributeError, RuntimeError, tk.TclError):
                pass

    def _get_dropdown_options(self):
        config_options = self.config_data.get("dropdown_options", {})
        if not isinstance(config_options, dict):
            config_options = {}

        default_options = DEFAULT_CONFIG.get("dropdown_options", {})

        def get_list(key, fallback=None):
            raw = config_options.get(key, fallback if fallback is not None else default_options.get(key, []))
            if not isinstance(raw, list):
                raw = fallback if fallback is not None else default_options.get(key, [])
            return list(raw)

        return {
            "kulon_attn": get_list("kulon_attn"),
            "payment_terms": get_list("payment_terms"),
            "price_terms": get_list("price_terms"),
            "lead_times": get_list("lead_times"),
            "shipping_methods": get_list("shipping_methods"),
        }

    def _load_runtime_data(self):
        # Load company packing policy once per login/reload, never once per row.
        if self.perm.can_any('tab.quote', 'tab.pi', 'tab.cipl', 'tab.calc', 'freight.edit_rates'):
            from utils.freight_rates import load_rates
            load_rates()
        self.config_data = self._merge_defaults(
            sanitize_delivery_config(load_json_data(CONFIG_FILE, DEFAULT_CONFIG)),
            DEFAULT_CONFIG,
        )
        # Fumamx credentials are shared between employee computers.  The
        # T-drive record is authoritative when present; the local config file
        # remains only as a compatibility fallback for older single-PC data.
        from controlled.client import RemoteError
        try:
            shared_fumamx = load_shared_fumamx_settings()
        except RemoteError:
            # CRM is optional at startup. Never reuse an enabled fallback
            # when the server cannot confirm the integration's settings.
            log.warning("无法读取服务端孚盟设置，本次按停用状态启动工作台")
            shared_fumamx = {"enabled": False, "app_id": ""}
        if isinstance(shared_fumamx, dict):
            self.config_data["fumamx_api_settings"] = shared_fumamx
        # Only a scoped Fumamx snapshot may be restored. Never import or migrate
        # the legacy local customer master (clients.json).
        restore_customer_cache(self.ctx)
        catalog_allowed = self.perm.can_any('tab.quote', 'tab.pi', 'tab.cipl', 'tab.calc', 'tab.search',
                                            'product.modify', 'product.add_packing')
        self.products_data = normalize_products_data(
            load_json_data(PRODUCTS_BACKEN_FILE, {"products": []}) if catalog_allowed else {"products": []},
            normalize_packing_input,
        )
        self.banks_data = normalize_banks_data({
            "banks": self.config_data.get("banks", [])
        })

        if not isinstance(self.config_data.get("dropdown_options"), dict):
            self.config_data["dropdown_options"] = deepcopy(DEFAULT_CONFIG.get("dropdown_options", {}))

        self.dropdown_options = self._get_dropdown_options()
        template_settings = self.config_data.get("template_settings", {}) or {}
        self.template_max_product_rows = template_settings.get("max_product_rows", 5)
        self.extended_max_product_rows = template_settings.get("extended_max_product_rows", 200)

        # 个人设置从本地文件读取（每位用户独立），优先于共享 config.json
        self._user_settings = load_user_settings()
        self.output_dir = self._user_settings.get("output_dir", "") or ""
        # 将本地个人的 invoice_settings 合入内存（供 _apply_runtime_data_to_widgets 使用）
        local_inv = self._user_settings.get("invoice_settings", {})
        if local_inv:
            self.config_data.setdefault("invoice_settings", {}).update(local_inv)
        # 本地主题覆盖
        local_theme = self._user_settings.get("theme_settings")
        if local_theme:
            self.config_data["theme_settings"] = local_theme

        if getattr(self.ctx, "fumamx_client", None) is not None:
            self.ctx.fumamx_client.reload_settings(
                self.config_data.get("fumamx_api_settings", {})
            )

    def reload_products_data(self):
        # 服务端版通过受控接口刷新产品主数据；不读取孚盟商品/订单或本机副本。
        self.products_data = normalize_products_data(
            load_json_data(PRODUCTS_BACKEN_FILE, {"products": []}),
            normalize_packing_input,
        )

    def _apply_runtime_data_to_widgets(self):
        self.output_dir_var.set(self.output_dir or "未设置（首次生成会提示选择）")
        invoice_settings = self.config_data.get("invoice_settings", {})
        self.pi_prefix_var.set(invoice_settings.get("invoice_prefix", "KL"))
        self.operator_name_var.set(invoice_settings.get("operator_name", ""))

        self.update_client_dropdown()
        self.update_bank_dropdown()
        # 同步报价单 Tab 的客户下拉（如果已构建）
        if hasattr(self, "quotation_component"):
            self.quotation_component._update_quote_client_dropdown()

        # PI / CI&PL 标签页按权限构建，无权限的账号（如纯物流/财务）下这些控件不存在
        if hasattr(self, "payment_terms"):
            self.payment_terms["values"] = self.dropdown_options.get("payment_terms", [])
            self.price_term["values"] = self.dropdown_options.get("price_terms", [])
            self.lead_time["values"] = self.dropdown_options.get("lead_times", [])
            self.shipping_method["values"] = self.dropdown_options.get("shipping_methods", [])
        if hasattr(self, "cipl_shipping_method"):
            self.cipl_shipping_method["values"] = self.dropdown_options.get("shipping_methods", [])

        # kulon_attn 由 _build_kulon_attn_options() 管理（基于 assigned_operators）

        if hasattr(self, "quotation_component"):
            self.quotation_component._apply_quotation_defaults()

    def _configure_styles(self):
        # 深色 ttk 样式已在 main.py 启动时通过 ui.theme_setup.configure_ttk_dark_style 统一配置
        # 这里保留为空，避免覆盖深色主题的 Tab 样式
        pass

    def _prepare_storage(self):
        if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
            # The service owns all shared-data initialization. Only public model
            # indexes and disposable desktop caches are seeded locally.
            os.makedirs(DATA_DIR, exist_ok=True)
            if os.environ.get('KULONTOOL_CLIENT_EDITION') != 'server':
                self._seed_json_if_needed(MODEL_INDEX_FILE, BUNDLED_MODEL_INDEX_FILE, {})
            return
        os.makedirs(DATA_DIR, exist_ok=True)
        if not os.path.exists(CONFIG_FILE):
            save_json_data(
                CONFIG_FILE,
                sanitize_delivery_config(deepcopy(DEFAULT_CONFIG)),
            )
        # Public manufacturer indexes and the static product master are bundled.
        # Customer, quotation, PI, CI&PL and order history files are never
        # seeded or migrated.
        self._seed_json_if_needed(MODEL_INDEX_FILE, BUNDLED_MODEL_INDEX_FILE, {})
        self._seed_json_if_needed(
            PRODUCTS_BACKEN_FILE,
            BUNDLED_PRODUCTS_BACKEN_FILE,
            {"products": []},
        )

    def _seed_json_if_needed(self, target_file, bundled_file, default_data):
        if os.path.exists(target_file):
            return
        if os.path.exists(bundled_file):
            try:
                if os.path.abspath(bundled_file) == os.path.abspath(target_file):
                    return
                shutil.copyfile(bundled_file, target_file)
                return
            except OSError:
                pass
        save_json_data(target_file, default_data)

    def _merge_defaults(self, current, defaults):
        if isinstance(defaults, dict):
            if not isinstance(current, dict):
                current = {}
            merged = dict(current)
            for key, default_val in defaults.items():
                merged[key] = self._merge_defaults(merged.get(key), default_val)
            return merged
        if isinstance(defaults, list):
            return current if isinstance(current, list) else deepcopy(defaults)
        return current if current is not None else defaults

    # ---- 个人 Tab 偏好（显示/隐藏 + 排序，纯个人偏好，不影响权限）----
    # 设置和 BUG 提交 Tab 永不可隐藏，确保个人设置和问题反馈入口始终可达。
    HIDEABLE_TABS = []
    # 交付版只保留工作台、运费报价和设置。
    DEFAULT_TAB_ORDER = ["工作台", "运费报价", "设置", "BUG 提交"]
    # 一级 Tab 图标（图标+文字样式）。图标只用于显示，逻辑标签仍为纯文字，
    # 比对一律走 _current_tab_label()，不受图标前缀影响。
    TAB_ICONS = {"工作台": "\U0001F3E0", "运费报价": "\U0001F4E6", "设置": "\u2699", "BUG 提交": "\U0001F41E"}

    def _has_workbench_access(self):
        if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
            from controlled.client import get_client
            catalog = get_client().module_catalog
            if catalog is not None:
                return any(row['status'] == 'enabled' and not row.get('unavailable_reason')
                           for row in catalog.get('modules', []))
        from core.module_catalog import REGISTRY
        permissions = {module['permission'] for module in REGISTRY.values() if module['permission']}
        return any(self._can_workbench_module(permission) for permission in permissions)

    def _can_workbench_module(self, permission_key):
        """兼容旧员工权限：有模块内按钮权限时，也允许进入对应工作台模块。"""
        if self.perm.can(permission_key):
            return True
        if self.perm.user.get('department_managed') is True:
            return False
        from core.permissions import (
            TAB_QUOTE, TAB_PI, TAB_CIPL, TAB_CALC, TAB_SEARCH,
            QUOTE_GENERATE, QUOTE_EXPORT_PDF, QUOTE_BULK_IMPORT, QUOTE_CONVERT_TO_PI,
            PI_GENERATE, PI_CHANGE_OUTPUT,
            CLIENT_IMPORT_PI, CLIENT_IMPORT_QUOTE, CLIENT_SAVE_LOCAL,
            CIPL_GENERATE,
            FREIGHT_INQUIRY, FREIGHT_VIEW_ALL, FREIGHT_FILL_QUOTE,
            SEARCH_DOWNLOAD_PDF, SEARCH_REFRESH_CATALOG,
        )
        implied = {
            TAB_QUOTE: (QUOTE_GENERATE, QUOTE_EXPORT_PDF, QUOTE_BULK_IMPORT, QUOTE_CONVERT_TO_PI),
            TAB_PI: (PI_GENERATE, PI_CHANGE_OUTPUT, CLIENT_IMPORT_PI, CLIENT_IMPORT_QUOTE,
                     CLIENT_SAVE_LOCAL),
            TAB_CIPL: (CIPL_GENERATE,),
            TAB_CALC: (FREIGHT_INQUIRY, FREIGHT_VIEW_ALL, FREIGHT_FILL_QUOTE),
            TAB_SEARCH: (SEARCH_DOWNLOAD_PDF, SEARCH_REFRESH_CATALOG),
        }
        return self.perm.can_any(*implied.get(permission_key, ()))

    def _all_tab_specs(self):
        """返回全部 Tab 规格：(标签, 权限常量, 实例属性名, 构建方法)，按默认顺序。
        「工作台」根据已开放的功能模块显示。"""
        from core.permissions import TAB_SETTINGS
        return [
            ("工作台", None, "workbench_tab", self._setup_workbench_tab),
            ("运费报价", None, "freight_order_tab", self.freight_order_component.setup),
            ("设置", TAB_SETTINGS, "settings_tab", self._setup_settings_tab),
            ("BUG 提交", None, "bug_report_tab", self.bug_report_component.setup),
        ]

    def _permitted_tab_labels(self):
        """当前用户有权限的 Tab 标签（按默认顺序）。"""
        out = []
        for (label, perm, _, _) in self._all_tab_specs():
            if label == "工作台":
                if (os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server'
                        or self._has_workbench_access()):
                    out.append(label)
            elif label == "运费报价":
                if (self.perm.user.get('department_managed') is not True
                        or self.perm.can_any('freight.inquiry', 'freight.fill_quote')):
                    out.append(label)
            elif label == 'BUG 提交' or self.perm.can(perm):
                out.append(label)
        return out

    def _get_hidden_tabs(self):
        """读取本地个人偏好里被隐藏的 Tab 标签列表（仅作用于可隐藏的 Tab）"""
        hidden = (self._user_settings or {}).get("hidden_tabs", [])
        if not isinstance(hidden, list):
            return []
        return [t for t in hidden if t in self.HIDEABLE_TABS]

    def _is_tab_hidden(self, label):
        return label in self._get_hidden_tabs()

    def _get_tab_order(self):
        """返回当前用户有权限的 Tab 的显示顺序（已合并个人偏好 tab_order）。
        未在偏好里出现的（如新增 Tab）按其默认相对位置插回，而非一律追加到末尾，
        否则新增的 Tab（如「报关」）会排到旧偏好里已有的「单据中心」之后。"""
        allowed = self._permitted_tab_labels()  # 默认顺序
        default_index = {label: i for i, label in enumerate(allowed)}
        saved = (self._user_settings or {}).get("tab_order", [])
        if not isinstance(saved, list):
            saved = []
        ordered = [t for t in saved if t in allowed]
        # 把个人偏好里没有的 Tab 按默认顺序插回它应处的位置（找到第一个默认序号更大的
        # 已排序项，插在它前面），保证新增 Tab 出现在自然位置而不是被甩到最后。
        for label in allowed:
            if label in ordered:
                continue
            di = default_index[label]
            pos = len(ordered)
            for k, existing in enumerate(ordered):
                if default_index.get(existing, -1) > di:
                    pos = k
                    break
            ordered.insert(pos, label)
        # 「工作台」恒为第一项；设置与 BUG 提交恒为最后两项，且 BUG 提交固定在
        # 设置右侧。旧版个人排序里没有 BUG 提交时也能自然迁移到正确位置。
        if "工作台" in ordered:
            ordered = ["工作台"] + [t for t in ordered if t != "工作台"]
        tail = [label for label in ("设置", "BUG 提交") if label in ordered]
        ordered = [label for label in ordered if label not in tail] + tail
        return ordered

    def _move_tab_order(self, delta):
        """在「设置」的 Tab 顺序列表里上移(-1)/下移(+1)当前选中项。"""
        lb = getattr(self, "_tab_order_listbox", None)
        if lb is None:
            return
        sel = lb.curselection()
        if not sel:
            return
        i = sel[0]
        j = i + delta
        if j < 0 or j >= lb.size():
            return
        label = lb.get(i)
        fixed_tabs = {"设置", "BUG 提交"}
        if label in fixed_tabs or lb.get(j) in fixed_tabs:
            return
        lb.delete(i)
        lb.insert(j, label)
        lb.selection_clear(0, tk.END)
        lb.selection_set(j)
        lb.activate(j)
        lb.see(j)

    def create_widgets(self):
        self.notebook = ttk.Notebook(self.root, style="Main.TNotebook")
        self.notebook.pack(fill="both", expand=True, padx=5, pady=5)

        # 1) 先为“有权限”的每个 Tab 构建 Frame 并初始化内容（即使被个人偏好隐藏也构建，
        #    这样其它启动逻辑引用各 Tab 内的控件时不会因缺失而报错）。
        specs = {label: (perm, attr, setup) for (label, perm, attr, setup) in self._all_tab_specs()}
        self._tab_frames = {}
        for label in self._permitted_tab_labels():
            _perm, attr, setup = specs[label]
            frame = ttk.Frame(self.notebook)
            setattr(self, attr, frame)
            self._tab_frames[label] = frame
            setup(frame)

        # 2) 按个人排序偏好，把“未隐藏”的 Tab 依次加入 notebook（设置 Tab 永远显示）。
        hidden = set(self._get_hidden_tabs())
        for label in self._get_tab_order():
            if label == "设置" or label not in hidden:
                self.notebook.add(self._tab_frames[label],
                                  text=self._tab_display_text(label))

        self._catalog_refresh_button = None
        if "工作台" in self._tab_frames:
            self._create_catalog_refresh_button()

        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self._on_tab_changed(None)

    def _tab_display_text(self, label):
        """一级 Tab 的显示文字 = 图标 + 文字（图标缺省时退化为纯文字）。"""
        icon = self.TAB_ICONS.get(label, "")
        return "{}  {}".format(icon, label) if icon else label

    def _current_tab_label(self):
        """返回当前选中一级 Tab 的逻辑标签（纯文字，不含图标）。
        以 Frame 句柄反查，最稳妥；查不到再按图标前缀剥离回退。"""
        try:
            sel = self.notebook.select()
        except (AttributeError, RuntimeError, tk.TclError):
            return ""
        if not sel:
            return ""
        for label, frame in (getattr(self, "_tab_frames", {}) or {}).items():
            if str(frame) == str(sel):
                return label
        try:
            text = self.notebook.tab(sel, "text")
        except (RuntimeError, tk.TclError):
            return ""
        for label, icon in self.TAB_ICONS.items():
            if icon and text.strip().startswith(icon):
                return label
        return text.strip()

    def _on_tab_changed(self, event):
        # Notebook 在初始化、个人 Tab 偏好重建、窗口关闭阶段也可能发出
        # <<NotebookTabChanged>>；所有访问都放到一条可取消的主线程回调里。
        tab_text = self._current_tab_label()
        if not tab_text:
            return
        if tab_text == "BUG 提交":
            previous = getattr(self, "_last_non_bug_tab_label", "")
            if previous == '工作台':
                titles = getattr(self, '_wb_titles', [])
                index = getattr(self, '_wb_current_idx', 0)
                if 0 <= index < len(titles): previous = titles[index]
            component = getattr(self, "bug_report_component", None)
            if component is not None:
                component.set_default_module(previous)
        else:
            self._last_non_bug_tab_label = tab_text
        self._hide_suggestion_popups()
        self._position_catalog_refresh_button()
        if tab_text != "工作台":
            self._hide_active_workbench_page()
        workbench_idx = (
            getattr(self, "_wb_current_idx", 0) if tab_text == "工作台" else None
        )
        self._schedule_tab_transition(10, tab_text, workbench_idx)

    def _schedule_lifecycle_job(
            self, after_attr, serial_attr, delay_ms, callback, context):
        """Schedule one guarded Tk callback without sharing another job's slot."""
        root = getattr(self, "root", None)
        if root is None:
            return
        old_job = getattr(self, after_attr, None)
        if old_job is not None:
            try:
                root.after_cancel(old_job)
            except (RuntimeError, tk.TclError):
                pass
        setattr(self, after_attr, None)
        serial = getattr(self, serial_attr, 0) + 1
        setattr(self, serial_attr, serial)
        job_id = None

        def run():
            if (
                    serial != getattr(self, serial_attr, 0)
                    or getattr(self, after_attr, None) != job_id
            ):
                return
            setattr(self, after_attr, None)
            try:
                if not root.winfo_exists():
                    return
            except (RuntimeError, tk.TclError):
                return
            try:
                callback()
            except (RuntimeError, tk.TclError):
                log.debug("Ignoring stale %s callback", context, exc_info=True)
            except Exception:
                log.exception("%s callback failed", context)

        try:
            job_id = root.after(max(0, int(delay_ms)), run)
            setattr(self, after_attr, job_id)
        except (RuntimeError, tk.TclError):
            setattr(self, after_attr, None)

    def _schedule_tab_transition(self, delay_ms, tab_text, workbench_idx=None):
        self._schedule_lifecycle_job(
            "_tab_transition_after_id",
            "_tab_transition_serial",
            delay_ms,
            lambda: self._run_tab_transition(tab_text, workbench_idx),
            "tab transition",
        )

    def _schedule_initial_resize(self, delay_ms):
        self._schedule_lifecycle_job(
            "_initial_resize_after_id",
            "_initial_resize_serial",
            delay_ms,
            self._resize_window_for_current_tab,
            "initial window resize",
        )

    def _schedule_quote_layout(self, delay_ms, workbench_idx):
        def apply_if_current():
            if not self._workbench_page_is_current(workbench_idx):
                return
            titles = getattr(self, "_wb_titles", None) or []
            if workbench_idx >= len(titles) or titles[workbench_idx] != "报价单":
                return
            self._fix_quote_scrollframe_width()

        self._schedule_lifecycle_job(
            "_quote_layout_after_id",
            "_quote_layout_serial",
            delay_ms,
            apply_if_current,
            "quotation layout",
        )

    def _cancel_tab_lifecycle_jobs(self):
        root = getattr(self, "root", None)
        for after_attr, serial_attr in (
                ("_tab_transition_after_id", "_tab_transition_serial"),
                ("_initial_resize_after_id", "_initial_resize_serial"),
                ("_quote_layout_after_id", "_quote_layout_serial")):
            setattr(self, serial_attr, getattr(self, serial_attr, 0) + 1)
            job_id = getattr(self, after_attr, None)
            if root is not None and job_id is not None:
                try:
                    root.after_cancel(job_id)
                except (RuntimeError, tk.TclError):
                    pass
            setattr(self, after_attr, None)
        self._ui_callback_dispatch_closed = True
        ui_job = getattr(self, "_ui_callback_poll_after_id", None)
        if root is not None and ui_job is not None:
            try:
                root.after_cancel(ui_job)
            except (RuntimeError, tk.TclError):
                pass
        self._ui_callback_poll_after_id = None
        callback_queue = getattr(self, "_ui_callback_queue", None)
        if callback_queue is not None:
            while True:
                try:
                    callback_queue.get_nowait()
                except queue.Empty:
                    break

    def _run_tab_transition(self, expected_tab=None, expected_workbench_idx=None):
        try:
            tab_text = self._current_tab_label()
        except (RuntimeError, tk.TclError):
            return
        if expected_tab is not None and tab_text != expected_tab:
            return
        self._resize_window_for_current_tab()
        if tab_text == "工作台":
            idx = (
                getattr(self, "_wb_current_idx", 0)
                if expected_workbench_idx is None
                else expected_workbench_idx
            )
            # Leaving the workbench grid-removes its current page (including
            # native views). Restore the same frame before invoking on_show;
            # catalog refresh is independent and may be offline/unchanged.
            if idx != getattr(self, '_wb_current_idx', 0):
                return
            self._show_workbench_page(idx)

    def _resize_window_for_current_tab(self):
        # 只在程序首次显示内容时给出建议尺寸。用户调整宽度、最大化或切换
        # 模块后不再调用 geometry()，避免窗口被强制缩回。
        if getattr(self, "_initial_window_size_applied", False):
            return
        try:
            if self.root.state() == "zoomed":
                self._initial_window_size_applied = True
                return
        except Exception:
            pass

        try:
            selected_tab = self.notebook.select()
        except (AttributeError, RuntimeError, tk.TclError):
            return
        if not selected_tab:
            return

        tab_text = self._current_tab_label()
        default_width, default_height = self.tab_window_sizes.get(tab_text, (1150, 950))
        if tab_text == "工作台":
            idx = getattr(self, "_wb_current_idx", 0)
            titles = getattr(self, "_wb_titles", [])
            if 0 <= idx < len(titles):
                default_width = self.workbench_page_widths.get(titles[idx], default_width)
        try:
            screen_width = self.root.winfo_screenwidth()
            screen_height = self.root.winfo_screenheight()
        except (RuntimeError, tk.TclError):
            return

        # 建议尺寸受当前屏幕限制，保证首次打开时不会超出桌面。
        width = max(400, min(default_width, screen_width - 40))
        cur_h = self.root.winfo_height()
        base_h = cur_h if cur_h > 100 else default_height
        height = max(400, min(base_h, screen_height - 80))

        try:
            current_x = max(self.root.winfo_x(), 0)
            current_y = max(self.root.winfo_y(), 0)
            cur_w = self.root.winfo_width()
        except (RuntimeError, tk.TclError):
            return
        max_x = max(0, screen_width - width)
        max_y = max(0, screen_height - height - 40)
        x = min(current_x, max_x)
        y = min(current_y, max_y)

        self._initial_window_size_applied = True
        try:
            if abs(cur_w - width) > 2:
                self.root.geometry(f"{width}x{height}+{x}+{y}")
            elif abs(current_x - x) > 2 or abs(current_y - y) > 2:
                # 宽度一样但位置需要调整（防止窗口飘出屏幕）
                self.root.geometry(f"+{x}+{y}")
        except (RuntimeError, tk.TclError):
            return
        if tab_text == "工作台":
            idx = getattr(self, "_wb_current_idx", 0)
            titles = getattr(self, "_wb_titles", None) or []
            if 0 <= idx < len(titles) and titles[idx] == "报价单":
                self._schedule_quote_layout(150, idx)

    def _fix_quote_scrollframe_width(self):
        """强制报价单滚动区内框宽度 = 画布可视宽度，修复首帧「选择客户」右侧按钮被挤出。"""
        canvas = getattr(self, "quote_canvas", None)
        if canvas is None:
            return
        try:
            # 不调 update_idletasks()——那会触发全量重绘，每次切换报价单 Tab 都卡 800ms+。
            # 直接读已知宽度；首帧 winfo_width 可能返回 1（未完成布局），跳过即可，
            # resize 事件会自动触发 itemconfig 完成修正。
            w = canvas.winfo_width()
            if w <= 1:
                return
            for item in canvas.find_all():
                if canvas.type(item) == "window":
                    inner = canvas.nametowidget(canvas.itemcget(item,'window'))
                    canvas.itemconfigure(item, width=max(w,inner.winfo_reqwidth()))
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 工作台父 Tab：左侧竖排二级导航 + 右侧堆叠单页（仿报关 Tab）
    # 收纳 报价单 / PI / CI&PL / 运费计算器 / 搜索型号；各模块功能内容不变。
    # ------------------------------------------------------------------
    _WB_CIRCLED = "①②③④⑤⑥⑦"

    # —— P2 深层注入试点：费率维护已抽成独立组件 self.freight_rates_component。
    #    这两个 shim 让 workbench 模块表与鼠标滚轮分发(getattr(self,"_fr_canvas"))零改动。——
    def _setup_freight_rates_tab(self, parent):
        self.freight_rates_component.setup(parent)
        self._fr_canvas = self.freight_rates_component._fr_canvas  # 桥接给滚轮分发

    def _setup_pi_tab(self, parent):
        self.pi_component.setup(parent)
        self.canvas = self.pi_component.canvas  # 桥接给滚轮分发（workbench 注册的 "canvas"）
        self.pi_component.update_client_dropdown()
        self.pi_component.update_bank_dropdown()
        self.pi_component.set_initial_dates()

    # PI 组件方法代理（原通过 PITabMixin 继承拿到，现在 InvoiceApp 无继承，需显式委托）
    def update_client_dropdown(self):
        if hasattr(self, "pi_component"):
            self.pi_component.update_client_dropdown()

    def update_bank_dropdown(self):
        if hasattr(self, "pi_component"):
            self.pi_component.update_bank_dropdown()

    def set_initial_dates(self):
        if hasattr(self, "pi_component"):
            self.pi_component.set_initial_dates()

    def _setup_quotation_tab(self, parent):
        self.quotation_component.setup(parent)
        self.quote_canvas = self.quotation_component.quote_canvas  # 桥接给滚轮分发
        self.quotation_component._update_quote_client_dropdown()
        self.quotation_component._apply_quotation_defaults()

    def _setup_calc_tab(self, parent):
        self.calc_component.setup(parent)
        self._calc_canvas = self.calc_component._calc_canvas  # 桥接给滚轮分发

    def _setup_cipl_tab(self, parent):
        self.cipl_component.setup(parent)
        self.cipl_canvas = self.cipl_component.cipl_canvas  # 桥接给滚轮分发

    def _workbench_onshow_freight_rates(self):
        self.freight_rates_component.on_show()

    def _setup_workbench_tab(self, parent):
        self._configure_workbench_palette()
        from core.permissions import (TAB_QUOTE, TAB_PI, TAB_CIPL, TAB_CALC,
                                       TAB_SEARCH, TAB_EMAIL, TAB_MARKETING, TAB_PRIVATE_DEVELOPMENT, FREIGHT_EDIT_RATES)
        from ui.email_tab_component import EmailTabComponent
        self.email_component = EmailTabComponent(self)
        from ui.marketing_tab_component import MarketingTabComponent
        self.marketing_component = MarketingTabComponent(self)
        from ui.private_development_component import PrivateDevelopmentComponent
        self.private_development_component = PrivateDevelopmentComponent(self)
        from ui.bulletin_component import BulletinComponent
        self.bulletin_component = BulletinComponent(self)
        from ui.procurement_component import ProcurementComponent
        from modules.procurement.domain import PAGES as PROCUREMENT_PAGES
        self.procurement_components = {page: ProcurementComponent(self, page) for page in PROCUREMENT_PAGES}
        from ui.opportunity_component import OpportunityComponent
        self.opportunity_follow_component = OpportunityComponent(self, 'follow')
        self.opportunity_customers_component = OpportunityComponent(self, 'customers')
        from ui.logistics_component import LogisticsComponent
        from modules.logistics.domain import PAGES as LOGISTICS_PAGES
        self.logistics_components = {page: LogisticsComponent(self, page) for page in LOGISTICS_PAGES}
        from ui.module_registry import workbench_specs
        self._wb_module_specs = workbench_specs(self)

        body = ttk.Frame(parent)
        body.pack(fill="both", expand=True)

        side = tk.Frame(body, bg=_WB_SIDE_BG, width=225)
        self._wb_sidebar = side
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        scroll = tk.Scrollbar(side, orient='vertical')
        scroll.pack(side='right', fill='y')
        navigation = tk.Canvas(side, bg=_WB_SIDE_BG, highlightthickness=0, width=205,
                               yscrollcommand=scroll.set)
        navigation.pack(side='left', fill='both', expand=True)
        scroll.configure(command=navigation.yview)
        content = tk.Frame(navigation, bg=_WB_SIDE_BG)
        window = navigation.create_window((0, 0), window=content, anchor='nw')
        content.bind('<Configure>', lambda _e: navigation.configure(scrollregion=navigation.bbox('all')))
        navigation.bind('<Configure>', lambda e: navigation.itemconfigure(window, width=e.width))
        self._wb_sidebar_canvas = navigation
        self._wb_sidebar_content = content
        self._wb_groups = {}
        self._wb_page_groups = []
        for widget in (navigation, content):
            widget.bind('<MouseWheel>', self._workbench_nav_wheel)

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)
        self._wb_right = right
        self._wb_catalog_notice = ttk.Label(right, text='', foreground='#A65A00', padding=8)
        self._wb_catalog_notice.grid(row=0, column=0, sticky='ew')
        self._wb_placeholder = ttk.Frame(right)
        self._wb_placeholder.grid(row=1, column=0, sticky='nsew')
        self._wb_placeholder_label = ttk.Label(self._wb_placeholder, text='正在获取功能目录…',
            font=('Microsoft YaHei UI', 18), anchor='center', justify='center', wraplength=600)
        self._wb_placeholder_label.pack(fill='both', expand=True, padx=24, pady=24)

        self._wb_nav = []
        self._wb_pages = []
        self._wb_onshow = []
        self._wb_canvas_attr = []
        self._wb_titles = []
        self._wb_current_idx = 0

        self._wb_module_ids = []
        self._wb_initialized = []
        self._wb_catalog = None
        self._catalog_poll_busy = False
        self._catalog_manual_refresh = False
        self._catalog_manual_started_at = 0.0
        self._catalog_refresh_loading = False
        self._catalog_spinner_step = 0
        self._catalog_spinner_after = None
        self._catalog_finish_after = None
        if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
            from controlled.client import get_client
            cached = getattr(get_client(), 'module_catalog', None)
            if cached:
                self._apply_workbench_catalog(cached)
            else:
                self._wb_placeholder_label.configure(text='正在连接服务端功能目录；若长期未加载，请先升级服务端。')
            self._catalog_after = self.root.after(1000, self._poll_workbench_catalog)
        else:
            self._apply_workbench_catalog(self._local_workbench_catalog())

    _CATALOG_REFRESH_MIN_LOADING_MS = 350

    def _local_workbench_catalog(self):
        from core.module_catalog import defaults, client_menu
        document = defaults()
        for item in document['modules']:
            item['min_client_version'] = '0.0.0'
        return client_menu(document, self.current_user, APP_VERSION, self._can_workbench_module)

    def _get_catalog_refresh_icon(self):
        from ui.design_styles import current_palette
        from ui.icons import nav_icon
        return nav_icon(self.root, 'refresh', current_palette().accent_text, 16)

    def _get_catalog_spinner_frames(self):
        from ui.design_styles import current_palette
        from ui.icons import spinner_frames
        palette = current_palette()
        return spinner_frames(self.root, palette.accent_text, track_color=palette.border, size=16)

    def _create_catalog_refresh_button(self):
        self._catalog_refresh_loading = False
        self._catalog_spinner_step = 0
        btn = ttk.Button(
            self.notebook,
            text=' 刷新目录',
            image=self._get_catalog_refresh_icon(),
            compound='left',
            width=10,
            cursor='hand2',
            command=self._refresh_workbench_catalog_action,
        )
        self._catalog_refresh_button = btn
        self.notebook.bind('<Configure>', lambda _e: self._position_catalog_refresh_button(), add='+')
        self.root.after_idle(self._position_catalog_refresh_button)
        self._position_catalog_refresh_button()

    def _position_catalog_refresh_button(self):
        btn = getattr(self, '_catalog_refresh_button', None)
        nb = getattr(self, 'notebook', None)
        if btn is None or nb is None:
            return
        try:
            if not btn.winfo_exists() or not nb.winfo_exists():
                return
            btn_h = btn.winfo_reqheight()
            pane_y = 0
            sel = nb.select()
            if sel:
                pane_y = nb.nametowidget(sel).winfo_y()
            if pane_y <= 0:
                for frame in (getattr(self, '_tab_frames', {}) or {}).values():
                    pane_y = max(pane_y, frame.winfo_y())
            # Main.TNotebook tabmargins=(8,4,8,4); vertically center inside tab strip above pane border.
            tab_strip_h = (pane_y - 4) if pane_y > btn_h else (btn_h + 12)
            y = max(4, (tab_strip_h - btn_h) // 2)
            btn.place(relx=1.0, x=-8, y=y, anchor='ne')
            btn.lift()
        except (RuntimeError, tk.TclError):
            pass

    def _refresh_catalog_button_visuals(self):
        btn = getattr(self, '_catalog_refresh_button', None)
        if btn is None:
            return
        try:
            if not btn.winfo_exists():
                return
            if getattr(self, '_catalog_refresh_loading', False):
                frames = self._get_catalog_spinner_frames()
                step = getattr(self, '_catalog_spinner_step', 0) % len(frames)
                btn.configure(image=frames[step])
            else:
                btn.configure(image=self._get_catalog_refresh_icon())
        except (RuntimeError, tk.TclError):
            pass

    def _cancel_after_job(self, attr):
        job_id = getattr(self, attr, None)
        if job_id is not None:
            setattr(self, attr, None)
            try:
                self.root.after_cancel(job_id)
            except (AttributeError, RuntimeError, tk.TclError):
                pass

    def _cancel_catalog_timers(self):
        for attr in ('_catalog_after', '_catalog_spinner_after', '_catalog_finish_after'):
            self._cancel_after_job(attr)

    def _tick_catalog_refresh_spinner(self):
        self._catalog_spinner_after = None
        if not getattr(self, '_catalog_refresh_loading', False) or getattr(self, '_closing', False):
            return
        btn = getattr(self, '_catalog_refresh_button', None)
        if btn is None:
            return
        try:
            if not btn.winfo_exists():
                return
            frames = self._get_catalog_spinner_frames()
            step = getattr(self, '_catalog_spinner_step', 0) % len(frames)
            btn.configure(image=frames[step])
            self._catalog_spinner_step = (step + 1) % len(frames)
            self._catalog_spinner_after = self.root.after(80, self._tick_catalog_refresh_spinner)
        except (RuntimeError, tk.TclError):
            pass

    def _set_catalog_refresh_loading(self, loading):
        self._catalog_refresh_loading = bool(loading)
        self._cancel_after_job('_catalog_spinner_after')
        btn = getattr(self, '_catalog_refresh_button', None)
        if btn is None:
            return
        try:
            if not btn.winfo_exists():
                return
            if loading:
                self._catalog_spinner_step = 0
                btn.configure(state='disabled', cursor='', text=' 刷新中...')
                self._tick_catalog_refresh_spinner()
            else:
                btn.configure(state='normal', cursor='hand2', text=' 刷新目录', image=self._get_catalog_refresh_icon())
        except (RuntimeError, tk.TclError):
            pass

    def _begin_manual_catalog_loading(self):
        self._cancel_after_job('_catalog_finish_after')
        self._catalog_manual_refresh = True
        self._catalog_manual_started_at = time.monotonic()
        self._set_catalog_refresh_loading(True)

    def _finish_manual_catalog_loading(self):
        if not getattr(self, '_catalog_manual_refresh', False):
            return
        if getattr(self, '_closing', False):
            self._catalog_manual_refresh = False
            self._set_catalog_refresh_loading(False)
            return
        elapsed_ms = (time.monotonic() - getattr(self, '_catalog_manual_started_at', 0.0)) * 1000.0
        remaining_ms = max(0, int(round(self._CATALOG_REFRESH_MIN_LOADING_MS - elapsed_ms)))

        def done():
            self._catalog_finish_after = None
            if getattr(self, '_catalog_poll_busy', False):
                return
            self._catalog_manual_refresh = False
            self._set_catalog_refresh_loading(False)

        self._cancel_after_job('_catalog_finish_after')
        if remaining_ms > 0 and getattr(self, 'root', None) is not None:
            try:
                self._catalog_finish_after = self.root.after(remaining_ms, done)
                return
            except (RuntimeError, tk.TclError):
                pass
        done()

    def _refresh_workbench_catalog_action(self):
        self._poll_workbench_catalog(manual=True)

    def _poll_workbench_catalog(self, manual=False):
        if getattr(self, '_closing', False):
            return
        if os.environ.get('KULONTOOL_CONTROLLED_ROLE') != 'client':
            if not manual:
                return
            self._begin_manual_catalog_loading()
            try:
                payload = self._local_workbench_catalog()
                if payload != self._wb_catalog:
                    self._apply_workbench_catalog(payload)
            finally:
                self._finish_manual_catalog_loading()
            return
        self._cancel_after_job('_catalog_after')
        self._catalog_after = self.root.after(60000, self._poll_workbench_catalog)
        if manual:
            self._begin_manual_catalog_loading()
        if self._catalog_poll_busy:
            return
        self._catalog_poll_busy = True
        from controlled.client import get_client
        client = get_client()
        session = client.token

        def complete(payload, error):
            self._catalog_poll_busy = False
            try:
                if client.token != session:
                    return
                if error:
                    self._wb_catalog_notice.configure(text=error)
                else:
                    client.module_catalog = payload
                    self._wb_catalog_notice.configure(text='')
                    if payload != self._wb_catalog:
                        self._apply_workbench_catalog(payload)
                    elif manual:
                        for component in (*getattr(self, 'procurement_components', {}).values(), *getattr(self, 'logistics_components', {}).values()):
                            if hasattr(component, 'reload'):
                                component.reload()
                        self._run_workbench_onshow_if_current(getattr(self, '_wb_current_idx', 0))
            finally:
                self._finish_manual_catalog_loading()

        def fetch():
            try:
                payload = client.call('catalog.menu', {'client_version': APP_VERSION})
                if not self._post_to_ui(lambda: complete(payload, '')):
                    self._catalog_poll_busy = False
            except Exception:
                if not self._post_to_ui(lambda: complete(None, '目录连接暂不可用，保留上次目录；服务端权限校验仍然生效。')):
                    self._catalog_poll_busy = False

        threading.Thread(target=fetch, daemon=True, name='kt-module-catalog').start()

    def _apply_workbench_catalog(self, payload):
        from core.module_catalog import REGISTRY, availability
        from core.permissions import PermissionChecker
        from copy import deepcopy
        user = payload.get('user')
        if user and user.get('username', '').casefold() == self.current_user.get('username', '').casefold():
            self.current_user.update(user)
            self.perm = PermissionChecker(self.current_user)
        self._wb_catalog = deepcopy(payload)
        self._wb_catalog_notice.configure(text='')
        collapsed = {key for key, (_f, _h, children) in self._wb_groups.items() if not children.winfo_manager()}
        for child in self._wb_sidebar_content.winfo_children():
            child.destroy()
        self._wb_groups = {}
        self._wb_group_labels = {}
        self._wb_group_icons = {}
        self._wb_nav = [None] * len(self._wb_pages)
        self._wb_page_groups = [''] * len(self._wb_pages)
        self._wb_visible_modules = {}
        modules = list(payload.get('modules', []))
        supplier_id = 'procurement.suppliers'
        supplier_lists_id = 'procurement.supplier_lists'
        # Older service catalogs can still host the local supplier editor for
        # users who may already open supplier purchase lists.
        if (not payload.get('module_access_supported') and supplier_id in self._wb_module_specs
                and not any(item['id'] == supplier_id for item in modules)):
            for position, item in enumerate(modules):
                if item['id'] == supplier_lists_id and not availability(item, APP_VERSION):
                    modules.insert(position, {**item, 'id': supplier_id, 'name': '供应商管理',
                                              'description': '', 'icon': 'document'})
                    break
        needs_id = 'procurement.demands'
        summary_id = 'procurement.summary'
        merge_procurement_views = needs_id in self._wb_module_specs and any(
            item['id'] == needs_id and not availability(item, APP_VERSION) for item in modules
        )
        purchase_order = next((item for item in modules if item['id'] == supplier_lists_id), None)
        merged_order_views = {'procurement.payments'}
        retired_views = {'procurement.receipts', 'procurement.orders', 'logistics.expenses', 'logistics.receiving'}
        merge_order_views = (supplier_lists_id in self._wb_module_specs and purchase_order is not None
                             and not availability(purchase_order, APP_VERSION))
        if merge_order_views:
            supplier = next((item for item in modules if item['id'] == supplier_id
                             and item['group_id'] == purchase_order['group_id']), None)
            if supplier is not None:
                modules.remove(supplier)
                modules.insert(modules.index(purchase_order) + 1, supplier)
        for group in payload.get('groups', []):
            key = group['id']
            self._wb_group_labels[key] = group['name']
            self._wb_group_icons[key] = group['icon']
            children = self._add_workbench_group(self._wb_sidebar_content, key)
            for item in modules:
                if item['id'] in retired_views or item['group_id'] != key or (merge_procurement_views and item['id'] == summary_id):
                    continue
                mid = item['id']
                if merge_order_views and mid in merged_order_views:
                    continue
                entry = dict(item)
                if merge_order_views and mid == supplier_lists_id:
                    entry['name'] = '采购订单'
                entry['unavailable_reason'] = availability(item, APP_VERSION)
                if not entry['unavailable_reason'] and mid not in self._wb_module_specs:
                    entry['unavailable_reason'] = '模块尚未安装'
                self._wb_visible_modules[mid] = entry
                if mid not in self._wb_module_ids:
                    self._wb_module_ids.append(mid)
                    manifest = REGISTRY.get(mid, {})
                    self._wb_titles.append(manifest.get('title', mid))
                    self._wb_pages.append(ttk.Frame(self._wb_right))
                    self._wb_initialized.append(False)
                    spec = self._wb_module_specs.get(mid, (None, None, None))
                    self._wb_onshow.append(spec[2])
                    self._wb_canvas_attr.append(spec[1])
                    self._wb_nav.append(None)
                    self._wb_page_groups.append('')
                idx = self._wb_module_ids.index(mid)
                self._wb_page_groups[idx] = key
                self._add_workbench_nav(children, idx, entry['name'], entry['description'])
            if key in collapsed:
                self._toggle_workbench_group(key)
        idx = self._wb_current_idx
        if (merge_procurement_views and 0 <= idx < len(self._wb_module_ids)
                and self._wb_module_ids[idx] == summary_id and needs_id in self._wb_visible_modules):
            idx = self._wb_module_ids.index(needs_id)
        if (merge_order_views and 0 <= idx < len(self._wb_module_ids)
                and self._wb_module_ids[idx] in merged_order_views and supplier_lists_id in self._wb_visible_modules):
            idx = self._wb_module_ids.index(supplier_lists_id)
        if not self._wb_pages:
            self._wb_placeholder_label.configure(text='暂无已开放的功能，请联系管理员。')
            self._wb_placeholder.tkraise()
            return
        if not any(self._wb_initialized):
            idx = next((i for i, mid in enumerate(self._wb_module_ids)
                        if mid in self._wb_visible_modules and not self._wb_visible_modules[mid]['unavailable_reason']), 0)
        self._show_workbench_page(idx)

    def _workbench_module_reason(self, idx):
        ids = getattr(self, '_wb_module_ids', [])
        if idx >= len(ids):
            return ''
        entry = getattr(self, '_wb_visible_modules', {}).get(ids[idx])
        if entry is None:
            return '此模块已停用或权限已收回；编辑内容已保留，重新开放后可继续。'
        return entry.get('unavailable_reason', '')

    def _setup_developing_module(self, parent):
        ttk.Label(parent, text='功能正在开发中', font=('Microsoft YaHei UI', 22, 'bold'),
                  anchor='center').pack(fill='both', expand=True, padx=24, pady=24)

    def _workbench_nav_wheel(self, event):
        canvas = self._wb_sidebar_canvas
        bounds = canvas.bbox('all')
        if bounds and bounds[3] > canvas.winfo_height() and event.delta:
            canvas.yview_scroll(-int(event.delta / 120) or (-1 if event.delta > 0 else 1), 'units')
        return 'break'

    def _add_workbench_group(self, parent, title):
        frame = tk.Frame(parent, bg=_WB_SIDE_BG)
        frame.pack(fill='x', pady=(5, 0))
        heading = tk.Label(frame, text='▾  ' + getattr(self, '_wb_group_labels', {}).get(title, title), bg=_WB_SIDE_BG, fg=_WB_SIDE_FG,
                           anchor='w', padx=12, pady=8, cursor='hand2',
                           font=('Microsoft YaHei UI', 11, 'bold'))
        heading.pack(fill='x')
        children = tk.Frame(frame, bg=_WB_SIDE_BG)
        children.pack(fill='x')
        self._wb_groups[title] = (frame, heading, children)
        heading.bind('<Button-1>', lambda _e: self._toggle_workbench_group(title))
        for widget in (frame, heading, children):
            widget.bind('<MouseWheel>', self._workbench_nav_wheel)
        return children

    def _toggle_workbench_group(self, title, *, expand=False):
        _frame, heading, children = self._wb_groups[title]
        if children.winfo_manager() and not expand:
            children.pack_forget()
            heading.configure(text='▸  ' + getattr(self, '_wb_group_labels', {}).get(title, title))
        else:
            children.pack(fill='x')
            heading.configure(text='▾  ' + getattr(self, '_wb_group_labels', {}).get(title, title))

    def _hide_active_workbench_page(self):
        idx = getattr(self, "_wb_current_idx", -1)
        initialized = getattr(self, '_wb_initialized', None)
        if initialized is not None and (idx < 0 or idx >= len(initialized) or not initialized[idx]):
            return
        titles = getattr(self, "_wb_titles", None) or []
        if 0 <= idx < len(titles) and titles[idx] == "搜索型号":
            self.search_model_component.on_hide()
        if 0 <= idx < len(titles):
            self._wb_pages[idx].grid_remove()

    def _add_workbench_nav(self, parent, idx, title, subtitle):
        item = tk.Frame(parent, bg=_WB_SIDE_BG, cursor="hand2")
        item.pack(fill="x", padx=(18, 8), pady=2)
        accent = tk.Frame(item, bg=_WB_SIDE_BG, width=4)
        accent.pack(side="left", fill="y")
        txt = tk.Frame(item, bg=_WB_SIDE_BG)
        txt.pack(side="left", fill="x", expand=True)
        lbl = tk.Label(txt, text=title, bg=_WB_SIDE_BG, fg=_WB_SIDE_FG,
                       anchor="w", padx=10, font=_WB_NAV_TITLE_FONT)
        lbl.pack(fill="x", pady=8)
        sub = tk.Label(txt, text=subtitle, bg=_WB_SIDE_BG, fg=_WB_SIDE_SUB,
                       anchor="w", padx=10, font=_WB_NAV_SUB_FONT)
        for w in (item, txt, lbl, sub):
            w.bind("<Button-1>", lambda e, i=idx: self._show_workbench_page(i))
            w.bind('<MouseWheel>', self._workbench_nav_wheel)
        while len(self._wb_nav) <= idx:
            self._wb_nav.append(None)
        self._wb_nav[idx] = (item, txt, lbl, sub, accent)

    def _show_workbench_page(self, idx):
        # 先把目标页面提到最前（让内容立即可见），再更新导航高亮，
        # 避免导航颜色更新触发的布局事件推迟内容帧的渲染。
        pages = getattr(self, "_wb_pages", None) or []
        nav = getattr(self, "_wb_nav", None) or []
        try:
            idx = int(idx)
        except (TypeError, ValueError):
            return
        if not (0 <= idx < len(pages)):
            return
        groups = getattr(self, '_wb_page_groups', [])
        if idx < len(groups) and groups[idx] in self._wb_groups:
            self._toggle_workbench_group(groups[idx], expand=True)
        reason = self._workbench_module_reason(idx)
        if reason:
            self._hide_active_workbench_page()
            self._wb_current_idx = idx
            self._wb_placeholder_label.configure(text=reason)
            self._wb_placeholder.tkraise()
            self._paint_workbench_navigation()
            return
        if hasattr(self, '_wb_initialized') and not self._wb_initialized[idx]:
            from ui.module_slogans import add_module_slogan
            title = self._wb_titles[idx]
            page = pages[idx]
            page.grid(row=1, column=0, sticky='nsew')
            add_module_slogan(page, title)
            try:
                spec = self._wb_module_specs[self._wb_module_ids[idx]]
                spec[0](page)
            except Exception:
                for child in page.winfo_children():
                    child.destroy()
                self._wb_placeholder_label.configure(text='模块加载失败，请刷新页面或联系维护人员。')
                self._wb_placeholder.tkraise()
                log.exception('Registered module initialization failed')
                return
            self._wb_initialized[idx] = True
        previous_idx = getattr(self, "_wb_current_idx", -1)
        if previous_idx != idx:
            self._hide_active_workbench_page()
        try:
            if not pages[idx].winfo_exists():
                return
            pages[idx].grid(row=1, column=0, sticky='nsew')
            pages[idx].tkraise()
        except (RuntimeError, tk.TclError):
            return
        self._wb_current_idx = idx
        self._paint_workbench_navigation()
        self._run_workbench_onshow_if_current(idx)

    def _configure_workbench_palette(self):
        from ui import theme_setup
        global _WB_SIDE_BG, _WB_SIDE_FG, _WB_SIDE_SUB, _WB_ACTIVE_BG, _WB_ACTIVE_FG, _WB_ACTIVE_SUB, _WB_ACCENT
        light = ctk.get_appearance_mode() == 'Light'
        from ui.design_styles import current_palette
        p = current_palette()
        _WB_SIDE_BG, _WB_SIDE_FG, _WB_SIDE_SUB = p.sidebar, '#FFFFFF', '#BED4CC'
        _WB_ACTIVE_BG, _WB_ACTIVE_FG, _WB_ACTIVE_SUB = p.primary_light, p.primary if light else p.text, p.secondary
        _WB_ACCENT = p.primary
        if hasattr(self, '_wb_sidebar'):
            self._wb_sidebar.configure(bg=_WB_SIDE_BG)

    def _paint_workbench_navigation(self):
        idx = getattr(self, '_wb_current_idx', 0)
        for name in ('_wb_sidebar_canvas', '_wb_sidebar_content'):
            surface = getattr(self, name, None)
            if surface is not None:
                surface.configure(bg=_WB_SIDE_BG)
        self._refresh_catalog_button_visuals()
        for group_id, (frame, heading, children) in getattr(self, '_wb_groups', {}).items():
            for surface in (frame, heading, children):
                surface.configure(bg=_WB_SIDE_BG)
            heading.configure(fg=_WB_SIDE_FG)
            from ui.icons import nav_icon
            group_icon = getattr(self, '_wb_group_icons', {}).get(group_id, 'document')
            if group_id == 'logistics' and group_icon == 'document':
                group_icon = 'logistics-group'
            heading.configure(image=nav_icon(self.root, group_icon, _WB_SIDE_FG), compound='left')
        nav = getattr(self, '_wb_nav', [])
        for i, entry in enumerate(nav):
            if entry is None:
                continue
            item, txt, lbl, sub, accent = entry
            active = (i == idx)
            bg = _WB_ACTIVE_BG if active else _WB_SIDE_BG
            try:
                if not item.winfo_exists():
                    continue
                item.config(bg=bg)
                txt.config(bg=bg)
                lbl.config(bg=bg, fg=_WB_ACTIVE_FG if active else _WB_SIDE_FG)
                sub.config(bg=bg, fg=_WB_ACTIVE_SUB if active else _WB_SIDE_SUB)
                accent.config(bg=_WB_ACCENT if active else _WB_SIDE_BG)
                from ui.icons import nav_icon
                title = self._wb_titles[i]
                kind = {'CI & PL': 'boxes', '运费计算器': 'calculator', '搜索型号': 'search',
                        '费率维护': 'rates'}.get(title, 'document')
                ids = getattr(self, '_wb_module_ids', [])
                if i < len(ids):
                    module_id = ids[i]
                    kind = getattr(self, '_wb_visible_modules', {}).get(module_id, {}).get('icon', kind)
                    if kind == 'document':
                        kind = {
                            'logistics.quotation': 'logistics-quotation',
                            'logistics.shipment': 'logistics-shipment',
                            'logistics.receiving': 'logistics-receiving',
                            'logistics.documents': 'logistics-documents',
                            'logistics.tracking': 'logistics-tracking',
                            'logistics.expenses': 'logistics-expenses',
                            'logistics.statistics': 'logistics-statistics',
                            'procurement.demands': 'purchase-request',
                            'procurement.supplier_lists': 'purchase-order',
                            'procurement.suppliers': 'supplier-storefront',
                            'procurement.orders': 'sales-progress',
                        }.get(module_id, kind)
                lbl.configure(image=nav_icon(self.root,kind,_WB_ACTIVE_FG if active else _WB_SIDE_FG),compound='left')
            except (RuntimeError, tk.TclError):
                continue

    def _workbench_page_is_current(self, idx):
        try:
            idx = int(idx)
        except (TypeError, ValueError):
            return False
        if self._current_tab_label() != "工作台":
            return False
        if idx != getattr(self, "_wb_current_idx", -1):
            return False
        pages = getattr(self, "_wb_pages", None) or []
        if not (0 <= idx < len(pages)):
            return False
        try:
            return bool(pages[idx].winfo_exists())
        except (RuntimeError, tk.TclError):
            return False

    def _run_workbench_onshow_if_current(self, idx):
        if not self._workbench_page_is_current(idx) or self._workbench_module_reason(idx):
            return False
        if self._wb_titles[idx] == '邮件生成器':
            self._wb_pages[idx].grid()
            self._wb_pages[idx].tkraise()
        module_ids = getattr(self, '_wb_module_ids', [])
        module_id = module_ids[idx] if idx < len(module_ids) else ''
        if (os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client'
                and os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server'
                and module_id in {'documents.quote', 'documents.pi', 'documents.cipl', 'shipping.calculator'}):
            try:
                self.reload_products_data()
            except OSError:
                log.exception('Server product master refresh failed')
                messagebox.showerror('产品数据暂不可用', '无法刷新服务器产品信息，请检查连接后重试；当前单据草稿已保留。', parent=self.root)
                return False
        onshows = getattr(self, "_wb_onshow", None) or []
        onshow = onshows[idx] if idx < len(onshows) else None
        if onshow:
            try:
                onshow()
            except Exception:
                log.exception("Workbench on-show callback failed")
        return True

    def _workbench_onshow_quote(self):
        idx = getattr(self, "_wb_current_idx", -1)
        if not self._workbench_page_is_current(idx):
            return
        self._fix_quote_scrollframe_width()
        self._schedule_quote_layout(120, idx)

    def _guard_dropdown_mousewheel(self, event):
        """前置滚轮守门（root toplevel bindtag，先于所有 "all" 级绑定执行）。

        任意 ttk.Combobox 下拉展开时 Tk 对其 popdown 窗口设 grab；此时吞掉
        滚轮事件，阻止整页画布滚动（含 CTkScrollableFrame 自带滚轮处理），
        避免下拉浮层与输入框错位“飘走”。下拉的弹出列表自带原生滚轮绑定，
        会正常滚动列表内容。非下拉展开状态返回 None，事件继续传播给分发器。
        """
        try:
            g = self.root.tk.call("grab", "current")
            if g and "popdown" in str(g):
                return "break"
        except Exception:
            pass
        return None

    def _dispatch_global_mousewheel(self, event):
        # 中枢守门：任意 ttk.Combobox 下拉展开时 Tk 对其 popdown 窗口设 grab。
        # popdown 是独立 Toplevel，其 bindtag 链不含 root toplevel tag，故
        # _guard_dropdown_mousewheel（绑 root toplevel）对“鼠标悬停在下拉列表
        # 上滚动”这一场景不触发；而本分发器绑在 "all" tag、在 popdown 传播链
        # 里，会照常滚整页画布致下拉浮层飘走。此处复用同一 grab 判据吞掉事件：
        # 列表自身的原生滚动绑在 "Listbox" tag，先于 "all" 执行，故 break 只挡
        # 画布滚动、不影响列表内容滚动。
        try:
            g = self.root.tk.call("grab", "current")
            if g and "popdown" in str(g):
                return "break"
        except Exception:
            pass

        # 兜底：滚轮落在任意下拉列表(Listbox)上时，只滚它本身。
        w = getattr(event, "widget", None)
        try:
            if w is not None and w.winfo_class() == "Listbox":
                w.yview_scroll(int(-1 * (event.delta / 120)), "units")
                return "break"
        except Exception:
            pass

        # 自定义搜索建议浮层（Toplevel+Listbox）按屏幕坐标固定，整页滚动时
        # 会与输入框错位”飘走”。滚轮落在建议列表本身的情况已在上面 break；
        # 走到这里说明滚轮在页面其它位置，先收起所有建议浮层，再正常滚页。
        self._hide_suggestion_popups()

        selected_tab = self.notebook.select()
        if not selected_tab:
            return None

        tab_text = self._current_tab_label()

        # Dispatch to appropriate canvas based on active tab
        target_canvas = None
        active_canvas_name = None
        if tab_text == "工作台":
            # 工作台内的当前二级页各自有滚动画布；取当前页对应的画布。
            idx = getattr(self, "_wb_current_idx", 0)
            attrs = getattr(self, "_wb_canvas_attr", [])
            if 0 <= idx < len(attrs):
                name = attrs[idx]
                if name and hasattr(self, name):
                    target_canvas = getattr(self, name)
                    active_canvas_name = name
        elif tab_text == "报关":
            if hasattr(self, "customs_component") and hasattr(self.customs_component, "customs_canvas"):
                target_canvas = self.customs_component.customs_canvas
        elif tab_text == "设置":
            if hasattr(self, "settings_canvas"):
                target_canvas = self.settings_canvas

        if target_canvas:
            # Standard formula for Windows scrolling
            target_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
            return "break"

        return None

    def _setup_update_section(self, parent_frame):
        """Show the installed delivery version; updates are deployed manually."""
        upd_frame = ttk.LabelFrame(parent_frame, text="关于与更新", padding="12")
        upd_frame.pack(fill="x", pady=(0, 15))
        row = ttk.Frame(upd_frame)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text=f"当前版本：v{APP_VERSION}", font=("", 10, "bold")).pack(side="left")
        ttk.Label(upd_frame, text="交付版由管理员手工替换程序目录，不连接在线更新服务。",
                  foreground="gray", wraplength=720, justify="left").pack(anchor="w", pady=(6, 0))

    def _show_update_history(self):
        """Show the bundled release history to every user in a read-only window."""
        dialog = Toplevel(self.root)
        # Text's class binding scrolls first; stop at the toplevel before bind_all.
        dialog.bind("<MouseWheel>", lambda _event: "break")
        dialog.title("历史更新记录")
        dialog.transient(self.root)
        dialog.geometry("760x560")
        dialog.minsize(560, 360)

        body = ttk.Frame(dialog, padding="12")
        body.pack(fill="both", expand=True)
        text_frame = ttk.Frame(body)
        text_frame.pack(fill="both", expand=True)

        history = tk.Text(text_frame, wrap="word", state="normal")
        scrollbar = ttk.Scrollbar(text_frame, orient="vertical", command=history.yview)
        history.configure(yscrollcommand=scrollbar.set)
        history.insert("1.0", (RELEASE_NOTES or "暂无历史更新记录").strip())
        history.configure(state="disabled")
        history.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        ttk.Button(body, text="关闭", command=dialog.destroy).pack(anchor="e", pady=(10, 0))
        fit_toplevel_to_screen(dialog, width=760, min_width=560, min_height=360)

    def _set_update_status(self, text):
        return None

    def _schedule_update_callback(self, callback, context):
        return None

    def _check_for_update_after_login(self):
        self._show_startup_dialogs()

    def _on_login_update_checked(self, result):
        self._show_startup_dialogs()

    def _open_automatic_update_dialog(self, latest):
        return None

    def _close_automatic_update_dialog(self):
        return None

    def _mark_current_run_clean_for_planned_exit(self):
        """Compatibility no-op; the delivery edition has no crash archive tab."""
        return None

    def _on_automatic_update_prepared(self, ok, error, latest):
        self._show_startup_dialogs()

    def check_for_update_action(self):
        messagebox.showinfo("更新", "交付版由管理员手工替换程序目录。", parent=self.root)

    def _on_update_checked(self, res):
        return None

    def _start_update(self, zip_path, expected_sha256=""):
        messagebox.showinfo("更新", "交付版由管理员手工替换程序目录。", parent=self.root)

    def _setup_settings_tab(self, parent):
        # 滚动容器（避免内容超出窗口时底部按钮被遮）
        # 用 customtkinter 当前模式判断 canvas 背景色
        try:
            mode = ctk.get_appearance_mode()  # "Light" / "Dark"
        except Exception:
            mode = "Dark"
        canvas_bg = "#f5f5f5" if mode == "Light" else "#2b2b2b"
        self.settings_canvas = Canvas(parent, highlightthickness=0, background=canvas_bg)
        settings_scrollbar = ttk.Scrollbar(parent, orient="vertical", command=self.settings_canvas.yview)
        settings_inner = ttk.Frame(self.settings_canvas)
        self.settings_canvas.create_window((0, 0), window=settings_inner, anchor="nw", tags="settings_inner")
        settings_inner.bind(
            "<Configure>",
            lambda e: self.settings_canvas.configure(scrollregion=self.settings_canvas.bbox("all"))
        )
        self.settings_canvas.bind(
            "<Configure>",
            lambda e: self.settings_canvas.itemconfig("settings_inner", width=e.width)
        )
        self.settings_canvas.configure(yscrollcommand=settings_scrollbar.set)
        self.settings_canvas.pack(side="left", fill="both", expand=True)
        settings_scrollbar.pack(side="right", fill="y")

        frame = ttk.Frame(settings_inner, padding="20")
        frame.pack(fill="both", expand=True)

        # 导入权限常量
        from core.permissions import (
            SETTINGS_SYSTEM_TOOLS,
            SETTINGS_CHANGE_PASSWORD,
            SETTINGS_USER_MANAGEMENT,
        )

        # ============ 账户区（所有用户都能看到）============
        account_frame = ttk.LabelFrame(frame, text="账户", padding="12")
        account_frame.pack(fill="x", pady=(0, 15))
        account_info = ttk.Frame(account_frame)
        account_info.pack(fill="x", pady=4)
        role_tag = "管理员" if self.perm.is_admin else (self.perm.user.get('department_name') or "员工")
        ttk.Label(account_info,
                  text=f"当前用户: {self.perm.display_name} ({self.perm.username})  |  角色: {role_tag}",
                  font=("", 10, "bold")).pack(side="left")

        account_btns = ttk.Frame(account_frame)
        account_btns.pack(fill="x", pady=4)
        if self.perm.can(SETTINGS_CHANGE_PASSWORD):
            ttk.Button(account_btns, text="🔑 修改我的密码",
                       command=self.change_my_password_action).pack(side="left", padx=(0, 8))
        if self.perm.is_admin and self.perm.can(SETTINGS_USER_MANAGEMENT):
            ttk.Button(account_btns, text="👥 用户管理",
                       command=self.open_user_management_action).pack(side="left", padx=(0, 8))
        ttk.Button(account_btns, text="🚪 登出/切换用户",
                   command=self.logout_action).pack(side="left", padx=(0, 8))
        if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
            ttk.Button(account_btns, text='刷新页面', command=self.refresh_access_action).pack(side='left', padx=4)
            ttk.Label(account_frame, text='权限变更后刷新即可，无需重新登录；刷新会重载页面，请先保存未完成内容。').pack(anchor='w', pady=4)
        if os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server':
            from ui.client_update_dialog import ClientUpdateController
            self.client_updates = ClientUpdateController(self)
            ttk.Button(account_btns, text='检查更新', command=self.client_updates.check).pack(side='left', padx=4)
            ttk.Button(account_btns, text='恢复上一版', command=self.client_updates.restore).pack(side='left', padx=4)
            self.root.after(2000, lambda: self.client_updates.check(silent=True))
        from ui.personal_preferences import PersonalPreferences
        self.personal_preferences = PersonalPreferences(self, frame)
        # 孚盟是交付版唯一业务数据源；凭据配置只对管理员开放。
        if self.perm.is_admin:
            fumamx_settings = self.config_data.get("fumamx_api_settings", {}) or {}
            fuma_frame = ttk.LabelFrame(frame, text="孚盟 API（只读数据源）", padding="12")
            fuma_frame.pack(fill="x", pady=(0, 15))
            fuma_frame.grid_columnconfigure(1, weight=1)

            self.fumamx_enabled_var = tk.BooleanVar(
                value=bool(fumamx_settings.get("enabled", False))
            )
            self.fumamx_app_id_var = tk.StringVar(
                value=str(fumamx_settings.get("app_id") or "")
            )
            self.fumamx_secret_var = tk.StringVar(value="")
            self.fumamx_status_var = tk.StringVar(
                value="未刷新（客户、联系人；商品图片按型号读取）"
            )

            ttk.Checkbutton(
                fuma_frame,
                text="启用孚盟只读数据源",
                variable=self.fumamx_enabled_var,
            ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
            ttk.Label(fuma_frame, text="App ID：").grid(
                row=1, column=0, sticky="w", pady=4, padx=(0, 8)
            )
            ttk.Entry(fuma_frame, textvariable=self.fumamx_app_id_var).grid(
                row=1, column=1, sticky="ew", pady=4
            )
            ttk.Label(fuma_frame, text="App Secret：").grid(
                row=2, column=0, sticky="w", pady=4, padx=(0, 8)
            )
            ttk.Entry(
                fuma_frame,
                textvariable=self.fumamx_secret_var,
                show="•",
            ).grid(row=2, column=1, sticky="ew", pady=4)
            ttk.Label(
                fuma_frame,
                text=(
                    "Secret 仅保存在测试服务身份的 Windows 凭据库。留空保留；员工端不读取共享 Secret。"
                    if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client' else
                    "留空表示保留共享盘中已保存的 Secret。保存后所有员工电脑都从同一份 "
                    f"T 盘配置读取：{FUMAMX_SHARED_CONFIG_FILE}"
                ),
                foreground="gray",
                wraplength=720,
                justify="left",
            ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(0, 8))

            fuma_actions = ttk.Frame(fuma_frame)
            fuma_actions.grid(row=4, column=0, columnspan=2, sticky="w")
            self.fumamx_test_button = ttk.Button(
                fuma_actions,
                text="测试连接",
                command=self.test_fumamx_connection_action,
            )
            self.fumamx_test_button.pack(side="left", padx=(0, 8))
            self.fumamx_refresh_button = ttk.Button(
                fuma_actions,
                text="刷新孚盟客户",
                command=self.refresh_fumamx_data_action,
            )
            self.fumamx_refresh_button.pack(side="left", padx=(0, 8))
            ttk.Button(
                fuma_actions,
                text="清除已保存 Secret",
                command=self.clear_fumamx_secret_action,
            ).pack(side="left")
            ttk.Label(
                fuma_frame,
                textvariable=self.fumamx_status_var,
                foreground="gray",
            ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 0))

            bank_frame = ttk.LabelFrame(frame, text="收款银行（初始为空）", padding="12")
            bank_frame.pack(fill="x", pady=(0, 15))
            ttk.Label(
                bank_frame,
                text="银行信息由管理员在本机配置，不从孚盟报价或销售订单读取。",
                foreground="gray",
            ).pack(anchor="w", pady=(0, 8))
            ttk.Button(
                bank_frame,
                text="管理收款银行",
                command=self.edit_banks_dialog,
            ).pack(anchor="w")

        # ============ 窗口关闭行为（所有用户的个人偏好）============
        close_frame = ttk.LabelFrame(frame, text="窗口关闭行为（个人设置）", padding="12")
        close_frame.pack(fill="x", pady=(0, 15))
        ttk.Label(
            close_frame,
            text="点击右上角 × 时的处理方式：最小化到 Windows 右下角通知区域后，可从托盘图标恢复或退出。",
            foreground="gray",
            wraplength=720,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))
        close_row = ttk.Frame(close_frame)
        close_row.pack(fill="x")
        ttk.Label(close_row, text="关闭时：").pack(side="left")
        self.close_behavior_combo = ttk.Combobox(
            close_row,
            state="readonly",
            width=24,
            values=[label for label, _value in self._close_behavior_options],
        )
        self._set_combo_by_value(
            self.close_behavior_combo,
            self._close_behavior_options,
            self._close_behavior,
        )
        self.close_behavior_combo.pack(side="left", padx=(8, 0))

        # Section 3: System Tools
        if self.perm.can(SETTINGS_SYSTEM_TOOLS):
            sys_frame = ttk.LabelFrame(frame, text="系统工具", padding="12")
            sys_frame.pack(fill="x", pady=(0, 15))

            sys_btn_frame = ttk.Frame(sys_frame)
            sys_btn_frame.pack(fill="x", pady=5)
            ttk.Button(sys_btn_frame, text="打开数据文件夹", command=self.open_data_dir).pack(side="left", padx=(0, 8))
            ttk.Button(sys_btn_frame, text="清除规格书缓存", command=self.clear_datasheet_cache).pack(side="left")

        save_btn = ttk.Button(
            frame,
            text="保存所有设置",
            command=self.save_all_settings_action,
            style="Accent.TButton",
        )
        save_btn.pack(pady=10)

    # ============ 账户操作（登录/权限相关） ============
    def change_my_password_action(self):
        """修改当前登录用户密码"""
        from ui.password_dialogs import change_own_password_dialog
        changed = change_own_password_dialog(
            self.root,
            self.current_user.get("username", ""),
            self.current_user.get("display_name", ""),
            on_changed=self._remember_current_login_password,
        )
        if changed:
            self._request_relogin = True
            self._close_application(force=True)

    def open_user_management_action(self):
        """Open the local account manager for Admin only."""
        if not self.perm.is_admin:
            messagebox.showerror("权限不足", "只有管理员可以管理用户。", parent=self.root)
            return
        from ui.user_management import open_user_management_dialog

        open_user_management_dialog(self.root, self.current_user)

    def _remember_current_login_password(self, password: str):
        """Keep the current credential only in this process after a password change."""
        self.current_user["_login_password"] = str(password or "")

    def logout_action(self):
        """登出 / 切换用户：关闭主窗口并通知 main.py 重新弹登录"""
        if not messagebox.askyesno("登出确认", "确定要登出当前账号吗？", parent=self.root):
            return
        self._request_relogin = True
        self._close_application(force=True)

    def refresh_access_action(self):
        from controlled.client import get_client, RemoteError
        try:
            user = get_client().refresh_access()
        except (RemoteError, OSError, ValueError) as exc:
            messagebox.showerror('刷新失败', str(exc), parent=self.root)
            return
        # main.py retains this dictionary when rebuilding the existing login's UI.
        self.current_user.clear()
        self.current_user.update(user)
        self._request_restart = True
        self._close_application(force=True)

    def _minimize_to_tray(self) -> bool:
        """Hide the main window while keeping a restore/exit tray menu."""
        if self._system_tray is None:
            self._system_tray = SystemTray(
                APP_ICON_ICO,
                on_restore=lambda: self._post_to_ui(self._restore_from_tray),
                on_exit=lambda: self._post_to_ui(
                    lambda: self._close_application(force=True)
                ),
            )
        try:
            if not self._system_tray.start():
                log.warning("System tray is unavailable; keeping the window visible")
                return False
            self.root.withdraw()
            self._tray_hidden = True
            self._cancel_tray_watch()
            self._tray_watch_after_id = self.root.after(1000, self._watch_system_tray)
            return True
        except Exception:
            log.exception("Failed to start or hide KulonTool in the system tray")
            try:
                self._system_tray.stop()
            except Exception:
                log.exception('Tray cleanup failed; restoring window anyway')
            self._system_tray = None
            self._restore_from_tray()
            return False

    def _cancel_tray_watch(self):
        pending = getattr(self, '_tray_watch_after_id', None)
        self._tray_watch_after_id = None
        if pending is not None:
            try:
                self.root.after_cancel(pending)
            except (RuntimeError, tk.TclError):
                pass

    def _watch_system_tray(self):
        self._tray_watch_after_id = None
        if self._closing or not self._tray_hidden:
            return
        tray = getattr(self, '_system_tray', None)
        if tray is None or not tray.started:
            self._restore_from_tray()
            messagebox.showwarning('系统托盘已停止', '已恢复 KulonTool 主窗口，您的未保存内容仍在。', parent=self.root)
            return
        try:
            self._tray_watch_after_id = self.root.after(1000, self._watch_system_tray)
        except (RuntimeError, tk.TclError):
            log.exception('Unable to continue tray liveness check; restoring window')
            self._restore_from_tray()

    def _restore_from_tray(self):
        self._cancel_tray_watch()
        if self._closing:
            return
        try:
            self.root.deiconify()
            self._tray_hidden = False
            self.root.state("normal")
            self.root.lift()
            self.root.focus_force()
            self._tray_hidden = False
        except (RuntimeError, tk.TclError):
            log.debug("Ignoring tray restore after window destruction", exc_info=True)

    def _close_application(self, *, force: bool = False):
        """根据本地偏好最小化到托盘或关闭应用。"""
        if not force:
            if not getattr(self, "_close_behavior_configured", False):
                minimize = messagebox.askyesnocancel(
                    "关闭 KulonTool",
                    "是否最小化到系统托盘？\n\n"
                    "选择“是”将继续在后台运行；选择“否”将退出程序。",
                    parent=self.root,
                )
                if minimize is None:
                    return
                self._close_behavior = "tray" if minimize else "exit"
                self._close_behavior_configured = True
                self._user_settings["close_behavior"] = self._close_behavior
                if not save_user_settings(self._user_settings):
                    log.warning("Unable to save close behavior preference")
            if getattr(self, "_close_behavior", "exit") == "tray":
                if self._minimize_to_tray():
                    return
                messagebox.showwarning(
                    "无法最小化",
                    "系统托盘暂不可用，KulonTool 将保持打开。",
                    parent=self.root,
                )
                return
        self._closing = True
        self._clear_client_reauth_callback()
        self._cancel_catalog_timers()
        for index, mid in enumerate(getattr(self, '_wb_module_ids', [])):
            spec = getattr(self, '_wb_module_specs', {}).get(mid, ())
            if index < len(self._wb_initialized) and self._wb_initialized[index] and len(spec) > 3 and spec[3]:
                try:
                    spec[3]()
                except Exception:
                    log.exception('Registered module cleanup failed')
        if getattr(self, 'acquisition_reminder', None) is not None:
            self.acquisition_reminder.close()
        if getattr(self, 'private_development_component', None) is not None:
            self.private_development_component.close()
        if getattr(self, 'bulletin_component', None) is not None:
            self.bulletin_component.close()
        for component in (*getattr(self, 'procurement_components', {}).values(), *getattr(self, 'logistics_components', {}).values()):
            component.close()
        if getattr(self, 'marketing_component', None) is not None:
            self.marketing_component.close()
        if getattr(self, 'opportunity_follow_component', None) is not None:
            self.opportunity_follow_component.close()
        if getattr(self, 'opportunity_customers_component', None) is not None:
            self.opportunity_customers_component.close()
        if getattr(self, 'email_component', None) is not None:
            self.email_component.close()
        search = getattr(self, 'search_model_component', None)
        if search is not None:
            search._close_search_preview_document()
        for searcher in getattr(self, 'model_searchers', {}).values():
            if getattr(searcher, 'server_owned', False):
                try:
                    searcher.close()
                except OSError:
                    log.exception('Temporary product viewer cleanup failed')
        self._cancel_tray_watch()
        tray = getattr(self, "_system_tray", None)
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                log.exception('Tray shutdown failed; continuing application exit')
            self._system_tray = None
        self._tray_hidden = False
        self._cancel_tab_lifecycle_jobs()
        try:
            self.root.destroy()
        except Exception:
            pass

    def _fumamx_settings_from_form(self):
        if not self.perm.is_admin or not hasattr(self, "fumamx_enabled_var"):
            return dict(self.config_data.get("fumamx_api_settings", {}) or {})
        return {
            "enabled": bool(self.fumamx_enabled_var.get()),
            "app_id": self.fumamx_app_id_var.get().strip(),
        }

    def _save_fumamx_secret_from_form(self):
        """Persist a newly entered Secret to the shared T-drive record."""
        if not hasattr(self, "fumamx_secret_var"):
            return True
        secret = self.fumamx_secret_var.get()
        if not secret:
            return True
        if not store_shared_app_secret(secret):
            messagebox.showerror(
                "孚盟 Secret 保存失败",
                ("测试服务未确认凭据保存，请检查服务状态和服务身份的凭据库。" if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client'
                 else "无法写入 T 盘共享配置；请检查共享盘是否已连接以及当前账号的写权限。"),
                parent=self.root,
            )
            return False
        self.fumamx_secret_var.set("")
        return True

    def test_fumamx_connection_action(self):
        if not self.perm.is_admin:
            return
        from utils.fumamx_client import FumamxClient

        settings = self._fumamx_settings_from_form()
        entered_secret = self.fumamx_secret_var.get() if hasattr(
            self, "fumamx_secret_var"
        ) else ""
        client = FumamxClient(
            settings,
            app_secret=entered_secret if entered_secret else None,
        )
        self.fumamx_test_button.configure(state="disabled")
        self.fumamx_status_var.set("正在测试孚盟连接...")

        def worker():
            ok, message = client.test_connection()

            def finish():
                self.fumamx_test_button.configure(state="normal")
                self.fumamx_status_var.set(message)
                if ok:
                    messagebox.showinfo("孚盟 API", message, parent=self.root)
                else:
                    messagebox.showerror("孚盟 API", message, parent=self.root)

            self._post_to_ui(finish)

        threading.Thread(
            target=worker, daemon=True, name="fumamx-connection-test"
        ).start()

    def refresh_fumamx_data_action(self):
        if not self.perm.is_admin:
            messagebox.showerror("权限不足", "只有管理员可以刷新孚盟数据。", parent=self.root)
            return
        settings = self._fumamx_settings_from_form()
        if not settings.get("enabled") or not settings.get("app_id"):
            messagebox.showwarning(
                "孚盟未配置", "请先启用孚盟并填写 App ID。", parent=self.root
            )
            return
        if not self._save_fumamx_secret_from_form():
            return
        if not save_shared_fumamx_settings(settings):
            messagebox.showerror(
                "孚盟配置保存失败",
                ("测试服务未确认配置保存，请检查服务状态。" if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client'
                 else "无法写入 T 盘共享配置；请检查共享盘是否已连接以及当前账号的写权限。"),
                parent=self.root,
            )
            return
        self.config_data["fumamx_api_settings"] = settings
        if getattr(self.ctx, 'customer_cache_scope', None) != customer_scope(self.ctx):
            restore_customer_cache(self.ctx)
            self.refresh_all_client_dropdowns()
        if getattr(self.ctx, "fumamx_client", None) is not None:
            self.ctx.fumamx_client.reload_settings(settings)
        if hasattr(self, "fumamx_refresh_button"):
            self.fumamx_refresh_button.configure(state="disabled")
        if hasattr(self, "fumamx_status_var"):
            self.fumamx_status_var.set("正在刷新客户主数据...")

        def success(customer_count):
            self.refresh_all_client_dropdowns()
            if hasattr(self, "fumamx_status_var"):
                self.fumamx_status_var.set(
                    f"已载入 {customer_count} 个客户（联系人按客户读取，仅内存）"
                )
            messagebox.showinfo(
                "孚盟数据已刷新",
                f"客户：{customer_count}\n\n"
                "客户资料只读；离线缓存状态请查看报价/PI 页面。完整联系人仅在线读取。\n"
                "报价、PI、CI&PL 内容仍在 KulonTool 中录入和生成。",
                parent=self.root,
            )

        def finish():
            if hasattr(self, "fumamx_refresh_button"):
                self.fumamx_refresh_button.configure(state="normal")

        started = refresh_customers_async(
            self.ctx,
            self.root,
            on_success=success,
            on_finish=finish,
        )
        if not started:
            finish()

    def clear_fumamx_secret_action(self):
        if not self.perm.is_admin:
            return
        if not messagebox.askyesno(
            "清除孚盟 Secret",
            ("确定清除测试服务身份保存的 App Secret？" if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client'
             else "确定从 T 盘共享配置和本机兼容存储中删除已保存的 App Secret？"),
            parent=self.root,
        ):
            return
        from utils.fumamx_credentials import delete_app_secret
        if delete_app_secret():
            self.fumamx_secret_var.set("")
            self.fumamx_status_var.set("已清除 App Secret")
            messagebox.showinfo("孚盟 API", "测试服务 App Secret 已清除。" if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client' else "共享 App Secret 已清除。", parent=self.root)
        else:
            messagebox.showerror(
                "孚盟 API", "未能清除测试服务 App Secret，请检查服务状态。" if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client' else "未能清除共享 App Secret，请检查 T 盘权限。", parent=self.root
            )

    def save_all_settings_action(self):
        # ========== 个人设置（存本地 user_settings.json，每人独立） ==========
        # 在已有 _user_settings 基础上更新，避免丢失未在本页编辑的键（如 hidden_tabs）。
        new_settings = dict(self._user_settings or {})

        inv_prefix = self.pi_prefix_var.get().strip()
        # 操作员简称已废弃，订单号自动使用登录用户名
        new_settings["invoice_settings"] = {"invoice_prefix": inv_prefix}
        new_settings["output_dir"] = self.output_dir or ""
        close_behavior = self._get_value_from_combo(
            self.close_behavior_combo,
            self._close_behavior_options,
        ) or "exit"
        new_settings["close_behavior"] = close_behavior
        self._close_behavior = close_behavior
        self._close_behavior_configured = True

        # 主题（仅当本页提供了主题选择控件时才更新，低权限用户无此控件）
        theme_changed = False
        if hasattr(self, "theme_mode_combo") and hasattr(self, "theme_color_combo"):
            new_mode = self._get_value_from_combo(self.theme_mode_combo, self._theme_mode_options) or "dark"
            new_color = self._get_value_from_combo(self.theme_color_combo, self._theme_color_options) or "dark-blue"
            old_theme = self.config_data.get("theme_settings", {}) or {}
            theme_changed = (new_mode != old_theme.get("appearance_mode", "dark")) \
                or (new_color != old_theme.get("color_theme", "dark-blue"))
            new_settings["theme_settings"] = {"appearance_mode": new_mode, "color_theme": new_color}
            self.config_data["theme_settings"] = {"appearance_mode": new_mode, "color_theme": new_color}
            self.theme_mode_var.set(new_mode)
            self.theme_color_var.set(new_color)

        # 个人 Tab 显示偏好（取消勾选=隐藏；纯个人偏好，不影响权限）
        tabs_changed = False
        if getattr(self, "_tab_visibility_vars", None):
            new_hidden = sorted(lbl for lbl, var in self._tab_visibility_vars.items() if not var.get())
            old_hidden = sorted(self._get_hidden_tabs())
            tabs_changed = (new_hidden != old_hidden)
            new_settings["hidden_tabs"] = new_hidden

        # 个人 Tab 排序偏好（纯个人偏好，不影响权限）
        if getattr(self, "_tab_order_listbox", None) is not None:
            new_order = list(self._tab_order_listbox.get(0, tk.END))
            old_order = self._get_tab_order()
            if new_order != old_order:
                tabs_changed = True
            new_settings["tab_order"] = new_order

        config_ok = True
        if self.perm.is_admin and hasattr(self, "fumamx_enabled_var"):
            fumamx_settings = self._fumamx_settings_from_form()
            if fumamx_settings.get("enabled") and not fumamx_settings.get("app_id"):
                messagebox.showerror(
                    "孚盟配置不完整", "启用孚盟时必须填写 App ID。", parent=self.root
                )
                return
            entered_secret = self.fumamx_secret_var.get()
            if not self._save_fumamx_secret_from_form():
                return
            if fumamx_settings.get("enabled"):
                if not entered_secret and not load_app_secret():
                    messagebox.showerror(
                        "孚盟配置不完整",
                        "启用孚盟时必须填写并保存 App Secret。",
                        parent=self.root,
                    )
                    return
            shared_ok = save_shared_fumamx_settings(fumamx_settings)
            self.config_data["fumamx_api_settings"] = fumamx_settings
            if getattr(self.ctx, 'customer_cache_scope', None) != customer_scope(self.ctx):
                restore_customer_cache(self.ctx)
                self.refresh_all_client_dropdowns()
            if getattr(self.ctx, "fumamx_client", None) is not None:
                self.ctx.fumamx_client.reload_settings(fumamx_settings)
            # sanitize_delivery_config 明确丢弃一切 Secret/URL 和其他 API 设置。
            config_ok = shared_ok and save_json_data(
                CONFIG_FILE,
                sanitize_delivery_config(self.config_data),
            )

        self._user_settings = new_settings
        local_ok = save_user_settings(self._user_settings)

        # 同步内存中的 config_data（让运行期逻辑能取到最新值）
        self.config_data.setdefault("invoice_settings", {})
        self.config_data["invoice_settings"]["invoice_prefix"] = inv_prefix

        if local_ok and config_ok:
            if theme_changed or tabs_changed:
                if theme_changed and tabs_changed:
                    reason = "主题和 Tab 显示/排序已修改"
                elif theme_changed:
                    reason = "主题已修改"
                else:
                    reason = "Tab 显示/排序已修改"
                if messagebox.askyesno(
                    "重启提示",
                    "设置已保存。\n\n"
                    f"{reason}，需要重启程序后生效。\n\n"
                    "是否立即重启？"
                ):
                    self._restart_app()
            else:
                messagebox.showinfo("成功", "所有设置已保存并生效")
                self._apply_runtime_data_to_widgets()
        else:
            messagebox.showerror(
                "错误",
                "保存设置失败，请检查本地设置目录、config.json 和 T 盘共享配置的权限。",
            )

    @staticmethod
    def _set_combo_by_value(combo, options, value):
        """根据内部值设置 Combobox 的显示文本"""
        for label, val in options:
            if val == value:
                combo.set(label)
                return
        if options:
            combo.set(options[0][0])

    @staticmethod
    def _get_value_from_combo(combo, options):
        """根据 Combobox 的当前显示文本反查内部值"""
        text = combo.get()
        for label, val in options:
            if label == text:
                return val
        return None

    def _restart_app(self):
        """重启主窗口以应用需要重新初始化的设置（主题 / Tab 显示与排序）。
        在“同一进程内”重建主窗口，而不是 os.execl 启动新进程——后者会与
        main.py 的单实例互斥锁冲突（新进程被判为“已在运行”而退出），导致重启失败。
        置位标记后销毁当前窗口，由 main.py 复用当前登录用户重建主窗口。"""
        self._request_restart = True
        try:
            self._cancel_tab_lifecycle_jobs()
            self.root.destroy()
        except Exception:
            pass

    def edit_banks_dialog(self):
        """Open the initially-empty local bank settings editor."""
        self._edit_json_part_dialog(
            "管理收款银行", "banks", self.config_data.get("banks", [])
        )

    def edit_dropdown_options_dialog(self):
        """Open a simple JSON editor for dropdown options."""
        self._edit_json_part_dialog("管理下拉选项", "dropdown_options", self.config_data.get("dropdown_options", {}))

    def _edit_json_part_dialog(self, title, key, initial_data):
        dialog = Toplevel(self.root)
        dialog.title(title)
        dialog.geometry("600x500")
        dialog.transient(self.root)
        dialog.grab_set()

        ttk.Label(dialog, text=f"正在编辑 {title} (JSON 格式):", padding=10).pack(anchor="w")

        text_frame = ttk.Frame(dialog, padding=10)
        text_frame.pack(fill="both", expand=True)

        text_area = tk.Text(text_frame, wrap="none", font=("Consolas", 10))
        text_area.pack(side="left", fill="both", expand=True)

        scrollbar_y = ttk.Scrollbar(text_frame, orient="vertical", command=text_area.yview)
        scrollbar_y.pack(side="right", fill="y")
        text_area.configure(yscrollcommand=scrollbar_y.set)

        # Pretty print initial JSON
        json_str = json.dumps(initial_data, indent=4, ensure_ascii=False)
        text_area.insert("1.0", json_str)

        def save_local():
            try:
                new_data = json.loads(text_area.get("1.0", tk.END))
                self.config_data[key] = new_data
                # We don't save to file yet, wait for main "Save All" button
                # but we can save it now for better UX
                if save_json_data(CONFIG_FILE, self.config_data):
                    messagebox.showinfo("成功", f"{title} 已暂存，请记得点击主界面的“保存所有设置”以最终确认。")
                    dialog.destroy()
                    self.reload_all_data()
                else:
                    messagebox.showerror("错误", "暂存失败")
            except json.JSONDecodeError as e:
                messagebox.showerror("JSON 格式错误", f"请检查输入内容是否为合法的 JSON 格式：\n{str(e)}")

        btn_frame = ttk.Frame(dialog, padding=10)
        btn_frame.pack(fill="x")
        ttk.Button(btn_frame, text="确定 (暂存)", command=save_local).pack(side="right", padx=5)
        ttk.Button(btn_frame, text="取消", command=dialog.destroy).pack(side="right")
        fit_toplevel_to_screen(dialog, width=600, min_width=500, min_height=360)

    def open_data_dir(self):
        if os.path.isdir(DATA_DIR):
            os.startfile(DATA_DIR)
            return
        messagebox.showerror("错误", "数据文件夹不存在")

    def _show_startup_dialogs(self):
        """交付版不再依赖外置使用说明或在线更新提示。"""
        return None

    def _show_update_notes_if_needed(self, on_close=None):
        """升级到新版本后首次登录弹出本次更新说明；每个用户每个版本只弹一次，
        第二次登录不再弹。返回 True 表示已弹出（关闭后会调用 on_close），
        False 表示无需弹出（此时由调用方接着处理 on_close）。"""
        notes = (RELEASE_NOTES or "").strip()
        if not notes:
            return False
        username = (self.current_user.get("username") or "").strip() or "_default"
        seen = self._user_settings.get("seen_update_notes")
        if not isinstance(seen, dict):
            seen = {}
        if seen.get(username) == APP_VERSION:
            return False

        dialog = Toplevel(self.root)
        dialog.title(f"更新说明 v{APP_VERSION}")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.resizable(False, False)

        container = ttk.Frame(dialog, padding=16)
        container.pack(fill="both", expand=True)

        ttk.Label(
            container,
            text=f"KulonTool 已更新到 v{APP_VERSION}，本次更新内容：",
            font=("", 11, "bold"),
        ).pack(anchor="w", pady=(0, 8))
        ttk.Label(container, text=notes, justify="left",
                  wraplength=460).pack(anchor="w")

        btn_frame = ttk.Frame(container)
        btn_frame.pack(fill="x", pady=(14, 0))

        def close_notes():
            # 标记当前用户已看过此版本，下次登录不再弹
            seen[username] = APP_VERSION
            self._user_settings["seen_update_notes"] = seen
            save_user_settings(self._user_settings)
            dialog.destroy()
            if callable(on_close):
                try:
                    on_close()
                except Exception:
                    log.exception("startup callback after update notes failed")

        ttk.Button(btn_frame, text="我已知晓", command=close_notes).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", close_notes)

        # 相对主窗口居中（内容长度不定，尺寸自适应后再定位）
        dialog.update_idletasks()
        dw = dialog.winfo_reqwidth()
        dh = dialog.winfo_reqheight()
        rx = self.root.winfo_rootx()
        ry = self.root.winfo_rooty()
        rw = self.root.winfo_width()
        rh = self.root.winfo_height()
        x = max(0, rx + (rw - dw) // 2)
        y = max(0, ry + (rh - dh) // 2)
        dialog.geometry(f"+{x}+{y}")
        fit_toplevel_to_screen(dialog, width=None, min_width=420, min_height=220)
        return True

    def clear_datasheet_cache(self):
        if any(getattr(searcher, 'server_owned', False) for searcher in self.model_searchers.values()):
            self.search_model_component._close_search_preview_document()
            for searcher in self.model_searchers.values():
                if getattr(searcher, 'server_owned', False):
                    searcher.close()
            messagebox.showinfo('资料管理', '已释放本次查看的临时文件，服务器产品资料保持不变。')
            return
        if not os.path.exists(DATASHEET_DIR):
            messagebox.showinfo("提示", "缓存文件夹已为空")
            return

        confirm = messagebox.askyesno("确认", "确定要清除所有已下载的规格书吗？\n(这不会清除索引，下次查看仍需重新下载)")
        if not confirm:
            return

        try:
            deleted_count = 0
            # 清除MEANWELL目录
            if os.path.exists(DATASHEET_DIR_MEANWELL):
                for f in os.listdir(DATASHEET_DIR_MEANWELL):
                    path = os.path.join(DATASHEET_DIR_MEANWELL, f)
                    if os.path.isfile(path) and path.endswith('.pdf'):
                        os.remove(path)
                        deleted_count += 1
            # 清除MORNSUN目录
            if os.path.exists(DATASHEET_DIR_MORNSUN):
                for f in os.listdir(DATASHEET_DIR_MORNSUN):
                    path = os.path.join(DATASHEET_DIR_MORNSUN, f)
                    if os.path.isfile(path) and path.endswith('.pdf'):
                        os.remove(path)
                        deleted_count += 1
            messagebox.showinfo("成功", f"规格书缓存已清除（共 {deleted_count} 个文件）")
        except Exception as e:
            messagebox.showerror("错误", f"清除缓存失败: {e}")

    def reload_all_data(self):
        try:
            self._load_runtime_data()
            self._apply_runtime_data_to_widgets()
            messagebox.showinfo("成功", "配置与基础数据已重新加载")
        except Exception as e:
            messagebox.showerror("错误", f"重新加载失败: {e}")

    def refresh_all_client_dropdowns(self):
        """供「添加新客户」对话框 callback 使用：同时刷新 PI Tab 和报价单 Tab 的客户下拉。"""
        if hasattr(self, "update_client_dropdown"):
            self.update_client_dropdown()
        if hasattr(self, "quotation_component"):
            self.quotation_component._update_quote_client_dropdown()

    def _load_order_log(self):
        log_data = load_json_data(ORDER_FILE, {"orders": []})
        orders = log_data.get("orders")
        if not isinstance(orders, list):
            orders = []
        return log_data, orders

    def _set_output_dir(self, directory):
        from ui.personal_preferences import validate_output_directory
        try:
            directory = validate_output_directory(directory)
        except (OSError, ValueError) as exc:
            messagebox.showerror('保存位置无效', str(exc), parent=self.root)
            return False
        settings = load_user_settings()
        settings['output_dir'] = directory
        if not save_user_settings(settings):
            messagebox.showerror('保存位置未保存', '无法写入本机个人设置，请检查目录权限。', parent=self.root)
            return False
        self._user_settings = settings
        self.output_dir = directory
        self.output_dir_var.set(self.output_dir or "未设置（首次生成会提示选择）")
        return True

    def _choose_output_directory(self, title):
        """打开目录选择框；原生对话框失败时只中止本次操作，不带崩主程序。

        业务员日志中出现过 filedialog.askdirectory 抛出 COM/Tcl 异常
        （0x8001010d），并从报价生成回调一路冒泡到进程退出。
        """
        initialdir = self.output_dir if getattr(self, "output_dir", "") and os.path.isdir(self.output_dir) else ""
        try:
            return filedialog.askdirectory(
                parent=self.root,
                title=title,
                initialdir=initialdir or "",
            ) or ""
        except Exception:
            log.exception("选择输出目录失败（原生文件夹对话框）")
            try:
                messagebox.showerror(
                    "无法打开文件夹选择框",
                    "Windows 文件夹选择框暂时无法响应，本次操作已取消，程序不会关闭。\n"
                    "请关闭其他正在运行的文件夹窗口后重试；如仍失败，请重启电脑后再试。",
                    parent=self.root,
                )
            except Exception:
                log.exception("显示目录选择错误提示失败")
            return ""

    def change_output_dir_action(self):
        directory = self._choose_output_directory("选择保存目录 (Choose Save Folder)")
        if not directory:
            return
        return self._set_output_dir(directory)

    def _ensure_output_dir_selected(self):
        if self.output_dir and os.path.isdir(self.output_dir):
            return True
        directory = self._choose_output_directory("首次生成请先选择保存目录 (Choose Save Folder)")
        if not directory:
            return False
        return self._set_output_dir(directory)

    def _format_display_number(self, value):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value or "").strip()
        if number.is_integer():
            return str(int(number))
        return f"{number:.3f}".rstrip("0").rstrip(".")

    @staticmethod
    def _group_products_for_cross_pi_packing(products):
        """Combine matching product rows before the shared cross-PI packing pass."""
        grouped = []
        grouped_by_key = {}

        for index, product in enumerate(products or []):
            if not isinstance(product, dict):
                continue

            model = str(product.get("model") or "").strip()
            packing_raw = str(product.get("packing") or "").strip()
            normalized_packing = normalize_packing_input(packing_raw)
            packing = normalized_packing or packing_raw
            model_key = "".join(model.upper().split())
            packing_components = parse_packing_components(normalized_packing) if normalized_packing else None
            if packing_components:
                packing_key = (
                    packing_components["unit_kg"],
                    packing_components["pcs_per_carton"],
                    packing_components["ctn_kg"],
                    round(packing_components["ctn_cbm"], 9),
                )
            else:
                packing_key = packing.casefold()
            # Blank model rows must remain independent; they may represent different goods.
            key = (model_key or f"__line_{index}", packing_key)

            try:
                qty = float(product.get("qty") or 0)
            except (TypeError, ValueError):
                qty = 0.0

            source_invoice_no = str(product.get("source_invoice_no") or "").strip()
            target = grouped_by_key.get(key)
            if target is None:
                target = {
                    "model": model,
                    "packing": packing,
                    "qty": 0.0,
                    "source_invoice_nos": [],
                }
                grouped_by_key[key] = target
                grouped.append(target)

            target["qty"] += qty
            if source_invoice_no and source_invoice_no not in target["source_invoice_nos"]:
                target["source_invoice_nos"].append(source_invoice_no)

        return grouped

    def _build_pl_rows(self, products):
        pl_rows = []
        lcl_products_data = []
        lcl_row_indexes = []

        # CI keeps the original order lines; PL combines compatible rows from every
        # selected PI, then sends all remaining fractions through one packing pool.
        packing_products = self._group_products_for_cross_pi_packing(products)
        for product in packing_products:
            qty = float(product.get("qty") or 0)
            packing_str = product.get("packing", "")
            normalized = normalize_packing_input(packing_str)
            row = {
                "model": product.get("model", ""),
                "source_invoice_nos": list(product.get("source_invoice_nos", [])),
                "qty": qty,
                "num_ctns": 0,
                "carton_fraction": 0.0,
                "gw": 0.0,
                "nw": 0.0,
                "volume": 0.0,
                "pcs_per_ctn": 0,
            }
            if normalized:
                comp = parse_packing_components(normalized)
                if comp and comp["pcs_per_carton"] > 0:
                    pcs_per_ctn = comp["pcs_per_carton"]
                    row["pcs_per_ctn"] = pcs_per_ctn
                    row["carton_fraction"] = qty / pcs_per_ctn
                    row["gw"] = calculate_gross_weight_with_buffer(comp["ctn_kg"], pcs_per_ctn, qty)
                    row["nw"] = math.ceil(comp["unit_kg"] * qty * 100) / 100
                    row["volume"] = round_up_cbm((comp["cuft"] / pcs_per_ctn) * qty * CUFT_TO_CBM)
                    lcl_products_data.append({
                        "qty": qty,
                        "pcs_per_carton": pcs_per_ctn,
                    })
                    lcl_row_indexes.append(len(pl_rows))
            pl_rows.append(row)

        lcl_cartons, needs_manual_warning = calculate_lcl_carton_adjustments(lcl_products_data)
        for i, row_idx in enumerate(lcl_row_indexes):
            pl_rows[row_idx]["num_ctns"] = lcl_cartons[i]

        totals = {
            "cartons": sum(int(row["num_ctns"]) for row in pl_rows),
            "qty": sum(float(row["qty"]) for row in pl_rows),
            "gw": sum(float(row["gw"]) for row in pl_rows),
            "nw": sum(float(row["nw"]) for row in pl_rows),
            "volume": sum(float(row["volume"]) for row in pl_rows),
        }
        return pl_rows, totals, needs_manual_warning

