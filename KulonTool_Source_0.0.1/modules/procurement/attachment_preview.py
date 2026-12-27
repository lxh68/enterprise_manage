"""Bounded, read-only previews. The original attachment is never executed."""
from base64 import b64encode
from io import BytesIO
from pathlib import PurePath
import re
from zipfile import ZipFile

from .review_state import render_pdf_page

OFFICE_LIMIT = 32 * 1024 * 1024
ROW_LIMIT = 100
COLUMN_LIMIT = 24


def _office_archive(content):
    with ZipFile(BytesIO(content)) as archive:
        entries = archive.infolist()
        if len(entries) > 1000 or sum(entry.file_size for entry in entries) > OFFICE_LIMIT:
            raise ValueError('文件解压后过大，请下载原文件查看。')
        for entry in entries:
            if not entry.filename.lower().endswith(('.xml', '.rels')):
                continue
            with archive.open(entry) as stream:
                text = stream.read(OFFICE_LIMIT + 1).replace(b'\x00', b'')
            if re.search(rb'<!\s*(DOCTYPE|ENTITY)\b', text, re.I):
                raise ValueError('文件包含不支持的 XML 声明，请下载原文件查看。')


def _show_cell(value):
    return '' if value is None else str(value)[:250]


def build_attachment_preview(name, content, page=1):
    ext = PurePath(name).suffix.lower()
    try:
        if ext == '.pdf':
            import fitz
            with fitz.open(stream=content, filetype='pdf') as document:
                if document.needs_pass:
                    raise ValueError('此 PDF 已加密，无法预览。')
                return {'kind': 'pdf', **render_pdf_page(document, page)}
        if ext in ('.jpg', '.jpeg', '.png'):
            from PIL import Image, ImageOps
            with Image.open(BytesIO(content), formats=['PNG', 'JPEG']) as image:
                if image.width * image.height > 20_000_000:
                    raise ValueError('图片尺寸过大，请下载原文件查看。')
                thumb = ImageOps.exif_transpose(image)
                thumb.thumbnail((1800, 1800))
                output = BytesIO()
                canvas = Image.new('RGB', thumb.size, 'white')
                rgba = thumb.convert('RGBA')
                canvas.paste(rgba, mask=rgba.getchannel('A'))
                canvas.save(output, format='JPEG', quality=88)
                return {'kind': 'image', 'image': b64encode(output.getvalue()).decode('ascii')}
        if ext in ('.xlsx', '.docx'):
            _office_archive(content)
        if ext == '.xlsx':
            from openpyxl import load_workbook
            workbook = load_workbook(BytesIO(content), read_only=True, data_only=True, keep_links=False)
            try:
                sheets = [sheet for sheet in workbook.worksheets if sheet.sheet_state == 'visible']
                if not 1 <= page <= len(sheets):
                    raise ValueError('没有可查看的工作表。')
                sheet = sheets[page - 1]
                # Ignore unreliable producer dimensions. Read one extra row/column to flag truncation.
                sheet.reset_dimensions()
                raw = list(sheet.iter_rows(max_row=ROW_LIMIT + 1, max_col=COLUMN_LIMIT + 1, values_only=True))
                trimmed = len(raw) > ROW_LIMIT or any(any(v is not None for v in row[COLUMN_LIMIT:]) for row in raw)
                rows = [[_show_cell(value) for value in row[:COLUMN_LIMIT]] for row in raw[:ROW_LIMIT]]
                width = max((i + 1 for row in rows for i, value in enumerate(row) if value), default=0)
                return {'kind': 'sheet', 'sheets': [item.title for item in sheets], 'page': page,
                        'rows': [row[:width] for row in rows] if width else [], 'limited': trimmed}
            finally:
                workbook.close()
        if ext == '.docx':
            from docx import Document
            from docx.table import Table
            from docx.text.paragraph import Paragraph
            blocks = []
            limited = False
            remaining_cells = 1500
            for index, item in enumerate(Document(BytesIO(content)).iter_inner_content()):
                if index >= 150:
                    limited = True
                    break
                if isinstance(item, Paragraph):
                    blocks.append({'text': item.text[:2000]})
                    limited = limited or len(item.text) > 2000
                elif isinstance(item, Table):
                    row_limit = min(30, remaining_cells // 12)
                    limited = limited or len(item.rows) > row_limit or len(item.columns) > 12
                    if not row_limit:
                        break
                    rows = [[_show_cell(cell.text) for cell in row.cells[:12]] for row in item.rows[:row_limit]]
                    remaining_cells -= sum(map(len, rows))
                    blocks.append({'rows': rows})
            return {'kind': 'word', 'blocks': blocks, 'limited': limited}
    except ValueError:
        raise
    except Exception:
        raise ValueError('无法预览此文件，文件可能损坏或已加密。') from None
    return {'kind': 'unsupported'}
