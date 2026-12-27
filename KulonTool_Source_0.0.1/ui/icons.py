"""Small cached line icons drawn locally with the existing Pillow dependency."""
import base64
import io
from pathlib import Path
from PIL import ImageFont
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageTk


def _scaled_size(root, size):
    return round(size * max(1, min(1.5, float(root.tk.call('tk', 'scaling')) / (96 / 72))))


def _uploaded_icon_image(uploaded, color, size):
    """Keep light PNG artwork legible on the light selected-menu background."""
    image = uploaded.convert('RGBA')
    foreground = ImageColor.getrgb(color)
    selected = sum(foreground) / 3 < 160
    inset = 2 if selected else 0
    image.thumbnail((size - inset * 2, size - inset * 2), Image.Resampling.LANCZOS)
    canvas = Image.new('RGBA', (size, size))
    canvas.alpha_composite(image, ((size - image.width) // 2, (size - image.height) // 2))
    if selected:
        mask = Image.new('L', canvas.size)
        pixels = canvas.load()
        mask.putdata([
            pixels[x, y][3] if min(pixels[x, y][:3]) >= 190 else 0
            for y in range(size) for x in range(size)
        ])
        if mask.getbbox():
            outline = Image.new('RGBA', canvas.size, foreground)
            outline.putalpha(mask.filter(ImageFilter.MaxFilter(3)))
            outline.alpha_composite(canvas)
            canvas = outline
    return canvas


def nav_icon(root,kind,color,size=22):
    size=_scaled_size(root,size)
    cache=getattr(root,'_kulon_icons',{})
    key=(kind,color,size)
    if key not in cache:
        if isinstance(kind,str) and kind.startswith('data:image/png;base64,'):
            try:
                from core.module_catalog import valid_icon
                if valid_icon(kind):
                    with Image.open(io.BytesIO(base64.b64decode(kind.partition(',')[2],validate=True))) as uploaded:
                        canvas=_uploaded_icon_image(uploaded,color,size)
                    cache[key]=ImageTk.PhotoImage(canvas,master=root)
                    root._kulon_icons=cache
                    return cache[key]
            except (ValueError,OSError):
                pass
        image=Image.new('RGBA',(96,96));draw=ImageDraw.Draw(image)
        def line(points):draw.line([(x*4,y*4) for x,y in points],fill=color,width=7,joint='curve')
        def box(bounds):draw.rounded_rectangle(tuple(v*4 for v in bounds),radius=5,outline=color,width=7)
        logistics_glyphs = {'logistics-group': 0xf09b, 'logistics-quotation': 0xf0d1,
                            'logistics-receiving': 0xed0f, 'logistics-shipment': 0xf231, 'logistics-documents': 0xed0f,
                            'logistics-tracking': 0xef14, 'logistics-expenses': 0xebb4,
                            'logistics-statistics': 0xea96}
        if kind in logistics_glyphs:
            font = ImageFont.truetype(str(Path(__file__).resolve().parents[1] / 'assets/iconfont/iconfont.ttf'), 82)
            draw.text((48, 48), chr(logistics_glyphs[kind]), anchor='mm', font=font, fill=color)
        elif kind=='search':
            draw.ellipse((14,10,66,62),outline=color,width=7);line([(16,16),(22,22)])
        elif kind=='calculator':
            box((4,2,20,22));box((7,5,17,9))
            for x in (8,12,16):
                for y in (13,17):draw.ellipse((x*4-3,y*4-3,x*4+3,y*4+3),fill=color)
        elif kind=='boxes':
            line([(12,2),(22,7),(22,18),(12,23),(2,18),(2,7),(12,2),(12,12),(22,7)])
            line([(2,7),(12,12),(12,23)])
        elif kind=='rates':
            for x,y in ((5,7),(12,16),(19,10)):
                line([(x,3),(x,21)]);box((x-2,y-2,x+2,y+2))
        elif kind == 'purchase-request':
            line([(8,4),(4,4),(4,22),(20,22),(20,4),(16,4)])
            box((8,2,16,6))
            for y in (10,14,18):
                line([(7,y),(8,y)])
                line([(11,y),(17,y)])
        elif kind == 'purchase-order':
            box((3,8,21,22))
            line([(8,8),(8,5),(10,3),(14,3),(16,5),(16,8)])
            line([(8,15),(11,18),(16,13)])
        elif kind == 'supplier-storefront':
            line([(2,10),(5,3),(19,3),(22,10),(2,10)])
            line([(4,10),(4,21),(20,21),(20,10)])
            line([(9,21),(9,14),(15,14),(15,21)])
        elif kind == 'sales-progress':
            line([(3,3),(3,21),(22,21)])
            line([(7,16),(12,11),(16,13),(22,6)])
            line([(17,6),(22,6),(22,11)])
        elif kind=='refresh':
            draw.arc((18,18,78,78),start=35,end=325,fill=color,width=9)
            draw.polygon([(78,16),(78,39),(55,36)],fill=color)
        else:
            line([(5,2),(15,2),(20,7),(20,22),(5,22),(5,2)])
            line([(14,2),(14,8),(20,8)]);line([(8,12),(16,12)]);line([(8,16),(16,16)])
        cache[key]=ImageTk.PhotoImage(image.resize((size,size),Image.Resampling.LANCZOS),master=root)
        root._kulon_icons=cache
    return cache[key]


def spinner_frames(root, color, track_color=None, size=16, steps=12):
    """Return cached rotating arc PhotoImage frames for button loading states."""
    size = _scaled_size(root, size)
    cache = getattr(root, '_kulon_spinners', {})
    key = (color, track_color, size, steps)
    if key not in cache:
        frames = []
        for step in range(steps):
            image = Image.new('RGBA', (96, 96))
            draw = ImageDraw.Draw(image)
            if track_color:
                draw.ellipse((16, 16, 80, 80), outline=track_color, width=9)
            start = step * (360 / steps)
            draw.arc((16, 16, 80, 80), start=start, end=start + 115, fill=color, width=10)
            frames.append(ImageTk.PhotoImage(image.resize((size, size), Image.Resampling.LANCZOS), master=root))
        cache[key] = tuple(frames)
        root._kulon_spinners = cache
    return cache[key]
