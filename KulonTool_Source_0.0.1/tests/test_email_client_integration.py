import sys
from types import SimpleNamespace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from ui.email_tab_component import EmailTabComponent
from tools.build_baseline import allowed_source
from tools.email_package_resources import stage


class EmailClientIntegrationTests(unittest.TestCase):
    def test_desktop_assets_survive_committed_source_snapshot(self):
        root = Path(__file__).resolve().parents[1]
        for path in (root / 'modules/email').rglob('*'):
            if path.is_file() and path.suffix in {'.js', '.mjs', '.css', '.html', '.LICENSE'}:
                self.assertTrue(allowed_source(path.relative_to(root).as_posix()), str(path))
        self.assertTrue(allowed_source('service_resources/email/catalog.json'))
        self.assertFalse(allowed_source('service_resources/email/users.json'))
        self.assertFalse(allowed_source('runtime/email/node.exe'))

    def test_artifact_mismatch_fails_before_staging(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            wheel = root / 'invalid.whl'
            wheel.write_bytes(b'wrong artifact')
            with self.assertRaises(ValueError):
                stage(root / 'source', wheel, root / 'node.exe')
            self.assertFalse((root / 'source').exists())

    def test_close_releases_module_once(self):
        component = EmailTabComponent(Mock())
        module = component.module = Mock()
        component.close()
        component.close()
        module.close.assert_called_once()
        self.assertIsNone(component.module)

    def test_lazy_open_reuses_client_and_reopen_uses_fresh_session(self):
        component = EmailTabComponent(SimpleNamespace(output_dir=''))
        component.host, component.status = Mock(), Mock()
        component.host.winfo_children.return_value = []
        first = SimpleNamespace(token='first', username='synthetic-a')
        second = SimpleNamespace(token='second', username='synthetic-b')
        with patch.dict(sys.modules, {'config': SimpleNamespace(RESOURCE_BASE_DIR='resources', LOCAL_USER_DIR='local'),
                                     'customtkinter': SimpleNamespace(get_appearance_mode=lambda: 'Light')}), \
                patch('controlled.client.client_mode', return_value=True), \
                patch('controlled.client.get_client', side_effect=[first, second]), \
                patch('ui.email_tab_component.NodeEmailRenderer'), \
                patch('ui.email_tab_component.EmailDesktopModule') as factory:
            component.on_show()
            component.on_show()
            self.assertEqual(factory.call_count, 1)
            self.assertIs(factory.call_args.args[1], first)
            old = component.module
            component.reopen()
            old.close.assert_called_once()
            self.assertEqual(factory.call_count, 2)
            self.assertIs(factory.call_args.args[1], second)
