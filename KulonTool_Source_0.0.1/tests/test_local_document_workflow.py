import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from ui.pi_tab_component import PITabComponent
from ui.quotation_tab_component import QuotationTabComponent
from core.permissions import PermissionChecker
from utils.customer_search import customer_document_code


class _FakeEntry:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def delete(self, *_args):
        self.value = ""

    def insert(self, _index, value):
        self.value = str(value)


class LocalDocumentWorkflowTests(unittest.TestCase):
    def test_customer_code_uses_fuma_short_name_or_company_fallback(self):
        self.assertEqual(
            customer_document_code({"company_name": "Example Customer", "short_name": "EXC"}),
            "EXC",
        )
        self.assertEqual(
            customer_document_code({"company_name": "Example Customer"}),
            "EC",
        )
        self.assertEqual(customer_document_code({"company_name": "EXC"}), "EXC")

    def test_pi_number_changes_with_selected_customer_and_clears_code(self):
        component = object.__new__(PITabComponent)
        clients = [
            {"customer_id": "one", "company_name": "Example Customer", "short_name": "EXC"},
            {"customer_id": "two", "company_name": "Another Customer", "short_code": "AC"},
        ]
        component.ctx = SimpleNamespace(
            clients_data={"clients": clients},
            perm=SimpleNamespace(
                username="admin",
                filter_clients=lambda rows: list(rows),
            ),
            config_data={"invoice_settings": {"invoice_prefix": "KL"}},
        )
        component._selected_client_customer_id = "one"
        component.client_selection = _FakeEntry("Example Customer")
        component.invoice_no = _FakeEntry()

        component._refresh_invoice_no()
        self.assertTrue(component.invoice_no.get().endswith("-EXC"))

        component._selected_client_customer_id = "two"
        component.client_selection.value = "Another Customer"
        component._refresh_invoice_no()
        self.assertTrue(component.invoice_no.get().endswith("-AC"))

        component.client_selection.value = ""
        component._selected_client_customer_id = ""
        component._refresh_invoice_no()
        self.assertNotIn("-AC", component.invoice_no.get())

    def test_user_created_quotation_is_saved_and_can_be_marked_converted(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            quotation_file = Path(temporary_directory) / "quotations.json"
            order_file = Path(temporary_directory) / 'orders.json'
            component = object.__new__(QuotationTabComponent)
            component.ctx = SimpleNamespace(perm=PermissionChecker({'username': 'fixture_employee', 'role': 'salesperson'}))
            data = {
                'created_by': 'fixture_employee',
                "quote_no": "KLQ-TEST-001",
                "quote_date": "2026-10-09",
                "client": {"company_name": "Example Customer"},
                "products": [{"model": "TEST-24", "qty": 2, "unit_price": 5}],
            }
            with mock.patch(
                "ui.quotation_tab_component.QUOTATION_FILE", str(quotation_file)
            ), mock.patch(
                "ui.pi_tab_component.QUOTATION_FILE", str(quotation_file)
            ), mock.patch(
                'ui.pi_tab_component.ORDER_FILE', str(order_file)
            ):
                self.assertTrue(
                    component._append_quotation_log(data, {"docx": "quote.docx"})
                )
                pi_component = object.__new__(PITabComponent)
                pi_component.ctx = component.ctx
                pi_component._refresh_cipl_order_list = lambda: None
                source = json.loads(quotation_file.read_text(encoding='utf-8'))['quotations'][0]
                pi_component._imported_quotation_id = source['quotation_id']
                pi_component._imported_quote_revision = pi_component._quotation_source_revision(source)
                self.assertFalse(pi_component._mark_quotation_converted('KLQ-TEST-001'))
                word = Path(temporary_directory) / 'synthetic-pi.docx'
                word.write_bytes(b'Synthetic state-test file, not an actual Word document')
                order = {'created_by': 'fixture_employee', 'invoice': {'invoice_no': 'PI-TEST', 'from_quote_no': 'KLQ-TEST-001', 'quotation_id': source['quotation_id']}, 'docx_path': str(word)}
                self.assertTrue(pi_component._append_order_to_log(order))
                self.assertTrue(
                    pi_component._mark_quotation_converted("KLQ-TEST-001", order)
                )

            record = json.loads(quotation_file.read_text(encoding="utf-8"))[
                "quotations"
            ][0]
            self.assertEqual(record["status"], "converted")
            self.assertEqual(record["client"]["company_name"], "Example Customer")

    def test_user_created_pi_is_saved_for_cipl(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            order_file = Path(temporary_directory) / "order.json"
            component = object.__new__(PITabComponent)
            component.ctx = SimpleNamespace(perm=PermissionChecker({'username': 'fixture_employee', 'role': 'salesperson'}))

            def load_order_log():
                if not order_file.exists():
                    return {"orders": []}, []
                data = json.loads(order_file.read_text(encoding="utf-8"))
                return data, data.get("orders", [])

            component._load_order_log = load_order_log
            component._refresh_cipl_order_list = lambda: None
            order = {
                'created_by': 'fixture_employee',
                'created_by_name': 'fixture_employee',
                "invoice": {"invoice_no": "PI-TEST-001"},
                "buyer": {"company_name": "Example Customer"},
                "products": [{"model": "TEST-24", "qty": 2}],
            }
            with mock.patch("ui.pi_tab_component.ORDER_FILE", str(order_file)):
                self.assertTrue(component._append_order_to_log(order))

            saved = json.loads(order_file.read_text(encoding="utf-8"))["orders"]
            self.assertEqual(saved, [order])


if __name__ == "__main__":
    unittest.main()
