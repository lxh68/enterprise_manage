"""LAN-only HTTPS dashboard. Reuse KULON authentication and the pinned upstream CA."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
from pathlib import Path
import re
import ssl
import sys
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from controlled.client_updates import ORIGIN, opener

ASSETS = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/dashboard.css': ('dashboard.css', 'text/css; charset=utf-8'),
    '/dashboard.js': ('dashboard.js', 'text/javascript; charset=utf-8'),
}
ANALYTICS_PATH = re.compile(
    r'/api/work-analytics/(?:summary|employees|trends|metrics|health'
    r'|employees/[A-Za-z0-9_.@%-]{1,180}/(?:summary|activities)'
    r'|modules/(?:quotation|pi|cipl|acquisition|private_dev|email)/records)'
)
ROOT = Path(__file__).resolve().parent
RESPONSE_LIMIT = 12 * 1024 * 1024


class Dashboard(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(12)
        super().setup()

    def log_message(self, *_args):
        pass

    def reply(self, status, content, content_type='application/json; charset=utf-8'):
        self.send_response(status)
        for name, value in {
            'Content-Type': content_type, 'Content-Length': str(len(content)),
            'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
            'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY',
            'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; "
                                       "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        }.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(content)

    def error(self, status, message):
        self.reply(status, json.dumps({'ok': False, 'message': message}, ensure_ascii=False).encode())

    def same_host(self):
        return self.headers.get_all('Host') == [self.server.dashboard_host]

    def do_GET(self):
        if not self.same_host():
            self.error(421, '请使用页面提供的内网地址。')
            return
        try:
            path = urlsplit(self.path)
        except ValueError:
            self.error(400, '请求地址无效。')
            return
        if path.path in ASSETS and not path.query and self.path == path.path:
            file, media = ASSETS[path.path]
            self.reply(200, (ROOT / file).read_bytes(), media)
        elif (len(self.path) <= 4096 and self.path.startswith('/api/work-analytics/')
              and not path.fragment and ANALYTICS_PATH.fullmatch(path.path)):
            self.proxy(self.path)
        else:
            self.error(404, '接口不存在。')

    def do_POST(self):
        if (not self.same_host() or self.headers.get_all('Origin') != ['https://' + self.server.dashboard_host]):
            self.error(403, '请求来源不符合页面地址。')
            return
        operation = {'/session/login': 'login', '/session/logout': 'logout'}.get(self.path)
        if not operation:
            self.error(404, '此页面只提供登录、退出和统计查询。')
            return
        sizes = self.headers.get_all('Content-Length', [])
        if (len(sizes) != 1 or not re.fullmatch(r'[0-9]{1,4}', sizes[0]) or not 0 < int(sizes[0]) <= 4096
                or self.headers.get('Transfer-Encoding') or self.headers.get_content_type() != 'application/json'):
            self.error(400, '请求格式无效。')
            return
        try:
            body = json.loads(self.rfile.read(int(sizes[0])))
            if not isinstance(body, dict) or set(body) != ({'username', 'password'} if operation == 'login' else set()):
                raise ValueError
            if any(not isinstance(value, str) or not value for value in body.values()):
                raise ValueError
        except (ValueError, TimeoutError):
            self.error(400, '请求格式无效。')
            return
        self.proxy('/v1/call', json.dumps({'operation': operation, 'body': body}).encode(), login=operation == 'login')

    def proxy(self, path, data=None, *, login=False):
        headers = {'Accept': 'application/json', 'Accept-Encoding': 'identity'}
        if data is not None:
            headers['Content-Type'] = 'application/json'
        auth = self.headers.get_all('Authorization', [])
        if not login and (len(auth) != 1 or not re.fullmatch(r'Bearer [A-Za-z0-9_.~+/=-]{1,512}', auth[0])):
            self.error(401, '请先登录 KULON TOOL。')
            return
        if not login:
            headers['Authorization'] = auth[0]
        try:
            try:
                response = opener().open(Request(ORIGIN + path, data=data, headers=headers), timeout=20)
            except HTTPError as error:
                response = error
            with response:
                status = response.code
                if response.headers.get_content_type() != 'application/json':
                    raise ValueError
                raw = response.read(RESPONSE_LIMIT + 1)
                if len(raw) > RESPONSE_LIMIT:
                    raise ValueError
                payload = json.loads(raw)
            if login and payload.get('ok'):
                result = payload['result']
                user = result['user']
                payload = {'ok': True, 'result': {
                    'token': result['token'],
                    'user': {key: user.get(key) for key in ('username', 'display_name', 'role', 'must_change_password')},
                }}
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
            if len(raw) > RESPONSE_LIMIT:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.error(502, 'KULON 统计服务暂时不可用，或返回了无法读取的响应。')
            return
        self.reply(status, raw)


class DashboardServer(ThreadingHTTPServer):
    def get_request(self):
        connection, address = super().get_request()
        # Defer the TLS handshake to the request thread so a slow peer cannot stall accepts.
        return self.tls.wrap_socket(connection, server_side=True, do_handshake_on_connect=False), address


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bind', required=True)
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--cert', required=True)
    parser.add_argument('--key', required=True)
    args = parser.parse_args()
    address = ipaddress.IPv4Address(args.bind)
    private_ranges = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '127.0.0.0/8')
    if not any(address in ipaddress.IPv4Network(network) for network in private_ranges):
        parser.error('请绑定本机的内网 IPv4 地址。')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(args.cert, args.key)
    with DashboardServer((str(address), args.port), Dashboard) as server:
        server.dashboard_host = f'{address}:{server.server_port}'
        server.tls = context
        print(f'https://{server.dashboard_host}/', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
