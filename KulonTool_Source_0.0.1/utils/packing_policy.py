"""Validation for the company-wide gross-weight allowance."""
import math

DEFAULT_GROSS_WEIGHT_BUFFER_RATE = 0.03
GROSS_WEIGHT_BUFFER_KEY = 'gross_weight_buffer_rate'


def validate_gross_weight_buffer_rate(value):
    if isinstance(value, bool):
        raise ValueError('毛重余量必须是 0% 至 100% 的有限数字')
    try:
        rate = float(value)
    except (TypeError, ValueError):
        raise ValueError('毛重余量必须是 0% 至 100% 的有限数字') from None
    if not math.isfinite(rate) or not 0 <= rate <= 1:
        raise ValueError('毛重余量必须是 0% 至 100% 的有限数字')
    return rate


def gross_weight_buffer_from_rates(rates):
    try:
        return validate_gross_weight_buffer_rate(rates.get(
            GROSS_WEIGHT_BUFFER_KEY, DEFAULT_GROSS_WEIGHT_BUFFER_RATE))
    except (ValueError, AttributeError):
        return DEFAULT_GROSS_WEIGHT_BUFFER_RATE
