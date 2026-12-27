# -*- coding: utf-8 -*-
"""Inspect CI & PL template table borders/shading around the item grid."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from docx import Document
from docx.oxml.ns import qn

path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'templates', 'CI & PL Template.docx')
doc = Document(path)
for ti, table in enumerate(doc.tables[:2]):
    print('==== table', ti, 'rows', len(table.rows), 'cols', len(table.columns))
    borders = table._tbl.tblPr.find(qn('w:tblBorders'))
    if borders is not None:
        print('  tblBorders:', {c.tag.split('}')[1]: c.get(qn('w:val')) for c in borders})
    for ri, row in enumerate(table.rows, start=1):
        cells = []
        for tc in row._tr.findall(qn('w:tc')):
            tcPr = tc.find(qn('w:tcPr'))
            shd = tcPr.find(qn('w:shd')) if tcPr is not None else None
            fill = shd.get(qn('w:fill')) if shd is not None else None
            b = tcPr.find(qn('w:tcBorders')) if tcPr is not None else None
            bs = {}
            if b is not None:
                for c in b:
                    bs[c.tag.split('}')[1]] = (c.get(qn('w:val')), c.get(qn('w:color')), c.get(qn('w:sz')))
            txt = ''.join(tc.itertext())[:14].strip()
            cells.append((txt, fill, bs))
        if 12 <= ri <= 28:
            print(ri, cells)
