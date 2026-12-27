"""Disposable, scoped Fumamx snapshots, never a local customer master.

This is application-level isolation, not encryption or an ACL boundary. Only
successful online refreshes write this cache. Legacy clients.json is untouched.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import config
from utils.data_handler import load_json_data, save_json_data

FIELDS = (
    'company_name', 'short_name', 'short_code', 'bill_code', 'customer_key_id',
    'customer_id', 'address_detail', 'address_country', 'address_province_city',
    'attn', 'tel', 'email', 'whatsapp', 'region', 'owner',
)


def customer_scope(ctx):
    """No passwords/secrets in the key; changes in source or grants invalidate it."""
    perm = getattr(ctx, 'perm', None)
    settings = getattr(ctx, 'config_data', {}).get('fumamx_api_settings', {}) or {}
    if perm is None or not perm.username or not settings.get('enabled') or not settings.get('app_id'):
        return None
    user = perm.user
    scope = {
        'username': perm.username, 'role': perm.role, 'region': perm.region,
        'permissions': sorted(perm._perm_set),
        'assigned_operators': sorted(user.get('assigned_operators') or []),
        'app_id': str(settings['app_id']).strip(),
        'data_dir': os.path.normcase(os.path.abspath(config.DATA_DIR)),
    }
    return hashlib.sha256(json.dumps(scope, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


def _path(scope):
    # Leave room for the verified writer's same-directory UUID temp file under
    # Windows MAX_PATH. The full 256-bit scope is still checked in the envelope.
    return os.path.join(config.LOCAL_USER_DIR, 'customer_cache', scope[:32] + '.json')


def cacheable_customers(rows):
    if not isinstance(rows, list):
        raise ValueError('Invalid customer collection')
    result = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('company_name'), str) or not row['company_name'].strip():
            raise ValueError('Invalid customer record')
        cleaned = {}
        for field in FIELDS:
            value = row.get(field, '')
            if not isinstance(value, str):
                raise ValueError('Invalid customer field')
            cleaned[field] = value
        # The primary contact comes from the customer listing. Full contact
        # lists remain live-only; do not persist raw or arbitrary API fields.
        cleaned['contacts'] = []
        if cleaned['attn']:
            cleaned['contacts'] = [dict(contact_name=cleaned['attn'], tel=cleaned['tel'],
                email=cleaned['email'], whatsapp=cleaned['whatsapp'], is_primary=True)]
        result.append(cleaned)
    return result


def _display_time(value):
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        raise ValueError('Cache timestamp needs timezone')
    # Windows Python installations need not ship an IANA tzdata package.
    try:
        shanghai = ZoneInfo('Asia/Shanghai')
    except ZoneInfoNotFoundError:
        from datetime import timedelta
        shanghai = timezone(timedelta(hours=8))
    return instant.astimezone(shanghai).strftime('%Y-%m-%d %H:%M:%S') + '（上海时间）'


def load_customer_cache(ctx):
    scope = customer_scope(ctx)
    if scope is None:
        return [], '客户来源：孚盟未启用或会话不可用'
    try:
        data = load_json_data(_path(scope), {})
        if not getattr(data, '_json_writable', True):
            raise ValueError('Unreadable cache')
        if getattr(data, '_json_version', 'present') is None:
            return [], '客户来源：无可用缓存，请刷新孚盟客户'
        if not isinstance(data, dict) or data.get('schema') != 1 or data.get('scope') != scope:
            raise ValueError('Invalid cache envelope')
        timestamp = _display_time(data['fetched_at'])
        rows = ctx.perm.filter_clients(cacheable_customers(data['clients']))
        return rows, f'客户来源：只读离线缓存 {timestamp}；可能过期，请联网刷新'
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return [], '客户来源：缓存不可用，请联系管理员后联网刷新'


def save_customer_cache(ctx, customers):
    scope = customer_scope(ctx)
    if scope is None:
        return False
    try:
        rows = ctx.perm.filter_clients(cacheable_customers(customers))
        # Snapshot metadata preserves conflict / failed-read protection in the
        # existing verified atomic writer. A broken file is not silently reset.
        data = load_json_data(_path(scope), {})
        if not isinstance(data, dict):
            return False
        data.clear()
        data.update(schema=1, scope=scope, fetched_at=datetime.now(timezone.utc).isoformat(), clients=rows)
        return save_json_data(_path(scope), data)
    except (OSError, ValueError, TypeError):
        return False


def restore_customer_cache(ctx):
    # Invalidate pending refresh callbacks whenever configuration is reloaded.
    ctx.customer_refresh_generation = getattr(ctx, 'customer_refresh_generation', 0) + 1
    rows, status = load_customer_cache(ctx)
    ctx.clients_data = {'clients': rows}
    ctx.customer_cache_status = status
    ctx.customer_cache_scope = customer_scope(ctx)
