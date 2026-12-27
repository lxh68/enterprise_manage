import unittest
from utils.quote_currency import quote_currency_options, quote_currency_symbol


class QuoteCurrencyTests(unittest.TestCase):
    def test_currency_choices_do_not_depend_on_bank_visibility(self):
        for banks in ([], [{'currency_code': 'USD'}]):
            self.assertTrue({'USD', 'EUR', 'RMB', 'CNY', 'GBP'} <= set(quote_currency_options(banks)))
        self.assertEqual(quote_currency_symbol('EUR'), '€')
        self.assertEqual(quote_currency_symbol('CNY'), '￥')

    def test_existing_custom_currency_and_bank_symbol_are_retained(self):
        banks = [{'currency_code': ' eur ', 'currency_symbol': 'EUR '}, {'currency_code': 'INVALID'}]
        options = quote_currency_options(banks, 'aed')
        self.assertIn('AED', options)
        self.assertEqual(options.count('EUR'), 1)
        self.assertNotIn('INVALID', options)
        self.assertEqual(quote_currency_symbol('EUR', banks), 'EUR ')
        self.assertEqual(quote_currency_symbol('AED'), 'AED ')
