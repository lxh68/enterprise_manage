import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class DeliveryIsolationTests(unittest.TestCase):
    def test_default_paths_use_t_drive_and_do_not_fallback_to_localappdata(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            environment = os.environ.copy()
            environment.pop("KULONTOOL_DATA_DIR", None)
            environment.pop("KULONTOOL_BUSINESS_ROOT", None)
            environment["LOCALAPPDATA"] = temporary_directory
            script = """
import json
import config
from core import auth

print(json.dumps({
    "local_user_dir": config.LOCAL_USER_DIR,
    "data_dir": config.DATA_DIR,
    "business_root": config.get_business_files_root(),
    "users_file": auth.USERS_FILE,
    "available": config.is_shared_data_available(),
}))
"""
            completed = subprocess.run(
                [sys.executable, "-c", script],
                cwd=PROJECT_ROOT,
                env=environment,
                capture_output=True,
                text=True,
                check=True,
            )
            values = json.loads(completed.stdout)
            expected_root = Path(temporary_directory) / "KulonToolDelivery"
            self.assertEqual(Path(values["local_user_dir"]), expected_root)
            self.assertTrue(str(values["data_dir"]).upper().startswith("T:"))
            self.assertTrue(str(values["business_root"]).upper().startswith("T:"))
            self.assertTrue(str(values["users_file"]).upper().startswith("T:"))
            self.assertEqual(
                values["available"],
                os.path.isdir("T:\\"),
            )
            self.assertFalse(str(values["data_dir"]).startswith(str(expected_root)))

    def test_storage_bootstrap_does_not_create_business_data_files(self):
        from ui import main_window

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            data_dir = root / "data"
            bundled_index = root / "bundled_model_index.json"
            bundled_products = root / "bundled_products_backen.json"
            bundled_index.write_text('{"public-model": {}}', encoding="utf-8")
            bundled_products.write_text(
                json.dumps(
                    {
                        "products": [
                            {
                                "name": "TEST-MODEL",
                                "packing": "1Kg;2pcs/2Kg/0.003CBM",
                                "bill_code": "HS-TEST",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            with mock.patch.multiple(
                main_window,
                DATA_DIR=str(data_dir),
                CONFIG_FILE=str(data_dir / "config.json"),
                MODEL_INDEX_FILE=str(root / "model_index.json"),
                BUNDLED_MODEL_INDEX_FILE=str(bundled_index),
                PRODUCTS_BACKEN_FILE=str(data_dir / "products_backen.json"),
                BUNDLED_PRODUCTS_BACKEN_FILE=str(bundled_products),
            ):
                app = object.__new__(main_window.InvoiceApp)
                app._prepare_storage()

            self.assertTrue((data_dir / "config.json").is_file())
            self.assertTrue((root / "model_index.json").is_file())
            products = json.loads((data_dir / "products_backen.json").read_text(encoding="utf-8"))
            self.assertEqual(products["products"][0]["name"], "TEST-MODEL")
            for name in (
                "clients.json",
                "products.json",
                "order.json",
                "quotations.json",
                "cipl_records.json",
            ):
                self.assertFalse((data_dir / name).exists(), name)


if __name__ == "__main__":
    unittest.main()
