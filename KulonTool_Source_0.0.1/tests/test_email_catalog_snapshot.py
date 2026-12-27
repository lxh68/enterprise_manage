import json
from pathlib import Path
import tempfile
import unittest

from modules.email.catalog import CatalogSnapshot, JsonEmailCatalog
from modules.email.domain import EmailError
from modules.email.signatures import JsonSignatureBindings
from modules.product_catalog.domain import ProductIdentity


class EmailCatalogSnapshotTests(unittest.TestCase):
    def records(self):
        return [{'brand': brand, 'model': 'SAME-24', 'price': None, 'currency': 'USD',
                 'source': {'id': 'synthetic', 'date': '2026-10-28', 'version': 'v1'}}
                for brand in ('MEANWELL', 'OTHER')]

    def raw(self, rows):
        return json.dumps({'contract_version': 'catalog-v1', 'products': rows}).encode()

    def test_shared_snapshot_keeps_other_brand_and_does_not_return_mutable_references(self):
        snapshot = CatalogSnapshot(self.raw(self.records()))
        row = snapshot.get_product(ProductIdentity('OTHER', 'SAME-24'), version=snapshot.version)
        row['source']['version'] = 'mutated'
        self.assertEqual(snapshot.get_product(ProductIdentity('OTHER', 'SAME-24'), version=snapshot.version)['source']['version'], 'v1')
        self.assertEqual(snapshot.search()['total'], 1)  # Current branded templates only.
        with self.assertRaises(EmailError):
            snapshot.require_version('stale')

    def test_missing_brand_provenance_and_duplicate_identity_are_rejected(self):
        for field in ('brand', 'source'):
            rows = self.records()
            del rows[0][field]
            with self.assertRaises(EmailError):
                CatalogSnapshot(self.raw(rows))
        rows = self.records()
        rows.append(rows[0])
        with self.assertRaises(EmailError):
            CatalogSnapshot(self.raw(rows))

    def test_file_adapter_updates_version_without_writing_or_falling_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'projection.json'
            raw = self.raw(self.records())
            path.write_bytes(raw)
            loader = JsonEmailCatalog(path)
            first = loader()
            self.assertEqual(path.read_bytes(), raw)
            rows = self.records()
            rows[0]['source']['version'] = 'v2'
            path.write_bytes(self.raw(rows))
            self.assertNotEqual(first.version, loader().version)
            path.write_text('invalid')
            with self.assertRaises(EmailError):
                loader()

    def test_signature_loader_requires_an_explicit_valid_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'bindings.json'
            loader = JsonSignatureBindings(path)
            with self.assertRaises(EmailError):
                loader()
            path.write_text(json.dumps({'contract_version': 'signature-bindings-v1', 'mappings': {}}))
            self.assertEqual(loader(), {})
            path.write_text(json.dumps({'contract_version': 'signature-bindings-v1', 'mappings': {'Name ': {'compiler_key': 'Brown', 'verified_email': 'fixture@example.invalid'}}}))
            with self.assertRaises(EmailError):
                loader()
