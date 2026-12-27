# -*- coding: utf-8 -*-
"""ISO 3166-1 country names in English and Chinese.

Used by shipping marks (唛头), export documents (CI & PL) and the PI form:

* ``country_code``      label (English / Chinese) -> ISO alpha-2
* ``country_cn``        English label -> Chinese display name
* ``country_en_name``   Chinese label -> English name
* ``address_en``        translate the Chinese country inside an address string
"""

from __future__ import annotations

import re
import unicodedata

# (alpha-2, English name, Chinese name)
COUNTRY_NAMES = [
    ('AD', 'Andorra', '安道尔'), ('AE', 'United Arab Emirates', '阿联酋'),
    ('AF', 'Afghanistan', '阿富汗'), ('AG', 'Antigua and Barbuda', '安提瓜和巴布达'),
    ('AL', 'Albania', '阿尔巴尼亚'), ('AM', 'Armenia', '亚美尼亚'),
    ('AO', 'Angola', '安哥拉'), ('AR', 'Argentina', '阿根廷'),
    ('AT', 'Austria', '奥地利'), ('AU', 'Australia', '澳大利亚'),
    ('AZ', 'Azerbaijan', '阿塞拜疆'), ('BA', 'Bosnia and Herzegovina', '波黑'),
    ('BB', 'Barbados', '巴巴多斯'), ('BD', 'Bangladesh', '孟加拉国'),
    ('BE', 'Belgium', '比利时'), ('BF', 'Burkina Faso', '布基纳法索'),
    ('BG', 'Bulgaria', '保加利亚'), ('BH', 'Bahrain', '巴林'),
    ('BI', 'Burundi', '布隆迪'), ('BJ', 'Benin', '贝宁'),
    ('BN', 'Brunei', '文莱'), ('BO', 'Bolivia', '玻利维亚'),
    ('BR', 'Brazil', '巴西'), ('BS', 'Bahamas', '巴哈马'),
    ('BT', 'Bhutan', '不丹'), ('BW', 'Botswana', '博茨瓦纳'),
    ('BY', 'Belarus', '白俄罗斯'), ('BZ', 'Belize', '伯利兹'),
    ('CA', 'Canada', '加拿大'), ('CD', 'Democratic Republic of the Congo', '刚果（金）'),
    ('CF', 'Central African Republic', '中非'), ('CG', 'Republic of the Congo', '刚果（布）'),
    ('CH', 'Switzerland', '瑞士'), ('CI', 'Ivory Coast', '科特迪瓦'),
    ('CL', 'Chile', '智利'), ('CM', 'Cameroon', '喀麦隆'),
    ('CN', 'China', '中国'), ('CO', 'Colombia', '哥伦比亚'),
    ('CR', 'Costa Rica', '哥斯达黎加'), ('CU', 'Cuba', '古巴'),
    ('CV', 'Cape Verde', '佛得角'), ('CY', 'Cyprus', '塞浦路斯'),
    ('CZ', 'Czech Republic', '捷克'), ('DE', 'Germany', '德国'),
    ('DJ', 'Djibouti', '吉布提'), ('DK', 'Denmark', '丹麦'),
    ('DO', 'Dominican Republic', '多米尼加'), ('DZ', 'Algeria', '阿尔及利亚'),
    ('EC', 'Ecuador', '厄瓜多尔'), ('EE', 'Estonia', '爱沙尼亚'),
    ('EG', 'Egypt', '埃及'), ('ER', 'Eritrea', '厄立特里亚'),
    ('ES', 'Spain', '西班牙'), ('ET', 'Ethiopia', '埃塞俄比亚'),
    ('FI', 'Finland', '芬兰'), ('FJ', 'Fiji', '斐济'),
    ('FR', 'France', '法国'), ('GA', 'Gabon', '加蓬'),
    ('GB', 'United Kingdom', '英国'), ('GE', 'Georgia', '格鲁吉亚'),
    ('GH', 'Ghana', '加纳'), ('GM', 'Gambia', '冈比亚'),
    ('GN', 'Guinea', '几内亚'), ('GQ', 'Equatorial Guinea', '赤道几内亚'),
    ('GR', 'Greece', '希腊'), ('GT', 'Guatemala', '危地马拉'),
    ('GW', 'Guinea-Bissau', '几内亚比绍'), ('GY', 'Guyana', '圭亚那'),
    ('HK', 'Hong Kong, China', '中国香港'), ('HN', 'Honduras', '洪都拉斯'),
    ('HR', 'Croatia', '克罗地亚'), ('HT', 'Haiti', '海地'),
    ('HU', 'Hungary', '匈牙利'), ('ID', 'Indonesia', '印度尼西亚'),
    ('IE', 'Ireland', '爱尔兰'), ('IL', 'Israel', '以色列'),
    ('IN', 'India', '印度'), ('IQ', 'Iraq', '伊拉克'),
    ('IR', 'Iran', '伊朗'), ('IS', 'Iceland', '冰岛'),
    ('IT', 'Italy', '意大利'), ('JM', 'Jamaica', '牙买加'),
    ('JO', 'Jordan', '约旦'), ('JP', 'Japan', '日本'),
    ('KE', 'Kenya', '肯尼亚'), ('KG', 'Kyrgyzstan', '吉尔吉斯斯坦'),
    ('KH', 'Cambodia', '柬埔寨'), ('KM', 'Comoros', '科摩罗'),
    ('KN', 'Saint Kitts and Nevis', '圣基茨和尼维斯'), ('KR', 'South Korea', '韩国'),
    ('KW', 'Kuwait', '科威特'), ('KY', 'Cayman Islands', '开曼群岛'),
    ('KZ', 'Kazakhstan', '哈萨克斯坦'), ('LA', 'Laos', '老挝'),
    ('LB', 'Lebanon', '黎巴嫩'), ('LC', 'Saint Lucia', '圣卢西亚'),
    ('LK', 'Sri Lanka', '斯里兰卡'), ('LR', 'Liberia', '利比里亚'),
    ('LS', 'Lesotho', '莱索托'), ('LT', 'Lithuania', '立陶宛'),
    ('LU', 'Luxembourg', '卢森堡'), ('LV', 'Latvia', '拉脱维亚'),
    ('LY', 'Libya', '利比亚'), ('MA', 'Morocco', '摩洛哥'),
    ('MD', 'Moldova', '摩尔多瓦'), ('ME', 'Montenegro', '黑山'),
    ('MG', 'Madagascar', '马达加斯加'), ('MK', 'North Macedonia', '北马其顿'),
    ('ML', 'Mali', '马里'), ('MM', 'Myanmar', '缅甸'),
    ('MN', 'Mongolia', '蒙古'), ('MO', 'Macao, China', '中国澳门'),
    ('MR', 'Mauritania', '毛里塔尼亚'), ('MT', 'Malta', '马耳他'),
    ('MU', 'Mauritius', '毛里求斯'), ('MV', 'Maldives', '马尔代夫'),
    ('MW', 'Malawi', '马拉维'), ('MX', 'Mexico', '墨西哥'),
    ('MY', 'Malaysia', '马来西亚'), ('MZ', 'Mozambique', '莫桑比克'),
    ('NA', 'Namibia', '纳米比亚'), ('NC', 'New Caledonia', '新喀里多尼亚'), ('NE', 'Niger', '尼日尔'),
    ('NG', 'Nigeria', '尼日利亚'), ('NI', 'Nicaragua', '尼加拉瓜'),
    ('NL', 'Netherlands', '荷兰'), ('NO', 'Norway', '挪威'),
    ('NP', 'Nepal', '尼泊尔'), ('NZ', 'New Zealand', '新西兰'),
    ('OM', 'Oman', '阿曼'), ('PA', 'Panama', '巴拿马'),
    ('PE', 'Peru', '秘鲁'), ('PF', 'French Polynesia', '法属波利尼西亚'), ('PG', 'Papua New Guinea', '巴布亚新几内亚'),
    ('PH', 'Philippines', '菲律宾'), ('PK', 'Pakistan', '巴基斯坦'),
    ('PL', 'Poland', '波兰'), ('PR', 'Puerto Rico', '波多黎各'),
    ('PT', 'Portugal', '葡萄牙'), ('PY', 'Paraguay', '巴拉圭'),
    ('QA', 'Qatar', '卡塔尔'), ('RO', 'Romania', '罗马尼亚'),
    ('RS', 'Serbia', '塞尔维亚'), ('RU', 'Russia', '俄罗斯'),
    ('RW', 'Rwanda', '卢旺达'), ('SA', 'Saudi Arabia', '沙特阿拉伯'),
    ('SC', 'Seychelles', '塞舌尔'), ('SD', 'Sudan', '苏丹'),
    ('SE', 'Sweden', '瑞典'), ('SG', 'Singapore', '新加坡'),
    ('SI', 'Slovenia', '斯洛文尼亚'), ('SK', 'Slovakia', '斯洛伐克'),
    ('SL', 'Sierra Leone', '塞拉利昂'), ('SN', 'Senegal', '塞内加尔'),
    ('SO', 'Somalia', '索马里'), ('SR', 'Suriname', '苏里南'),
    ('SV', 'El Salvador', '萨尔瓦多'), ('SY', 'Syria', '叙利亚'),
    ('SZ', 'Eswatini', '斯威士兰'), ('TD', 'Chad', '乍得'),
    ('TG', 'Togo', '多哥'), ('TH', 'Thailand', '泰国'),
    ('TJ', 'Tajikistan', '塔吉克斯坦'), ('TM', 'Turkmenistan', '土库曼斯坦'),
    ('TN', 'Tunisia', '突尼斯'), ('TR', 'Turkey', '土耳其'),
    ('TT', 'Trinidad and Tobago', '特立尼达和多巴哥'), ('TW', 'Taiwan, China', '中国台湾'),
    ('TZ', 'Tanzania', '坦桑尼亚'), ('UA', 'Ukraine', '乌克兰'),
    ('UG', 'Uganda', '乌干达'), ('US', 'United States', '美国'),
    ('UY', 'Uruguay', '乌拉圭'), ('UZ', 'Uzbekistan', '乌兹别克斯坦'),
    ('VE', 'Venezuela', '委内瑞拉'), ('VN', 'Vietnam', '越南'),
    ('YE', 'Yemen', '也门'), ('ZA', 'South Africa', '南非'),
    ('ZM', 'Zambia', '赞比亚'), ('ZW', 'Zimbabwe', '津巴布韦'),
]

# Extra markets and territories used by the 2026-11 target-market checklist but
# absent from the ISO 3166-1 list above (or named differently by the checklist).
COUNTRY_NAMES += [
    ('AX', 'Aland Islands', '奥兰群岛'),
    ('EH', 'Western Sahara', '西撒哈拉'),
    ('FM', 'Federated States of Micronesia', '密克罗尼西亚联邦'),
    ('FO', 'Faroe Islands (Denmark)', '法罗群岛'),
    ('GF', 'French Guiana (France)', '法属圭亚那'),
    ('GI', 'Gibraltar', '直布罗陀'),
    ('KP', 'North Korea', '朝鲜'),
    ('LI', 'Liechtenstein', '列支敦士登'),
    ('MC', 'Monaco', '摩纳哥'),
    ('MH', 'Marshall Islands', '马绍尔群岛'),
    ('PS', 'Palestine', '巴勒斯坦'),
    ('PW', 'Palau', '帕劳'),
    ('RE', 'Reunion (France)', '留尼汪'),
    ('SH', 'Saint Helena (UK)', '圣赫勒拿'),
    ('SM', 'San Marino', '圣马力诺'),
    ('SS', 'South Sudan', '南苏丹'),
    ('ST', 'Sao Tome and Principe', '圣多美和普林西比'),
    ('TL', 'East Timor', '东帝汶'),
    ('VA', 'Vatican City', '梵蒂冈'),
    ('XK', 'Kosovo', '科索沃'),
]

# Extra Chinese labels 孚盟 / 业务员常写，但不在上表里的叫法
ZH_ALIASES = {
    '阿拉伯联合酋长国': 'AE', '阿拉伯联合酋长国（阿联酋）': 'AE',
    '美利坚合众国': 'US', '大不列颠': 'GB', '俄罗斯联邦': 'RU', '英格兰': 'GB',
    '越南社会主义共和国': 'VN', '斯里兰卡民主社会主义共和国': 'LK',
    '捷克共和国': 'CZ', '南韩': 'KR', '大韩民国': 'KR',
    '孟加拉': 'BD', '印尼': 'ID', '沙特': 'SA',
    '香港': 'HK', '中国香港特别行政区': 'HK', '台湾': 'TW', '澳门': 'MO',
    '刚果金': 'CD', '刚果布': 'CG', '象牙海岸': 'CI', '缅甸联邦': 'MM',
    '新卡里多尼亚': 'NC', '法属波利尼西亚群岛': 'PF',
    '斐济群岛': 'FJ', '刚果民主共和国': 'CD', '刚果共和国': 'CG',
    '多民族玻利维亚国': 'BO', '斯威士兰王国': 'SZ', '东帝汶民主共和国': 'TL',
    '前南斯拉夫马其顿共和国': 'MK', '马其顿': 'MK',
}

# English label (canonical) -> ISO alpha-2
ISO_COUNTRIES = {en: code for code, en, _ in COUNTRY_NAMES}

# Chinese name -> ISO alpha-2
ISO_COUNTRIES_ZH = {zh: code for code, _, zh in COUNTRY_NAMES}
ISO_COUNTRIES_ZH.update(ZH_ALIASES)

# ISO alpha-2 -> Chinese display name
CODE_ZH = {code: zh for code, _, zh in COUNTRY_NAMES}

# ISO alpha-2 -> English canonical name
EN_BY_CODE = {code: en for code, en, _ in COUNTRY_NAMES}

# English short forms still seen in old records and hand typed destinations
_EXTRA_EN = {
    'USA': 'US', 'US': 'US', 'U.S.A.': 'US', 'UNITED STATES OF AMERICA': 'US',
    'UK': 'GB', 'GREAT BRITAIN': 'GB', 'ENGLAND': 'GB',
    'UAE': 'AE', 'VIET NAM': 'VN', 'RUSSIA FEDERATION': 'RU',
    'KOREA': 'KR', 'SOUTH KOREA': 'KR', 'CZE': 'CZ', 'CZECHIA': 'CZ',
    'TURKIYE': 'TR', 'MACAU': 'MO', 'HONGKONG': 'HK',
}


def _fold(value):
    """Normalise a country label for matching (width, case, spaces, dots)."""
    text = unicodedata.normalize('NFKC', str(value or '')).strip()
    for noise in ('.', '　'):
        text = text.replace(noise, ' ')
    return ' '.join(text.split()).casefold()


_FOLDED = {}
for _name, _code in list(ISO_COUNTRIES.items()) + list(ISO_COUNTRIES_ZH.items()):
    _FOLDED.setdefault(_fold(_name), _code)
for _name, _code in _EXTRA_EN.items():
    _FOLDED.setdefault(_fold(_name), _code)


def _has_cjk(text):
    return any('\u4e00' <= char <= '\u9fff' for char in text)


_POLITICAL_SUFFIXES = ('人民共和国', '联邦共和国', '共和国', '联合酋长国', '大公国',
                       '苏丹国', '王国', '合众国', '联邦')


def country_code(value):
    """Return (iso2, resolved).

    ``resolved`` is False when the label is unknown; the caller is expected to
    warn the operator and fall back to the first two letters of their input.
    """
    text = str(value or '').strip()
    if not text:
        return '', False
    folded = _fold(text)
    code = _FOLDED.get(folded)
    if code:
        return code, True
    # CRM records sometimes spell the full political name (安哥拉共和国).
    for suffix in _POLITICAL_SUFFIXES:
        if text.endswith(suffix) and len(text) > len(suffix):
            code = _FOLDED.get(_fold(text[:-len(suffix)].strip()))
            if code:
                return code, True
    if len(text) == 2 and text.isascii() and text.isalpha() and text.upper() in EN_BY_CODE:
        return text.upper(), True
    letters = [char for char in text if char.isascii() and char.isalpha()]
    if len(letters) >= 2:
        return ''.join(letters[:2]).upper(), False
    return '', False


def country_cn(value):
    """Chinese display name for a destination label.

    ``India`` -> ``印度``; a label that is already Chinese, or cannot be
    recognised, is returned unchanged so the operator still sees what was
    written on the document.
    """
    text = str(value or '').strip()
    if not text or _has_cjk(text):
        return text
    code, resolved = country_code(text)
    if resolved:
        name = CODE_ZH.get(code)
        if name:
            return name
    return text


def country_en_name(value):
    """English canonical name for a Chinese (or English) country label.

    ``阿拉伯联合酋长国（阿联酋）`` -> ``United Arab Emirates``.  Unknown labels
    return the original text so nothing is silently invented.
    """
    text = str(value or '').strip()
    if not text:
        return ''
    candidates = [text]
    if _has_cjk(text):
        stripped = _PARENS.sub(' ', text).strip()
        if stripped and stripped != text:
            candidates.append(stripped)
        code = ZH_ALIASES.get(text)
        if code:
            return EN_BY_CODE.get(code, text)
    for candidate in candidates:
        code, resolved = country_code(candidate)
        if resolved:
            name = EN_BY_CODE.get(code)
            if name:
                return name
    return text


_PARENS = re.compile(r'[（(][^（()）]*[)）]')

# Longest first so 阿拉伯联合酋长国 wins over 阿联酋 and 中国香港 over 中国.
_ZH_NAMES_BY_LENGTH = sorted(
    (name for name in ISO_COUNTRIES_ZH if _has_cjk(name)), key=len, reverse=True
)


def address_en(text):
    """Translate Chinese country names inside a free-form address.

    The address otherwise keeps its original wording, separators and line
    breaks; only recognised country names are replaced, leftover Chinese
    aliases in brackets are dropped and duplicated country names are removed.
    """
    source = str(text or '')
    if not source or not _has_cjk(source):
        return source
    result = source
    for name in _ZH_NAMES_BY_LENGTH:
        if name in result:
            code = ISO_COUNTRIES_ZH[name]
            english = EN_BY_CODE.get(code)
            if english:
                result = result.replace(name, english)
    result = _PARENS.sub('', result)
    result = _drop_leading_code(result)
    result = _dedupe_country(result)
    return result


def _drop_leading_code(text):
    """``AE, United Arab Emirates`` -> ``United Arab Emirates``."""
    match = re.match(r'^\s*([A-Za-z]{2})\s*,\s*(.+)$', text, re.S)
    if not match:
        return text
    code, resolved = country_code(match.group(1))
    if not resolved:
        return text
    english = EN_BY_CODE.get(code, '')
    if english and _fold(english) in _fold(match.group(2)):
        return match.group(2).strip()
    return text


def _dedupe_country(text):
    """Drop a repeated country segment such as ``Selangor, Malaysia, Malaysia``."""
    pieces = []
    seen_countries = set()
    for raw in re.split(r'(,\s*|\n)', text):
        if raw.startswith(','):
            pieces.append(raw)
            continue
        if raw == '\n':
            pieces.append(raw)
            continue
        segment = raw.strip()
        folded = _fold(segment)
        code = _FOLDED.get(folded)
        if segment and code:
            if code in seen_countries:
                # Drop the segment but keep its leading space so the next
                # separator does not glue two words together.
                if raw[:1].isspace():
                    pieces.append(' ')
                continue
            seen_countries.add(code)
        pieces.append(raw)
    cleaned = ''.join(pieces)
    cleaned = re.sub(r'[ \t]{2,}', ' ', cleaned)
    cleaned = re.sub(r'\s*,\s*(?=,|\n|$)', '', cleaned)
    cleaned = re.sub(r'\n{2,}', '\n', cleaned)
    return cleaned.strip(' ,\n')


def is_chinese_text(text):
    """True when the label contains Chinese characters."""
    return _has_cjk(str(text or ''))
