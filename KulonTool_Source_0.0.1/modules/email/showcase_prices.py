"""Agreed selling prices for showcase models, kept next to the catalog.

The catalog price comes from MEAN WELL quote files and is the floor of the
quantity-based range shown in emails. When sales management agrees a different
starting price for a showcase model, it is listed here and wins over the
catalog value. Keys are model names in upper case; values are decimal strings.
"""
SHOWCASE_PRICES = {
    'HLG-100H-24A': '29.81',
    'EPS-120-15': '11.92',
    'XDR-120E-24': '14.44',
}
