from pathlib import Path
from modules.embedded_webview import EmbeddedDesktop, LocalAssetHandler, CONTENT_SECURITY_POLICY
from .bridge import ProcurementBridge
from .domain import PAGES
from .schemas import attachment_content

ROOT = Path(__file__).with_name('web') / 'dist'
PREFIX = '/procurement/web/'


class AssetHandler(LocalAssetHandler):
    root = ROOT
    prefix = PREFIX


class ProcurementDesktop(EmbeddedDesktop):
    pages = PAGES
    handler = AssetHandler
    bridge_type = ProcurementBridge
    rpc_name = 'procurement_rpc'

    def expose_actions(self):
        self.view.expose(self.save_attachment, name='procurement_save_attachment', timeout=300)
        if self.bridge.page == 'supplier-lists':
            self.view.expose(self.save_payment_form, name='procurement_save_payment_form', timeout=300)
        if self.bridge.page == 'suppliers':
            self.view.expose(self.supplier_file, name='procurement_supplier_file', timeout=300)

    def save_payment_form(self, payload):
        from .payment_form import payment_form_dialog
        if self.bridge.closed or self.bridge.identity != (self.bridge.client.token, self.bridge.client.username):
            return {'ok': False, 'message': '登录状态已变化，请重新打开采购模块'}
        try:
            saved = payment_form_dialog(self.parent.winfo_toplevel(), payload)
            return {'ok': True, 'saved': saved}
        except OSError:
            return {'ok': False, 'message': '文件可能已打开，或所选目录不可写'}
        except (KeyError, TypeError, ValueError, ArithmeticError):
            return {'ok': False, 'message': '付款申请数据或文件名无效'}

    def supplier_file(self, payload):
        from tkinter import filedialog
        from .supplier_import import read_suppliers, save_template

        if self.bridge.closed or self.bridge.identity != (self.bridge.client.token, self.bridge.client.username):
            return {'ok': False, 'message': '登录状态已变化，请重新打开采购模块'}
        parent = self.parent.winfo_toplevel()
        try:
            if payload == 'template':
                path = filedialog.asksaveasfilename(parent=parent, title='保存供应商导入模板',
                    initialfile='供应商导入模板.xlsx', defaultextension='.xlsx', filetypes=[('Excel', '*.xlsx')])
                if path:
                    if Path(path).suffix.lower() != '.xlsx':
                        raise ValueError('请将模板保存为 .xlsx 文件')
                    save_template(path)
                return {'ok': True, 'result': bool(path)}
            if payload != 'open':
                raise ValueError('未知的供应商文件操作')
            path = filedialog.askopenfilename(parent=parent, title='选择供应商资料',
                filetypes=[('供应商表格', '*.xlsx *.csv'), ('Excel', '*.xlsx'), ('CSV', '*.csv')])
            result = {'name': Path(path).name, 'rows': read_suppliers(path)} if path else None
            return {'ok': True, 'result': result}
        except ValueError as error:
            return {'ok': False, 'message': str(error)}
        except OSError:
            return {'ok': False, 'message': '无法读写文件，请检查文件权限或关闭占用文件的程序'}
        except Exception:
            return {'ok': False, 'message': '无法读取工作簿，请检查文件是否损坏或加密后重新选择'}

    def save_attachment(self, payload):
        from tkinter import filedialog

        if self.bridge.closed or self.bridge.identity != (self.bridge.client.token, self.bridge.client.username):
            return {'ok': False, 'message': '登录状态已变化，请重新打开采购模块'}
        try:
            name, content = attachment_content(payload)
            extension = Path(name).suffix
            target = filedialog.asksaveasfilename(parent=self.parent.winfo_toplevel(), title='保存采购单附件',
                                                  initialfile=name, defaultextension=extension)
            if not target:
                return {'ok': True, 'saved': False}
            if Path(target).suffix.lower() != extension.lower():
                return {'ok': False, 'message': '请保留附件原有的文件扩展名'}
            Path(target).write_bytes(content)
            return {'ok': True, 'saved': True}
        except ValueError as error:
            return {'ok': False, 'message': str(error)}
        except OSError:
            return {'ok': False, 'message': '无法保存附件，请检查目标路径和写入权限'}
