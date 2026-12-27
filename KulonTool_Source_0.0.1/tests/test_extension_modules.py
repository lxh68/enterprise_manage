import json
from pathlib import Path
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.extension_modules import manifests
from ui.extension_modules import ModuleContext, extension_specs


class ExtensionTests(unittest.TestCase):
    def manifest(self):
        return dict(schema_version=1, api_version=1, id='hr.performance', title='绩效管理',
                    version='1.0.0', min_client_version='3.0.51', permission='', implemented=False, template_version=1)

    def test_only_shipped_manifest_paths_and_supported_contracts_are_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'hr/performance/manifest.json'; path.parent.mkdir(parents=True)
            path.write_text(json.dumps(self.manifest()), encoding='utf-8')
            self.assertIn('hr.performance', manifests(tmp))
            for change in ({'id': 'os.system'}, {'api_version': 2}, {'entry': 'os.system'}, {'implemented': 'true'}):
                path.write_text(json.dumps({**self.manifest(), **change}), encoding='utf-8')
                with self.subTest(change=change), self.assertRaises(ValueError): manifests(tmp)

    def test_context_refreshes_identity_and_drops_ui_callbacks_after_close(self):
        queue = []; done = threading.Event(); ui = []
        app = SimpleNamespace(current_user={'username': 'alice'}, perm=SimpleNamespace(can=lambda key: key == 'yes'),
                              _post_to_ui=lambda fn: (queue.append(fn), done.set()))
        ctx = ModuleContext(app, self.manifest())
        self.assertTrue(ctx.can('yes'))
        user = ctx.user; user['username'] = 'mutated'; self.assertEqual(ctx.user['username'], 'alice')
        app.current_user = {'username': 'bob'}; self.assertEqual(ctx.user['username'], 'bob')
        ctx.run_background(lambda: 42, ui.append, ui.append)
        self.assertTrue(done.wait(2)); self.assertEqual(ui, [])
        ctx.close(); queue[0](); self.assertEqual(ui, [])
        with self.assertRaises(RuntimeError): ctx.call('overview')

    def test_factory_is_lazy_and_uses_fixed_local_entry_and_lifecycle(self):
        calls = []; page = SimpleNamespace(on_show=lambda: calls.append('show'), close=lambda: calls.append('close'))
        app = SimpleNamespace(current_user={}, perm=None)
        specs = extension_specs(app, {'hr.performance': self.manifest()})
        with patch('ui.extension_modules.import_module', return_value=SimpleNamespace(create=lambda parent, ctx: page)) as load:
            self.assertFalse(load.called)
            spec = specs['hr.performance']; spec[0](object()); spec[2](); spec[3]()
            load.assert_called_once_with('modules.extensions.hr.performance.entry')
        self.assertEqual(calls, ['show', 'close'])


if __name__ == '__main__': unittest.main()
