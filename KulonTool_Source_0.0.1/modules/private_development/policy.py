"""Exact CRM owner identity; never infer ownership from region or salesperson name."""
from datetime import datetime, timezone

INITIAL_BINDING_SUGGESTIONS = {
    '周正': ['欧洲D1'], '沙鑫': ['欧洲D0'], '张尹伊': ['北美D0'],
    '余洁': ['中非D0'], '胡毅': ['中非D1'], '何萱': ['南美D0'],
    '彭钜业': ['南美D1'], '夏祥和': ['东澳D0', '东澳D1'],
    '蒋涵艳': ['亚洲D1', '亚洲D0'],
}

# Verified against the production Fumamx customer catalog. These are vendor
# state codes/labels, not a second administrator-maintained marketing allowlist.
MARKETABLE_STATE_CODES = frozenset({'1', '2', '3'})
MARKETABLE_STATE_LABELS = frozenset({'线索', '意向', '成交'})
ACTIVE_STAGE_CODES = frozenset({'16'})
ACTIVE_STAGE_LABELS = frozenset({'洽谈客户'})


def text(value):
    return str(value if value is not None else '').strip()[:4096]


def display(row, field):
    converted = row.get('_convert')
    return text(converted.get(field) or row.get(field)) if isinstance(converted, dict) else text(row.get(field))


def normalize(row, marketing_field=''):
    """Allowlisted customer view. Raw owner ID and display label remain separate."""
    fields = ('custName', 'billCode', 'ownerCtId', 'custState', 'custStage', 'countryId',
              'industry', 'productRange', 'web', 'contName', 'mailAddress', 'mobile', 'tel',
              'whatsapp', 'realWp', 'lastTrackDate', 'lastTrackInfo', 'nextTrackDate',
              'quotationCreateDate', 'orderCreateDate', 'businessCreateDate', 'tags',
              'remarks', 'seasFlag', 'delState', 'modifyDate', 'cId', 'ownerDeptKey', 'contId',
              'custLevel', 'custSort', 'tradeType', 'groups', 'staffSize')
    result = {field: text(row.get(field)) for field in fields}
    result['id'] = text(row.get('key_id'))
    result['labels'] = {field: display(row, field) for field in
                        ('ownerCtId', 'custState', 'custStage', 'countryId', 'industry', 'tags',
                         'custLevel', 'custSort', 'tradeType', 'groups', 'staffSize')}
    result['marketing_value'] = text(row.get(marketing_field)) if marketing_field else ''
    result['marketing_label'] = display(row, marketing_field) if marketing_field else ''
    result['marketing_field_present'] = bool(marketing_field and marketing_field in row)
    return result


def owns(row, owners):
    return bool(row.get('ownerCtId') and row['ownerCtId'] in owners)


def eligibility(row, rules, now=None, marketing_field=None):
    """Unknown state codes never become permission to market. Dates are signals only."""
    now = now or datetime.now(timezone.utc)
    state, stage = row['custState'], row['custStage']
    labels = row.get('labels') if isinstance(row.get('labels'), dict) else {}
    state_label = text(labels.get('custState'))
    stage_label = text(labels.get('custStage'))
    if row['delState'] != '0':
        return {'status': 'excluded', 'kind': 'excluded', 'reason': '客户已删除或删除状态尚未核实'}
    values = (marketing_field or {}).get('values', {})
    marketing_value = row.get('marketing_value', '')
    if marketing_value and marketing_value == text(values.get('do_not_contact')):
        return {'status': 'blocked', 'kind': 'blocked', 'reason': '营销状态为禁止营销'}
    if state in rules['blocked_states'] or stage in rules['blocked_stages']:
        return {'status': 'blocked', 'kind': 'blocked', 'reason': '客户状态／阶段禁止营销'}
    if state in rules['active_states'] or stage in rules['active_stages']:
        return {'status': 'active', 'kind': 'trading', 'reason': '客户处于正在交易的状态／阶段'}
    # Business rule (2026-11-19): a locally marketable state (线索/意向/成交)
    # wins over a stale CRM stage. The stage is only flagged for read-side
    # follow-up here; this function never writes anything back to Fumamx.
    recognized = (state in MARKETABLE_STATE_CODES or state_label in MARKETABLE_STATE_LABELS
                  or state in rules['eligible_states'])
    stage_active = stage in ACTIVE_STAGE_CODES or stage_label in ACTIVE_STAGE_LABELS
    if stage_active and not recognized:
        return {'status': 'active', 'kind': 'trading', 'reason': '孚盟客户阶段为“洽谈客户”，属于正在交易阶段'}
    # seasFlag is CRM metadata, not a marketing or follow-up prerequisite.
    # Current owner bindings are checked independently by the backend.
    if marketing_value and marketing_value in {text(values.get(k)) for k in ('sent', 'replied')}:
        return {'status': 'review', 'manual_allowed': False,
                'reason': '客户已有发送或回复记录，请先跟进反馈，避免重复营销'}
    recent = []
    for field, title in (('quotationCreateDate', '报价'), ('orderCreateDate', '订单'),
                         ('businessCreateDate', '商机')):
        value = row[field]
        if value:
            try:
                parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
                if parsed.tzinfo is None:
                    # Vendor timestamps are not a confirmed timezone contract; compare dates conservatively.
                    days = (now.date() - parsed.date()).days
                else:
                    days = (now.date() - parsed.astimezone(timezone.utc).date()).days
                if days < rules['recent_days']:
                    recent.append(title)
            except ValueError:
                recent.append(title+'日期待核实')
    if not state:
        return {'status': 'review', 'manual_allowed': True,
                'reason': '孚盟客户状态未填写，需人工核实当前无交易后再营销'}
    if not recognized:
        shown = state_label or state
        return {'status': 'review', 'manual_allowed': True,
                'reason': f'孚盟客户状态“{shown}”尚未识别，需人工核实当前无交易后再营销'}
    reason = '孚盟客户状态允许继续营销；生成前仍须确认当前无进行中的交易'
    if recent:
        reason += '；近期存在'+'、'.join(dict.fromkeys(recent))+'记录，请重点核实'
    stage_out_of_sync = bool(stage_active and recognized)
    if stage_out_of_sync:
        reason += '；孚盟客户阶段仍为“洽谈客户”，与本地状态不同步（仅本系统标记，不写回孚盟）'
    return {'status': 'eligible', 'reason': reason, 'stage_out_of_sync': stage_out_of_sync}


def empty_document():
    return {'schema_version': 1, 'bindings': {}, 'groups': {}, 'marketing_field': {
        'enabled': False, 'verified': False, 'field_code': '', 'values': {}}, 'rules': {
        'blocked_states': [], 'blocked_stages': [], 'active_states': [], 'active_stages': [],
        # Deprecated keys remain solely for reading/saving existing configuration.
        'eligible_states': [], 'eligible_stages': [], 'seas_private_values': [], 'recent_days': 90}}


def validate(document, usernames=None):
    if (not isinstance(document, dict) or set(document) != {'schema_version', 'bindings', 'groups', 'rules', 'marketing_field'}
            or type(document['schema_version']) is not int or document['schema_version'] != 1):
        raise ValueError('私域开发配置格式无效')
    field = document['marketing_field']
    if (not isinstance(field, dict) or set(field) != {'enabled', 'verified', 'field_code', 'values'}
            or type(field['enabled']) is not bool or type(field['verified']) is not bool
            or not isinstance(field['field_code'], str) or not isinstance(field['values'], dict)):
        raise ValueError('营销字段映射格式无效')
    import re
    if field['field_code'] and (not re.fullmatch(r'custom[A-Za-z0-9_]{1,55}', field['field_code']) or field['field_code'] == 'customstr2'):
        raise ValueError('只允许映射已确认的新营销自定义字段，不允许使用客户业务字段或客户简称编码')
    known_states = {'unmarketed', 'draft_generated', 'sent', 'replied', 'do_not_contact'}
    if set(field['values']) - known_states or any(type(v) not in (str, int) or not str(v).strip() or len(str(v)) > 128 for v in field['values'].values()):
        raise ValueError('营销状态选项编码无效')
    if len({str(v) for v in field['values'].values()}) != len(field['values']):
        raise ValueError('营销状态选项编码不能重复')
    if field['enabled'] and (not field['verified'] or not field['field_code'] or 'draft_generated' not in field['values']):
        raise ValueError('启用前请核实营销字段及草稿状态编码')
    bindings, rules = document['bindings'], document['rules']
    if not isinstance(bindings, dict) or len(bindings) > 10000:
        raise ValueError('所属人绑定格式无效')
    seen = set()
    for username, owners in bindings.items():
        if (not isinstance(username, str) or not username or username != username.strip().casefold()
                or (usernames is not None and username not in usernames)):
            raise ValueError('绑定账号不存在或格式无效，请刷新人员列表')
        if (not isinstance(owners, list) or not owners or len(owners) > 50
                or any(not isinstance(o, str) or not o or o != o.strip() or len(o) > 128 for o in owners)
                or len(set(owners)) != len(owners) or seen.intersection(owners)):
            raise ValueError('所属人标识无效、重复或已绑定其他账号')
        seen.update(owners)
    groups = document['groups']
    if not isinstance(groups, dict) or len(groups) > 10000:
        raise ValueError('业务组别配置格式无效')
    from modules.private_development.groups import BUSINESS_GROUP_CODES
    for username, code in groups.items():
        if (not isinstance(username, str) or not username or username != username.strip().casefold()
                or (usernames is not None and username not in usernames)):
            raise ValueError('业务组别账号不存在或格式无效，请刷新人员列表')
        if code not in BUSINESS_GROUP_CODES:
            raise ValueError('业务组别须为区域+D0/D1，例如“东澳D1”')
    expected = set(empty_document()['rules'])
    if not isinstance(rules, dict) or set(rules) != expected:
        raise ValueError('营销准入规则格式无效')
    if type(rules['recent_days']) is not int or not 1 <= rules['recent_days'] <= 730:
        raise ValueError('近期业务核实窗口须为 1 至 730 天')
    for field in expected - {'recent_days'}:
        values = rules[field]
        if (not isinstance(values, list) or len(values) > 100 or len(set(map(str, values))) != len(values)
                or any(not isinstance(v, str) or not v or v != v.strip() or len(v) > 128 for v in values)):
            raise ValueError('状态规则必须使用不重复的孚盟实际编码')
    for dimension in ('states', 'stages'):
        if set(rules['blocked_'+dimension]) & set(rules['active_'+dimension]):
            raise ValueError('同一状态／阶段不能同时归为禁止营销和交易中')
