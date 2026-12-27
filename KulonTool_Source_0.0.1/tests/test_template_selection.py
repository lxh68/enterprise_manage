"""The picker inventory and selected template share the editor's allowlist."""
import unittest
from modules.email.vendor.registry import TEMPLATE_IDS
from modules.marketing.template_selection import selected_template, template_options


class TemplateSelectionTests(unittest.TestCase):
    def test_options_cover_the_built_in_editor_templates(self):
        options=template_options()
        self.assertEqual({item['id'] for item in options},set(TEMPLATE_IDS))
        self.assertTrue(all(item['name'] and isinstance(item['showcase_models'],list) for item in options))

    def test_only_known_template_ids_are_accepted(self):
        self.assertEqual(selected_template(' DIN-RAIL-POWER '),'din-rail-power')
        self.assertEqual(selected_template(None,'enclosed-power'),'enclosed-power')
        for value in ('unknown-template','',[],{},False):
            with self.assertRaises(ValueError):selected_template(value,'din-rail-power')
