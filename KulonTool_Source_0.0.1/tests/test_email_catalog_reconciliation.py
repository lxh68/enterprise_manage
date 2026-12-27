import ast
import copy
import csv
import json
import tempfile
import unittest
from pathlib import Path

from modules.product_catalog.application import reconcile
from modules.product_catalog.domain import ProductIdentity, SourceDocument, image_scope
from tools.reconcile_email_catalog import run


class MemorySource:
    def __init__(self, official, email, pages):
        self.data = {"official_models": official, "email_products": {"products": email},
                     "official_catalog": {"products": pages}}

    def load(self, source_id):
        return SourceDocument(source_id, "synthetic", "synthetic", "2026-10-16", self.data[source_id])


class CatalogAssociationTests(unittest.TestCase):
    def source(self, official=None, email=None, pages=None):
        return MemorySource(
            official if official is not None else [{"model": " RSP-100-24 ", "products": ["RSP-100"]}],
            email if email is not None else [{"model": "rsp-100-24", "price": None, "quoteDate": "2026-08-03"}],
            pages if pages is not None else [{"product": "RSP-100", "explicitModels": ["RSP-100-24"],
                                             "imageUrls": ["https://example.invalid/series.png"],
                                             "specificationUrl": "https://example.invalid/series.pdf"}])

    def test_trim_case_matches_without_mutating_sources(self):
        source = self.source()
        before = copy.deepcopy(source.data)
        report = reconcile(source, "MEANWELL")
        self.assertEqual(report.counts["matched"], 1)
        self.assertEqual(report.associations["matched"][0]["email_quote_dates"], ["2026-08-03"])
        self.assertEqual(source.data, before)

    def test_suffix_punctuation_and_internal_spaces_are_distinct(self):
        source = self.source(email=[{"model": "RSP-100-24A"}, {"model": "RSP100-24"},
                                    {"model": "RSP-100 -24"}])
        report = reconcile(source, "MEANWELL")
        self.assertEqual(report.counts["matched"], 0)
        self.assertEqual(report.counts["email_only"], 3)

    def test_same_model_different_brand_does_not_match(self):
        report = reconcile(self.source(email=[{"model": "RSP-100-24", "brand": "OTHER"}]), "MEANWELL")
        self.assertEqual(report.counts["matched"], 0)

    def test_missing_or_invalid_identity_is_reviewed(self):
        report = reconcile(self.source(email=[{"model": None}, {"model": 24},
                                             {"model": "X", "brand": ""}]), "MEANWELL")
        self.assertEqual(report.counts["email_unique"], 0)
        self.assertEqual([r["code"] for r in report.reviews], ["invalid_identity"] * 3)

    def test_duplicate_prices_are_not_silently_resolved(self):
        report = reconcile(self.source(email=[{"model": "RSP-100-24", "price": 1},
                                             {"model": "rsp-100-24", "price": 2}]), "MEANWELL")
        self.assertEqual(report.associations["matched"][0]["email_indexes"], [0, 1])
        conflicts = [r for r in report.reviews if r["code"] == "duplicate_field_conflict"]
        self.assertEqual(len(conflicts), 1)
        self.assertIn("price", conflicts[0]["detail"])
        self.assertNotIn('"price": 2', json.dumps(conflicts))

    def test_multiple_and_unresolved_pages_are_reported(self):
        source = self.source(official=[{"model": "RSP-100-24", "products": ["RSP-100", "MISSING"]}])
        codes = {r["code"] for r in reconcile(source, "MEANWELL").reviews}
        self.assertEqual(codes, {"multiple_page_references", "unresolved_page_reference"})

    def test_catalog_disagreement_and_duplicate_pages_are_reported(self):
        page = {"product": "RSP-100", "explicitModels": ["RSP-100-12"]}
        codes = {r["code"] for r in reconcile(self.source(pages=[page, page]), "MEANWELL").reviews}
        self.assertEqual(codes, {"duplicate_page_identity", "page_model_disagreement"})

    def test_series_assets_and_model_reports_have_explicit_scope(self):
        source = self.source(official=[{"model": "RSP-100-24", "products": ["RSP-100"],
                                       "reportUrls": ["https://example.invalid/report.pdf"]}])
        report = reconcile(source, "MEANWELL")
        self.assertEqual({a["scope"] for a in report.assets if a["kind"] != "report"}, {"series"})
        self.assertEqual([a["scope"] for a in report.assets if a["kind"] == "report"], ["model"])
        self.assertEqual(image_scope("unrecognized"), "unknown")

    def test_malformed_top_level_fails_closed(self):
        source = self.source()
        source.data["email_products"] = {"products": "wrong"}
        with self.assertRaises(ValueError):
            reconcile(source, "MEANWELL")

    def test_blank_brand_cannot_become_an_implicit_brand(self):
        with self.assertRaises(ValueError):
            ProductIdentity.from_record({"model": "X", "brand": None}, "MEANWELL")

    def test_report_writer_preserves_inputs_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source_dir = root / "source"
            source_dir.mkdir()
            inputs = {}
            for key, value in self.source().data.items():
                path = source_dir / f"{key}.json"
                path.write_text(json.dumps(value), encoding="utf-8")
                inputs[key] = (path, "2026-10-16")
            before = {key: value[0].read_bytes() for key, value in inputs.items()}
            run(inputs, root / "reports", "MEANWELL")
            self.assertEqual(before, {key: value[0].read_bytes() for key, value in inputs.items()})
            self.assertTrue((root / "reports" / "README.md").is_file())
            with self.assertRaises(FileExistsError):
                run(inputs, root / "reports", "MEANWELL")
            with self.assertRaises(ValueError):
                run(inputs, source_dir / "reports", "MEANWELL")

    def test_csv_formula_is_neutralized(self):
        from tools.reconcile_email_catalog import write_csv
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.csv"
            write_csv(path, [{"model": "=HYPERLINK(test)"}], ["model"])
            with path.open(encoding="utf-8-sig", newline="") as handle:
                self.assertEqual(next(csv.DictReader(handle))["model"], "'=HYPERLINK(test)")

    def test_domain_and_application_have_no_gui_or_io_imports(self):
        root = Path(__file__).resolve().parents[1] / "modules" / "product_catalog"
        for name in ("domain.py", "application.py"):
            tree = ast.parse((root / name).read_text(encoding="utf-8"))
            imports = {node.module.split(".")[0] for node in ast.walk(tree)
                       if isinstance(node, ast.ImportFrom) and node.module}
            imports.update(alias.name.split(".")[0] for node in ast.walk(tree)
                           if isinstance(node, ast.Import) for alias in node.names)
            self.assertFalse(imports & {"tkinter", "PySide6", "PyQt6", "requests", "pathlib", "os", "socket"})


if __name__ == "__main__":
    unittest.main()
