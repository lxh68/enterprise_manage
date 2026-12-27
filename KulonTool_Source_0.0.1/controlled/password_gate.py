"""Complete mandatory password change before any protected workbench reads."""
def complete_password_change(user, parent=None):
    import customtkinter as ctk
    from ui.password_dialogs import force_change_password_dialog
    from ui.login_window import _save_login_prefs
    from utils.windows_credentials import delete_password
    from controlled.client import get_client
    owns_parent = parent is None
    if owns_parent:
        parent = ctk.CTk()
        parent.title('KULON 受控测试版 — 首次改密')
        parent.geometry('420x100')
        ctk.CTkLabel(parent, text='请先完成改密，然后重新登录。').pack(pady=24)
        parent.update()
    try:
        ok = force_change_password_dialog(parent, user['username'],
            user.get('display_name') or user['username'], old_password=user.get('_login_password') or '')
        # Always return to login, matching the existing mandatory-change flow.
        get_client().logout()
        if ok:
            delete_password(user['username'])  # Controlled-edition namespace only.
            _save_login_prefs({'username': user['username']})
        return ok
    finally:
        if owns_parent:
            parent.destroy()
