"""Trusted built-in template choices shared by both customer workflows."""
from modules.email.vendor.registry import TEMPLATE_IDS
from .business_reference import template_reference


def template_options():
    result = []
    for identity in sorted(TEMPLATE_IDS):
        item = template_reference(identity)
        result.append({'id': identity, 'name': item.get('name', identity),
                       'showcase_models': item.get('showcase_models', [])})
    return result


def selected_template(value, default=None):
    value = default if value is None else value
    if not isinstance(value, str) or value.strip().lower() not in TEMPLATE_IDS:
        raise ValueError('请选择邮件生成器内置的有效模板。')
    return value.strip().lower()
