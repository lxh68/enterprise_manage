"""Company business-group labels (区域+D0/D1), kept apart from Fumamx owner accounts.

A salesperson's business group is an internal organisation label such as 东澳D1.
The Fumamx "所属人" (ownerCtId) is a CRM account that owns customer rows and is
what actually scopes the private customer list. The two used to share one dialog
and one label, so owner display names leaked into the group field.
"""
from core.permissions import REGION_OWNER_GROUPS

# Chinese region label -> group prefix used in "东澳D1".
REGION_PREFIXES = {
    '亚洲': '亚洲', '亚洲区': '亚洲',
    '北美': '北美', '北美区': '北美',
    '中非': '中非', '中非区': '中非',
    '东澳': '东澳', '东澳区': '东澳',
    '欧洲': '欧洲', '欧洲区': '欧洲',
    '南美': '南美', '南美区': '南美', '南美洲': '南美',
}

# Username prefixes used by existing accounts when the region field is empty.
USERNAME_PREFIXES = {
    'AS': '亚洲', 'NA': '北美', 'MA': '中非', 'EA': '东澳',
    'EU': '欧洲', 'ED': '欧洲', 'SA': '南美',
}

BUSINESS_GROUP_CODES = tuple(sorted({code for codes in REGION_OWNER_GROUPS.values()
                                     for code in codes}))


def canonical_group(value):
    """Return the exact group code, or '' when the text is not a known group."""
    text = str(value or '').strip().replace(' ', '').replace('　', '')
    return text if text in BUSINESS_GROUP_CODES else ''


def derive_group(username, region):
    """Infer 东澳D1 style labels from the account region and its D0/D1 suffix."""
    account = str(username or '').strip().upper()
    level = account[-1:] if account[-1:] in ('0', '1') else ''
    if not level:
        return ''
    area = REGION_PREFIXES.get(str(region or '').strip(), '')
    if not area:
        area = USERNAME_PREFIXES.get(account[:2], '')
    return canonical_group(area + 'D' + level if area else '')


def group_for(document, username, region):
    """Saved group wins; otherwise derive it so existing accounts are never blank."""
    key = str(username or '').strip().casefold()
    stored = (document or {}).get('groups') or {}
    return canonical_group(stored.get(key, '')) or derive_group(username, region)


def group_summary(username, region, document=None):
    return group_for(document, username, region) or '未配置'
