"""Document initials from Chinese display names, without extra dependencies."""
from bisect import bisect_right

_STARTS = (45217, 45253, 45761, 46318, 46826, 47010, 47297, 47614,
           48119, 49062, 49324, 49896, 50371, 50614, 50622, 50906,
           51387, 51446, 52218, 52698, 52980, 53689, 54481)
_LETTERS = 'ABCDEFGHJKLMNOPQRSTWXYZ'
# GB2312 level-two characters are not sorted by pronunciation.
_EXTRA = {'鑫': 'X', '钜': 'J', '尹': 'Y', '毅': 'Y', '萱': 'X'}


def _username_initials(user, name=''):
    """Stable fallback for names outside the dependency-free pronunciation table."""
    value = str(user.get('username') or name).strip().upper()
    return ''.join(char for char in value if char.isascii() and char.isalnum())


def document_initials(user):
    name = str(user.get('display_name') or '').strip()
    chinese = [char for char in name if '\u4e00' <= char <= '\u9fff']
    if not chinese:
        # Admin and historical/synthetic English accounts have no Chinese name.
        return _username_initials(user, name)
    result = []
    for char in chinese:
        if char in _EXTRA:
            result.append(_EXTRA[char])
            continue
        try:
            raw = char.encode('gb2312')
        except UnicodeEncodeError:
            raw = b''
        code = int.from_bytes(raw, 'big') if len(raw) == 2 else 0
        if not 45217 <= code <= 55289:
            # An uncommon character must not abort the entire desktop during
            # quotation-page startup. The account name is already unique and
            # remains a deterministic document-owner abbreviation.
            fallback = _username_initials(user)
            if fallback:
                return fallback
            raise ValueError('中文姓名含暂不支持的读音字符，且账号名无法生成单据姓名缩写')
        result.append(_LETTERS[bisect_right(_STARTS, code) - 1])
    return ''.join(result)
