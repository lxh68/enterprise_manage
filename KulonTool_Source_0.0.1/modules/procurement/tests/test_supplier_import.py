from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from modules.procurement.service import ProcurementBackend
from modules.procurement.supplier_import import read_suppliers, save_template


class SupplierImportTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_template_matches_csv_and_repeat_create(self):
        excel = self.root / 'suppliers.xlsx'
        save_template(excel)
        book = load_workbook(excel)
        book.active.append(['示例公司', '00123', '园区, 1号', '张三', 123])
        book.active['E2'].number_format = '00000'
        book.save(excel)
        book.close()
        csv = self.root / 'suppliers.csv'
        csv.write_text('地址,联系电话,供应商名称,联系人,税号\n"园区, 1号",00123,示例公司,张三,00123\n',
                       encoding='gb18030')
        rows = read_suppliers(excel)
        self.assertEqual(read_suppliers(csv), rows)
        self.assertEqual(rows[0]['supplier']['phone'], '00123')
        api = ProcurementBackend(self.root)
        body = {'page': 'suppliers', 'id': rows[0]['id'], 'supplier': rows[0]['supplier']}
        for _ in range(2):
            api.handle('procurement.suppliers.create', body, {'username': 'buyer'})
        self.assertEqual(api.repository.list_suppliers('', 0, 10)['total'], 1)

    def test_file_validation(self):
        path = self.root / 'invalid.csv'
        for data, error in [
            ('名称,电话\n有效,123\n,456', '第 3 行'),
            ('电话\n123', '表头'),
            ('名称,供应商名称\nA,B', '列重复'),
            ('名称\n' + 'A\n' * 1001, '最多导入'),
            ('名称\n\n', '没有可导入'),
        ]:
            with self.subTest(error=error):
                path.write_text(data, encoding='utf-8-sig')
                with self.assertRaisesRegex(ValueError, error):
                    read_suppliers(path)

    def test_excel_formula_or_imprecise_number_reports_cell(self):
        path = self.root / 'invalid.xlsx'
        save_template(path)
        book = load_workbook(path)
        for value in ['=1+1', 1234567890123456]:
            book.active['A2'] = '示例公司'
            book.active['B2'] = value
            book.save(path)
            with self.assertRaisesRegex(ValueError, '第 2 行：税号'):
                read_suppliers(path)
        book.close()
