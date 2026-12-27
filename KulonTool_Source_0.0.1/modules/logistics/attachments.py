"""Scoped image storage. Files and audit records commit in the same transaction."""
from base64 import b64encode
from io import BytesIO

from PIL import Image, UnidentifiedImageError

from modules.procurement.schemas import delivery_photo_content

from .repository import identifier, now


MAX_IMAGES = 12


def image(value):
    try:
        name, content = delivery_photo_content(value)
    except ValueError as error:
        raise ValueError(str(error).replace('采购附件', '物流附件').replace('交付凭证照片', '物流附件')) from None
    mime = 'image/png' if name.lower().endswith('.png') else 'image/jpeg'
    try:
        with Image.open(BytesIO(content), formats=['PNG', 'JPEG']) as source:
            if source.get_format_mimetype() != mime or source.width * source.height > 25_000_000:
                raise ValueError('图片内容与扩展名不一致，或分辨率超过 2500 万像素')
            source.verify()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError):
        raise ValueError('附件不是有效的 PNG 或 JPEG 图片') from None
    return name, mime, content


def metadata(db, inquiry, kind, target):
    return [dict(row) for row in db.execute('''SELECT id, filename, mime, created_at
        FROM logistics_attachments WHERE inquiry_id = ? AND kind = ? AND target_id = ? AND active = 1
        ORDER BY created_at, id''', (inquiry, kind, target))]


def product_rows(db, inquiry):
    return [dict(row) for row in db.execute('''SELECT id, filename, mime, target_id AS model
        FROM logistics_attachments WHERE inquiry_id = ? AND kind = 'product_row' AND active = 1
        ORDER BY created_at, id''', (inquiry,))]


def insert(db, inquiry, kind, target, upload, actor):
    name, mime, content = upload
    key = identifier()
    db.execute('''INSERT INTO logistics_attachments
        (id, inquiry_id, kind, target_id, filename, mime, content, actor, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''', (key, inquiry, kind, target, name, mime, content, actor, now()))
    return {'id': key, 'filename': name, 'mime': mime}


def download(row):
    return {'filename': row['filename'], 'mime': row['mime'],
            'content': b64encode(row['content']).decode('ascii')}
