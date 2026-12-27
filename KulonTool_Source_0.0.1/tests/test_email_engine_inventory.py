import ast
import hashlib
import json
from pathlib import Path
import re
import unittest

from modules.email.vendor.registry import TEMPLATE_IDS, SIGNATURE_KEYS, SIGNATURE_EMAILS
from tools.import_email_engine import FILES, ADAPTED_FILES, CUSTOMIZED_FILES


class EmailInventoryTests(unittest.TestCase):
    def test_whitelist_and_recorded_snapshot_hashes(self):
        vendor = Path(__file__).resolve().parents[1] / "modules" / "email" / "vendor"
        rows = re.findall(r'\| core/([^ |]+) \| ([0-9a-f]{64}) \| ([0-9a-f]{64}) \|',
                          (vendor / "README.md").read_text(encoding="utf-8"))
        self.assertEqual({name for name, _, _ in rows}, set(FILES))
        self.assertEqual({p.name for p in (vendor / "core").iterdir()}, set(FILES))
        for name, source_hash, snapshot_hash in rows:
            self.assertEqual(hashlib.sha256((vendor / "core" / name).read_bytes()).hexdigest(), snapshot_hash)
            self.assertEqual(source_hash == snapshot_hash, name not in ADAPTED_FILES | CUSTOMIZED_FILES)

    def test_registry_matches_actual_js_metadata(self):
        core = Path(__file__).resolve().parents[1] / "modules" / "email" / "vendor" / "core"
        templates = re.findall(r"\bid:\s*'([^']+)'", (core / "templates.js").read_text(encoding="utf-8-sig"))
        signatures = re.findall(r'"key":\s*"([^\"]+)"', (core / "salespeople.js").read_text(encoding="utf-8-sig"))
        self.assertEqual(set(templates), TEMPLATE_IDS)
        self.assertEqual(len(TEMPLATE_IDS), 17)
        self.assertEqual(set(signatures), SIGNATURE_KEYS)
        people, _ = json.JSONDecoder().raw_decode((core / 'salespeople.js').read_text(encoding='utf-8-sig').split(
            'export const salespeople = ', 1)[1].lstrip())
        self.assertEqual({person['key']: person['email'] for person in people}, SIGNATURE_EMAILS)

    def test_python_email_rules_have_no_gui_or_storage_imports(self):
        root = Path(__file__).resolve().parents[1] / "modules" / "email"
        for name in ("domain.py", "application.py"):
            tree = ast.parse((root / name).read_text(encoding="utf-8"))
            imports = {node.module.split(".")[0] for node in ast.walk(tree)
                       if isinstance(node, ast.ImportFrom) and node.module}
            imports.update(alias.name.split(".")[0] for node in ast.walk(tree)
                           if isinstance(node, ast.Import) for alias in node.names)
            self.assertFalse(imports & {"tkinter", "PySide6", "requests", "pathlib", "os", "socket", "subprocess"})

    def test_frozen_layout_assets_match_recorded_hashes(self):
        web = Path(__file__).resolve().parents[1] / "modules" / "email" / "web"
        snapshot = (web / 'SOURCE.md').read_text(encoding='utf-8').split('| 副本 | SHA256 |')[1]
        rows = re.findall(r'\| ([^ |]+) \| ([0-9a-f]{64}) \|', snapshot)
        self.assertEqual(len(rows), 4)
        for name, digest in rows:
            self.assertEqual(hashlib.sha256((web / name).read_bytes()).hexdigest(), digest)
