from ui.components import Canvas, Toplevel
"""Administrator department and membership editor over the fixed service API."""
from copy import deepcopy
import tkinter as tk
from ui import feedback as messagebox
from ui import components as ttk
import uuid

from controlled.client import get_client, RemoteError
from core import auth
from ui.dialogs import fit_toplevel_to_screen


def open_department_management(parent, current_user):
    if current_user.get('role') != 'admin':
        messagebox.showerror('权限不足', '只有管理员可以管理部门。', parent=parent)
        return
    window = Toplevel(parent)
    window.title('部门与功能权限 - 管理员')
    window.transient(parent)
    fit_toplevel_to_screen(window, width=1000, height=690, min_width=760, min_height=480)
    state = {'document': None, 'revision': None, 'features': [], 'users': []}
    notes = tk.StringVar(value='页面和相应操作需同时勾选；部门不扩大客户区域或单据归属范围。')
    ttk.Label(window, textvariable=notes, wraplength=920, padding=10).pack(fill='x')
    tabs = ttk.Notebook(window)
    tabs.pack(fill='both', expand=True, padx=10)
    departments, members = ttk.Frame(tabs, padding=8), ttk.Frame(tabs, padding=8)
    tabs.add(departments, text='部门与功能'); tabs.add(members, text='人员归属')
    departments.columnconfigure(1, weight=1); departments.rowconfigure(0, weight=1)
    tree = ttk.Treeview(departments, columns=('name', 'enabled', 'members'), show='headings', selectmode='browse', height=12)
    for key, title, width in [('name', '部门', 130), ('enabled', '状态', 60), ('members', '人数', 60)]:
        tree.heading(key, text=title); tree.column(key, width=width)
    tree.grid(row=0, column=0, sticky='nsew', padx=(0, 10))
    form = ttk.Frame(departments)
    form.grid(row=0, column=1, sticky='nsew'); form.columnconfigure(1, weight=1); form.rowconfigure(2, weight=1)
    name, enabled = tk.StringVar(), tk.BooleanVar(value=True)
    ttk.Label(form, text='部门名称：').grid(row=0, column=0, sticky='w')
    ttk.Entry(form, textvariable=name).grid(row=0, column=1, sticky='ew')
    ttk.Checkbutton(form, text='部门启用', variable=enabled).grid(row=1, column=1, sticky='w', pady=6)
    canvas = Canvas(form, highlightthickness=0)
    canvas.grid(row=2, column=0, columnspan=2, sticky='nsew')
    scroll = ttk.Scrollbar(form, orient='vertical', command=canvas.yview)
    scroll.grid(row=2, column=2, sticky='ns'); canvas.configure(yscrollcommand=scroll.set)
    checks = ttk.Frame(canvas); item = canvas.create_window((0, 0), window=checks, anchor='nw')
    checks.bind('<Configure>', lambda _e: canvas.configure(scrollregion=canvas.bbox('all')))
    canvas.bind('<Configure>', lambda e: canvas.itemconfigure(item, width=e.width))
    variables = {}
    user_tree = ttk.Treeview(members, columns=('username', 'name', 'department'), show='headings', selectmode='browse')
    for key, title in [('username', '账号'), ('name', '中文姓名'), ('department', '所属部门')]:
        user_tree.heading(key, text=title)
    user_tree.pack(fill='both', expand=True)
    member_bar = ttk.Frame(members, padding=(0, 10)); member_bar.pack(fill='x')
    ttk.Label(member_bar, text='分配到：').pack(side='left')
    selected_department = tk.StringVar()
    choices = ttk.Combobox(member_bar, textvariable=selected_department, state='readonly', width=28)
    choices.pack(side='left', padx=8)
    choice_map = {}

    def selected_row():
        selection = tree.selection()
        if not selection or state['document'] is None:
            return None
        return next((r for r in state['document']['departments'] if r['id'] == selection[0]), None)

    def select_department(_event=None):
        row = selected_row()
        if row is None:
            return
        name.set(row['name']); enabled.set(row['enabled'])
        for child in checks.winfo_children():
            child.destroy()
        variables.clear(); last_group = None
        for feature in state['features']:
            if feature['group'] != last_group:
                ttk.Label(checks, text=feature['group']).pack(anchor='w', pady=(10, 3))
                last_group = feature['group']
            variable = tk.BooleanVar(value=feature['required'] or feature['key'] in row['permissions'])
            variables[feature['key']] = variable
            ttk.Checkbutton(checks, text=feature['name'], variable=variable,
                            state='disabled' if feature['required'] else 'normal').pack(anchor='w', pady=2)

    def render(select=None):
        tree.delete(*tree.get_children()); user_tree.delete(*user_tree.get_children())
        document = state['document']; by_id = {row['id']: row for row in document['departments']}
        for row in document['departments']:
            count = sum(d == row['id'] for d in document['assignments'].values())
            tree.insert('', 'end', iid=row['id'], values=(row['name'], '启用' if row['enabled'] else '停用', count))
        choice_map.clear(); choice_map['未分配（仅个人设置）'] = ''
        for row in document['departments']:
            choice_map[row['name'] + ('' if row['enabled'] else '（停用）')] = row['id']
        choices.configure(values=list(choice_map)); selected_department.set(next(iter(choice_map)))
        for user in state['users']:
            key = user['username'].casefold(); department = by_id.get(document['assignments'].get(key))
            label = '管理员（独立角色）' if user['role'] == 'admin' else department['name'] if department else '未分配'
            user_tree.insert('', 'end', iid=user['username'], values=(user['username'], user.get('display_name', ''), label))
        children = tree.get_children()
        if children:
            tree.selection_set(select if select in children else children[0]); select_department()

    def refresh(*, show_error=True):
        try:
            snapshot = get_client().call('departments.read')
            users = auth.load_users()
            state.update(snapshot); state['users'] = users
            render()
            notes.set('已读取服务器配置。更改后请保存；员工点击“设置 → 刷新页面”即可更新功能。页面和操作需同时勾选。')
            return True
        except (RemoteError, OSError, ValueError) as exc:
            if show_error:
                notes.set('读取服务器配置失败，请检查连接后刷新重试。')
                messagebox.showerror('无法读取部门配置', str(exc), parent=window)
            return False

    def persist(document, select=None, action='部门配置'):
        try:
            get_client().call('departments.save', {'revision': state['revision'], 'document': document})
        except (RemoteError, OSError, ValueError) as exc:
            notes.set(action + '保存未确认，请先刷新核对服务器结果。')
            messagebox.showerror('保存未确认', str(exc) + '\n请先刷新核对。', parent=window)
            return False
        if not refresh(show_error=False):
            notes.set(action + '已保存到服务器，但刷新失败，请稍后点击“刷新”核对。')
            messagebox.showwarning('保存成功，刷新失败',
                                   action + '已保存到服务器，但未能重新读取最新配置。\n请稍后点击“刷新”，不要重复保存。', parent=window)
            return True
        if select in tree.get_children():
            tree.selection_set(select); select_department()
        message = action + '已保存到服务器。\n相关员工点击“设置 → 刷新页面”即可更新权限，无需重新登录。'
        notes.set(message.replace('\n', ''))
        messagebox.showinfo('保存成功', message, parent=window)
        return True

    def save_department():
        row = selected_row()
        if row is None:
            messagebox.showwarning('请选择部门', '请先选择要保存的部门。', parent=window)
            return
        document = deepcopy(state['document'])
        target = next(r for r in document['departments'] if r['id'] == row['id'])
        target.update(name=name.get().strip(), enabled=enabled.get(),
                      permissions=sorted(key for key, variable in variables.items() if variable.get()))
        persist(document, row['id'], action='部门“' + target['name'] + '”')

    def add_department():
        if state['document'] is None:
            return
        key = 'd_' + uuid.uuid4().hex
        state['document']['departments'].append({'id': key, 'name': '新部门', 'enabled': True, 'permissions': []})
        render(key); notes.set('新部门尚未保存，请填写名称、勾选功能后点击“保存部门”。')

    def delete_department():
        row = selected_row()
        if row is None:
            return
        if row['id'] in state['document']['assignments'].values():
            messagebox.showwarning('无法删除', '请先在人员归属页转移或解除该部门所有成员。', parent=window)
            return
        if messagebox.askyesno('删除部门', '确定删除部门“' + row['name'] + '”？', parent=window):
            document = deepcopy(state['document'])
            document['departments'] = [r for r in document['departments'] if r['id'] != row['id']]
            persist(document)

    def assign():
        selection = user_tree.selection()
        if not selection or state['document'] is None:
            messagebox.showwarning('请选择人员', '请先选择需要保存部门归属的人员。', parent=window)
            return
        user = next(u for u in state['users'] if u['username'] == selection[0])
        if user['role'] == 'admin':
            messagebox.showinfo('管理员', '管理员权限由角色决定，无需分配部门。', parent=window)
            return
        document = deepcopy(state['document']); key = user['username'].casefold()
        department = choice_map.get(selected_department.get(), '')
        if department:
            document['assignments'][key] = department
        else:
            document['assignments'].pop(key, None)
        persist(document, action='人员“' + user['username'] + '”的部门归属')

    ttk.Button(member_bar, text='保存人员部门', command=assign).pack(side='left')
    bar = ttk.Frame(window, padding=10); bar.pack(fill='x')
    ttk.Button(bar, text='新增部门', command=add_department).pack(side='left')
    ttk.Button(bar, text='保存部门', command=save_department).pack(side='left', padx=6)
    ttk.Button(bar, text='删除部门', command=delete_department).pack(side='left')
    ttk.Button(bar, text='刷新', command=refresh).pack(side='left', padx=6)
    ttk.Button(bar, text='关闭', command=window.destroy).pack(side='right')
    tree.bind('<<TreeviewSelect>>', select_department)
    refresh()
    return window
