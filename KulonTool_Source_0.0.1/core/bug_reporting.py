"""Client-side support API and screenshot preparation; no business-file access."""
import base64
import io
from pathlib import Path


def call(operation, body=None):
    from controlled.client import get_client, Client
    active = get_client()
    if active is None or not active.token:
        raise ValueError('请使用服务器客户端登录后提交工单')
    # Support uploads do not hold the main document client's request lock.
    connection = Client(active.url, transport=active.transport,
                        ca_bundle=active.verify if isinstance(active.verify,str) else None)
    connection.token = active.token
    return connection.call('bug.'+operation, body or {})


def prepare_image(image, name):
    from PIL import Image
    if image.width*image.height>32000000:
        raise ValueError('图片过大，请先裁剪截图')
    image = image.convert('RGB')
    image.thumbnail((2560,2560),Image.Resampling.LANCZOS)
    while True:
        stream=io.BytesIO();image.save(stream,format='PNG',optimize=True)
        raw=stream.getvalue()
        if len(raw)<=2*1024*1024:break
        if max(image.size)<=640:raise ValueError('图片压缩后仍超过2MB，请裁剪后提交')
        image.thumbnail((int(image.width*.8),int(image.height*.8)),Image.Resampling.LANCZOS)
    return {'name':str(name)[:120], 'content':base64.b64encode(raw).decode('ascii')}


def image_file(filename):
    from PIL import Image
    path=Path(filename)
    if path.drive.upper()=='T:' or str(path).startswith(('\\\\','//')):
        raise ValueError('请先将截图保存到本机后再选择')
    with Image.open(path) as image:
        return prepare_image(image,path.name)
