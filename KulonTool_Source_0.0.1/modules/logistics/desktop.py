from pathlib import Path
from urllib.parse import quote
import webbrowser
from modules.embedded_webview import EmbeddedDesktop, LocalAssetHandler
from .bridge import LogisticsBridge
from .domain import PAGES


class AssetHandler(LocalAssetHandler):
    root = Path(__file__).with_name('web') / 'dist'
    prefix = '/logistics/web/'
    asset_suffixes = LocalAssetHandler.asset_suffixes | {'.ttf'}
    content_security_policy = LocalAssetHandler.content_security_policy + "; font-src 'self'"


class LogisticsDesktop(EmbeddedDesktop):
    pages = PAGES
    handler = AssetHandler
    bridge_type = LogisticsBridge
    rpc_name = 'logistics_rpc'

    def expose_actions(self):
        if self.bridge.page in ('shipment', 'documents'):
            self.view.expose(self.save_document, name='logistics_save_document', timeout=300)

        elif self.bridge.page == 'tracking':
            self.view.expose(self.open_tracking_site, name='logistics_open_tracking_site')

    def open_tracking_site(self, payload):
        sites = {
            'DHL': 'https://www.dhl.com/cn-zh/home/tracking.html?tracking-id=',
            'FedEx': 'https://www.fedex.com/fedextrack/?trknbr=',
            'UPS': 'https://www.ups.com/track?loc=zh_CN&tracknum=',
            '17TRACK': 'https://t.17track.net/zh-cn#nums=',
        }
        if not isinstance(payload, dict) or not isinstance(payload.get('site'), str) or payload['site'] not in sites:
            return {'ok': False, 'message': '请选择查询网站'}
        result = self.bridge.invoke({'action': 'tracking.detail', 'body': {'order': payload.get('order')}})
        if not result['ok']:
            return result
        bill = next((item for item in result['result']['bills'] if item['id'] == payload.get('bill')), None)
        if not bill:
            return {'ok': False, 'message': '本单没有对应的运单记录'}
        url = sites[payload['site']] + quote(bill['number'], safe='')
        try:
            if webbrowser.open(url, new=2):
                return {'ok': True}
        except (OSError, webbrowser.Error):
            pass
        return {'ok': False, 'message': '未能打开查询网站，请检查系统默认浏览器'}

    def save_document(self, payload):
        from base64 import b64decode
        from tkinter import filedialog
        action = 'documents.file' if self.bridge.page == 'documents' else 'shipment.file'
        result = self.bridge.invoke({'action': action, 'body': payload})
        if not result['ok']:
            return result
        file = result['result']
        try:
            target = filedialog.asksaveasfilename(parent=self.parent.winfo_toplevel(), title='保存发货附件',
                initialfile=file['filename'], defaultextension=Path(file['filename']).suffix)
            if target:
                if Path(target).suffix.lower() != Path(file['filename']).suffix.lower():
                    return {'ok': False, 'message': '请保留附件原有的文件扩展名'}
                Path(target).write_bytes(b64decode(file['content'], validate=True))
            return {'ok': True}
        except (ValueError, OSError):
            return {'ok': False, 'message': '保存失败，请检查文件和目标路径'}

    def on_failure(self, error):
        super().on_failure(error)
        self.parent.event_generate('<<LogisticsLoadFailed>>', when='tail')
