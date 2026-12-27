"""Product-center adapter for the server desktop edition.

Selected assets are fetched and verified in memory for preview.
Temporary files are used only by explicit export callers. No product index or full datasheet library is written to a workstation.
"""
import base64
import hashlib
import os
from pathlib import Path
import tempfile
import threading
import time

from controlled.client import get_client, RemoteError
from utils.model_search import ModelSearcher


class ServerModelSearcher(ModelSearcher):
    server_owned = True

    def __init__(self, brand='meanwell'):
        self.brand = brand
        self.preview_kind = 'pdf'
        self.index = {}
        self.rows = {}
        self._loaded_at = 0
        self._lock = threading.RLock()
        self._view_directory = None
        self._views = {}
        self._previews = {}

    def refresh_catalog(self):
        with self._lock:
            rows, offset, revision = [], 0, None
            while True:
                result = get_client().call('products.list', {'brand': self.brand, 'offset': offset, 'limit': 1000})
                if offset and result['revision'] != revision:
                    raise RemoteError('conflict', '产品目录更新中，请重试刷新')
                revision = result['revision']
                rows.extend(result['products']); offset += len(result['products'])
                if offset >= result['total']: break
                if not result['products']: raise RemoteError('invalid', '产品目录分页响应不完整')
            self.rows = {self._normalize_model(row['name']): row for row in rows if row.get('enabled', True)}
            self.index = {key: row.get('source_url', '') for key, row in self.rows.items()}
            self._loaded_at = time.monotonic()
            return self._available_models()

    def _ensure_catalog(self):
        if time.monotonic() - self._loaded_at > 60 or not self._loaded_at:
            self.refresh_catalog()

    def get_catalog_models(self):
        self._ensure_catalog()
        return self._available_models()

    def _available_models(self):
        return sorted(row['name'] for row in self.rows.values() if row.get('assets', {}).get(self.preview_kind))

    def get_catalog_pdf_map(self):
        self._ensure_catalog()
        return {key: 'server-product:' + key for key, row in self.rows.items() if row.get('assets', {}).get(self.preview_kind)}

    def default_product_page_url(self, model):
        self._ensure_catalog()
        key = self._normalize_model(model)
        assets = self.rows.get(key, {}).get('assets', {})
        return 'server-product:' + key if assets.get(self.preview_kind) else ''

    def _iter_index_entries(self):
        self._ensure_catalog()
        yield from ((row['name'], self.default_product_page_url(row['name'])) for row in self.rows.values())

    def _load_brand_mapping(self):
        return {}

    def get_local_path(self, model):
        key = self._normalize_model(model)
        row = self.rows.get(key, {})
        asset = row.get('assets', {}).get(self.preview_kind, {})
        saved = self._views.get((self.preview_kind, key))
        if saved and saved[0] == asset.get('sha256') and Path(saved[1]).is_file(): return saved[1]
        return None

    def list_cached_pdfs(self):
        self._ensure_catalog()
        return [{'model': row['name'], 'url': self.default_product_page_url(row['name']),
                 'local': self.get_local_path(row['name']), 'server': True}
                for row in self.rows.values() if row.get('assets', {}).get(self.preview_kind)]

    def search_local(self, model_query):
        query = self._normalize_model(model_query)
        return [row for row in self.list_cached_pdfs() if query in self._normalize_model(row['model'])]

    def sync_model_catalog(self):
        try: return self.refresh_catalog(), '已从服务器刷新产品目录'
        except OSError as error: return [], str(error)

    def find_online(self, model_query):
        self._ensure_catalog()
        key = self._normalize_model(model_query)
        row = self.rows.get(key)
        if row and self.default_product_page_url(row['name']):
            return row['name'], self.default_product_page_url(row['name']), '服务器产品资料'
        if row:
            return model_query, None, '此型号暂无已上传的服务器资料，请联系管理员补充'
        return model_query, None, '服务器目录中没有此型号，请联系管理员上传'

    def download_pdf(self, url, model, progress_callback=None):
        return self.fetch_asset(model, self.preview_kind, progress_callback)

    def get_preview_data(self, model, kind=None):
        kind = kind or self.preview_kind
        key = self._normalize_model(model)
        asset = self.rows.get(key, {}).get('assets', {}).get(kind, {})
        cached = self._previews.get((kind, key))
        return cached if cached and cached['sha256'] == asset.get('sha256') else None

    def fetch_preview(self, model, kind, progress_callback=None):
        if kind not in ('pdf', 'image'):
            raise ValueError('资料类型无效')
        with self._lock:
            self._ensure_catalog()
            row = self.rows.get(self._normalize_model(model))
            if not row or not row.get('assets', {}).get(kind):
                raise ValueError('服务器尚未上传此型号的资料，请联系管理员')
            cached = self.get_preview_data(model, kind)
            if cached:
                return cached
            asset = row['assets'][kind]
            offset, digest, content = 0, hashlib.sha256(), bytearray()
            while offset < asset['size']:
                part = get_client().call('products.asset', {'name': row['name'], 'kind': kind,
                    'sha256': asset['sha256'], 'offset': offset})
                raw = base64.b64decode(part['data'], validate=True)
                if (not raw or part['offset'] != offset or part['next_offset'] != offset + len(raw)
                        or part['sha256'] != asset['sha256'] or part['size'] != asset['size']
                        or offset + len(raw) > asset['size']):
                    raise ValueError('服务器资料分块不完整，请重新获取')
                content.extend(raw); digest.update(raw); offset += len(raw)
                if progress_callback: progress_callback(offset / asset['size'])
            if digest.hexdigest() != asset['sha256']: raise ValueError('产品资料校验失败，请重新获取')
            if kind == 'pdf' and not content.startswith(b'%PDF-'): raise ValueError('服务器资料不是有效PDF')
            result = {'data': bytes(content), 'mime': asset['mime'], 'sha256': asset['sha256']}
            while len(self._previews) >= 2:
                self._previews.pop(next(iter(self._previews)))
            self._previews[(kind, self._normalize_model(model))] = result
            return result

    def fetch_asset(self, model, kind, progress_callback=None):
        # File creation is reserved for explicit external-view/export callers.
        result = self.fetch_preview(model, kind, progress_callback)
        with self._lock:
            if self._view_directory is None:
                self._view_directory = tempfile.TemporaryDirectory(prefix='kulon-product-export-')
            suffix = {'application/pdf': '.pdf', 'image/png': '.png', 'image/jpeg': '.jpg'}[result['mime']]
            descriptor, target = tempfile.mkstemp(dir=self._view_directory.name, suffix=suffix)
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(result['data'])
            self._views[(kind, self._normalize_model(model))] = (result['sha256'], target)
            return target

    def download_all_catalog_pdfs(self, progress_callback=None):
        raise ValueError('产品资料由服务器统一管理，请选择型号按需查看')

    def close(self):
        with self._lock:
            self.rows.clear(); self.index.clear(); self._views.clear(); self._previews.clear(); self._loaded_at = 0
            if self._view_directory is not None:
                self._view_directory.cleanup(); self._view_directory = None
