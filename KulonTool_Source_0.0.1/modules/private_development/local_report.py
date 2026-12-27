"""Workstation-only cumulative ledger under the salesperson's chosen output directory."""
from pathlib import Path
import hashlib
import os
import tempfile
from openpyxl import Workbook, load_workbook

HEADERS = ('客户ID', '客户名称', '国家', '所属人', '联系人', '邮箱', '电话', '官网',
           '客户状态', '客户阶段', '孚盟营销状态', '营销资格', '判断原因', '最后跟进时间')


class PrivateCustomerReport:
    def __init__(self, username):
        self.identity = hashlib.sha256(username.casefold().encode()).hexdigest()[:16]

    def sync(self, directory, rows):
        root = Path(directory); root.mkdir(parents=True, exist_ok=True)
        path = root/f'私域客户开发统计_{self.identity}.xlsx'
        book = load_workbook(path) if path.exists() else Workbook()
        temporary = None
        try:
            sheet = book.active
            if sheet.cell(1, 1).value is None:
                for index, title in enumerate(HEADERS, 1):
                    sheet.cell(1, index, title)
                sheet.freeze_panes = 'A2'
            elif tuple(c.value for c in sheet[1]) != HEADERS:
                raise ValueError('私域统计表表头已变化，保留原文件，请核对后重试')
            by_id = {str(sheet.cell(i, 1).value): i for i in range(2, sheet.max_row+1)}
            for row in rows:
                labels = row['labels']; decision = row['eligibility']
                values = (row['id'], row['custName'], labels['countryId'], labels['ownerCtId'],
                          row['contName'], row['mailAddress'], row['mobile'] or row['tel'], row['web'],
                          labels['custState'], labels['custStage'], row.get('marketing_label', ''),
                          decision['status'], decision['reason'], row['lastTrackDate'])
                target = by_id.get(row['id'])
                if target is None:
                    target = sheet.max_row+1; by_id[row['id']] = target
                for column, value in enumerate(values, 1):
                    cell = sheet.cell(target, column)
                    cell.value = str(value or '')
                    cell.data_type = 's'  # CRM text must never become a formula.
            sheet.auto_filter.ref = sheet.dimensions
            for column in 'ABCDEFGHIJKLMN':
                sheet.column_dimensions[column].width = 24 if column not in 'BM' else 42
            descriptor, name = tempfile.mkstemp(prefix='.private-report-', suffix='.xlsx', dir=root)
            os.close(descriptor); temporary = Path(name)
            book.save(temporary); book.close()
            os.replace(temporary, path); temporary = None
            return path
        finally:
            book.close()
            if temporary is not None:
                temporary.unlink(missing_ok=True)
