"""External embedded webview for the opportunity system (untrusted viewer mode).

The opportunity system is a separate web app. KulonTool only exchanges a
single-use ticket and hands the identity to it; role/permission rendering is
entirely the opportunity system's responsibility. No bridge is exposed here.
"""
from importlib.metadata import version
from urllib.parse import quote, urlencode, urlsplit

# Page path (English route segment) and the base origin of the opportunity system.
PAGES = {
    'customers': 'customers',
    'follow': 'follow',
}
DEFAULT_BASE_URL = 'http://192.168.2.182:8000'


class OpportunityDesktopModule:
    def __init__(self, parent, client, page, base_url=None):
        from tkwry import WebSession, WebView
        if version('tkwry') != '0.1.9':
            raise RuntimeError('内嵌组件版本未经核验')
        if page not in PAGES:
            raise ValueError('未知的商机页面')
        self.closed = False
        self.view = self.session = None
        self.identity = (client.token, client.username)
        base = (base_url or DEFAULT_BASE_URL).rstrip('/')
        ticket = client.call('opportunity.ticket')['ticket']
        target = base + '/' + quote(PAGES[page]) + '?' + urlencode({'ticket': ticket})
        origin = urlsplit(base).scheme + '://' + urlsplit(base).netloc
        try:
            self.session = WebSession(ephemeral=True)
            self.view = WebView(parent, url=target, session=self.session,
                                untrusted=True,
                                navigation_policy=lambda event: event.url == target
                                or event.url.startswith(origin + '/') or event.url == 'about:blank',
                                open_external=False, clipboard=True, hotkeys_zoom=True)
        except Exception:
            self.close()
            raise

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            if self.view is not None:
                self.view.destroy()
        finally:
            if self.session is not None:
                self.session.close()
