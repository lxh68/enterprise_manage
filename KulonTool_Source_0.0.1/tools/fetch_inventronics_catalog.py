# -*- coding: utf-8 -*-
"""
英飞特(Inventronics)官网产品目录抓取工具（独立脚本，不依赖项目其他模块）。

用途：抓取英飞特全部产品，建立 型号 → 规格书PDF 映射表，
供后续集成进 ModelSearcher（inventronics 品牌）。

产出：
- data/model_index_inventronics.json   型号列表 + 元数据（供搜索）
- data/inventronics_pdf_mapping.json    {型号: 规格书PDF_URL}

抓取规律（已实测验证）：
- 全部产品来源：product-sitemap.xml（806+ 产品，不受分类页分页限制，最可靠）
- 产品详情页：/am/product/{slug}/
- 规格书PDF：详情页里 class="product-data-sheet-button" 的链接
- 型号：取 URL slug 大写（title 不可靠，有的是描述）
- 一个PDF常覆盖一个系列（文件名带 xxx 占位），对应多个具体型号

用法：
  python tools/fetch_inventronics_catalog.py                 # 全量(走sitemap, 806+产品)
  python tools/fetch_inventronics_catalog.py --limit 5 --dry-run   # 测试: 抓5个不写文件
  python tools/fetch_inventronics_catalog.py --category sensors    # 只抓一个分类(走分类页)
"""
import os
import re
import sys
import json
import time
import argparse

import requests
from urllib.parse import urlsplit, urlunsplit, quote

BASE = "https://www.inventronicsglobal.com/am"
SITEMAP_URL = BASE + "/product-sitemap.xml"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
HEADERS = {"User-Agent": UA}

CATEGORIES = [
    "accessories", "controls", "indoor-led-drivers", "led-drivers",
    "linearlight-flex", "new-energy", "power-supplies",
    "programming-tools", "sensors", "surge-protection",
]

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
INDEX_FILE = os.path.join(DATA_DIR, "model_index_inventronics.json")
MAPPING_FILE = os.path.join(DATA_DIR, "inventronics_pdf_mapping.json")

RE_PRODUCT = re.compile(r'/am/product/([a-z0-9][a-z0-9-]*)/')
RE_PAGE = re.compile(r'/page/(\d+)/')
RE_DATASHEET = re.compile(
    r'product-data-sheet-button"[^>]*?href="(https://[^"]+?\.pdf)"', re.IGNORECASE)
RE_TITLE = re.compile(r'<title>([^<]+)</title>', re.IGNORECASE)


def fetch(url, timeout=30):
    """GET 一个 URL，返回 HTML 文本或 None。"""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        if resp.status_code == 200:
            return resp.text
        print(f"  [warn] HTTP {resp.status_code}: {url}")
    except requests.RequestException as e:
        print(f"  [warn] 请求失败 {url}: {e}")
    return None


def get_slugs_from_sitemap():
    """从 product-sitemap.xml 提取所有产品 slug（最全，不受分页限制）。"""
    xml = fetch(SITEMAP_URL)
    if not xml:
        return []
    seen = set()
    slugs = []
    for m in RE_PRODUCT.finditer(xml):
        s = m.group(1)
        if s not in seen:
            seen.add(s)
            slugs.append(s)
    return slugs


def list_category_products(cat):
    """抓一个分类（含分页），返回去重产品 slug 列表（仅用于单分类测试/核对）。"""
    first = fetch(f"{BASE}/product-category/{cat}/")
    if not first:
        return []
    pages = [int(n) for n in RE_PAGE.findall(first)]
    max_page = max(pages) if pages else 1
    slugs = set(RE_PRODUCT.findall(first))
    for p in range(2, max_page + 1):
        html = fetch(f"{BASE}/product-category/{cat}/page/{p}/")
        if html:
            slugs |= set(RE_PRODUCT.findall(html))
        time.sleep(0.3)
    return sorted(slugs)


def encode_pdf_url(u):
    """把PDF地址里的非ASCII字符(如英飞特文件名里的 ∕ U+2215)百分号编码，
    否则 urllib/requests 因无法ASCII编码而下载失败。已编码的%序列不重复编码。"""
    if not u:
        return u
    p = urlsplit(u)
    return urlunsplit((p.scheme, p.netloc, quote(p.path, safe="/%"),
                       quote(p.query, safe="=&%"), p.fragment))


def parse_product(slug):
    """抓产品详情页，返回 {model, slug, pdf_url, title} 或 None。"""
    html = fetch(f"{BASE}/product/{slug}/")
    if not html:
        return None
    m = RE_DATASHEET.search(html)
    pdf_url = encode_pdf_url(m.group(1)) if m else ""
    model = slug.upper()
    tm = RE_TITLE.search(html)
    title = tm.group(1).strip() if tm else ""
    return {"model": model, "slug": slug, "pdf_url": pdf_url, "title": title}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--category", help="只抓指定分类(走分类页, 测试/核对用)")
    ap.add_argument("--limit", type=int, default=0, help="最多抓N个产品(测试)")
    ap.add_argument("--dry-run", action="store_true", help="只抓不写文件")
    args = ap.parse_args()

    # 收集待抓 slug：默认走 sitemap(全量)，--category 走分类页
    if args.category:
        slugs = list_category_products(args.category)
        src = f"分类 {args.category}"
    else:
        slugs = get_slugs_from_sitemap()
        src = "sitemap(全量)"
    if args.limit:
        slugs = slugs[:args.limit]
    total = len(slugs)
    print(f"来源: {src}，待抓产品: {total}")

    mapping = {}
    records = []
    no_pdf = []

    for i, slug in enumerate(slugs, 1):
        info = parse_product(slug)
        time.sleep(0.3)
        if not info:
            continue
        records.append(info)
        if info["pdf_url"]:
            mapping[info["model"]] = info["pdf_url"]
        else:
            no_pdf.append(info["model"])
        # 进度节流（避免 800+ 产品刷屏）
        if i % 25 == 0 or i == total:
            print(f"  进度 {i}/{total}  有规格书 {len(mapping)}  无 {len(no_pdf)}")

    print(f"\n===== 汇总 =====")
    print(f"产品总数: {len(records)}")
    print(f"有规格书: {len(mapping)}")
    print(f"无规格书: {len(no_pdf)}")
    if no_pdf:
        print(f"无规格书型号(前20): {', '.join(no_pdf[:20])}")

    if args.dry_run:
        print("\n[dry-run] 不写文件")
        return

    os.makedirs(DATA_DIR, exist_ok=True)
    with open(MAPPING_FILE, "w", encoding="utf-8") as f:
        json.dump(mapping, f, ensure_ascii=False, indent=2)
    index = {
        "brand": "inventronics",
        "source": BASE,
        "count": len(records),
        "models": [r["model"] for r in records],
        "records": records,
    }
    with open(INDEX_FILE, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)
    print(f"\n已写入:\n  {MAPPING_FILE}\n  {INDEX_FILE}")


if __name__ == "__main__":
    main()
