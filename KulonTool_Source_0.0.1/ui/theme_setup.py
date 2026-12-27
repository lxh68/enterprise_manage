# -*- coding: utf-8 -*-
"""
customtkinter 主题与 ttk 深色样式集中配置。
- 在 main.py 启动时调用 setup_appearance()
- ttk 控件在保留原代码的情况下，通过 Style 自动适配深色
"""
import os
from tkinter import ttk
import customtkinter as ctk

# 自定义复选框 indicator 图片的强引用缓存（防止被 GC 回收导致显示空白）
_CHECK_IMAGE_CACHE = []


def _make_check_indicator_images(root, *, box_unchecked, box_checked,
                                 border_color, check_color, size=16):
    """用 Pillow 生成复选框 indicator 图片：未勾选(空框) / 勾选(填充框+白√)。

    clam 主题的 Checkbutton.indicator 默认绘制 × 形勾选符号，本函数生成
    一对图片用于通过 element_create 替换 indicator，使勾选符号变成 √。
    返回 (img_unchecked, img_checked) 两个 tkinter PhotoImage；找不到 Pillow
    时返回 (None, None)，调用方据此回退到默认 indicator。
    """
    try:
        from PIL import Image, ImageDraw, ImageTk
    except Exception:
        return None, None

    scale = 4  # 超采样抗锯齿
    s = size * scale
    radius = max(2, s // 6)
    line = max(2, scale)  # 边框/勾线粗细

    def _rounded(fill):
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([line, line, s - line, s - line], radius=radius,
                            fill=fill, outline=border_color, width=line)
        return img, d

    # 未勾选：空框
    img_un, _ = _rounded(box_unchecked)

    # 勾选：填充框 + 白色 √
    img_ck, d = _rounded(box_checked)
    # √ 三个顶点（相对画布比例）
    pts = [(0.26 * s, 0.52 * s), (0.43 * s, 0.70 * s), (0.76 * s, 0.30 * s)]
    d.line(pts, fill=check_color, width=line * 2, joint="curve")

    img_un = img_un.resize((size, size), Image.LANCZOS)
    img_ck = img_ck.resize((size, size), Image.LANCZOS)

    photo_un = ImageTk.PhotoImage(img_un, master=root)
    photo_ck = ImageTk.PhotoImage(img_ck, master=root)
    _CHECK_IMAGE_CACHE.extend([photo_un, photo_ck])
    return photo_un, photo_ck


def _install_check_indicator(style, root, element_name, *,
                             box_unchecked, box_checked,
                             border_color, check_color):
    """生成自定义 indicator 并重写 TCheckbutton 布局，使勾选符号为 √。

    失败（无 Pillow / 重复创建 element）时静默回退，保留 clam 默认 indicator。
    """
    element_name += '.' + box_checked.lstrip('#')
    cache = getattr(root, '_kulon_check_images', {})
    if element_name not in cache:
        cache[element_name] = _make_check_indicator_images(
            root, box_unchecked=box_unchecked, box_checked=box_checked,
            border_color=border_color, check_color=check_color)
        root._kulon_check_images = cache
    img_un, img_ck = cache[element_name]
    if img_un is None or img_ck is None:
        return
    try:
        style.element_create(element_name, "image", img_un,
                            ("selected", img_ck), sticky="", padding=0)
    except Exception:
        if element_name not in style.element_names():
            return
    style.layout("TCheckbutton", [
        ("Checkbutton.padding", {"sticky": "nswe", "children": [
            (element_name, {"side": "left", "sticky": ""}),
            ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                ("Checkbutton.label", {"sticky": "nswe"}),
            ]}),
        ]}),
    ])

# 当前主色调（由 setup_appearance 根据 color_theme 参数动态设置）
# 默认值：dark-blue 配色
COLOR_BG = "#242424"          # 主背景（CTk dark 默认）
COLOR_BG_2 = "#2b2b2b"        # Frame 背景
COLOR_BG_3 = "#343638"        # 输入框/下拉框背景
COLOR_BG_4 = "#3a3a3a"        # 表格行 hover
COLOR_FG = "#dce4ee"          # 主文字色
COLOR_FG_DIM = "#7a7d80"      # 次级文字
COLOR_PRIMARY = "#1f538d"     # 主色（动态）
COLOR_PRIMARY_HOVER = "#14375e"
COLOR_BORDER = "#565b5e"
COLOR_BORDER_DIM = "#404040"
COLOR_DANGER = "#a04545"
COLOR_DANGER_HOVER = "#7a3030"
COLOR_SUCCESS = "#2fa572"
COLOR_WARN = "#c79836"
COLOR_HIGHLIGHT = "#3b8ed0"

# 表格表头跟随桌面主题；导出文档的配色不受个人主题影响。
COLOR_TABLE_HEADER = "#1f538d"
COLOR_TABLE_HEADER_HOVER = "#14375e"

# 各 color_theme 的主色映射（用于 ttk 控件的主色配色，使其与 customtkinter 主题统一）
_PRIMARY_COLOR_MAP = {
    "blue":      ("#3b8ed0", "#1f6aa5", "#3b8ed0"),   # (primary, hover, highlight)
    "dark-blue": ("#1f538d", "#14375e", "#3b8ed0"),
    "green":     ("#2fa572", "#106A43", "#2CC985"),
    "kulon":     ("#1FA266", "#147A4A", "#22B573"),   # Logo 配色：翠绿
    "purple":    ("#7952B3", "#603E94", "#B291E0"),
    "orange":    ("#B85C16", "#924710", "#F29C50"),
}

THEME_OPTIONS = [('品牌绿', 'kulon'), ('明亮蓝', 'blue'), ('沉稳深蓝', 'dark-blue'),
                 ('森林绿', 'green'), ('雅致紫', 'purple'), ('暖橙', 'orange')]

# customtkinter 控件用的 light/dark 双值常量（自动根据当前模式切换）
# 元组首元素是浅色模式色，第二个是深色模式色
DUAL_BG_3 = ("#E5E5E5", "#343638")        # 输入框/只读 Label 背景
DUAL_FG = ("#1a1a1a", "#dce4ee")          # 主文字
DUAL_FG_DIM = ("#666666", "#7a7d80")      # 次级文字
DUAL_BORDER_DIM = ("#cccccc", "#404040")  # 浅色边框
DUAL_HOVER_BG = ("#dcdcdc", "#3a3a3a")    # 透明按钮 hover 时的背景

# 项目内置 customtkinter 主题文件目录
_CUSTOM_THEMES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "themes")


def _resolve_color_theme(color_theme: str) -> str:
    """
    把 color_theme 名转换为 customtkinter 可接受的值：
    - 内置主题 ('blue' / 'dark-blue' / 'green') 直接返回名字
    - 'kulon' 等自定义主题返回 JSON 文件绝对路径
    """
    if color_theme in ("blue", "dark-blue", "green"):
        return color_theme
    json_path = os.path.join(_CUSTOM_THEMES_DIR, f"{color_theme}.json")
    if os.path.isfile(json_path):
        return json_path
    # 找不到则回退到 dark-blue
    return "dark-blue"


def setup_appearance(mode: str = "dark", color_theme: str = "dark-blue"):
    """初始化 customtkinter 全局外观，并同步 ttk 主色色板"""
    global COLOR_PRIMARY, COLOR_PRIMARY_HOVER, COLOR_HIGHLIGHT, COLOR_TABLE_HEADER, COLOR_TABLE_HEADER_HOVER
    from ui.design_tokens import palette
    global CURRENT_COLOR, COLOR_BG, COLOR_BG_2, COLOR_BG_3, COLOR_FG, COLOR_FG_DIM, COLOR_BORDER, COLOR_BORDER_DIM
    global COLOR_DANGER, COLOR_DANGER_HOVER, DUAL_BG_3, DUAL_FG, DUAL_FG_DIM, DUAL_BORDER_DIM, DUAL_HOVER_BG
    CURRENT_COLOR = color_theme
    light, dark = palette(color_theme), palette(color_theme, True)
    primary, hover, highlight = light.primary, light.hover, dark.text
    COLOR_BG, COLOR_BG_2, COLOR_BG_3 = dark.background, dark.surface, dark.disabled
    COLOR_FG, COLOR_FG_DIM, COLOR_BORDER, COLOR_BORDER_DIM = dark.text, dark.secondary, dark.border, dark.border
    COLOR_DANGER, COLOR_DANGER_HOVER = light.danger, light.danger_hover
    DUAL_BG_3 = (light.disabled, dark.disabled)
    DUAL_FG, DUAL_FG_DIM = (light.text,dark.text), (light.secondary,dark.secondary)
    DUAL_BORDER_DIM, DUAL_HOVER_BG = (light.border,dark.border),(light.primary_light,dark.primary_light)
    COLOR_PRIMARY = primary
    COLOR_PRIMARY_HOVER = hover
    COLOR_HIGHLIGHT = highlight
    COLOR_TABLE_HEADER, COLOR_TABLE_HEADER_HOVER = light.primary_light, light.primary_light

    ctk.set_appearance_mode(mode)
    active = dark if ctk.get_appearance_mode() == "Dark" else light
    COLOR_TABLE_HEADER = COLOR_TABLE_HEADER_HOVER = active.primary_light
    ctk.set_default_color_theme(_resolve_color_theme(color_theme))
    theme = ctk.ThemeManager.theme
    theme['CTkFrame'].update(fg_color=[light.surface,dark.surface], top_fg_color=[light.surface,dark.surface], border_color=list(DUAL_BORDER_DIM), corner_radius=8)
    theme['CTk']['fg_color'] = [light.background,dark.background]
    theme['CTkToplevel']['fg_color'] = [light.background,dark.background]
    for name in ('CTkButton','CTkCheckBox','CTkRadioButton','CTkProgressBar','CTkSlider','CTkOptionMenu'):
        if name in theme:
            theme[name]['fg_color'] = [primary,primary]
            if 'hover_color' in theme[name]: theme[name]['hover_color']=[hover,hover]
    theme['CTkLabel']['text_color']=list(DUAL_FG)
    for name in ('CTkEntry','CTkTextbox','CTkComboBox'):
        theme[name].update(fg_color=[light.surface,dark.surface],border_color=list(DUAL_BORDER_DIM),text_color=list(DUAL_FG))
    for os_key in ('Windows','macOS','Linux'):
        if os_key in theme.get('CTkFont',{}): theme['CTkFont'][os_key]['family']='Microsoft YaHei UI'
    import sys
    quote_module = sys.modules.get('ui.quotation_tab_component')
    if quote_module:
        for name in ('COLOR_PRIMARY', 'COLOR_PRIMARY_HOVER', 'COLOR_HIGHLIGHT', 'COLOR_TABLE_HEADER', 'COLOR_DANGER', 'COLOR_DANGER_HOVER', 'DUAL_BG_3', 'DUAL_FG', 'DUAL_FG_DIM', 'DUAL_BORDER_DIM', 'DUAL_HOVER_BG'):
            setattr(quote_module, name, globals()[name])


def configure_ttk_dark_style(root):
    from ui.design_styles import configure_styles
    configure_styles(root)


def configure_ttk_light_style(root):
    from ui.design_styles import configure_styles
    configure_styles(root)


# ---- CTk 缺失控件的兼容封装 ----
class CTkLabelFrame(ctk.CTkFrame):
    """
    customtkinter 没有 LabelFrame，用 CTkFrame 包标题 Label 模拟。
    使用方式与 ttk.LabelFrame 兼容（.pack/.grid 后再 pack 子控件到 .body 或直接 self）
    """
    def __init__(self, master, text="", padding=10, **kwargs):
        kwargs.setdefault("corner_radius", 8)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", DUAL_BORDER_DIM)
        super().__init__(master, **kwargs)

        self.title_label = ctk.CTkLabel(
            self, text=text,
            font=("微软雅黑", 11, "bold"),
            anchor="w",
            text_color=DUAL_FG,
        )
        self.title_label.pack(fill="x", padx=12, pady=(8, 2))

        if isinstance(padding, (tuple, list)):
            px, py = padding[0], padding[-1]
        else:
            px, py = padding, padding

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=px, pady=(2, py))

    def configure_title(self, text):
        self.title_label.configure(text=text)
