"""Strict email request contract, independent of GUI and storage."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
from urllib.parse import urlsplit

from modules.product_catalog.domain import ProductIdentity

CONTRACT_VERSION = "email-v1"
MAX_REQUEST_BYTES = 2 * 1024 * 1024


class EmailError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def require(condition, message, code="VALIDATION"):
    if not condition:
        raise EmailError(code, message)


def text(value, name, limit=12000):
    require(isinstance(value, str) and len(value) <= limit, f"invalid {name}")
    return value.strip()


def price(value):
    if value is None:
        return None
    require(not isinstance(value, bool) and isinstance(value, (str, int, float, Decimal)), "invalid price")
    require(str(value).strip() != "", "blank price is invalid; use null for quote on request")
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise EmailError("VALIDATION", "invalid price") from None
    require(result.is_finite() and 0 < result <= Decimal("1000000000"), "invalid price")
    return result


CONTENT_FIELDS = {"subject": "subject", "next_step": "nextStep", "intro": "intro",
                  "fit_reason": "fitReason", "closing": "closing", "scenarios_text": "scenariosText",
                  "hero_title": "heroTitle", "hero_highlight": "heroHighlight",
                  "hero_description": "heroDescription", "cta_label": "ctaLabel", "cta_url": "ctaUrl"}


@dataclass(frozen=True)
class Selection:
    identity: ProductIdentity
    has_override: bool
    override: Decimal | None
    highlights: tuple[str, ...] | None = None
    description: str | None = None


@dataclass(frozen=True)
class EmailRequest:
    catalog_version: str
    template_id: str
    salesperson_id: str
    products: tuple[Selection, ...]
    content: dict
    format: str

    @classmethod
    def from_bytes(cls, raw: bytes):
        require(isinstance(raw, bytes) and len(raw) <= MAX_REQUEST_BYTES, "request exceeds byte limit")
        try:
            payload = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant,
                                 object_pairs_hook=_unique_keys)
        except (ValueError, UnicodeError, RecursionError):
            raise EmailError("VALIDATION", "invalid JSON") from None
        return cls.from_payload(payload)

    @classmethod
    def from_payload(cls, payload):
        require(isinstance(payload, dict), "request must be an object")
        allowed = {"contract_version", "catalog_version", "template_id", "salesperson_id", "products", "content", "format"}
        require(set(payload) == allowed, "unexpected or missing request fields")
        require(payload["contract_version"] == CONTRACT_VERSION, "unsupported contract")
        ids = [text(payload[key], key, 200) for key in ("catalog_version", "template_id", "salesperson_id")]
        require(all(ids), "identifiers are required")
        rows = payload["products"]
        require(isinstance(rows, list) and len(rows) <= 8, "select at most eight products")
        selections = []
        for row in rows:
            require(isinstance(row, dict) and {"brand", "model"} <= set(row)
                    and set(row) <= {"brand", "model", "unit_price_override", "highlights_override", "description_override"}, "invalid product fields")
            try:
                identity = ProductIdentity.from_record(row, "")
            except ValueError:
                raise EmailError("VALIDATION", "explicit brand and full model are required") from None
            highlights = row.get("highlights_override")
            if "highlights_override" in row:
                require(isinstance(highlights, list) and len(highlights) <= 6, "at most six marketing highlights")
                highlights = tuple(text(value, "highlight", 1000) for value in highlights)
            selections.append(Selection(identity, "unit_price_override" in row,
                                        price(row["unit_price_override"]) if "unit_price_override" in row else None,
                                        highlights, text(row['description_override'], 'product description', 2000)
                                        if 'description_override' in row else None))
        require(len({s.identity for s in selections}) == len(selections), "duplicate product")
        content = payload["content"]
        require(isinstance(content, dict) and set(content) <= set(CONTENT_FIELDS) | {"client", "compatibility_mode"}, "invalid content fields")
        normalized = {key: text(value, key) for key, value in content.items() if key in CONTENT_FIELDS}
        if "subject" in normalized:
            require(not any(c in normalized["subject"] for c in "\r\n"), "subject must be one line")
        if normalized.get("cta_url"):
            try:
                url = urlsplit(normalized["cta_url"])
            except ValueError:
                raise EmailError("VALIDATION", "invalid CTA URL") from None
            require(url.scheme.lower() in {"https", "mailto"} and bool(url.path or url.netloc)
                    and not url.username and not url.password, "invalid CTA URL")
        compatibility = content.get("compatibility_mode", False)
        require(isinstance(compatibility, bool), "compatibility_mode must be boolean")
        normalized["compatibility_mode"] = compatibility
        client = content.get("client", {})
        require(isinstance(client, dict) and set(client) <= {"company", "contact", "market", "previous_contact_count"}, "invalid client")
        normalized["client"] = {key: text(value, key, 1000) for key, value in client.items()
                                if key != "previous_contact_count"}
        count = client.get("previous_contact_count", 0)
        require(type(count) is int and 0 <= count <= 100000, "invalid contact count")
        normalized["client"]["previousContactCount"] = count
        require(payload["format"] in ("preview", "html", "png", "eml"), "invalid format")
        return cls(*ids, tuple(selections), normalized, payload["format"])


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")
