"""Explicit server-maintained signature bindings; no inferred or first-row fallback."""
import json
from pathlib import Path

from .domain import EmailError, require


class JsonSignatureBindings:
    def __init__(self, path: Path):
        self.path = path

    def __call__(self):
        try:
            document = json.loads(self.path.read_bytes().decode('utf-8-sig'))
            require(isinstance(document, dict) and set(document) == {'contract_version', 'mappings'}
                    and document['contract_version'] == 'signature-bindings-v1', '签名映射格式无效', 'FORBIDDEN')
            mappings = document['mappings']
            require(isinstance(mappings, dict) and len(mappings) <= 1000, '签名映射格式无效', 'FORBIDDEN')
            for key, row in mappings.items():
                require(isinstance(key, str) and key and key == key.strip().casefold()
                        and isinstance(row, dict) and set(row) == {'compiler_key', 'verified_email'}
                        and all(isinstance(value, str) and value and value == value.strip() for value in row.values()),
                        '签名映射格式无效', 'FORBIDDEN')
            return mappings
        except EmailError:
            raise
        except (OSError, ValueError, TypeError):
            raise EmailError('FORBIDDEN', '签名映射不可用；未回退默认业务员') from None
