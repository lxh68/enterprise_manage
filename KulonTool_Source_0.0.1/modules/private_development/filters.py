"""Explainable deterministic screening inside an already authenticated owner scope."""
from datetime import datetime, timezone
from copy import deepcopy
import re
from modules.marketing.profiles import OPTIONS, TITLES
from modules.marketing.search_terms import COUNTRIES

PROFILE_FIELDS = dict(TITLES)

FIELDS = {'countryId': '国家／地区', 'industry': '所属行业', 'custLevel': '客户等级',
          'custStage': '客户阶段', 'custState': '客户状态', 'custSort': '客户归类',
          'tradeType': '贸易类型', 'groups': '客户分组', 'tags': '客户标签'}
DEFAULT = {'fields': {}, 'product_keywords': [], 'contact': 'any', 'inactive_days': 0,
           'include_unknown_last_contact': False}


def account_region(user):
    # Existing CRM customers are scoped by the administrator's exact ownerCtId
    # binding. The account region is informational and must not exclude owners'
    # customers merely because their country is outside the prospecting map.
    region = user.get('region', '')
    return {'region': region or '区域未配置', 'countries': list(dict(OPTIONS['countries'])),
            'regions': [], 'configured': True, 'all': True, 'scope_source': 'ownerCtId'}


def regional_filters(value, scope, strict=False):
    result = validate_filters(value)
    selected = result['fields'].get('countries', [])
    if strict and not set(selected) <= set(scope['countries']):
        raise ValueError('目标国家不在已支持的画像选项中，请刷新筛选条件')
    if strict and not set(result['fields'].get('regions', [])) <= set(scope['regions']):
        raise ValueError('私域客户按孚盟所属人控制范围，不能提交地区范围条件')
    result['fields'].pop('regions', None)
    if 'countries' in result['fields']:
        result['fields']['countries'] = [c for c in selected if c in scope['countries']]
    # Replaced by profile product_lines; do not keep a hidden duplicate constraint.
    result['product_keywords'] = []
    return result


def validate_filters(value=None):
    value = deepcopy(DEFAULT if value is None else value)
    if not isinstance(value, dict) or set(value) != set(DEFAULT) or not isinstance(value['fields'], dict):
        raise ValueError('客户筛选条件格式无效')
    for key, values in value['fields'].items():
        if key not in (*FIELDS, *PROFILE_FIELDS) or not isinstance(values, list) or len(values) > 100 or any(not isinstance(v, str) or len(v) > 4096 for v in values):
            raise ValueError('筛选字段或选项无效，所属人范围不能在此修改')
        if key in PROFILE_FIELDS and (any(v not in dict(OPTIONS[key]) for v in values)
                                     or (key == 'company_size' and len(values) > 1)):
            raise ValueError('画像筛选选项无效')
    if (not isinstance(value['product_keywords'], list) or len(value['product_keywords']) > 20
            or any(not isinstance(v, str) or not v.strip() or len(v) > 100 for v in value['product_keywords'])
            or value['contact'] not in ('any', 'available', 'missing', 'email')
            or type(value['inactive_days']) is not int or not 0 <= value['inactive_days'] <= 3650
            or type(value['include_unknown_last_contact']) is not bool):
        raise ValueError('产品、联系方式或未联系天数条件无效')
    return value


def profile_value(row, field):
    """Only map explicit CRM facts, never infer missing profile data from names."""
    labels = row['labels']
    def compact(value):
        return re.sub(r'\s+', '', str(value)).casefold()
    def code_for(key, value):
        value = compact(value)
        if not value:
            return None
        exact = next((code for code, _ in OPTIONS[key] if compact(code) == value), None)
        if exact and key != 'company_types':
            return exact
        matches = []
        for code, label in OPTIONS[key]:
            aliases = [code, *label.split(' / ')]
            if key == 'countries':
                aliases.append(COUNTRIES.get(code, ''))
            if value in [compact(v) for v in aliases if v]:
                matches.append(code)
        return matches[0] if len(matches) == 1 else None
    if field in ('countries', 'regions'):
        code = code_for('countries', labels.get('countryId') or row.get('countryId'))
        if field == 'countries':
            return code
        if code:
            from modules.marketing.discovery import REGION_COUNTRY_CODES
            return next((region for region, countries in REGION_COUNTRY_CODES.items() if code in countries.split()), None)
    elif field == 'industries':
        return code_for(field, labels.get('industry') or row.get('industry'))
    elif field == 'company_types':
        # Only a recognizable displayed CRM classification, never an undocumented numeric mapping.
        return code_for(field, labels.get('custSort'))
    elif field == 'company_size':
        value = labels.get('staffSize') or row.get('staffSize', '')
        value = re.sub(r'\s+|人|员工', '', value).replace('—', '-').replace('～', '-').replace('以上', '+')
        return code_for(field, value) if value else None
    # The current customer-list contract has no verified application/role/product-line fields.
    return None


def evaluate_filters(row, filters, status='', query='', now=None):
    reasons, matched = [], True
    def check(ok, description):
        nonlocal matched
        matched = matched and ok
        reasons.append(('符合：' if ok else '不符合：')+description)
    if query.strip():
        searchable = ' '.join(str(row.get(k, '')) for k in ('custName','billCode','contName','mailAddress','productRange'))
        searchable += ' '+' '.join(row['labels'].values())
        check(query.strip().casefold() in searchable.casefold(), '关键词“'+query.strip()+'”')
    if status:
        allowed = ('eligible', 'review') if status == 'candidates' else (status,)
        check(row['eligibility']['status'] in allowed, '营销资格：'+row['eligibility']['reason'])
    for field, choices in filters['fields'].items():
        if choices:
            if field in PROFILE_FIELDS:
                effective = [v for v in choices if not (field == 'company_size' and v == 'any')]
                if not effective:
                    continue
                value = profile_value(row, field)
                if value is None:
                    reasons.append('待核实：'+PROFILE_FIELDS[field]+'缺少可对应的孚盟资料，保留候选，不视为已符合')
                else:
                    check(value in effective, PROFILE_FIELDS[field]+'：'+dict(OPTIONS[field])[value])
            else:
                check(row[field] in choices, FIELDS[field]+'为'+(row['labels'].get(field) or row[field] or '未填写'))
    if filters['product_keywords']:
        check(any(word.casefold() in row['productRange'].casefold() for word in filters['product_keywords']),
              '主营产品包含任一关键词：'+'、'.join(filters['product_keywords']))
    if filters['contact'] != 'any':
        has_email = bool(row['mailAddress'])
        available = any(row[k] for k in ('mailAddress','mobile','tel','whatsapp','realWp'))
        check({'available': available, 'missing': not available, 'email': has_email}[filters['contact']],
              {'available': '有联系方式', 'missing': '缺少联系方式（后续补全）', 'email': '已有邮箱'}[filters['contact']])
    if filters['inactive_days']:
        value = row['lastTrackDate']
        try:
            date = datetime.fromisoformat(value.replace('Z', '+00:00')).date()
            days = ((now or datetime.now(timezone.utc)).date()-date).days
            check(days >= filters['inactive_days'], f'至少 {filters["inactive_days"]} 天未跟进；当前 {days} 天')
        except (ValueError, TypeError):
            check(filters['include_unknown_last_contact'], '最后跟进时间缺失或格式待核实')
    return {'matched': matched, 'pending': any(r.startswith('待核实：') for r in reasons),
            'reasons': reasons or ['符合：未额外限制业务字段，仍受所属人及营销准入规则约束']}


def facets(rows):
    return {field: [{'value': value, 'label': label or '未填写'}
                    for value, label in sorted({(r[field], r['labels'].get(field, r[field])) for r in rows})]
            for field in FIELDS}


def describe(filters, options, status='', query=''):
    result = ['所属人：锁定当前账号绑定，不能扩大', '字段之间同时满足；同字段多选满足任一']
    if status == 'candidates':
        result.append('营销资格：通过初筛或待核实；交易中、禁止营销及已排除不入选')
    elif status:
        result.append('营销资格：'+{'eligible':'通过初筛','review':'待核实','active':'交易中',
                                   'blocked':'禁止营销','excluded':'已排除'}.get(status,status))
    if query:
        result.append('搜索关键词：'+query)
    for field, choices in filters['fields'].items():
        if choices:
            labels = dict(OPTIONS[field]) if field in PROFILE_FIELDS else {r['value']: r['label'] for r in options.get(field, [])}
            result.append((PROFILE_FIELDS.get(field) or FIELDS[field])+'：'+'、'.join(labels.get(v, v or '未填写') for v in choices))
    if any(k in PROFILE_FIELDS and v for k, v in filters['fields'].items()):
        result.append('画像资料缺失或未核实映射：保留候选并标为待核实；不会自动补写孚盟资料')
    if filters['product_keywords']:
        result.append('主营产品包含任一：'+'、'.join(filters['product_keywords']))
    if filters['contact'] != 'any':
        result.append('联系方式：'+{'available':'有联系方式','missing':'缺少联系方式','email':'已有邮箱'}[filters['contact']])
    if filters['inactive_days']:
        result.append(f'至少 {filters["inactive_days"]} 天未跟进；缺失时间'+('也纳入' if filters['include_unknown_last_contact'] else '不纳入'))
    return result
