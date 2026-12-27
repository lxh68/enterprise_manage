from ui.components import Canvas, Toplevel
# -*- coding: utf-8 -*-
"""Administrator account dialog using the active local or service auth adapter."""
import tkinter as tk
from ui import components as ttk
from ui import feedback as messagebox

from core import auth
from core.auth import ROLE_ADMIN, ROLE_SALESPERSON
from core.permissions import get_default_salesperson_permissions, client_scope_label, PermissionChecker


ROLE_LABELS = {
    ROLE_ADMIN: "管理员",
    ROLE_SALESPERSON: "员工",
}
ROLE_VALUES = tuple(ROLE_LABELS)
REGION_OPTIONS = ("", "亚洲区", "北美区", "中非区", "东澳区", "欧洲区", "南美洲")


def _center(window, width=860, height=540):
    window.update_idletasks()
    x = max((window.winfo_screenwidth() - width) // 2, 0)
    y = max((window.winfo_screenheight() - height) // 2, 0)
    window.geometry(f"{width}x{height}+{x}+{y}")


def _role_label(role):
    return ROLE_LABELS.get(role, role or "员工")


def _role_value(label):
    for value, name in ROLE_LABELS.items():
        if label == name:
            return value
    return ROLE_SALESPERSON


def open_user_management_dialog(parent_root, current_user):
    """Open account management and, for the matching service, department setup."""
    if not isinstance(current_user, dict) or current_user.get("role") != ROLE_ADMIN:
        messagebox.showerror("权限不足", "只有管理员可以管理用户。", parent=parent_root)
        return

    dialog = Toplevel(parent_root)
    dialog.title("用户管理 - 管理员")
    dialog.transient(parent_root)
    dialog.minsize(720, 420)
    _center(dialog)

    header = ttk.Frame(dialog, padding=(14, 12, 14, 8))
    header.pack(fill="x")
    department_managed = current_user.get('department_managed') is True
    ttk.Label(header, text="服务器用户账号" if department_managed else "本地用户账号", font=("", 13, "bold")).pack(side="left")
    ttk.Label(
        header,
        text=("账号统一保存在服务器；新增员工后请在部门与权限中分配部门。" if department_managed
              else "首次交付只有 Admin；新增账号会保存到当前数据目录（共享部署时为 T 盘）。"),
        foreground="gray",
    ).pack(side="left", padx=(14, 0))

    list_frame = ttk.Frame(dialog, padding=(14, 0, 14, 8))
    list_frame.pack(fill="both", expand=True)
    columns = ("username", "display_name", "role", "enabled", "region", "department")
    tree = ttk.Treeview(list_frame, columns=columns, show="headings", selectmode="browse")
    headings = {
        "username": "用户名",
        "display_name": "显示名",
        "role": "角色",
        "enabled": "状态",
        "region": "客户可见范围",
        "department": "部门",
    }
    widths = {"username": 110, "display_name": 120, "role": 70, "enabled": 60, "region": 180, "department": 100}
    for column in columns:
        tree.heading(column, text=headings[column])
        tree.column(column, width=widths[column], anchor="w")
    scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scrollbar.set)
    tree.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")

    status_var = tk.StringVar(value="")
    ttk.Label(dialog, textvariable=status_var, foreground="gray", padding=(14, 0)).pack(fill="x")

    def refresh():
        for item in tree.get_children():
            tree.delete(item)
        users = auth.load_users()
        for user in users:
            tree.insert(
                "",
                "end",
                iid=str(user.get("username")),
                values=(
                    user.get("username", ""),
                    user.get("display_name", ""),
                    _role_label(user.get("role")),
                    "启用" if user.get("enabled", True) else "停用",
                    client_scope_label(user),
                    user.get('department_name') or '原权限模式',
                ),
            )
        status_var.set(f"共 {len(users)} 个账号")

    def selected_user():
        selection = tree.selection()
        if not selection:
            messagebox.showwarning("提示", "请先选择一个账号。", parent=dialog)
            return None
        username = tree.item(selection[0], "values")[0]
        return auth.get_user(username)

    def open_editor(user=None):
        editor = Toplevel(dialog)
        editor.title("编辑用户" if user else "新增用户")
        editor.transient(dialog)
        editor.resizable(False, False)
        _center(editor, 520, 420)

        frame = ttk.Frame(editor, padding=16)
        frame.pack(fill="both", expand=True)
        frame.grid_columnconfigure(1, weight=1)
        editing = isinstance(user, dict)
        username_var = tk.StringVar(value=(user or {}).get("username", ""))
        display_var = tk.StringVar(value=(user or {}).get("display_name", ""))
        role_var = tk.StringVar(value=_role_label((user or {}).get("role", ROLE_SALESPERSON)))
        region_var = tk.StringVar(value=(user or {}).get("region", ""))
        all_clients_var = tk.BooleanVar(value=PermissionChecker(user or {}).can_see_all_regions())
        password_var = tk.StringVar()
        error_var = tk.StringVar()

        ttk.Label(frame, text="用户名：").grid(row=0, column=0, sticky="w", pady=5)
        username_entry = ttk.Entry(frame, textvariable=username_var, width=28)
        username_entry.grid(row=0, column=1, sticky="ew", pady=5)
        if editing:
            username_entry.configure(state="readonly")
        ttk.Label(frame, text="显示名：").grid(row=1, column=0, sticky="w", pady=5)
        ttk.Entry(frame, textvariable=display_var, width=28).grid(row=1, column=1, sticky="ew", pady=5)
        ttk.Label(frame, text="角色：").grid(row=2, column=0, sticky="w", pady=5)
        role_combo = ttk.Combobox(
            frame,
            textvariable=role_var,
            values=[ROLE_LABELS[item] for item in ROLE_VALUES],
            state="readonly",
            width=25,
        )
        role_combo.grid(row=2, column=1, sticky="ew", pady=5)
        if editing and (user or {}).get("username", "").casefold() == auth.ADMIN_USERNAME.casefold():
            role_combo.configure(state="disabled")
        ttk.Label(frame, text="区域：").grid(row=3, column=0, sticky="w", pady=5)
        ttk.Combobox(
            frame, textvariable=region_var, values=REGION_OPTIONS, width=25
        ).grid(row=3, column=1, sticky="ew", pady=5)
        ttk.Label(frame, text="密码：").grid(row=4, column=0, sticky="w", pady=5)
        password_entry = ttk.Entry(frame, textvariable=password_var, show="*", width=28)
        password_entry.grid(row=4, column=1, sticky="ew", pady=5)
        ttk.Label(
            frame,
            text="新增用户必填；编辑时留空表示保留原密码。",
            foreground="gray",
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(0, 7))
        ttk.Checkbutton(frame, text='允许查看全部区域客户及 Free 客户池',
                        variable=all_clients_var).grid(row=6, column=0, columnspan=2, sticky='w', pady=5)
        ttk.Label(frame, text='区域留空不表示全区域；管理员自动拥有全部客户范围。',
                  foreground='gray').grid(row=7, column=0, columnspan=2, sticky='w', pady=5)
        ttk.Label(frame, textvariable=error_var, foreground="#c0392b").grid(
            row=8, column=0, columnspan=2, sticky="w", pady=(0, 6)
        )

        def save():
            username = username_var.get().strip()
            display = display_var.get().strip() or username
            password = password_var.get()
            role = _role_value(role_var.get())
            if not username:
                error_var.set("用户名不能为空")
                return
            if editing:
                ok, message = auth.update_user_profile(
                    username, display_name=display, role=role, region=region_var.get(),
                    client_view_all=all_clients_var.get(),
                )
                if ok and password:
                    ok, message = auth.change_password(username, password, False)
            else:
                if not password:
                    error_var.set("请输入初始密码")
                    return
                permissions = ["*"] if role == ROLE_ADMIN else get_default_salesperson_permissions()
                if role != ROLE_ADMIN and all_clients_var.get():
                    permissions.append('client.view_all')
                ok, message = auth.add_user(
                    username,
                    display,
                    role,
                    password,
                    permissions,
                    region=region_var.get(),
                )
            if not ok:
                error_var.set(message)
                return
            refresh()
            editor.destroy()

        buttons = ttk.Frame(frame)
        buttons.grid(row=9, column=0, columnspan=2, pady=(8, 0))
        ttk.Button(buttons, text="保存", command=save).pack(side="left", padx=4)
        ttk.Button(buttons, text="取消", command=editor.destroy).pack(side="left", padx=4)
        editor.grab_set()
        username_entry.focus_set()

    def reset_password():
        user = selected_user()
        if not user:
            return
        username = user.get("username", "")
        reset = Toplevel(dialog)
        reset.title(f"重置密码 - {username}")
        reset.transient(dialog)
        _center(reset, 360, 170)
        frame = ttk.Frame(reset, padding=16)
        frame.pack(fill="both", expand=True)
        password_var = tk.StringVar()
        error_var = tk.StringVar()
        ttk.Label(frame, text="新密码（至少 6 位）：").pack(anchor="w")
        ttk.Entry(frame, textvariable=password_var, show="*").pack(fill="x", pady=(5, 4))
        ttk.Label(frame, textvariable=error_var, foreground="#c0392b").pack(anchor="w")

        def save_password():
            ok, message = auth.change_password(username, password_var.get(), True)
            if not ok:
                error_var.set(message)
                return
            reset.destroy()
            messagebox.showinfo("成功", "密码已重置，下次登录需要修改密码。", parent=dialog)

        ttk.Button(frame, text="保存", command=save_password).pack(side="left", pady=8)
        ttk.Button(frame, text="取消", command=reset.destroy).pack(side="left", padx=8, pady=8)
        reset.grab_set()

    def toggle_enabled():
        user = selected_user()
        if not user:
            return
        enabled = not bool(user.get("enabled", True))
        ok, message = auth.update_user_enabled(user.get("username", ""), enabled)
        if not ok:
            messagebox.showerror("失败", message, parent=dialog)
            return
        refresh()

    def delete_selected():
        user = selected_user()
        if not user:
            return
        username = user.get("username", "")
        if username.casefold() == auth.ADMIN_USERNAME.casefold():
            messagebox.showwarning("不能删除", "Admin 管理员账号不能删除。", parent=dialog)
            return
        if not messagebox.askyesno("确认删除", f"确定删除用户「{username}」吗？", parent=dialog):
            return
        ok, message = auth.delete_user(username)
        if not ok:
            messagebox.showerror("失败", message, parent=dialog)
            return
        refresh()

    def assign_operators():
        user = selected_user()
        if not user:
            return
        operators = auth.get_all_operators()
        if not operators:
            messagebox.showwarning("暂无业务员", "当前没有可分配的业务员身份。", parent=dialog)
            return
        assignment = Toplevel(dialog)
        assignment.title(f"分配业务员 - {user.get('display_name') or user.get('username')}")
        assignment.transient(dialog)
        _center(assignment, 500, 500)
        frame = ttk.Frame(assignment, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(
            frame,
            text="勾选后，该登录员工可在报价和 PI 中使用这些业务员身份。",
            foreground="gray",
            wraplength=450,
        ).pack(anchor="w", pady=(0, 8))
        canvas = Canvas(frame, highlightthickness=0)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        canvas.create_window((0, 0), window=inner, anchor="nw", tags="inner")
        inner.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        selected = {str(item).casefold() for item in user.get("assigned_operators") or []}
        variables = {}
        for operator in operators:
            username = str(operator.get("username") or "").strip()
            if not username:
                continue
            label = f"{operator.get('display_name') or username} ({username})"
            variable = tk.BooleanVar(value=username.casefold() in selected)
            variables[username] = variable
            ttk.Checkbutton(inner, text=label, variable=variable).pack(anchor="w", pady=3)

        def save_assignment():
            chosen = [username for username, variable in variables.items() if variable.get()]
            ok, message = auth.update_user_assigned_operators(user.get("username", ""), chosen)
            if not ok:
                messagebox.showerror("保存失败", message, parent=assignment)
                return
            assignment.destroy()
            refresh()

        button_row = ttk.Frame(frame)
        button_row.pack(fill="x", pady=(10, 0))
        ttk.Button(button_row, text="保存", command=save_assignment).pack(side="left")
        ttk.Button(button_row, text="取消", command=assignment.destroy).pack(side="left", padx=8)
        assignment.grab_set()

    def configure_private_owners():
        user = selected_user()
        if not user:
            return
        from ui.private_owner_management import open_private_owner_management
        open_private_owner_management(dialog, current_user, user)

    buttons = ttk.Frame(dialog, padding=(14, 8, 14, 14))
    buttons.pack(fill="x")
    ttk.Button(buttons, text="新增用户", command=lambda: open_editor()).pack(side="left", padx=(0, 6))
    if current_user.get('department_managed') is True:
        from ui.department_management import open_department_management
        ttk.Button(buttons, text='部门与权限', command=lambda: open_department_management(dialog, current_user)).pack(side='left', padx=6)
    ttk.Button(buttons, text="编辑用户", command=lambda: open_editor(selected_user())).pack(side="left", padx=6)
    ttk.Button(buttons, text="重置密码", command=reset_password).pack(side="left", padx=6)
    ttk.Button(buttons, text="分配业务员", command=assign_operators).pack(side="left", padx=6)
    if current_user.get('department_managed') is True:
        ttk.Button(buttons, text='业务组别 / 所属人', command=configure_private_owners).pack(side='left', padx=6)
    ttk.Button(buttons, text="启用/停用", command=toggle_enabled).pack(side="left", padx=6)
    ttk.Button(buttons, text="删除用户", command=delete_selected).pack(side="left", padx=6)
    ttk.Button(buttons, text="关闭", command=dialog.destroy).pack(side="right")
    tree.bind("<Double-1>", lambda _event: open_editor(selected_user()))
    refresh()
