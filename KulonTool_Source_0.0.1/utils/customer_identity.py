"""Stable customer identity helpers shared by local data and business APIs."""

from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Any, Dict, Iterable, Mapping, MutableMapping, Optional, Tuple


# This namespace is part of the persisted customer-id contract. Never change it.
CUSTOMER_ID_NAMESPACE = uuid.UUID("76de4084-6321-54b1-a68c-7be3a6f4e594")


class CustomerIdentityConflict(ValueError):
    """Raised when a merge would combine two explicitly different customers."""


_COMPANY_SUFFIX_TOKENS = {
    "ag", "bv", "co", "company", "corp", "corporation", "gmbh", "inc",
    "incorporated", "limited", "llc", "ltd", "plc", "pte", "pty", "sa",
    "sarl", "spa",
}


def normalize_external_identifier(value: Any) -> str:
    """Return the canonical form used as UUID5 input for external identifiers."""

    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    return re.sub(r"\s+", " ", text).casefold()


def normalize_customer_id(value: Any) -> str:
    """Return a valid persisted UUID string unchanged apart from outer spaces."""

    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = uuid.UUID(text)
    except (ValueError, AttributeError, TypeError):
        return ""
    if parsed.int == 0:
        return ""
    return text


def customer_ids_equal(left: Any, right: Any) -> bool:
    """Compare two valid UUIDs without depending on their textual casing."""

    left_id = normalize_customer_id(left)
    right_id = normalize_customer_id(right)
    if not left_id or not right_id:
        return False
    return uuid.UUID(left_id) == uuid.UUID(right_id)


def customer_names_compatible(left: Any, right: Any) -> bool:
    """Return whether two names are similar enough for identity fallback."""

    left_name = normalize_external_identifier(left)
    right_name = normalize_external_identifier(right)
    if not left_name or not right_name:
        return False
    if left_name == right_name:
        return True

    def significant_tokens(value: str) -> set[str]:
        return {
            token
            for token in re.findall(r"\w+", value)
            if len(token) >= 2 and token not in _COMPANY_SUFFIX_TOKENS
        }

    left_tokens = significant_tokens(left_name)
    right_tokens = significant_tokens(right_name)
    if not left_tokens or not right_tokens:
        return False
    return left_tokens <= right_tokens or right_tokens <= left_tokens


def customer_records_compatible(
    left: Mapping[str, Any], right: Mapping[str, Any]
) -> bool:
    """Conservatively validate a fallback match between customer records."""

    return customer_names_compatible(
        left.get("company_name"), right.get("company_name")
    )


def disambiguated_customer_id(
    customer: Mapping[str, Any], *, company_identity: Any = ""
) -> str:
    """Create a stable ID when a non-unique Fuma identifier collides."""

    bill_code = normalize_external_identifier(customer.get("bill_code"))
    key_id = normalize_external_identifier(customer.get("customer_key_id"))
    company_name = normalize_external_identifier(
        company_identity or customer.get("company_name")
    )
    source = f"bill:{bill_code}" if bill_code else f"key:{key_id}"
    return str(uuid.uuid5(
        CUSTOMER_ID_NAMESPACE,
        f"fuma:disambiguated:{source}:company:{company_name}",
    ))


def resolve_order_customer_id(order: Mapping[str, Any], clients: Iterable[Mapping[str, Any]]) -> str:
    """Resolve a document buyer to a stable local customer id.

    New documents carry the id directly. Legacy documents may be resolved by
    an exact company-name match only when that match is unique; ambiguous or
    unknown names deliberately remain unlinked instead of being merged.
    """

    if not isinstance(order, Mapping):
        return ""
    buyer = order.get("buyer") or {}
    direct_id = normalize_customer_id(buyer.get("customer_id")) if isinstance(buyer, Mapping) else ""
    if direct_id:
        return direct_id
    if not isinstance(buyer, Mapping):
        return ""
    company_name = normalize_external_identifier(buyer.get("company_name"))
    if not company_name:
        return ""
    matches = {
        normalize_customer_id(client.get("customer_id"))
        for client in clients or []
        if isinstance(client, Mapping)
        and normalize_external_identifier(client.get("company_name")) == company_name
        and normalize_customer_id(client.get("customer_id"))
    }
    return next(iter(matches)) if len(matches) == 1 else ""


def fuma_customer_id(*, bill_code: Any = "", customer_key_id: Any = "") -> str:
    """Build a stable UUID5 for a Fuma customer, preferring ``bill_code``."""

    normalized_bill_code = normalize_external_identifier(bill_code)
    if normalized_bill_code:
        identity_key = f"fuma:bill_code:{normalized_bill_code}"
    else:
        normalized_key_id = normalize_external_identifier(customer_key_id)
        if not normalized_key_id:
            return ""
        identity_key = f"fuma:customer_key_id:{normalized_key_id}"
    return str(uuid.uuid5(CUSTOMER_ID_NAMESPACE, identity_key))


def migration_customer_id(customer: Mapping[str, Any]) -> str:
    """Create a deterministic ID for a pre-identity local customer record.

    Legacy local records only have a name that survives normalization. The name
    is therefore used once as a migration seed; after persistence, callers must
    retain ``customer_id`` and must not recalculate identity after a rename.
    """

    company_name = normalize_external_identifier(customer.get("company_name"))
    if not company_name:
        raise ValueError("company_name is required for legacy customer migration")
    return str(uuid.uuid5(CUSTOMER_ID_NAMESPACE, f"legacy-local:{company_name}"))


def new_local_customer_id() -> str:
    """Create the persistent identity for a newly created local/Alibaba customer."""

    return str(uuid.uuid4())


def ensure_customer_id(
    customer: MutableMapping[str, Any],
    *,
    mode: str,
) -> str:
    """Preserve or assign ``customer_id`` according to an explicit lifecycle mode.

    ``migration`` deterministically upgrades an existing legacy local record.
    ``create`` gives a genuinely new local/Alibaba customer a UUID4. Fuma-backed
    records use their deterministic UUID5 in either mode.
    """

    existing_id = normalize_customer_id(customer.get("customer_id"))
    if existing_id:
        customer["customer_id"] = existing_id
        return existing_id

    generated_id = fuma_customer_id(
        bill_code=customer.get("bill_code") or customer.get("billCode"),
        customer_key_id=customer.get("customer_key_id") or customer.get("customerKeyId"),
    )
    if not generated_id:
        if mode == "migration":
            generated_id = migration_customer_id(customer)
        elif mode == "create":
            generated_id = new_local_customer_id()
        else:
            raise ValueError(f"unsupported customer identity mode: {mode}")

    customer["customer_id"] = generated_id
    return generated_id


def merge_customer_records(
    existing: Mapping[str, Any],
    incoming: Mapping[str, Any],
    *,
    mode: str = "migration",
    overwrite_nonempty: bool = False,
) -> Dict[str, Any]:
    """Merge records while preserving identity and rejecting explicit conflicts."""

    existing_id = normalize_customer_id(existing.get("customer_id"))
    incoming_id = normalize_customer_id(incoming.get("customer_id"))
    if existing_id and incoming_id and not customer_ids_equal(existing_id, incoming_id):
        raise CustomerIdentityConflict(
            f"customer_id conflict: {existing_id} != {incoming_id}"
        )

    merged: Dict[str, Any] = dict(existing)
    for key, value in incoming.items():
        if key == "customer_id":
            continue
        if value in (None, ""):
            continue
        if overwrite_nonempty or not merged.get(key):
            merged[key] = value

    if existing_id:
        merged["customer_id"] = existing_id
    elif incoming_id:
        merged["customer_id"] = incoming_id
    else:
        merged.pop("customer_id", None)
    ensure_customer_id(merged, mode=mode)
    return merged


def find_identity_match(
    customer: Mapping[str, Any],
    *,
    customer_id_index: Mapping[str, int],
    bill_code_index: Mapping[str, int],
    customer_key_id_index: Mapping[str, int],
) -> Optional[int]:
    """Find an existing record using stable identity, never company name."""

    customer_id = normalize_customer_id(customer.get("customer_id"))
    if customer_id:
        canonical_id = str(uuid.UUID(customer_id))
        if canonical_id in customer_id_index:
            return customer_id_index[canonical_id]

    bill_code = normalize_external_identifier(customer.get("bill_code"))
    if bill_code:
        # Fuma customer_key_id is not globally unique. When a bill code is
        # present it is the authoritative external identity, so a miss must
        # remain a miss instead of falling through and merging another client.
        return bill_code_index.get(bill_code)

    customer_key_id = normalize_external_identifier(customer.get("customer_key_id"))
    if customer_key_id and customer_key_id in customer_key_id_index:
        return customer_key_id_index[customer_key_id]
    return None


def upsert_customer_collection(
    clients: Iterable[Mapping[str, Any]],
    incoming: Mapping[str, Any],
    *,
    original_name: str = "",
    bill_code: str = "",
) -> Tuple[list[Dict[str, Any]], Dict[str, Any]]:
    """Upsert by stable identity with a narrow legacy-name compatibility path."""

    rows = [dict(row) for row in clients if isinstance(row, Mapping)]
    candidate = dict(incoming)
    if bill_code and not candidate.get("bill_code"):
        candidate["bill_code"] = bill_code

    candidate_id = normalize_customer_id(candidate.get("customer_id"))
    candidate_bill = normalize_external_identifier(candidate.get("bill_code"))
    candidate_key = normalize_external_identifier(candidate.get("customer_key_id"))

    matches: list[int] = []
    if candidate_id:
        matches = [
            index
            for index, row in enumerate(rows)
            if customer_ids_equal(row.get("customer_id"), candidate_id)
        ]
    if not matches and candidate_bill:
        matches = [
            index
            for index, row in enumerate(rows)
            if normalize_external_identifier(row.get("bill_code")) == candidate_bill
            and not (
                candidate_id
                and normalize_customer_id(row.get("customer_id"))
                and not customer_ids_equal(row.get("customer_id"), candidate_id)
            )
            and customer_records_compatible(row, candidate)
        ]
    elif not matches and candidate_key:
        matches = [
            index
            for index, row in enumerate(rows)
            if not normalize_external_identifier(row.get("bill_code"))
            and not (
                candidate_id
                and normalize_customer_id(row.get("customer_id"))
                and not customer_ids_equal(row.get("customer_id"), candidate_id)
            )
            and normalize_external_identifier(row.get("customer_key_id")) == candidate_key
            and customer_records_compatible(row, candidate)
        ]
    if not matches and not candidate_id and not candidate_bill and not candidate_key:
        names = {
            normalize_external_identifier(candidate.get("company_name")),
            normalize_external_identifier(original_name),
        } - {""}
        matches = [
            index
            for index, row in enumerate(rows)
            if normalize_external_identifier(row.get("company_name")) in names
        ]

    if len(matches) > 1:
        raise CustomerIdentityConflict("ambiguous customer identity")
    if matches:
        index = matches[0]
        saved = merge_customer_records(
            rows[index], candidate, mode="migration", overwrite_nonempty=True
        )
        rows[index] = saved
    else:
        saved = candidate
        collision = any(
            (
                candidate_bill
                and normalize_external_identifier(row.get("bill_code")) == candidate_bill
            )
            or (
                not candidate_bill
                and candidate_key
                and not normalize_external_identifier(row.get("bill_code"))
                and normalize_external_identifier(row.get("customer_key_id")) == candidate_key
            )
            for row in rows
        )
        if collision and not candidate_id:
            saved["customer_id"] = disambiguated_customer_id(saved)
        ensure_customer_id(saved, mode="create")
        rows.append(saved)
    return rows, saved
