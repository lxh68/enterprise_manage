"""Server-side public search/fetch adapters; credentials never enter result payloads."""
from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import threading
import time
from urllib.parse import urljoin, urlsplit

from modules.marketing.providers import ProviderError, SerperSearch, WebsiteReader, canonical_site, json_request
from modules.marketing.search_terms import COUNTRIES


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class PublicCache:
    def __init__(self, maximum=128):
        self.values = OrderedDict()
        self.maximum = maximum
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            item = self.values.get(key)
            if not item or item[0] <= time.monotonic():
                self.values.pop(key, None)
                return None
            self.values.move_to_end(key)
            return deepcopy(item[1])

    def put(self, key, value, ttl):
        with self.lock:
            self.values[key] = (time.monotonic()+ttl, deepcopy(value))
            self.values.move_to_end(key)
            while len(self.values) > self.maximum:
                self.values.popitem(last=False)


_PUBLIC_CACHE = PublicCache()


def load_deepseek_key():
    filename = os.environ.get('KULONTOOL_DEEPSEEK_KEY_FILE')
    if not filename and os.name != 'nt':
        filename = '/etc/kulontool-isolated/deepseek-search.key'
    if not filename:
        return ''
    try:
        path = Path(filename)
        if path.is_symlink() or not path.is_file():
            return ''
        value = path.read_text(encoding='utf-8-sig').strip()
        return value if re.fullmatch(r'sk-[A-Za-z0-9_-]{16,200}', value) else ''
    except (OSError, UnicodeError):
        return ''


class DeepSeek:
    def __init__(self, key, transport=json_request, cache=None):
        self._key = key
        self.transport = transport
        self.cache = _PUBLIC_CACHE if cache is None else cache

    def __repr__(self):
        return '<DeepSeek configured>'

    def request(self, kind, payload):
        return self.transport('https://api.deepseek.com/v1/tools/'+kind,
                              {'Authorization': 'Bearer '+self._key}, payload, timeout=25)

    def search(self, query, country='us', count=6, *, page=1):
        if page != 1:
            raise ProviderError('DeepSeek 搜索不支持分页，后续页保留 Serper。')
        # Country is query vocabulary, never a fabricated localization IP.
        location = COUNTRIES.get(country.upper(), '')
        suffix = ' '+location if location and location.casefold() not in query.casefold() else ''
        # The caller can supply long CRM names; trim without breaking quoted phrases.
        query = re.sub(r'[\r\n]', ' ', str(query)).strip()
        if len(query+suffix) > 128:
            query = query.replace('"', '')[:128-len(suffix)].rstrip()
        query += suffix
        if not query:
            raise ProviderError('搜索词不能为空。')
        count = max(1, min(10, int(count)))
        cache_key = ('deepseek-search-v1', query, count)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached, True
        raw = self.request('search', {'query': query, 'count': count, 'need_content': True})
        if not isinstance(raw.get('results'), list):
            raise ProviderError('DeepSeek 搜索返回格式无效。')
        found_at = timestamp()
        rows = []
        for item in raw['results'][:count]:
            if not isinstance(item, dict) or not isinstance(item.get('url'), str):
                continue
            rows.append({'url': item['url'][:2000], 'title': str(item.get('title') or '')[:300],
                         'snippet': str(item.get('snippet') or '')[:1000],
                         'content': str(item.get('content') or '')[:60000],
                         'provider': 'deepseek_search', 'retrieved_at': found_at,
                         'publication_date': item.get('date') if isinstance(item.get('date'), str) else None})
        if rows:
            self.cache.put(cache_key, rows, 900)
        return rows, False

    def fetch(self, url):
        canonical_site(url)
        cache_key = ('deepseek-fetch-v1', url)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached, True
        raw = self.request('fetch', {'url': url})
        if not isinstance(raw.get('content'), str) or not raw['content'].strip():
            raise ProviderError('DeepSeek 未取得可用网页正文。')
        result = {'url': url, 'title': str(raw.get('title') or '')[:300],
                  'content': raw['content'][:60000], 'provider': 'deepseek_fetch', 'retrieved_at': timestamp()}
        self.cache.put(cache_key, result, 21600)
        return result, False


def markdown_page(item, local=None):
    url = item['url']
    domain, _ = canonical_site(url)
    text = (str(item.get('title') or '')+'\n'+item['content']).strip()[:30000]
    details = []
    for label, target in re.findall(r'(?<!!)\[([^\]\n]{0,300})\]\(([^\s)]+)\)', item['content']):
        target = urljoin(url, target.strip('<>'))
        try:
            candidate, _ = canonical_site(target)
            if candidate == domain and not urlsplit(target).query and len(details) < 100:
                target = target.split('#', 1)[0]
                if not any(d['url'] == target for d in details):
                    details.append({'url': target, 'text': label})
        except ProviderError:
            continue
    emails = sorted(set(re.findall(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', text)))[:10]
    phones = re.findall(r'tel:([+0-9() .-]{5,40})', text)[:10]
    page = dict(local or {})
    page.update(url=url, text=text, identity_text=text+' '+str((local or {}).get('identity_text', ''))[:8000],
                links=[d['url'] for d in details][:20], link_details=details,
                emails=sorted(set(emails+(local or {}).get('emails', [])))[:10],
                phones=list(dict.fromkeys(phones+(local or {}).get('phones', [])))[:10],
                method=item['provider'], retrieved_at=item['retrieved_at'],
                quality='readable' if len(text) >= 120 else 'sparse', external_links=[])
    if local:
        page['link_details'] = (local.get('link_details', [])+details)[:100]
        page['links'] = list(dict.fromkeys(local.get('links', [])+page['links']))[:20]
    return page


class ResearchReader:
    def __init__(self, direct, deepseek, max_fetches=3):
        self.direct, self.deepseek = direct, deepseek
        self.max_fetches = max_fetches
        self.fetch_requests = 0
        self.seeds, self.events = {}, []
        self.disabled = False

    def seed(self, hit):
        if hit.get('content'):
            try:
                canonical_site(hit['url'])
                self.seeds[hit['url'].split('#', 1)[0]] = deepcopy(hit)
            except ProviderError:
                pass

    def read_source(self, url, cancel=None):
        # Public directories remain clues; never turn them into company facts.
        return self.direct.read_source(url, cancel)

    def read(self, url, cancel=None):
        if cancel and cancel.is_set():
            raise ProviderError('任务已停止')
        canonical_site(url)
        local, failure, access_denied = None, None, False
        try:
            local = self.direct.read(url, cancel)
            if local.get('quality') == 'challenge':
                failure = ProviderError('官网触发人机或安全验证，自动读取受限。')
                access_denied = True
            elif local.get('quality') != 'sparse' and len(local.get('text', '')) >= 120:
                return local
        except (ProviderError, OSError) as error:
            failure = error
            # Never call another fetch provider to bypass an explicit denial.
            # An already returned search-index body may still be used with its
            # own provenance; it does not make a new request to the blocked site.
            access_denied = isinstance(error, ProviderError) and any(
                s in str(error) for s in ('robots', 'HTTP 401', 'HTTP 403', '其他域名', '非公网'))
        if cancel and cancel.is_set():
            raise ProviderError('任务已停止')
        seeded = self.seeds.get(url.split('#', 1)[0])
        if seeded and len(seeded.get('content', '')) >= 120:
            return markdown_page(seeded, local)
        if access_denied:
            raise failure
        if not self.disabled and self.fetch_requests < self.max_fetches:
            self.fetch_requests += 1
            try:
                item, cached = self.deepseek.fetch(url)
                self.events.append({'provider': 'deepseek_fetch', 'url': url, 'status': 'cached' if cached else 'ok'})
                return markdown_page(item, local)
            except ProviderError as error:
                code = error.details.get('http_status')
                self.events.append({'provider': 'deepseek_fetch', 'url': url, 'status': 'failed', 'http_status': code})
                if code in (401, 402, 403):
                    self.disabled = True
        if local:
            return local
        raise failure or ProviderError('尚未取得可用公开网页正文。')


class ResearchSearch:
    def __init__(self, primary, deepseek, reader, max_requests=7, max_supplement=2, supplement_official_only=False):
        self.primary, self.deepseek, self.reader = primary, deepseek, reader
        self.limit, self.max_supplement = max_requests, max_supplement
        self.requests, self.supplement = 0, 0
        self.events = []
        self.disabled = False
        self.supplement_official_only = supplement_official_only

    def set_budget(self, count):
        self.limit = max(0, int(count))

    def search(self, query, country='us', count=10, *, page=1):
        if self.requests >= self.limit:
            raise ProviderError('已达到本次搜索请求总预算。')
        rows, failure = [], None
        self.requests += 1
        try:
            rows = self.primary.search(query, country=country, count=count, page=page)
            rows = [dict(row, provider='serper') for row in rows if isinstance(row, dict)]
            self.events.append({'provider': 'serper', 'status': 'ok', 'page': page})
        except (ProviderError, OSError) as error:
            failure = error
            self.events.append({'provider': 'serper', 'status': 'failed', 'page': page})
        # Preserve Serper pagination. Supplement only a bounded number of first-page queries.
        eligible = (not self.supplement_official_only or 'official website' in query or 'company products' in query
                    or query.startswith('site:') or bool(re.search(r'"[^\"]+"\s+"[a-z0-9.-]+"$', query)))
        if eligible and page == 1 and not self.disabled and self.supplement < self.max_supplement and self.requests < self.limit:
            self.supplement += 1; self.requests += 1
            try:
                extra, cached = self.deepseek.search(query, country, count=min(6, count))
                for row in extra:
                    self.reader.seed(row)
                # Keep successful existing results visible while adding a second index.
                combined = []
                for i in range(max(len(rows), len(extra))):
                    if i < len(rows):combined.append(rows[i])
                    if i < len(extra):combined.append(extra[i])
                rows = combined
                self.events.append({'provider': 'deepseek_search', 'status': 'cached' if cached else 'ok', 'page': 1})
            except ProviderError as error:
                code = error.details.get('http_status')
                self.events.append({'provider': 'deepseek_search', 'status': 'failed', 'http_status': code, 'page': 1})
                if code in (401, 402, 403):
                    self.disabled = True
        if not rows and failure:
            raise ProviderError('搜索暂不可用，未取得可用检索线索。')
        unique = OrderedDict()
        for row in rows:
            url = str(row.get('url') or '').split('#', 1)[0]
            if url and url not in unique:
                # Body material stays in the reader, not in unverified social clues or model snippets.
                unique[url] = {k: v for k, v in row.items() if k != 'content'}
        return list(unique.values())[:max(count, min(12, len(unique)))]

    def report(self):
        return {'search_requests': sum(e['status'] != 'cached' for e in self.events),
                'budget_used': self.requests, 'fetch_requests': self.reader.fetch_requests,
                'events': deepcopy(self.events+self.reader.events), 'deepseek_configured': True}


def research_providers(credentials, *, discovery=False):
    primary, direct = SerperSearch(credentials), WebsiteReader()
    key = load_deepseek_key()
    if not key:
        return primary, ResearchReader(direct, None, max_fetches=0)
    api = DeepSeek(key)
    reader = ResearchReader(direct, api)
    return ResearchSearch(primary, api, reader, max_requests=100 if discovery else 7,
                          supplement_official_only=not discovery), reader
