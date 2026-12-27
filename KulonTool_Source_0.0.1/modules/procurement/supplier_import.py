"""Read supplier imports locally. The desktop sends only validated supplier fields."""
import csv
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

from .models import SUPPLIER_FIELDS
from .schemas import SUPPLIER_CREATE, validate_supplier_write

HEADERS = ('供应商名称', '税号', '地址', '联系人', '电话')
ALIASES = {alias: field for field, names in {
    'name': ('名称', '供应商名称', '供应商', '公司名称'),
    'tax_id': ('税号', '纳税人识别号', '统一社会信用代码'),
    'address': ('地址', '公司地址', '供应商地址'),
    'contact': ('联系人', '联系人员'),
    'phone': ('电话', '联系电话', '手机号', '手机号码'),
}.items() for alias in (*names, field)}
MAX_ROWS = 1000


def save_template(path):
    book = Workbook()
    sheet = book.active
    sheet.title = '供应商'
    sheet.append(HEADERS)
    sheet.freeze_panes = 'A2'
    for index, width in enumerate((34, 26, 48, 18, 24), 1):
        column = sheet.column_dimensions[get_column_letter(index)]
        column.width = width
        column.number_format = '@'
    book.save(path)


def _xlsx_rows(content):
    with ZipFile(BytesIO(content)) as archive:
        if sum(item.file_size for item in archive.infolist()) > 32 * 1024 * 1024:
            raise ValueError('工作簿内容过大，请另存为仅含供应商资料的文件')
    book = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
    try:
        if not book.worksheets:
            raise ValueError('Excel 文件没有工作表')
        sheet = book.worksheets[0]
        sheet.reset_dimensions()
        yield from enumerate(sheet.iter_rows(), 1)
    finally:
        book.close()


def _cell_text(cell):
    if cell is None or isinstance(cell, str):
        return (cell or '').strip()
    value = cell.value
    if value is None:
        return ''
    if cell.data_type == 's':
        return value.strip()
    if type(value) is int and len(str(abs(value))) <= 15:
        if cell.number_format in ('General', '@', '0'):
            return str(value)
        if value >= 0 and cell.number_format.strip('0') == '' and len(cell.number_format) <= 64:
            return str(value).zfill(len(cell.number_format))
    raise ValueError('请将单元格设为文本并填写原始值')


def _parse_rows(rows):
    columns = {}
    result = []
    for number, row in rows:
        if number == 1:
            for index, cell in enumerate(row):
                key = ALIASES.get(_cell_text(cell))
                if key:
                    if key in columns.values():
                        raise ValueError(f'第 1 行的{SUPPLIER_FIELDS[key][0]}列重复')
                    columns[index] = key
            if 'name' not in columns.values():
                raise ValueError('第 1 行须包含“供应商名称”表头')
            continue
        if number > 10001:
            raise ValueError('文件行数过多，请删除多余空行或分批导入')
        fields = {}
        try:
            for index, key in columns.items():
                try:
                    fields[key] = _cell_text(row[index]) if index < len(row) else ''
                except ValueError as error:
                    raise ValueError(f'{SUPPLIER_FIELDS[key][0]}：{error}') from None
            if not any(fields.values()):
                continue
            # The existing create RPC accepts UUID-v4-shaped keys. A stable key
            # lets simultaneous imports or a lost response safely reuse it.
            digest = sha256(('kulon:supplier-import:' + fields['name'].lower()).encode()).digest()
            supplier_id = str(UUID(bytes=digest[:16], version=4))
            _, validated, _ = validate_supplier_write(SUPPLIER_CREATE, {
                'id': supplier_id, 'page': 'suppliers', 'supplier': fields})
        except ValueError as error:
            raise ValueError(f'第 {number} 行：{error}') from None
        result.append({'row': number, 'id': supplier_id, 'supplier': validated})
        if len(result) > MAX_ROWS:
            raise ValueError(f'每次最多导入 {MAX_ROWS} 条供应商资料，请分批导入')
    if not result:
        raise ValueError('文件中没有可导入的供应商资料')
    return result


def read_suppliers(path):
    path = Path(path)
    with path.open('rb') as stream:
        content = stream.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise ValueError('文件不能超过 5 MB')
    if path.suffix.lower() == '.csv':
        try:
            text = content.decode('utf-8-sig')
        except UnicodeDecodeError:
            try:
                text = content.decode('gb18030')
            except UnicodeDecodeError:
                raise ValueError('CSV 编码无法识别，请另存为 UTF-8 CSV') from None
        reader = csv.reader(StringIO(text, newline=''), strict=True)
        try:
            return _parse_rows(enumerate(reader, 1))
        except csv.Error as error:
            raise ValueError(f'CSV 第 {reader.line_num} 行格式错误') from error
    if path.suffix.lower() != '.xlsx':
        raise ValueError('请选择 .xlsx 或 .csv 文件')
    rows = _xlsx_rows(content)
    try:
        return _parse_rows(rows)
    finally:
        rows.close()
