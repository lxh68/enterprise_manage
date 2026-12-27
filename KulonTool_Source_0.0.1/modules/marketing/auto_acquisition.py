# -*- coding: utf-8 -*-
"""Overnight automatic acquisition: random persona, serial analysis, capped per night.

This module is pure policy/state: no CRM, search, AI, UI or storage engine. The
server scheduler (``controlled.marketing_auto``) owns the provider calls, and the
desktop only toggles the switch owned by the account.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import random

SHANGHAI = timezone(timedelta(hours=8))
DEPARTMENT = '国际商务部'
START_HOUR = 22
NIGHT_LIMIT = 30
PROFILE_NAME = '自动获客画像'
BATCH = 3
SEARCHES = 3


def now_shanghai(clock=None):
    value = (clock or (lambda: datetime.now(SHANGHAI)))()
    if value.tzinfo is None:
        raise ValueError('自动获客时间必须包含时区')
    return value.astimezone(SHANGHAI)


def night_of(moment):
    """The night a run belongs to: after midnight still belongs to the previous evening."""
    day = moment.date()
    return day - timedelta(days=1) if moment.hour < 6 else day


def eligible(user):
    """Only an enabled 国际商务部 salesperson with a region may run auto acquisition.

    A blank region is a defensive guard: without it the persona would fall back
    to a random market and search other salespeople's countries. Today every
    国际商务部 account already has a region, so this changes no live account.
    """
    if not isinstance(user, dict):
        return False
    return (user.get('role') == 'salesperson' and user.get('enabled') is not False
            and user.get('must_change_password') is not True
            and user.get('department_name') == DEPARTMENT
            and bool(str(user.get('region') or '').strip()))


def due(moment, state):
    """One run per night, starting at 22:00 Shanghai; a missed night may catch up before 06:00."""
    night = night_of(moment).isoformat()
    if state.get('last_night') == night:
        return False
    if moment.hour >= START_HOUR or moment.hour < 6:
        return True
    return False


def default_state():
    return {'enabled': True, 'last_night': '', 'added': 0, 'running': False,
            'progress': '', 'message': '', 'profile': {}, 'updated_at': ''}


def load_state(directory):
    path = Path(directory) / 'auto_acquisition.json'
    state = default_state()
    try:
        stored = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return state
    if isinstance(stored, dict):
        for key in state:
            if key in stored:
                state[key] = stored[key]
    # A service restart never inherits a stale "running" flag.
    state['running'] = False
    if not isinstance(state.get('enabled'), bool):
        state['enabled'] = True
    return state


def save_state(directory, state):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'auto_acquisition.json'
    payload = dict(state, updated_at=now_shanghai().isoformat(timespec='seconds'))
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temporary, path)
    state['updated_at'] = payload['updated_at']
    return state


def _pick(rng, values, low, high):
    count = rng.randint(low, min(high, len(values)))
    return rng.sample(list(values), count)


def random_profile(rng=None, region=None):
    """Build a valid persona from the configured options for tonight's search.

    The persona is deliberately narrow (one region, a few countries, one or two
    industries) so discovered customers still fit what the salesperson sells.

    ``region`` is the authenticated account's Chinese region label. When given,
    the market and countries are restricted to that account's own region. Use
    ``REGION_COUNTRIES`` from profiles (the 17-country 东澳 market includes SG),
    never the shorter legacy table in customer_policy. With no region the old
    behaviour is preserved for other callers.
    """
    from .profiles import (BUSINESS_RELEVANCE, DEFAULT_PROFILE, OPTIONS, PROCUREMENT_HINT,
                           POWER_HINT, REGION_COUNTRIES, REGIONS)
    from .customer_policy import REGION_MARKETS

    rng = rng or random.Random()
    regions = [code for code, _ in REGIONS]
    forced = None
    if region:
        markets = REGION_MARKETS.get(str(region).strip()) or []
        if markets and markets[0] in REGION_COUNTRIES:
            forced = markets[0]
    market = forced or rng.choice(regions)
    countries = _pick(rng, [code for code, _ in REGION_COUNTRIES[market]], 2, 2)
    product_lines = ['led_power_supply', 'switching_power_supply']
    product_lines += _pick(rng, [code for code, _ in OPTIONS['product_lines']
                                 if code not in product_lines], 1, 2)
    return {
        'name': PROFILE_NAME,
        'industries': _pick(rng, [code for code, _ in OPTIONS['industries']], 1, 2),
        'regions': [market], 'countries': countries,
        'company_types': _pick(rng, [code for code, _ in OPTIONS['company_types']], 1, 2),
        'company_size': rng.choice(['11-50', '51-200', '201-500']),
        'product_lines': product_lines,
        'applications': _pick(rng, [code for code, _ in OPTIONS['applications']], 1, 2),
        'required_signals': [BUSINESS_RELEVANCE, PROCUREMENT_HINT, POWER_HINT],
        'exclude_signals': list(DEFAULT_PROFILE['exclude_signals']),
        'contact_roles': _pick(rng, [code for code, _ in OPTIONS['contact_roles']], 1, 2),
        'daily_quota': NIGHT_LIMIT, 'priority': '中', 'is_enabled': True,
    }


def profile_summary(profile):
    """Short Chinese summary for the workbench switch tooltip."""
    from .profiles import display_values

    def labels(key):
        return '、'.join(display_values(key, profile.get(key) or [])) or '不限'

    return '；'.join([labels('regions'), labels('countries'), labels('industries'),
                      labels('product_lines')])[:300]


def night_status(state):
    """What the workbench shows next to the switch."""
    if not state.get('enabled'):
        return '已关闭自动获客'
    if state.get('running'):
        return state.get('progress') or '正在自动获客…'
    if state.get('last_night'):
        return '最近一晚新增 %s 家%s' % (state.get('added', 0),
                                        '（' + state['message'] + '）' if state.get('message') else '')
    return '每晚 22:00 自动获客，单晚最多 %d 家' % NIGHT_LIMIT
