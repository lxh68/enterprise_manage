"""Tk email module using the pinned, validated native runtime."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path
import os
import sys
import threading
from urllib.parse import urlsplit
from uuid import uuid4

from .domain import EmailError, require
from .native_bridge import NativeEmailBridge
from .web_assets import static_files

PUBLIC_IMAGE_SOURCES = ('data: https://meanwell.business https://www.meanwell.com.cn https://meanwell.com.cn '
                        'https://www.meanwell.com https://pub-161d31c7e4b54d4883f5edb4302ecaf3.r2.dev')


def open_mailto_link(url):
    """Hand a strictly validated mailto: URL to the OS default mail client."""
    if sys.platform == 'win32':
        os.startfile(url)  # noqa: S606 - fixed allow-listed mailto link, never a path
    elif sys.platform == 'darwin':
        import subprocess
        subprocess.run(['open', url], check=False, timeout=15)
    else:
        import subprocess
        subprocess.run(['xdg-open', url], check=False, timeout=15)


def download_destination(url, suggested, origin, directory):
    if not url.startswith(f'blob:{origin}/'):
        return False
    name = Path(suggested).name
    suffix = Path(name).suffix.lower()
    if suffix not in ('.png', '.eml'):
        return False
    stem = ''.join('_' if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in Path(name).stem)[:110]
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    return str(directory / f'{uuid4().hex}-{stem}{suffix}')


class AssetHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        expected = f'127.0.0.1:{self.server.server_port}'
        if self.headers.get('Host') != expected:
            self.send_error(403)
            return
        asset = static_files().get(urlsplit(self.path).path)
        if asset is None:
            self.send_error(404)
            return
        try:
            content = asset.read_bytes()
        except OSError:
            self.send_error(503)
            return
        types = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css'}
        self.send_response(200)
        self.send_header('Content-Type', types.get(asset.suffix, 'text/html') + '; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         f"img-src {PUBLIC_IMAGE_SOURCES}; frame-src 'self' blob:; connect-src 'none'; "
                         "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
        self.end_headers()
        self.wfile.write(content)


def create_asset_server():
    server = ThreadingHTTPServer(('127.0.0.1', 0), AssetHandler)
    server.daemon_threads = True
    return server


class EmailDesktopModule:
    """Owns one view, session and static listener. Close from the Tk thread."""
    def __init__(self, parent, client, download_directory, *, renderer=None, theme='light', allow_experimental_runtime=False):
        try:
            from tkwry import WebSession, WebView
            require(version('tkwry') == '0.1.9', '未经核验的内嵌运行时版本', 'FEATURE_UNAVAILABLE')
        except ImportError:
            raise EmailError('FEATURE_UNAVAILABLE', '此环境未安装已核验的内嵌组件；未自动安装或外跳') from None
        self._closed = False
        self._parent = parent
        self._bind_id = None
        self._view = self._session = self._server = self._thread = None
        self._bridge = NativeEmailBridge(client, renderer, theme=theme, mailto_opener=open_mailto_link)
        self._entry_url = ''
        try:
            self._server = create_asset_server()
            self._thread = threading.Thread(target=self._server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
            self._thread.start()
            origin = f'http://127.0.0.1:{self._server.server_port}'
            self._entry_url = f'{origin}/email/web/?transport=native'
            self._session = WebSession(ephemeral=True)
            self._view = WebView(parent, url=self._entry_url, session=self._session,
                bridge_origins=[origin + '/email/web/'], bridge_allow=lambda url: url == self._entry_url,
                navigation_policy=lambda event: event.url in (self._entry_url, 'about:blank', 'about:srcdoc'),
                open_external=False, clipboard=True, hotkeys_zoom=True,
                on_download=lambda download: download_destination(download.url, download.suggested_dest, origin, download_directory),
                on_download_complete=self._bridge.download_complete)
            for name, handler in self._bridge.actions().items():
                self._view.expose(handler, name=name, run_in='worker', timeout=50)
            self._view.when_failed(self._creation_failed)
            self._bind_id = parent.bind('<Destroy>', self._parent_destroyed, add='+')
        except Exception:
            self.close()
            raise

    def _parent_destroyed(self, event):
        if event.widget is self._parent:
            self.close()

    def _creation_failed(self, _error):
        if self._closed:
            return
        self._bridge.close()
        from tkinter import ttk
        ttk.Label(self._parent, text='邮件内嵌组件创建失败，请关闭模块后联系维护人员。').pack()

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._bridge.close()
        import tkinter as tk
        try:
            if self._bind_id is not None:
                self._parent.unbind('<Destroy>', self._bind_id)
                self._bind_id = None
            if self._view is not None:
                self._view.destroy()
        except tk.TclError:
            pass
        finally:
            if self._session is not None:
                self._session.close()
            if self._server is not None:
                if self._thread is not None and self._thread.is_alive():
                    self._server.shutdown()
                    self._thread.join(timeout=2)
                self._server.server_close()
