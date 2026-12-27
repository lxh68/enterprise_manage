"""Administrator editor for a person's business group and Fumamx owner accounts.

The business group (东澳D1) describes the person's own team. The Fumamx owner
accounts decide which private customers the login can see. They are separate
facts and must never be shown in the same field: owner labels are staff names,
group labels are 区域+D0/D1 codes.
"""
from copy import deepcopy
import queue
import threading
import tkinter as tk

from controlled.client import RemoteError, get_client
from modules.private_development.groups import (BUSINESS_GROUP_CODES, canonical_group,
                                                group_for)
from ui import components as ttk
from ui import feedback as messagebox
from ui.components import Toplevel
from ui.dialogs import fit_toplevel_to_screen


def owner_options(catalog):
    rows = (catalog or {}).get('fields', {}).get('ownerCtId', [])
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        value = str(row.get('value') or '').strip()
        label = str(row.get('label') or value).strip()
        count = row.get('count', 0)
        if value and value not in {item['value'] for item in result}:
            result.append({'value': value, 'label': label, 'count': count})
    return sorted(result, key=lambda item: (item['label'].casefold(), item['value']))


def _with_groups(document):
    result = deepcopy(document) if isinstance(document, dict) else {}
    if not isinstance(result.get('groups'), dict):
        result['groups'] = {}
    return result


def apply_binding(document, username, owners):
    result = _with_groups(document)
    key = str(username or '').strip().casefold()
    values = list(dict.fromkeys(str(value).strip() for value in owners if str(value).strip()))
    if not key or not isinstance(result.get('bindings'), dict):
        raise ValueError('所属人配置格式无效')
    if values:
        result['bindings'][key] = values
    else:
        result['bindings'].pop(key, None)
    return result


def apply_group(document, username, code):
    result = _with_groups(document)
    key = str(username or '').strip().casefold()
    if not key or not isinstance(result.get('bindings'), dict):
        raise ValueError('业务组别配置格式无效')
    value = canonical_group(code)
    if value:
        result['groups'][key] = value
    else:
        result['groups'].pop(key, None)
    return result


def resolve_group(text):
    """Accept only the known 区域+D0/D1 codes; empty clears the saved label."""
    raw = str(text or '').strip()
    if not raw:
        return ''
    value = canonical_group(raw)
    if not value:
        raise ValueError('业务组别须为“区域+D0/D1”，例如“东澳D1”或“中非D0”；'
                         '可选：' + '、'.join(BUSINESS_GROUP_CODES))
    return value


def owner_summary(values, options):
    counts = {item['value']: (item['label'], item['count']) for item in options}
    parts = []
    for value in values:
        label, count = counts.get(str(value), (str(value), 0))
        parts.append(f'{label}（{count} 家）' if count else label)
    return '、'.join(parts) if parts else '未绑定'


def open_private_owner_management(parent, current_user, account):
    if current_user.get('role') != 'admin':
        messagebox.showerror('权限不足', '只有管理员可以配置业务组别。', parent=parent)
        return None
    username = str((account or {}).get('username') or '').strip()
    display_name = str((account or {}).get('display_name') or username).strip()
    region = str((account or {}).get('region') or '').strip()
    if not username:
        messagebox.showwarning('请选择人员', '请先选择需要配置的人员。', parent=parent)
        return None

    window = Toplevel(parent)
    window.title('业务组别与所属人 - ' + display_name)
    window.transient(parent)
    fit_toplevel_to_screen(window, width=680, height=560, min_width=560, min_height=480)

    frame = ttk.Frame(window, padding=16)
    frame.pack(fill='both', expand=True)
    ttk.Label(frame, text=f'{display_name} · {username}', font=('', 14, 'bold')).pack(anchor='w')
    ttk.Label(
        frame,
        text='业务组别是该人员在公司里的分组（例如“东澳D1”）；孚盟所属人决定他能看到哪些孚盟客户。'
             '两者互不替代，请分别核对。',
        foreground='gray', wraplength=620,
    ).pack(anchor='w', pady=(5, 10))

    status = tk.StringVar(value='正在读取服务器配置和孚盟人员，请稍候…')
    ttk.Label(frame, textvariable=status, foreground='gray').pack(fill='x', pady=(0, 8))

    ttk.Label(frame, text='业务组别：').pack(anchor='w')
    group_var = tk.StringVar()
    group_entry = ttk.Entry(frame, textvariable=group_var)
    group_entry.pack(fill='x', pady=(5, 2))
    ttk.Label(
        frame,
        text=f'按账号区域自动识别（{region or "区域未配置"}），可手动修正；留空表示未配置。',
        foreground='gray', wraplength=620,
    ).pack(anchor='w', pady=(0, 10))

    owner_frame = ttk.LabelFrame(frame, text='孚盟所属人（决定私域客户可见范围）', padding=8)
    owner_frame.pack(fill='both', expand=True)
    list_frame = ttk.Frame(owner_frame)
    list_frame.pack(fill='both', expand=True)
    owner_list = tk.Listbox(list_frame, selectmode='extended', exportselection=False,
                            activestyle='none', height=8)
    scrollbar = ttk.Scrollbar(list_frame, orient='vertical', command=owner_list.yview)
    owner_list.configure(yscrollcommand=scrollbar.set)
    owner_list.pack(side='left', fill='both', expand=True)
    scrollbar.pack(side='right', fill='y')
    owner_note = tk.StringVar(value='')
    ttk.Label(owner_frame, textvariable=owner_note, foreground='gray', wraplength=610).pack(
        anchor='w', pady=(6, 0))

    actions = ttk.Frame(frame, padding=(0, 12, 0, 0))
    actions.pack(fill='x')
    save_button = ttk.Button(actions, text='保存')
    refresh_button = ttk.Button(actions, text='刷新')
    save_button.pack(side='left')
    refresh_button.pack(side='left', padx=8)
    ttk.Button(actions, text='关闭', command=window.destroy).pack(side='right')

    state = {'busy': False, 'config': None, 'options': [], 'saving': None}
    results = queue.Queue()

    def set_busy(value):
        state['busy'] = value
        mode = 'disabled' if value else 'normal'
        save_button.configure(state=mode)
        refresh_button.configure(state=mode)
        group_entry.configure(state=mode)
        owner_list.configure(state=mode)

    def load_worker():
        try:
            client = get_client()
            config = client.call('private_development.config')
            catalog = client.call('private_development.catalog')
            results.put(('loaded', config, catalog))
        except (RemoteError, OSError, ValueError) as exc:
            results.put(('error', str(exc)))

    def load():
        if state['busy']:
            return
        set_busy(True)
        status.set('正在读取服务器配置和孚盟人员，请稍候…')
        threading.Thread(target=load_worker, name='private-owner-catalog', daemon=True).start()

    def save_worker(document, revision):
        try:
            response = get_client().call('private_development.save_config', {
                'document': document, 'revision': revision,
            })
            results.put(('saved', response))
        except (RemoteError, OSError, ValueError) as exc:
            results.put(('error', str(exc)))

    def chosen_owners():
        return [state['options'][index]['value'] for index in owner_list.curselection()]

    def save():
        if state['busy'] or not state['config']:
            return
        try:
            code = resolve_group(group_var.get())
            document = apply_binding(state['config']['document'], username, chosen_owners())
            document = apply_group(document, username, code)
        except ValueError as exc:
            messagebox.showerror('无法保存', str(exc), parent=window)
            return
        state['saving'] = {'code': code, 'owners': chosen_owners()}
        set_busy(True)
        status.set('正在保存…')
        threading.Thread(
            target=save_worker,
            args=(document, state['config']['revision']),
            name='private-owner-save', daemon=True,
        ).start()

    def refresh_owner_note(options):
        owner_note.set('已读取 ' + str(len(options)) + ' 个孚盟人员；客户数按孚盟当前归属统计。')

    def handle_loaded(config, catalog):
        options = owner_options(catalog)
        document = config.get('document') or {}
        key = username.casefold()
        current = list((document.get('bindings') or {}).get(key, []))
        stored = group_for(document, username, region)
        if not stored:
            suggestion = (config.get('suggestions') or {}).get(display_name) or []
            stored = next((canonical_group(item) for item in suggestion if canonical_group(item)), '')
        group_var.set(stored)
        state.update(config=config, options=options)
        # Tk listboxes silently drop insert() while disabled, so enable first.
        set_busy(False)
        owner_list.delete(0, 'end')
        for option in options:
            suffix = f" · {option['count']} 家" if option.get('count') else ''
            owner_list.insert('end', option['label'] + suffix)
        known = {option['value'] for option in options}
        for index, option in enumerate(options):
            if option['value'] in current:
                owner_list.selection_set(index)
        refresh_owner_note(options)
        missing = [value for value in current if value not in known]
        if missing:
            owner_note.set(owner_note.get() + '；有 ' + str(len(missing)) + ' 个已绑定账号不在当前孚盟列表中')
        if current:
            status.set('当前可见范围：' + owner_summary(current, options) + '。修改后点“保存”。')
        else:
            status.set('当前未绑定孚盟所属人；该账号看不到私域客户。')
        group_entry.focus_set()

    def poll():
        if not window.winfo_exists():
            return
        try:
            while True:
                event = results.get_nowait()
                if event[0] == 'loaded':
                    handle_loaded(event[1], event[2])
                elif event[0] == 'saved':
                    state['config']['revision'] = event[1]['revision']
                    document = apply_binding(state['config']['document'], username,
                                             state['saving']['owners'])
                    state['config']['document'] = apply_group(document, username, state['saving']['code'])
                    set_busy(False)
                    status.set('保存成功；员工刷新页面即可生效，无需重新登录。')
                    messagebox.showinfo(
                        '保存成功',
                        f'{display_name}的业务组别与所属人已保存。\n员工刷新页面即可生效，无需重新登录。',
                        parent=window,
                    )
                elif event[0] == 'error':
                    set_busy(False)
                    status.set('操作失败，请检查连接后重试。')
                    messagebox.showerror('操作失败', event[1], parent=window)
        except queue.Empty:
            pass
        window.after(100, poll)

    save_button.configure(command=save)
    refresh_button.configure(command=load)
    owner_list.bind('<<ListboxSelect>>', lambda _event: None)
    poll()
    load()
    return window
