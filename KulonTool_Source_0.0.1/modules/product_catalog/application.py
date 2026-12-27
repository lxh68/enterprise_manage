"""Read-only reconciliation use case. Never merge or select winning fields."""

import json
from collections import defaultdict
from typing import Protocol

from .domain import AssociationReport, ProductIdentity, SourceDocument, image_scope


class CatalogSource(Protocol):
    def load(self, source_id: str) -> SourceDocument: ...


def _array(value, name):
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError(f"{name} must be an array of objects")
    return value


def reconcile(source: CatalogSource, default_brand: str) -> AssociationReport:
    official = source.load("official_models")
    email = source.load("email_products")
    catalog = source.load("official_catalog")
    if not isinstance(email.data, dict) or not isinstance(catalog.data, dict):
        raise ValueError("email products and official catalog must be objects")
    official_rows = _array(official.data, "official models")
    email_rows = _array(email.data.get("products"), "email products")
    pages = _array(catalog.data.get("products"), "catalog products")
    reviews, assets = [], []

    def review(code, source_id, indexes, identity=None, detail=""):
        reviews.append({"code": code, "source_id": source_id,
                        "indexes": indexes, "brand": identity.brand if identity else "",
                        "model": identity.model if identity else "", "detail": detail})

    def index(rows, source_id):
        result = defaultdict(list)
        for i, row in enumerate(rows):
            try:
                identity = ProductIdentity.from_record(row, default_brand)
            except ValueError:
                review("invalid_identity", source_id, [i])
                continue
            result[identity].append(i)
        for identity, indexes in result.items():
            if len(indexes) > 1:
                review("duplicate_identity", source_id, indexes, identity)
                fields = sorted({key for i in indexes for key in rows[i]
                                 if len({json.dumps(rows[j].get(key), sort_keys=True)
                                         for j in indexes}) > 1})
                if fields:
                    # Report field names and row references, not price/customer values.
                    review("duplicate_field_conflict", source_id, indexes, identity,
                           json.dumps(fields, ensure_ascii=False))
        return result

    oi = index(official_rows, official.source_id)
    ei = index(email_rows, email.source_id)
    page_index = defaultdict(list)
    for i, page in enumerate(pages):
        try:
            identity = ProductIdentity.from_record(
                {"brand": page.get("brand", default_brand), "model": page.get("product")},
                default_brand)
        except ValueError:
            review("invalid_page_identity", catalog.source_id, [i])
            continue
        page_index[identity].append(i)
    for identity, indexes in page_index.items():
        if len(indexes) > 1:
            review("duplicate_page_identity", catalog.source_id, indexes, identity)

    for identity, indexes in oi.items():
        for i in indexes:
            report_urls = official_rows[i].get("reportUrls", [])
            if not isinstance(report_urls, list):
                raise ValueError("reportUrls must be an array")
            for url in report_urls:
                assets.append({"brand": identity.brand, "model": identity.model,
                               "source_id": official.source_id, "index": i,
                               "kind": "report", "scope": "model", "ref": identity.model,
                               "url": url, "local_reference": ""})
            refs = official_rows[i].get("products")
            if not isinstance(refs, list) or not refs:
                review("missing_page_reference", official.source_id, [i], identity)
                continue
            if len(refs) > 1:
                review("multiple_page_references", official.source_id, [i], identity,
                       json.dumps(refs, ensure_ascii=False))
            for ref in refs:
                try:
                    page_identity = ProductIdentity.from_record(
                        {"brand": identity.brand, "model": ref}, default_brand)
                except ValueError:
                    review("invalid_page_reference", official.source_id, [i], identity)
                    continue
                candidates = page_index.get(page_identity, [])
                if not candidates:
                    review("unresolved_page_reference", official.source_id, [i], identity,
                           page_identity.model)
                for page_i in candidates:
                    page = pages[page_i]
                    models = page.get("explicitModels", [])
                    if not isinstance(models, list):
                        raise ValueError("explicitModels must be an array")
                    normalized = {m.strip().upper() for m in models if isinstance(m, str)}
                    if identity.model not in normalized:
                        review("page_model_disagreement", official.source_id, [i], identity,
                               f"official_catalog[{page_i}]")
                    image_urls = page.get("imageUrls", [])
                    if not isinstance(image_urls, list):
                        raise ValueError("imageUrls must be an array")
                    for url in image_urls:
                        assets.append({"brand": identity.brand, "model": identity.model,
                                       "source_id": catalog.source_id, "index": page_i,
                                       "kind": "image", "scope": "series", "ref": ref,
                                       "url": url, "local_reference": ""})
                    if page.get("specificationUrl") or page.get("localSpecification"):
                        assets.append({"brand": identity.brand, "model": identity.model,
                                       "source_id": catalog.source_id, "index": page_i,
                                       "kind": "pdf", "scope": "series", "ref": ref,
                                       "url": page.get("specificationUrl", ""),
                                       "local_reference": page.get("localSpecification", "")})
    for identity, indexes in ei.items():
        for i in indexes:
            row = email_rows[i]
            if row.get("imageUrl"):
                assets.append({"brand": identity.brand, "model": identity.model,
                               "source_id": email.source_id, "index": i, "kind": "image",
                               "scope": image_scope(row.get("imageSource", "")),
                               "ref": row.get("imageSource", ""), "url": row["imageUrl"],
                               "local_reference": ""})

    def associations(identities):
        return [{"brand": key.brand, "model": key.model,
                 "official_indexes": oi.get(key, []), "email_indexes": ei.get(key, []),
                 "official_raw_models": [official_rows[i]["model"] for i in oi.get(key, [])],
                 "email_raw_models": [email_rows[i]["model"] for i in ei.get(key, [])],
                 "email_quote_dates": [email_rows[i].get("quoteDate") for i in ei.get(key, [])]}
                for key in sorted(identities)]

    groups = {"matched": associations(oi.keys() & ei.keys()),
              "official_only": associations(oi.keys() - ei.keys()),
              "email_only": associations(ei.keys() - oi.keys())}
    counts = {name: len(rows) for name, rows in groups.items()}
    counts.update(official_records=len(official_rows), email_records=len(email_rows),
                  official_unique=len(oi), email_unique=len(ei), catalog_pages=len(pages),
                  review_items=len(reviews), asset_references=len(assets))
    return AssociationReport(counts, groups, reviews, assets)
