"""Local Windows release console for the existing KULON release pipeline."""
import os
from pathlib import Path
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from release_client import PYTHON, ROOT, WORK


SCOPES = {'仅客户端': 'client', '仅后台': 'backend', '客户端与后台': 'combined'}
MODES = {'查看计划': 'plan', '打包并预检': 'prepare', '正式发布': 'publish', '验证已发布版本': 'verify'}


def command(scope, mode, ref, job='', paused=False):
    args = [str(PYTHON), '-B', str(ROOT/'tools/release/release_client.py'),
            '--scope', scope, '--mode', mode, '--ref', ref]
    if scope != 'client':
        if not job or not Path(job).is_file():
            raise ValueError('请选择已审核的 backend-job.json')
        args += ['--backend-job', job]
        if mode == 'publish':
            if not paused:
                raise ValueError('后台切换前请核实业务已暂停写入')
            args.append('--writing-paused')
    return args


class ReleaseConsole:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue()
        self.active = False
        self.log_dir = WORK/'release-runs'
        self.scope = tk.StringVar(value='仅客户端')
        self.mode = tk.StringVar(value='查看计划')
        self.ref = tk.StringVar(value='HEAD')
        self.job = tk.StringVar()
        self.paused = tk.BooleanVar()
        self.status = tk.StringVar(value='就绪')
        root.title('KULON 发布工作台')
        root.geometry('850x620')
        root.minsize(690, 490)
        root.option_add('*Font', ('Microsoft YaHei UI', 10))
        shell = ttk.Frame(root, padding=20)
        shell.pack(fill='both', expand=True)
        ttk.Label(shell, text='KULON 发布工作台', font=('Microsoft YaHei UI', 21, 'bold'),
                  foreground='#125b49').pack(anchor='w')
        ttk.Label(shell, text='构建、上传、切换及验证').pack(anchor='w', pady=(2, 14))

        form = ttk.Frame(shell)
        form.pack(fill='x')
        form.columnconfigure(1, weight=1)
        self.inputs = {}
        for row, (key, label, value, choices) in enumerate((
            ('scope', '发布范围', self.scope, SCOPES),
            ('mode', '操作', self.mode, MODES),
            ('ref', 'Git 分支或提交', self.ref, None),
            ('job', '后台任务包', self.job, None),
        )):
            ttk.Label(form, text=label).grid(row=row, column=0, sticky='w', pady=4, padx=(0, 12))
            widget = (ttk.Combobox(form, textvariable=value, values=tuple(choices), state='readonly')
                      if choices else ttk.Entry(form, textvariable=value))
            widget.grid(row=row, column=1, sticky='ew', pady=4)
            self.inputs[key] = widget
            if choices:
                widget.bind('<<ComboboxSelected>>', self.selection_changed)
        self.browse = ttk.Button(form, text='选择…', command=self.choose_job)
        self.browse.grid(row=3, column=2, padx=(8, 0))
        self.pause = ttk.Checkbutton(form, text='已确认业务暂停写入，可以切换后台', variable=self.paused)
        self.pause.grid(row=4, column=1, sticky='w', pady=6)

        action = ttk.Frame(shell)
        action.pack(fill='x', pady=(8, 12))
        self.run_button = ttk.Button(action, text='执行', command=self.start)
        self.run_button.pack(side='left')
        ttk.Button(action, text='打开日志目录', command=self.open_logs).pack(side='left', padx=8)
        ttk.Label(action, textvariable=self.status).pack(side='right')
        pane = ttk.Frame(shell)
        pane.pack(fill='both', expand=True)
        self.log = tk.Text(pane, state='disabled', wrap='word', bg='#f4f6f8', fg='#1d2939',
                           relief='flat', padx=12, pady=10)
        bar = ttk.Scrollbar(pane, orient='vertical', command=self.log.yview)
        bar.pack(side='right', fill='y')
        self.log.configure(yscrollcommand=bar.set)
        self.log.pack(side='left', fill='both', expand=True)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.update_inputs()
        root.after(100, self.poll)

    def choose_job(self):
        path = filedialog.askopenfilename(parent=self.root, title='选择后台任务包',
                                          initialdir=WORK, filetypes=[('任务 JSON', '*.json')])
        if path:
            self.job.set(path)
            self.paused.set(False)

    def selection_changed(self, _event):
        self.paused.set(False)
        self.update_inputs()

    def update_inputs(self):
        backend = self.scope.get() != '仅客户端'
        for key, widget in self.inputs.items():
            state = 'readonly' if key in ('scope', 'mode') else 'normal'
            widget.configure(state='disabled' if self.active or (key == 'job' and not backend) else state)
        self.browse.configure(state='normal' if backend and not self.active else 'disabled')
        self.pause.configure(state='normal' if backend and self.mode.get() == '正式发布' and not self.active else 'disabled')
        self.run_button.configure(state='disabled' if self.active else 'normal', text=self.mode.get())

    def write(self, text):
        self.log.configure(state='normal')
        self.log.insert('end', text+'\n')
        self.log.see('end')
        self.log.configure(state='disabled')

    def start(self):
        mode = MODES[self.mode.get()]
        try:
            if not PYTHON.is_file():
                raise ValueError('找不到本工作区的批准构建环境')
            args = command(SCOPES[self.scope.get()], mode, self.ref.get().strip() or 'HEAD',
                           self.job.get(), self.paused.get())
        except ValueError as error:
            messagebox.showerror('无法执行', str(error), parent=self.root)
            return
        if mode == 'publish' and not messagebox.askyesno(
                '确认正式发布', f'发布范围为「{self.scope.get()}」。继续切换线上版本？', parent=self.root):
            return
        self.active = True
        self.paused.set(False)
        self.log_dir = WORK/'release-runs'
        self.status.set('执行中')
        self.update_inputs()
        self.write(f'正在执行 {self.mode.get()} · {self.scope.get()}')
        threading.Thread(target=self.worker, args=(args,), daemon=True).start()

    def worker(self, args):
        code = 1
        try:
            with subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, encoding='utf-8', errors='replace',
                                  env=dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1'),
                                  creationflags=subprocess.CREATE_NO_WINDOW) as process:
                for line in process.stdout:
                    self.events.put(('line', line.rstrip()))
                code = process.wait()
        except OSError as error:
            self.events.put(('line', str(error)))
        finally:
            self.events.put(('done', code))

    def poll(self):
        while not self.events.empty():
            kind, value = self.events.get_nowait()
            if kind == 'line':
                self.write(value)
                if value.startswith('LOG_DIR='):
                    self.log_dir = Path(value.split('=', 1)[1])
            else:
                self.active = False
                self.status.set('已完成' if value == 0 else '执行失败 · 请查看日志')
                self.update_inputs()
        self.root.after(100, self.poll)

    def open_logs(self):
        os.startfile(self.log_dir if self.log_dir.is_dir() else WORK)

    def close(self):
        if self.active:
            messagebox.showinfo('发布正在运行', '本轮执行完成后即可关闭窗口。', parent=self.root)
        else:
            self.root.destroy()


if __name__ == '__main__':
    window = tk.Tk()
    ReleaseConsole(window)
    window.mainloop()
