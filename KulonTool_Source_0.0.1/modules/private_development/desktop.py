"""Isolated, local-only web assets and pinned Tk webview lifecycle."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path
import threading
from urllib.parse import urlsplit

from .native_bridge import NativePrivateBridge

ROOT = Path(__file__).with_name('web')
ASSETS = ('index.html', 'app.js', 'api.js', 'app.css', 'view.js', 'customer-card.js', 'customer-card.css', 'template-picker.js',
          'vendor/vue.runtime.global.prod.js', 'vendor/element-plus.min.js',
          'vendor/element-plus.zh-cn.js', 'vendor/element-plus.css')


class AssetHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
            self.send_error(403); return
        route = urlsplit(self.path).path
        name = route.removeprefix('/private/web/')
        if route == '/private/web/':
            name = 'index.html'
        if not route.startswith('/private/web/') or name not in ASSETS:
            self.send_error(404); return
        try:
            asset_root = ROOT.parents[1] / 'marketing' / 'web' if name in ('customer-card.js', 'customer-card.css', 'template-picker.js') else ROOT
            content = (asset_root / name).read_bytes()
        except OSError:
            self.send_error(503); return
        self.send_response(200)
        mime = {'.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html'}
        self.send_header('Content-Type', mime[Path(name).suffix] + '; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; connect-src 'none'; object-src 'none'; base-uri 'none'; "
                         "form-action 'none'; frame-ancestors 'self'")
        self.end_headers()
        self.wfile.write(content)


def create_asset_server():
    server = ThreadingHTTPServer(('127.0.0.1', 0), AssetHandler)
    server.daemon_threads = True
    return server


class PrivateDesktopModule:
    def __init__(self, parent, client, user, **kwargs):
        from tkwry import WebSession, WebView
        if version('tkwry') != '0.1.9':
            raise RuntimeError('内嵌组件版本未经核验')
        self.closed = False
        self.view = self.session = self.server = self.thread = None
        self.bridge = NativePrivateBridge(client, user, **kwargs)
        try:
            self.server = create_asset_server()
            self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .05}, daemon=True)
            self.thread.start()
            origin = f'http://127.0.0.1:{self.server.server_port}'
            self.entry = origin + '/private/web/'
            self.session = WebSession(ephemeral=True)
            self.view = WebView(parent, url=self.entry, session=self.session,
                                bridge_origins=[origin + '/private/web/'], bridge_allow=lambda url: url == self.entry,
                                navigation_policy=lambda event: event.url in (self.entry, 'about:blank'),
                                open_external=False, clipboard=True, hotkeys_zoom=True)
            self.view.expose(self.bridge.invoke, name='private_rpc', run_in='worker', timeout=90)
            self.view.when_failed(lambda _error: self.bridge.close())
        except Exception:
            self.close()
            raise

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.bridge.close()
        try:
            if self.view is not None:
                self.view.destroy()
        finally:
            if self.session is not None:
                self.session.close()
            if self.server is not None:
                if self.thread is not None and self.thread.is_alive():
                    self.server.shutdown()
                    self.thread.join(timeout=2)
                self.server.server_close()
