"""Printable payment application for the buyer's desktop."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile
import os
import re

from openpyxl import Workbook
from openpyxl.drawing.image import Image
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins


def write_payment_form(path, data):
    path = Path(path)
    if path.suffix.lower() != '.xlsx':
        raise ValueError('请将付款申请单保存为 .xlsx 文件')
    amount = Decimal(str(data['amount']))
    if not amount.is_finite() or amount <= 0 or data['currency'] not in ('CNY', 'USD'):
        raise ValueError('付款金额或币种无效')
    issued = datetime.fromisoformat(data['appliedAt'])
    if issued.tzinfo is None:
        raise ValueError('付款申请时间缺少时区')
    wb = Workbook()
    ws = wb.active
    ws.title = '付款申请单'
    ws.sheet_view.showGridLines = False
    for index, width in enumerate([18, 18, 10, 19, 18, 40], 1):
        ws.column_dimensions[get_column_letter(index)].width = width
    for row, height in enumerate([18, 18, 40, 38, 28, 28, 28, 59, 31, 39, 39, 32, 48], 1):
        ws.row_dimensions[row].height = height
    side = Side(style='thin', color='202020')
    frame = Border(left=side, right=side, top=side, bottom=side)

    def field(area, value='', *, align='center', size=12, bold=False, ruled=True):
        cell = ws[area.split(':')[0]]
        cell.value = value
        if isinstance(value, str):
            cell.data_type = 's'  # User-entered text, including leading '=' and bank account zeros.
        cell.font = Font(name='宋体', size=size, bold=bold)
        cell.alignment = Alignment(horizontal=align, vertical='center', wrap_text=True)
        if ruled:
            cell.border = frame
        if ':' in area:
            ws.merge_cells(area)
        return cell

    field('A1:A2', ruled=False)
    logo = Image(str(Path(__file__).parent / 'frontend/src/assets/kulon-logo.png'))
    logo.width, logo.height = 124, 39
    ws.add_image(logo, 'A1')
    field('B1:F1', '杭州科伦电子有限公司', align='left', bold=True, ruled=False)
    field('B2:F2', 'Hangzhou Kulon Electronics Co., Ltd.', align='left', size=10, bold=True, ruled=False)
    field('A3:F3', '付 款 申 请 单', size=18, bold=True, ruled=False)
    field('A4', '申请人')
    field('B4', data['applicant'])
    field('C4', '部门')
    field('D4')
    field('E4', '申请日期')
    field('F4', issued.astimezone(timezone(timedelta(hours=8))).date()).number_format = 'yyyy" 年 "mm" 月 "dd" 日"'
    field('A5', '采购员')
    field('B5:C5', data.get('buyer', '—'))
    field('A6:C7', '发票号码：', align='left').alignment = Alignment(horizontal='left', vertical='top')
    field('D5', '收款人户名')
    field('E5:F5', data['supplier'])
    bank, separator, account = data['supplierBankAccount'].rpartition('；账号：')
    if separator and bank and account:
        field('D6', '银行账号')
        field('E6:F6', account).number_format = '@'
        field('D7', '开户行名称')
        field('E7:F7', bank)
    else:
        field('D6:D7', '开户行及账号')
        field('E6:F7', data['supplierBankAccount'])
    field('A8', '原因或用途')
    field('B8:F8', data['note'], align='left')
    methods = [name + ('（√）' if data.get('method') == name else '（  ）') for name in ('电汇', '支票', '其他')]
    field('A9:D9', '付款方式：  ' + '   '.join(methods), align='left')
    field('E9', '要求付款日期')
    field('F9')
    field('A10', '小写金额')
    field('B10:C10', amount).number_format = ('"¥" #,##0.00' if data['currency'] == 'CNY' else '"USD" #,##0.00')
    field('D10', '大写金额')
    field('E10:F10', data['amountWords'])
    field('A11', '其他要求')
    field('B11:F11', data['memo'], align='left')
    for column, label in [('A', '直接主管'), ('B:C', '总经理'), ('D', '财务'), ('E', '付款人'), ('F', '实际付款日期')]:
        first, last = column[0], column[-1]
        field(first+'12'+(':'+last+'12' if first != last else ''), label)
        field(first+'13'+(':'+last+'13' if first != last else ''))
    # Keep long notes and account names visible on paper, including wide Chinese characters.
    for row, text, chars, floor in [(8, data['note'], 48, 59), (11, data['memo'], 48, 39),
                                   (5, data['supplier'], 27, 28), (6, account or data['supplierBankAccount'], 27, 28),
                                   (7, bank, 27, 28), (10, data['amountWords'], 27, 39)]:
        ws.row_dimensions[row].height = max(floor, 19 * ((len(text) + chars - 1) // chars))
    ws.print_area = 'A1:F13'
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = ws.page_setup.fitToHeight = 1
    ws.print_options.horizontalCentered = True
    ws.page_margins = PageMargins(left=.35, right=.35, top=.35, bottom=.35, header=.15, footer=.16)
    ws.oddFooter.right.text = '采购单 ' + data['purchaseNo']
    temp = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix='.xlsx', delete=False) as stream:
            temp = Path(stream.name)
        wb.save(temp)
        os.replace(temp, path)
    finally:
        wb.close()
        if temp:
            temp.unlink(missing_ok=True)


def payment_form_dialog(parent, data):
    from tkinter import filedialog
    safe_number = re.sub(r'[^A-Za-z0-9_-]', '_', data['purchaseNo'])[:80]
    path = filedialog.asksaveasfilename(parent=parent, title='保存付款申请单',
        initialfile=f'付款申请单_{safe_number}.xlsx', defaultextension='.xlsx', filetypes=[('Excel 工作簿', '*.xlsx')])
    if path:
        write_payment_form(path, data)
    return bool(path)
