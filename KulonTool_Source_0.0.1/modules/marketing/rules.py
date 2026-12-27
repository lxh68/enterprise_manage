"""Versioned deterministic decisions. AI output cannot override evidence gates."""
from copy import deepcopy
import re
from modules.marketing.profiles import OPTIONS, TITLES, BUSINESS_RELEVANCE, PROCUREMENT_HINT, POWER_HINT, relax_builtin_profile

RULE_VERSION = 'marketing-2026-10-29-v2'
WEIGHTS = {'industries': 15, 'company_types': 15, 'applications': 30, 'product_lines': 25, 'company_size': 15}
HARD_FIELDS = ('countries', 'regions', 'company_identity')
STATES = ('符合', '不符合', '信息不足')


def conditions(profile):
    profile = relax_builtin_profile(profile)
    result = [{'id': 'company_identity', 'label': '企业官网与企业身份', 'kind': 'hard',
               'target': '实际经营企业的官网，允许制造、工程、经销、分销及兼营B2B的电商；目录聚合、新闻、招聘等非企业页面不符合。纯零售按单独排除条件判断。'}]
    for key in ('countries', 'regions', 'industries', 'company_types', 'company_size', 'product_lines', 'applications', 'contact_roles'):
        value = profile[key]
        if value and value != 'any':
            options = dict(OPTIONS[key])
            codes = value if isinstance(value, list) else [value]
            # Historical profile snapshots may still carry a retired option code;
            # dropping it is safer than failing the whole analysis with a KeyError.
            targets = [{'code': code, 'label': options[code]} for code in codes if code in options]
            if targets:
                result.append({'id': key, 'label': TITLES[key], 'kind': 'hard' if key in HARD_FIELDS else 'soft',
                               'target': targets})
    for field, kind in (('required_signals', 'required'), ('exclude_signals', 'exclude')):
        for index, text in enumerate(profile[field]):
            actual_kind = 'relevance' if kind == 'required' and text == BUSINESS_RELEVANCE else 'preferred' if kind == 'required' and text in (PROCUREMENT_HINT, POWER_HINT) else kind
            result.append({'id': f'{field}:{index}', 'label': text, 'kind': actual_kind, 'target': text})
            if actual_kind == 'relevance':
                result[-1]['guidance'] = '直接业务或相邻交叉业务均可符合。供应LED驱动电源、给安装商配套照明、自动化设备集成等都属于相关业务，不要求必须自产或展示控制柜。'
            if actual_kind == 'preferred':
                result[-1]['guidance'] = '辅助线索，不因缺少页面或特定英文关键词排除企业。'
            if re.search(r'现有客户|已有客户|客户归属|负责人归属|existing customer|existing client', text, re.I):
                result[-1]['requires_registry'] = True
    return result


def _compact(text):
    return re.sub(r'\s+', ' ', text).strip().casefold()


def verified_evidence(items, pages):
    result = []
    if not isinstance(items, list):
        return result
    for item in items[:6]:
        if not isinstance(item, dict):
            continue
        source, quote = item.get('page_id'), item.get('quote')
        if type(source) is int and 0 <= source < len(pages) and isinstance(quote, str):
            if 8 <= len(quote.strip()) <= 1200 and _compact(quote) in _compact(pages[source]['text']):
                result.append({'page_id': source, 'url': pages[source]['url'], 'quote': quote.strip()})
    return result


def evaluate(profile, ai_result, pages):
    raw = ai_result.get('judgments', [])
    if not isinstance(raw, list):
        raw = []
    lookup = {j.get('id'): j for j in raw if isinstance(j, dict) and isinstance(j.get('id'), str)}
    decisions = []
    for rule in conditions(profile):
        item = lookup.get(rule['id'], {})
        evidence = verified_evidence(item.get('evidence'), pages)
        status = item.get('status', '信息不足')
        if rule.get('requires_registry'):
            status, evidence = '信息不足', []
        if status not in STATES or not evidence:
            status = '信息不足'
        note = None
        basis = item.get('evidence_basis', 'unknown')
        reason = str(item.get('reason', ''))
        absence = bool(re.search(r'未(?:发现|找到|展示|提及|列出|显示)|没有(?:发现|找到|展示|提及)|(?:清单|列表|页面|网站|官网|产品).{0,8}(?:中无|无相关)|no evidence|not found|not mentioned|not listed|does not (?:mention|list|show)', reason, re.I))
        veto = (rule['kind'] in ('hard', 'required') and status == '不符合') or (rule['kind'] == 'exclude' and status == '符合')
        if veto and (basis != 'explicit' or absence):
            status = '信息不足'
            note = '未找到或间接推断不足以作排除依据，需要补充明确证据。'
        if rule['kind'] == 'exclude' and '纯电商零售' in str(rule['target']) and status == '符合':
            context = ' '.join(p['text'] for p in pages)
            if re.search(r'\bb2b\b|installateurs|professionals|groothandel|wholesale|business customers|安装商|工程商|企业客户', context, re.I):
                status = '信息不足'
                note = '官网存在面向企业或安装商的业务，不能仅因有商城就认定为纯零售。'
        # Positive dictionary matches must identify at least one requested code.
        target = rule['target']
        codes = item.get('matched_codes', [])
        if status == '符合' and isinstance(target, list):
            allowed = {v['code'] for v in target}
            if not isinstance(codes, list) or not any(isinstance(c, str) and c in allowed for c in codes):
                status = '信息不足'
        if rule['id'] == 'applications' and status == '符合' and isinstance(codes, list):
            direct_markers = {
                'industrial_automation': r'industrial automation|industri[eë]le automatisering|industrielle Automatisierung|\bPLC\b|\bSCADA\b|control panels?|Schaltschrank|工业自动化|自动化控制',
                'production_line': r'production lines?|assembly lines?|productielijn|Produktionslinie|生产线|流水线|产线',
            }
            quote = ' '.join(e['quote'] for e in evidence)
            verified_codes = [c for c in codes if isinstance(c, str) and (c not in direct_markers or re.search(direct_markers[c], quote, re.I))]
            if len(verified_codes) != len(codes):
                codes = verified_codes
                note = '商业或住宅照明可以是交叉业务，但不能直接证明工业自动化或生产线应用。'
                if not codes:
                    status = '信息不足'
        matched = [c for c in codes if isinstance(c, str) and c in {v['code'] for v in target}] if isinstance(target, list) and isinstance(codes, list) and status == '符合' else []
        decisions.append({**rule, 'status': status, 'evidence': evidence,
                          'matched_codes': matched,
                          'evidence_basis': basis, 'match_type': item.get('match_type', 'unknown'),
                          'reason': '此条件需核查内部客户库，不能由官网或 AI 推断。' if rule.get('requires_registry') else note if note else
                          str(item.get('reason', ''))[:700] if evidence else
                          '已触发明确排除，未继续分析本条件。' if not item and ai_result.get('early_exit') else
                          '未取得可核对的官网原文依据。'})
    # Reuse a verified product quote for the broader business relationship only.
    # This does not establish cabinet manufacturing or a specific application.
    products = next((j for j in decisions if j['id'] == 'product_lines' and j['status'] == '符合'), None)
    if products and set(products['matched_codes']) & {'led_power_supply', 'switching_power_supply'}:
        proofs = [e for e in products['evidence'] if re.search(
            r'power suppl|LED driver|LED voeding|Netzteil|电源|LED驱动', e['quote'], re.I)]
        for judgment in decisions:
            if judgment['kind'] == 'relevance' and judgment['status'] != '符合' and proofs:
                judgment.update(status='符合', evidence=deepcopy(proofs), evidence_basis='explicit',
                    match_type='cross_business', derived_from='product_lines',
                    reason='已核对的电源产品原文支持配套供货交叉业务；不据此推断控制柜制造或具体工业应用。')
    rejected = any((j['kind'] in ('hard', 'required') and j['status'] == '不符合') or
                   (j['kind'] == 'exclude' and j['status'] == '符合') for j in decisions)
    uncertain = any(j['status'] == '信息不足' for j in decisions if j['kind'] in ('hard', 'required', 'exclude'))
    uncertain = uncertain or any(j['kind'] == 'relevance' and j['status'] != '符合' for j in decisions)
    configured = [j for j in decisions if j['id'] in WEIGHTS]
    total = sum(WEIGHTS[j['id']] for j in configured)
    score = round(100*sum(WEIGHTS[j['id']] for j in configured if j['status'] == '符合')/total) if total else 0
    completeness = round(100*sum(j['status'] != '信息不足' for j in decisions)/len(decisions))
    grade = '排除' if rejected else '待核实' if uncertain else '优先推荐' if score >= 75 and completeness >= 80 else '一般推荐'
    # Customer ownership is not established by public website evidence.
    return {'version': RULE_VERSION, 'judgments': decisions, 'score': score, 'completeness': completeness,
            'grade': grade, 'registry_status': '未接入生产客户库，已有客户及负责人待人工核实'}


def grounded_facts(ai_result, pages):
    result, seen = [], set()
    items = ai_result.get('facts', [])
    if not isinstance(items, list):
        return result
    for fact in items[:10]:
        if isinstance(fact, dict) and isinstance(fact.get('text'), str):
            key = _compact(fact['text'])
            if key in seen:
                continue
            evidence = verified_evidence(fact.get('evidence'), pages)
            if evidence:
                seen.add(key)
                result.append({'text': fact['text'][:700], 'evidence': evidence})
    return deepcopy(result)
