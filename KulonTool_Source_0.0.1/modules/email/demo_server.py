"""Loopback-only synthetic developer harness, deliberately not a production gateway."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
from urllib.parse import parse_qs, urlsplit

from modules.email.application import PrepareEmail
from modules.email.domain import EmailError, EmailRequest, MAX_REQUEST_BYTES, require
from modules.email.web_assets import static_files

ROOT = Path(__file__).resolve().parent
VERSION = 'synthetic-v1'
RECORDS = tuple({'brand': 'MEANWELL', 'model': model, 'category': '合成验证目录', 'family': '示例',
                 'price': None, 'currency': 'USD', 'availability': 'Quote on request',
                 'imageUrl': '', 'imageSource': '', 'quoteDate': ''}
                for model in ('RSP-500-48', 'RSP-1000-48', 'NDR-240-48', 'SDR-480-48', 'ERP-350-24'))


class DemoAccess:
    def require_access(self, salesperson_id, *, export):
        require(salesperson_id == 'demo-only', 'no demo signature mapping', 'FORBIDDEN')
        return 'Brown'  # Render a preserved public signature sample; not a real logged-in employee.


class DemoCatalog:
    def require_version(self, version):
        require(version == VERSION, 'stale synthetic catalog', 'CATALOG_CONFLICT')

    def get_product(self, identity, *, version):
        self.require_version(version)
        for record in RECORDS:
            if (record['brand'], record['model']) == (identity.brand, identity.model):
                return dict(record)
        raise EmailError('CATALOG_CONFLICT', 'product absent from synthetic catalog')


class DemoHandler(BaseHTTPRequestHandler):
    server_version = 'KulonEmailSynthetic'

    def log_message(self, *_args):
        pass  # Do not log request bodies, input content or identities.

    def send_body(self, status, body, content_type):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src data:; frame-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def json(self, status, value):
        self.send_body(status, json.dumps(value, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8')

    def check_host(self):
        expected = f'127.0.0.1:{self.server.server_port}'
        require(self.headers.get('Host') == expected, 'unexpected local host', 'FORBIDDEN')
        origin = self.headers.get('Origin')
        require(origin in (None, f'http://{expected}'), 'cross-origin request refused', 'FORBIDDEN')

    def do_GET(self):
        try:
            self.check_host()
            url = urlsplit(self.path)
            if url.path == '/api/email/v1/bootstrap':
                return self.json(200, {'contract_version': 'email-v1', 'catalog_version': VERSION,
                    'selected_signature_id': 'demo-only', 'signatures': [{'id': 'demo-only', 'label': '测试身份（保留签名样式，仅验证）'}],
                    'categories': ['合成验证目录'], 'notice': '开发样例 · 合成数据 · 图片为占位图 · 未连接生产 · 不发送邮件'})
            if url.path == '/api/catalog/v1/products':
                query = parse_qs(url.query)
                term = query.get('q', [''])[0].strip().upper()
                category = query.get('category', [''])[0]
                rows = [dict(p) for p in RECORDS if term in p['model'] and (not category or p['category'] == category)]
                if query.get('imageOnly', ['false'])[0] != 'false':
                    rows = [p for p in rows if p['imageUrl']]
                try:
                    offset = max(0, int(query.get('offset', ['0'])[0]))
                    limit = min(200, max(1, int(query.get('limit', ['80'])[0])))
                except ValueError:
                    raise EmailError('VALIDATION', 'invalid pagination') from None
                return self.json(200, {'products': rows[offset:offset + limit], 'total': len(rows),
                                      'hasMore': offset + limit < len(rows), 'catalog_version': VERSION})
            path = static_files().get(url.path)
            if not path:
                return self.json(404, {'code': 'NOT_FOUND', 'message': 'not available'})
            types = {'.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript'}
            self.send_body(200, path.read_bytes(), types.get(path.suffix, 'text/html') + '; charset=utf-8')
        except EmailError as error:
            self.json(403 if error.code == 'FORBIDDEN' else 400, {'code': error.code, 'message': str(error)})

    def do_POST(self):
        try:
            self.check_host()
            require(self.headers.get('X-Kulon-Demo') == '1', 'demo request header required', 'FORBIDDEN')
            require(self.headers.get('Content-Type', '').split(';')[0] == 'application/json', 'JSON required')
            route = urlsplit(self.path).path
            require(route in ('/api/email/v1/prepare', '/api/email/v1/exports'), 'route unavailable')
            try:
                length = int(self.headers.get('Content-Length', '-1'))
            except ValueError:
                raise EmailError('VALIDATION', 'invalid content length') from None
            require(0 <= length <= MAX_REQUEST_BYTES, 'request exceeds byte limit')
            self.connection.settimeout(5)
            request = EmailRequest.from_bytes(self.rfile.read(length))
            prepared = PrepareEmail(DemoAccess(), DemoCatalog()).execute(request)
            if route.endswith('/prepare'):
                require(request.format in ('preview', 'html'), 'prepare format required')
                return self.json(200, prepared)
            require(request.format in ('png', 'eml'), 'export format required')
            worker = subprocess.run([str(self.server.node), str(ROOT / 'demo_worker.mjs')],
                input=json.dumps({'data': prepared, 'format': request.format}).encode('utf-8'),
                capture_output=True, timeout=30, check=True,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            result = json.loads(worker.stdout)
            if request.format == 'png':
                return self.json(200, result)
            self.send_body(200, result['body'].encode('utf-8'), 'message/rfc822')
        except EmailError as error:
            self.json(403 if error.code == 'FORBIDDEN' else 400, {'code': error.code, 'message': str(error)})
        except (subprocess.SubprocessError, OSError, ValueError):
            self.json(422, {'code': 'EXPORT_FAILED', 'message': 'synthetic request/export failed'})


def create_server(node, port=0):
    node = Path(node).resolve()
    require(node.is_file(), 'existing Node executable required')
    server = ThreadingHTTPServer(('127.0.0.1', port), DemoHandler)
    server.daemon_threads = True
    server.node = node
    return server


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', required=True, type=Path)
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    with create_server(args.node, args.port) as server:
        print(f'SYNTHETIC ONLY http://127.0.0.1:{server.server_port}/email/web/', flush=True)
        server.serve_forever()
