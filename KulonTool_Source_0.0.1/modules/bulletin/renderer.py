"""Local rendering in the supplied template's native coordinates; no network."""
from base64 import b64decode
from binascii import Error as Base64Error
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import math
import re
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

SIZE = (1834, 3430)
TEMPLATE = Path(__file__).resolve().parents[2] / 'assets/bulletin/kulon_order_share.png'
NATIVE_SIZE = (917, 1715)
AVATAR_BOX = (330, 361, 578, 609)
RIBBON_TOP = [(320, 611), (365, 598), (410, 597), (455, 599),
              (500, 604), (545, 612), (590, 628)]
TEXT_BOXES = {'name': (350, 678, 785, 723), 'country': (350, 749, 785, 795),
              'customer': (350, 819, 785, 867), 'amount': (92, 979, 678, 1064),
              'share': (176, 1298, 736, 1453)}
FONT_SIZES = {'name': 36, 'country': 32, 'customer': 30, 'amount': 66, 'share': 30}
CURRENCIES = {'USD': '$', 'CNY': '¥', 'EUR': '€', 'GBP': '£', 'JPY': 'JP¥',
              'HKD': 'HK$', 'AUD': 'A$', 'CAD': 'C$', 'CHF': 'CHF '}

TEMPLATES = {
    'order-share': {'name': '签单分享版', 'native_size': NATIVE_SIZE, 'size': SIZE,
                    'avatar': AVATAR_BOX, 'ribbon': RIBBON_TOP,
                    'boxes': TEXT_BOXES, 'fonts': FONT_SIZES},
}


def template_config(template_id='order-share'):
    if not isinstance(template_id, str) or template_id not in TEMPLATES:
        raise ValueError('喜报模板无效')
    return TEMPLATES[template_id]

@lru_cache(maxsize=2)
def template(template_id='order-share'):
    config = template_config(template_id)
    path = TEMPLATE
    try:
        with Image.open(path) as image:
            image.load()
            if image.size != config['native_size']:
                raise ValueError('喜报模板尺寸与坐标配置不一致')
            return image.convert('RGB')
    except OSError:
        raise ValueError('喜报模板读取失败，请修复客户端资源') from None

@lru_cache(maxsize=160)
def font(size, bold=False):
    root = Path('C:/Windows/Fonts')
    names = ('msyhbd.ttc', 'msyh.ttc', 'simhei.ttf') if bold else ('msyh.ttc', 'simsun.ttc')
    for name in names:
        if (root / name).is_file():
            return ImageFont.truetype(str(root / name), size)
    return ImageFont.truetype('DejaVuSans.ttf', size)

@lru_cache(maxsize=2)
def image_data(raw):
    if not isinstance(raw, str) or len(raw) > 14_000_000:
        raise ValueError('头像图片过大')
    try:
        raw = raw.split(',', 1)[1] if raw.startswith('data:') else raw
        data = b64decode(raw, validate=True)
        if not 0 < len(data) <= 10_000_000:
            raise ValueError()
        with Image.open(BytesIO(data)) as image:
            if image.format not in ('JPEG', 'PNG') or image.width * image.height > 30_000_000:
                raise ValueError()
            image.load()
            return ImageOps.exif_transpose(image).convert('RGBA')
    except (OSError, ValueError, TypeError, Base64Error, Image.DecompressionBombError):
        raise ValueError('头像损坏或格式无效，请使用 JPG、JPEG、PNG（不超过 3000 万像素）') from None

def amount_text(amount):
    return format(amount, ',f')  # No float conversion or rounding.

def validate(data, preview=False):
    if not isinstance(data, dict):
        raise ValueError('喜报内容格式无效')
    template_id = data.get('template', 'order-share')
    template_config(template_id)
    fields = {'template': template_id}
    share = data.get('share', '')
    if not isinstance(share, str):
        raise ValueError('签单分享内容格式无效')
    share = share.replace('\r\n', '\n').replace('\r', '\n').replace('\t', '    ').strip()
    if len(share) > 1200 or any(ord(c) < 32 and c != '\n' for c in share):
        raise ValueError('签单分享文字过长或包含无效字符')
    fields['share'] = share
    for key, maximum in (('name', 50), ('country', 80), ('customer', 140)):
        value = str(data.get(key) or '').strip()
        if len(value) > maximum or any(ord(c) < 32 for c in value):
            raise ValueError('输入文字过长或包含无效字符')
        if not preview and not value:
            raise ValueError('请填写业务员姓名、成交国家和客户名称')
        fields[key] = value
    currency = data.get('currency', 'USD')
    if currency not in CURRENCIES:
        raise ValueError('币种无效')
    raw = str(data.get('amount') or '').strip()
    if len(raw) > 100 or (raw and not re.fullmatch(r'(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{0,12})?', raw)):
        raise ValueError('请输入正数金额，最多保留 12 位小数')
    try:
        amount = Decimal(raw.replace(',', '') or '0')
    except InvalidOperation:
        raise ValueError('成交金额格式无效') from None
    if (raw or not preview) and amount <= 0:
        raise ValueError('成交金额必须大于零')
    if not preview and not data.get('avatar'):
        raise ValueError('请上传业务员头像')
    crop = data.get('crop') or {}
    if not isinstance(crop, dict):
        raise ValueError('头像位置无效')
    try:
        zoom = float(crop.get('zoom', 1))
        x, y = float(crop.get('x', 0)), float(crop.get('y', 0))
        if not all(math.isfinite(v) for v in (zoom, x, y)) or not 1 <= zoom <= 4:
            raise ValueError()
    except (ValueError, TypeError, OverflowError):
        raise ValueError('头像位置无效') from None
    fields.update(currency=currency, amount=CURRENCIES[currency] + amount_text(amount) if raw else '',
                  crop=(zoom, max(-1, min(1, x)), max(-1, min(1, y))))
    return fields

def wrap(draw, text, face, width, keep_punctuation=False):
    lines, line = [], ''
    for word in re.findall(r'\S+\s*', text):
        if line and draw.textlength(line + word.rstrip(), font=face) > width:
            lines.append(line.rstrip()); line = ''
        for char in word:
            if line and draw.textlength(line + char, font=face) > width:
                if keep_punctuation and char in '，。！？；：、,.!?;:）】》”’' and len(line) > 1:
                    lines.append(line[:-1].rstrip()); line = line[-1]
                else:
                    lines.append(line.rstrip()); line = ''
            line += char
    if line.strip():
        lines.append(line.rstrip())
    return lines

def draw_value(canvas, key, text, config=None):
    if not text:
        return
    draw = ImageDraw.Draw(canvas)
    config = config or TEMPLATES['order-share']
    left, top, right, bottom = config['boxes'][key]
    width, height = right-left, bottom-top
    for size in range(config['fonts'][key], 11 if key == 'share' else 5, -1):
        face = font(size, key in ('name', 'amount'))
        if key == 'share':
            lines = [line for paragraph in text.split('\n')
                     for line in (wrap(draw, paragraph, face, width, keep_punctuation=True) or [''])]
        else:
            lines = wrap(draw, text, face, width) if key == 'customer' and size <= 28 else [text]
        bounds = [draw.textbbox((0, 0), line, font=face) for line in lines]
        leading = round(size * (1.35 if key == 'share' else 1.18))
        total = (len(lines)-1)*leading + max(b[3]-b[1] for b in bounds)
        if total <= height and all(b[2]-b[0] <= width for b in bounds):
            break
    else:
        raise ValueError('内容过长，无法完整显示，请缩短文字或金额')
    y = top if key == 'share' else top + (height-total)/2
    for line, bbox in zip(lines, bounds):
        x = left + (width-(bbox[2]-bbox[0]))/2 if key == 'amount' else left
        draw.text((round(x-bbox[0]), round(y-bbox[1])), line, font=face,
                  fill='#811B0C' if key in ('name', 'amount') else '#47261C')
        y += leading

def compose(data, preview=False):
    fields = validate(data, preview)
    config = template_config(fields['template'])
    canvas = template(fields['template']).copy()
    if data.get('avatar'):
        photo = image_data(data['avatar'])
        zoom, x, y = fields['crop']
        avatar_box = config['avatar']
        left, top, right, bottom = avatar_box
        diameter = right-left
        side = min(photo.size)/zoom
        cx = photo.width/2 + x*(photo.width-side)/2
        cy = photo.height/2 + y*(photo.height-side)/2
        photo = photo.resize((diameter, diameter), Image.Resampling.LANCZOS,
                             box=(cx-side/2, cy-side/2, cx+side/2, cy+side/2))
        mask = Image.new('L', config['native_size'])
        painter = ImageDraw.Draw(mask)
        painter.ellipse(avatar_box, fill=255)
        ribbon = config['ribbon']
        painter.polygon(ribbon + [(ribbon[-1][0], bottom+60), (ribbon[0][0], bottom+60)], fill=0)
        alpha = ImageChops.multiply(mask.crop(avatar_box), photo.getchannel('A'))
        canvas.paste(photo.convert('RGB'), (left, top), alpha)
    for key in config['boxes']:
        draw_value(canvas, key, fields[key], config)
    output = BytesIO()
    canvas.resize(config['size'], Image.Resampling.LANCZOS).save(output, 'PNG')
    return output.getvalue()
