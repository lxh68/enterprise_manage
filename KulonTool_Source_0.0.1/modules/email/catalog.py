"""Read-only, versioned catalog adapter. No defaults for brand or writes to legacy stores."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from modules.product_catalog.domain import ProductIdentity
from .categories import category_en
from .domain import EmailError, require, price
from .showcase_prices import SHOWCASE_PRICES


class CatalogSnapshot:
    def __init__(self, raw: bytes):
        document = json.loads(raw.decode('utf-8-sig'))
        require(isinstance(document, dict) and document.get('contract_version') == 'catalog-v1', 'unsupported catalog', 'CATALOG_CONFLICT')
        rows = document.get('products')
        require(isinstance(rows, list), 'invalid catalog products', 'CATALOG_CONFLICT')
        self.version = hashlib.sha256(raw).hexdigest()
        self._rows = {}
        for record in rows:
            require(isinstance(record, dict) and 'brand' in record, 'explicit catalog brand required', 'CATALOG_CONFLICT')
            identity = ProductIdentity.from_record(record, '')
            require(identity not in self._rows, 'duplicate catalog identity', 'CATALOG_CONFLICT')
            require(isinstance(record.get('source'), dict) and all(record['source'].get(k)
                    for k in ('id', 'date', 'version')), 'catalog provenance required', 'CATALOG_CONFLICT')
            price(record.get('price'))
            # Agreed selling price for showcase models wins over the quote-derived floor.
            agreed = SHOWCASE_PRICES.get(str(record.get('model') or '').strip().upper())
            if agreed is not None:
                record['price'] = agreed
            # Localize category at load time (email surface is English-only);
            # keep the original label in memory as category_zh, never written back.
            original_category = record.get('category')
            record['category'] = category_en(original_category)
            if original_category != record['category']:
                record['category_zh'] = original_category
            self._rows[identity] = deepcopy(record)

    def require_version(self, version):
        require(version == self.version, '目录已变更，请刷新后重试', 'CATALOG_CONFLICT')

    def get_product(self, identity, *, version):
        self.require_version(version)
        require(identity in self._rows, '所选品牌/型号不在当前目录', 'CATALOG_CONFLICT')
        return deepcopy(self._rows[identity])

    def search(self, query='', category='', image_only=False, offset=0, limit=80):
        require(isinstance(query, str) and len(query) <= 200 and isinstance(category, str), 'invalid search')
        require(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 200
                and type(image_only) is bool, 'invalid pagination')
        # Current 16 templates carry MEAN WELL branding; other brands stay in the shared snapshot.
        visible = [record for identity, record in sorted(self._rows.items()) if identity.brand == 'MEANWELL']
        categories = sorted({str(row.get('category') or '') for row in visible})
        rows = [row for row in visible if query.strip().upper() in row['model'].strip().upper()
                and (not category or row.get('category') == category)
                and (not image_only or bool(row.get('imageUrl')))]
        fields = ('brand', 'model', 'family', 'category', 'price', 'currency', 'availability',
                  'quoteDate', 'imageUrl', 'imageSource', 'imageScope', 'source')
        return {'products': [{k: deepcopy(row[k]) for k in fields if k in row} for row in rows[offset:offset + limit]],
                'total': len(rows), 'hasMore': offset + limit < len(rows), 'categories': categories,
                'catalog_version': self.version}


class JsonEmailCatalog:
    def __init__(self, path: Path):
        self.path = path  # Server composition root only, never supplied in request bodies.

    def __call__(self):
        try:
            return CatalogSnapshot(self.path.read_bytes())
        except EmailError:
            raise
        except (OSError, ValueError, TypeError):
            raise EmailError('CATALOG_CONFLICT', '邮件目录不可用；未回退旧产品库') from None
