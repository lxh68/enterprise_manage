"""Catalog identities and report values. No GUI, file or network dependencies."""

from dataclasses import dataclass
from typing import Any

CONTRACT_VERSION = "catalog-association-v1"


def normalize_identity_part(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("brand and model must be non-empty strings")
    return value.strip().upper()


@dataclass(frozen=True, order=True)
class ProductIdentity:
    brand: str
    model: str

    @classmethod
    def from_record(cls, record: dict, default_brand: str):
        # An explicitly invalid brand is not silently replaced by a default.
        return cls(normalize_identity_part(record.get("brand", default_brand)),
                   normalize_identity_part(record.get("model")))


def image_scope(image_source: str) -> str:
    return {"exact_model_manifest": "model", "base_model_asset": "series",
            "template_series_asset": "series"}.get(image_source, "unknown")


@dataclass(frozen=True)
class SourceDocument:
    source_id: str
    path: str
    sha256: str
    source_date: str
    data: Any


@dataclass
class AssociationReport:
    counts: dict
    associations: dict[str, list[dict]]
    reviews: list[dict]
    assets: list[dict]
