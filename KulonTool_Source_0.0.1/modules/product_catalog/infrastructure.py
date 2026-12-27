"""Explicit local JSON inputs; no discovery, HTTP, credentials or source writes."""

import hashlib
import json
from pathlib import Path

from .domain import SourceDocument


class JsonCatalogSource:
    def __init__(self, inputs: dict[str, tuple[Path, str]]):
        self.inputs = inputs
        self.loaded: dict[str, SourceDocument] = {}

    def load(self, source_id: str) -> SourceDocument:
        if source_id not in self.loaded:
            path, source_date = self.inputs[source_id]
            raw = path.read_bytes()
            self.loaded[source_id] = SourceDocument(
                source_id, str(path.resolve()), hashlib.sha256(raw).hexdigest(), source_date,
                json.loads(raw.decode("utf-8-sig")))
        return self.loaded[source_id]
