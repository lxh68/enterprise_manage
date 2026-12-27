"""Download only the two public connection files from the pinned company origin."""
import hashlib
import json
import ssl
from urllib.request import build_opener, ProxyHandler, HTTPSHandler, HTTPRedirectHandler, Request

from controlled.update_trust import ORIGIN, CA_PEM


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _download(name, opener):
    url = ORIGIN + '/client-setup/' + name
    with opener.open(Request(url, headers={'Accept-Encoding': 'identity'}), timeout=15) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError('Unexpected bootstrap response')
        raw = response.read(16385)
        if not raw or len(raw) > 16384:
            raise ValueError('Invalid bootstrap response size')
        return raw


def download_connection():
    try:
        context = ssl.create_default_context(cadata=CA_PEM.decode('ascii'))
        opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context), NoRedirect())
        config = _download('client-service.json', opener)
        ca = _download('kulon-pilot-ca.pem', opener)
        def pairs(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError('Duplicate bootstrap field')
                result[key] = value
            return result
        settings = json.loads(config, object_pairs_hook=pairs)
        if settings != {'service_url': ORIGIN, 'ca_bundle': 'kulon-pilot-ca.pem'}:
            raise ValueError('Unexpected connection settings')
        if hashlib.sha256(ca).digest() != hashlib.sha256(CA_PEM).digest():
            raise ValueError('Unexpected trust anchor')
        return {'client-service.json': config, 'kulon-pilot-ca.pem': ca}
    except Exception:
        raise OSError('连接配置下载或校验失败。请确认已连接公司内网且服务器证书有效，然后重试；未完成安装。') from None
