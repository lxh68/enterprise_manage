import copy
import base64
import io
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from PIL import Image
from core.module_catalog import defaults, validate, client_menu, availability, REGISTRY


class CatalogContractTests(unittest.TestCase):
    def test_uploaded_png_icons_are_validated_for_groups_and_modules(self):
        output = io.BytesIO()
        Image.new('RGBA', (64, 64), (32, 180, 100, 255)).save(output, format='PNG')
        icon = 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii')
        doc = defaults()
        doc['groups'][0]['icon'] = icon
        doc['modules'][0]['icon'] = icon
        validate(doc)
        self.assertEqual(client_menu(doc, {'role': 'admin'}, '3.0.55', lambda _: True)['groups'][0]['icon'], icon)
        for bad in ('data:image/png;base64,not-base64!', 'data:image/png;base64,' + base64.b64encode(b'not a png').decode(), 'data:image/svg+xml;base64,PHN2Zz48L3N2Zz4='):
            doc['groups'][0]['icon'] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate(doc)

    def test_defaults_include_purchase_group_and_registered_module(self):
        doc = defaults(); validate(doc)
        self.assertEqual(len(doc['groups']), 9)
        logistics = [row for row in doc['modules'] if row['group_id'] == 'logistics']
        self.assertCountEqual([r['id'] for r in logistics], [
            'logistics.quotation', 'logistics.shipment', 'logistics.receiving', 'logistics.documents',
            'logistics.tracking', 'logistics.expenses', 'logistics.statistics',
        ])
        self.assertTrue(all(row['status'] == 'disabled' for row in logistics))
        self.assertEqual(len([r for r in doc['modules'] if r['id'].startswith('procurement.')]), 7)
        self.assertTrue(all(r['group_id'] == 'purchase' for r in doc['modules'] if r['id'].startswith('procurement.')))
        self.assertEqual({r['id'] for r in doc['modules']}, set(REGISTRY))
        menu = client_menu(doc, {'role': 'salesperson'}, '3.0.50', lambda p: p == 'tab.pi')
        self.assertIn('documents.pi', {r['id'] for r in menu['modules']})
        self.assertNotIn('documents.quote', {r['id'] for r in menu['modules']})
        self.assertEqual(next(r for r in menu['modules'] if r['id'] == 'opportunities.home')['unavailable_reason'], '功能正在开发中')

    def test_unknown_module_and_versions_never_become_arbitrary_imports(self):
        row = defaults()['modules'][0]
        row['min_client_version'] = '3.0.51'
        self.assertEqual(availability(row, '3.0.50'), '需要更新客户端')
        row['min_client_version'] = '3.0.50'; row['min_module_version'] = '2.0.0'
        self.assertEqual(availability(row, '3.0.50'), '需要更新模块')
        row['id'] = 'hr.performance'
        self.assertEqual(availability(row, '3.0.50'), '模块尚未安装')
        doc = defaults(); doc['modules'][0]['entry'] = 'os.system'
        with self.assertRaises(ValueError): validate(doc)

    def test_audience_intersection_and_disabled_groups(self):
        doc = defaults(); row = doc['modules'][0]
        row.update(roles=['salesperson'], departments=['sales'], accounts=['alice'])
        user = {'role': 'salesperson', 'department_id': 'sales', 'username': 'alice'}
        menu = lambda u: client_menu(doc, u, '3.0.50', lambda p: True)['modules']
        self.assertIn(row['id'], {r['id'] for r in menu(user)})
        self.assertNotIn(row['id'], {r['id'] for r in menu({**user, 'username': 'bob'})})
        doc['groups'][0]['enabled'] = False
        self.assertNotIn(row['id'], {r['id'] for r in menu(user)})

    def test_empty_enabled_group_has_placeholder_without_exposing_restricted_modules(self):
        doc = defaults()
        doc['groups'].append(dict(id='hrm', name='人力资源管理', icon='document', order=6, enabled=True))
        doc['modules'][0]['accounts'] = ['admin']
        menu = client_menu(doc, {'username': 'alice', 'role': 'salesperson'}, '3.0.51', lambda p: False)
        self.assertNotIn('hrm', {g['id'] for g in menu['groups']})
        self.assertFalse(any(m['group_id'] == 'hrm' for m in menu['modules']))
        self.assertNotIn('business', {g['id'] for g in menu['groups']})
        admin = {'username': 'admin', 'role': 'admin'}
        menu = client_menu(doc, admin, '3.0.51', lambda p: True)
        row = next(m for m in menu['modules'] if m['group_id'] == 'hrm')
        self.assertEqual(row['status'], 'development')
        self.assertTrue(row['id'].startswith('@empty-group:'))
        self.assertNotIn(row['id'], {m['id'] for m in doc['modules']})
        doc['groups'][-1]['enabled'] = False
        self.assertNotIn('hrm', {g['id'] for g in client_menu(doc, admin, '3.0.51', lambda p: True)['groups']})

    def test_identity_preservation_and_invalid_payloads(self):
        previous = defaults()
        for change in ('delete', 'duplicate', 'bad-version', 'wrong-group', 'invalid-schema'):
            doc = copy.deepcopy(previous)
            if change == 'delete':doc['modules'].pop()
            if change == 'duplicate':doc['modules'].append(copy.deepcopy(doc['modules'][0]))
            if change == 'bad-version':doc['modules'][0]['min_client_version'] = '../entry.py'
            if change == 'wrong-group':doc['modules'][0]['group_id'] = []
            if change == 'invalid-schema':doc['schema_version'] = True
            with self.subTest(change=change), self.assertRaises(ValueError):validate(doc, previous)

    def test_isolated_authority_and_draft_preservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = dict(os.environ, KULONTOOL_CONTROLLED_ROLE='service', KULONTOOL_DATA_DIR=str(root/'data'),
                       KULONTOOL_BUSINESS_ROOT=str(root/'files'), LOCALAPPDATA=str(root/'local'),
                       PYTHONPATH=str(Path(__file__).resolve().parents[1]))
            result = subprocess.run([sys.executable, str(Path(__file__).with_name('module_catalog_worker.py'))],
                                    env=env, capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
