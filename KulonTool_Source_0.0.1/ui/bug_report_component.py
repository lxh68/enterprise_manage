"""Desktop ticket submission/history and durable response notifications."""
import base64
import io
import threading
import tkinter as tk
import uuid
from datetime import datetime
from ui import components as ttk, feedback
from ui.grid_table import GridTreeview
from core import bug_reporting as support

STATES={'new':'待处理','processing':'处理中','resolved':'已解决'}


class BugReportComponent:
    def __init__(self, app):
        self.app,self.root=app,app.root
        self.images=[];self.request_id=uuid.uuid4().hex
        self.rows={};self.notified=set();self.busy=False;self.polling=False

    def work(self, task, done, failed=None):
        def worker():
            try:
                result=task()
                self.app._post_to_ui(lambda value=result:done(value))
            except Exception as exc:
                message=str(exc)
                self.app._post_to_ui(lambda value=message:(failed or self.error)(value))
        threading.Thread(target=worker,daemon=True,name='kulon-support').start()

    def error(self, message):
        self.status.set(message or '工单服务暂不可用')

    def setup(self, parent):
        main=ttk.Frame(parent,padding=16);main.pack(fill='both',expand=True)
        main.columnconfigure(0,weight=2);main.columnconfigure(1,weight=3);main.rowconfigure(0,weight=1)
        form=ttk.LabelFrame(main,text='提交 BUG',padding=16)
        form.grid(row=0,column=0,sticky='nsew',padx=(0,12))
        self.title=tk.StringVar();self.module=tk.StringVar(value='工作台');self.status=tk.StringVar(value='描述发生了什么、如何复现，并附上截图。请勿上传密码等敏感内容。')
        ttk.Label(form,text='问题标题').pack(anchor='w')
        ttk.Entry(form,textvariable=self.title).pack(fill='x',pady=(6,14))
        ttk.Label(form,text='发生位置').pack(anchor='w')
        ttk.Combobox(form,textvariable=self.module,values=('报价单','PI 形式发票','CI & PL','运费计算器','搜索型号','费率维护','运费报价','设置','其他')).pack(fill='x',pady=(6,14))
        ttk.Label(form,text='问题描述（操作步骤、实际结果、期望结果）').pack(anchor='w')
        self.description=tk.Text(form,height=10,wrap='word',relief='solid',borderwidth=1)
        self.description.pack(fill='both',expand=True,pady=(6,12))
        actions=ttk.Frame(form);actions.pack(fill='x')
        ttk.Button(actions,text='添加图片',command=self.choose_images).pack(side='left')
        ttk.Button(actions,text='粘贴截图',command=self.paste_image).pack(side='left',padx=6)
        ttk.Button(actions,text='删除选中图片',command=self.remove_image).pack(side='left')
        self.image_list=tk.Listbox(form,height=5,exportselection=False,relief='solid',borderwidth=1)
        self.image_list.pack(fill='x',pady=8)
        ttk.Label(form,text='最多5张，单张自动压缩至2MB以内。',style='Muted.TLabel').pack(anchor='w')
        self.submit=ttk.Button(form,text='提交 BUG',role='Primary',command=self.send)
        self.submit.pack(fill='x',pady=(16,0))
        self.reset=ttk.Button(form,text='清空表单',command=self.clear)
        self.reset.pack(fill='x',pady=(6,0))
        history=ttk.LabelFrame(main,text='我的工单',padding=16)
        history.grid(row=0,column=1,sticky='nsew')
        top=ttk.Frame(history);top.pack(fill='x',pady=(0,12))
        ttk.Label(top,text='双击查看描述、图片及处理结果').pack(side='left')
        ttk.Button(top,text='刷新',command=self.refresh).pack(side='right')
        self.tree=GridTreeview(history,columns=('number','title','status','date'),show='headings',height=18)
        for key,title,width in (('number','编号',160),('title','问题',230),('status','状态',80),('date','更新时间',145)):
            self.tree.heading(key,text=title);self.tree.column(key,width=width,minwidth=70,anchor='w')
        self.tree.pack(fill='both',expand=True)
        self.tree.bind('<Double-1>',self.open_selected)
        ttk.Button(history,text='查看选中工单',command=self.open_selected).pack(anchor='e',pady=10)
        ttk.Label(main,textvariable=self.status,style='Muted.TLabel',wraplength=1100).grid(row=1,column=0,columnspan=2,sticky='w',pady=(12,0))
        self.root.after(2500,self.poll)

    def set_default_module(self, previous):
        if previous and not self.title.get() and not self.description.get('1.0','end').strip():
            self.module.set(previous)
        self.refresh()

    def add(self, image):
        if len(self.images)>=5:raise ValueError('每个工单最多5张图片')
        self.images.append(image);self.image_list.insert('end',image['name'])

    def choose_images(self):
        from tkinter import filedialog
        for filename in filedialog.askopenfilenames(parent=self.root,title='选择本机截图',filetypes=[('图片','*.png *.jpg *.jpeg *.bmp *.webp')]):
            try:self.add(support.image_file(filename))
            except Exception as exc:feedback.showwarning('无法添加图片',str(exc),parent=self.root);break

    def paste_image(self):
        try:
            from PIL import Image,ImageGrab
            value=ImageGrab.grabclipboard()
            if not isinstance(value,Image.Image):raise ValueError('剪贴板中没有截图，请先使用截图工具复制图片')
            self.add(support.prepare_image(value,'截图-'+str(len(self.images)+1)+'.png'))
        except Exception as exc:feedback.showwarning('无法粘贴截图',str(exc),parent=self.root)

    def remove_image(self):
        selected=self.image_list.curselection()
        if selected:
            index=selected[0];self.images.pop(index);self.image_list.delete(index)

    def clear(self):
        if self.busy:return
        self.title.set('');self.description.delete('1.0','end');self.images.clear();self.image_list.delete(0,'end');self.request_id=uuid.uuid4().hex

    def send(self):
        if self.busy:return
        from version import APP_VERSION
        title,description=self.title.get().strip(),self.description.get('1.0','end').strip()
        if not title or not description or len(title)>120 or len(description)>6000:
            feedback.showwarning('请完善问题描述','标题需1–120字，描述需1–6000字。',parent=self.root);return
        payload={'request_id':self.request_id,'title':title,'description':description,'module':self.module.get(),
                 'version':APP_VERSION,'images':list(self.images)}
        self.busy=True;self.submit.configure(state='disabled');self.reset.configure(state='disabled');self.status.set('正在提交，请勿重复点击…')
        def finish(ticket):
            self.busy=False;self.submit.configure(state='normal');self.reset.configure(state='normal')
            self.clear();self.refresh();self.status.set('提交成功：'+ticket['number'])
            feedback.showinfo('BUG 已提交','工单号：'+ticket['number']+'\n管理员处理后，你会在客户端收到提醒。',parent=self.root)
        def failed(message):
            self.busy=False;self.submit.configure(state='normal');self.reset.configure(state='normal')
            self.status.set('提交未确认：'+message+'。已保留内容，请先刷新工单列表核对，原样重试不会重复创建。')
        self.work(lambda:support.call('create',payload),finish,failed)

    @staticmethod
    def date(value):
        try:return datetime.fromisoformat(value).astimezone().strftime('%m-%d %H:%M')
        except ValueError:return value

    def refresh(self):
        def done(result):
            self.tree.delete(*self.tree.get_children());self.rows={}
            for ticket in result['tickets']:
                item=self.tree.insert('','end',values=(ticket['number'],ticket['title'],STATES[ticket['status']],self.date(ticket['updated_at'])))
                self.rows[item]=ticket
            self.status.set('已加载 '+str(len(self.rows))+' 单；仅显示当前账号有权查看的最近50单。')
        self.work(lambda:support.call('list'),done)

    def open_selected(self, event=None):
        selected=self.tree.selection()
        if selected and selected[0] in self.rows:self.details(self.rows[selected[0]]['id'])

    def details(self, identity):
        self.work(lambda:support.call('get',{'id':identity}),self.show_details)

    def show_details(self, ticket):
        dialog=ttk.Toplevel(self.root);dialog.title(ticket['number']+' · '+STATES[ticket['status']]);dialog.geometry('760x650');dialog.transient(self.root)
        body=ttk.Frame(dialog,padding=20);body.pack(fill='both',expand=True)
        ttk.Label(body,text=ticket['title'],font=('Microsoft YaHei UI',13,'bold')).pack(anchor='w')
        ttk.Label(body,text=ticket['module']+' · '+ticket['version']+' · '+self.date(ticket['created_at']),style='Muted.TLabel').pack(anchor='w',pady=8)
        content=tk.Text(body,wrap='word',height=16);content.pack(fill='both',expand=True)
        content.insert('1.0',ticket['description']+'\n\n处理状态：'+STATES[ticket['status']]+'\n处理结果：\n'+(ticket['reply'] or '等待管理员处理'))
        content.configure(state='disabled')
        image_bar=ttk.Frame(body);image_bar.pack(fill='x',pady=12)
        for image in ticket['images']:
            ttk.Button(image_bar,text=image['name'],command=lambda i=image:self.show_image(ticket['id'],i)).pack(side='left',padx=3)
        ttk.Button(body,text='关闭',command=dialog.destroy).pack(anchor='e')
        self.ack([ticket])

    def show_image(self, identity, image):
        def display(result):
            from PIL import Image,ImageTk
            value=Image.open(io.BytesIO(base64.b64decode(result['content'])));value.thumbnail((1000,750))
            dialog=ttk.Toplevel(self.root);dialog.title(result['name']);photo=ImageTk.PhotoImage(value,master=dialog)
            label=ttk.Label(dialog,image=photo);label.image=photo;label.pack(padx=12,pady=12)
        self.work(lambda:support.call('image',{'id':identity,'image_id':image['id']}),display)

    def ack(self, tickets):
        def task():
            for ticket in tickets:support.call('ack',{'id':ticket['id'],'revision':ticket['revision']})
        self.work(task,lambda _:None,lambda _:None)

    def poll(self):
        if not self.root.winfo_exists():return
        def again():
            self.polling=False
            if self.root.winfo_exists():self.root.after(60000,self.poll)
        def done(tickets):
            fresh=[t for t in tickets if (t['id'],t['revision']) not in self.notified]
            if fresh:
                self.notified.update((t['id'],t['revision']) for t in fresh)
                toast=ttk.Toplevel(self.root);toast.title('BUG 工单有处理结果');toast.geometry('440x210');toast.transient(self.root)
                body=ttk.Frame(toast,padding=18);body.pack(fill='both',expand=True)
                ttk.Label(body,text=str(len(fresh))+' 份工单有新处理结果',font=('Microsoft YaHei UI',11,'bold')).pack(anchor='w')
                ttk.Label(body,text=fresh[0]['number']+'\n'+fresh[0]['title'],wraplength=400).pack(anchor='w',pady=14)
                ttk.Button(body,text='查看处理结果',command=lambda:(toast.destroy(),self.details(fresh[0]['id']))).pack(side='left')
                ttk.Button(body,text='知道了',command=lambda:(self.ack(fresh),toast.destroy())).pack(side='right')
            again()
        self.polling=True
        self.work(lambda:support.call('notifications'),done,lambda _:again())
