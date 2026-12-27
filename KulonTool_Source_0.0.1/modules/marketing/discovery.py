"""Multi-source discovery plans. Public source pages are clues, never company evidence."""
import hashlib
import json
import re
from urllib.parse import urlsplit
from modules.marketing.profiles import normalize_profile, REGION_COUNTRIES
from modules.marketing.search_terms import COUNTRIES, REGIONS, INDUSTRIES, TYPES, LOCAL_INDUSTRIES, LOCAL_TYPES

CHANNELS = {'website': '企业官网', 'b2b': 'B2B／行业目录', 'exhibition': '展会参展商',
            'partners': '品牌合作伙伴', 'association': '行业协会'}
DIRECTORY_HOSTS = ('europages.com', 'europages.co.uk', 'europages.de', 'europages.nl',
                   'europages.fr', 'europages.it', 'europages.es', 'europages.com.tr', 'europages.cz',
                   'europages.dk', 'europages.ee', 'europages.gr', 'europages.lt', 'europages.co.hu',
                   'europages.no', 'europages.pl', 'europages.pt', 'europages.ro', 'europages.si',
                   'europages.fi', 'europages.se', 'europages.bg', 'wlw.de', 'thomasnet.com')
EU_COUNTRIES = set('DE IT FR ES NL GB PL CH AT SE DK BE PT IE NO CZ HU RO SK HR RS LT'.split())
SOURCE_TERMS = {
 'de': {'exhibition': 'Messe Ausstellerverzeichnis', 'partners': 'Vertriebspartner Systempartner',
        'association': 'Fachverband Mitgliederverzeichnis', 'b2b': 'Lieferanten Firmenverzeichnis'},
 'nl': {'exhibition': 'vakbeurs exposantenlijst', 'partners': 'distributeurs partners',
        'association': 'branchevereniging leden', 'b2b': 'leveranciers bedrijvengids'},
 'fr': {'exhibition': 'salon liste exposants', 'partners': 'distributeurs partenaires',
        'association': 'association membres', 'b2b': 'annuaire entreprises fournisseurs'},
 'es': {'exhibition': 'feria lista expositores', 'partners': 'distribuidores socios',
        'association': 'asociacion miembros', 'b2b': 'directorio empresas proveedores'},
 'it': {'exhibition': 'fiera elenco espositori', 'partners': 'distributori partner',
        'association': 'associazione soci', 'b2b': 'elenco aziende fornitori'},
}
ENGLISH_TERMS = {'exhibition': 'trade fair exhibitor directory', 'partners': 'authorized distributors system partners',
                 'association': 'industry association member directory', 'b2b': 'B2B supplier company directory'}
TOPICS = {
 'industrial_automation': ('control panel builders', 'machine manufacturers', 'systems integrators', 'electrical engineering'),
 'led_application': ('LED lighting installers', 'commercial lighting projects', 'LED driver distributors'),
}
REGION_COUNTRY_CODES = {region: ' '.join(code for code, _ in rows)
                        for region, rows in REGION_COUNTRIES.items()}
# Local search language for the markets a salesperson may now target.
MARKET_LANGUAGE = {'DE': 'de', 'AT': 'de', 'CH': 'de', 'NL': 'nl', 'FR': 'fr', 'BE': 'fr',
                   'ES': 'es', 'MX': 'es', 'AR': 'es', 'CL': 'es', 'CO': 'es', 'PE': 'es',
                   'DO': 'es', 'PY': 'es', 'PA': 'es', 'BO': 'es', 'EC': 'es', 'CR': 'es',
                   'GT': 'es', 'VE': 'es', 'UY': 'es', 'IT': 'it'}


def search_key(query):
    normalized = re.sub(r'\s+', ' ', query['q']).strip().casefold()
    return hashlib.sha256(json.dumps([normalized, query['gl'].lower(), query.get('page', 1)]).encode()).hexdigest()


def persona_key(profile):
    fields = ('countries', 'regions', 'industries', 'company_types', 'product_lines', 'applications', 'required_signals', 'exclude_signals')
    return hashlib.sha256(json.dumps({key: profile[key] for key in fields}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def official_lookup(hit, query):
    """A directory profile title is an unverified name clue, not a company fact."""
    path = urlsplit(hit.get('url', '')).path
    if not re.search(r'/(?:company|companies|firma|supplier|profile)/|/[A-Z]{2,3}\d[^/]*\.html', path, re.I):
        return None
    title = re.split(r'\s+[|–—-]\s+', hit.get('title', ''))[0]
    name = re.sub(r'[^\w\s&]', ' ', title).strip()
    if not 3 <= len(name) <= 100 or re.search(r'\b(?:suppliers?|directory|search results|exhibitors?|lieferanten|firmenverzeichnis|company profile|company information|about us)\b', name, re.I):
        return None
    country = query['gl'].upper()
    return {'q': f'"{name}" {COUNTRIES[country]} official website', 'gl': query['gl'], 'page': 1,
            'channel': query.get('channel', 'b2b'), 'query_kind': 'official_lookup', 'language': 'en',
            'source_url': hit['url'], 'source_title': hit.get('title', ''), 'persona': query.get('persona')}


def _query(profile, country, channel, cycle, english=False):
    language = MARKET_LANGUAGE.get(country, 'en') if not english else 'en'
    code = profile['industries'][cycle % len(profile['industries'])] if profile['industries'] else ''
    sector = INDUSTRIES.get(code, 'industrial equipment')
    if language != 'en':
        sector = LOCAL_INDUSTRIES.get(country.lower(), {}).get(code, sector)
    if cycle > 1 and code in TOPICS:
        sector = TOPICS[code][(cycle-2) % len(TOPICS[code])]
        language = 'en'
    company_code = profile['company_types'][cycle % len(profile['company_types'])] if profile['company_types'] else ''
    company_type = TYPES.get(company_code, 'company')
    if language != 'en':
        company_type = LOCAL_TYPES.get(country.lower(), {}).get(company_code, company_type)
    ending = '-jobs -vacancies -careers'
    if channel == 'website':
        tail = company_type+' company website'
    elif channel == 'b2b' and country in EU_COUNTRIES:
        domain = 'wlw.de' if country == 'DE' and cycle % 2 == 0 else 'europages.'+{'DE':'de','NL':'nl','FR':'fr','IT':'it','ES':'es'}.get(country, 'co.uk')
        tail = f'site:{domain} '+SOURCE_TERMS.get(language, ENGLISH_TERMS)['b2b']
    elif channel == 'b2b' and country in ('US', 'CA', 'MX'):
        tail = 'site:thomasnet.com supplier company'
    else:
        tail = SOURCE_TERMS.get(language, ENGLISH_TERMS)[channel]
    return {'q': f'{COUNTRIES[country]} {sector} {tail} {ending}', 'gl': country.lower(),
            'channel': channel, 'language': language, 'page': 1}


def build_plan(profile, count=6, history=None):
    profile = normalize_profile(profile)
    if type(count) is not int or not 1 <= count <= 8:
        raise ValueError('搜索请求预算为 1～8 次。')
    history = history or []
    allowed = {code for region in profile['regions'] for code in REGION_COUNTRY_CODES[region].split()}
    markets = profile['countries'] or [code for code in COUNTRIES if not allowed or code in allowed]
    used = {search_key(row) for row in history}
    identity = persona_key(profile)
    totals = {key: [0, 0] for key in CHANNELS}
    for row in history:
        values = totals.get(row.get('channel', 'website'))
        if values is not None:
            values[0] += 1
            values[1] += row.get('added', 0)
    order = list(CHANNELS)
    # Explore every channel, then favor channels producing new companies without removing the others.
    if len(history) >= len(CHANNELS):
        order.sort(key=lambda key: (totals[key][0] > 0, -(totals[key][1]+1)/(totals[key][0]+1)))
    paused = set()
    for channel in order:
        recent = [(i, row) for i, row in enumerate(history) if row.get('channel', 'website') == channel]
        if len(recent) >= 2 and all(row.get('status') in ('done', 'failed') and row.get('added', 0) == 0 for _, row in recent[-2:]):
            if len(history)-recent[-1][0] <= 2*len(CHANNELS):
                paused.add(channel)
    active = [channel for channel in order if channel not in paused]
    if active:
        order = active
    queries = []
    for row in history:
        if row.get('persona') != identity:
            continue
        for followup in row.get('followups', []):
            key = search_key(followup)
            if followup['gl'].upper() in markets and key not in used:
                queries.append(dict(followup))
                used.add(key)
                if len(queries) >= count:
                    return queries
    for step in range(1200):
        turn = len(history)+step
        country = markets[(turn // len(order)+turn % len(order)) % len(markets)]
        channel = order[turn % len(order)]
        cycle = turn // len(order)
        country_visits = sum(row.get('gl', '').upper() == country for row in history+queries)
        row = _query(profile, country, channel, cycle, english=bool(country_visits % 2))
        row['persona'] = identity
        if search_key(row) in used:
            # A deeper page is a new paid request, never an invisible retry.
            for page in (2, 3):
                row['page'] = page
                if search_key(row) not in used:
                    break
            else:
                continue
        key = search_key(row)
        if key not in used:
            queries.append(row)
            used.add(key)
        if len(queries) >= count:
            break
    if not queries:
        raise ValueError('当前搜索组合已探索完，请调整业务方向后重试。')
    return queries


def channel_summary(history, leads):
    result = {key: {'label': label, 'requests': 0, 'hits': 0, 'added': 0, 'duplicates': 0,
                    'read_failures': 0, 'recommended': 0} for key, label in CHANNELS.items()}
    for row in history:
        target = result.get(row.get('channel', 'website'), result['website'])
        target['requests'] += 1
        for key in ('hits', 'added', 'duplicates', 'read_failures'):
            target[key] += row.get(key, 0)
    for lead in leads:
        channel = lead.get('discovery_source', {}).get('channel', 'website')
        if lead.get('analysis', {}).get('decision', {}).get('grade') in ('优先推荐', '一般推荐'):
            result.get(channel, result['website'])['recommended'] += 1
    return result
