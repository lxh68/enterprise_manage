"""Injected business policy. Use trusted server accounts and a company-wide CRM snapshot.

No geographical assumptions, CRM credentials, UI or external writes belong here.
"""
from copy import deepcopy
import re
import unicodedata
from urllib.parse import urlsplit

PUBLIC_MAIL = {'gmail.com', 'outlook.com', 'hotmail.com', 'yahoo.com', 'qq.com', '163.com', 'live.com'}

# Explicit business defaults; kept separate from profile input and UI widgets.
REGION_COUNTRIES = {
    '欧洲区': 'DE IT FR ES NL GB PL CH AT SE DK BE PT IE NO CZ HU RO SK HR RS LT'.split(),
    '北美区': 'US CA MX'.split(),
    '南美洲': 'BR AR CL CO PE'.split(),
    '中非区': 'TR AE SA IL QA KW EG ZA NG KE MA ET'.split(),
    '亚洲区': 'IN VN TH MY ID PK BD LK PH SG'.split(),
    '东澳区': 'JP KR AU NZ'.split(),
}
REGION_MARKETS = {
    '欧洲区': ['europe'], '北美区': ['north_america'], '南美洲': ['south_america'],
    '中非区': ['central_africa'], '亚洲区': ['asia'], '东澳区': ['oceania_east'],
}


class RegionScope:
    """Account guard for the acquisition module.

    Target regions and countries are chosen by the salesperson: the account only
    decides the starting point of a brand-new profile and whether the account may
    work at all. Nothing in a profile is silently rewritten from the account
    region any more.
    """

    def __init__(self, account_provider, region_countries=None):
        self.account_provider = account_provider
        self.region_countries = deepcopy(REGION_COUNTRIES if region_countries is None else region_countries)

    def automatic_profile(self, profile):
        from modules.marketing.profiles import countries_of_regions, migrate_profile
        result = migrate_profile(profile)
        if not result.get('countries') and not result.get('regions'):
            account = self.account_provider()
            result['regions'] = list(REGION_MARKETS.get(account.get('region'), ['europe']))
            result['countries'] = countries_of_regions(result['regions'])
        return result

    def countries(self):
        account = self.account_provider()  # Must resolve current authenticated server account.
        if not account or account.get('enabled') is False:
            raise ValueError('登录账号不可用。')
        from modules.marketing.profiles import OPTIONS
        return set(dict(OPTIONS['countries']))

    def profile(self, profile):
        chosen = profile.get('countries', [])
        if not chosen and not profile.get('regions'):
            raise ValueError('请选择目标地区或目标国家。')
        if chosen and not set(chosen) <= self.countries():
            raise ValueError('目标国家含有未配置的国家，请重新选择。')
        return deepcopy(profile)

    def lead(self, analysis, profile=None):
        country = next((j for j in analysis['decision']['judgments'] if j['id'] == 'countries'), {})
        matched = [code for code in country.get('matched_codes', []) if code in self.countries()]
        if country.get('status') != '符合' or not matched:
            raise ValueError('客户所在国家尚未核实，请在邮件生成器中确认后再发送。')
        target = (profile or {}).get('countries') or []
        if target and not set(matched) & set(target):
            raise ValueError('客户国家不在画像目标国家内，请在邮件生成器中确认后再发送。')


def _name(value):
    return re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', value).casefold())


def _domain(value):
    value = str(value or '').strip().lower()
    parts = urlsplit(value if '://' in value else 'https://'+value)
    host = parts.hostname or ''
    return host.removeprefix('www.').rstrip('.')


class RegistryReadError(RuntimeError):
    """A classified read failure, without upstream payloads or credentials."""
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def registry_read_error(message):
    text = str(message).lower()
    for needles, code, reason in (
        (('证书',), 'tls', '后台连接孚盟时证书校验失败，请联系管理员'),
        (('代理',), 'proxy', '后台连接孚盟时代理异常，请联系管理员'),
        (('超时', 'timeout'), 'timeout', '读取孚盟客户库超时，请稍后重新核实'),
        (('分页重复',), 'repeated_page', '孚盟返回重复分页，已停止读取，无法确认全公司客户库完整性'),
        (('分页提前结束',), 'incomplete_pages', '孚盟分页提前结束，返回数量未达到接口声明的总数'),
        (('安全限制',), 'page_limit', '孚盟分页超过读取安全上限，需管理员检查客户库规模与分页配置'),
        (('未启用', 'app id', 'app secret', 'accesstoken', 'http 401', 'http 403'), 'authentication', '孚盟连接配置或认证不可用，请联系管理员'),
        (('连接',), 'connection', '后台暂时无法连接孚盟，请稍后重新核实'),
        (('格式', 'json'), 'invalid_response', '孚盟返回格式异常，无法确认客户库完整性'),
    ):
        if any(needle in text for needle in needles):
            return RegistryReadError(code, reason)
    return RegistryReadError('read_failed', '孚盟客户库读取失败，无法确认数据完整性，请稍后重试或联系管理员')


class CompanyRegistry:
    """Snapshot provider runs privately, before employee visibility filtering.

    It returns (normalized company rows, complete_bool). No owner/contact records
    are returned from check(); a missing or incomplete snapshot cannot clear a lead.

    ``contact_email_provider`` optionally supplies a company-wide set of CRM
    contact emails plus a completeness flag. It is a read-only in-memory
    snapshot: the request path never issues a per-customer CRM call.
    """
    def __init__(self, snapshot_provider, contact_email_provider=None):
        self.snapshot_provider = snapshot_provider
        self.contact_email_provider = contact_email_provider

    @staticmethod
    def _contact_emails(provider):
        """Return (frozenset, complete). Any failure degrades to 'not indexed'."""
        if provider is None:
            return frozenset(), False
        try:
            value = provider()
        except Exception:
            return frozenset(), False
        if isinstance(value, tuple) and len(value) == 2:
            emails, complete = value
        else:
            emails, complete = value, True
        if not isinstance(emails, (set, frozenset, list, tuple)):
            return frozenset(), False
        return (frozenset(str(item).strip().casefold()
                          for item in emails if isinstance(item, str)),
                bool(complete))

    @classmethod
    def from_fumamx(cls, private_client, contact_email_provider=None):
        """Construct on the backend only; never pass employee-filtered client lists."""
        def snapshot():
            rows, message = private_client.list_customers()
            if rows is None or message != 'ok':
                raise registry_read_error(message)
            return rows, True
        return cls(snapshot, contact_email_provider=contact_email_provider)

    def check(self, lead):
        try:
            rows, complete = self.snapshot_provider()
        except RegistryReadError as error:
            return {'status': 'unavailable', 'reason': str(error), 'code': error.code,
                    'excluded': False, 'contact_index_complete': False}
        except Exception:
            return {'status': 'unavailable', 'reason': '孚盟客户库暂不可核查',
                    'excluded': False, 'contact_index_complete': False}
        # An incomplete snapshot must never clear a lead, and must never be
        # mistaken for a confirmed duplicate either.
        if complete is not True or not isinstance(rows, list):
            return {'status': 'unavailable', 'reason': '孚盟全公司客户数据不完整',
                    'excluded': False, 'contact_index_complete': False}
        name = _name(lead.get('name', ''))
        domain = _domain(lead.get('url', ''))
        emails = {e.casefold().strip() for p in lead.get('pages', []) for e in p.get('emails', []) if isinstance(e, str)}
        contact_emails, contacts_complete = self._contact_emails(self.contact_email_provider)
        domain_match = name_match = email_match = contact_match = False
        for row in rows:
            row_emails = set(re.findall(r'[\w.%+\-]+@[\w.\-]+\.[A-Za-z]{2,}', str(row.get('email', '')) .lower()))
            row_domains = {_domain(row.get('website', ''))}
            row_domains.update(e.rsplit('@', 1)[1] for e in row_emails if e.rsplit('@', 1)[1] not in PUBLIC_MAIL)
            if domain and domain not in PUBLIC_MAIL and domain in row_domains:
                domain_match = True
            email_match = email_match or bool(emails & row_emails)
            name_match = name_match or bool(name and name == _name(row.get('company_name', '')))
        contact_match = bool(emails & contact_emails)
        checks = [{'id': 'registry_snapshot', 'label': '客户库完整性', 'status': 'passed',
                   'message': '已成功读取本次完整客户库快照。'}]
        for key, label, available, matched in (
            ('domain', '官网域名比对', bool(domain and domain not in PUBLIC_MAIL), domain_match),
            ('name', '企业名称比对', bool(name), name_match),
            ('email', '公开邮箱比对', bool(emails), email_match),
            ('contact_email', '孚盟联系人邮箱比对', bool(emails) and contacts_complete, contact_match),
        ):
            if key == 'contact_email' and not contacts_complete:
                message = ('孚盟联系人邮箱索引尚未读取完整，本次未据此比对。' if not matched
                           else '存在相同记录，已自动排除。')
            else:
                message = ('存在相同记录，已自动排除。' if matched else
                           '本次完整快照中未发现相同记录。' if available else '该客户未取得此项资料，本次未比对。')
            checks.append({'id': 'registry_'+key, 'label': label,
                           'status': 'blocked' if matched else 'passed' if available else 'skipped',
                           'message': message})
        possible = name_match or email_match or contact_match
        excluded = domain_match or possible
        if domain_match:
            reason = '官网域名与公司孚盟已有客户相同，已自动排除'
        elif possible:
            reason = '公司名、主档邮箱或联系人邮箱与孚盟已有客户相同，已自动排除'
        else:
            reason = '本次完整快照未发现相同客户；不代表绝对无重复'
            if self.contact_email_provider is not None and not contacts_complete:
                reason += '；联系人邮箱索引尚未读取完整'
        return {'status': 'existing' if domain_match else 'possible' if possible else 'clear',
                'checks': checks, 'reason': reason, 'excluded': bool(excluded),
                'contact_index_complete': bool(contacts_complete)}
