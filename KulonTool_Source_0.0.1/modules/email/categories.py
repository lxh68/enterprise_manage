"""Email catalog category localization: map Chinese catalog categories to English
at the snapshot-loading layer so dropdowns, filters, product rows and email cards
all render English without touching catalog.json or callers.

The original (possibly Chinese) value is preserved in memory as `category_zh`
for auditing only; it is never written back to the JSON file.
"""

# 33 distinct category values in service_resources/email/catalog.json.
# Entries already English are listed explicitly so the mapping is fully auditable
# and the unit test can detect any future catalog update that reintroduces Chinese.
CATEGORY_EN = {
    # already English
    'Adapter': 'Adapter',
    'DIN-rail / DC cabinet': 'DIN-rail / DC cabinet',
    'Enclosed AC/DC': 'Enclosed AC/DC',
    'KNX constant-voltage LED driver': 'KNX constant-voltage LED driver',
    'LED display power supply': 'LED display power supply',
    'LED driver': 'LED driver',
    'PCB / open-frame': 'PCB / open-frame',
    'Power supply': 'Power supply',
    'UPS / backup': 'UPS / backup',
    # Chinese -> English
    '交流/交流 > 变频驱动器- VFD': 'AC/AC > VFD',
    '交流/直流 > AC⇄DC 节能双向电源- / 直流/交流 > AC⇄DC 节能双向电源-': 'AC/DC ⇄ DC/AC > Bidirectional power supply',
    '交流/直流 > KNX-': 'AC/DC > KNX',
    '交流/直流 > LED 电源-': 'AC/DC > LED power supply',
    '交流/直流 > LED 配件-': 'AC/DC > LED accessories',
    '交流/直流 > 充电器-': 'AC/DC > Battery charger',
    '交流/直流 > 可编程电源供应器-': 'AC/DC > Programmable power supply',
    '交流/直流 > 基板型-': 'AC/DC > Open frame',
    '交流/直流 > 安防與特殊應用-': 'AC/DC > Security & special application',
    '交流/直流 > 机壳型-': 'AC/DC > Enclosed',
    '交流/直流 > 机箱式-': 'AC/DC > Rack / cabinet',
    '交流/直流 > 机箱式- / 交流/直流 > 充电器-': 'AC/DC > Rack / cabinet + battery charger',
    '交流/直流 > 模組型- 可配置型(Modular)电源供应器': 'AC/DC > Modular configurable power supply',
    '交流/直流 > 轨道式-': 'AC/DC > DIN-rail',
    '交流/直流 > 适配器-': 'AC/DC > Adapter',
    '直流/交流 > 太阳能逆变器- 太阳能逆变器': 'DC/AC > Solar inverter',
    '直流/交流 > 模拟正弦波-': 'DC/AC > Modified sine wave',
    '直流/交流 > 正弦波-': 'DC/AC > Pure sine wave',
    '直流/直流 > 内置机壳型- 内置机壳型': 'DC/DC > Enclosed',
    '直流/直流 > 基板型- 基板型': 'DC/DC > Open frame',
    '直流/直流 > 导轨式- 导轨式': 'DC/DC > DIN-rail',
    '直流/直流 > 导轨式- 导轨式 / 直流/直流 > 插板型 (灌胶模块)- 模块封装型': 'DC/DC > DIN-rail + potted on-board module',
    '直流/直流 > 插板型 (无灌胶)- 板上型': 'DC/DC > On-board (open frame)',
    '直流/直流 > 插板型 (灌胶模块)- 模块封装型': 'DC/DC > On-board potted module',
}


def category_en(value):
    """Return the English category label; unknown values pass through unchanged."""
    text = str(value or '')
    return CATEGORY_EN.get(text, text)
