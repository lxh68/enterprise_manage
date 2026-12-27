"""Shared print borders for document item tables; no calculation or UI state."""
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


_BORDER_ORDER = ('top', 'left', 'bottom', 'right', 'insideH', 'insideV',
                 'tl2br', 'tr2bl')
SIDES = ('top', 'left', 'bottom', 'right')


def _set_edges(table, rows, edges):
    """Replace cell edges on one-based rows, keeping the schema element order.

    ``edges`` maps an edge name to a dict of w: attribute values. Raw w:tc
    elements are iterated because vertically merged continuations are separate
    cells whose own borders still print.
    """
    seen = set()
    for row_no in rows:
        if row_no < 1 or row_no > len(table.rows):
            continue
        for tc in table.rows[row_no - 1]._tr.findall(qn('w:tc')):
            if tc in seen:
                continue
            seen.add(tc)
            properties = tc.get_or_add_tcPr()
            borders = properties.find(qn('w:tcBorders'))
            if borders is None:
                borders = OxmlElement('w:tcBorders')
                properties.append(borders)
            existing = {}
            for child in list(borders):
                existing[child.tag.split('}')[1]] = dict(child.attrib)
                borders.remove(child)
            existing.update(edges)
            for edge in _BORDER_ORDER:
                if edge not in existing:
                    continue
                element = OxmlElement('w:' + edge)
                for key, value in existing[edge].items():
                    element.set(key, value)
                borders.append(element)


def _line(color, size=6, style='single'):
    return {qn('w:val'): style, qn('w:sz'): str(size),
            qn('w:space'): '0', qn('w:color'): color}


def set_printable_grid_borders(table, first_row: int, last_row: int) -> None:
    """Give a printable item grid explicit borders, including merged cells.

    Template spacer/total cells can have nil borders; editor gridlines are not
    printable borders. Limit this to the item grid, leaving letterhead intact.
    Row numbers are one-based and already include dynamically inserted rows.
    """
    rows = range(first_row, last_row + 1)
    _set_edges(table, rows, {side: _line('000000') for side in SIDES})


def set_row_borders(table, rows, sides=SIDES, *, color='000000', size=6,
                    style='single') -> None:
    """Draw explicit cell borders on one-based rows.

    Coloured CI/PL bands have no printable borders, and Word paints its grey
    table gridlines (the "dashed" lines staff see on screen) wherever a cell
    has no border at all.  A hairline in the band's own colour is invisible on
    paper and stops the gridlines, so bands use ``color=<fill colour>`` and the
    edges that must print are then forced to black.
    """
    _set_edges(table, rows, {side: _line(color, size, style) for side in sides})


def clear_row_borders(table, rows, sides=SIDES) -> None:
    """Make the given one-based rows print without any cell borders."""
    _set_edges(table, rows, {side: {qn('w:val'): 'nil'} for side in sides})


def paint_band(table, rows, fill, *, top_black=False, bottom_black=False,
               sides=SIDES, size=6) -> None:
    """Invisible-on-paper borders for a coloured band, plus optional black edges."""
    set_row_borders(table, rows, sides=sides, color=fill, size=size)
    black = tuple(side for side, wanted in (('top', top_black), ('bottom', bottom_black)) if wanted)
    if black:
        set_row_borders(table, rows, sides=black, color='000000', size=size)
