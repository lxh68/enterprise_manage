import re
import math
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP, localcontext
from datetime import datetime, timedelta

# packing 字符串支持两种体积单位后缀：CUFT 或 CBM
# 例：
#   0.695Kg;18pcs/12.5Kg/0.671CUFT   ← 体积按 CUFT 存
#   0.695Kg;18pcs/12.5Kg/0.019CBM    ← 体积按 CBM (m³) 存
# 解析后内部统一同时返回 cuft 和 ctn_cbm 字段，向下游兼容。
PACKING_FORMAT_RE = re.compile(
    r"^\s*([0-9]+(?:\.[0-9]+)?)\s*Kg\s*;\s*"
    r"([0-9]+)\s*pcs\s*/\s*"
    r"([0-9]+(?:\.[0-9]+)?)\s*Kg\s*/\s*"
    r"([0-9]+(?:\.[0-9]+)?)\s*(CUFT|CBM)\s*$",
    re.IGNORECASE,
)

# 1 CUFT = 0.02832 CBM(m³)
_CUFT_TO_CBM = 0.02832

_AMOUNT_RE = re.compile(r'[+-]?(?:(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
_CURRENCY_RE = re.compile(r'^(?:USD|HKD|AUD|CAD|SGD|CNY|RMB|EUR|GBP|JPY|US\$|HK\$|A\$|C\$|S\$|[$￥¥€£₹₩₽฿₫])\s*', re.I)


def decimal_amount(value, *, strict=False):
    """Parse the entire amount, preserving sign. Preview invalids are zero;
    exports use strict=True and reject invalid/nonfinite/out-of-range values.
    Empty fields retain their existing zero meaning. JSON stays numeric.
    """
    try:
        if value is None or isinstance(value, str) and not value.strip():
            return Decimal(0)
        if isinstance(value, bool):
            raise ValueError('布尔值不是金额')
        text = str(value).strip()
        if len(text) > 512:
            raise ValueError('金额过长')
        sign = ''
        if text[:1] in ('+', '-'):
            sign, text = text[0], text[1:].lstrip()
        text = _CURRENCY_RE.sub('', text, count=1)
        text = sign + text
        if not _AMOUNT_RE.fullmatch(text):
            raise ValueError('金额格式错误')
        result = Decimal(text.replace(',', ''))
        converted = float(result)
        if not result.is_finite() or not math.isfinite(converted) or result and converted == 0:
            raise ValueError('金额不是有限可存储数值')
        return result
    except (ValueError, TypeError, InvalidOperation, OverflowError):
        if strict:
            raise ValueError('金额/数量格式错误，请输入有限数值（支持负号、规范千分位和科学计数）') from None
        return Decimal(0)

def parse_amount(value, *, strict=False):
    amount = decimal_amount(value, strict=strict)
    result = float(amount)
    if strict and Decimal(str(result)) != amount:
        raise ValueError('输入精度超出当前数值存储能力，请减少有效位数')
    return result


def money_amount(value, *, strict=False):
    amount = decimal_amount(value, strict=strict)
    with localcontext() as context:
        context.prec = max(32, amount.adjusted() + 8, len(amount.as_tuple().digits) + 8)
        result = amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if strict and Decimal(str(float(result))) != result:
        raise ValueError('金额超出当前数值存储精度，无法无损保存到分')
    return result.copy_abs() if not result else result


def line_amount(qty, unit_price, *, strict=False):
    with localcontext() as context:
        context.prec = 1024
        return money_amount(decimal_amount(qty, strict=strict) * decimal_amount(unit_price, strict=strict), strict=strict)


def money_total(values, *, strict=False):
    with localcontext() as context:
        context.prec = 1024
        return money_amount(sum((money_amount(value, strict=strict) for value in values), Decimal(0)), strict=strict)


def fee_display_and_amount(value):
    """Optional fee field on quotes (freight, CO.&B/L) that may hold pending text.

    A numeric entry parses to ('1234.50', Decimal('1234.50'), True). ``TBD``
    is the only pending marker and contributes zero to the total; other text
    remains an input error instead of silently becoming a fee label.
    Empty -> ('', Decimal(0), False).
    """
    text = str(value or '').strip()
    if not text:
        return '', Decimal(0), False
    if text.casefold() == 'tbd':
        return 'TBD', Decimal(0), False
    amount = money_amount(text, strict=True)
    return f'{amount:.2f}', amount, True


def merge_invoice_fees(orders):
    """Sum rounded fee items; a stored zero/negative total is intentional."""
    result = {}
    for target, alias in (('bank_fee', 'bank_fee'), ('freight_fee', 'freight'), ('co_bl_fee', 'co_bl_fee')):
        result[target] = float(money_total([(order.get('fees') or {}).get(target, (order.get('fees') or {}).get(alias, 0)) for order in orders], strict=True))
    result['freight'] = result['freight_fee']
    totals = []
    for order in orders:
        fees = order.get('fees') or {}
        total = stored_invoice_total(fees)
        if total in (None, ''):
            total = money_total([product.get('line_amount', product.get('total_price', 0)) for product in order.get('products') or []]
                                + [fees.get('bank_fee'), fees.get('freight_fee', fees.get('freight')), fees.get('co_bl_fee')], strict=True)
        totals.append(total)
    result['total_price'] = result['total_amount'] = float(money_total(totals, strict=True))
    return result


def stored_invoice_total(fees):
    value = fees.get('total_price')
    return fees.get('total_amount') if value in (None, '') else value

def normalize_packing_input(packing_str):
    """
    校验 + 标准化 packing 字符串。保留原始体积单位（CUFT 或 CBM）。
    """
    match = PACKING_FORMAT_RE.match(packing_str or "")
    if not match:
        return None
    unit_kg, pcs, ctn_kg, vol, vol_unit = match.groups()
    return f"{unit_kg}Kg;{pcs}pcs/{ctn_kg}Kg/{vol}{vol_unit.upper()}"

def parse_packing_components(packing_str):
    """
    解析 packing 字符串，返回各组件值。
    无论原始体积单位是 CUFT 还是 CBM，输出 dict 中都同时给出 cuft 和 ctn_cbm，
    下游模块可直接使用既有的 'cuft' 字段，无需关心源单位。
    """
    match = PACKING_FORMAT_RE.match(packing_str or "")
    if not match:
        return None
    unit_kg_str, pcs_str, ctn_kg_str, vol_str, vol_unit_str = match.groups()
    try:
        vol_value = float(vol_str)
        vol_unit = vol_unit_str.upper()
        if vol_unit == "CBM":
            ctn_cbm = vol_value
            cuft = vol_value / _CUFT_TO_CBM
        else:  # CUFT
            cuft = vol_value
            ctn_cbm = vol_value * _CUFT_TO_CBM
        return {
            "unit_kg": float(unit_kg_str),
            "pcs_per_carton": int(pcs_str),
            "ctn_kg": float(ctn_kg_str),
            "cuft": cuft,
            "ctn_cbm": ctn_cbm,
            "volume_unit": vol_unit,  # 原始单位（"CUFT" 或 "CBM"）
        }
    except (TypeError, ValueError):
        return None

def calculate_quotation_valid_date():
    today = datetime.now()
    future_date_raw = today + timedelta(days=15)
    day = future_date_raw.day
    final_day = math.ceil(day / 5) * 5

    try:
        valid_date = future_date_raw.replace(day=final_day)
    except ValueError:
        first_day_next_month = (future_date_raw.replace(day=1) + timedelta(days=32)).replace(day=1)
        valid_date = first_day_next_month.replace(day=5)
            
    return valid_date.strftime("%d-%b-%y").replace(" ", "-")


def calculate_gross_weight_with_buffer(ctn_kg, pcs_per_carton, qty, buffer_rate=None):
    """Per-unit gross weight * qty, with the loaded allowance (legacy default +3%)."""
    if buffer_rate is None:
        from utils.freight_rates import get_gross_weight_buffer_rate
        buffer_rate = get_gross_weight_buffer_rate()
    from utils.packing_policy import validate_gross_weight_buffer_rate
    buffer_rate = validate_gross_weight_buffer_rate(buffer_rate)
    try:
        ctn_kg = float(ctn_kg or 0)
        pcs_per_carton = float(pcs_per_carton or 0)
        qty = float(qty or 0)
    except (TypeError, ValueError):
        return 0.0
    if not all(math.isfinite(v) and v > 0 for v in (ctn_kg, pcs_per_carton, qty)):
        return 0.0
    total_gw = (Decimal(str(ctn_kg)) / Decimal(str(pcs_per_carton))) * Decimal(str(qty)) * (Decimal('1') + Decimal(str(buffer_rate)))
    return float(total_gw.quantize(Decimal('0.01'), rounding=ROUND_CEILING))


def round_up_cbm(value, step=0.005):
    """
    Round CBM upward by fixed step.
    Default step is 0.005 so 0.242 -> 0.245, 0.246 -> 0.250.
    """
    try:
        amount = Decimal(str(value or 0))
        increment = Decimal(str(0.005 if step is None else step))
        if not amount.is_finite() or not increment.is_finite() or amount <= 0 or increment <= 0:
            return 0.0
        # Only floating calculations get a four-ULP boundary correction.
        # Explicit decimal/string inputs just above a boundary still round up.
        if isinstance(value, float) and math.isfinite(value) and math.isfinite(float(increment)) and float(increment) > 0:
            ratio = value / float(increment)
            if math.isfinite(ratio):
                nearest = round(ratio)
                boundary = float(increment * nearest)
                if abs(value - boundary) <= 4 * max(math.ulp(value), math.ulp(boundary)):
                    amount = increment * nearest
        with localcontext() as context:
            context.prec = 1024
            rounded = (amount / increment).to_integral_value(rounding=ROUND_CEILING) * increment
        return float(rounded) if math.isfinite(float(rounded)) else 0.0
    except (TypeError, ValueError, InvalidOperation, OverflowError):
        return 0.0


def calculate_lcl_carton_adjustments(products_data):
    """
    LCL拼箱箱数计算：
    - 先计算每个产品整箱数: floor(qty / pcs_per_carton)
    - 剩余部分转成分数: (qty % pcs_per_carton) / pcs_per_carton
    - 需要补的拼箱数: ceil(所有剩余分数之和)
    - 补箱分配规则: 按剩余分数从大到小分配（同分时按数量大者优先）
    - 返回: (每个产品最终箱数列表, 是否触发<1箱人工提醒)
    """
    if not products_data:
        return [], False

    carton_counts = []
    remainder_items = []
    total_fraction = 0.0

    for idx, product in enumerate(products_data):
        qty = float(product.get("qty", 0) or 0)
        pcs_per_ctn = int(product.get("pcs_per_carton", 0) or 0)
        if qty <= 0 or pcs_per_ctn <= 0:
            carton_counts.append(0)
            continue

        full_cartons = int(qty // pcs_per_ctn)
        remainder = qty - (full_cartons * pcs_per_ctn)
        remainder_fraction = (remainder / pcs_per_ctn) if remainder > 0 else 0.0

        carton_counts.append(full_cartons)
        total_fraction += remainder_fraction
        if remainder_fraction > 0:
            remainder_items.append((idx, remainder_fraction, qty))

    extra_cartons = int(math.ceil(total_fraction)) if total_fraction > 0 else 0
    if extra_cartons > 0 and remainder_items:
        remainder_items.sort(key=lambda item: (item[1], item[2]), reverse=True)
        for i in range(min(extra_cartons, len(remainder_items))):
            target_idx = remainder_items[i][0]
            carton_counts[target_idx] += 1

    needs_manual_warning = 0 < total_fraction < 1
    return carton_counts, needs_manual_warning
