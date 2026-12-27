"""Bulletin bridge: local PNG composition plus server-side form record saving."""
from base64 import b64encode
from datetime import date
from decimal import Decimal
from pathlib import Path
import hashlib
import json
import os
import re
import threading
import uuid
from .renderer import compose, validate, template_config


def save_new(path, content):
    path = Path(path)
    if path.suffix.lower() != '.png' or not path.parent.is_dir():
        raise ValueError('请选择 PNG 保存位置')
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise ValueError('文件已存在，请更换文件名后保存') from None
    try:
        with os.fdopen(descriptor, 'wb') as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return str(path)


class BulletinBridge:
    def __init__(self, client, root, output_directory=''):
        self.client, self.root = client, root
        self.identity = (client.token, client.username)
        self.output_directory = str(output_directory or '')
        self.lock = threading.RLock()
        self.closed = False
        self.last_png = b''
        self.last_revision = self.last_form_hash = None
        self.filename = 'KULON_喜报.png'

    def close(self):
        with self.lock:
            self.closed = True
            self.last_png = b''
            self.last_form_hash = None
        from .renderer import image_data
        image_data.cache_clear()

    def check(self):
        if self.closed or self.identity != (self.client.token, self.client.username):
            raise PermissionError('登录状态已变化，请重新打开喜报')

    def choose_path(self):
        from tkinter import filedialog
        done = threading.Event()
        result = {'path': '', 'error': None}
        def open_dialog():
            try:
                self.check()
                result['path'] = filedialog.asksaveasfilename(parent=self.root, defaultextension='.png',
                    filetypes=[('PNG 图片', '*.png')], initialdir=self.output_directory or None,
                    initialfile=self.filename, title='保存高清喜报')
            except Exception as error:
                result['error'] = error
            finally:
                done.set()
        self.root.after(0, open_dialog)
        if not done.wait(300):
            raise ValueError('保存位置选择超时，请重试')
        if result['error']:
            raise result['error']
        return result['path']

    def invoke(self, payload=None):
        try:
            self.check()
            if not isinstance(payload, dict) or set(payload) != {'action', 'data'}:
                raise ValueError('请求格式无效')
            if len(json.dumps(payload, ensure_ascii=False)) > 15_000_000:
                raise ValueError('头像图片过大，请选择较小的图片')
            action, data = payload['action'], payload['data']
            if not isinstance(data, dict) or set(data) != {'form', 'revision'}:
                raise ValueError('此操作未开放')
            form_hash = hashlib.sha256(json.dumps(data['form'], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            if action == 'render':
                with self.lock:
                    self.check()
                    png = compose(data['form'], preview=True)
                    self.last_png, self.last_revision, self.last_form_hash = png, data['revision'], form_hash
                width, height = template_config(data['form'].get('template', 'order-share'))['size']
                result = {'image': 'data:image/png;base64,' + b64encode(png).decode('ascii'),
                          'revision': data['revision'], 'width': width, 'height': height}
            elif action == 'save':
                fields = validate(data['form'], preview=False)
                with self.lock:
                    self.check()
                    if data['revision'] != self.last_revision or form_hash != self.last_form_hash or not self.last_png:
                        raise ValueError('预览尚未更新，请等待最新预览后再导出')
                    png = self.last_png
                    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(data['form']['name'])).strip(' .')[:50]
                    kind = template_config(fields['template'])['name']
                    self.filename = f'KULON_{name}_{kind}_{date.today():%Y%m%d}.png'
                path = self.choose_path()
                self.check()
                if not path:
                    result = {'cancelled': True, 'path': ''}
                else:
                    saved_path = save_new(path, png)
                    record_form = {
                        'template': fields['template'],
                        'name': fields['name'],
                        'country': fields['country'],
                        'customer': fields['customer'],
                        'amount': format(Decimal(str(data['form']['amount']).replace(',', '').strip()), ',f'),
                        'currency': fields['currency'],
                        'share': fields['share'],
                    }
                    server_saved = False
                    server_error = ''
                    server_record = None
                    if callable(getattr(self.client, 'call', None)) and getattr(self.client, 'token', ''):
                        try:
                            reply = self.client.call('bulletin.save_record', {
                                'request_id': uuid.uuid4().hex,
                                'form': record_form,
                            })
                            server_saved = True
                            if isinstance(reply, dict):
                                server_record = reply.get('record')
                        except Exception as error:
                            server_error = str(error)[:180] or '服务器保存失败'
                    else:
                        server_error = '未登录或未连接服务器'
                    result = {
                        'cancelled': False,
                        'path': saved_path,
                        'server_saved': server_saved,
                        'server_error': server_error,
                        'record': server_record,
                    }
            else:
                raise ValueError('此操作未开放')
            self.check()
            return {'ok': True, 'result': result}
        except Exception as error:
            message = str(error)[:180] if isinstance(error, (ValueError, PermissionError)) else '操作失败，请检查图片文件、保存目录及写入权限后重试'
            return {'ok': False, 'error': {'message': message}}
