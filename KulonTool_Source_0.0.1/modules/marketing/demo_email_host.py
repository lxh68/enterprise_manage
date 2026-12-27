"""Prototype-only adapter that reuses the unchanged production email editor."""
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from modules.email import desktop
from modules.email.catalog import CatalogSnapshot
from tools.preview_email_native import SyntheticClient


class MarketingDemoClient(SyntheticClient):
    def call(self, operation, body=None):
        result = super().call(operation, body)
        if operation == 'email.bootstrap':
            result['notice'] = '营销功能本地演示 · 虚构客户 / 示例签名 · 真实明纬参考目录 · 不发送邮件'
        return result


class DemoAssetHandler(desktop.AssetHandler):
    def do_GET(self):
        if urlsplit(self.path).path != '/email/web/editor.js':
            return super().do_GET()
        if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
            self.send_error(403)
            return
        original = desktop.static_files()['/email/web/editor.js'].read_bytes()
        adapter = Path(__file__).with_name('web').joinpath('email-demo-handoff.js').read_bytes()
        raw = original + b'\n' + adapter
        self.send_response(200)
        self.send_header('Content-Type', 'text/javascript; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(raw)


def create_demo_server():
    server = ThreadingHTTPServer(('127.0.0.1', 0), DemoAssetHandler)
    server.daemon_threads = True
    return server


def create_demo_email(parent, downloads):
    source = Path(__file__).resolve().parents[2]
    catalog = CatalogSnapshot((source / 'service_resources/email/catalog.json').read_bytes())
    # This factory never registers demo assets in the normal client entrypoint.
    with patch.object(desktop, 'create_asset_server', create_demo_server):
        return desktop.EmailDesktopModule(parent, MarketingDemoClient(catalog), downloads, theme='light')
