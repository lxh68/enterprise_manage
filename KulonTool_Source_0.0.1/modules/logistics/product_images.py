"""Draw a bounded product thumbnail from an authorized catalog PDF."""
from base64 import b64decode, b64encode

from controlled.authority import ServiceError


MAX_PDF_BYTES = 32 * 1024 * 1024
MAX_IMAGE_SIDE = 640


def from_catalog(products, account, model):
    request = {'name': model, 'kind': 'pdf'}
    part = products.handle(account, 'asset', request)
    if not 0 < part['size'] <= MAX_PDF_BYTES:
        raise ValueError('产品 PDF 超过 32 MB，无法提取图片')
    content = bytearray()
    digest = part['sha256']
    while True:
        content.extend(b64decode(part['data'], validate=True))
        offset = part['next_offset']
        if offset != len(content) or offset > part['size']:
            raise ValueError('产品 PDF 读取不完整')
        if part['eof']:
            break
        part = products.handle(account, 'asset', {**request, 'offset': offset, 'sha256': digest})
    try:
        return _image(bytes(content))
    except (ValueError, RuntimeError, OSError):
        raise ServiceError('invalid', '无法从产品 PDF 提取图片，文件可能损坏或已加密') from None


def _image(content):
    import fitz

    with fitz.open(stream=content, filetype='pdf') as document:
        if document.needs_pass or not len(document):
            raise ValueError('产品 PDF 不可读')
        page = document[0]
        crop = page.rect
        source = 'page'
        # Headline and certification logos are usually small. Prefer the largest
        # substantial embedded picture near the start of the datasheet.
        size = 0.0
        for index in range(min(2, len(document))):
            candidate = document[index]
            for image in candidate.get_image_info():
                box = fitz.Rect(image['bbox']) & candidate.rect
                if min(box.width, box.height) < 28 or min(image['width'], image['height']) < 40:
                    continue
                area = box.get_area()
                if area > size and area >= candidate.rect.get_area() * 0.018:
                    page, crop, source, size = candidate, box, 'embedded', area
        scale = MAX_IMAGE_SIDE / max(crop.width, crop.height, 1)
        pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=crop, alpha=False, annots=False)
        return {'filename': '产品PDF图片.png', 'mime': 'image/png', 'source': source,
                'content': b64encode(pixmap.tobytes('png')).decode('ascii')}
