"""Local-only pinned Tk webview for the standalone bulletin module."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path
import threading
from urllib.parse import urlsplit

from .bridge import BulletinBridge

ROOT = Path(__file__).with_name('web')
ASSETS = {'index.html', 'app.js', 'app.css', 'view.js', 'vendor/vue.runtime.global.prod.js'}
# img-src allows data: only: picked avatar files must be read with FileReader, never blob: URLs.
CONTENT_SECURITY_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                           "img-src 'self' data:; connect-src 'none'; object-src 'none'; base-uri 'none'; "
                           "form-action 'none'; frame-ancestors 'self'")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
            self.send_error(403); return
        route = urlsplit(self.path).path
        name = 'index.html' if route == '/bulletin/web/' else route.removeprefix('/bulletin/web/')
        if not route.startswith('/bulletin/web/') or name not in ASSETS:
            self.send_error(404); return
        try:
            content = (ROOT / name).read_bytes()
        except OSError:
            self.send_error(503); return
        self.send_response(200)
        self.send_header('Content-Type', {'.js':'text/javascript', '.css':'text/css', '.html':'text/html'}[Path(name).suffix]+'; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', CONTENT_SECURITY_POLICY)
        self.end_headers()
        self.wfile.write(content)


class BulletinDesktop:
    def __init__(self, parent, client, output_directory=''):
        from tkwry import WebSession, WebView
        if version('tkwry') != '0.1.9':
            raise RuntimeError('内嵌组件版本未经核验')
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.session = self.view = None
        self.bridge = BulletinBridge(client, parent, output_directory)
        try:
            origin = f'http://127.0.0.1:{self.server.server_port}'
            entry = origin + '/bulletin/web/'
            self.session = WebSession(ephemeral=True)
            self.view = WebView(parent, url=entry, session=self.session,
                bridge_origins=[entry], bridge_allow=lambda url: url == entry,
                navigation_policy=lambda event: event.url in (entry, 'about:blank'),
                open_external=False, clipboard=False, hotkeys_zoom=True)
            self.view.expose(self.bridge.invoke, name='bulletin_rpc', run_in='worker', timeout=310)
            self.view.when_failed(lambda _error: self.bridge.close())
        except Exception:
            self.close()
            raise

    def close(self):
        self.bridge.close()
        if self.view is not None:
            self.view.destroy(); self.view = None
        if self.session is not None:
            self.session.close(); self.session = None
        if self.server is not None:
            self.server.shutdown(); self.thread.join(timeout=2); self.server.server_close(); self.server = None
