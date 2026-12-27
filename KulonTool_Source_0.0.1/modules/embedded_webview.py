"""Pinned local assets and native WebView lifecycle shared by workbench modules."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
import mimetypes
import threading
from urllib.parse import urlsplit

CONTENT_SECURITY_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                           "img-src 'self' data:; connect-src 'none'; object-src 'none'; "
                           "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class LocalAssetHandler(BaseHTTPRequestHandler):
    asset_suffixes = frozenset({'.html', '.js', '.css', '.svg'})
    content_security_policy = CONTENT_SECURITY_POLICY
    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
            self.send_error(403); return
        route = urlsplit(self.path).path
        if not route.startswith(self.prefix):
            self.send_error(404); return
        name = route[len(self.prefix):] or 'index.html'
        asset = (self.root / name).resolve()
        if not asset.is_relative_to(self.root.resolve()) or not asset.is_file() or asset.suffix not in self.asset_suffixes:
            self.send_error(404); return
        try:
            content = asset.read_bytes()
        except OSError:
            self.send_error(503); return
        self.send_response(200)
        self.send_header('Content-Type', (mimetypes.guess_type(asset.name)[0] or 'application/octet-stream') + '; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', self.content_security_policy)
        self.end_headers()
        self.wfile.write(content)


class EmbeddedDesktop:
    def __init__(self, parent, client, page):
        if page not in self.pages:
            raise ValueError('工作台页面未注册')
        from tkwry import WebSession, WebView
        if version('tkwry') != '0.1.9':
            raise RuntimeError('内嵌组件版本未经核验')
        if not (self.handler.root / 'index.html').is_file():
            raise OSError('内嵌模块静态资源缺失')
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), self.handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.session = self.view = None
        self.bridge = self.bridge_type(client, page)
        self.parent = parent
        try:
            origin = f'http://127.0.0.1:{self.server.server_port}'
            entry = origin + self.handler.prefix + '?page=' + page
            self.session = WebSession(ephemeral=True)
            self.view = WebView(parent, url=entry, session=self.session,
                                bridge_origins=[origin + self.handler.prefix], bridge_allow=lambda url: url == entry,
                                navigation_policy=lambda event: event.url in (entry, 'about:blank'),
                                open_external=False, clipboard=False, hotkeys_zoom=True)
            self.view.expose(self.bridge.invoke, name=self.rpc_name, run_in='worker', timeout=45)
            self.expose_actions()
            self.view.when_failed(self.on_failure)
        except Exception:
            self.close()
            raise

    def expose_actions(self):
        pass

    def on_failure(self, _error):
        self.bridge.close()

    def close(self):
        self.bridge.close()
        if self.view is not None:
            self.view.destroy(); self.view = None
        if self.session is not None:
            self.session.close(); self.session = None
        if self.server is not None:
            self.server.shutdown(); self.thread.join(timeout=2); self.server.server_close(); self.server = None
