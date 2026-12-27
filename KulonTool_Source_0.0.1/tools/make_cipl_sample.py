# -*- coding: utf-8 -*-
"""Generate a CI & PL sample with the current generator for visual review."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.pi_word_generator import generate_cipl_docx

DATA = {
    'buyer': {
        'company_name': 'VINA ALPHA EQUIPMENT',
        'address_detail': 'Số 9, ngõ 169/52 Đại Mỗ, Quận Nam Từ Liêm, TP. Hà Nội',
        'address_country': '越南',
        'attn': 'Hải Nguyễn',
        'tel': '0929640863',
        'email': 'hainguyen@alphavina.com',
    },
    'destination': '越南',
    'invoice': {
        'invoice_no': 'KL-XXH-261109-VAE',
        'po_no': '',
        'offering_date': '09-Nov-26',
        'kulon_attn': 'Chloe',
    },
    'terms': {
        'price_term': 'EXW',
        'payment_terms': 'TT in advance',
        'shipping_method': 'By Express',
    },
    'products': [
        {'category': 'Switching Power Supply', 'model': 'DZ-40-195', 'qty': 5,
         'unit_price': 5.65, 'line_amount': 28.25},
    ],
    'products_pl': [
        {'category': 'Switching Power Supply', 'model': 'DZ-40-195', 'num_ctns': 1,
         'qty': 5, 'gw': 2.0, 'nw': 0.95, 'volume': 0.02},
    ],
    'fees': {'bank_fee': 20.0, 'freight_fee': 4.5, 'co_bl_fee': 0.0,
             'total': 52.75, 'currency_symbol': '$'},
    'currency_code': 'USD',
    'bank': {'beneficiary': 'HANGZHOU KULON ELECTRONICS CO.,LTD.',
             'account_no': '33020010201000030537',
             'bank_name': 'ZHEJIANG TAILONG COMMERCIAL BANK CO.,LTD.',
             'swift_code': 'ZJTLCNBH',
             'bank_address': 'No. 188, Nanguan Avenue, Luqiao District',
             'currency_code': 'USD'},
}

if __name__ == '__main__':
    out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), '..', 'work_report', 'samples')
    path = generate_cipl_docx(DATA, os.path.abspath(out_dir), 'KL-XXH-261109-VAE')
    print(path)
