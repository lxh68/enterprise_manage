# -*- coding: utf-8 -*-
"""
权限系统：
1. 定义全部权限常量（按钮级粒度）
2. 提供 PermissionChecker 工具类
3. 用 user_dict["permissions"] 进行权限判断
4. 管理员 permissions=["*"] 表示拥有全部权限
"""

# ===================================================================
# 权限常量定义（按功能分组）
# ===================================================================
#
# 每个常量字符串就是权限 key，保存在 user["permissions"] 列表中。
# 修改本文件时记得同步更新 PERMISSION_GROUPS 用于用户管理 UI 展示。
# ===================================================================

# ---------- Tab 级权限 ----------
TAB_QUOTE = "tab.quote"
TAB_PI = "tab.pi"
TAB_CIPL = "tab.cipl"
TAB_CALC = "tab.calc"
TAB_SEARCH = "tab.search"
TAB_CUSTOMS = "tab.customs"
TAB_SETTINGS = "tab.settings"
TAB_DOC_CENTER = "tab.doc_center"   # 单据中心（查看已生成单据的归档）
TAB_EMAIL = "tab.email"
TAB_MARKETING = "tab.marketing"
TAB_PRIVATE_DEVELOPMENT = "tab.private_development"
TAB_PROCUREMENT = "tab.procurement"
EMAIL_EXPORT = "email.export"

# ---------- 单据中心 ----------
DOC_VIEW_ALL = "doc.view_all"       # 旧权限键；跨员工查看现仅由管理员角色决定
# 单据中心各子模块的查看权限（控制对应子 Tab 是否显示）
DOC_VIEW_QUOTE = "doc.view_quote"       # 单据中心·报价单
DOC_VIEW_PI = "doc.view_pi"             # 单据中心·PI
DOC_VIEW_CIPL = "doc.view_cipl"         # 单据中心·CI & PL
DOC_VIEW_FREIGHT = "doc.view_freight"   # 单据中心·运费报价单
DOC_VIEW_CUSTOMS = "doc.view_customs"   # 单据中心·报关

# ---------- 客户管理（PI/报价单共用） ----------
CLIENT_ADD = "client.add"
CLIENT_DELETE = "client.delete"
CLIENT_VIEW_ALL = "client.view_all"
CLIENT_SAVE_LOCAL = "client.save_local"
CLIENT_IMPORT_PI = "client.import_pi"
CLIENT_IMPORT_QUOTE = "client.import_quote"

# ---------- PI Tab ----------
PI_GENERATE = "pi.generate"
PI_CHANGE_OUTPUT = "pi.change_output"

# ---------- 报价单 Tab ----------
QUOTE_GENERATE = "quote.generate"
QUOTE_EXPORT_PDF = "quote.export_pdf"
QUOTE_BULK_IMPORT = "quote.bulk_import"
QUOTE_CONVERT_TO_PI = "quote.convert_to_pi"

# ---------- 商品管理 ----------
PRODUCT_ADD_PACKING = "product.add_packing"
PRODUCT_MODIFY = "product.modify"

# ---------- 运费计算器 / 运费报价单 ----------
FREIGHT_INQUIRY = "freight.inquiry"          # 发起询价（生成运费报价单）
FREIGHT_VIEW_ALL = "freight.view_all"        # 旧权限键；跨员工查看现仅由管理员角色决定
FREIGHT_FILL_QUOTE = "freight.fill_quote"    # 回填运费报价（物流）
FREIGHT_EDIT_RATES = "freight.edit_rates"    # 维护运费费率表（工作台·费率维护，可授权物流）

# ---------- CI & PL Tab ----------
CIPL_GENERATE = "cipl.generate"

# ---------- 报关 Tab（财务用） ----------
CUSTOMS_GENERATE = "customs.generate"

# ---------- 搜索型号 Tab ----------
SEARCH_DOWNLOAD_PDF = "search.download_pdf"
SEARCH_REFRESH_CATALOG = "search.refresh_catalog"

# ---------- 设置 Tab（细分敏感项） ----------
SETTINGS_OUTPUT_DIR = "settings.output_dir"
SETTINGS_BANKS = "settings.banks"                  # ★ 敏感：银行账户
SETTINGS_DROPDOWN_OPTIONS = "settings.dropdown_options"
SETTINGS_SYSTEM_TOOLS = "settings.system_tools"
SETTINGS_THEME = "settings.theme"
SETTINGS_USER_MANAGEMENT = "settings.user_management"      # ★ 管理员独占
SETTINGS_CHANGE_PASSWORD = "settings.change_password"       # 所有用户都有
SETTINGS_CUSTOMS_DEFAULTS = "settings.customs_defaults"     # ★ 报关默认值（公司信息/HS/申报要素），财务用


# 本地客户负责人映射。可见范围按区域小组共享：同区域 D0/D1 可互相代做订单；
# Free 未分配客户只给全区域账号查看。
UNASSIGNED_CLIENT_OWNER = "Free"
REGION_OWNER_GROUPS = {
    "亚洲区": {"亚洲D0", "亚洲D1"},
    "北美区": {"北美D0", "北美D1"},
    "中非区": {"中非D0", "中非D1"},
    "东澳区": {"东澳D0", "东澳D1"},
    "欧洲区": {"欧洲D0", "欧洲D1"},
    "南美洲": {"南美D0", "南美D1"},
}
BUSINESS_REGIONS = tuple(REGION_OWNER_GROUPS)
OPERATOR_OWNER_GROUPS = {
    "brown": {"亚洲D1"},
    "beatty": {"亚洲D0"},
    "amanda": {"北美D0"},
    "andrew": {"北美D1"},
    "carla": {"中非D0"},
    "charles": {"中非D1"},
    "chloe": {"东澳D0"},
    "rick": {"东澳D1"},
    "monica": {"欧洲D0"},
    "eric": {"欧洲D1"},
    "alice": {"南美D0"},
    "helen": {"南美D1"},
}

# ===================================================================
# 权限分组（用于 UI 展示）
# ===================================================================
# 格式：[(分组名, [(权限key, 描述, [推荐默认])])]
# 业务员"推荐默认"权限：勾选"创建业务员"时自动勾上的权限
# ===================================================================
PERMISSION_GROUPS = [
    ("物流管理", [
        ("tab.logistics", "进入物流管理", False),
        ("logistics.quotation.submit", "兼岗时可提交及跟进本人物流询价", False),
        ("logistics.quotation.buy", "处理物流询价及维护渠道", False),
        ("logistics.quotation.review", "监管物流询价及查阅成本", False),
    ]),
    ("采购与订单管理", [
        (TAB_PROCUREMENT, "进入采购与订单管理", False),
    ]),
    ("邮件生成器", [
        (TAB_MARKETING, "新客开发：客户画像、获客与分析", False),
        (TAB_PRIVATE_DEVELOPMENT, "私域客户开发：本人孚盟客户与精准营销", False),
        (TAB_EMAIL, "邮件编辑、模板与产品查询", False),
        (EMAIL_EXPORT, "邮件复制与文件导出", False),
    ]),
    ("Tab 访问权限", [
        (TAB_QUOTE,    "报价单 Tab",    True),
        (TAB_PI,       "PI Tab",         True),
        (TAB_CIPL,     "CI & PL Tab",   True),
        (TAB_CALC,     "运费计算器 / 运费报价单 Tab",     True),
        (TAB_SEARCH,   "搜索型号 Tab",  True),
        (TAB_CUSTOMS,  "报关 Tab（财务用）", False),
        (TAB_DOC_CENTER, "单据中心 Tab（查看已生成单据）", True),
        (TAB_SETTINGS, "设置 Tab（个人设置入口）", True),
    ]),
    ("单据中心", [
        (DOC_VIEW_QUOTE,   "查看报价单单据",        True),
        (DOC_VIEW_PI,      "查看 PI 单据",          True),
        (DOC_VIEW_CIPL,    "查看 CI & PL 单据",     True),
        (DOC_VIEW_FREIGHT, "查看运费报价单单据",    True),
        (DOC_VIEW_CUSTOMS, "查看报关单据",          False),
        (DOC_VIEW_ALL,     "查看全部员工的单据（仅管理员角色生效）", False),
    ]),
    ("客户管理", [
        (CLIENT_ADD,          "添加新客户",         True),
        (CLIENT_DELETE,       "删除客户",           False),
        (CLIENT_VIEW_ALL,     "查看全部区域客户及 Free 客户池 ★管理岗位", False),
        (CLIENT_SAVE_LOCAL,   "保存客户修改到本地", True),
        (CLIENT_IMPORT_PI,    "从已有 PI 导入客户", True),
        (CLIENT_IMPORT_QUOTE, "从报价单导入客户",   True),
    ]),
    ("PI 操作", [
        (PI_GENERATE,      "生成 PI 发票",         True),
        (PI_CHANGE_OUTPUT, "修改 PI 保存路径",     False),
    ]),
    ("报价单操作", [
        (QUOTE_GENERATE,       "生成报价单",        True),
        (QUOTE_EXPORT_PDF,     "导出报价单 PDF",    True),
        (QUOTE_BULK_IMPORT,    "批量识别报价",      True),
        (QUOTE_CONVERT_TO_PI,  "报价单转 PI",       True),
    ]),
    ("商品管理", [
        (PRODUCT_ADD_PACKING, "添加商品包装信息", True),
        (PRODUCT_MODIFY,      "修改商品",         False),
    ]),
    ("运费 / 物流", [
        # 发起询价（freight.inquiry）对所有员工开放，不再作为可勾选项
        (FREIGHT_VIEW_ALL,   "查看全部运费报价单（仅管理员角色生效）", False),
        (FREIGHT_FILL_QUOTE, "回填运费报价 ★物流",            False),
        (FREIGHT_EDIT_RATES, "维护运费费率表（工作台·费率维护）★物流/管理员", False),
    ]),
    ("CI & PL", [
        (CIPL_GENERATE, "生成 CI/PL", True),
    ]),
    ("报关（财务）", [
        (CUSTOMS_GENERATE, "生成报关资料/委托书", False),
    ]),
    ("搜索型号", [
        (SEARCH_DOWNLOAD_PDF,     "下载规格书",            True),
        (SEARCH_REFRESH_CATALOG,  "刷新型号目录",          False),
    ]),
    ("设置 / 系统", [
        (SETTINGS_OUTPUT_DIR,       "修改保存路径",            False),
        (SETTINGS_BANKS,            "管理收款银行 ★敏感",     False),
        (SETTINGS_DROPDOWN_OPTIONS, "管理下拉选项",            False),
        (SETTINGS_SYSTEM_TOOLS,     "系统工具（文件夹/缓存）", False),
        (SETTINGS_CUSTOMS_DEFAULTS, "报关默认值（公司信息/HS/申报要素）★财务", False),
        (SETTINGS_THEME,            "主题设置",                True),
        (SETTINGS_CHANGE_PASSWORD,  "修改自己密码",            True),
        (SETTINGS_USER_MANAGEMENT,  "用户管理 ★管理员独占",  False),
    ]),
]


def get_all_permission_keys() -> list:
    """返回所有权限 key 列表（用于校验）"""
    keys = []
    for _, items in PERMISSION_GROUPS:
        for key, _desc, _default in items:
            keys.append(key)
    return keys


def get_default_salesperson_permissions() -> list:
    """返回业务员的推荐默认权限列表"""
    result = []
    for _, items in PERMISSION_GROUPS:
        for key, _desc, default in items:
            if default:
                result.append(key)
    return result


def get_effective_permissions(user_dict: dict) -> list:
    """Return the explicit permissions stored on a local account."""
    user = user_dict if isinstance(user_dict, dict) else {}
    return list(user.get("permissions") or [])


def client_scope_label(user: dict) -> str:
    """Describe actual customer scope, never interpret an unset region as a grant."""
    checker = PermissionChecker(user)
    if checker.can_see_all_regions():
        return '全区域（含Free）'
    region = checker.region
    if checker.assigned_operators:
        return f'{region}＋分配业务员' if region else '按分配业务员'
    return region or '未设置区域'


# ===================================================================
# 权限检查工具
# ===================================================================

# 交付版的核心业务能力对所有本地员工开放。管理员仍然保留完整权限，
# 但历史 users.json 中遗留的岗位模板/权限例外不能再把报价、PI、CI&PL
# 按钮隐藏掉。
DELIVERY_CORE_PERMISSIONS = frozenset({
    TAB_QUOTE, TAB_PI, TAB_CIPL, TAB_CALC, TAB_SEARCH, TAB_SETTINGS,
    CLIENT_ADD, CLIENT_SAVE_LOCAL, CLIENT_IMPORT_PI, CLIENT_IMPORT_QUOTE,
    PI_GENERATE, PI_CHANGE_OUTPUT,
    QUOTE_GENERATE, QUOTE_EXPORT_PDF, QUOTE_BULK_IMPORT, QUOTE_CONVERT_TO_PI,
    CIPL_GENERATE,
    SEARCH_DOWNLOAD_PDF,
    FREIGHT_INQUIRY,
    SETTINGS_OUTPUT_DIR, SETTINGS_SYSTEM_TOOLS,
    SETTINGS_CHANGE_PASSWORD,
})


class PermissionChecker:
    """
    封装当前登录用户的权限判断。
    
    用法：
        checker = PermissionChecker(current_user)
        if checker.can(TAB_PI):
            create_pi_tab()

    assigned_operators 用于过滤 Kulon Attn 等下拉框中可选的业务员。
    """

    def __init__(self, user_dict: dict):
        self.user = user_dict or {}
        self.role = self.user.get("role", "")
        self.region = (self.user.get("region") or "").strip()
        perms = get_effective_permissions(self.user)
        self._department_managed = self.user.get('department_managed') is True
        self._is_super = self.role == "admin" or (not self._department_managed and "*" in perms)
        self._perm_set = set(perms)

    def can(self, permission_key: str) -> bool:
        """判断是否拥有指定权限"""
        if self._is_super:
            return True
        if not self._department_managed and permission_key in DELIVERY_CORE_PERMISSIONS:
            return True
        return permission_key in self._perm_set

    def can_any(self, *keys) -> bool:
        """任一权限拥有即返回 True"""
        if self._is_super:
            return True
        return any(self.can(k) for k in keys)

    def can_all(self, *keys) -> bool:
        """全部权限拥有才返回 True"""
        if self._is_super:
            return True
        return all(self.can(k) for k in keys)

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    def can_view_all_business_documents(self) -> bool:
        """Only administrator accounts may cross employee document ownership."""
        return self.is_admin

    @property
    def username(self) -> str:
        return self.user.get("username", "")

    @property
    def display_name(self) -> str:
        return self.user.get("display_name") or self.user.get("username", "")

    @property
    def phone(self) -> str:
        return (self.user.get("phone") or "").strip()

    @property
    def email(self) -> str:
        return (self.user.get("email") or "").strip()

    @property
    def assigned_operators(self) -> list:
        """该登录用户可操作的业务员用户名列表（用于过滤 Kulon Attn 下拉）"""
        return self.user.get("assigned_operators") or []

    # ---------- 客户区域过滤 ----------
    def can_see_all_regions(self) -> bool:
        """管理员或拥有 client.view_all 的管理岗位可看全量客户与 Free 客户池。"""
        return self._is_super or self.role == "admin" or self.can(CLIENT_VIEW_ALL)

    def can_access_all_customs_sources(self) -> bool:
        """Compatibility alias for the administrator-only document scope."""
        return self.can_view_all_business_documents()

    def can_see_free_pool(self) -> bool:
        """Free 未分配客户池只给全区域账号处理。"""
        return self.can_see_all_regions()

    def visible_owner_ids(self) -> set:
        """当前用户可见的本地客户负责人标识集合。

        规则：
        - 管理员/超级权限：全量，不需要集合过滤。
        - 普通业务员：优先按 region 拿 D0+D1 区域小组，实现同区域互相代做订单。
        - 同时兼容 assigned_operators，用于以后细粒度补充授权。
        """
        if self.can_see_all_regions():
            return set()
        owners = set()
        if self.region in REGION_OWNER_GROUPS:
            owners.update(REGION_OWNER_GROUPS[self.region])
        for op in self.assigned_operators:
            owners.update(OPERATOR_OWNER_GROUPS.get(str(op or "").strip().lower(), set()))
        return owners

    def can_see_client(self, client: dict) -> bool:
        """判断当前用户是否能看到某个客户"""
        if self.can_see_all_regions():
            return True

        if not isinstance(client, dict):
            return False
        owner_id = (
            client.get("owner_id")
            or client.get("owner_ct_id")
            or client.get("ownerCtId")
            or ""
        ).strip()
        if owner_id:
            if owner_id == UNASSIGNED_CLIENT_OWNER:
                return self.can_see_free_pool()
            visible_owners = self.visible_owner_ids()
            if visible_owners:
                return owner_id in visible_owners
            return False

        # 没有负责人标识时回退到本地区域字段。
        client_region = (client.get("region") or "").strip()
        if not client_region:
            return False
        return client_region == self.region

    def filter_clients(self, clients: list) -> list:
        """按当前用户区域过滤客户列表"""
        if self.can_see_all_regions():
            return list(clients) if clients else []
        return [c for c in (clients or []) if self.can_see_client(c)]
