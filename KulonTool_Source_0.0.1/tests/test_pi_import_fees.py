# -*- coding: utf-8 -*-
"""PI import fees + document-code rules (BUG-20261127 / BUG-20261203)."""

import unittest
from decimal import Decimal

from core.local_quotation_import import fees_from_lines, fees_from_rows
from ui.pi_tab_component import PITabComponent
from utils.customer_search import customer_document_code
from utils.text_utils import make_short_code


class FakeEntry:
    """Minimal stand-in for a Tk Entry so the fee writer can run headless."""

    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def delete(self, *_args):
        self.value = ""

    def insert(self, _index, value):
        self.value = str(value)


class ShortCodeRuleTests(unittest.TestCase):
    """Word-count rules confirmed by the business on 2026-12-07."""

    def test_single_word_takes_first_three_letters(self):
        self.assertEqual(make_short_code("ARVELA"), "ARV")
        self.assertEqual(make_short_code("PEP"), "PEP")
        self.assertEqual(make_short_code("3M"), "3M")
        self.assertEqual(make_short_code("Diverse Electronics inc."), "DIV")

    def test_two_words_take_both_initials(self):
        self.assertEqual(make_short_code("Example Customer"), "EC")

    def test_camel_case_is_split_into_words(self):
        # NuVision must not be one word: Nu + Vision -> NV (business expectation).
        self.assertEqual(make_short_code("NuVision Electronics (Pty) Ltd"), "NV")
        self.assertEqual(make_short_code("iRobot Corporation"), "IR")

    def test_three_words_take_three_initials(self):
        self.assertEqual(make_short_code("VINA ALPHA EQUIPMENT"), "VAE")
        self.assertEqual(make_short_code("HR-AV Produkter"), "HAP")

    def test_more_than_three_words_only_use_the_first_three(self):
        self.assertEqual(make_short_code("Safeway Technical Trading Co LLC"), "ST")
        self.assertEqual(make_short_code("ABC Trading Co., Ltd"), "ABC")

    def test_background_check_marker_is_ignored(self):
        self.assertEqual(make_short_code("REDMOND GARY（已背调）LTD"), "RG")


class DocumentCodeTests(unittest.TestCase):
    def test_short_name_wins(self):
        client = {
            "company_name": "NuVision Electronics (Pty) Ltd",
            "short_name": "NuVision",
            "short_code": "NV",
        }
        self.assertEqual(customer_document_code(client), "NuVision")

    def test_customer_code_no_longer_drives_the_number(self):
        client = {"company_name": "NuVision Electronics (Pty) Ltd", "short_code": "NV"}
        self.assertEqual(customer_document_code(client), "NV")

    def test_falls_back_to_company_name_when_no_short_name(self):
        self.assertEqual(customer_document_code({"company_name": "Example Customer"}), "EC")

    def test_raw_payload_short_name_is_honoured(self):
        client = {"company_name": "Whatever Ltd", "raw": {"custShortName": "WHAT"}}
        self.assertEqual(customer_document_code(client), "WHAT")


class FeeParsingTests(unittest.TestCase):
    def test_separate_rows_per_label(self):
        rows = [
            ["Model", "Qty", "Unit Price"],
            ["KL-24", "2", "60.00"],
            ["Total Payment", "", "USD 120.00"],
            ["Shipping Costs", "", "USD 39.60"],
            ["CO.&B/L Fee", "", "USD 0.00"],
        ]
        self.assertEqual(
            fees_from_rows(rows),
            {
                "total_amount_with_shipping": "120.00",
                "shipping_costs": "39.60",
                "co_bl_fee": "0.00",
            },
        )

    def test_labels_flattened_into_one_row_keep_their_own_amounts(self):
        rows = [
            ["Model", "Qty", "Unit Price"],
            ["KL-24", "2", "60.00"],
            ["Total Payment USD 120.00  Shipping Costs USD 39.60  CO & B/L Fee USD 0.00"],
        ]
        self.assertEqual(fees_from_rows(rows)["shipping_costs"], "39.60")
        self.assertEqual(fees_from_rows(rows)["total_amount_with_shipping"], "120.00")

    def test_label_and_amount_in_separate_cells(self):
        rows = [
            ["Total Payment", "USD", "1,234.50", ""],
            ["Shipping Costs", "USD", "12.00", ""],
            ["CO&B/L Fee", "USD", "", "55"],
        ]
        self.assertEqual(
            fees_from_rows(rows),
            {
                "total_amount_with_shipping": "1234.50",
                "shipping_costs": "12.00",
                "co_bl_fee": "55.00",
            },
        )

    def test_table_without_fee_rows_returns_nothing(self):
        rows = [["Model", "Qty", "Unit Price"], ["A", "1", "2.00"]]
        self.assertEqual(fees_from_rows(rows), {})

    def test_goods_subtotal_is_not_treated_as_payable_total(self):
        """KULON template prints both "Total Payment for Goods" and "Total Amount"."""
        rows = [
            ["No.", "Model", "Qty.", "Unit Price", "Amount"],
            ["1", "EPS-120-15", "480", "$11.57", "$5553.60"],
            ["", "Total Payment for Goods：", "$82398.60", "1985.00", "4.97"],
            ["List of Shipping Methods and Costs："],
            ["Terms of Trade：", "EXW", "Shipping Costs：", "$39.60", "USD"],
            ["Delivery Method：", "By SEA", "CO. & B/L Fees：", "$0.00", "USD"],
            ["Total Amount：", "$82438.20", "USD"],
        ]
        found = fees_from_rows(rows)
        self.assertEqual(found["total_amount_with_shipping"], "82438.20")
        self.assertEqual(found["shipping_costs"], "39.60")
        self.assertEqual(found["co_bl_fee"], "0.00")

    def test_pdf_text_lines(self):
        found = fees_from_lines(["Total Payment: USD 159.60", "Shipping Costs 39.60"])
        self.assertEqual(found["total_amount_with_shipping"], "159.60")
        self.assertEqual(found["shipping_costs"], "39.60")


class QuoteFeeWriterTests(unittest.TestCase):
    def _component(self):
        component = object.__new__(PITabComponent)
        component.freight_entry = FakeEntry()
        component.co_bl_fee_entry = FakeEntry()
        component.bank_fee_entry = FakeEntry("9")
        return component

    def test_numeric_fees_are_copied_in(self):
        component = self._component()
        notices = component._apply_quote_fees({"shipping_costs": "39.6", "co_bl_fee": "0"})
        self.assertEqual(component.freight_entry.get(), "39.60")
        self.assertEqual(component.co_bl_fee_entry.get(), "0.00")
        self.assertEqual(component.bank_fee_entry.get(), "0")
        self.assertEqual(notices, [])

    def test_tbd_is_zeroed_with_a_notice(self):
        component = self._component()
        notices = component._apply_quote_fees({"shipping_costs": "TBD", "co_bl_fee": ""})
        self.assertEqual(component.freight_entry.get(), "0")
        self.assertTrue(any("TBD" in notice for notice in notices))

    def test_invalid_text_is_zeroed_with_a_notice(self):
        component = self._component()
        notices = component._apply_quote_fees({"shipping_costs": "see email", "co_bl_fee": ""})
        self.assertEqual(component.freight_entry.get(), "0")
        self.assertTrue(any("无法识别" in notice for notice in notices))

    def test_missing_fields_become_zero(self):
        component = self._component()
        component.freight_entry.value = "77"
        self.assertEqual(component._apply_quote_fees({}), [])
        self.assertEqual(component.freight_entry.get(), "0")


class TotalComparisonTests(unittest.TestCase):
    def test_stored_total_is_read_as_decimal(self):
        self.assertEqual(
            PITabComponent._stored_total_amount({"total_amount_with_shipping": "158.60"}),
            Decimal("158.60"),
        )
        self.assertIsNone(PITabComponent._stored_total_amount({"total_amount_with_shipping": ""}))
        self.assertIsNone(PITabComponent._stored_total_amount({}))
        self.assertIsNone(
            PITabComponent._stored_total_amount({"total_amount_with_shipping": "TBD"})
        )

    def test_displayed_amount_is_parsed_back(self):
        self.assertEqual(PITabComponent._parse_display_amount("$159.60"), Decimal("159.60"))
        self.assertEqual(PITabComponent._parse_display_amount("USD 1,234.50"), Decimal("1234.50"))
        self.assertIsNone(PITabComponent._parse_display_amount(""))


if __name__ == "__main__":
    unittest.main()
