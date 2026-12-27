"""Build a read-only email projection from explicitly scoped MEAN WELL sources."""
from copy import deepcopy
import hashlib
import json
from urllib.parse import urlsplit

from .catalog import CatalogSnapshot
from .domain import require, price

IMAGE_HOSTS = frozenset({'meanwell.business', 'www.meanwell.com.cn', 'meanwell.com.cn',
                        'www.meanwell.com', 'pub-161d31c7e4b54d4883f5edb4302ecaf3.r2.dev'})


def allowed_image(value):
    if not value:
        return ''
    require(isinstance(value, str), 'invalid image reference')
    url = urlsplit(value)
    require(url.scheme == 'https' and url.hostname in IMAGE_HOSTS and not url.username
            and not url.password and url.port in (None, 443), 'unsupported source image URL')
    return value


def project_meanwell(models_raw, pages_raw, quotes_raw, *, official_date, quote_date):
    """Brand scope is explicit here only, never a default for the KULON product library."""
    models, pages, quotes = [json.loads(raw.decode('utf-8-sig')) for raw in (models_raw, pages_raw, quotes_raw)]
    require(isinstance(models, list) and isinstance(pages, dict) and isinstance(quotes, dict), 'invalid source documents')
    versions = {name: hashlib.sha256(raw).hexdigest() for name, raw in
                [('models', models_raw), ('pages', pages_raw), ('quotes', quotes_raw)]}
    require(all(isinstance(value, str) and len(value) == 10 for value in (official_date, quote_date)), 'source dates required')
    def index(rows, field):
        require(isinstance(rows, list), 'source records required')
        result = {}
        for row in rows:
            require(isinstance(row, dict) and isinstance(row.get(field), str) and row[field].strip(), 'missing source identity')
            require('brand' not in row or row['brand'].strip().upper() == 'MEANWELL', 'source contains another brand')
            key = row[field].strip().upper()
            require(key not in result, 'duplicate source identity')
            result[key] = row
        return result
    official = index(models, 'model')
    page_index = index(pages.get('products'), 'product')
    pricing = index(quotes.get('products'), 'model')
    output, reviews = [], []
    for model in sorted(official.keys() | pricing.keys()):
        record, quote = official.get(model), pricing.get(model)
        product_pages = record.get('products', []) if record else []
        require(isinstance(product_pages, list), 'invalid page associations')
        associated = [page_index[key.strip().upper()] for key in product_pages
                      if isinstance(key, str) and key.strip().upper() in page_index]
        image = allowed_image(quote.get('imageUrl', '')) if quote else ''
        image_source = quote.get('imageSource', '') if image else ''
        scope = {'exact_model_manifest': 'model', 'base_model_asset': 'series',
                 'template_series_asset': 'series'}.get(image_source, 'unknown') if image else ''
        # Multiple official page associations are review items, never silently pick the first image.
        if record and len(product_pages) > 1:
            reviews.append({'model': model, 'reason': 'multiple_official_pages', 'pages': deepcopy(product_pages)})
        if not image and len(product_pages) == 1 and len(associated) == 1:
            images = list(dict.fromkeys(associated[0].get('imageUrls', [])))
            if len(images) == 1:
                image = allowed_image(images[0])
                image_source, scope = 'official_series_asset', 'series'
        amount = price(quote.get('price')) if quote else None
        currency = quote.get('currency') if quote else 'USD'
        require(isinstance(currency, str) and len(currency) == 3 and currency.isascii()
                and currency.isalpha() and currency.isupper(), 'invalid quote currency')
        category = (quote.get('category', '') if quote else '')
        if not category and record:
            category = ' / '.join(record.get('categories', []))
        source = {'id': 'meanwell-email-reference', 'date': official_date if record else quote_date,
                  'version': versions['models'] if record else versions['quotes'],
                  'official_version': versions['models'] if record else None,
                  'quote_version': versions['quotes'] if quote else None, 'quote_source_date': quote_date if quote else None}
        output.append({'brand': 'MEANWELL', 'model': model, 'category': category or '未分类',
                       'family': (quote.get('family', '') if quote else '') or (product_pages[0] if len(product_pages) == 1 else ''),
                       'price': str(amount) if amount is not None else None, 'currency': currency,
                       'availability': 'Quote on request', 'quoteDate': quote.get('quoteDate', quote_date) if quote else '',
                       'imageUrl': image, 'imageSource': image_source, 'imageScope': scope,
                       'source': source})
    raw = json.dumps({'contract_version': 'catalog-v1', 'products': output}, ensure_ascii=False, allow_nan=False).encode('utf-8')
    CatalogSnapshot(raw)
    return raw, {'versions': versions, 'official_date': official_date, 'quote_date': quote_date,
                 'counts': {'products': len(output), 'official': len(official), 'quotes': len(pricing),
                            'matched': len(official.keys() & pricing.keys()),
                            'priced': sum(row['price'] is not None for row in output),
                            'with_images': sum(bool(row['imageUrl']) for row in output),
                            'model_images': sum(row['imageScope'] == 'model' for row in output),
                            'series_images': sum(row['imageScope'] == 'series' for row in output)},
                 'reviews': reviews, 'catalog_version': hashlib.sha256(raw).hexdigest()}
