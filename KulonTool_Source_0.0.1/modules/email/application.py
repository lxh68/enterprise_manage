"""Prepare an authoritative compiler payload; adapters supply session-scoped ports."""

from typing import Protocol

from modules.product_catalog.domain import ProductIdentity
from .domain import CONTENT_FIELDS, EmailRequest, price, require
from .vendor.registry import SIGNATURE_KEYS, TEMPLATE_IDS


class EmailAccess(Protocol):
    def require_access(self, salesperson_id: str, *, export: bool) -> str:
        """Recheck current session/department/identity; return mapped compiler key or raise."""
        ...


class ProductCatalog(Protocol):
    def require_version(self, version: str) -> None: ...

    def get_product(self, identity: ProductIdentity, *, version: str) -> dict:
        """Read the requested immutable version or fail, never mix catalog revisions."""
        ...


class PrepareEmail:
    def __init__(self, access: EmailAccess, catalog: ProductCatalog):
        self.access = access
        self.catalog = catalog

    def execute(self, request: EmailRequest) -> dict:
        signature_key = self.access.require_access(request.salesperson_id, export=request.format != "preview")
        require(signature_key in SIGNATURE_KEYS, "no valid signature mapping", "FORBIDDEN")
        require(request.template_id in TEMPLATE_IDS, "unknown template")
        self.catalog.require_version(request.catalog_version)
        products = []
        for selection in request.products:
            # Existing templates contain MEAN WELL branding. Other brands require reviewed templates.
            require(selection.identity.brand == "MEANWELL", "template branding does not match product brand")
            record = self.catalog.get_product(selection.identity, version=request.catalog_version)
            require(isinstance(record, dict), "catalog product unavailable", "CATALOG_CONFLICT")
            try:
                identity = ProductIdentity.from_record(record, "")
            except ValueError:
                identity = None
            require(identity == selection.identity, "catalog identity mismatch", "CATALOG_CONFLICT")
            original = price(record.get("price"))
            current = selection.override if selection.has_override else original
            currency = record.get("currency")
            require(isinstance(currency, str) and len(currency) == 3 and currency.isascii()
                    and currency.isalpha() and currency.isupper(), "catalog currency required", "CATALOG_CONFLICT")
            product = {key: record.get(key, "") for key in
                       ("model", "family", "category", "imageUrl", "imageSource", "quoteDate")}
            product.update(brand=selection.identity.brand, model=selection.identity.model,
                           price=str(current) if current is not None else None,
                           originalPrice=str(original) if original is not None else None,
                           currency=currency, availability=record.get("availability") or "Quote on request")
            if selection.highlights is not None:
                product["highlights"] = list(selection.highlights)
            if selection.description is not None:
                product['descriptionOverride'] = selection.description
            products.append(product)
        content = request.content
        return {"templateId": request.template_id, "salespersonKey": signature_key,
                "products": products, "client": dict(content["client"]),
                "compatibilityMode": content["compatibility_mode"],
                **{legacy: content[key] for key, legacy in CONTENT_FIELDS.items() if key in content}}
