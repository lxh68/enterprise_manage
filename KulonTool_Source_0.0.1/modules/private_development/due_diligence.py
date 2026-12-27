"""Public-evidence review, separate from UI, CRM permissions and provider calls.

Method references and pinned MIT notices: docs/handover-audit/customer-intel-skills/.
Original KULON implementation; never imports or executes downloaded skill code.
"""
import re
from urllib.parse import urlsplit, urlunsplit

from modules.marketing.search_terms import COUNTRIES
from modules.marketing.profiles import OPTIONS
from modules.marketing.customer_policy import PUBLIC_MAIL
from modules.marketing.collection import crawl_pages

TOPICS = {'identity', 'business', 'product_fit', 'contact_role', 'company_signal', 'risk_clue'}
GUIDANCE = (
    'For each fact add topic: identity/business/product_fit/contact_role/company_signal/risk_clue. '
    'Identify customer business type, actual products and supply applications before suggesting an angle. '
    'Company identity, people names/titles and company events require an exact quote from that company website. '
    'Search snippets, country and industry news never prove company identity, employees or procurement intent. '
    'A contact is not automatically a decision maker. Unknown roles, legal registration, finances, customs history, '
    'domain age and certification remain unknown; never simulate WHOIS, registry or customs lookups. '
    'A missing website, free mailbox or sparse public footprint alone is not fraud or an exclusion reason. '
    'Recommend short practical confirmation steps, not credit limits or claims of safe trading. '
    'Do not assign a numerical customer score with incomplete evidence. Marketing angles are proposals for human review. '
)


def host(url):
    try:
        return (urlsplit(url).hostname or '').lower().removeprefix('www.')
    except (ValueError, TypeError):
        return ''


def inner_pages(links, domain, collect_contacts):
    """One page per purpose, same host only. No invented paths or deep crawl."""
    groups = [('company', r'about|company|ueber|uber-uns|unternehmen|over-ons'),
              ('products', r'product|solution|application|produkt|leistung'),
              ('contacts', r'contact|kontakt|impressum')]
    selected, seen = [], set()
    for purpose, pattern in groups:
        if purpose == 'contacts' and not collect_contacts:
            continue
        for link in links if isinstance(links, list) else []:
            if not isinstance(link, str) or host(link) != domain.removeprefix('www.'):
                continue
            try:
                parts = urlsplit(link)
            except ValueError:
                continue
            if parts.scheme not in ('https', 'http') or parts.username or parts.password:
                continue
            url = urlunsplit((parts.scheme, parts.netloc, parts.path or '/', '', ''))
            if url in seen or not re.search(pattern, parts.path, re.I):
                continue
            seen.add(url); selected.append((purpose, url)); break
    return selected[:3]



def company_queries(name, domain, cutoff):
    # Identity search is a clue collection step, not a registry verification.
    name = re.sub(r'["\r\n]', ' ', name)[:160]
    domain = re.sub(r'[^a-zA-Z0-9.-]', '', domain)[:200]
    if not name or not domain:
        return []
    return [('identity', f'"{name}" "{domain}" company registration address'),
            ('company_signal', f'"{name}" "{domain}" expansion project product hiring news after:{cutoff}')]


def company_name_present(name, text):
    def clean(value):
        return ' '.join(re.findall(r'[^\W_]+', str(value).casefold()))
    name, text = clean(name), clean(text)
    if len(name) >= 5 and re.search(r'(?<!\w)' + re.escape(name) + r'(?!\w)', text):
        return True
    # Only drop conventional terminal legal forms. A short single-word brand
    # remains ambiguous and must be reviewed rather than matched loosely.
    core = re.sub(r'(?:\s+(?:ltd|limited|inc|llc|gmbh|bv|pty|co))+\s*$', '', name).strip()
    return len(core) >= 8 and len(core.split()) >= 2 and bool(
        re.search(r'(?<!\w)' + re.escape(core) + r'(?!\w)', text))


def website_queries(customer):
    """Search hints only; a result title or snippet never verifies a website."""
    name = re.sub(r'["\r\n]', ' ', str(customer.get('custName') or '')).strip()[:160]
    country = str(customer.get('labels', {}).get('countryId') or '').strip()[:80]
    country = next((COUNTRIES[code] for code, label in OPTIONS['countries']
                    if country in (label, code, COUNTRIES.get(code))), country)
    if not name:
        return []
    # Localized CRM country labels can force search toward translated directories.
    # An email domain is a search clue, not a URL to guess or proof of identity:
    # company mail and website domains may legitimately differ.
    email = str(customer.get('mailAddress') or '').strip().rsplit('@', 1)
    mail_domain = email[-1].lower() if len(email) == 2 else ''
    corporate_domain = (mail_domain not in PUBLIC_MAIL and len(mail_domain) <= 253
                        and re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}', mail_domain))
    fallback = (f'"{name}" "{mail_domain}"' if corporate_domain
                else f'"{name}" company products')
    return [f'"{name}" {country} official website', fallback]


def website_identity(customer, page, domain):
    """Require name and two independent clues before using a discovered site as official."""
    identity_text = page.get('identity_text') or page.get('text', '')
    name = company_name_present(customer.get('custName', ''), identity_text)
    country = str(customer.get('labels', {}).get('countryId') or '').strip()
    names = {country.casefold()} if country else set()
    names.update(COUNTRIES[code].casefold() for code, label in OPTIONS['countries']
                 if country in (label, code, COUNTRIES.get(code)))
    body = str(identity_text).casefold()
    country_match = any(len(value) >= 4 and re.search(r'(?<!\w)'+re.escape(value)+r'(?!\w)', body)
                        for value in names)
    email = str(customer.get('mailAddress') or '').rsplit('@', 1)
    mail_domain = email[-1].casefold().removeprefix('www.') if len(email) == 2 else ''
    mail_match = bool(mail_domain and (mail_domain == domain or mail_domain.endswith('.'+domain)))
    name_words = [word for word in re.findall(r'[a-z0-9]+', str(customer.get('custName') or '').casefold())
                  if len(word) >= 4 and word not in {'company', 'group', 'limited', 'gmbh', 'electronics', 'technology'}]
    domain_match = any(word in domain.replace('-', '') for word in name_words)
    return {'name_match': name, 'country_match': country_match, 'mail_domain_match': mail_match,
            'domain_name_match': domain_match,
            'verified': bool(name and (mail_match or (country_match and domain_match)))}


def build_review(customer, sources, facts, contacts, clues, gaps, website=None):
    website = website or {}
    domain = website.get('host') or host(customer.get('web', ''))
    official = [s for s in sources if s['dimension'] == 'website' and host(s['url']) == domain]
    name_match = any(s.get('company_name_match') or company_name_present(customer.get('custName', ''), s['text']) for s in official)
    if name_match:
        summary = (('公开搜索发现的站点' if website.get('status') == 'discovered_verified' else '孚盟提供的官网')
                   + '中出现客户公司名，形成主体一致性线索；不等于工商或信用核验。')
    elif website.get('status') == 'crm_read_restricted':
        summary = '孚盟已提供官网地址，但页面触发人机验证、访问限制或动态加载，自动读取受限；官网地址已保留，企业主体仍需业务员人工核实。'
    elif website.get('status') == 'crm_needs_confirmation':
        summary = '孚盟提供的网址未核对到客户公司名，网页内容暂未用于客户分析；请核实网址与企业主体。'
    else:
        # Business rule (2026-11-19): the "尚未核实客户官网与企业主体"
        # conclusion is removed. status still records that clues are missing.
        summary = ''
    identity = {
        'status': 'consistent_clues' if name_match else 'needs_confirmation',
        'summary': summary,
        'website_host': domain, 'website_read': bool(official),
        'website_discovery': website,
        'legal_registration': 'not_checked', 'credit_assessment': 'not_checked',
    }
    evidence = [{'id': f'EV-{i+1:03d}', 'dimension': f['dimension'], 'topic': f.get('topic', 'business'),
                 'text': f['text'], 'quote': f['quote'], 'url': f['url'],
                 'verification': 'quote_matched_only', 'subject_review_required': True}
                for i, f in enumerate(facts)]
    company_evidence = [e for e in evidence if e['dimension'] == 'website' and host(e['url']) == domain]
    def entries(topic):
        return [{'text': e['text'], 'evidence_id': e['id'], 'url': e['url']} for e in company_evidence if e['topic'] == topic][:3]
    warnings, actions = [], []
    if not official:
        warnings.append('官网未成功读取或本次未选择官网分析，不能据此判定企业无效或失信。')
    if website.get('status') == 'crm_read_restricted':
        warnings.append('官网地址存在但自动读取受限；不得把验证页或搜索摘要当作客户事实，可由业务员核对网址后生成保守询问正文。')
    if website.get('status') == 'candidate_review':
        warnings.append('找到候选站点，但主体匹配依据不足；候选页面未作为客户事实或邮件依据。')
    if not name_match:
        actions.append('先核对孚盟公司名、品牌名与官网主体，避免把同名企业资料用于邮件。')
    email = customer.get('mailAddress', '')
    email_domain = email.rsplit('@', 1)[-1].casefold() if isinstance(email, str) and '@' in email else ''
    if domain and email_domain and email_domain != domain and not email_domain.endswith('.'+domain):
        warnings.append('孚盟联系人邮箱域名与官网不一致，可能是公共邮箱、集团域名或旧资料，需人工确认；不据此认定欺诈。')
    if not entries('contact_role'):
        actions.append('尚未确认采购或技术决策角色，可先向现有联系人请求转介负责电源选型或采购的同事。')
    if not entries('company_signal'):
        actions.append('没有已核对的公司经营动态，正文围绕已知业务提问，不编写扩产、招人或近期采购故事。')
    if not contacts:
        actions.append('如需新增联系方式，请核对官网联系页；不猜测个人邮箱或自动回写孚盟。')
    return {
        'version': 1, 'identity': identity, 'evidence': evidence,
        'customer_business': entries('business'), 'product_fit': entries('product_fit'),
        'contact_roles': entries('contact_role'), 'company_signals': entries('company_signal'),
        'risk_clues': entries('risk_clue'), 'review_notes': warnings,
        'next_actions': actions[:4], 'score': None,
        'decision': 'human_review_required',
        'coverage': {'website_pages': len(official), 'quoted_claims': len(evidence),
                     'independent_domains': len({host(s['url']) for s in sources}),
                     'search_clues': len(clues), 'collection_gaps': len(gaps)},
        'not_checked': ['工商登记', '海关采购记录', '信用及付款能力', 'WHOIS 域名年龄', '制裁名单'],
    }


def draft_review_context(analysis):
    """Only review cautions/actions; no raw pages or personal contact payload."""
    review = analysis.get('due_diligence')
    if not isinstance(review, dict):
        return {}
    return {'identity_review_required': review.get('identity', {}).get('status') != 'consistent_clues',
            'review_notes': review.get('review_notes', [])[:3],
            'next_actions': review.get('next_actions', [])[:3],
            'unperformed_checks': review.get('not_checked', [])}
