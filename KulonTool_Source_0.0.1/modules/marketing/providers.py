"""External adapters. No GUI, persistent secrets, or production-client access."""
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, urljoin, urlunsplit, unquote, quote
from urllib.robotparser import RobotFileParser
import http.client
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
import zlib

# All analysis and generation runs DeepSeek-first: the official DeepSeek API
# answers first, the GPT gateway is the fallback, MiMo is the last resort.
# The UI model picker exposes only the DeepSeek models; legacy GPT ids and
# retired DeepSeek gateway ids stay recognised so saved settings never break.
MODELS = ('deepseek-flash', 'deepseek-v4-pro')
LEGACY_MODELS = ('gpt-6.1-sol', 'gpt-5.6-sol', 'deepseek-v4-flash', 'deepseek-v4.1-flash')
DEFAULT_MODEL = 'deepseek-flash'
DEFAULT_GPT_MODEL = 'gpt-6.1-sol'
DEEPSEEK_MODEL = 'deepseek-flash'
DEEPSEEK_BASE_URL = 'https://api.deepseek.com/v1'
FALLBACK_MODEL = 'mimo-v2.6-flash'
FALLBACK_BASE_URL = 'https://api.xiaomimimo.com/v1'
USER_AGENT = 'KulonResearch/1.0'
# At most this many AI requests stream at once across all job threads.
_AI_SLOTS = threading.BoundedSemaphore(3)
# One automatic retry for transport failures only; never for rejections.
_RETRY_DELAY = 2.0


def select_model(model):
    # Anything that is not a current DeepSeek model (legacy GPT ids, retired
    # DeepSeek gateway ids, unknown values) collapses to the DeepSeek default
    # instead of failing a whole analysis.
    if model in MODELS:
        return model
    return DEFAULT_MODEL


class ProviderError(ValueError):
    def __init__(self, message, details=None):
        super().__init__(message)
        self.details = details or {}


def shared_deepseek_key():
    """The server-managed DeepSeek key shared with web search; never printed."""
    try:
        # Dynamic import keeps the server-only retrieval module out of the
        # client bundle; the client simply runs without a shared key.
        import importlib
        retrieval = importlib.import_module('modules.marketing.retrieval')
        return retrieval.load_deepseek_key()
    except (ImportError, OSError, ValueError):
        return ''


@dataclass(repr=False)
class Credentials:
    base_url: str
    ai_key: str = field(repr=False)
    serper_key: str = field(repr=False)
    fallback_base_url: str = ''
    fallback_ai_key: str = field(default='', repr=False)
    deepseek_base_url: str = ''
    deepseek_ai_key: str = field(default='', repr=False)

    @property
    def has_fallback(self):
        return bool(self.fallback_base_url and self.fallback_ai_key)

    @property
    def has_deepseek(self):
        return bool(self.deepseek_ai_key)

    @classmethod
    def load(cls, path):
        try:
            raw = Path(path).read_bytes()
            text = None
            for encoding in ('utf-8-sig', 'utf-16', 'gb18030'):
                try:
                    text = raw.decode(encoding)
                    break
                except UnicodeError:
                    continue
            if text is None:
                raise ValueError()
            values = {}
            pending_ai = ''
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                # A backup route is optional; the same file may only carry the primary.
                deepseek = bool(re.search(r'deepseek', line, re.I))
                backup = bool(re.search(r'备用|后备|fallback|backup', line, re.I))
                urls = re.findall(r'https://[^\s<>"\x27]+', line)
                if urls:
                    parts = urlsplit(urls[0])
                    if parts.username or parts.password or parts.query or parts.fragment:
                        raise ValueError()
                    if deepseek:
                        values['deepseek_base_url'] = urls[0].rstrip('/')
                    else:
                        values['fallback_base_url' if backup else 'base_url'] = urls[0].rstrip('/')
                    remainder = line
                    for url in urls:
                        remainder = remainder.replace(url, '')
                    tokens = re.findall(r'[A-Za-z0-9_-]{20,}', remainder)
                    if len(tokens) == 1:
                        if deepseek or pending_ai == 'deepseek':
                            values['deepseek_ai_key'] = tokens[0]
                        elif pending_ai:
                            values['fallback_ai_key' if pending_ai == 'backup' else 'ai_key'] = tokens[0]
                    continue
                pair = re.split(r'[:：=]', line, maxsplit=1)
                if len(pair) != 2:
                    continue
                label, value = pair[0].lower(), pair[1].strip().strip('"\x27')
                if 'serper' in label:
                    values['serper_key'] = value
                elif deepseek:
                    pending_ai = 'deepseek'
                    if value:
                        values['deepseek_ai_key'] = value
                elif 'ai' in label or '模型' in label:
                    pending_ai = 'backup' if backup else 'primary'
                    if value:
                        values['fallback_ai_key' if backup else 'ai_key'] = value
            if any(not values.get(key) for key in ('base_url', 'ai_key', 'serper_key')):
                raise ValueError()
            if not values.get('fallback_ai_key'):
                values.pop('fallback_base_url', None)
            elif not values.get('fallback_base_url'):
                values['fallback_base_url'] = FALLBACK_BASE_URL
            if not values.get('deepseek_ai_key'):
                values.pop('deepseek_base_url', None)
                # The shared server key fills the DeepSeek fallback when the
                # marketing key file does not name one.
                shared = shared_deepseek_key()
                if shared:
                    values.update(deepseek_base_url=DEEPSEEK_BASE_URL, deepseek_ai_key=shared)
            elif not values.get('deepseek_base_url'):
                values['deepseek_base_url'] = DEEPSEEK_BASE_URL
            return cls(**values)
        except (OSError, ValueError, TypeError):
            raise ProviderError('密钥文件格式不完整：需要 AI 地址、AI Key 和 Serper Key；密钥内容未输出。') from None


def collect_stream(response):
    """Aggregate one OpenAI-compatible SSE response; never publish partial analysis."""
    chunks, finish, usage = [], None, {}
    received, done, started = 0, False, time.monotonic()
    while True:
        if time.monotonic()-started > 240:
            raise ProviderError('分析响应超过总时限，请减少条件后重试。')
        line = response.readline(65537)
        received += len(line)
        if len(line) > 65536 or received > 2_000_000:
            raise ProviderError('分析响应超过大小限制。')
        if not line:
            break
        if not line.startswith(b'data:'):
            continue
        body = line[5:].strip()
        if body == b'[DONE]':
            done = True
            break
        if not body:
            continue
        item = json.loads(body)
        if not isinstance(item, dict) or item.get('error'):
            raise ProviderError('模型流式响应报告错误，请手动重试。')
        if isinstance(item.get('usage'), dict):
            usage.update(item['usage'])
        if item.get('type') == 'message_start':
            usage.update(item.get('message', {}).get('usage', {}))
        elif item.get('type') == 'content_block_start':
            block = item.get('content_block', {})
            if block.get('type') == 'text' and isinstance(block.get('text'), str):
                chunks.append(block['text'])
        elif item.get('type') == 'content_block_delta':
            delta = item.get('delta', {})
            if delta.get('type') == 'text_delta' and isinstance(delta.get('text'), str):
                chunks.append(delta['text'])
        elif item.get('type') == 'message_delta':
            reason = item.get('delta', {}).get('stop_reason')
            if reason:
                finish = 'length' if reason == 'max_tokens' else 'stop'
        elif item.get('type') == 'message_stop':
            done = True
            break
        for choice in item.get('choices', []):
            if not isinstance(choice, dict):
                continue
            delta = choice.get('delta', {})
            text = delta.get('content') if isinstance(delta, dict) else None
            if isinstance(text, str):
                chunks.append(text)
            if choice.get('finish_reason'):
                finish = choice['finish_reason']
    if not chunks or (not done and finish is None):
        raise ProviderError('分析响应中断，未保存不完整的分析结论。', {'transient': True})
    if type(usage.get('input_tokens')) is int and type(usage.get('output_tokens')) is int:
        usage['total_tokens'] = usage['input_tokens']+usage['output_tokens']
    return {'choices': [{'message': {'content': ''.join(chunks)}, 'finish_reason': finish}],
            'usage': usage or {'reported': False}}


def json_request(url, headers, payload=None, timeout=65, stream=False):
    data = None if payload is None else json.dumps(payload).encode('utf-8')
    request = urllib.request.Request(url, data=data, headers={**headers, 'Content-Type': 'application/json', 'User-Agent': 'Mozilla/5.0 KulonResearch/1.0', 'Accept': 'application/json'})
    # Never forward credentials through a redirect, or use environment proxies.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):
            return None
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=timeout) as response:
            if stream and 'text/event-stream' in response.headers.get('Content-Type', '').lower():
                return collect_stream(response)
            data = response.read(2_000_001)
        if len(data) > 2_000_000:
            raise ProviderError('接口返回内容超过限制。')
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ProviderError('接口返回格式无效。')
        return result
    except urllib.error.HTTPError as error:
        # Classify known errors; never expose arbitrary provider bodies or echoed credentials.
        body = error.read(20000).decode('utf-8', errors='replace').lower()
        # Retry only gateway churn; rejections and config errors will not heal.
        transient = error.code in (429, 502, 503, 504, 524)
        if any(value in body for value in ('no available channel', '无可用渠道')):
            hint, transient = '服务商没有该模型的可用渠道，请核实 Key 分组和实际模型 ID。', False
        elif error.code == 402 or any(value in body for value in ('insufficient_quota', '余额不足', 'quota exhausted')):
            hint, transient = '接口余额或额度不足，请检查服务商账户。', False
        elif error.code == 401 or any(value in body for value in ('invalid_api_key', 'invalid token', '令牌无效')):
            hint, transient = '接口鉴权失败，请检查密钥配置。', False
        elif error.code == 403 and 'no permission to access group' in body:
            hint, transient = '当前接口密钥无权访问模型所在分组，请联系管理员核对网关分组权限。', False
        elif error.code == 429:
            hint = '接口请求受限，请稍后手动重试。'
        elif error.code in (502, 503, 504, 524):
            hint = '模型服务或网关超时，请稍后重试或选择其他已验证模型。'
        else:
            hint, transient = '请检查模型权限、接口地址或服务状态。', False
        raise ProviderError(f'接口请求失败（HTTP {error.code}）：'+hint,
                            {'http_status': error.code, 'transient': transient}) from None
    except ProviderError:
        raise
    except (OSError, http.client.HTTPException):
        # Connection drops and timeouts are worth one automatic retry.
        raise ProviderError('接口连接超时、连接失败或返回内容无法解析，请重试。', {'transient': True}) from None
    except ValueError:
        raise ProviderError('接口连接超时、连接失败或返回内容无法解析，请重试。') from None


class SerperSearch:
    def __init__(self, credentials):
        self.credentials = credentials

    def search(self, query, country='us', count=10, *, page=1):
        if type(page) is not int or not 1 <= page <= 3:
            raise ProviderError('搜索页码为 1～3。')
        language = {'de': 'de', 'nl': 'nl', 'fr': 'fr', 'es': 'es', 'it': 'it', 'pl': 'pl', 'jp': 'ja', 'kr': 'ko', 'pt': 'pt', 'br': 'pt'}.get(country.lower(), 'en')
        result = json_request('https://google.serper.dev/search', {'X-API-KEY': self.credentials.serper_key},
                              {'q': query, 'gl': country.lower(), 'hl': language, 'num': min(10, count), 'page': page}, timeout=25)
        rows = result.get('organic', [])
        if not isinstance(rows, list):
            raise ProviderError('搜索接口返回格式无效。')
        return [dict(title=str(r.get('title', ''))[:300], url=str(r.get('link', ''))[:2000],
                     snippet=str(r.get('snippet', ''))[:1000]) for r in rows if isinstance(r, dict)]


class AIClient:
    def __init__(self, credentials, model):
        if model not in MODELS + LEGACY_MODELS:
            raise ProviderError('请选择已配置的模型。')
        self.credentials, self.model = credentials, model

    def _routes(self):
        """DeepSeek first, the GPT gateway second, MiMo last; skip duplicates."""
        routes = []
        if self.credentials.has_deepseek:
            deepseek_model = self.model if self.model in MODELS else DEEPSEEK_MODEL
            routes.append((self.credentials.deepseek_base_url or DEEPSEEK_BASE_URL,
                           self.credentials.deepseek_ai_key, deepseek_model))
        routes.append((self.credentials.base_url, self.credentials.ai_key, DEFAULT_GPT_MODEL))
        if self.credentials.has_fallback:
            routes.append((self.credentials.fallback_base_url,
                           self.credentials.fallback_ai_key, FALLBACK_MODEL))
        unique = []
        seen = set()
        for route in routes:
            identity = (route[0].rstrip('/'), route[2])
            if identity not in seen:
                seen.add(identity)
                unique.append(route)
        return unique

    def complete(self, system, data, max_tokens=4500, schema=None):
        """Ask each route in turn (primary, DeepSeek, backup); never return half an answer."""
        routes = self._routes()
        failures = []
        for base, key, model in routes:
            try:
                parsed, usage = self._complete_with_retry(base, key, model,
                                                          system, data, max_tokens, schema)
            except ProviderError as error:
                failures.append((model, error))
                continue
            usage = dict(usage) if isinstance(usage, dict) else {}
            if model != self.model:
                # The caller keeps the chosen model; usage records the route that answered.
                usage.update(model=model, fallback_from=self.model)
            return parsed, usage
        primary_model, primary = failures[0]
        rest = failures[1:]
        if not rest:
            raise primary from None
        names = '、'.join(model for model, _ in rest)
        tail = '；'.join(str(error) for _, error in rest)
        details = dict(primary.details)
        details.update(fallback_model=rest[-1][0], fallback_error=tail)
        raise ProviderError(f'{primary}（备用模型 {names} 也不可用：{tail}）', details) from None

    def _complete_with_retry(self, base_url, api_key, model, system, data, max_tokens, schema):
        """One automatic retry for transient transport failures only."""
        for attempt in range(2):
            try:
                return self._complete(base_url, api_key, model, system, data, max_tokens, schema)
            except ProviderError as error:
                if attempt or not error.details.get('transient'):
                    raise
                time.sleep(_RETRY_DELAY)

    def _complete(self, base_url, api_key, model, system, data, max_tokens, schema):
        base = base_url.rstrip('/')
        host = (urlsplit(base).hostname or '').lower()
        # The official DeepSeek API speaks the OpenAI dialect; older gateway
        # routes for deepseek-* IDs spoke the Anthropic one (kept for saved setups).
        deepseek_api = host == 'api.deepseek.com' or host.endswith('.deepseek.com')
        native = model.startswith('deepseek-') and not deepseek_api
        backup = model == FALLBACK_MODEL
        route = '/messages' if native else '/chat/completions'
        endpoint = base + (route if base.endswith('/v1') else '/v1'+route)
        payload = {'model': model, 'messages': [{'role': 'system', 'content': system},
             {'role': 'user', 'content': json.dumps(data, ensure_ascii=False)}],
             'max_tokens': max_tokens, 'stream': True}
        if backup or deepseek_api:
            # MiMo and DeepSeek reason by default; keep the token budget for the JSON answer.
            payload['thinking'] = {'type': 'disabled'}
        elif not native:
            payload['reasoning_effort'] = 'low'
        if schema:
            if deepseek_api:
                payload['response_format'] = {'type': 'json_object'}
            else:
                payload['response_format'] = {'type': 'json_schema', 'json_schema': {
                    'name': 'marketing_result', 'strict': True, 'schema': schema}}
        headers = {'Authorization': 'Bearer '+api_key}
        if native:
            headers['anthropic-version'] = '2023-06-01'
            payload = {'model': model, 'system': system, 'max_tokens': max_tokens,
                       'thinking': {'type': 'disabled'}, 'stream': True,
                       'messages': [{'role': 'user', 'content': json.dumps(data, ensure_ascii=False)}]}
            if schema:
                payload['system'] += '\nRequired output JSON schema: '+json.dumps(schema, ensure_ascii=False)
        elif schema and (backup or deepseek_api):
            # A strict schema is not guaranteed off the gateway, so restate it.
            payload['messages'][0]['content'] += ('\nRequired output JSON schema: '
                                                  + json.dumps(schema, ensure_ascii=False))
        with _AI_SLOTS:
            result = json_request(endpoint, headers, payload, timeout=150, stream=True)
        if native and 'choices' not in result:
            blocks = result.get('content', [])
            if not isinstance(blocks, list):
                raise ProviderError('模型返回的正文格式无效。')
            content = ''.join(block['text'] for block in blocks if isinstance(block, dict) and
                              block.get('type') == 'text' and isinstance(block.get('text'), str))
            result = {'choices': [{'message': {'content': content},
                                  'finish_reason': 'length' if result.get('stop_reason') == 'max_tokens' else 'stop'}],
                      'usage': result.get('usage', {})}
        try:
            choice = result['choices'][0]
            if choice.get('finish_reason') == 'length':
                content = choice.get('message', {}).get('content', '')
                raise ProviderError('AI 输出达到单次长度限制，未采用截断内容。',
                    {'code': 'output_length', 'usage': result.get('usage', {}),
                     'content_characters': len(content) if isinstance(content, str) else 0,
                     'judgment_id_count': len(re.findall(r'"id"\s*:', content)) if isinstance(content, str) else 0,
                     'starts_json': isinstance(content, str) and content.lstrip().startswith('{'),
                     'has_thinking_prefix': isinstance(content, str) and content.lstrip().startswith('<think>')})
            content = choice['message']['content']
            if not isinstance(content, str):
                raise ValueError()
            content = re.sub(r'^\s*<think>.*?</think>\s*', '', content, flags=re.S)
            content = re.sub(r'^```(?:json)?\s*|\s*```$', '', content.strip())
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                raise ValueError()
            usage = result.get('usage', {})
            usage = usage if isinstance(usage, dict) else {}
            if type(usage.get('input_tokens')) is int and type(usage.get('output_tokens')) is int:
                usage['total_tokens'] = usage['input_tokens']+usage['output_tokens']
            return parsed, usage
        except ProviderError:
            raise
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError('AI 返回的结构不完整，请重新分析；未采用无效结果。') from None


BLOCKED_HOSTS = ('linkedin.com', 'facebook.com', 'youtube.com', 'wikipedia.org', 'alibaba.com',
                 'amazon.com', 'made-in-china.com', 'google.com', 'instagram.com', 'europages.com',
                 'automation-list.com', 'kompass.com', 'thomasnet.com', 'globalspec.com')


def canonical_site(url, *, discovery=False):
    try:
        parts = urlsplit(url)
        host = (parts.hostname or '').lower().rstrip('.').encode('idna').decode('ascii')
        if parts.scheme not in ('https', 'http') or not host or parts.username or parts.password:
            raise ValueError()
        if parts.port not in (None, 80, 443) or any(c in host for c in ('%', '\\')):
            raise ValueError()
        from modules.marketing.discovery import DIRECTORY_HOSTS
        directory = any(host == domain or host.endswith('.'+domain) for domain in DIRECTORY_HOSTS)
        blocked_host = any(host == blocked or host.endswith('.'+blocked) for blocked in BLOCKED_HOSTS)
        if (directory and not discovery) or (blocked_host and not (discovery and directory)):
            raise ValueError()
        try:
            address = ipaddress.ip_address(host)
            if not address.is_global:
                raise ValueError()
        except ValueError:
            if ':' in host or host.replace('.', '').isdigit():
                raise ValueError()
        domain = host[4:] if host.startswith('www.') else host
        return domain, urlunsplit((parts.scheme, host, '/', '', ''))
    except (ValueError, UnicodeError):
        raise ProviderError('网页地址不受支持或不是候选企业官网。') from None


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.text, self.links = [], []
        self.content, self.primary, self.title, self.anchors = [], [], [], []
        self.stack = []
        self.anchor = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        parent = self.stack[-1] if self.stack else ('', False, False, False)
        hidden = (parent[1] or tag in ('script', 'style', 'noscript', 'svg', 'template')
                  or 'hidden' in attrs or attrs.get('aria-hidden') == 'true'
                  or bool(re.search(r'display\s*:\s*none|visibility\s*:\s*hidden', attrs.get('style') or '', re.I)))
        chrome = parent[2] or tag in ('nav', 'header', 'footer', 'head') or attrs.get('role') in ('navigation', 'banner', 'contentinfo')
        primary = parent[3] or tag in ('main', 'article') or attrs.get('role') == 'main'
        is_void = tag in ('area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr')
        if not is_void:
            self.stack.append((tag, hidden, chrome, primary))
        self.hidden = int(parent[1] if is_void else hidden)
        if tag == 'a' and not hidden:
            # A bare <a href> parses as None; keep links text-only so every
            # later href.lower()/urljoin never sees a non-string.
            href = attrs.get('href') or ''
            self.links.append(href)
            self.anchor = {'href': href, 'text': ''}
            self.anchors.append(self.anchor)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == 'a':
            self.anchor = None
        for i in range(len(self.stack)-1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        self.hidden = int(self.stack[-1][1]) if self.stack else 0

    def handle_data(self, data):
        if not self.hidden and data.strip():
            value = re.sub(r'\s+', ' ', data).strip()
            self.text.append(value)
            frame = self.stack[-1] if self.stack else ('', False, False, False)
            if frame[0] == 'title':
                self.title.append(value)
            if not frame[2]:
                self.content.append(value)
                if frame[3]:
                    self.primary.append(value)
            if self.anchor is not None:
                self.anchor['text'] = (self.anchor['text']+' '+value).strip()[:300]

    def body_text(self):
        primary = ' '.join(self.primary)
        values = self.primary if len(primary) >= 200 else self.content
        if len(' '.join(values)) < 80:
            values = self.text
        # Deduplicate complete long text fragments, never remove repeated short
        # words that may be needed to preserve a sentence's meaning.
        seen, unique = set(), []
        for value in [*self.title, *values]:
            if len(value) < 40 or value not in seen:
                unique.append(value); seen.add(value)
        return ' '.join(unique)[:30000]


def decode_web_body(body, content_type, encoding, max_bytes):
    """Decode common HTTP compression with an enforced decompressed size cap."""
    encoding = encoding.lower().strip()
    if encoding in ('gzip', 'deflate'):
        try:
            decoder = zlib.decompressobj(16+zlib.MAX_WBITS if encoding == 'gzip' else zlib.MAX_WBITS)
            try:
                unpacked = decoder.decompress(body, max_bytes+1)
            except zlib.error:
                if encoding != 'deflate':
                    raise
                decoder = zlib.decompressobj(-zlib.MAX_WBITS)
                unpacked = decoder.decompress(body, max_bytes+1)
            if len(unpacked) > max_bytes or decoder.unconsumed_tail:
                raise ProviderError('网页解压内容超过读取上限。')
            if not decoder.eof or decoder.unused_data:
                raise ProviderError('网页压缩内容不完整或格式无效。')
            body = unpacked
        except zlib.error:
            raise ProviderError('网页压缩内容无法解析。') from None
    elif encoding not in ('', 'identity'):
        raise ProviderError('网页返回了暂不支持的压缩格式。')
    charset = re.search(r'charset\s*=\s*[\"\x27]?([\w-]+)', content_type, re.I)
    if not charset:
        charset = re.search(r'charset\s*=\s*[\"\x27]?([\w-]+)', body[:4096].decode('ascii', errors='ignore'), re.I)
    try:
        return body.decode(charset.group(1) if charset else 'utf-8', errors='replace')
    except LookupError:
        return body.decode('utf-8', errors='replace')


# http.client encodes the request line as ASCII: raw non-ASCII URL paths or
# query strings must be percent-encoded first (UnicodeEncodeError otherwise).
PATH_SAFE = "/!$&'()*+,;=:-._~%:@"
QUERY_SAFE = "/!$&'()*+,;=:-._~%:@?=&"


def request_target(url):
    """Build an ASCII-safe request target; already-encoded %XX passes through."""
    parts = urlsplit(url)
    return urlunsplit(('', '', quote(parts.path or '/', safe=PATH_SAFE),
                       quote(parts.query, safe=QUERY_SAFE), ''))


class WebsiteReader:
    """Bounded public website requests; pin DNS addresses and validate every redirect."""
    def __init__(self):
        self.robots = {}
        self.last_request = {}

    def _get(self, url, max_bytes=1_000_000, *, discovery=False):
        for _ in range(4):
            domain, _ = canonical_site(url, discovery=discovery)
            parts = urlsplit(url)
            # IDN hosts must reach the socket and Host header as ASCII/punycode.
            host = (parts.hostname or '').lower().rstrip('.')
            try:
                host = host.encode('idna').decode('ascii')
            except UnicodeError:
                raise ProviderError('网页地址不受支持或不是候选企业官网。') from None
            port = 443 if parts.scheme == 'https' else 80
            addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
                raise ProviderError('已跳过非公网网页地址。')
            connection = http.client.HTTPConnection(host, port, timeout=12)
            try:
                sock = socket.create_connection((addresses[0][4][0], port), timeout=12)
                if parts.scheme == 'https':
                    sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
                connection.sock = sock
                path = request_target(url)
                connection.request('GET', path, headers={'User-Agent': USER_AGENT, 'Accept': 'text/html,text/plain', 'Accept-Encoding': 'gzip, deflate'})
                response = connection.getresponse()
                if response.status in (301, 302, 303, 307, 308):
                    target = urljoin(url, response.getheader('Location', ''))
                    if canonical_site(target, discovery=discovery)[0] != domain:
                        raise ProviderError('网页跳转到了其他域名，请人工核实官网。')
                    url = target
                    continue
                if response.status >= 400:
                    raise ProviderError(f'网页暂不可读取（HTTP {response.status}）。')
                content_type = response.getheader('Content-Type', '').lower()
                if not any(kind in content_type for kind in ('text/html', 'text/plain', 'application/xhtml')):
                    raise ProviderError('网页格式暂不支持，已跳过文件下载。')
                body = response.read(max_bytes+1)
                if len(body) > max_bytes:
                    raise ProviderError('网页内容超过读取上限。')
                text = decode_web_body(body, content_type, response.getheader('Content-Encoding', 'identity'), max_bytes)
                return url, text
            finally:
                connection.close()
        raise ProviderError('网页跳转次数过多。')

    def read(self, url, cancel=None, *, discovery=False):
        domain, origin = canonical_site(url, discovery=discovery)
        if domain not in self.robots:
            try:
                _, text = self._get(urljoin(origin, 'robots.txt'), max_bytes=100_000, discovery=discovery)
                policy = RobotFileParser()
                policy.parse(text.splitlines())
                self.robots[domain] = policy
            except (ProviderError, OSError, http.client.HTTPException) as error:
                if any(status in str(error) for status in ('HTTP 401', 'HTTP 403')):
                    policy = RobotFileParser()
                    policy.parse(['User-agent: *', 'Disallow: /'])
                    self.robots[domain] = policy
                else:
                    self.robots[domain] = None
        policy = self.robots[domain]
        if policy and not policy.can_fetch(USER_AGENT, url):
            raise ProviderError('网站 robots 规则不允许读取该页面。')
        delay = max(1, (policy.crawl_delay(USER_AGENT) or 0) if policy else 0)
        rate = policy.request_rate(USER_AGENT) if policy else None
        if rate and rate.requests:
            delay = max(delay, rate.seconds/rate.requests)
        if delay > 15:
            raise ProviderError('网站要求较长抓取间隔，已跳过自动读取，请人工核实。')
        wait = max(0, delay-(time.monotonic()-self.last_request.get(domain, 0)))
        if wait:
            if cancel:
                cancel.wait(wait)
            else:
                time.sleep(wait)
        if cancel and cancel.is_set():
            raise ProviderError('任务已停止。')
        try:
            final, html = self._get(url, discovery=discovery)
        except (OSError, http.client.HTTPException):
            raise ProviderError('网页连接失败或读取超时。') from None
        finally:
            self.last_request[domain] = time.monotonic()
        parser = PageParser()
        parser.feed(html)
        text = parser.body_text()
        visible_text = ' '.join(parser.text)
        challenge_text = visible_text.casefold()[:12000]
        challenge_markers = (
            'verify you are human', 'checking your browser', 'just a moment',
            'enable javascript and cookies to continue', 'security verification',
            'captcha', '人机验证', '安全验证', '访问验证',
        )
        access_challenge = any(marker in challenge_text for marker in challenge_markers)
        anchor_labels = {a['href']: a['text'] for a in parser.anchors}
        links, external, details = [], [], []
        for href in parser.links:
            target = urljoin(final, href)
            try:
                candidate_domain, _ = canonical_site(target)
                if discovery and candidate_domain != domain and target not in external:
                    parts = urlsplit(target)
                    if not parts.query and not re.search(r'\.(?:pdf|png|jpg|svg|css|js|zip)$', parts.path, re.I):
                        external.append(target.split('#', 1)[0])
                if candidate_domain == domain and not urlsplit(target).query:
                    target = target.split('#', 1)[0]
                    label = anchor_labels.get(href, '')
                    if len(details) < 100 and not any(item['url'] == target for item in details):
                        details.append({'url': target, 'text': label})
                    if re.search(r'about|contact|product|solution|company|unternehmen|kontakt|impressum', target, re.I):
                        if target not in links:
                            links.append(target)
            except ProviderError:
                pass
        emails = sorted(set(re.findall(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', visible_text)))[:10]
        for href in parser.links:
            if href.lower().startswith('mailto:'):
                address = unquote(href[7:].split('?', 1)[0])
                if re.fullmatch(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', address) and address not in emails:
                    emails.append(address)
        phones = [unquote(href[4:].split('?', 1)[0]) for href in parser.links if href.lower().startswith('tel:')]
        return {'url': final, 'text': text, 'links': links[:20], 'emails': emails[:10], 'phones': phones[:10],
                'external_links': external[:30], 'link_details': details, 'method': 'static_html',
                'identity_text': text[:12000]+' '+visible_text[:4000]+' '+visible_text[-4000:],
                'quality': 'challenge' if access_challenge else ('sparse' if len(text) < 120 else 'readable')}

    def read_source(self, url, cancel=None):
        return self.read(url, cancel, discovery=True)
