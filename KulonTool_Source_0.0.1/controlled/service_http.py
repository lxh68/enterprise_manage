"""Bounded loopback transport for the headless pilot; TLS deployment is separate."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import logging
import math
import socket
import threading
import time

from controlled.authority import ServiceError
from controlled.http_server import decode
from controlled.policy import MAX_BODY
from modules.logistics.domain import LOGISTICS_READ_ACTIONS

LOG = logging.getLogger(__name__)

# Requests that use their own authority/job locks and do not write shared business
# documents can run while a business save holds the global writer gate. Some
# entries update isolated job or reminder state under their module's lock.
CONCURRENT_READ_OPERATIONS = frozenset((
    'login', 'logout', 'session.refresh', 'catalog.menu', 'catalog.read',
    'auth.load_users', 'departments.read',
    'bug.notifications', 'bug.list', 'bug.get',
    'email.bootstrap', 'email.products',
    'products.list', 'products.asset',
    'private_development.customers', 'private_development.detail', 'private_development.catalog',
    'private_development.job', 'private_development.research',
    'private_development.analyze', 'private_development.confirm',
    'private_development.draft', 'private_development.sync', 'private_development.stop',
    'private_development.prompt_template',
    'bulletin.records', 'bulletin.list_records',
    'logistics.info',
    'procurement.health', 'procurement.info', 'procurement.list', 'procurement.suppliers.list',
    'procurement.demands.sales_orders', 'procurement.demands.sales_order', 'procurement.demands.sales_order_pi',
    'procurement.workflow.read', 'procurement.workflow.attachment_preview',
    'procurement.demands.quotes',
    'marketing.job', 'marketing.auto_status', 'marketing.snapshot', 'marketing.plan',
    'marketing.resumable', 'marketing.prompt_template',
    'marketing.reminder_check', 'marketing.reminder_ack',
)) | frozenset('logistics.' + action for action in LOGISTICS_READ_ACTIONS)

# Operations holding the writer gate longer than this are logged for diagnosis.
SLOW_OPERATION_SECONDS = 3


class RequestReader:
    """Read with a total deadline and short, interruptible socket polls.

    Avoid retrying timed-out socket.makefile streams (their buffers become
    unusable), and do not rely on shutdown waking Windows select immediately.
    """
    def __init__(self, connection, server):
        self.connection = connection
        self.server = server
        self.deadline = time.monotonic() + server.receive_timeout
        self.buffer = bytearray()
        self.remaining = 32768

    def receive(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0 or self.server.stopping.is_set():
            raise TimeoutError('Receive cancelled or expired')
        self.connection.settimeout(min(0.1, remaining))
        try:
            raw = self.connection.recv(65536)
        except TimeoutError:
            return None
        self.buffer.extend(raw)
        return raw

    def readline(self, size=-1):
        limit = min(size, self.remaining + 1) if size >= 0 else self.remaining + 1
        while True:
            end = self.buffer.find(b'\n', 0, limit)
            if end >= 0 or len(self.buffer) >= limit:
                count = end + 1 if end >= 0 else limit
                break
            if self.receive() == b'':
                count = len(self.buffer)
                break
        raw = bytes(self.buffer[:count])
        del self.buffer[:count]
        self.remaining -= len(raw)
        if self.remaining < 0:
            raise ValueError('Request headers too large')
        return raw

    def read(self, size):
        while len(self.buffer) < size:
            if self.receive() == b'':
                break
        raw = bytes(self.buffer[:size])
        del self.buffer[:size]
        if time.monotonic() > self.deadline:
            raise TimeoutError('Receive expired')
        return raw

    def close(self):
        self.buffer.clear()


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'  # One request per connection; no pipelining.
    server_version = 'KulonService'
    sys_version = ''

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.rfile.close()
        self.rfile = RequestReader(self.connection, self.server)

    def handle(self):
        try:
            super().handle()
        except (OSError, ValueError):
            pass  # Malformed/expired connections never reach the authority.

    def reply(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
        if len(raw) > MAX_BODY:
            raise ValueError('Response too large')
        self.connection.settimeout(self.server.receive_timeout)
        self.close_connection = True
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Connection', 'close')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)

    def send_error(self, code, message=None, explain=None):
        self.reply(code, {'ok': False, 'code': 'invalid', 'message': '不支持的请求'})

    def do_GET(self):
        if self.path == '/api/work-analytics' or self.path.startswith('/api/work-analytics/') or self.path.startswith('/api/work-analytics?'):
            self.server.received(self.connection)
            if not self.server.writer_waiters.acquire(blocking=False):
                self.reply(503, {'ok': False, 'code': 'busy', 'message': '服务忙，请稍后重试'})
                return
            try:
                if not self.server.operation_gate.acquire(timeout=self.server.operation_wait):
                    self.reply(503, {'ok': False, 'code': 'busy', 'message': '服务忙，请稍后重试'})
                    return
                try:
                    if self.server.stopping.is_set():
                        self.reply(503, {'ok': False, 'code': 'busy', 'message': '服务正在停止'})
                        return
                    started = time.monotonic()
                    try:
                        status, payload = self.server.authority._analytics().handle_http_get(self.path, self.headers)
                    finally:
                        elapsed = time.monotonic()-started
                        if elapsed > SLOW_OPERATION_SECONDS:
                            LOG.warning('Slow operation %.1fs: work-analytics', elapsed)
                finally:
                    self.server.operation_gate.release()
            finally:
                self.server.writer_waiters.release()
            self.reply(status, payload)
            return
        if self.path == '/api/bulletins' or self.path.startswith('/api/bulletins/') or self.path.startswith('/api/bulletins?'):
            self.server.received(self.connection)
            if self.server.stopping.is_set():
                self.reply(503, {'ok': False, 'code': 'busy', 'message': '服务正在停止'})
                return
            status, payload = self.server.authority._bulletin().handle_http_get(self.path, self.headers)
            self.reply(status, payload)
            return
        if self.path not in ('/support', '/support/'):
            self.reply(405 if self.path == '/v1/call' else 404,
                       {'ok':False,'code':'invalid','message':'不支持的请求'})
            return
        import secrets
        from controlled.bug_admin_page import HTML
        nonce = secrets.token_urlsafe(24)
        raw = HTML.replace('__NONCE__', nonce).encode('utf-8')
        self.connection.settimeout(self.server.receive_timeout)
        self.close_connection = True
        self.send_response(200)
        for name, value in {
            'Content-Type':'text/html; charset=utf-8','Content-Length':str(len(raw)),
            'Cache-Control':'no-store','Connection':'close','X-Content-Type-Options':'nosniff',
            'X-Frame-Options':'DENY','Referrer-Policy':'no-referrer',
            'Content-Security-Policy':"default-src 'none'; script-src 'nonce-"+nonce+"'; style-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        }.items(): self.send_header(name,value)
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        operation_name = '?'
        try:
            headers = self.headers
            if (self.path != '/v1/call' or headers.get_content_type() != 'application/json'
                    or len(headers.get_all('Content-Type', [])) != 1
                    or headers.get('Transfer-Encoding') is not None or headers.get('Expect') is not None
                    or len(headers.get_all('Content-Length', [])) != 1
                    or len(headers.get_all('Authorization', [])) > 1):
                raise ServiceError('invalid', '请求结构无效')
            size = headers['Content-Length']
            if not size.isascii() or not size.isdigit() or not 0 < int(size) <= MAX_BODY:
                raise ServiceError('invalid', '请求大小无效')
            raw = self.rfile.read(int(size))
            if len(raw) != int(size):
                raise ServiceError('invalid', '请求未完整接收')
            request = decode(raw)
            if (not isinstance(request, dict) or set(request) != {'operation', 'body'}
                    or not isinstance(request['operation'], str) or not isinstance(request['body'], dict)):
                raise ServiceError('invalid', '请求结构无效')
            operation_name = request['operation']
            self.server.received(self.connection)
            token = headers.get('Authorization', '')
            token = token[7:] if token.startswith('Bearer ') else ''
            # Independent operations may run while a business save executes.
            # They take the authority lock for short permission snapshots; long
            # Fumamx fetches and isolated job work must not starve navigation.
            started = time.monotonic()
            try:
                if request['operation'] in CONCURRENT_READ_OPERATIONS:
                    if self.server.stopping.is_set():
                        raise ServiceError('busy', '服务正在停止')
                    result = self.server.authority.handle(request['operation'], request['body'], token)
                else:
                    # Authority remains the single writer. Waiting requests have a bound;
                    # an operation already executing is never killed midway through save.
                    if not self.server.writer_waiters.acquire(blocking=False):
                        raise ServiceError('busy', '服务忙，请稍后重试')
                    try:
                        if not self.server.operation_gate.acquire(timeout=self.server.operation_wait):
                            raise ServiceError('busy', '服务忙，请稍后重试')
                        try:
                            if self.server.stopping.is_set():
                                raise ServiceError('busy', '服务正在停止')
                            result = self.server.authority.handle(request['operation'], request['body'], token)
                        finally:
                            self.server.operation_gate.release()
                    finally:
                        self.server.writer_waiters.release()
            finally:
                elapsed = time.monotonic()-started
                if elapsed > SLOW_OPERATION_SECONDS:
                    # Operation name only: never log bodies, tokens or results.
                    LOG.warning('Slow operation %.1fs: %s', elapsed, request['operation'])
            status, payload = 200, {'ok': True, 'result': result}
        except ServiceError as exc:
            # Rejections used to leave no trace, so incidents could only be
            # reconstructed by elimination. Log operation + code only: never
            # request bodies, tokens, results or user-facing messages.
            LOG.warning('Rejected operation %s: %s', operation_name, exc.code)
            status = {'conflict': 409, 'unauthorized': 401, 'forbidden': 403, 'busy': 503,
                      'upstream': 502}.get(exc.code, 400)
            payload = {'ok': False, 'code': exc.code, 'message': str(exc)}
        except ValueError as exc:
            # Business validation failures carry curated, user-facing Chinese
            # messages; pass them through instead of hiding them behind a
            # generic '请求失败' that left the desktop with no real cause.
            message = str(exc).strip()[:300]
            status, payload = 400, {'ok': False, 'code': 'invalid',
                                    'message': message or '请求失败；请检查服务状态'}
        except Exception:
            # Unknown failures stay generic to the caller, but the server log
            # must keep the traceback or incidents cannot be diagnosed.
            LOG.exception('Unhandled error in operation: %s', operation_name)
            status, payload = 400, {'ok': False, 'code': 'invalid', 'message': '请求失败；请检查服务状态'}
        try:
            self.reply(status, payload)
        except (ValueError, TypeError):
            self.reply(500, {'ok': False, 'code': 'invalid', 'message': '响应失败；请核对操作结果'})


class ServiceHTTPServer(HTTPServer):
    request_queue_size = 16
    allow_reuse_address = True

    def __init__(self, authority, port, max_connections, receive_timeout, operation_wait):
        if type(max_connections) is not int or not 1 <= max_connections <= 32:
            raise ValueError('Invalid connection limit')
        for value in (receive_timeout, operation_wait):
            if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or not 0 < value <= 60:
                raise ValueError('Invalid transport timeout')
        self.authority = authority
        self.receive_timeout = receive_timeout
        self.operation_wait = operation_wait
        self.operation_gate = threading.Lock()
        # Waiting writers cannot consume every transport slot and starve reads.
        self.writer_waiters = threading.BoundedSemaphore(max(1, min(8, max_connections // 2)))
        self.stopping = threading.Event()
        self.slots = threading.BoundedSemaphore(max_connections)
        self._state = threading.Lock()
        self._workers = set()
        self._receiving = set()
        super().__init__(('127.0.0.1', port), Handler)

    def received(self, connection):
        with self._state:
            self._receiving.discard(connection)

    def process_request(self, request, address):
        if self.stopping.is_set() or not self.slots.acquire(blocking=False):
            try:
                request.settimeout(0.2)
                raw = b'{"ok":false,"code":"busy","message":"Service busy"}'
                request.sendall(b'HTTP/1.0 503 Service Unavailable\r\nContent-Type: application/json\r\n'
                                b'Connection: close\r\nCache-Control: no-store\r\nContent-Length: '
                                + str(len(raw)).encode() + b'\r\n\r\n' + raw)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        worker = threading.Thread(target=self.work, args=(request, address), daemon=False)
        try:
            with self._state:
                self._receiving.add(request)
                self._workers.add(worker)
                worker.start()
        except Exception:
            with self._state:
                self._receiving.discard(request)
                self._workers.discard(worker)
            self.slots.release()
            self.shutdown_request(request)
            raise

    def work(self, request, address):
        try:
            self.finish_request(request, address)
        except Exception:
            pass  # Never print payloads, credentials or arbitrary exception text.
        finally:
            self.shutdown_request(request)
            with self._state:
                self._receiving.discard(request)
                self._workers.discard(threading.current_thread())
            self.slots.release()

    def server_close(self):
        self.stopping.set()
        super().server_close()
        with self._state:
            for connection in self._receiving:
                try:
                    connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            workers = list(self._workers)
        for worker in workers:
            worker.join()  # Keep process lock until in-flight business saves finish.


def make_service_server(authority, port=8765, *, max_connections=16, receive_timeout=10, operation_wait=8):
    return ServiceHTTPServer(authority, port, max_connections, receive_timeout, operation_wait)
