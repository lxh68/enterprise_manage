"""Workbench-only slogans; never inserted into business documents or emails."""
from tkinter import ttk

SLOGANS = {
    '新客开发': '不断积累新客户，让你的未来更具期待！！！',
    '私域客户开发': '让每一次沟通，离成功更近一步！！！',
    '喜报': '每一次成交都是对自己的认可和鼓励！！！',
    '报价单': '报价是门艺术，让你的艺术绽放！',
    'PI 形式发票': 'PI是你的成功在望，记得策略性的跟进哦！',
    'CI & PL': 'CI&PL是你对客户服务的体现，请善待你的客户！',
}
EMBEDDED_SLOGAN_TITLES = {'新客开发', '私域客户开发', '喜报'}
HERO_SLOGAN_TITLES = {'报价单', 'PI 形式发票', 'CI & PL'}


def add_module_slogan(parent, title):
    message = SLOGANS.get(title)
    if not message or title in EMBEDDED_SLOGAN_TITLES:
        return None
    is_hero = title in HERO_SLOGAN_TITLES
    options = {
        'text': message,
        'style': 'ModuleHeroSlogan.TLabel' if is_hero else 'ModuleSlogan.TLabel',
        'anchor': 'w',
        'justify': 'left',
        'wraplength': 1000,
        'padding': (8, 12) if is_hero else (18, 12),
    }
    # The explicit font keeps the three native document modules visually
    # identical to the embedded private-development page's largest heading,
    # even when a platform theme does not honor the custom ttk style font.
    if is_hero:
        options['font'] = ('Microsoft YaHei UI', 20, 'bold')
    label = ttk.Label(parent, **options)
    label.pack(fill='x', padx=12, pady=(10, 4))
    label.bind('<Configure>', lambda event: label.configure(wraplength=max(240, event.width-40)), add='+')
    return label
