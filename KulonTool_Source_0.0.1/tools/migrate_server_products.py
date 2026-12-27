"""Product-only migration. Dry-run by default; never deletes source files.

All source paths must be explicit. No account, customer or order files are read.
"""
import argparse
import base64
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from controlled.products import CHUNK_SIZE, MAX_ASSET, file_type, model_key, brand_key


def build_plan(master=None, roots=(), indexes=()):
    products, assets, errors, ignored = {}, {}, [], []
    if master:
        document = json.loads(Path(master).read_text(encoding='utf-8-sig'))
        rows = document.get('products') if isinstance(document, dict) else document
        if not isinstance(rows, list):
            raise ValueError('产品主数据必须包含products列表')
        for row in rows:
            key = model_key(row.get('name'))
            if key in products:
                raise ValueError('主数据含重复型号：' + key)
            products[key] = {k: deepcopy(v) for k, v in row.items() if k in
                ('name', 'brand', 'packing', 'bill_code', 'description', 'source_url', 'enabled')}

    filename_models = {}
    def index_filename(row):
        filename = row['name'].replace('/', '_').replace('\\', '_').casefold()
        filename_models.setdefault((brand_key(row.get('brand')), filename), set()).add(row['name'])
    for row in products.values():
        index_filename(row)

    def ensure(model, brand):
        key = model_key(model)
        existing = products.get(key)
        if existing and brand_key(existing.get('brand')) != brand:
            raise ValueError('同名型号跨品牌冲突，须人工核对：' + model)
        if not existing:
            products[key] = {'name': model, 'brand': brand}
        index_filename(products[key])
        return key

    for brand, filename in indexes:
        brand = brand_key(brand)
        path = Path(filename)
        if path.is_symlink():
            raise ValueError('不接受符号链接索引')
        document = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(document, dict):
            raise ValueError('型号索引须为JSON对象')
        for model in document.get('__meta__', {}).get('catalog_models', []):
            ensure(model, brand)
        for model, url in document.items():
            if str(model).startswith('__'):
                continue
            key = ensure(model, brand)
            if isinstance(url, str) and url.startswith('https://'):
                from utils.model_search import _allowed_manufacturer_url
                if _allowed_manufacturer_url(url):
                    products[key].setdefault('source_url', url)

    for brand, directory in roots:
        brand = brand_key(brand)
        root = Path(directory).resolve(strict=True)
        if not root.is_dir():
            raise ValueError('资料根必须是目录')
        for path in sorted(root.rglob('*')):
            if path.is_symlink():
                errors.append({'path': str(path), 'reason': '符号链接未迁移'})
                continue
            if not path.is_file():
                continue
            if path.suffix.lower() not in ('.pdf', '.png', '.jpg', '.jpeg'):
                ignored.append(str(path))
                continue
            try:
                if not path.resolve().is_relative_to(root):
                    raise ValueError('文件超出指定目录')
                size = path.stat().st_size
                if not 0 < size <= MAX_ASSET:
                    raise ValueError('文件大小必须在128MB以内')
                with path.open('rb') as stream:
                    mime, suffix, kind = file_type(stream.read(16))
                    stream.seek(0)
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                # Existing download code replaces slash with underscore in PDF names.
                candidates = sorted(filename_models.get((brand, path.stem.casefold()), set()))
                if len(candidates) > 1:
                    raise ValueError('文件名对应多个型号，须人工核对')
                key = ensure(candidates[0] if candidates else path.stem, brand)
                identity = (key, kind)
                if identity in assets and assets[identity]['sha256'] != digest:
                    raise ValueError('同一型号存在不同内容的同类资料，须人工核对')
                assets[identity] = {'name': products[key]['name'], 'kind': kind,
                    'source': str(path), 'size': size, 'sha256': digest, 'mime': mime}
            except (ValueError, OSError) as error:
                errors.append({'path': str(path), 'reason': str(error)})
    return {'products': list(products.values()), 'assets': list(assets.values()),
        'errors': errors, 'ignored': ignored, 'total_bytes': sum(a['size'] for a in assets.values())}


def apply_plan(client, plan):
    if plan.get('pending_products') or plan.get('quarantined_issues') or plan.get('ready_for_full_catalog_migration') is False:
        raise ValueError('仍有待补资料或隔离条目，不能按完整迁移执行')
    if plan['errors']:
        raise ValueError('盘点存在冲突或无效文件，不能开始迁移')
    current, offset, revision = [], 0, None
    while True:
        result = client.call('products.list', {'offset': offset, 'limit': 1000})
        if offset and result['revision'] != revision:
            raise ValueError('服务器产品目录变化，请重试')
        revision = result['revision']
        current.extend(result['products'])
        offset += len(result['products'])
        if offset >= result['total']:
            break
        if not result['products']:
            raise ValueError('服务器目录响应不完整')
    indexed = {model_key(row['name']): row for row in current}
    pending = []
    for row in plan['products']:
        old = indexed.get(model_key(row['name']))
        if old and 'brand' in row and brand_key(old.get('brand')) != brand_key(row['brand']):
            raise ValueError('服务器存在同名不同品牌型号：' + row['name'])
        if not old or any(old.get(k) != v for k, v in row.items()):
            pending.append(row)
    for start in range(0, len(pending), 1000):
        result = client.call('products.save', {'revision': revision, 'products': pending[start:start + 1000]})
        revision = result['revision']
    copied = skipped = 0
    for asset in plan['assets']:
        old = indexed.get(model_key(asset['name']), {}).get('assets', {}).get(asset['kind'])
        if old and old.get('sha256') == asset['sha256']:
            skipped += 1
            continue
        begun = client.call('products.upload.begin', {'revision': revision, 'name': asset['name'],
            'kind': asset['kind'], 'size': asset['size']})
        upload_id, digest = begun['upload_id'], hashlib.sha256()
        try:
            with Path(asset['source']).open('rb') as stream:
                offset = 0
                while raw := stream.read(CHUNK_SIZE):
                    digest.update(raw)
                    client.call('products.upload.chunk', {'upload_id': upload_id, 'offset': offset,
                        'data': base64.b64encode(raw).decode('ascii')})
                    offset += len(raw)
            if offset != asset['size'] or digest.hexdigest() != asset['sha256']:
                raise ValueError('源文件在盘点后发生变化')
            result = client.call('products.upload.finish', {'upload_id': upload_id, 'sha256': asset['sha256']})
            revision = result['revision']
            copied += 1
        except Exception:
            try:
                client.call('products.upload.abort', {'upload_id': upload_id})
            except Exception:
                pass
            raise
    return {'updated_products': len(pending), 'copied_assets': copied,
        'skipped_identical_assets': skipped, 'revision': revision}


def source_argument(value):
    brand, sep, path = value.partition('=')
    if not sep or not path:
        raise argparse.ArgumentTypeError('格式应为品牌=完整路径')
    try:
        return brand_key(brand), path
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--master', type=Path, help='明确指定产品JSON')
    parser.add_argument('--asset-root', action='append', type=source_argument, default=[])
    parser.add_argument('--index', action='append', type=source_argument, default=[])
    parser.add_argument('--report', required=True, type=Path, help='须为不存在的新文件')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--url')
    parser.add_argument('--ca')
    parser.add_argument('--username')
    args = parser.parse_args()
    if args.report.exists():
        parser.error('报告文件已存在，请指定新路径')
    if not args.master and not args.asset_root and not args.index:
        parser.error('必须明确指定产品来源')
    plan = build_plan(args.master, args.asset_root, args.index)
    with args.report.open('x', encoding='utf-8') as stream:
        json.dump(plan, stream, ensure_ascii=False, indent=2)
    print(json.dumps({'products': len(plan['products']), 'assets': len(plan['assets']),
        'bytes': plan['total_bytes'], 'errors': len(plan['errors']), 'ignored': len(plan['ignored'])}))
    if plan['errors']:
        raise SystemExit('盘点存在错误，请核对报告；没有执行写入')
    if not args.apply:
        return
    if not args.url or not args.ca or not args.username:
        parser.error('执行迁移须提供--url、--ca、--username')
    from controlled.client import Client
    import getpass
    client = Client(args.url, ca_bundle=args.ca, local_documents=False)
    try:
        client.login(args.username, getpass.getpass('服务器管理员密码：'))
        if client.user.get('role') != 'admin':
            raise ValueError('迁移仅允许管理员')
        print(json.dumps(apply_plan(client, plan), ensure_ascii=False))
    finally:
        client.logout()


if __name__ == '__main__':
    main()
