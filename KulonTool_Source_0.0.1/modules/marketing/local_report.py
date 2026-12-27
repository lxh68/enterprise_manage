"""Workstation-only customer ledger using the employee's selected output directory."""
import hashlib
import os
from pathlib import Path
import tempfile
import threading

from modules.marketing.store import now
from modules.marketing.report_details import contact_details

HEADERS = ['客户标识', '企业名称', '国家', '业务区域', '官网', '联系方式及来源', '状态', '匹配分',
           '孚盟去重', '推荐模板', '已核实业务', '邮件正文草稿', '营销状态', '发现时间', '更新时间']
_LOCK = threading.Lock()


class LocalCustomerReport:
    def __init__(self, username, directory_provider):
        self.username = username.strip().casefold()
        if not self.username:
            raise ValueError('请先登录再建立客户统计表。')
        self.directory_provider = directory_provider

    def sync(self, leads, region='', removed=()):
        from openpyxl import Workbook, load_workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        directory = self.directory_provider()
        if not directory:
            raise ValueError('请先在设置中选择本地文件保存位置。')
        directory = Path(directory).expanduser()
        if not directory.is_absolute():
            raise ValueError('客户统计表需要使用完整的本地保存路径。')
        directory.mkdir(parents=True, exist_ok=True)
        identity = hashlib.sha256(self.username.encode()).hexdigest()[:12]
        target = directory / f'营销获客统计_{identity}.xlsx'
        with _LOCK:
            records = {}
            if target.exists():
                old = load_workbook(target, read_only=True, data_only=False)
                try:
                    if old.properties.identifier != 'kulon-marketing:'+self.username:
                        raise ValueError('同名文件不是当前账号的自动统计表，未覆盖。')
                    if old.active.title != '客户统计' or list(next(old.active.values)) != HEADERS:
                        raise ValueError('统计表列结构已改变，未覆盖，请备份后恢复列结构。')
                    records = {row[0]: list(row) for row in old.active.iter_rows(min_row=2, values_only=True) if row[0]}
                finally:
                    old.close()
            # Customers deleted by the salesperson leave the workstation ledger too.
            for identity in removed:
                records.pop(identity, None)
            book = Workbook()
            book.properties.identifier = 'kulon-marketing:'+self.username
            book.properties.creator = 'KULON Tool'
            sheet = book.active
            sheet.title = '客户统计'
            sheet.append(HEADERS)
            unique = {lead['id']: lead for lead in leads}
            for lead in unique.values():
                result = lead.get('analysis') or {}
                draft = lead.get('draft', {}).get('content', {}).get('content', {})
                values = [lead['id'], lead.get('name', ''), lead.get('country', ''), region,
                          lead.get('url', ''), contact_details(lead),
                          result.get('decision', {}).get('grade', lead.get('status', '待分析')),
                          lead.get('score', 0), lead.get('duplicate', '待核查'),
                          result.get('strategy', {}).get('template', ''), '\n'.join(result.get('facts', [])),
                          '\n\n'.join(str(draft.get(k, '')) for k in ('intro', 'fit_reason', 'next_step')),
                          '已生成草稿，未发送' if draft else '尚未生成草稿', lead.get('created_at', ''), now()]
                records[lead['id']] = values
            for values in records.values():
                sheet.append(values)
            for row in sheet.iter_rows():
                for cell in row:
                    # Website/AI content is text, never an Excel formula.
                    if isinstance(cell.value, str):
                        cell.value = ''.join(c for c in cell.value[:32000] if ord(c) >= 32 or c in '\n\r\t')
                        cell.data_type = 's'
                    cell.alignment = Alignment(vertical='top', wrap_text=True)
            for cell in sheet[1]:
                cell.fill = PatternFill('solid', fgColor='16815F')
                cell.font = Font(color='FFFFFF', bold=True)
            widths = [26, 34, 16, 16, 38, 60, 18, 10, 38, 30, 60, 65, 26, 26, 26]
            from openpyxl.utils import get_column_letter
            for index, width in enumerate(widths, 1):
                sheet.column_dimensions[get_column_letter(index)].width = width
            sheet.freeze_panes = 'C2'
            sheet.auto_filter.ref = sheet.dimensions
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=directory, prefix='.kulon-marketing-', suffix='.xlsx', delete=False) as handle:
                    temporary = Path(handle.name)
                book.save(temporary)
                os.replace(temporary, target)
            except PermissionError:
                raise ValueError('客户信息已保留；统计表被占用或目录不可写，请关闭表格后点击刷新重试。') from None
            finally:
                book.close()
                if temporary and temporary.exists():
                    temporary.unlink()
        return target
