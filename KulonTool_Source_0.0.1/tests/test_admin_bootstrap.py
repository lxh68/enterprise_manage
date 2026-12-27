import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import auth
from ui import login_window


class AdminBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.users_file = root / "users.json"
        self.operators_file = root / "operators.json"
        self.login_prefs_file = root / "login_prefs.json"
        self.legacy_prefs_file = root / "legacy_login_prefs.json"
        self.original_users_file = auth.USERS_FILE
        self.original_operators_file = auth.OPERATORS_FILE
        self.original_login_prefs_file = login_window._LOGIN_PREFS_FILE
        self.original_legacy_prefs_file = login_window._LEGACY_LOGIN_PREFS_FILE
        auth.USERS_FILE = str(self.users_file)
        auth.OPERATORS_FILE = str(self.operators_file)
        login_window._LOGIN_PREFS_FILE = str(self.login_prefs_file)
        login_window._LEGACY_LOGIN_PREFS_FILE = str(self.legacy_prefs_file)

    def tearDown(self):
        auth.USERS_FILE = self.original_users_file
        auth.OPERATORS_FILE = self.original_operators_file
        login_window._LOGIN_PREFS_FILE = self.original_login_prefs_file
        login_window._LEGACY_LOGIN_PREFS_FILE = self.original_legacy_prefs_file
        self.temporary_directory.cleanup()

    def _read_users(self):
        return json.loads(self.users_file.read_text(encoding="utf-8"))["users"]

    def test_fresh_directory_creates_only_uninitialized_admin(self):
        self.assertTrue(auth.ensure_default_admins())
        self.assertEqual(
            self._read_users(),
            [{
                "username": "Admin",
                "display_name": "Admin",
                "password_hash": "",
                "must_change_password": True,
                "enabled": True,
                "role": "admin",
                "region": "",
                "permissions": ["*"],
                "assigned_operators": [],
            }],
        )
        self.assertTrue(self.operators_file.exists())
        self.assertEqual(
            [operator["username"] for operator in auth.load_operators()],
            [operator["username"] for operator in auth.DEFAULT_OPERATORS],
        )
        self.assertFalse(auth.admin_password_is_initialized())
        user, message = auth.authenticate("Admin", "anything")
        self.assertIsNone(user)
        self.assertIn("先设置", message)

    def test_first_password_is_hashed_and_can_only_be_initialized_once(self):
        auth.ensure_default_admins()
        password = "Private-Setup-Password"
        self.assertEqual(auth.initialize_admin_password(password), (True, "ok"))
        serialized = self.users_file.read_text(encoding="utf-8")
        self.assertNotIn(password, serialized)
        stored = self._read_users()[0]
        self.assertTrue(stored["password_hash"].startswith("pbkdf2:sha256:"))
        self.assertFalse(stored["must_change_password"])
        user, message = auth.authenticate("admin", password)
        self.assertEqual(message, "ok")
        self.assertEqual(user["username"], "Admin")
        self.assertFalse(auth.initialize_admin_password("Another-Password")[0])

    def test_valid_existing_accounts_are_preserved_and_admin_can_add_local_users(self):
        admin = auth._canonical_admin({
            "username": "Admin",
            "password_hash": auth.hash_password("admin-pass"),
            "must_change_password": False,
            "enabled": True,
        })
        existing = auth._canonical_local_user({
            "username": "legacy",
            "display_name": "Legacy",
            "password_hash": auth.hash_password("old-one"),
            "must_change_password": False,
            "enabled": True,
            "role": "salesperson",
        })
        self.users_file.write_text(
            json.dumps({
                "schema_version": auth._LOCAL_USERS_SCHEMA_VERSION,
                "users": [admin, existing],
            }),
            encoding="utf-8",
        )
        Path(str(self.users_file) + ".state").write_text(
            json.dumps({"initialized": True}), encoding="utf-8"
        )
        self.assertTrue(auth.ensure_default_admins())
        self.assertEqual(
            [user["username"] for user in self._read_users()],
            ["Admin", "legacy"],
        )
        self.assertTrue(self._read_users()[0]["password_hash"])
        self.assertEqual(
            auth.add_user("other", "Other", "salesperson", "secret1", []),
            (True, "ok"),
        )
        self.assertEqual(
            [user["username"] for user in auth.load_users()],
            ["Admin", "legacy", "other"],
        )
        user, message = auth.authenticate("other", "secret1")
        self.assertEqual(message, "ok")
        self.assertEqual(user["role"], "salesperson")
        self.assertEqual(auth.add_operator("other", "Other"), (True, "ok"))
        self.assertIsNotNone(auth.get_operator_by_username("other"))
        self.assertEqual(auth.authenticate("other", "secret1")[1], "ok")

    def test_login_preferences_can_remember_a_local_user(self):
        self.login_prefs_file.write_text(
            json.dumps({
                "username": "ygy",
                "password": "plaintext-old-password",
                "remember_password": True,
                "auto_login": True,
            }),
            encoding="utf-8",
        )
        with mock.patch.object(login_window, "delete_password") as delete_password, \
                mock.patch.object(login_window, "store_password") as store_password, \
                mock.patch.object(login_window, "load_password", return_value="plaintext-old-password"):
            prefs = login_window._load_login_prefs()
        self.assertEqual(prefs["username"], "ygy")
        delete_password.assert_not_called()
        self.assertGreaterEqual(store_password.call_count, 1)
        self.assertTrue(all(call.args == ("ygy", "plaintext-old-password")
                            for call in store_password.call_args_list
                            if call.args))
        self.assertEqual(
            json.loads(self.login_prefs_file.read_text(encoding="utf-8")),
            {
                "username": "ygy",
                "remember_password": True,
                "auto_login": True,
            },
        )

    def test_admin_can_manage_local_user_lifecycle(self):
        auth.ensure_default_admins()
        self.assertEqual(auth.initialize_admin_password("Admin-Setup-1"), (True, "ok"))
        self.assertEqual(
            auth.add_user("sales01", "Sales One", "salesperson", "Sales-Old-1", []),
            (True, "ok"),
        )
        self.assertTrue(auth.admin_password_is_initialized())
        user, message = auth.authenticate("sales01", "Sales-Old-1")
        self.assertEqual(message, "ok")
        self.assertEqual(user["display_name"], "Sales One")
        self.assertEqual(
            auth.update_user_profile("sales01", display_name="Sales Updated", region="亚洲区"),
            (True, "ok"),
        )
        self.assertEqual(auth.change_password("sales01", "Sales-New-1"), (True, "ok"))
        self.assertIsNone(auth.authenticate("sales01", "Sales-Old-1")[0])
        self.assertEqual(auth.authenticate("sales01", "Sales-New-1")[1], "ok")
        self.assertEqual(auth.update_user_enabled("sales01", False), (True, "ok"))
        self.assertIn("停用", auth.authenticate("sales01", "Sales-New-1")[1])
        self.assertEqual(auth.update_user_enabled("sales01", True), (True, "ok"))
        self.assertEqual(auth.delete_user("sales01"), (True, "ok"))
        self.assertIsNone(auth.get_user("sales01"))


if __name__ == "__main__":
    unittest.main()
