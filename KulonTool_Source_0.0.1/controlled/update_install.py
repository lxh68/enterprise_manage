"""Version directories and atomic launcher pointer. Never edits user preferences or business files."""
from copy import deepcopy
import json
import ntpath
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import zipfile
from contextlib import contextmanager
from controlled.client_updates import validate_release, verify_package, pairs

POINTER = 'current-client.json'
LAUNCHER = 'KulonToolLauncher.exe'


@contextmanager
def installation_lock(root):
    root = local_root(root)
    path = root/'.client-update.lock'
    if path.is_symlink():
        raise ValueError('更新锁不能是链接')
    with path.open('a+b') as stream:
        if stream.tell() == 0:
            stream.write(b'0'); stream.flush()
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise OSError('另一个安装或更新正在进行') from None
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def local_root(value):
    raw = str(value)
    if raw.startswith(('\\\\', '//')) or ntpath.splitdrive(raw)[0].upper() == 'T:':
        raise ValueError('更新必须使用本机目录')
    path = Path(value).absolute()
    for parent in (path, *path.parents):
        if parent.is_symlink() or (hasattr(parent, 'is_junction') and parent.is_junction()):
            raise ValueError('更新目录不能使用链接')
    return path.resolve()


def entry(value):
    if not isinstance(value, dict) or set(value) != {'version', 'sequence'}:
        raise ValueError('启动版本无效')
    version, sequence = value['version'], value['sequence']
    if (not isinstance(version, str) or not re.fullmatch(r'0\.0\.3-server-candidate[0-9]{1,6}', version)
            or type(sequence) is not int or not 8 <= sequence <= 1000000
            or int(version.rsplit('candidate', 1)[1]) != sequence):
        raise ValueError('启动版本格式无效')
    return value


def read_pointer(root):
    root = local_root(root)
    path = root / POINTER
    if path.is_symlink():
        raise ValueError('启动配置不能是链接')
    if path.stat().st_size > 16384:
        raise ValueError('启动配置过大')
    value = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=pairs)
    if not isinstance(value, dict) or set(value) != {'format', 'current', 'previous'} or type(value['format']) is not int or value['format'] != 1:
        raise ValueError('启动配置无效')
    entry(value['current'])
    if value['previous'] is not None:
        entry(value['previous'])
    return value


def executable(root, selection):
    root = local_root(root); entry(selection)
    folder = local_root(root / selection['version'])
    path = folder / 'KulonTool.exe'
    if folder.parent != root or not path.is_file() or path.is_symlink():
        raise ValueError('客户端版本不完整')
    return path


def write_pointer(root, document):
    root = local_root(root)
    fd, name = tempfile.mkstemp(prefix='.client-pointer-', dir=root)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(document, stream, ensure_ascii=False)
            stream.flush(); os.fsync(stream.fileno())
        os.replace(name, root / POINTER)
    finally:
        Path(name).unlink(missing_ok=True)


def activate(root, version, sequence):
    root = local_root(root); selected = entry({'version':version,'sequence':sequence})
    executable(root, selected)
    if (root / POINTER).exists():
        old = read_pointer(root)
        if old['current'] == selected:
            return
        if sequence <= old['current']['sequence']:
            raise ValueError('安装版本不高于当前版本，请使用恢复上一版功能')
    else:
        old = {'current':None}
    write_pointer(root, {'format':1,'current':selected,'previous':old['current']})


def extract_payload(archive, destination):
    members = archive.infolist()
    if not members or len(members) > 5000 or sum(row.file_size for row in members) > 1024**3:
        raise ValueError('更新包文件数量或大小异常')
    seen = set()
    for member in members:
        raw = member.orig_filename; path = PurePosixPath(raw)
        if (not raw or '\\' in raw or path.is_absolute() or '..' in path.parts or ':' in raw
                or path.as_posix().rstrip('/') != raw.rstrip('/') or any(ord(c) < 32 for c in raw)
                or stat.S_ISLNK(member.external_attr >> 16)):
            raise ValueError('更新包路径无效')
        for part in path.parts:
            if (part.endswith((' ', '.')) or part.split('.')[0].upper() in
                    {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(10)],*[f'LPT{i}' for i in range(10)]}):
                raise ValueError('更新包含无效Windows路径')
        key = raw.rstrip('/').casefold()
        if key in seen:
            raise ValueError('更新包路径重复')
        seen.add(key)
        leaf = path.name.casefold()
        if (leaf in {'client-service.json','users.json','operators.json','departments.json','fumamx_public.json','fumamx_api.json','login_prefs.json','download_hints.json','current-client.json','user_settings.json','clients.json','quotations.json','order.json','freight_inquiries.json'}
                or leaf.endswith(('.cmd','.bat','.ps1','.key','.pfx','.p12'))):
            raise ValueError('更新包包含配置、业务数据或服务脚本')
    for member in members:
        target = destination.joinpath(*PurePosixPath(member.filename).parts)
        if member.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, target.open('xb') as output:
                shutil.copyfileobj(source, output)


def apply_package(root, package, release, connection):
    with installation_lock(root):
        return _apply_package(root, package, release, connection)


def _apply_package(root, package, release, connection):
    root = local_root(root); validate_release(release)
    old = read_pointer(root)
    if release['sequence'] <= old['current']['sequence']:
        raise ValueError('已是当前版本或更新版本')
    verify_package(package, release)
    target = root / release['version']
    if target.exists():
        raise FileExistsError('新版本目录已存在，请保留现场并联系管理员')
    staging = Path(tempfile.mkdtemp(prefix='.client-update-', dir=root))
    try:
        with zipfile.ZipFile(package) as archive:
            extract_payload(archive, staging)
        if not (staging/'KulonTool.exe').is_file() or not (staging/LAUNCHER).is_file():
            raise ValueError('更新包缺少客户端或启动器')
        if set(connection) != {'client-service.json','kulon-pilot-ca.pem'}:
            raise ValueError('连接配置不完整')
        for name, raw in connection.items():
            with (staging/name).open('xb') as stream:
                stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        # Detect another installer/updater changing the active pointer mid-flight.
        if read_pointer(root) != old:
            raise ValueError('当前版本已变更，请重新检查更新')
        os.rename(staging, target); staging = None
        activate(root, release['version'], release['sequence'])
        return target
    finally:
        if staging is not None:
            shutil.rmtree(staging)


def rollback(root):
    with installation_lock(root):
        return _rollback(root)


def _rollback(root):
    root = local_root(root); old = read_pointer(root)
    if old['previous'] is None:
        raise ValueError('尚无可恢复的上一版')
    executable(root, old['previous'])
    result = deepcopy(old); result['current'], result['previous'] = old['previous'], old['current']
    write_pointer(root, result)
    return executable(root, result['current'])
