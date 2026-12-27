"""Server-owned product master and content-addressed, chunked product assets.

Legacy quote/PI consumers continue to use products_backen.json. No client paths,
manufacturer fetches, deletion of historic models, or business-record rewrites.
"""
import base64
from copy import deepcopy
import hashlib
import os
from pathlib import Path
import re
import secrets
import tempfile
import time

from core.permissions import PermissionChecker
from utils import json_storage as storage

CHUNK_SIZE = 512 * 1024
MAX_ASSET = 128 * 1024 * 1024
BRANDS = ('meanwell', 'mornsun', 'ltech', 'inventronics')
MANAGED_FIELDS = ('brand', 'assets', 'description', 'source_url', 'enabled')


def model_key(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 200 or any(ord(c) < 32 for c in value):
        raise ValueError('型号必须是1至200字符的文本')
    return value.strip().upper()


def brand_key(value):
    value = str(value or 'meanwell').lower().replace(' ', '')
    value = {'meanwell明纬': 'meanwell', 'mornsun金升阳': 'mornsun'}.get(value, value)
    if value not in BRANDS:
        raise ValueError('不支持的产品品牌')
    return value


def file_type(prefix):
    if prefix.startswith(b'%PDF-'): return 'application/pdf', '.pdf', 'pdf'
    if prefix.startswith(b'\x89PNG\r\n\x1a\n'): return 'image/png', '.png', 'image'
    if prefix.startswith(b'\xff\xd8\xff'): return 'image/jpeg', '.jpg', 'image'
    raise ValueError('仅支持PDF、PNG和JPEG文件')


class ProductService:
    def __init__(self, authority):
        self.authority = authority
        self.assets = authority.data / 'product-assets'
        self.upload_dir = authority.data / 'product-uploads'
        self.uploads = {}
        self._asset_cache_stamp = None
        self._asset_cache = {}
        self._verified_assets = {}

    def _document(self):
        document = self.authority._load('products')
        self.authority._product_index(document)
        return document

    def _asset_row(self, name):
        path = self.authority.data / 'products_backen.json'
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        if stamp != self._asset_cache_stamp:
            document = self._document()
            self._asset_cache = {model_key(row['name']): row for row in document['products']}
            self._asset_cache_stamp = stamp
        row = self._asset_cache.get(model_key(name))
        if row is None:
            raise ValueError('产品不存在，请刷新目录')
        return row

    def _save(self, document):
        self.authority._product_index(document)
        if not storage.save_json_data(self.authority.data / 'products_backen.json', document):
            raise ValueError('产品保存未确认，请刷新核对')

    @staticmethod
    def _row(document, name):
        key = model_key(name)
        row = next((r for r in document['products'] if model_key(r['name']) == key), None)
        if row is None: raise ValueError('产品不存在，请刷新目录')
        return row

    @staticmethod
    def _revision(document, body):
        if 'revision' not in body or body['revision'] != document._json_version:
            from controlled.authority import reject
            reject('conflict', '产品目录已变更，请刷新后重试')

    @staticmethod
    def _public(row):
        result = deepcopy(row)
        result.setdefault('brand', 'meanwell')
        result.setdefault('enabled', True)
        result.setdefault('assets', {})
        return result

    def _clean_uploads(self):
        # Interrupted process uploads have no active session after a restart.
        if self.upload_dir.is_dir():
            active = {upload['path'] for upload in self.uploads.values()}
            for path in self.upload_dir.glob('asset-*'):
                if (not path.is_symlink() and path.is_file() and str(path) not in active
                        and time.time() - path.stat().st_mtime > 3600):
                    path.unlink()
        for key, upload in list(self.uploads.items()):
            if time.monotonic() - upload['created'] > 3600:
                Path(upload['path']).unlink(missing_ok=True)
                del self.uploads[key]

    def handle(self, user, operation, body):
        from controlled.authority import reject, ServiceError
        try:
            if operation not in ('list', 'asset'):
                self.authority._admin(user)
            else:
                allowed = PermissionChecker(user).can('tab.search')
                if not allowed: reject('forbidden', '无产品资料访问权限')
                if user.get('role') != 'admin' and not self.authority.module_catalog.allowed('products.search', user):
                    # Master-data reads for quote/PI still use the existing read API.
                    reject('forbidden', '产品中心未向当前账号开放')
            # Listing and asset reads do not touch upload state; cleanup belongs
            # to serialized mutations so these reads can bypass the writer gate.
            if operation not in ('list', 'asset'):
                self._clean_uploads()
            if operation == 'list':
                document = self._document()
                brand = body.get('brand')
                if brand is not None: brand = brand_key(brand)
                query = body.get('query', '')
                offset, limit = body.get('offset', 0), body.get('limit', 100)
                if not isinstance(query, str) or len(query) > 200 or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 1000:
                    raise ValueError('查询参数无效')
                rows = [self._public(row) for row in document['products']
                    if (not brand or brand_key(row.get('brand')) == brand)
                    and query.strip().upper() in row['name'].upper()
                    and (user.get('role') == 'admin' or row.get('enabled', True))]
                rows.sort(key=lambda row: (row['brand'], model_key(row['name'])))
                return {'revision': document._json_version, 'products': rows[offset:offset + limit],
                        'total': len(rows), 'chunk_size': CHUNK_SIZE, 'max_asset_bytes': MAX_ASSET}
            if operation == 'save':
                document = self._document(); self._revision(document, body)
                rows = body.get('products')
                if not isinstance(rows, list) or not 1 <= len(rows) <= 1000: raise ValueError('每批允许1至1000条产品')
                seen = set()
                for patch in rows:
                    if not isinstance(patch, dict) or set(patch) - {'name', 'brand', 'packing', 'bill_code', 'description', 'source_url', 'enabled'}:
                        raise ValueError('产品字段无效')
                    key = model_key(patch.get('name'))
                    if key in seen: raise ValueError('导入批次含重复型号')
                    seen.add(key)
                    row = next((r for r in document['products'] if model_key(r['name']) == key), None)
                    if row is None:
                        row = {'name': patch['name'].strip(), 'packing': '', 'bill_code': ''}
                        document['products'].append(row)
                    if 'brand' in patch:
                        brand = brand_key(patch['brand'])
                        if row.get('assets') and brand != brand_key(row.get('brand')):
                            raise ValueError('已有资料的产品不能直接更换品牌')
                        row['brand'] = brand
                    for field in ('packing', 'bill_code', 'description', 'source_url'):
                        if field in patch:
                            value = patch[field]
                            if not isinstance(value, str) or len(value) > (4000 if field == 'description' else 1000):
                                raise ValueError('产品字段必须是有效文本')
                            if field == 'source_url' and value:
                                from utils.model_search import _validate_manufacturer_url
                                _validate_manufacturer_url(value)
                            row[field] = value.strip()
                    if 'enabled' in patch:
                        if type(patch['enabled']) is not bool: raise ValueError('产品状态无效')
                        row['enabled'] = patch['enabled']
                self._save(document)
                return {'revision': self._document()._json_version, 'saved': len(rows)}
            if operation == 'upload.begin':
                document = self._document(); self._revision(document, body)
                row = self._row(document, body.get('name'))
                kind, size = body.get('kind'), body.get('size')
                if kind not in ('pdf', 'image') or type(size) is not int or not 0 < size <= MAX_ASSET:
                    raise ValueError('资料类型或大小无效，单个文件最多128MB')
                if len(self.uploads) >= 4: raise ValueError('当前上传任务较多，请稍后重试')
                self.upload_dir.mkdir(parents=True, exist_ok=True)
                descriptor, path = tempfile.mkstemp(dir=self.upload_dir, prefix='asset-')
                os.close(descriptor)
                upload_id = secrets.token_hex(24)
                self.uploads[upload_id] = {'path': path, 'name': row['name'], 'kind': kind,
                    'size': size, 'written': 0, 'revision': document._json_version,
                    'owner': user['username'], 'created': time.monotonic()}
                return {'upload_id': upload_id, 'chunk_size': CHUNK_SIZE}
            if operation.startswith('upload.'):
                upload_id = body.get('upload_id')
                upload = self.uploads.get(upload_id) if isinstance(upload_id, str) else None
                if not upload or upload['owner'] != user['username']: raise ValueError('上传任务已失效，请重新上传')
                path = Path(upload['path'])
                if operation == 'upload.abort':
                    path.unlink(missing_ok=True); del self.uploads[upload_id]; return {'ok': True}
                if operation == 'upload.chunk':
                    if body.get('offset') != upload['written']: raise ValueError('分块位置不一致，请重新上传')
                    encoded = body.get('data')
                    if not isinstance(encoded, str) or len(encoded) > (CHUNK_SIZE + 2) // 3 * 4: raise ValueError('分块过大')
                    raw = base64.b64decode(encoded, validate=True)
                    if not raw or len(raw) > CHUNK_SIZE or upload['written'] + len(raw) > upload['size']: raise ValueError('分块大小无效')
                    with path.open('ab') as stream: stream.write(raw)
                    upload['written'] += len(raw)
                    return {'offset': upload['written']}
                if operation == 'upload.finish':
                    document = self._document(); self._revision(document, upload)
                    row = self._row(document, upload['name'])
                    if upload['written'] != upload['size'] or path.stat().st_size != upload['size']: raise ValueError('文件尚未上传完整')
                    with path.open('rb') as stream:
                        mime, suffix, kind = file_type(stream.read(16)); stream.seek(0)
                        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                    if kind != upload['kind']: raise ValueError('文件内容与资料类型不一致')
                    if body.get('sha256') != digest: raise ValueError('文件校验不一致，请重新上传')
                    self.assets.mkdir(parents=True, exist_ok=True)
                    target = self.assets / digest
                    if target.exists(): path.unlink()
                    else: os.replace(path, target)
                    metadata = {'sha256': digest, 'size': upload['size'], 'mime': mime, 'suffix': suffix}
                    row.setdefault('assets', {})[kind] = metadata
                    self._save(document)
                    del self.uploads[upload_id]
                    return {'revision': self._document()._json_version, 'asset': metadata}
                raise ValueError('不支持的上传操作')
            if operation == 'asset':
                row = self._asset_row(body.get('name'))
                if user.get('role') != 'admin' and not row.get('enabled', True): reject('forbidden', '产品已停用')
                kind = body.get('kind')
                if kind not in ('pdf', 'image'): raise ValueError('资料类型无效')
                asset = row.get('assets', {}).get(kind)
                if not asset: raise ValueError('此产品尚未上传该资料，请联系管理员')
                digest = asset.get('sha256', '')
                if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest): raise ValueError('资料索引无效')
                if body.get('sha256') and body['sha256'] != digest:
                    reject('conflict', '产品资料已更新，请刷新目录后重新查看')
                offset = body.get('offset', 0)
                if type(offset) is not int or not 0 <= offset < asset['size']: raise ValueError('文件位置无效')
                with (self.assets / digest).open('rb') as stream:
                    stat = os.fstat(stream.fileno())
                    if stat.st_size != asset['size']: raise ValueError('资料文件不完整')
                    stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
                    if self._verified_assets.get(digest) != stamp:
                        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
                            raise ValueError('服务器资料校验失败，请联系管理员重新上传')
                        self._verified_assets[digest] = stamp
                    stream.seek(offset); raw = stream.read(CHUNK_SIZE)
                return {**asset, 'data': base64.b64encode(raw).decode('ascii'), 'offset': offset,
                        'next_offset': offset + len(raw), 'eof': offset + len(raw) == asset['size']}
            raise ValueError('不支持的产品操作')
        except storage.JsonConflictError:
            reject('conflict', '产品目录已变更，请刷新后重试')
        except (OSError, ValueError, TypeError, KeyError) as error:
            if isinstance(error, ServiceError): raise
            reject('invalid', str(error) if isinstance(error, ValueError) else '产品资料服务不可用，请联系管理员')
