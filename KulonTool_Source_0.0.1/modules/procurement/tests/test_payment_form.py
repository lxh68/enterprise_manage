from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from openpyxl import load_workbook
from modules.procurement.payment_form import payment_form_dialog, write_payment_form


class PaymentFormTests(TestCase):
    def test_export_of_submitted_request(self):
        data = dict(purchaseNo='TEST-PO', supplier='=测试供应商', applicant='秦兰', buyer='秦兰',
                    appliedAt='2026-12-03T17:00:00+00:00', supplierBankAccount='测试行；账号：001234567890123456789',
                    method='支票', note='预付货款', memo='合同款', amount=792.8, currency='CNY', amountWords='柒佰玖拾贰元捌角')
        with TemporaryDirectory() as directory:
            path = Path(directory) / '自定义位置.xlsx'
            with patch('tkinter.filedialog.asksaveasfilename', return_value=str(path)):
                self.assertTrue(payment_form_dialog(None, data))
            wb = load_workbook(path)
            ws = wb.active
            self.assertEqual(ws['B4'].value, '秦兰')
            self.assertEqual(ws['B5'].value, '秦兰')
            self.assertEqual(ws['E6'].value, '001234567890123456789')
            self.assertEqual(ws['E7'].value, '测试行')
            self.assertEqual(ws['E5'].data_type, 's')
            self.assertIn('支票（√）', ws['A9'].value)
            self.assertEqual(ws['A9'].value.count('√'), 1)
            self.assertEqual(ws['B10'].value, 792.8)
            self.assertEqual(ws['F4'].value.date().isoformat(), '2026-12-04')
            self.assertEqual(ws['E10'].value, data['amountWords'])
            self.assertEqual(ws['B11'].value, data['memo'])
            self.assertIsNone(ws['F13'].value)
            self.assertEqual(len(ws._images), 1)
            wb.close()
            original = path.read_bytes()
            with patch('tkinter.filedialog.asksaveasfilename', return_value=''):
                self.assertFalse(payment_form_dialog(None, data))
            with patch('modules.procurement.payment_form.os.replace', side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    write_payment_form(path, data)
            self.assertEqual(list(path.parent.iterdir()), [path])
            self.assertEqual(path.read_bytes(), original)
            write_payment_form(path, {**data, 'currency':'USD', 'supplierBankAccount':'旧记录：银行 0001'})
            wb = load_workbook(path)
            self.assertEqual(wb.active['E6'].value, '旧记录：银行 0001')
            self.assertIn('USD', wb.active['B10'].number_format)
            wb.close()
