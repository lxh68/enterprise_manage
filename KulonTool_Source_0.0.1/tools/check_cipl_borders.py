# -*- coding: utf-8 -*-
"""Report CI & PL border colours for the coloured bands and item grid."""
import os
import sys
import tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from docx import Document
from docx.oxml.ns import qn

from copy import deepcopy
from tools.make_cipl_sample import DATA as _BASE
from core.pi_word_generator import generate_cipl_docx

out = tempfile.mkdtemp()
COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 1
DATA = deepcopy(_BASE)
if COUNT > 1:
    DATA["products"] = [dict(DATA["products"][0], model=f"DZ-40-{100+i}") for i in range(COUNT)]
    DATA["products_pl"] = [dict(DATA["products_pl"][0], model=f"DZ-40-{100+i}") for i in range(COUNT)]
path = generate_cipl_docx(DATA, os.path.abspath(out), 'KL-XXH-261109-VAE')
doc = Document(path)


def edges(cell):
    tcPr = cell._tc.find(qn('w:tcPr'))
    b = tcPr.find(qn('w:tcBorders')) if tcPr is not None else None
    if b is None:
        return {}
    result = {}
    for e in b:
        result[e.tag.split('}')[1]] = (e.get(qn('w:val')), e.get(qn('w:color')), e.get(qn('w:sz')))
    return result


for ti, table in enumerate(doc.tables[:2]):
    print('==== table', ti, 'rows', len(table.rows))
    for ri in range(1, len(table.rows) + 1):
        row = table.rows[ri - 1]
        first = edges(row.cells[0])
        fill = None
        tcPr = row.cells[0]._tc.find(qn('w:tcPr'))
        if tcPr is not None:
            shd = tcPr.find(qn('w:shd'))
            fill = shd.get(qn('w:fill')) if shd is not None else None
        if True:
            print(ri, 'fill=', fill, 'edges=', first)
print('saved', path)
