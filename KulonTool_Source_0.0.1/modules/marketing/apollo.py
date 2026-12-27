"""Manual Apollo contact search and work email lookup. This module is used only by the service."""
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import requests

from .store import now


BASE_URL = 'https://api.apollo.io'
SEARCH = '/api/v1/mixed_people/api_search'
MATCH = '/api/v1/people/match'
PERSON_ID = re.compile(r'[A-Za-z0-9_-]{1,100}')
TITLES = ('purchasing manager', 'procurement manager', 'buyer', 'sourcing manager',
          'supply chain manager', 'electrical engineer', 'engineering manager')
DOMAIN = re.compile(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}')


def load_key():
    configured = os.environ.get('APOLLO_BASE_URL', BASE_URL)
    if configured.strip().rstrip('/') != BASE_URL:
        return ''
    path = os.environ.get('KULONTOOL_APOLLO_KEY_FILE')
    try:
        value = Path(path).read_text(encoding='utf-8-sig') if path else os.environ.get('APOLLO_API_KEY', '')
        key = value.strip()
        return key if re.fullmatch(r'[A-Za-z0-9_-]{12,200}', key) else ''
    except (OSError, UnicodeError):
        return ''


def minimum_score():
    value = os.environ.get('APOLLO_MINIMUM_COMPANY_SCORE', '75').strip()
    if not re.fullmatch(r'[0-9]{1,3}', value) or int(value) > 100:
        return None
    return int(value)


def company_domain(value):
    if not isinstance(value, str) or not value.strip():
        return ''
    value = value.strip()
    try:
        parts = urlsplit(value if '://' in value else 'https://' + value)
        if parts.scheme not in ('http', 'https') or parts.username or parts.password:
            return ''
        domain = (parts.hostname or '').encode('idna').decode('ascii').lower().rstrip('.').removeprefix('www.')
    except (ValueError, UnicodeError):
        return ''
    return domain if len(domain) <= 253 and DOMAIN.fullmatch(domain) else ''


class Rejected(ValueError):
    """Apollo returned a definitive request rejection."""


def people_limit():
    raw = os.environ.get('APOLLO_MAX_PEOPLE_PER_COMPANY', '5').strip()
    return int(raw) if raw in {'1', '2', '3', '4', '5'} else 5


def post(endpoint, key, params):
    try:
        response = requests.post(BASE_URL + endpoint, params=params,
                                 headers={'X-Api-Key': key, 'Accept': 'application/json'},
                                 timeout=(5, 18), allow_redirects=False)
    except requests.RequestException:
        raise ValueError('Apollo 未返回可确认的结果，请联系管理员核对。') from None
    return parse_response(response)


def parse_response(response):
    if response.status_code in (401, 403, 422, 429):
        raise Rejected('Apollo 拒绝请求，请核对接口权限或限流后重试。')
    if response.status_code != 200:
        raise ValueError('Apollo 未返回可确认的结果，请联系管理员核对。')
    try:
        body = response.json()
    except ValueError:
        raise ValueError('Apollo 返回格式异常，请联系管理员核对。') from None
    if not isinstance(body, dict):
        raise ValueError('Apollo 返回格式异常，请联系管理员核对。')
    return body


def research_company(store, lead, key):
    domain = company_domain(lead.get('website'))
    if not domain:
        raise ValueError('缺少可用的客户官网域名。')
    if (lead.get('apollo_company') or {}).get('domain') == domain:
        return {'cached': True}
    try:
        response = requests.get(BASE_URL + '/api/v1/organizations/enrich',
                                params={'domain': domain}, headers={'X-Api-Key': key, 'Accept': 'application/json'},
                                timeout=(5, 18), allow_redirects=False)
    except requests.RequestException:
        raise ValueError('未收到 Apollo 的结果，请稍后重试。') from None
    body = parse_response(response)
    if 'organization' not in body:
        raise ValueError('Apollo 返回的企业资料无法读取。')
    org = body['organization']
    if org is not None and not isinstance(org, dict):
        raise ValueError('Apollo 返回的企业资料无法读取。')
    fields = {}
    for field, title in (('name', '企业名称'), ('website_url', '官网'), ('industry', '行业'),
                         ('estimated_num_employees', '预计员工数'), ('founded_year', '成立年份'),
                         ('city', '城市'), ('country', '国家或地区'), ('linkedin_url', 'LinkedIn')):
        value = (org or {}).get(field)
        if type(value) is int or label(value):
            fields[title] = str(value).strip()[:300]
    report = {'domain': domain, 'checked_at': now(), 'fields': fields}
    store.save_company_report(lead['id'], lead['website'], report)
    return {'matched': bool(fields)}


def affiliation(person):
    org = person.get('organization')
    if not isinstance(org, dict):
        return set()
    return {domain for field in ('primary_domain', 'website_url')
            if (domain := company_domain(org.get(field)))}


def label(value):
    return value.strip()[:180] if isinstance(value, str) else ''


def search_people(domain, key, limit):
    body = post(SEARCH, key, {'q_organization_domains_list[]': [domain],
                             'person_titles[]': TITLES, 'contact_email_status[]': ['verified'],
                             'page': 1, 'per_page': limit})
    rows = body.get('people')
    if not isinstance(rows, list):
        raise ValueError('Apollo 返回的联系人列表无法读取，请稍后重试。')
    result = {}
    for row in rows:
        if not isinstance(row, dict) or row.get('has_email') is not True:
            continue
        identity = row.get('id')
        domains = affiliation(row)
        if not isinstance(identity, str) or not PERSON_ID.fullmatch(identity) or (domains and domain not in domains):
            continue
        name = ' '.join(filter(None, (label(row.get('first_name')), label(row.get('last_name_obfuscated')))))
        result.setdefault(identity, {'id': identity, 'name': name or '姓名待核实',
                                     'title': label(row.get('title')), 'status': 'available'})
        if len(result) == limit:
            break
    return list(result.values())


def eligibility(lead, threshold):
    if not lead.get('analysis'):
        raise ValueError('请先完成客户分析。')
    score = lead.get('score')
    if threshold is None:
        raise ValueError('Apollo 最低匹配分配置无效，请联系管理员。')
    if type(score) not in (int, float) or not threshold <= score <= 100:
        raise ValueError(f'客户匹配度须达到 {threshold} 分才能发起 Apollo 背调。')
    domain = company_domain(lead.get('website'))
    if not domain:
        raise ValueError('缺少可用的客户官网域名。')
    return domain


def contact_for(lead, domain, person_id):
    record = lead.get('apollo') or {}
    if not isinstance(person_id, str) or record.get('domain') != domain:
        raise ValueError('请选择该客户的 Apollo 联系人。')
    contact = next((row for row in record.get('contacts', []) if row['id'] == person_id), None)
    if not contact or contact['status'] != 'available':
        raise ValueError('此联系人不可重复获取邮箱，请查看已有状态。')
    return contact


def check_action(lead, threshold, person_id=None):
    domain = eligibility(lead, threshold)
    if person_id is not None:
        contact_for(lead, domain, person_id)
    else:
        record = lead.get('apollo') or {}
        if record.get('domain') == domain and 'contacts' in record:
            raise ValueError('已有联系人查询记录，请在客户洞察中查看。')
    return domain


def save_search(store, lead, domain, key):
    contacts = search_people(domain, key, people_limit())
    lead['apollo'] = {'domain': domain, 'checked_at': now(), 'contacts': contacts}
    store.save_lead(lead)
    return {'count': len(contacts)}


def work_email(person, domain):
    email = label(person.get('email'))
    if not re.fullmatch(r'[^@\s]+@[^@\s]+', email) or email.casefold().startswith('email_not_unlocked@'):
        return ''
    mail_domain = company_domain(email.rsplit('@', 1)[1])
    return email if mail_domain == domain or mail_domain.endswith('.' + domain) else ''


def save_email(store, lead, domain, person_id, key):
    contact = contact_for(lead, domain, person_id)
    contact.update(status='pending', checked_at=now())
    store.save_lead(lead)
    try:
        body = post(MATCH, key, {'id': person_id, 'domain': domain, 'reveal_personal_emails': 'false',
                                 'reveal_phone_number': 'false', 'run_waterfall_email': 'false',
                                 'run_waterfall_phone': 'false'})
    except Rejected:
        contact['status'] = 'available'
        store.save_lead(lead)
        raise
    if 'person' not in body or (body['person'] is not None and not isinstance(body['person'], dict)):
        raise ValueError('Apollo 返回格式异常，请联系管理员核对。')
    person = body['person'] or {}
    domains = affiliation(person)
    email = work_email(person, domain) if (
        person.get('id') == person_id and (not domains or domain in domains)) else ''
    if email:
        contact.update(name=label(person.get('name')) or contact['name'], email=email, status='matched')
    else:
        contact['status'] = 'no_email'
    store.save_lead(lead)
    return {'status': contact['status']}
