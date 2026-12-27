"""Public quotation currencies; selecting a currency does not require a bank account."""
import re

SYMBOLS = {'USD': '$', 'RMB': '￥', 'EUR': '€', 'CNY': '￥', 'GBP': '£', 'JPY': '¥',
           'HKD': 'HK$', 'AUD': 'A$', 'CAD': 'C$', 'CHF': 'CHF ', 'SGD': 'S$', 'NZD': 'NZ$'}


def quote_currency_options(banks=(), current=''):
    codes = list(SYMBOLS)
    extra = [bank.get('currency_code', '') for bank in banks if isinstance(bank, dict)] + [current]
    for value in extra:
        code = str(value or '').strip().upper()
        if re.fullmatch(r'[A-Z]{3}', code) and code not in codes:
            codes.append(code)
    return codes


def quote_currency_symbol(code, banks=()):
    code = str(code or 'USD').strip().upper()
    for bank in banks:
        if isinstance(bank, dict) and str(bank.get('currency_code', '')).strip().upper() == code and bank.get('currency_symbol'):
            return bank['currency_symbol']
    return SYMBOLS.get(code, code + ' ')
