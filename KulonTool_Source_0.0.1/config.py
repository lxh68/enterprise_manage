import json
import ntpath
import os
import sys

# --- File Paths ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IS_FROZEN = getattr(sys, "frozen", False)
RESOURCE_BASE_DIR = getattr(sys, "_MEIPASS", BASE_DIR) if IS_FROZEN else BASE_DIR

# ============================================================
# 交付版共享数据路径
# ============================================================
# 孚盟 API 的共享配置单独放在公司约定的 T 盘目录，不依赖每台电脑的
# Windows Credential Manager。管理员保存一次后，所有能访问该共享目录的
# 客户端都读取同一份配置。部署环境可用 KULONTOOL_FUMAMX_CONFIG_FILE
# 覆盖完整文件路径，或用 KULONTOOL_SHARED_ROOT 覆盖共享根目录。
SHARED_ROOT_DEFAULT = r"T:\公司共享文件\软件和工具"
SHARED_DATA_DIR_DEFAULT = os.path.join(SHARED_ROOT_DEFAULT, "KulonTool_Data")
BUSINESS_FILES_ROOT_DEFAULT = os.path.join(SHARED_ROOT_DEFAULT, "KulonTool_Files")
_FUMAMX_CONFIG_OVERRIDE = (
    os.environ.get("KULONTOOL_FUMAMX_CONFIG_FILE") or ""
).strip().strip('"')
if _FUMAMX_CONFIG_OVERRIDE:
    FUMAMX_SHARED_CONFIG_FILE = os.path.expandvars(
        os.path.expanduser(_FUMAMX_CONFIG_OVERRIDE)
    )
else:
    _shared_root = (
        os.environ.get("KULONTOOL_SHARED_ROOT") or SHARED_ROOT_DEFAULT
    ).strip().strip('"')
    FUMAMX_SHARED_CONFIG_FILE = os.path.join(
        os.path.expandvars(os.path.expanduser(_shared_root)),
        "KulonTool_Data",
        "fumamx_api.json",
    )

# 本机只保存个人偏好和缓存；账号、权限、共享配置等运行数据默认在 T 盘。
# 测试或特殊部署可通过 KULONTOOL_DATA_DIR / KULONTOOL_BUSINESS_ROOT 覆盖。
LOCAL_USER_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "KulonToolControlledTest" if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client' else "KulonToolDelivery"
)
if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client' and os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server':
    from controlled.client_settings import scope
    LOCAL_USER_DIR = os.path.join(os.environ.get('LOCALAPPDATA', os.path.expanduser('~')),
                                  'KulonToolServerClient', scope(os.environ['KULONTOOL_SERVICE_URL']))
os.makedirs(LOCAL_USER_DIR, exist_ok=True)
# 本地用户个人设置文件：PI前缀、操作员简称、导出目录、主题等个人偏好
USER_SETTINGS_FILE = os.path.join(LOCAL_USER_DIR, "user_settings.json")

BUSINESS_MODE_LOCAL = "local"


def load_user_settings() -> dict:
    """从本地用户目录读取个人设置（不同 Windows 账号各自独立）"""
    try:
        with open(USER_SETTINGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_user_settings(settings: dict) -> bool:
    """将个人设置写入本地用户目录"""
    try:
        os.makedirs(LOCAL_USER_DIR, exist_ok=True)
        with open(USER_SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def _resolve_data_dir() -> str:
    """决定 DATA_DIR 实际路径，优先级：
    1) 环境变量 KULONTOOL_DATA_DIR（显式配置时始终以它为准）
    2) 公司 T 盘共享数据目录

    正式部署不再回退到 LocalAppData。T 盘未通过云图挂载时，登录窗口会
    阻止启动，避免每台电脑悄悄生成一套互不相通的本地账号。
    """
    if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
        return os.path.join(LOCAL_USER_DIR, 'ClientLocks')
    if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'service' and not os.environ.get('KULONTOOL_DATA_DIR'):
        raise RuntimeError('Controlled service requires an explicit isolated data directory')
    env = (os.environ.get("KULONTOOL_DATA_DIR") or "").strip().strip('"')
    if env:
        return os.path.expandvars(os.path.expanduser(env))
    return SHARED_DATA_DIR_DEFAULT


def is_shared_data_available(configured_data_dir: str = None) -> bool:
    """Return whether the configured delivery data location is usable."""
    if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
        from controlled.client import get_client, RemoteError
        try:
            return get_client().call('status').get('ready') is True
        except RemoteError:
            return False
    candidate = configured_data_dir
    if candidate is None:
        candidate = os.environ.get("KULONTOOL_DATA_DIR", "") or SHARED_DATA_DIR_DEFAULT
    candidate = str(candidate or "").strip().strip('"')
    if not candidate:
        return False

    drive, _ = ntpath.splitdrive(candidate)
    if drive.upper() != "T:":
        # Explicit local/test directories do not require a mapped drive.
        return True
    return os.path.isdir(drive + "\\")


def is_yuntu_login_required(configured_data_dir: str = None) -> bool:
    """Backward-compatible inverse of :func:`is_shared_data_available`.

    Older UI/test callers used this name.  It remains a local drive check and
    must not be interpreted as a cloud-login requirement.
    """
    return not is_shared_data_available(configured_data_dir)


def get_business_files_root() -> str:
    """交付版业务文件根目录（正式部署默认归档到 T 盘共享目录）。"""
    if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client':
        return os.path.join(LOCAL_USER_DIR, 'Files')
    if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'service' and not os.environ.get('KULONTOOL_BUSINESS_ROOT'):
        raise RuntimeError('Controlled service requires an explicit isolated files directory')
    env = os.environ.get("KULONTOOL_BUSINESS_ROOT")
    if env:
        return os.path.expandvars(os.path.expanduser(env.strip().strip('"')))
    return BUSINESS_FILES_ROOT_DEFAULT


DATA_DIR = _resolve_data_dir()
TEMPLATES_DIR = os.path.join(RESOURCE_BASE_DIR, "templates")
ASSETS_DIR = os.path.join(RESOURCE_BASE_DIR, "assets")
ICON_LOGO_DIR = os.path.join(ASSETS_DIR, "icon_logo")
APP_ICON_PNG = os.path.join(ICON_LOGO_DIR, "Logo.png")
APP_ICON_ICO = os.path.join(ICON_LOGO_DIR, "Logo.ico")

CLIENTS_FILE = os.path.join(DATA_DIR, "clients.json")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
PRODUCTS_FILE = os.path.join(DATA_DIR, "products.json")
PRODUCTS_BACKEN_FILE = os.path.join(DATA_DIR, "products_backen.json")
ORDER_FILE = os.path.join(DATA_DIR, "order.json")
MODEL_INDEX_FILE = os.path.join(LOCAL_USER_DIR, "model_index.json")
TRANSACTION_TABLE_FILE = os.path.join(DATA_DIR, "客户成交表.xlsx")
DATASHEET_DIR = os.path.join(DATA_DIR, "datasheets")
DATASHEET_SHARED_DIR = ""
if os.environ.get('KULONTOOL_CONTROLLED_ROLE') == 'client' and os.environ.get('KULONTOOL_CLIENT_EDITION') == 'server':
    # Server desktop edition reads products/assets only through authenticated APIs.
    # Legacy cache directories are retained for explicit migration, never used as fallback.
    DATASHEET_SHARED_DIR = ''
    DATASHEET_DIR = os.path.join(LOCAL_USER_DIR, 'Datasheets')

# ---- 搜索型号：多品牌支持（代码内固定，新增品牌找开发改这里）----
# 公开型号索引与规格书缓存都位于交付版独立本地目录。
MODEL_INDEX_FILE_MORNSUN = os.path.join(LOCAL_USER_DIR, "model_index_mornsun.json")
MODEL_INDEX_FILE_LTECH = os.path.join(LOCAL_USER_DIR, "model_index_ltech.json")
MODEL_INDEX_FILE_INVENTRONICS = os.path.join(LOCAL_USER_DIR, "model_index_inventronics.json")
DATASHEET_DIR_MEANWELL = os.path.join(DATASHEET_DIR, "MEANWELL")
DATASHEET_DIR_MORNSUN = os.path.join(DATASHEET_DIR, "MORNSUN")
DATASHEET_DIR_LTECH = os.path.join(DATASHEET_DIR, "LTECH")
DATASHEET_DIR_INVENTRONICS = os.path.join(DATASHEET_DIR, "INVENTRONICS")
BRANDS = [
    {"key": "meanwell", "name": "MEAN WELL 明纬"},
    {"key": "mornsun", "name": "MORNSUN 金升阳"},
    {"key": "ltech", "name": "LTECH 雷特"},
    {"key": "inventronics", "name": "Inventronics 英飞特"},
]
DEFAULT_BRAND = "meanwell"
BUNDLED_MODEL_INDEX_FILE = os.path.join(RESOURCE_BASE_DIR, "data", "model_index.json")
# 产品型号主数据（型号、packing、报关编码）是报价/PI 的静态基础数据，
# 与客户、报价、PI、订单等交易数据分开管理，首次启动时复制到本地数据目录。
BUNDLED_PRODUCTS_BACKEN_FILE = os.path.join(
    RESOURCE_BASE_DIR, "data", "products_backen.json"
)

TEMPLATE_FILE = os.path.join(TEMPLATES_DIR, "template.xlsx")
TEMPLATE_10_FILE = os.path.join(TEMPLATES_DIR, "template_10.xlsx")
TEMPLATE_CIPL_FILE = os.path.join(TEMPLATES_DIR, "CI & PL Template.xlsx")
TEMPLATE_CIPL_10_FILE = os.path.join(TEMPLATES_DIR, "CI & PL Template_10.xlsx")


def _find_template(keywords, suffixes):
    """在 templates/ 目录里按关键字+后缀模糊匹配模板文件（容忍中文/订单号命名）。"""
    try:
        for name in os.listdir(TEMPLATES_DIR):
            if name.startswith("~$"):
                continue
            low = name.lower()
            if any(low.endswith(s) for s in suffixes) and any(k in name for k in keywords):
                return os.path.join(TEMPLATES_DIR, name)
    except OSError:
        pass
    return ""


# 报价单相关 —— 已切换为 Word 模板，旧 Excel 模板保留备份不再调用
TEMPLATE_QUOTE_FILE = os.path.join(TEMPLATES_DIR, "Quote Template.xlsx")           # legacy
TEMPLATE_QUOTE_10_FILE = os.path.join(TEMPLATES_DIR, "Quote Template_10.xlsx")     # legacy
TEMPLATE_QUOTE_WORD_DETAILED = os.path.join(TEMPLATES_DIR, "Quote from Kulon.docx")
TEMPLATE_QUOTE_WORD_SIMPLE = os.path.join(TEMPLATES_DIR, "Quote from Kulon(Simple).docx")
QUOTATION_FILE = os.path.join(DATA_DIR, "quotations.json")
FREIGHT_FILE = os.path.join(DATA_DIR, "freight_inquiries.json")
# 运费费率表（快递/空派DDP/海运三套，外置 JSON，改费率不重打包；缺失/损坏时
# 代码内置兜底，见 utils/freight_rates.py 的 DEFAULT_FREIGHT_RATES）
FREIGHT_RATES_FILE = os.path.join(DATA_DIR, "freight_rates.json")
# CI & PL 生成记录（用于「单据中心」归档；CI&PL 本身无独立单据，故单独记录）
CIPL_RECORDS_FILE = os.path.join(DATA_DIR, "cipl_records.json")
# Manually selected product images are cached per Windows user.
PRODUCT_IMAGES_DIR = os.path.join(LOCAL_USER_DIR, "product_images")

# --- Constants ---
CUFT_TO_CBM = 0.02832

# ============================================================
# 运费计算器相关常量
# ============================================================
# 运输方式（运费计算器用，与报价单的 shipping_methods 区分开）
FREIGHT_SHIPPING_METHODS = ["海运", "空运", "快递", "陆运"]
# 贸易方式（决定底部对比列）
FREIGHT_TRADE_METHODS = ["国内交货", "FOB", "DDP", "CIF", "CNF", "DAP"]
# 出发地固定值
FREIGHT_ORIGIN = "HangZhou"
# 国际目的地区域（颗粒度=地区，列序严格对齐 货物出口运费估算表new.docx）
FREIGHT_REGIONS = [
    "东亚", "东南亚", "澳洲", "南亚", "中东",
    "非洲", "东欧", "西欧", "北美", "南美",
]
# 国内交货区域（写死的单价，单位：人民币元/公斤）
FREIGHT_DOMESTIC_REGIONS = ["长三角", "珠三角"]
FREIGHT_DOMESTIC_RATES = {"长三角": 2.0, "珠三角": 3.0}

# ---- 主页交互约束（运费计算器 calc tab）----
# 交货性质（第一排互斥单选）
FREIGHT_DELIVERY_DOMESTIC = "国内交货"
FREIGHT_DELIVERY_OVERSEAS = "国外交货"
# 国际贸易方式（第三排复选，不含「国内交货」——它升到第一排作为交货性质）
FREIGHT_OVERSEAS_TRADE_METHODS = ["FOB", "DDP", "DAP", "CIF", "CNF"]
# 运输方式 → 该方式允许的贸易方式集合。多选运输方式时取并集。
FREIGHT_SHIP_TRADE_ALLOWED = {
    "海运": ["FOB", "DDP", "DAP"],
    "空运": ["DDP"],
    "快递": ["CNF", "CIF"],
    "陆运": [],  # 暂不可选（UI 灰掉）
}
# 运输方式 → 勾选时自动锁定（默认勾选且不可取消）的贸易方式。
# 海运无锁定（FOB/DDP/DAP 任选）；空运锁 DDP；快递锁 CNF（CIF 可另选）。
FREIGHT_SHIP_TRADE_LOCKED = {
    "海运": [],
    "空运": ["DDP"],
    "快递": ["CNF"],
    "陆运": [],
}
# 陆运暂不可选
FREIGHT_SHIP_DISABLED = ["陆运"]
# 仅这些贸易方式才能启用「保费」额外增项 + 货值输入
FREIGHT_INSURANCE_TRADE_METHODS = ["DDP", "CIF"]
# 额外增项（第四排复选）
FREIGHT_EXTRA_ITEMS = ["正本提单", "保费(DDP/CIF)"]

# 国家 → 目的区域 映射（目的地填国家自动匹配区域；只读）。
# 区域颗粒度严格对齐 FREIGHT_REGIONS 的 10 区。键为常见出口国（中英文都收），
# 全部转大写比对，匹配不到则目的区域留空由人工选。
FREIGHT_COUNTRY_REGION = {
    # 东亚
    "JAPAN": "东亚", "日本": "东亚",
    "KOREA": "东亚", "SOUTH KOREA": "东亚", "韩国": "东亚",
    "TAIWAN": "东亚", "台湾": "东亚",
    "HONG KONG": "东亚", "香港": "东亚",
    "MONGOLIA": "东亚", "蒙古": "东亚",
    # 东南亚
    "VIETNAM": "东南亚", "越南": "东南亚",
    "THAILAND": "东南亚", "泰国": "东南亚",
    "MALAYSIA": "东南亚", "马来西亚": "东南亚",
    "SINGAPORE": "东南亚", "新加坡": "东南亚",
    "INDONESIA": "东南亚", "印度尼西亚": "东南亚", "印尼": "东南亚",
    "PHILIPPINES": "东南亚", "菲律宾": "东南亚",
    "CAMBODIA": "东南亚", "柬埔寨": "东南亚",
    "MYANMAR": "东南亚", "缅甸": "东南亚",
    "LAOS": "东南亚", "老挝": "东南亚",
    "BRUNEI": "东南亚", "文莱": "东南亚",
    # 澳洲
    "AUSTRALIA": "澳洲", "澳大利亚": "澳洲", "澳洲": "澳洲",
    "NEW ZEALAND": "澳洲", "新西兰": "澳洲",
    # 南亚
    "INDIA": "南亚", "印度": "南亚",
    "PAKISTAN": "南亚", "巴基斯坦": "南亚",
    "BANGLADESH": "南亚", "孟加拉国": "南亚", "孟加拉": "南亚",
    "SRI LANKA": "南亚", "斯里兰卡": "南亚",
    "NEPAL": "南亚", "尼泊尔": "南亚",
    # 中东
    "UAE": "中东", "UNITED ARAB EMIRATES": "中东", "阿联酋": "中东",
    "SAUDI ARABIA": "中东", "沙特阿拉伯": "中东", "沙特": "中东",
    "QATAR": "中东", "卡塔尔": "中东",
    "KUWAIT": "中东", "科威特": "中东",
    "OMAN": "中东", "阿曼": "中东",
    "BAHRAIN": "中东", "巴林": "中东",
    "ISRAEL": "中东", "以色列": "中东",
    "TURKEY": "中东", "TURKIYE": "中东", "土耳其": "中东",
    "IRAN": "中东", "伊朗": "中东",
    "IRAQ": "中东", "伊拉克": "中东",
    "JORDAN": "中东", "约旦": "中东",
    "LEBANON": "中东", "黎巴嫩": "中东",
    # 非洲
    "EGYPT": "非洲", "埃及": "非洲",
    "SOUTH AFRICA": "非洲", "南非": "非洲",
    "NIGERIA": "非洲", "尼日利亚": "非洲",
    "KENYA": "非洲", "肯尼亚": "非洲",
    "MOROCCO": "非洲", "摩洛哥": "非洲",
    "ALGERIA": "非洲", "阿尔及利亚": "非洲",
    "GHANA": "非洲", "加纳": "非洲",
    "TANZANIA": "非洲", "坦桑尼亚": "非洲",
    "ETHIOPIA": "非洲", "埃塞俄比亚": "非洲",
    # 东欧
    "RUSSIA": "东欧", "俄罗斯": "东欧",
    "POLAND": "东欧", "波兰": "东欧",
    "UKRAINE": "东欧", "乌克兰": "东欧",
    "ROMANIA": "东欧", "罗马尼亚": "东欧",
    "CZECH": "东欧", "CZECH REPUBLIC": "东欧", "捷克": "东欧",
    "HUNGARY": "东欧", "匈牙利": "东欧",
    "BULGARIA": "东欧", "保加利亚": "东欧",
    "SLOVAKIA": "东欧", "斯洛伐克": "东欧",
    "KAZAKHSTAN": "东欧", "哈萨克斯坦": "东欧",
    # 西欧
    "GERMANY": "西欧", "德国": "西欧",
    "FRANCE": "西欧", "法国": "西欧",
    "UK": "西欧", "UNITED KINGDOM": "西欧", "ENGLAND": "西欧", "英国": "西欧",
    "ITALY": "西欧", "意大利": "西欧",
    "SPAIN": "西欧", "西班牙": "西欧",
    "NETHERLANDS": "西欧", "荷兰": "西欧",
    "BELGIUM": "西欧", "比利时": "西欧",
    "SWITZERLAND": "西欧", "瑞士": "西欧",
    "AUSTRIA": "西欧", "奥地利": "西欧",
    "SWEDEN": "西欧", "瑞典": "西欧",
    "NORWAY": "西欧", "挪威": "西欧",
    "DENMARK": "西欧", "丹麦": "西欧",
    "FINLAND": "西欧", "芬兰": "西欧",
    "PORTUGAL": "西欧", "葡萄牙": "西欧",
    "IRELAND": "西欧", "爱尔兰": "西欧",
    "GREECE": "西欧", "希腊": "西欧",
    # 北美
    "USA": "北美", "US": "北美", "UNITED STATES": "北美",
    "AMERICA": "北美", "美国": "北美",
    "CANADA": "北美", "加拿大": "北美",
    "MEXICO": "北美", "墨西哥": "北美",
    # 南美
    "BRAZIL": "南美", "巴西": "南美",
    "ARGENTINA": "南美", "阿根廷": "南美",
    "CHILE": "南美", "智利": "南美",
    "COLOMBIA": "南美", "哥伦比亚": "南美",
    "PERU": "南美", "秘鲁": "南美",
    "ECUADOR": "南美", "厄瓜多尔": "南美",
    "URUGUAY": "南美", "乌拉圭": "南美",
    "VENEZUELA": "南美", "委内瑞拉": "南美",
}

# --- Default Configurations ---
CIPL_SETTINGS_KEYS = (
    "hs_code_lt_1000w",
    "hs_code_ge_1000w",
)


DEFAULT_CONFIG = {
    # 孚盟是交付版唯一允许的业务数据 API。App Secret 保存在 T 盘共享
    # 配置文件；本机 config.json 只保留 enabled/App ID。
    "fumamx_api_settings": {"enabled": False, "app_id": ""},
    "banks": [],
    "default_fees": {"bank_fee": 0.0, "co_bl_fee": 0.0, "freight": 0.0},
    "dropdown_options": {
        "kulon_attn": [],
        "payment_terms": [
            "TT in advance",
            "L/C at sight",
            "T/T 30% advance, balance before shipment",
            "Other..."
        ],
        "price_terms": [
            "EXW",
            "FOB",
            "CNF",
            "DDP"
        ],
        "lead_times": [
            "In stock",
            "3 Days",
            "7 Days",
            "15 Days",
            "30 Days",
            "Other..."
        ],
        "shipping_methods": [
            "By Express",
            "By Air",
            "By Sea",
            "Customer arranges"
        ]
    },
    # extended_max_product_rows 只是 PI 商品行的防误操作软上限，防止批量粘贴
    # 生成上万行卡死界面。PI 输出为 Word 模板，会按商品数自动扩展表格行，
    # 不应再沿用早期 Excel 模板固定 10 行的业务限制。
    "template_settings": {"max_product_rows": 5, "extended_max_product_rows": 200},
    "output_settings": {"output_dir": ""},
    "invoice_settings": {"invoice_prefix": "KL"},
    "cipl_settings": {
        "hs_code_lt_1000w": "",
        "hs_code_ge_1000w": "",
    },
    "startup_settings": {"show_preuse_notice": True},
    # 界面主题设置 (customtkinter)
    "theme_settings": {
        "appearance_mode": "dark",      # light / dark / system
        "color_theme": "kulon"          # blue / dark-blue / green / kulon (Logo 配色)
    },
    # 报价单相关默认配置
    "quotation_settings": {
        "quote_prefix": "KLQ",
        "default_lead_time": "",
        "address_line1": "",
        "address_line2": ""
    },
}


def sanitize_delivery_config(config):
    """Keep local settings and the non-secret part of the Fumamx config.

    Fumamx is the delivery edition's sole business-data API.  Only ``enabled``
    and ``app_id`` belong in the local ``config.json``; the App Secret belongs
    in the shared T-drive record and every other external-service block is
    removed.
    """
    data = dict(config) if isinstance(config, dict) else {}

    raw_fumamx = data.get("fumamx_api_settings")
    raw_fumamx = raw_fumamx if isinstance(raw_fumamx, dict) else {}
    enabled_value = raw_fumamx.get("enabled", False)
    if isinstance(enabled_value, str):
        enabled = enabled_value.strip().lower() in {
            "1", "true", "yes", "on", "enabled",
        }
    else:
        enabled = bool(enabled_value)
    data["fumamx_api_settings"] = {
        "enabled": enabled,
        "app_id": str(raw_fumamx.get("app_id") or "").strip()[:256],
    }
    # The delivery starts with no bank data. Admin may add the company's own
    # receiving accounts later; they are not read from Fumamx orders.
    banks = data.get("banks")
    data["banks"] = list(banks) if isinstance(banks, list) else []
    dropdown_options = data.get("dropdown_options")
    dropdown_options = dict(dropdown_options) if isinstance(dropdown_options, dict) else {}
    dropdown_options["kulon_attn"] = []
    data["dropdown_options"] = dropdown_options

    # Older shared config files stored CI/PL HS codes inside the much larger
    # customs block. Preserve only these two local document fields.
    legacy_customs = data.pop("customs_settings", None)
    legacy_customs = legacy_customs if isinstance(legacy_customs, dict) else {}
    current_cipl = data.get("cipl_settings")
    current_cipl = current_cipl if isinstance(current_cipl, dict) else {}
    cipl_settings = {}
    for key in CIPL_SETTINGS_KEYS:
        if key in current_cipl:
            cipl_settings[key] = str(current_cipl.get(key) or "").strip()
        elif key in legacy_customs:
            cipl_settings[key] = str(legacy_customs.get(key) or "").strip()
    if cipl_settings:
        data["cipl_settings"] = cipl_settings
    else:
        data.pop("cipl_settings", None)

    for key in (
        "auth_server_settings",
        "business_server_settings",
        "wecom_server_settings",
        "firecrawl_settings",
        "feishu_settings",
        "feishu_app_settings",
    ):
        data.pop(key, None)
    return data
