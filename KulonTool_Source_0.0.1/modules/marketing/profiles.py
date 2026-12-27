"""User-provided persona dictionaries and validation, independent of UI/storage."""
from copy import deepcopy
import re

# Target markets are chosen by the salesperson, not by the account region.
# One country belongs to exactly one target region so the UI can cascade.
# Target markets are chosen by the salesperson, not by the account region.
# A country may belong to several target regions (东区 is a superset), so
# the UI cascades through REGION_COUNTRIES while align_regions keeps the
# first configured region for a country that has no region selected yet.
REGIONS = (
 ('central_africa', '中非'),
 ('oceania_east', '东澳'),
 ('north_america', '北美'),
 ('asia', '亚洲'),
 ('europe', '欧洲'),
 ('south_america', '南美'),
 ('east', '东区'),
)
REGION_COUNTRIES = {
 'central_africa': (
    ('IQ', '伊拉克'), ('IR', '伊朗'), ('SY', '叙利亚'), ('JO', '约旦'),
    ('LB', '黎巴嫩'), ('IL', '以色列'), ('PS', '巴勒斯坦'), ('SA', '沙特阿拉伯'),
    ('BH', '巴林'), ('QA', '卡塔尔'), ('KW', '科威特'), ('AE', '阿联酋'),
    ('OM', '阿曼'), ('YE', '也门'), ('TR', '土耳其'), ('EG', '埃及'),
    ('LY', '利比亚'), ('TN', '突尼斯'), ('DZ', '阿尔及利亚'), ('MA', '摩洛哥'),
    ('SD', '苏丹'), ('SS', '南苏丹'), ('ET', '埃塞俄比亚'), ('ER', '厄立特里亚'),
    ('SO', '索马里'), ('DJ', '吉布提'), ('KE', '肯尼亚'), ('TZ', '坦桑尼亚'),
    ('UG', '乌干达'), ('RW', '卢旺达'), ('BI', '布隆迪'), ('SC', '塞舌尔'),
    ('TD', '乍得'), ('CF', '中非'), ('CM', '喀麦隆'), ('GQ', '赤道几内亚'),
    ('GA', '加蓬'), ('CG', '刚果（布）'), ('CD', '刚果（金）'), ('ST', '圣多美和普林西比'),
    ('MR', '毛里塔尼亚'), ('EH', '西撒哈拉'), ('SN', '塞内加尔'), ('GM', '冈比亚'),
    ('ML', '马里'), ('BF', '布基纳法索'), ('GN', '几内亚'), ('GW', '几内亚比绍'),
    ('CV', '佛得角'), ('SL', '塞拉利昂'), ('LR', '利比里亚'), ('CI', '科特迪瓦'),
    ('GH', '加纳'), ('TG', '多哥'), ('BJ', '贝宁'), ('NE', '尼日尔'),
    ('NG', '尼日利亚'), ('ZM', '赞比亚'), ('AO', '安哥拉'), ('ZW', '津巴布韦'),
    ('MW', '马拉维'), ('MZ', '莫桑比克'), ('BW', '博茨瓦纳'), ('NA', '纳米比亚'),
    ('ZA', '南非'), ('SZ', '斯威士兰'), ('LS', '莱索托'), ('MG', '马达加斯加'),
    ('KM', '科摩罗'), ('MU', '毛里求斯'), ('RE', '留尼汪'), ('SH', '圣赫勒拿'),
 ),
 'oceania_east': (
    ('PH', '菲律宾'), ('VN', '越南'), ('LA', '老挝'), ('KH', '柬埔寨'),
    ('MM', '缅甸'), ('TH', '泰国'), ('MY', '马来西亚'), ('BN', '文莱'),
    ('SG', '新加坡'), ('ID', '印度尼西亚'), ('TL', '东帝汶'), ('AU', '澳大利亚'),
    ('NZ', '新西兰'), ('PW', '帕劳'), ('FM', '密克罗尼西亚联邦'), ('MH', '马绍尔群岛'),
    ('FJ', '斐济群岛'),
 ),
 'north_america': (
    ('CA', '加拿大'), ('US', '美国'), ('MX', '墨西哥'), ('DO', '多米尼加共和国'),
 ),
 'asia': (
    ('MN', '蒙古'), ('KP', '朝鲜'), ('KR', '韩国'), ('JP', '日本'),
    ('NP', '尼泊尔'), ('BT', '不丹'), ('BD', '孟加拉国'), ('IN', '印度'),
    ('PK', '巴基斯坦'), ('LK', '斯里兰卡'), ('MV', '马尔代夫'), ('KZ', '哈萨克斯坦'),
    ('KG', '吉尔吉斯斯坦'), ('TJ', '塔吉克斯坦'), ('UZ', '乌兹别克斯坦'), ('TM', '土库曼斯坦'),
    ('AF', '阿富汗'), ('GE', '格鲁吉亚'), ('AM', '亚美尼亚'), ('AZ', '阿塞拜疆'),
    ('CY', '塞浦路斯'), ('HK', '中国香港'), ('MO', '中国澳门'), ('TW', '中国台湾'),
 ),
 'europe': (
    ('FI', '芬兰'), ('SE', '瑞典'), ('NO', '挪威'), ('IS', '冰岛'),
    ('DK', '丹麦'), ('FO', '法罗群岛'), ('EE', '爱沙尼亚'), ('LV', '拉脱维亚'),
    ('LT', '立陶宛'), ('BY', '白俄罗斯'), ('RU', '俄罗斯'), ('UA', '乌克兰'),
    ('MD', '摩尔多瓦'), ('PL', '波兰'), ('CZ', '捷克'), ('SK', '斯洛伐克'),
    ('HU', '匈牙利'), ('DE', '德国'), ('AT', '奥地利'), ('CH', '瑞士'),
    ('LI', '列支敦士登'), ('GB', '英国'), ('IE', '爱尔兰'), ('NL', '荷兰'),
    ('BE', '比利时'), ('LU', '卢森堡'), ('FR', '法国'), ('MC', '摩纳哥'),
    ('RO', '罗马尼亚'), ('BG', '保加利亚'), ('RS', '塞尔维亚'), ('MK', '北马其顿'),
    ('AL', '阿尔巴尼亚'), ('GR', '希腊'), ('SI', '斯洛文尼亚'), ('HR', '克罗地亚'),
    ('ME', '黑山'), ('MT', '马耳他'), ('BA', '波黑'), ('IT', '意大利'),
    ('VA', '梵蒂冈'), ('SM', '圣马力诺'), ('ES', '西班牙'), ('PT', '葡萄牙'),
    ('AD', '安道尔'), ('GI', '直布罗陀'), ('AX', '奥兰群岛'), ('XK', '科索沃'),
 ),
 'south_america': (
    ('GT', '危地马拉'), ('SV', '萨尔瓦多'), ('HN', '洪都拉斯'), ('NI', '尼加拉瓜'),
    ('CR', '哥斯达黎加'), ('PA', '巴拿马'), ('PR', '波多黎各'), ('CO', '哥伦比亚'),
    ('VE', '委内瑞拉'), ('GY', '圭亚那'), ('SR', '苏里南'), ('GF', '法属圭亚那'),
    ('EC', '厄瓜多尔'), ('PE', '秘鲁'), ('BO', '玻利维亚'), ('BR', '巴西'),
    ('CL', '智利'), ('AR', '阿根廷'), ('UY', '乌拉圭'), ('PY', '巴拉圭'),
 ),
 'east': (
    ('MN', '蒙古'), ('KP', '朝鲜'), ('KR', '韩国'), ('JP', '日本'),
    ('PH', '菲律宾'), ('VN', '越南'), ('LA', '老挝'), ('KH', '柬埔寨'),
    ('MM', '缅甸'), ('TH', '泰国'), ('MY', '马来西亚'), ('BN', '文莱'),
    ('SG', '新加坡'), ('ID', '印度尼西亚'), ('TL', '东帝汶'), ('NP', '尼泊尔'),
    ('BT', '不丹'), ('BD', '孟加拉国'), ('IN', '印度'), ('PK', '巴基斯坦'),
    ('LK', '斯里兰卡'), ('MV', '马尔代夫'), ('KZ', '哈萨克斯坦'), ('KG', '吉尔吉斯斯坦'),
    ('TJ', '塔吉克斯坦'), ('UZ', '乌兹别克斯坦'), ('TM', '土库曼斯坦'), ('AF', '阿富汗'),
    ('GE', '格鲁吉亚'), ('AM', '亚美尼亚'), ('AZ', '阿塞拜疆'), ('CY', '塞浦路斯'),
    ('GI', '直布罗陀'), ('IQ', '伊拉克'), ('IR', '伊朗'), ('SY', '叙利亚'),
    ('JO', '约旦'), ('LB', '黎巴嫩'), ('IL', '以色列'), ('PS', '巴勒斯坦'),
    ('SA', '沙特阿拉伯'), ('BH', '巴林'), ('QA', '卡塔尔'), ('KW', '科威特'),
    ('AE', '阿联酋'), ('OM', '阿曼'), ('YE', '也门'), ('TR', '土耳其'),
    ('EG', '埃及'), ('LY', '利比亚'), ('TN', '突尼斯'), ('DZ', '阿尔及利亚'),
    ('MA', '摩洛哥'), ('SD', '苏丹'), ('SS', '南苏丹'), ('ET', '埃塞俄比亚'),
    ('ER', '厄立特里亚'), ('SO', '索马里'), ('DJ', '吉布提'), ('KE', '肯尼亚'),
    ('TZ', '坦桑尼亚'), ('UG', '乌干达'), ('RW', '卢旺达'), ('BI', '布隆迪'),
    ('SC', '塞舌尔'), ('TD', '乍得'), ('CF', '中非'), ('CM', '喀麦隆'),
    ('GQ', '赤道几内亚'), ('GA', '加蓬'), ('CG', '刚果（布）'), ('CD', '刚果（金）'),
    ('ST', '圣多美和普林西比'), ('MR', '毛里塔尼亚'), ('EH', '西撒哈拉'), ('SN', '塞内加尔'),
    ('GM', '冈比亚'), ('ML', '马里'), ('BF', '布基纳法索'), ('GN', '几内亚'),
    ('GW', '几内亚比绍'), ('CV', '佛得角'), ('SL', '塞拉利昂'), ('LR', '利比里亚'),
    ('CI', '科特迪瓦'), ('GH', '加纳'), ('TG', '多哥'), ('BJ', '贝宁'),
    ('NE', '尼日尔'), ('NG', '尼日利亚'), ('ZM', '赞比亚'), ('AO', '安哥拉'),
    ('ZW', '津巴布韦'), ('MW', '马拉维'), ('MZ', '莫桑比克'), ('BW', '博茨瓦纳'),
    ('NA', '纳米比亚'), ('ZA', '南非'), ('SZ', '斯威士兰'), ('LS', '莱索托'),
    ('MG', '马达加斯加'), ('KM', '科摩罗'), ('MU', '毛里求斯'), ('RE', '留尼汪'),
    ('SH', '圣赫勒拿'), ('HK', '中国香港'), ('MO', '中国澳门'), ('TW', '中国台湾'),
 ),
}

# A country can be listed by several target regions (东区 covers 亚洲/中非/东澳).
COUNTRY_REGION_LIST = {}
for _region, _rows in REGION_COUNTRIES.items():
    for _code, _ in _rows:
        COUNTRY_REGION_LIST.setdefault(_code, []).append(_region)
COUNTRY_REGIONS = {code: regions[0] for code, regions in COUNTRY_REGION_LIST.items()}
# Profiles stored before the region switch keep working after the upgrade.
LEGACY_REGIONS = {'western_europe': 'europe', 'central_eastern_europe': 'europe', 'south_asia': 'asia',
                  'east_asia': 'asia', 'southeast_asia': 'oceania_east', 'oceania': 'oceania_east',
                  'middle_east': 'central_africa', 'africa': 'central_africa'}

OPTIONS = {
 'industries': (
  ('road_public_lighting', '道路及公共照明'), ('indoor_commercial_lighting', '室内及商业照明'),
  ('landscape_lighting', '景观及亮化工程'), ('signage_display', '标示与显示设备'), ('led_application', 'LED应用'),
  ('industrial_automation', '工业自动化'), ('medical_instruments_equipment', '医疗仪器及设备'),
  ('solar_power_engineering', '太阳能发电工程'), ('smart_building_home', '智慧建筑及智能家居'),
  ('nev_application', '新能源汽车应用'), ('other_industry', '其他行业')),
 'regions': REGIONS,
 'countries': tuple(row for region, _ in REGIONS for row in REGION_COUNTRIES[region]),
 'company_types': (
  ('producer', '生产商 / Manufacturer'), ('engineering_contractor', '工程商 / Engineering Contractor'),
  ('trader', '贸易商 / Trader'), ('retailer', '零售商 / Retailer'),
  ('technical_design_company', '技术设计公司 / Technical Design Company'),
  ('manufacturer', '制造商 / Manufacturer'), ('dealer', '经销商 / Dealer'), ('distributor', '分销商 / Distributor')),
 'company_size': (('1-10', '1 - 10 人'), ('11-50', '11 - 50 人'), ('51-200', '51 - 200 人'),
                  ('201-500', '201 - 500 人'), ('501-1000', '501 - 1000 人'), ('1000+', '1000 人以上'), ('any', '不限')),
 'product_lines': (
  ('led_power_supply', 'LED 电源 / LED Power Supply (LED Driver)'),
  ('switching_power_supply', '开关电源 / Switching Power Supply (SMPS)'),
  ('power_supply_accessories', '电源配件 / Power Supply Accessories'),
  ('low_voltage_apparatus', '低压电器 / Low-Voltage Electrical Apparatus'),
  ('variable_frequency_drive', '变频器 / Variable Frequency Drive (VFD)'), ('motors', '电机类 / Motors'),
  ('industrial_controllers', '工业控制器 / Industrial Controllers'),
  ('signal_isolation_transmitter', '信号隔离变送器 / Signal Isolation Transmitter'), ('sensors', '传感器 / Sensors'),
  ('solar_energy_products', '太阳能产品 / Solar Energy Products'),
  ('low_voltage_equipment', '低压电气 / Low-Voltage Electrical Equipment'), ('knx_products', 'KNX 产品 / KNX Products'),
  ('various_accessories', '各类配件 / Various Accessories'), ('circuit_breaker', '断路器 / Circuit Breaker'),
  ('batteries', '电池 / Batteries'), ('multimeter', '万用表 / Multimeter'),
  ('industrial_instruments', '工业仪表 / Industrial Instruments'), ('connectors', '连接器 / Connectors')),
 'applications': (
  ('outdoor_led', '户外 LED / Outdoor LED'), ('commercial_led', '商业 LED / Commercial LED'),
  ('landscape_led', '景观照明 LED / Landscape Lighting LED'),
  ('plant_grow_led', '植物生长灯 LED / Plant Grow Light (Horticulture LED)'), ('led_display', '显示屏 LED / LED Display'),
  ('panel_led', '表盘 LED（待确认）/ Instrument Panel LED'), ('electronics_manufacturing', '电子设备制造业 / Electronics Manufacturing'),
  ('industrial_automation', '工业自动化 / Industrial Automation'), ('production_line', '生产流水线 / Production / Assembly Line'),
  ('medical_equipment', '医疗设备 / Medical Equipment'), ('beauty_equipment', '美容仪器 / Beauty Equipment'), ('robots', '机器人 / Robots')),
 'contact_roles': (
  ('purchasing_manager', '采购经理'), ('purchasing_engineer', '采购工程师'), ('rd_engineer', '研发工程师'),
  ('hardware_engineer', '硬件工程师'), ('supply_chain_manager', '供应链经理'), ('cto', '技术总监'),
  ('general_manager', '总经理'), ('founder', '创始人'), ('head_of_procurement', '采购总监'),
  ('buyer', '采购专员 / 采购员'), ('product_manager', '产品经理'), ('project_manager', '项目经理'), ('ceo', 'CEO / 董事长')),
}
TITLES = {'industries': '目标行业', 'regions': '目标地区', 'countries': '目标国家',
          'company_types': '企业类型', 'company_size': '企业规模', 'product_lines': '匹配产品线',
          'applications': '目标应用场景', 'contact_roles': '目标联系人角色'}
MULTI_FIELDS = tuple(key for key in OPTIONS if key != 'company_size')
PROFILE_FIELDS = frozenset(('name', *MULTI_FIELDS, 'company_size', 'required_signals', 'exclude_signals',
                            'daily_quota', 'priority', 'is_enabled'))
BUSINESS_RELEVANCE = '业务与控制柜/配电、自动化设备、设备集成、工业或商业照明、LED驱动/开关电源有直接或交叉关联（制造、工程、安装、选型及配套供货均可）'
PROCUREMENT_HINT = '辅助线索：采购、供应商合作或企业业务联系入口（未找到不排除）'
POWER_HINT = '辅助线索：产品或应用涉及LED驱动、开关电源等供电需求，接受当地语言和同义表述（未找到不排除）'
BUILTIN_REPLACEMENTS = {
 '官网明确展示工业控制柜或配电柜产品': BUSINESS_RELEVANCE,
 '有独立的采购或供应商合作页面': PROCUREMENT_HINT,
 '产品页出现 power supply / LED driver 等关键词': POWER_HINT,
}


def relax_builtin_profile(profile):
    """Migrate only known starter clauses, preserving every custom requirement."""
    result = deepcopy(profile)
    result['required_signals'] = [BUILTIN_REPLACEMENTS.get(v, v) for v in result['required_signals']]
    return result


DEFAULT_PROFILE = {
 'name': '德国工业自动化电源采购商', 'industries': ['industrial_automation', 'led_application'],
 'regions': ['europe'], 'countries': ['DE', 'NL'],
 'company_types': ['manufacturer', 'engineering_contractor'], 'company_size': '51-200',
 'product_lines': ['led_power_supply', 'switching_power_supply'],
 'applications': ['industrial_automation', 'production_line'],
 'required_signals': [BUSINESS_RELEVANCE, PROCUREMENT_HINT, POWER_HINT],
 'exclude_signals': ['纯电商零售网站', '已是我司现有客户', '网站无任何联系方式'],
 'contact_roles': ['purchasing_manager', 'rd_engineer'], 'daily_quota': 60, 'priority': '高', 'is_enabled': True,
}


def countries_of_regions(regions):
    """Every country code of the given target regions, in the configured order."""
    result = []
    for region in regions or []:
        for code, _ in REGION_COUNTRIES.get(region, ()):
            if code not in result:
                result.append(code)
    return result


def align_regions(regions, countries):
    """Keep the chosen regions, and add a region for every chosen country.

    A country can belong to more than one target region (东区 is a superset), so a
    country already covered by a chosen region never adds another one; otherwise
    the first configured region is used. The saved profile can therefore never
    hold a country that the selected regions would not list in the dropdown.
    """
    order = [code for code, _ in REGIONS]
    result = [region for region in regions or [] if region in REGION_COUNTRIES]
    for code in countries or []:
        candidates = COUNTRY_REGION_LIST.get(code) or ()
        if not candidates or any(region in result for region in candidates):
            continue
        if candidates[0] not in result:
            result.append(candidates[0])
    return sorted(result, key=order.index)


def migrate_profile(profile):
    """Map retired region codes onto the current target regions; keep everything else."""
    result = deepcopy(profile)
    regions = result.get('regions')
    if not isinstance(regions, list):
        return result
    mapped = []
    for code in regions:
        region = code if code in REGION_COUNTRIES else LEGACY_REGIONS.get(code)
        if region and region not in mapped:
            mapped.append(region)
    countries = result.get('countries') if isinstance(result.get('countries'), list) else []
    result['regions'] = align_regions(mapped, countries)
    return result


def display_values(key, codes, *, short=True):
    labels = dict(OPTIONS[key])
    # A stored label for a retired code falls back to the raw code, never a crash.
    return [(labels.get(code, code)).split(' / ')[0] if short else labels.get(code, code) for code in codes]


def parse_signals(value):
    return [line.strip() for line in re.split(r'[\n;；]+', value) if line.strip()]


def normalize_profile(profile):
    if not isinstance(profile, dict) or set(profile)-PROFILE_FIELDS-{'created_at', 'updated_at'}:
        raise ValueError('画像包含无法识别的字段。')
    if PROFILE_FIELDS-set(profile):
        raise ValueError('画像字段不完整，请检查后保存。')
    result = migrate_profile(profile)
    name = result['name']
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
        raise ValueError('画像名称请填写 1～100 个字符。')
    result['name'] = name.strip()
    for key in MULTI_FIELDS:
        values = result[key]
        allowed = dict(OPTIONS[key])
        if not isinstance(values, list) or any(not isinstance(code, str) or code not in allowed for code in values):
            raise ValueError(TITLES[key]+'含有不支持的选项。')
        result[key] = list(dict.fromkeys(values))
    if not isinstance(result['company_size'], str) or result['company_size'] not in dict(OPTIONS['company_size']):
        raise ValueError('请选择有效的企业规模。')
    if not result['countries'] and not result['regions']:
        raise ValueError('请选择目标地区或目标国家。')
    result['regions'] = align_regions(result['regions'], result['countries'])
    if not result['countries']:
        # A chosen region without specific countries means the whole region.
        result['countries'] = countries_of_regions(result['regions'])
    if result['priority'] not in ('高', '中', '低') or type(result['is_enabled']) is not bool:
        raise ValueError('优先级或启用状态无效。')
    if type(result['daily_quota']) is not int or result['daily_quota'] <= 0:
        raise ValueError('每日发现配额必须为正整数。')
    for key in ('required_signals', 'exclude_signals'):
        values = result[key]
        if not isinstance(values, list) or any(not isinstance(item, str) for item in values):
            raise ValueError('AI 条件请按多条文本填写。')
        result[key] = [item.strip() for item in values if item.strip()]
    return result
