"""Shared customer search helpers for the quotation and PI tabs."""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from utils.text_utils import make_short_code


# Fuma stores the document code in ``customstr2`` and the customer abbreviation
# in ``custShortName``.  Both are searchable, but only the abbreviation is used
# in generated document numbers (see ``customer_document_code``).
_SHORT_CODE_KEYS = (
    "short_code",
    "shortCode",
    "customstr2",
    "simple_code",
    "simpleCode",
    "customer_code",
    "customerCode",
    "custShort",
    "custAbbr",
    "custAbbreviation",
    "abbreviation",
    "abbr",
)
_SHORT_NAME_KEYS = (
    "short_name",
    "shortName",
    "custShortName",
    "cust_short_name",
    "customer_short_name",
    "customerShortName",
)
_BILL_CODE_KEYS = ("bill_code", "billCode")
_KEY_ID_KEYS = ("customer_key_id", "customerKeyId", "key_id", "keyId")


def _text(value: Any) -> str:
    return str(value or "").strip().casefold()


def _compact(value: Any) -> str:
    """Normalize harmless separators so ``ABC-01`` can find ``ABC01``."""
    return re.sub(r"[\s\-_./\\]+", "", _text(value))


def customer_search_identifiers(client: Mapping[str, Any] | None) -> list[str]:
    """Return company name and all supported customer identifiers.

    The raw Fuma payload is checked as a compatibility fallback because old
    synchronized records may not have promoted ``custShortName`` into the
    local ``short_code`` field yet.
    """
    if not isinstance(client, Mapping):
        return []

    values: list[str] = []
    seen: set[str] = set()

    def add(value: Any) -> None:
        value = _text(value)
        if value and value not in seen:
            seen.add(value)
            values.append(value)

    add(client.get("company_name"))
    # A common Fuma convention is ``(ABC)Company Name``. The parenthetical
    # abbreviation is the CRM short code even when the dedicated field was
    # not included in an older export.
    company_name = str(client.get("company_name") or "").strip()
    prefix_match = re.match(r"^[\(（]\s*([A-Za-z0-9][A-Za-z0-9 _.-]{0,30})\s*[\)）]", company_name)
    if prefix_match:
        add(prefix_match.group(1))
    for key in (*_SHORT_CODE_KEYS, *_SHORT_NAME_KEYS, *_BILL_CODE_KEYS, *_KEY_ID_KEYS):
        add(client.get(key))

    raw = client.get("raw")
    if isinstance(raw, Mapping):
        for key in (*_SHORT_CODE_KEYS, *_SHORT_NAME_KEYS, *_BILL_CODE_KEYS, *_KEY_ID_KEYS):
            add(raw.get(key))
        convert = raw.get("_convert")
        if isinstance(convert, Mapping):
            for key in (*_SHORT_CODE_KEYS, *_SHORT_NAME_KEYS, *_BILL_CODE_KEYS, *_KEY_ID_KEYS):
                add(convert.get(key))

    # Some legacy records only contain the company name. Preserve the same
    # generated abbreviation used when records are synchronized/imported.
    add(make_short_code(client.get("company_name") or ""))
    return values


def customer_document_code(client: Mapping[str, Any] | None) -> str:
    """Return the short customer code used in quotation/PI numbers.

    Order confirmed by the business (2026-12-07):

    1. the customer short name the salesperson maintains in Fuma
       (``short_name`` / ``custShortName``);
    2. a code derived from the company name by word count
       (``utils.text_utils.make_short_code``);
    3. the bill code / Fuma id as a last legacy resort.

    Fuma's "customer code" (``customstr2`` / ``short_code``) is deliberately
    NOT used here any more: it produced a second, unrelated suffix for the same
    customer (``NV`` next to ``NuVision``) and is only kept for searching.
    """
    if not isinstance(client, Mapping):
        return ""

    raw = client.get("raw")
    raw_mapping = raw if isinstance(raw, Mapping) else {}
    raw_convert = raw_mapping.get("_convert")
    raw_convert = raw_convert if isinstance(raw_convert, Mapping) else {}

    sources = (client, raw_mapping, raw_convert)
    for source in sources:
        for key in _SHORT_NAME_KEYS:
            value = str(source.get(key) or "").strip()
            if value:
                return value

    # No maintained short name: derive a readable, predictable code from the
    # company name.  Internal Fumamx ids are only a final legacy fallback and
    # must not mask this name-based value.
    generated = make_short_code(client.get("company_name") or "")
    if generated:
        return generated

    for source in sources:
        for key in (*_BILL_CODE_KEYS, *_KEY_ID_KEYS):
            value = str(source.get(key) or "").strip()
            if value:
                return value

    return ""


def search_clients(clients: Iterable[Mapping[str, Any]], query: Any) -> list[Mapping[str, Any]]:
    """Search clients by name, short code, bill code, or Fuma key id.

    Exact matches rank ahead of prefix matches, which rank ahead of substring
    matches. Matching is case-insensitive and ignores common separators.
    """
    rows = [client for client in clients if isinstance(client, Mapping)]
    q = _text(query)
    if not q:
        return rows
    compact_q = _compact(q)

    scored = []
    for client in rows:
        identifiers = customer_search_identifiers(client)
        if not identifiers:
            continue
        score = None
        for value in identifiers:
            compact_value = _compact(value)
            if value == q or (compact_q and compact_value == compact_q):
                score = 0
                break
            if value.startswith(q) or (compact_q and compact_value.startswith(compact_q)):
                score = min(score if score is not None else 99, 1)
            elif q in value or (compact_q and compact_q in compact_value):
                score = min(score if score is not None else 99, 2)
        if score is None:
            continue
        name = _text(client.get("company_name"))
        code = identifiers[1] if len(identifiers) > 1 else ""
        scored.append((score, code, name, client))

    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in scored]
