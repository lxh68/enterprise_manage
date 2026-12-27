"""Validation and fixed-point calculations for the quotation workbench."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import re


MARKUP = Decimal('0.05')
# Supported freight settlement currencies and their minor-unit precision.
CURRENCIES = dict.fromkeys(('CNY', 'USD', 'EUR', 'GBP', 'HKD', 'SGD', 'AUD', 'CAD',
                             'CHF', 'AED', 'SAR', 'THB', 'MYR', 'INR', 'ZAR', 'NZD'), 2)
CURRENCIES.update(JPY=0, KRW=0, VND=0, KWD=3, BHD=3, OMR=3)
VOLUME_UNITS = {'m³': Decimal(1), 'L': Decimal('0.001'), 'cm³': Decimal('0.000001')}
WEIGHT_UNITS = {'kg': Decimal(1), 'g': Decimal('0.001'), 't': Decimal(1000)}
REQUIREMENT_FIELDS = {
    'customer', 'customer_id', 'address', 'destination', 'boxes', 'volume', 'volume_unit',
    'weight', 'weight_unit', 'transport', 'items', 'notes', 'source', 'external_id',
    'recipient', 'phone',
}
CHANNEL_FIELDS = {'provider', 'name', 'transport', 'contact', 'phone', 'coverage', 'notes'}
QUOTE_FIELDS = {'channel_id', 'transport', 'base', 'extras', 'currency', 'fee_scope', 'transit',
                'valid_until', 'quoted_at', 'service', 'notes', 'source_reply', 'cost_pending', 'carrier_name'}


def fields(value, required=(), optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
        raise ValueError('请求字段缺失或存在不支持的字段')
    return value


def string(value, label, limit=160, *, required=False):
    if not isinstance(value, str) or len(value) > limit or '\x00' in value:
        raise ValueError(f'{label}格式无效或超过长度限制')
    value = value.strip()
    if required and not value:
        raise ValueError(f'请填写{label}')
    return value


def integer(value, label, minimum=0, maximum=1_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'{label}须为 {minimum}–{maximum} 的整数')
    return value


def flag(value):
    if type(value) is not bool:
        raise ValueError('状态标记无效')
    return value


def token(value):
    if not isinstance(value, str) or not re.fullmatch('[a-f0-9]{32}', value):
        raise ValueError('记录标识无效')
    return value


def number(value, label, places=6, *, positive=False):
    pattern = r'[0-9]{1,12}' + (rf'(?:\.[0-9]{{1,{places}}})?' if places else '')
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f'{label}须为有效的非负数，最多 {places} 位小数')
    result = Decimal(value)
    if positive and not result:
        raise ValueError(f'{label}须大于零')
    return result


def normalized(value):
    return format(value.normalize(), 'f')


def local_today():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def feedback_deadline(created_at, carrier_deadline=''):
    local_date = datetime.fromisoformat(created_at).astimezone(timezone(timedelta(hours=8))).date()
    friday = (local_date + timedelta(days=4 - local_date.weekday())).isoformat()
    return min(friday, carrier_deadline) if carrier_deadline else friday


def day(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('日期格式须为 YYYY-MM-DD')
    return date.fromisoformat(value).isoformat()


def quote_time(value):
    if not isinstance(value, str) or len(value) > 35:
        raise ValueError('报价时间须包含时区')
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError('报价时间须包含时区')
    return parsed.astimezone(timezone.utc).isoformat(timespec='seconds')


def requirement(value, *, complete=False):
    fields(value, optional=REQUIREMENT_FIELDS)
    result = {key: string(value.get(key, ''), label, limit, required=complete and needed)
              for key, label, limit, needed in (
                  ('customer', '客户名称', 160, True), ('customer_id', '客户标识', 128, False),
                  ('recipient', '客户收件人', 160, False), ('phone', '联系电话', 80, False),
                  ('address', '客户地址', 500, True), ('destination', '目的国家或地区', 160, True),
                  ('transport', '运输方式', 120, False), ('notes', '特殊运输要求', 2000, False),
                  ('source', '外部来源', 80, False), ('external_id', '外部业务标识', 180, False))}
    if bool(result['source']) != bool(result['external_id']):
        raise ValueError('外部业务来源和标识须同时填写')
    result['boxes'] = integer(value.get('boxes', 0), '包装总箱数', int(complete))
    for measure, units, default in (('volume', VOLUME_UNITS, 'm³'), ('weight', WEIGHT_UNITS, 'kg')):
        unit = value.get(measure + '_unit', default)
        if not isinstance(unit, str) or unit not in units:
            raise ValueError('体积或重量计量单位无效')
        result[measure + '_unit'] = unit
        result[measure] = normalized(number(value.get(measure, '0'), '货物总' + ('体积' if measure == 'volume' else '重量'),
                                             positive=complete))
    items = value.get('items', [])
    if not isinstance(items, list) or len(items) > 100 or (complete and not items):
        raise ValueError('请填写产品明细，每次询价最多 100 条')
    result['items'] = []
    for item in items:
        fields(item, ('name', 'model', 'quantity'))
        entry = {'name': string(item['name'], '产品名称'), 'model': string(item['model'], '产品型号'),
                 'quantity': integer(item['quantity'], '产品数量', int(complete))}
        if complete and not (entry['name'] or entry['model']):
            raise ValueError('产品名称和型号至少填写一项')
        result['items'].append(entry)
    return result


def channel(value):
    fields(value, ('provider', 'name', 'transport'), CHANNEL_FIELDS)
    return {key: string(value.get(key, ''), label, limit, required=key in ('provider', 'name', 'transport'))
            for key, label, limit in (
                ('provider', '物流服务商', 160), ('name', '渠道名称', 160), ('transport', '运输方式', 250),
                ('contact', '联系人', 160), ('phone', '联系方式', 160), ('coverage', '服务范围', 500),
                ('notes', '渠道备注', 1000))}


def money(value, currency):
    return format(value.quantize(Decimal(1).scaleb(-CURRENCIES[currency]), rounding=ROUND_HALF_UP), 'f')


def markup(cost, currency):
    return money(Decimal(cost) * (1 + MARKUP), currency)


def quotation(value):
    fields(value, ('channel_id', 'transport', 'base', 'currency', 'fee_scope', 'transit', 'quoted_at'), QUOTE_FIELDS)
    currency = value['currency']
    if not isinstance(currency, str) or currency not in CURRENCIES:
        raise ValueError('请选择受支持的核算币种')
    base = number(value['base'], '基础运费', CURRENCIES[currency])
    extras = number(value.get('extras', '0'), '附加费用', CURRENCIES[currency])
    if base + extras <= 0:
        raise ValueError('物流总成本须大于零')
    quoted = quote_time(value['quoted_at'])
    valid = day(value['valid_until']) if value.get('valid_until') else ''
    if valid and valid < datetime.fromisoformat(quoted).astimezone(timezone(timedelta(hours=8))).date().isoformat():
        raise ValueError('报价有效期早于报价日期')
    return {'channel_id': token(value['channel_id']) if value['channel_id'] != '' else '', 'currency': currency,
            'base': money(base, currency), 'extras': money(extras, currency),
            'cost': money(base + extras, currency),
            'transport': string(value['transport'], '运输方式', required=True),
            'fee_scope': string(value['fee_scope'], '费用口径', 350, required=True),
            'transit': string(value['transit'], '预计运输时效', required=True),
            'carrier_name': string(value.get('carrier_name', ''), '物流公司', 120),
            'service': string(value.get('service', ''), '对客运输服务说明', 500),
            'notes': string(value.get('notes', ''), '内部报价备注', 1000),
            'source_reply': string(value.get('source_reply', ''), 'QQ 报价原文', 4000),
            'cost_pending': flag(value.get('cost_pending', False)),
            'quoted_at': quoted, 'valid_until': valid}


def transport_matches(requested, actual):
    def normalize(value):
        value = re.sub(r'[\s()（）/\-]', '', value.casefold())
        carrier = value.removeprefix('快递').removesuffix('快递')
        return '快递' + carrier if carrier in ('dhl', 'fedex', 'tnt', 'ups') else value

    requested, actual = normalize(requested), normalize(actual)
    if requested in ('海运', '空运'):
        return actual in (requested, requested + 'ddp')
    if requested == '快递':
        return actual in ('快递', '快递dhl', '快递fedex', '快递tnt', '快递ups')
    return not requested or requested == actual


def quote_comparison_issue(terms, requested):
    if not transport_matches(requested, terms['transport']):
        return '运输方式不符'
    if terms.get('cost_pending'):
        return '费用待确认'
    if terms['valid_until'] and terms['valid_until'] < local_today():
        return '报价已过期'
    return ''


def cargo_scope(requirement):
    def label(value):
        return ' '.join(value.casefold().split())

    quantities = {}
    for item in requirement['items']:
        model = label(item['model'])
        key = ('model', model) if model else ('name', label(item['name']))
        quantities[key] = quantities.get(key, 0) + item['quantity']
    customer = label(requirement['customer_id'])
    return (customer or label(requirement['customer']), label(requirement['destination']),
            label(requirement['address']), requirement['boxes'],
            Decimal(requirement['volume']) * VOLUME_UNITS[requirement['volume_unit']],
            Decimal(requirement['weight']) * WEIGHT_UNITS[requirement['weight_unit']], quantities)
