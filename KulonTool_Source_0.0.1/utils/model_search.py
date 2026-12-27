import base64
import json
import os
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from urllib.parse import unquote, urljoin, urlsplit

import requests

from config import (
    RESOURCE_BASE_DIR,
    DATASHEET_DIR_MEANWELL, MODEL_INDEX_FILE,
    DATASHEET_DIR_MORNSUN, MODEL_INDEX_FILE_MORNSUN,
    DATASHEET_DIR_LTECH, MODEL_INDEX_FILE_LTECH,
    DATASHEET_DIR_INVENTRONICS, MODEL_INDEX_FILE_INVENTRONICS,
)
from utils.calculations import parse_packing_components
from utils.app_logger import get_logger

log = get_logger("search")


_ALLOWED_MANUFACTURER_DOMAINS = (
    "meanwell.com",
    "mornsun-power.com",
    "ltech.cn",
    "inventronicsglobal.com",
)
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 10


def _validate_manufacturer_url(url):
    """Return ``(url, root_domain)`` for an allowed manufacturer URL."""
    text = str(url or "").strip()
    if not text or "\\" in text or any(char in text for char in "\r\n\t"):
        raise requests.exceptions.InvalidURL("Empty or malformed manufacturer URL")

    try:
        parsed = urlsplit(text)
        port = parsed.port
    except (TypeError, ValueError) as exc:
        raise requests.exceptions.InvalidURL("Malformed manufacturer URL") from exc

    if parsed.scheme.lower() != "https":
        raise requests.exceptions.InvalidURL("Manufacturer URLs must use HTTPS")
    if not parsed.netloc or not parsed.hostname:
        raise requests.exceptions.InvalidURL("Manufacturer URL has no host")
    if parsed.username is not None or parsed.password is not None:
        raise requests.exceptions.InvalidURL("Manufacturer URL must not contain userinfo")
    if parsed.netloc.endswith(":"):
        raise requests.exceptions.InvalidURL("Manufacturer URL has an empty port")
    if port not in (None, 443):
        raise requests.exceptions.InvalidURL("Manufacturer URL uses a forbidden port")

    hostname = parsed.hostname.lower()
    labels = hostname.split(".")
    if not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in labels
    ):
        raise requests.exceptions.InvalidURL("Manufacturer URL host is malformed")
    root_domain = next(
        (
            domain
            for domain in _ALLOWED_MANUFACTURER_DOMAINS
            if hostname == domain or hostname.endswith(f".{domain}")
        ),
        None,
    )
    if root_domain is None:
        raise requests.exceptions.InvalidURL("Manufacturer URL host is not allowed")
    return text, root_domain


def _allowed_manufacturer_url(url):
    """Return a safe URL or ``None`` for untrusted index/page/mapping values."""
    try:
        return _validate_manufacturer_url(url)[0]
    except requests.exceptions.InvalidURL:
        return None


def _manufacturer_request(method, url, **kwargs):
    """Issue an allowlisted GET/HEAD and validate every redirect before sending it."""
    normalized_method = str(method or "").upper()
    if normalized_method not in {"GET", "HEAD"}:
        raise ValueError("Only GET and HEAD requests are supported")

    current_url, root_domain = _validate_manufacturer_url(url)
    request_kwargs = dict(kwargs)
    request_kwargs.pop("allow_redirects", None)

    for redirect_count in range(_MAX_REDIRECTS + 1):
        response = requests.request(
            normalized_method,
            current_url,
            allow_redirects=False,
            **request_kwargs,
        )
        if response.status_code not in _REDIRECT_STATUS_CODES:
            return response

        location = response.headers.get("location")
        if not location:
            return response
        if redirect_count >= _MAX_REDIRECTS:
            response.close()
            raise requests.exceptions.TooManyRedirects(
                f"Exceeded {_MAX_REDIRECTS} manufacturer redirects"
            )

        next_url = urljoin(current_url, str(location).strip())
        try:
            next_url, next_root_domain = _validate_manufacturer_url(next_url)
            if next_root_domain != root_domain:
                raise requests.exceptions.InvalidURL(
                    "Cross-domain manufacturer redirect is not allowed"
                )
        except requests.exceptions.InvalidURL:
            response.close()
            raise

        response.close()
        current_url = next_url
        # Query params belong to the original request and must not be replayed
        # after Location has supplied the next URL.
        request_kwargs.pop("params", None)

    raise requests.exceptions.TooManyRedirects(
        f"Exceeded {_MAX_REDIRECTS} manufacturer redirects"
    )


class ModelSearcher:
    MODEL_CATALOG_URL = "https://www.meanwell.com/productSeries.aspx?i=16&c=6#tag-6-16"
    # 金升阳英文站（规格书为英文版）；型号目录与 PDF 路径同此域名。
    MORNSUN_BASE = "https://www.mornsun-power.com"
    # 型号目录从产品分类页抓取（当前在售型号，准确）；不再用 2020 年的旧 sitemap。
    MORNSUN_PRODUCTS_URL = MORNSUN_BASE + "/html/products.html"
    META_KEY = "__meta__"

    def __init__(self, brand="meanwell"):
        # brand: "meanwell"（默认，MEANWELL目录）、"mornsun"（金升阳，MORNSUN目录）或 "ltech"（雷特，LTECH目录）
        self.brand = brand or "meanwell"
        if self.brand == "mornsun":
            self.index_file = MODEL_INDEX_FILE_MORNSUN
            self.datasheet_dir = DATASHEET_DIR_MORNSUN
        elif self.brand == "ltech":
            self.index_file = MODEL_INDEX_FILE_LTECH
            self.datasheet_dir = DATASHEET_DIR_LTECH
        elif self.brand == "inventronics":
            self.index_file = MODEL_INDEX_FILE_INVENTRONICS
            self.datasheet_dir = DATASHEET_DIR_INVENTRONICS
        else:
            self.index_file = MODEL_INDEX_FILE
            self.datasheet_dir = DATASHEET_DIR_MEANWELL
        from config import DATASHEET_SHARED_DIR
        self.shared_datasheet_dir = (os.path.join(DATASHEET_SHARED_DIR, os.path.basename(self.datasheet_dir))
                                     if DATASHEET_SHARED_DIR else '')
        self._ensure_dirs()
        self.index = self._load_index()

    def _ensure_dirs(self):
        os.makedirs(os.path.dirname(self.index_file), exist_ok=True)
        if not os.path.exists(self.index_file):
            with open(self.index_file, "w", encoding="utf-8") as f:
                json.dump({}, f, ensure_ascii=False, indent=4)

    def _load_index(self):
        try:
            with open(self.index_file, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_index(self):
        try:
            with open(self.index_file, "w", encoding="utf-8") as f:
                json.dump(self.index, f, indent=4, ensure_ascii=False)
        except OSError:
            # index 多在 T 盘网络共享，写失败（断连/权限）此前静默吞掉，难排查
            log.warning("型号索引保存失败(品牌 %s): %s", self.brand, self.index_file, exc_info=True)

    def _get_meta(self):
        meta = self.index.get(self.META_KEY, {})
        return meta if isinstance(meta, dict) else {}

    def _set_meta(self, **kwargs):
        meta = self._get_meta()
        meta.update(kwargs)
        self.index[self.META_KEY] = meta
        self._save_index()

    def _iter_index_entries(self):
        for model, url in self.index.items():
            if str(model).startswith("__"):
                continue
            safe_url = _allowed_manufacturer_url(url)
            if safe_url:
                yield model, safe_url

    def get_catalog_models(self):
        catalog_models = self._get_meta().get("catalog_models", [])
        if not isinstance(catalog_models, list):
            catalog_models = []
        models = [str(model).strip() for model in catalog_models if str(model).strip()]
        # 雷特/英飞特：目录直接以「随包映射表」为权威来源，不依赖 T 盘 index 的
        # __meta__（那要靠一次易失败/易被抢锁的异步 sync 才会写入，部署后常为空，
        # 导致界面「目录为空」）。映射表打包在 _internal/data/，永远存在。
        if not models and self.brand in ("ltech", "inventronics"):
            models = self._brand_mapping_models()
        return models

    def _brand_mapping_file(self):
        if self.brand == "ltech":
            return self.LTECH_PDF_MAPPING_FILE
        if self.brand == "inventronics":
            return self.INVENTRONICS_PDF_MAPPING_FILE
        return None

    def _load_brand_mapping(self):
        """读取雷特/英飞特随包映射表，返回 {原始型号: 清理后的URL}，结果缓存内存。"""
        cached = getattr(self, "_brand_mapping_cache", None)
        if cached is not None:
            return cached
        result = {}
        mapping_file = self._brand_mapping_file()
        if mapping_file:
            try:
                with open(mapping_file, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        model = str(k).strip()
                        safe_url = _allowed_manufacturer_url(
                            re.sub(r"\s+", "", str(v or ""))
                        )
                        if model and safe_url:
                            result[model] = safe_url
            except (OSError, json.JSONDecodeError):
                pass
        self._brand_mapping_cache = result
        return result

    def _brand_mapping_models(self):
        """映射表里的全部型号（原始名，已排序）——作为目录源。"""
        return sorted(self._load_brand_mapping().keys())

    def get_catalog_pdf_map(self):
        """返回 {规范化型号: PDF_URL}，供构建列表时批量查 URL（仅雷特/英飞特用）。

        绝不能对每个型号调 find_online：那会逐个重读映射表文件 + 写 index
        （部署时写 T 盘网络共享）+ HEAD 请求，数百型号时 UI 线程卡死
        （实测 804 型号需 ~16 分钟，网络盘则永久无响应）。
        """
        cached = getattr(self, "_pdf_map_cache", None)
        if cached is not None:
            return cached
        result = {self._normalize_model(k): v for k, v in self._load_brand_mapping().items()}
        self._pdf_map_cache = result
        return result

    def _normalize_model(self, model_query):
        return re.sub(r"\s+", "", str(model_query or "").upper())

    def _has_series_boundary(self, shorter_name, longer_name):
        if not longer_name.startswith(shorter_name):
            return False
        if len(longer_name) == len(shorter_name):
            return True
        return longer_name[len(shorter_name)] in "-_("

    def _pdf_filename(self, model):
        safe_model = str(model or "").strip().replace("/", "_").replace("\\", "_")
        return f"{safe_model}.pdf"

    def get_local_path(self, model):
        for directory in self._pdf_roots():
            path = os.path.join(directory, self._pdf_filename(model))
            if os.path.isfile(path):
                return path
        return None

    def _pdf_roots(self):
        # Local downloads take precedence; never create/write the shared root.
        return [self.datasheet_dir] + ([self.shared_datasheet_dir] if self.shared_datasheet_dir else [])

    def find_product_packing(self, product_name, all_products_data):
        """
        Finds packing information for a product, prioritizing exact match, then longest prefix match.
        Returns a parsed packing dictionary or None.
        """
        target_name_normalized = self._normalize_model(product_name)
        if not target_name_normalized:
            return None

        products = all_products_data.get("products", [])
        
        # 1. Try exact match first
        for p in products:
            p_name_normalized = self._normalize_model(p.get("name", ""))
            if p_name_normalized == target_name_normalized and p.get("packing"):
                return parse_packing_components(p["packing"])

        # 2. Try longest prefix match (series match)
        best_match_packing = None
        best_length = -1
        for p in products:
            series_name_normalized = self._normalize_model(p.get("name", ""))
            if not series_name_normalized:
                continue
            
            # Check if the series name is a prefix of the target product name
            # And if the series itself has packing information
            if target_name_normalized.startswith(series_name_normalized) and p.get("packing"):
                if len(series_name_normalized) > best_length:
                    best_length = len(series_name_normalized)
                    best_match_packing = parse_packing_components(p["packing"])

        if best_match_packing:
            return best_match_packing

        # 3. If user enters a series name like LRS-350, allow fallback to a matching variant
        # such as LRS-350-24 when packing is shared across the series.
        best_variant_packing = None
        best_variant_length = None
        for p in products:
            variant_name_normalized = self._normalize_model(p.get("name", ""))
            if not variant_name_normalized or not p.get("packing"):
                continue

            if self._has_series_boundary(target_name_normalized, variant_name_normalized):
                current_length = len(variant_name_normalized)
                if best_variant_length is None or current_length < best_variant_length:
                    best_variant_length = current_length
                    best_variant_packing = parse_packing_components(p["packing"])

        return best_variant_packing

    def suggest_models(self, model_query, limit=12, source_models=None):
        query = self._normalize_model(model_query)
        if not query:
            return []

        def rank(model_name):
            key = self._normalize_model(model_name)
            if key == query:
                return (0, len(model_name), model_name)
            if key.startswith(query):
                return (1, len(model_name), model_name)
            return (2, len(model_name), model_name)

        if source_models is None:
            source_models = self.get_catalog_models()
        else:
            deduped_models = []
            seen = set()
            for model in source_models:
                model_text = str(model or "").strip()
                if not model_text:
                    continue
                key = self._normalize_model(model_text)
                if key in seen:
                    continue
                seen.add(key)
                deduped_models.append(model_text)
            source_models = deduped_models

        if not source_models:
            return []
        matches = [model for model in source_models if query in self._normalize_model(model)]
        matches.sort(key=rank)
        return matches[:limit]

    def search_local(self, model_query):
        query = self._normalize_model(model_query)
        if not query:
            return []

        results = []
        for model, url in self._iter_index_entries():
            if query in self._normalize_model(model):
                results.append({
                    "model": model,
                    "url": url,
                    "local": self.get_local_path(model),
                })

        results.sort(key=lambda item: (
            0 if self._normalize_model(item["model"]) == query else 1,
            0 if self._normalize_model(item["model"]).startswith(query) else 1,
            len(item["model"]),
            item["model"],
        ))
        return results

    def list_cached_pdfs(self):
        results = []
        available = {}
        for directory in self._pdf_roots():
            try:
                for filename in os.listdir(directory):
                    available.setdefault(filename.casefold(), (directory, filename))
            except OSError:
                continue
        for directory, filename in available.values():
            if not filename.lower().endswith(".pdf"):
                continue
            local_path = os.path.join(directory, filename)
            if not os.path.isfile(local_path):
                continue

            model = os.path.splitext(filename)[0]
            url = _allowed_manufacturer_url(self.index.get(model))
            if url is None:
                normalized_model = self._normalize_model(model)
                for index_model, index_url in self._iter_index_entries():
                    if self._normalize_model(index_model) == normalized_model:
                        url = index_url
                        break

            results.append({
                "model": model,
                "url": url,
                "local": local_path,
            })

        results.sort(key=lambda item: self._normalize_model(item["model"]))
        return results

    def _find_online_with_patterns(self, model):
        url = f"https://www.meanwell.com/webapp/product/search.aspx?prod={model}"
        try:
            response = _manufacturer_request(
                "GET", url, timeout=12, allow_redirects=True
            )
            if response.status_code == 200:
                return url, "已通过 Mean Well 产品页入口找到"
        except requests.RequestException:
            pass
        if "-" not in model:
            return None, "当前输入更像系列名而不是完整型号；未命中 Mean Well 产品页入口地址"
        return None, "已尝试 Mean Well 产品页入口地址，但页面不可访问"

    def _resolve_meanwell_download_url(self, url):
        text = str(url or "").strip()
        if not text:
            return None
        if "webapp/product/search.aspx?prod=" not in text:
            return _allowed_manufacturer_url(text)

        try:
            response = _manufacturer_request(
                "GET", text, timeout=20, allow_redirects=True
            )
            response.raise_for_status()
        except requests.RequestException:
            return None

        content_type = str(response.headers.get("content-type", "")).lower()
        if "application/pdf" in content_type or response.content.startswith(b"%PDF"):
            return response.url

        html = response.text or ""
        prod_match = re.search(r"prod=([^&]+)", text, re.IGNORECASE)
        prod = unquote(prod_match.group(1)).strip() if prod_match else ""
        series = "-".join(prod.split("-")[:2]) or prod

        candidate_urls = []
        seen_candidates = set()

        def add_candidate(raw_url):
            raw_url = str(raw_url or "").strip()
            if not raw_url or ".pdf" not in raw_url.lower():
                return

            normalized = raw_url.replace("\\/", "/")
            if normalized.startswith("//"):
                normalized = f"https:{normalized}"
            elif normalized.lower().startswith("http://") or normalized.lower().startswith("https://"):
                pass
            else:
                normalized = urljoin(response.url, normalized)

            normalized = _allowed_manufacturer_url(normalized)
            if normalized and normalized not in seen_candidates:
                seen_candidates.add(normalized)
                candidate_urls.append(normalized)

        # Highest priority: the product page often embeds the exact datasheet path.
        direct_patterns = [
            r'["\']([^"\']*upload/pdf/[^"\']+\.pdf[^"\']*)["\']',
            r'["\']([^"\']+\.pdf(?:\?[^"\']*)?)["\']',
        ]
        for pattern in direct_patterns:
            for match in re.findall(pattern, html, re.IGNORECASE):
                add_candidate(unquote(match).strip())

        # Fallback: PDF.js viewer parameter sometimes contains a plain filename.
        viewer_matches = re.findall(r'pdf=([A-Za-z0-9_\-().]+\.pdf)', html, re.IGNORECASE)
        for match in viewer_matches:
            pdf_name = unquote(match).strip()
            if not pdf_name:
                continue
            if prod:
                add_candidate(f"https://www.meanwell.com/Upload/PDF/{prod}/{pdf_name}")
            if series:
                add_candidate(f"https://www.meanwell.com/Upload/PDF/{series}/{pdf_name}")
            add_candidate(f"https://www.meanwell.com/Upload/PDF/{pdf_name}")

        # Some viewer links encode the PDF filename with base64.
        encoded_viewer_matches = re.findall(r'pdf=([A-Za-z0-9+/=]+)', html, re.IGNORECASE)
        for match in encoded_viewer_matches:
            try:
                decoded = base64.b64decode(match).decode("utf-8", errors="ignore").strip()
            except Exception:
                continue
            if not decoded.lower().endswith(".pdf"):
                continue
            if prod:
                add_candidate(f"https://www.meanwell.com/Upload/PDF/{prod}/{decoded}")
            if series:
                add_candidate(f"https://www.meanwell.com/Upload/PDF/{series}/{decoded}")
            add_candidate(f"https://www.meanwell.com/Upload/PDF/{decoded}")

        # Fallback: explicit "File Name: XXX" text rendered on the page.
        file_name_matches = re.findall(r'File\s*Name:\s*([A-Za-z0-9_\-().]+)', html, re.IGNORECASE)
        for match in file_name_matches:
            pdf_name = unquote(match).strip()
            if not pdf_name:
                continue
            if not pdf_name.lower().endswith(".pdf"):
                pdf_name = f"{pdf_name}.pdf"
            if prod:
                add_candidate(f"https://www.meanwell.com/Upload/PDF/{prod}/{pdf_name}")
            if series:
                add_candidate(f"https://www.meanwell.com/Upload/PDF/{series}/{pdf_name}")
            add_candidate(f"https://www.meanwell.com/Upload/PDF/{pdf_name}")

        checked = set()
        for candidate_url in candidate_urls:
            if not candidate_url or candidate_url in checked:
                continue
            checked.add(candidate_url)
            try:
                head_resp = _manufacturer_request(
                    "HEAD", candidate_url, timeout=10, allow_redirects=True
                )
                if head_resp.status_code == 200:
                    return candidate_url
            except requests.RequestException:
                continue
        return None

    def _extract_model_names_from_html(self, html_text):
        if not html_text:
            return []
        # Pattern matches model names in URLs like ?prod=RS-15
        # Also handles cases like ?prod=UHP-200(R)
        pattern = r"prod=([A-Z0-9\-()_\.]+)"
        matches = re.findall(pattern, html_text, re.IGNORECASE)
        
        deduped = []
        seen = set()
        for model in matches:
            # Clean up the model name (remove any trailing characters that might be caught)
            clean_model = model.strip().upper()
            if not clean_model or len(clean_model) < 2 or len(clean_model) > 40:
                continue
            # Must contain at least one digit to be a valid model name in this context
            if not re.search(r"\d", clean_model):
                continue
            
            key = self._normalize_model(clean_model)
            if key not in seen:
                seen.add(key)
                deduped.append(clean_model)
        
        return sorted(deduped)

    def default_product_page_url(self, model):
        """按品牌生成型号的产品页入口地址（供 UI 列表/下载使用）。"""
        clean = str(model or "").strip()
        if self.brand == "mornsun":
            return f"{self.MORNSUN_BASE}/html/pdf/{clean}.html"
        if self.brand == "ltech":
            # 雷特型号页URL规律：/html/productList/{类别}/{子类别}/{型号}.html
            # 但具体类别未知，先用通用格式，实际下载时会直接用PDF地址
            return f"https://www.ltech.cn/uploads/pdf/en/{clean}.pdf"
        if self.brand == "inventronics":
            # 英飞特产品页：/am/product/{slug}/（slug 为型号小写）；下载时走映射表PDF地址
            return f"https://www.inventronicsglobal.com/am/product/{clean.lower()}/"
        return f"https://www.meanwell.com/webapp/product/search.aspx?prod={clean}"

    def _resolve_download_url(self, url):
        """按品牌把「产品页地址」解析成真正的 PDF 下载地址。"""
        if self.brand == "mornsun":
            return self._resolve_mornsun_download_url(url)
        if self.brand == "ltech":
            return self._resolve_ltech_download_url(url)
        if self.brand == "inventronics":
            return self._resolve_inventronics_download_url(url)
        return self._resolve_meanwell_download_url(url)

    # ---------- 金升阳（MORNSUN）品牌专用 ----------
    def _mornsun_categories(self):
        """从官网产品总览页解析出全部产品分类页地址。"""
        resp = _manufacturer_request(
            "GET",
            self.MORNSUN_PRODUCTS_URL, timeout=30,
            headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        cats = set()
        for h in re.findall(r'href=["\']([^"\']+)["\']', resp.text):
            m = re.search(r"(/html/products/\d+/[^?\"']+\.html)", h)
            if m:
                cats.add(m.group(1))
        return sorted(cats)

    def _mornsun_models_in_html(self, html):
        """从一页 HTML 里抽取型号页 /html/pdf/{型号}.html 的型号 slug。"""
        out = set()
        for raw in re.findall(r"/html/pdf/([^/\"']+?)\.html", html, re.IGNORECASE):
            slug = unquote(raw).strip()
            # 去掉认证标记前缀如 "(C)"；只保留常规型号字符且至少含一位数字
            slug = re.sub(r"^\([^)]*\)", "", slug).strip()
            if not slug or not re.search(r"\d", slug):
                continue
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-]*", slug):
                continue
            out.add(slug)
        return out

    def _crawl_mornsun_category(self, cat):
        """抓取单个分类页（含分页）下的全部型号。"""
        url = self.MORNSUN_BASE + cat
        found = set()
        try:
            resp = _manufacturer_request(
                "GET", url, timeout=30, headers={"User-Agent": "Mozilla/5.0"}
            )
            resp.raise_for_status()
        except requests.RequestException:
            return found
        found |= self._mornsun_models_in_html(resp.text)
        pages = [int(p) for p in re.findall(r"\?page=(\d+)", resp.text)]
        for p in range(2, (max(pages) if pages else 1) + 1):
            try:
                rr = _manufacturer_request(
                    "GET", f"{url}?page={p}", timeout=30,
                    headers={"User-Agent": "Mozilla/5.0"})
                rr.raise_for_status()
                found |= self._mornsun_models_in_html(rr.text)
            except requests.RequestException:
                continue
        return found

    def _sync_catalog_mornsun(self):
        """遍历金升阳官网产品分类页（含分页）抓取**当前在售**型号。
        弃用旧 sitemap（2020 年生成，型号过时/错位），改用产品目录页确保准确。"""
        cached = self.get_catalog_models()
        try:
            cats = self._mornsun_categories()
        except requests.RequestException as e:
            return cached, f"金升阳型号目录抓取失败: {e}"
        if not cats:
            return cached, "金升阳型号目录抓取失败: 未找到产品分类页"

        models = set()
        with ThreadPoolExecutor(max_workers=10) as ex:
            futures = [ex.submit(self._crawl_mornsun_category, c) for c in cats]
            for fut in as_completed(futures):
                models |= fut.result()

        if not models:
            return cached, "金升阳型号目录抓取失败: 未能从产品目录解析到型号"
        models = sorted(models)
        self._set_meta(
            catalog_models=models,
            catalog_source_url=self.MORNSUN_PRODUCTS_URL,
            last_sync=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            model_count=len(models),
        )
        return models, f"已成功同步金升阳型号目录，共识别 {len(models)} 个型号"

    def _find_online_mornsun(self, model_query):
        normalized = self._normalize_model(model_query)
        if not normalized:
            return None, None, "输入为空，无法搜索"
        for model, url in self._iter_index_entries():
            if self._normalize_model(model) == normalized:
                cached = str(url or "").strip()
                # 已解析到 PDF 的直接复用；页面型旧链接（可能是 .cn）一律按当前英文站重建
                if cached.lower().endswith(".pdf"):
                    return model, cached, "已在本地索引中命中"
                break
        # 金升阳型号页 URL 规律固定，直接构造；实际 PDF 在下载时按规律拼/解析
        page_url = self.default_product_page_url(model_query)
        self.index[normalized] = page_url
        self._save_index()
        return str(model_query).strip(), page_url, "已按金升阳型号页规律生成入口地址"

    def _mornsun_model_from_url(self, text):
        """从型号页地址或裸型号名里提取型号 slug。"""
        m = re.search(r"/html/pdf/(.+?)\.html", text, re.IGNORECASE)
        if m:
            return unquote(m.group(1)).strip()
        if "/" not in text and not text.lower().startswith("http"):
            return text.strip()
        return None

    def _http_get_retry(self, url, retries=3, backoff=1.5, **kwargs):
        """带重试+退避的 GET：金升阳官网在频繁请求下会丢连接(限流)，
        重试可让偶发限流自动恢复，避免假性「下载失败」。"""
        kwargs.setdefault("headers", {"User-Agent": "Mozilla/5.0"})
        last_exc = None
        for attempt in range(retries):
            try:
                return _manufacturer_request("GET", url, **kwargs)
            except (
                requests.exceptions.InvalidURL,
                requests.exceptions.TooManyRedirects,
            ):
                raise
            except requests.RequestException as exc:
                last_exc = exc
                if attempt < retries - 1:
                    time.sleep(backoff * (attempt + 1))
        raise last_exc

    def _is_pdf_url(self, url):
        """快速校验某地址是否真的是 PDF（200 + content-type/魔数）。"""
        try:
            resp = self._http_get_retry(
                url, retries=3, timeout=20, stream=True, allow_redirects=True)
        except requests.RequestException:
            return False
        try:
            if resp.status_code != 200:
                return False
            ctype = str(resp.headers.get("content-type", "")).lower()
            if "application/pdf" in ctype:
                return True
            return resp.raw.read(5).startswith(b"%PDF")
        finally:
            resp.close()

    def _resolve_mornsun_download_url(self, url):
        """金升阳：优先按固定规律直接拼 PDF 地址（最稳/最快），失败再回退抓页面。"""
        text = str(url or "").strip()
        if not text:
            return None
        if text.lower().endswith(".pdf"):
            return _allowed_manufacturer_url(text)
        # 1) 直接构造：{英文站}/public/uploads/pdf/{型号}.pdf
        model = self._mornsun_model_from_url(text)
        if model:
            direct = f"{self.MORNSUN_BASE}/public/uploads/pdf/{model}.pdf"
            if self._is_pdf_url(direct):
                return direct
        # 2) 回退：抓型号页里的真实 pdf 链接。
        #    注意：很多变体(如 XT 系列)用系列共用规格书，文件名与型号不同且**含括号**
        #    (如 A_XT-1WR3(-TR).pdf)，通过页面里嵌入的 <iframe src="...pdf"> 预览器给出。
        #    认证/合规 PDF 在 /index/... 下，不在 /public/uploads/pdf/，不会被下面的规律匹配到。
        page = text if text.lower().endswith(".html") else self.default_product_page_url(model or text)
        try:
            resp = self._http_get_retry(
                page, retries=3, timeout=20, allow_redirects=True)
            resp.raise_for_status()
        except requests.RequestException:
            return None
        for pattern in (
            # 优先：内嵌预览器 iframe 指向的规格书 PDF（最可靠，允许文件名含括号）
            r'<iframe[^>]+src=["\']([^"\']*/public/uploads/pdf/[^"\']+?\.pdf)["\']',
            # 兜底：页面里任意 /public/uploads/pdf/*.pdf（允许括号，引号内非贪婪到首个 .pdf）
            r'(https?://[^"\']*?/public/uploads/pdf/[^"\']+?\.pdf)',
            r'(/public/uploads/pdf/[^"\']+?\.pdf)',
        ):
            matches = re.findall(pattern, resp.text, re.IGNORECASE)
            if matches:
                candidate = urljoin(self.MORNSUN_BASE + "/", matches[0].strip())
                safe_candidate = _allowed_manufacturer_url(candidate)
                if safe_candidate:
                    return safe_candidate
        return None

    def sync_model_catalog(self):
        if self.brand == "mornsun":
            return self._sync_catalog_mornsun()
        if self.brand == "ltech":
            return self._sync_catalog_ltech()
        if self.brand == "inventronics":
            return self._sync_catalog_inventronics()
        cached_models = self.get_catalog_models()

        # 明纬目录页可以直接访问，不需要第三方搜索或抓取服务。
        try:
            response = _manufacturer_request(
                "GET",
                self.MODEL_CATALOG_URL,
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=30,
                allow_redirects=True,
            )
            response.raise_for_status()
        except requests.RequestException as e:
            return cached_models, f"官网型号目录抓取失败: {e}"

        models = self._extract_model_names_from_html(response.text)
        if not models:
            return cached_models, "官网型号目录抓取失败: 未能从页面解析到型号"

        self._set_meta(
            catalog_models=models,
            catalog_source_url=self.MODEL_CATALOG_URL,
            last_sync=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            model_count=len(models)
        )
        return models, f"已成功同步官网型号目录，共识别 {len(models)} 个型号"

    # ---------- 雷特（LTECH）品牌专用 ----------
    LTECH_BASE = "https://www.ltech.cn"
    # 雷特PDF地址映射表（从官网爬取，存放在 data/ltech_pdf_mapping.json）
    LTECH_PDF_MAPPING_FILE = os.path.join(RESOURCE_BASE_DIR, "data", "ltech_pdf_mapping.json")

    def _ltech_models_in_html(self, html):
        """从一页HTML里提取雷特型号。雷特型号通常在产品链接中，如 /html/productList/.../{型号}.html"""
        out = set()
        # 匹配产品详情页链接中的型号
        for raw in re.findall(r'/html/productList/[^/]+/[^/]+/([A-Za-z0-9][A-Za-z0-9.\-]+)\.html', html, re.IGNORECASE):
            model = raw.strip()
            # 过滤掉太短或不含数字的（可能是分类页）
            if len(model) < 3 or not re.search(r'\d', model):
                continue
            out.add(model)
        # 也匹配控制器页面的型号
        for raw in re.findall(r'/html/LED_Control/[^/]+/([A-Za-z0-9][A-Za-z0-9.\-]+)\.html', html, re.IGNORECASE):
            model = raw.strip()
            if len(model) < 3 or not re.search(r'\d', model):
                continue
            out.add(model)
        return out

    def _crawl_ltech_list(self, list_path):
        """抓取单个雷特产品列表页下的所有型号。"""
        url = self.LTECH_BASE + list_path
        found = set()
        try:
            resp = _manufacturer_request(
                "GET", url, timeout=30, headers={"User-Agent": "Mozilla/5.0"}
            )
            resp.raise_for_status()
        except requests.RequestException:
            return found
        found |= self._ltech_models_in_html(resp.text)
        return found

    def _sync_catalog_ltech(self):
        """从映射表中加载雷特型号目录。"""
        cached = self.get_catalog_models()

        models = sorted(self._load_brand_mapping().keys())

        if not models:
            return cached, "雷特型号目录加载失败: 映射表为空"

        self._set_meta(
            catalog_models=models,
            catalog_source_url=self.LTECH_BASE,
            last_sync=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            model_count=len(models),
        )
        return models, f"已成功加载雷特型号目录，共识别 {len(models)} 个型号"

    def _find_online_ltech(self, model_query):
        """雷特型号在线搜索：从映射表中查找PDF地址。"""
        normalized = self._normalize_model(model_query)
        if not normalized:
            return None, None, "输入为空，无法搜索"

        # 先查本地索引
        for model, url in self._iter_index_entries():
            if self._normalize_model(model) == normalized:
                cached = str(url or "").strip()
                if cached.lower().endswith(".pdf"):
                    # 检查PDF是否还存在
                    try:
                        resp = _manufacturer_request(
                            "HEAD", cached, timeout=10, allow_redirects=True
                        )
                        if resp.status_code == 200:
                            return model, cached, "已在本地索引中命中"
                    except requests.RequestException:
                        pass
                break

        # 从映射表中查找PDF地址
        try:
            pdf_mapping = self._load_brand_mapping()

            # 精确匹配
            if normalized in pdf_mapping:
                pdf_url = pdf_mapping[normalized]
                self.index[normalized] = pdf_url
                self._save_index()
                return str(model_query).strip(), pdf_url, "已从映射表中找到PDF地址"

            # 大小写不敏感匹配
            for model_name, pdf_url in pdf_mapping.items():
                if self._normalize_model(model_name) == normalized:
                    self.index[normalized] = pdf_url
                    self._save_index()
                    return str(model_query).strip(), pdf_url, "已从映射表中找到PDF地址"
        except (OSError, json.JSONDecodeError):
            pass

        # 所有尝试都失败
        return str(model_query).strip(), None, f"未找到该型号的规格书PDF，您可以在雷特官网查看产品详情"

    # ---------- 英飞特（Inventronics）品牌专用 ----------
    INVENTRONICS_BASE = "https://www.inventronicsglobal.com/am"
    # 英飞特PDF地址映射表（预抓取，存放在 data/inventronics_pdf_mapping.json）。
    # 英飞特PDF命名无统一规律，必须查表，不能URL直拼。
    INVENTRONICS_PDF_MAPPING_FILE = os.path.join(RESOURCE_BASE_DIR, "data", "inventronics_pdf_mapping.json")

    def _sync_catalog_inventronics(self):
        """从映射表中加载英飞特型号目录。"""
        cached = self.get_catalog_models()
        models = sorted(self._load_brand_mapping().keys())

        if not models:
            return cached, "英飞特型号目录加载失败: 映射表为空"

        self._set_meta(
            catalog_models=models,
            catalog_source_url=self.INVENTRONICS_BASE,
            last_sync=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            model_count=len(models),
        )
        return models, f"已成功加载英飞特型号目录，共识别 {len(models)} 个型号"

    def _find_online_inventronics(self, model_query):
        """英飞特型号在线搜索：从映射表中查找PDF地址（命名无规律，纯查表）。"""
        normalized = self._normalize_model(model_query)
        if not normalized:
            return None, None, "输入为空，无法搜索"

        # 先查本地索引
        for model, url in self._iter_index_entries():
            if self._normalize_model(model) == normalized:
                cached = str(url or "").strip()
                if cached.lower().endswith(".pdf"):
                    try:
                        resp = _manufacturer_request(
                            "HEAD", cached, timeout=10, allow_redirects=True
                        )
                        if resp.status_code == 200:
                            return model, cached, "已在本地索引中命中"
                    except requests.RequestException:
                        pass
                break

        # 从映射表中查找PDF地址
        try:
            pdf_mapping = self._load_brand_mapping()

            # 精确匹配
            if normalized in pdf_mapping:
                pdf_url = pdf_mapping[normalized]
                self.index[normalized] = pdf_url
                self._save_index()
                return str(model_query).strip(), pdf_url, "已从映射表中找到PDF地址"

            # 大小写不敏感匹配
            for model_name, pdf_url in pdf_mapping.items():
                if self._normalize_model(model_name) == normalized:
                    self.index[normalized] = pdf_url
                    self._save_index()
                    return str(model_query).strip(), pdf_url, "已从映射表中找到PDF地址"
        except (OSError, json.JSONDecodeError):
            pass

        return str(model_query).strip(), None, "未找到该型号的规格书PDF，您可以在英飞特官网查看产品详情"

    def _resolve_inventronics_download_url(self, url):
        """英飞特：直接返回映射表中的PDF地址（已是完整 https 地址）。"""
        text = str(url or "").strip()
        if text.lower().endswith(".pdf"):
            return _allowed_manufacturer_url(text)
        return None

    def _resolve_ltech_download_url(self, url):
        """雷特：直接返回PDF地址（映射表中的地址已验证）。"""
        # 用 \s+ 清理而非 strip()：映射表历史数据可能在路径中间混入空格
        # （如 /en/ SN-150.pdf），strip() 去不掉中间空格，会导致 InvalidURL。
        text = re.sub(r"\s+", "", str(url or ""))
        if not text:
            return None
        if text.lower().endswith(".pdf"):
            return _allowed_manufacturer_url(text)
        return None

    def find_online(self, model_query):
        if self.brand == "mornsun":
            return self._find_online_mornsun(model_query)
        if self.brand == "ltech":
            return self._find_online_ltech(model_query)
        if self.brand == "inventronics":
            return self._find_online_inventronics(model_query)
        normalized_model = self._normalize_model(model_query)
        if not normalized_model:
            return None, None, "输入为空，无法搜索"

        product_page_url = f"https://www.meanwell.com/webapp/product/search.aspx?prod={normalized_model}"
        for model, url in self._iter_index_entries():
            if self._normalize_model(model) == normalized_model:
                cached_url = str(url or "").strip()
                if "meanwell.com" in cached_url.lower() and "webapp/product/search.aspx?prod=" not in cached_url.lower():
                    self.index[normalized_model] = product_page_url
                    self._save_index()
                    return normalized_model, product_page_url, "已在本地索引中命中，并已切换为 Mean Well 产品页入口地址"
                return model, url, "已在本地索引中命中"

        url, pattern_reason = self._find_online_with_patterns(normalized_model)

        if url:
            self.index[normalized_model] = url
            self._save_index()
            return normalized_model, url, pattern_reason or "已找到产品页"

        return normalized_model, None, pattern_reason or "未找到可用的官网产品页"

    def download_pdf(self, url, model, progress_callback=None):
        os.makedirs(self.datasheet_dir, exist_ok=True)
        local_path = os.path.join(self.datasheet_dir, self._pdf_filename(model))
        resolved_url = self._resolve_download_url(url)
        if not resolved_url:
            raise ValueError(f"无法从产品页面解析出有效的 PDF 下载地址: {url}")
        try:
            response = self._http_get_retry(
                resolved_url, retries=3, stream=True, timeout=30, allow_redirects=True)
            response.raise_for_status()

            content_type = str(response.headers.get("content-type", "")).lower()
            first_chunk = b""
            if "application/pdf" not in content_type:
                try:
                    first_chunk = next(response.iter_content(chunk_size=8192))
                except StopIteration:
                    first_chunk = b""
                if first_chunk and not first_chunk.startswith(b"%PDF"):
                    raise ValueError("下载内容不是 PDF 文件")

            total_size = int(response.headers.get("content-length", 0))
            downloaded = 0
            with open(local_path, "wb") as f:
                if first_chunk:
                    f.write(first_chunk)
                    downloaded += len(first_chunk)
                    if progress_callback and total_size > 0:
                        progress_callback(downloaded / total_size)
                for chunk in response.iter_content(chunk_size=8192):
                    if not chunk:
                        continue
                    f.write(chunk)
                    downloaded += len(chunk)
                    if progress_callback and total_size > 0:
                        progress_callback(downloaded / total_size)

            if progress_callback and total_size <= 0:
                progress_callback(1.0)
            return local_path
        except requests.RequestException as exc:
            if os.path.exists(local_path):
                os.remove(local_path)
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            detail = f"HTTP {status_code}" if status_code else exc.__class__.__name__
            # 雷特/英飞特品牌：提供更友好的错误提示
            if self.brand in ("ltech", "inventronics") and status_code == 404:
                raise ValueError(f"该型号没有单独的规格书PDF（可能只有整体产品目录）。您可以在官网查看产品详情：{url}") from exc
            raise ValueError(f"产品页面地址可访问，但下载规格书失败: {url} ({detail})") from exc
        except ValueError:
            if os.path.exists(local_path):
                os.remove(local_path)
            raise

    def download_all_catalog_pdfs(self, progress_callback=None):
        """
        Iterates through all models in the catalog and downloads missing PDFs.
        Returns a summary of the operation.
        """
        models = self.get_catalog_models()
        if not models:
            return {"total": 0, "skipped": 0, "downloaded": 0, "failed": 0, "errors": []}

        cached_keys = {
            self._normalize_model(item.get("model", ""))
            for item in self.list_cached_pdfs()
            if str(item.get("model", "")).strip()
        }
        to_download = []
        skipped = 0
        for model in models:
            if self._normalize_model(model) in cached_keys:
                skipped += 1
            else:
                to_download.append(model)

        total = len(models)
        downloaded = 0
        failed = 0
        errors = []

        # 节流：金升阳官网对高频/并发请求会限流甚至封 IP，所以批量下载时
        # 用更低并发 + 每个请求间随机间隔；MEAN WELL 保持原有节奏。
        throttle = self.brand == "mornsun"
        max_workers = 2 if throttle else 3

        def download_worker(model):
            try:
                if throttle:
                    time.sleep(random.uniform(0.8, 1.8))
                # 1. Find the online URL
                _, online_url, reason = self.find_online(model)
                if not online_url:
                    return model, False, f"未找到在线链接: {reason}"

                # 2. Download the PDF
                self.download_pdf(online_url, model)
                return model, True, None
            except Exception as e:
                return model, False, str(e)

        if progress_callback:
            progress_callback(skipped, total, f"已跳过 {skipped} 个已缓存的型号")

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_model = {executor.submit(download_worker, model): model for model in to_download}
            
            for future in as_completed(future_to_model):
                model, success, error = future.result()
                if success:
                    downloaded += 1
                else:
                    failed += 1
                    errors.append(f"{model}: {error}")
                
                if progress_callback:
                    current_processed = skipped + downloaded + failed
                    msg = f"正在下载... ({current_processed}/{total}) - 成功: {downloaded}, 失败: {failed}"
                    progress_callback(current_processed, total, msg)

        return {
            "total": total,
            "skipped": skipped,
            "downloaded": downloaded,
            "failed": failed,
            "errors": errors[:20] # Return first 20 errors
        }

    def open_pdf(self, model):
        path = self.get_local_path(model)
        if path:
            os.startfile(path)
            return True
        return False
