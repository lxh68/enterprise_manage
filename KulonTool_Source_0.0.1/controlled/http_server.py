"""Loopback-only test transport. No production listener or TLS downgrade."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from controlled.authority import ServiceError
from controlled.policy import MAX_BODY


def decode(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate JSON key')
            result[key] = value
        return result
    def constant(value):
        raise ValueError('Nonfinite JSON')
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)


def make_server(authority, port=8765):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Do not log payloads, session tokens or credentials.

        def do_GET(self):
            self.connection.settimeout(5)
            if self.path == '/api/work-analytics' or self.path.startswith('/api/work-analytics/') or self.path.startswith('/api/work-analytics?'):
                status, payload = authority._analytics().handle_http_get(self.path, self.headers)
            elif self.path == '/api/bulletins' or self.path.startswith('/api/bulletins/') or self.path.startswith('/api/bulletins?'):
                status, payload = authority._bulletin().handle_http_get(self.path, self.headers)
            else:
                status, payload = 404, {'ok': False, 'code': 'invalid', 'message': '不支持的请求'}
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            self.connection.settimeout(5)
            status = 200
            try:
                if self.path != '/v1/call' or self.headers.get_content_type() != 'application/json':
                    raise ServiceError('invalid', '不支持的请求')
                if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length', [])) != 1:
                    raise ServiceError('invalid', '请求长度无效')
                length = int(self.headers['Content-Length'])
                if not 0 < length <= MAX_BODY:
                    raise ServiceError('invalid', '请求大小超出限制')
                request = decode(self.rfile.read(length))
                if not isinstance(request, dict) or set(request) != {'operation', 'body'} or not isinstance(request['operation'], str):
                    raise ServiceError('invalid', '请求结构无效')
                header = self.headers.get('Authorization', '')
                token = header[7:] if header.startswith('Bearer ') else ''
                result = authority.handle(request['operation'], request['body'], token)
                payload = {'ok': True, 'result': result}
            except ServiceError as exc:
                status = 409 if exc.code == 'conflict' else 401 if exc.code == 'unauthorized' else 403 if exc.code == 'forbidden' else 400
                payload = {'ok': False, 'code': exc.code, 'message': str(exc)}
            except Exception:
                status = 400
                payload = {'ok': False, 'code': 'invalid', 'message': '操作失败或参数无效；请检查服务状态'}
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(raw)
    # Binding to all network interfaces is deliberately unavailable in this test edition.
    return HTTPServer(('127.0.0.1', port), Handler)
