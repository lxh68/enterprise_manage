"""Bounded shared collection of real public company-site links."""
from urllib.parse import urlsplit, urlunsplit, unquote
import re
import time


def host(url):
    try:return (urlsplit(url).hostname or '').lower().removeprefix('www.')
    except (ValueError, TypeError):return ''


def crawl_pages(page, domain, collect_contacts):
    """Rank real same-site links by purpose; balance business and contact coverage."""
    patterns = [
        ('company', r'about|company|who.we.are|ueber|uber.uns|unternehmen|over.ons|关于|公司介绍'),
        ('contacts', r'contact|connect.with|kontakt|impressum|联系我们|联系方式'),
        ('products', r'product|catalog|portfolio|produkt|产品|品牌|brands?'),
        ('applications', r'solution|application|industr|service|leistung|解决方案|应用|行业')]
    details = page.get('link_details', [])
    details = details if isinstance(details, list) else []
    entries = [*details, *({'url': link, 'text': ''} for link in page.get('links', []) if isinstance(link, str))]
    groups = {purpose: [] for purpose, _ in patterns}
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        link = entry.get('url')
        if not isinstance(link, str) or host(link) != domain.removeprefix('www.'):
            continue
        try:
            parts = urlsplit(link)
            port = parts.port
        except ValueError:
            continue
        if parts.scheme not in ('http', 'https') or parts.username or parts.password or port not in (None, 80, 443):
            continue
        path = unquote(parts.path)
        if (parts.query or re.search(r'\.(?:pdf|zip|png|jpe?g|svg|gif|css|js)$', path, re.I)
                or re.search(r'(?:^|/)(?:login|cart|checkout|privacy|cookie|terms|careers?|news|blog)(?:/|[-_]|$)', path, re.I)):
            continue
        url = urlunsplit((parts.scheme, parts.netloc, parts.path or '/', '', ''))
        if url in seen:
            continue
        seen.add(url)
        label = str(entry.get('text') or '')[:300]
        for purpose, pattern in patterns:
            if purpose == 'contacts' and not collect_contacts:
                continue
            if re.search(pattern, path+' '+label, re.I):
                score = (0 if re.search(pattern, path, re.I) else 1, path.count('/'), len(path))
                groups[purpose].append((score, url))
                break
    # First cover each purpose, then allow several relevant product/application pages.
    for values in groups.values():
        values.sort()
    selected = []
    for i in range(3):
        order = [purpose for purpose, _ in patterns] if i == 0 else ['products', 'applications', 'company', 'contacts']
        for purpose in order:
            if i < len(groups[purpose]) and (i < 2 or purpose == 'products'):
                selected.append((purpose, groups[purpose][i][1]))
    return selected[:12]


def walk_site(seeds, domain, read, *, collect_contacts=True, checkpoint=lambda: None,
              progress=lambda _: None, allowed=lambda: True, max_extra=7):
    """Share traversal budgets between modules; caller owns evidence validation."""
    deadline = time.monotonic()+60
    visited = {p['url'].split('#', 1)[0] for p in seeds}
    queue = [(kind, url, 1 if i == 0 else 2) for i, page in enumerate(seeds)
             for kind, url in crawl_pages(page, domain, collect_contacts)]
    attempts, counts = 0, {}
    while queue and attempts < max_extra:
        checkpoint()
        if time.monotonic() >= deadline:
            return {'attempts': attempts, 'time_limit': True}
        purpose, url, depth = queue.pop(0)
        if url in visited or counts.get(purpose, 0) >= (3 if purpose == 'products' else 2):
            continue
        if not allowed():
            break
        visited.add(url); attempts += 1; counts[purpose] = counts.get(purpose, 0)+1
        progress('采集官网内页（'+str(attempts)+'/'+str(max_extra)+'）：'+{
            'company': '公司介绍', 'products': '产品与品牌', 'applications': '应用与服务', 'contacts': '公开联系'}[purpose])
        child = read(url)
        if child and depth < 2:
            queue.extend((kind, link, depth+1) for kind, link in crawl_pages(child, domain, collect_contacts))
    return {'attempts': attempts, 'time_limit': False}
