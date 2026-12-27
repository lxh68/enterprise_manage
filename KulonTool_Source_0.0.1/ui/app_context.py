# -*- coding: utf-8 -*-
"""InvoiceApp 的共享状态容器（P2-5 第一步）。

把原先散在 god-object（ui/main_window.py 的 InvoiceApp，多继承 10 个 Mixin）
上的共享业务状态集中到这里。InvoiceApp 通过委托属性（见 main_window.py 的
_ctx_prop）读写本对象，现有 ~270 处 self.xxx 调用无需改动、行为不变。

刻意不导入任何重模块，保证可脱离 Tk 独立构造（为后续可测性与逐 Mixin 迁移铺路）。
"""


class AppContext:
    """InvoiceApp 跨 Mixin 共享的业务状态。字段均给安全默认，真实值由
    InvoiceApp.__init__ / _load_runtime_data 等填充。"""

    def __init__(self):
        # —— 身份 / 权限 ——
        self.current_user = {}
        self.perm = None
        # —— 业务数据 ——
        self.clients_data = {"clients": []}
        self.customer_cache_status = '客户来源：尚未加载'
        self.customer_refresh_generation = 0
        self.customer_cache_scope = None
        self.banks_data = {"banks": []}
        self.products_data = {"products": []}
        self.config_data = {}
        self.dropdown_options = {}
        # Read-only Fumamx client used for customer/contact data and product
        # image lookup by billCode. No product/order listing is exposed.
        self.fumamx_client = None
        # —— 型号搜索 ——
        self.model_searchers = {}
        self.model_searcher = None
        self.current_brand = ""
        # —— 设置派生 ——
        self.output_dir = ""
        self.template_max_product_rows = 0
        self.extended_max_product_rows = 0
        # Background workers enqueue UI callbacks here. InvoiceApp installs a
        # queue-backed implementation before constructing any components.
        self.post_to_ui = None
