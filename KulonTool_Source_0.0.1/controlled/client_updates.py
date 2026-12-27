"""Pinned HTTPS release feed and bounded, hash-verified downloads. Standard library only."""
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import tempfile
from urllib.request import Request, build_opener, ProxyHandler, HTTPSHandler, HTTPRedirectHandler
from controlled.update_trust import ORIGIN, CA_PEM

MAX_PACKAGE = 512 * 1024 * 1024


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('更新配置字段重复')
        result[key] = value
    return result


def validate_release(value):
    if not isinstance(value, dict) or set(value) != {'format', 'sequence', 'version', 'sha256', 'size', 'compatibility'}:
        raise ValueError('更新配置格式无效')
    if (type(value['format']) is not int or value['format'] != 1
            or type(value['sequence']) is not int or not 8 <= value['sequence'] <= 1000000
            or not isinstance(value['version'], str) or not re.fullmatch(r'0\.0\.3-server-candidate[0-9]{1,6}', value['version'])
            or value['compatibility'] != 'departments-v1'
            or not isinstance(value['sha256'], str) or not re.fullmatch('[a-f0-9]{64}', value['sha256'])
            or type(value['size']) is not int or not 0 < value['size'] <= MAX_PACKAGE):
        raise ValueError('更新版本、兼容范围或校验信息无效')
    if int(value['version'].rsplit('candidate', 1)[1]) != value['sequence']:
        raise ValueError('更新序号与版本不一致')
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def opener():
    context = ssl.create_default_context(cadata=CA_PEM.decode('ascii'))
    return build_opener(ProxyHandler({}), HTTPSHandler(context=context), NoRedirect())


def fetch_release():
    url = ORIGIN + '/client-updates/latest.json'
    with opener().open(Request(url, headers={'Accept-Encoding':'identity'}), timeout=15) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError('更新地址返回异常')
        raw = response.read(16385)
        if not raw or len(raw) > 16384:
            raise ValueError('更新信息大小无效')
    return validate_release(json.loads(raw, object_pairs_hook=pairs))


def verify_package(path, release):
    validate_release(release)
    path = Path(path)
    if not path.is_file() or path.is_symlink() or path.stat().st_size != release['size']:
        raise ValueError('更新包大小不符')
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    if digest.hexdigest() != release['sha256']:
        raise ValueError('更新包校验失败')


def download_package(release, directory):
    validate_release(release)
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    url = ORIGIN + '/client-updates/artifacts/' + release['sha256'] + '.zip'
    fd, name = tempfile.mkstemp(prefix='download-', suffix='.zip', dir=directory)
    path = Path(name)
    try:
        with os.fdopen(fd, 'wb') as output, opener().open(Request(url, headers={'Accept-Encoding':'identity'}), timeout=30) as response:
            if response.status != 200 or response.geturl() != url:
                raise ValueError('更新下载地址异常')
            total = 0
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                total += len(block)
                if total > release['size']:
                    raise ValueError('更新下载超过声明大小')
                output.write(block)
            output.flush(); os.fsync(output.fileno())
        verify_package(path, release)
        return path
    except BaseException:
        path.unlink(missing_ok=True)
        raise
