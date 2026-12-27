import unittest

from core.document_naming import document_initials


class DocumentNamingTests(unittest.TestCase):
    def test_he_xuan_uses_expected_chinese_initials(self):
        self.assertEqual(document_initials({'username': 'SAD0', 'display_name': '何萱'}), 'HX')

    def test_unknown_chinese_character_falls_back_to_account_without_crashing(self):
        self.assertEqual(document_initials({'username': 'sales-01', 'display_name': '龘'}), 'SALES01')

    def test_english_account_remains_stable(self):
        self.assertEqual(document_initials({'username': 'Admin', 'display_name': 'Admin'}), 'ADMIN')


if __name__ == '__main__':
    unittest.main()
