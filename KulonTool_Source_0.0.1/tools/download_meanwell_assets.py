"""Download current MEAN WELL product documents into a resumable folder tree."""

from __future__ import annotations

import argparse
import base64
import csv
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup


SOURCE_URL = "https://www.meanwell.com/productSeries.aspx?i=16&c=6"
DEFAULT_ROOT = "D:\\MEANWELL\u4ea7\u54c1\u8d44\u6599"
HEADERS = {"User-Agent": "KulonTool-MeanWell-Asset-Downloader/1.0"}
CATEGORIES = {
    "spec": "\u89c4\u683c\u4e66",
    "report": "\u6d4b\u8bd5\u62a5\u544a",
    "certificate": "\u5b89\u89c4\u8ba4\u8bc1",
    "3d": "3D\u538b\u7f29\u5305",
}

_manifest_lock = threading.Lock()


def safe_component(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*]', "_", str(value or "").strip())
    value = value.rstrip(" .")
    return value or "_"


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def get_response(session: requests.Session, url: str, *, stream=False, timeout=(15, 90)):
    last_error = None
    for attempt in range(3):
        try:
            response = session.get(
                url,
                timeout=timeout,
                allow_redirects=True,
                stream=stream,
            )
            if response.status_code == 200:
                return response
            last_error = RuntimeError(f"HTTP {response.status_code}")
            response.close()
        except requests.RequestException as exc:
            last_error = exc
        if attempt < 2:
            time.sleep(1.0 * (attempt + 1))
    raise last_error or RuntimeError("request failed")


def extract_models(session: requests.Session) -> list[str]:
    response = get_response(session, SOURCE_URL, timeout=(15, 120))
    try:
        soup = BeautifulSoup(response.text, "html.parser")
    finally:
        response.close()

    models = []
    seen = set()
    for anchor in soup.select("a[href]"):
        href = unescape(anchor.get("href", ""))
        full_url = urljoin(SOURCE_URL, href)
        parsed = urlsplit(full_url)
        if not parsed.path.lower().endswith("/webapp/product/search.aspx"):
            continue
        model = parse_qs(parsed.query).get("prod", [""])[0].strip()
        if not model or model.upper() in seen:
            continue
        seen.add(model.upper())
        models.append(model)
    return sorted(models, key=lambda item: (item.upper(), item))


def decode_pdf_filename(href: str) -> str | None:
    match = re.search(r"(?:^|&)pdf=([^&]+)", urlsplit(href).query, re.I)
    if not match:
        return None
    encoded = unquote(match.group(1))
    try:
        encoded += "=" * (-len(encoded) % 4)
        value = base64.b64decode(encoded).decode("utf-8", errors="strict").strip()
    except Exception:
        return None
    return value if value.lower().endswith(".pdf") else None


def product_pdf_url(model: str, filename: str) -> str:
    return "https://www.meanwell.com/upload/pdf/{}/{}".format(
        quote(model, safe="-._(),"),
        quote(filename, safe="-._(),"),
    )


def filename_from_url(url: str, default_name: str) -> str:
    name = unquote(os.path.basename(urlsplit(url).path)).strip()
    return safe_component(name or default_name)


def parse_detail(session: requests.Session, model: str):
    page_url = (
        "https://www.meanwell.com/webapp/product/search.aspx?prod="
        + quote(model, safe="-._(),")
    )
    response = get_response(session, page_url, timeout=(15, 60))
    try:
        final_url = response.url
        soup = BeautifulSoup(response.text, "html.parser")
    finally:
        response.close()

    if urlsplit(final_url).path.lower().endswith("/productsearch.aspx"):
        return None, "official page redirected to productSearch.aspx"

    assets = []
    seen = set()

    spec_url = None
    for iframe in soup.find_all("iframe"):
        src = unescape(iframe.get("src", ""))
        if "/upload/pdf/" in src.lower() and ".pdf" in src.lower() and "pdfjs" not in src.lower():
            spec_url = urljoin(final_url, src)
            break
    if spec_url:
        assets.append(
            {
                "category": "spec",
                "label": "SPEC",
                "url": spec_url,
                "fallback": None,
                "filename": filename_from_url(spec_url, model + "-SPEC.pdf"),
                "kind": "pdf",
            }
        )
    else:
        for suffix in ("SPEC.PDF", "spec.pdf", "SPEC.pdf"):
            assets.append(
                {
                    "category": "spec",
                    "label": "SPEC",
                    "url": product_pdf_url(model, model + "-" + suffix),
                    "fallback": None,
                    "filename": model + "-" + suffix,
                    "kind": "pdf",
                }
            )
            break

    for section_id, category in (("pdf1", "report"), ("pdf2", "certificate")):
        section = soup.select_one("#" + section_id)
        if not section:
            continue
        for anchor in section.select("a[href]"):
            label = re.sub(r"\s+", " ", unescape(anchor.get_text(" ", strip=True))).strip()
            href = urljoin(final_url, unescape(anchor.get("href", "")))
            decoded = decode_pdf_filename(href)
            if decoded:
                direct_url = product_pdf_url(model, decoded)
                filename = safe_component(decoded)
            elif ".pdf" in href.lower():
                direct_url = href
                filename = filename_from_url(href, (label or model) + ".pdf")
            else:
                continue
            key = (category, filename.lower())
            if key in seen:
                continue
            seen.add(key)
            assets.append(
                {
                    "category": category,
                    "label": label or filename,
                    "url": direct_url,
                    "fallback": href,
                    "filename": filename,
                    "kind": "pdf",
                }
            )

    section = soup.select_one("#pdf4")
    if section:
        for anchor in section.select("a[href]"):
            href = urljoin(final_url, unescape(anchor.get("href", "")))
            if ".zip" not in href.lower():
                continue
            label = re.sub(r"\s+", " ", unescape(anchor.get_text(" ", strip=True))).strip()
            filename = filename_from_url(href, (label or model) + ".zip")
            key = ("3d", filename.lower())
            if key in seen:
                continue
            seen.add(key)
            assets.append(
                {
                    "category": "3d",
                    "label": label or filename,
                    "url": href,
                    "fallback": None,
                    "filename": filename,
                    "kind": "zip",
                }
            )

    return assets, None


def resolve_fallback(session: requests.Session, fallback: str) -> str | None:
    response = get_response(session, fallback, timeout=(15, 60))
    try:
        soup = BeautifulSoup(response.text, "html.parser")
        for iframe in soup.find_all("iframe"):
            src = unescape(iframe.get("src", ""))
            if "/upload/pdf/" in src.lower() and ".pdf" in src.lower() and "pdfjs" not in src.lower():
                return urljoin(response.url, src)
    finally:
        response.close()
    return None


def download_stream(session: requests.Session, url: str, target: Path, kind: str):
    response = get_response(session, url, stream=True, timeout=(15, 180))
    part = target.with_name(target.name + ".part")
    try:
        first = b""
        for chunk in response.iter_content(chunk_size=1024 * 64):
            if chunk:
                first = chunk
                break
        content_type = str(response.headers.get("content-type", "")).lower()
        if kind == "pdf" and not (first.startswith(b"%PDF") or "pdf" in content_type):
            raise ValueError("response is not a PDF")
        if kind == "zip" and not first.startswith(b"PK"):
            raise ValueError("response is not a ZIP")
        with part.open("wb") as handle:
            if first:
                handle.write(first)
            for chunk in response.iter_content(chunk_size=1024 * 64):
                if chunk:
                    handle.write(chunk)
        if not part.exists() or part.stat().st_size == 0:
            raise ValueError("empty file")
        os.replace(str(part), str(target))
    finally:
        response.close()
        if part.exists():
            try:
                part.unlink()
            except OSError:
                pass


def download_asset(session: requests.Session, asset: dict, target: Path):
    last_error = None
    try:
        download_stream(session, asset["url"], target, asset["kind"])
        return {"status": "downloaded", "url": asset["url"], "path": str(target)}
    except Exception as exc:
        last_error = str(exc)

    if asset.get("fallback"):
        try:
            fallback_url = resolve_fallback(session, asset["fallback"])
            if fallback_url and fallback_url != asset["url"]:
                download_stream(session, fallback_url, target, asset["kind"])
                return {"status": "downloaded", "url": fallback_url, "path": str(target)}
        except Exception as exc:
            last_error = str(exc)
    return {"status": "failed", "url": asset.get("url"), "error": last_error or "download failed"}


def process_model(model: str, root: Path) -> dict:
    session = make_session()
    folder = root / safe_component(model)
    for category_dir in CATEGORIES.values():
        (folder / category_dir).mkdir(parents=True, exist_ok=True)
    result = {"model": model, "folder": str(folder), "assets": [], "errors": []}
    try:
        assets, page_error = parse_detail(session, model)
        if page_error:
            result["status"] = "no_detail"
            result["errors"].append(page_error)
            return result
        for asset in assets:
            target = folder / CATEGORIES[asset["category"]] / asset["filename"]
            if target.exists() and target.stat().st_size > 0:
                item = {
                    "status": "skipped",
                    "url": asset["url"],
                    "path": str(target),
                }
            else:
                item = download_asset(session, asset, target)
            item.update(
                {
                    "category": asset["category"],
                    "label": asset["label"],
                    "filename": asset["filename"],
                }
            )
            result["assets"].append(item)
            if item["status"] == "failed":
                result["errors"].append(
                    f"{asset['category']}: {asset['filename']}: {item.get('error', 'unknown')}"
                )
        result["status"] = "complete" if not result["errors"] else "partial"
        return result
    except Exception as exc:
        result["status"] = "error"
        result["errors"].append(type(exc).__name__ + ": " + str(exc))
        return result
    finally:
        session.close()


def save_manifest(path: Path, manifest: dict):
    temp_path = path.with_suffix(".tmp")
    temp_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(str(temp_path), str(path))


def write_csv(path: Path, models: list[str], manifest: dict):
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "model",
                "status",
                "folder",
                "spec_count",
                "report_count",
                "certificate_count",
                "3d_count",
                "errors",
            ]
        )
        for model in models:
            result = manifest.get("models", {}).get(model, {})
            counts = {key: 0 for key in CATEGORIES}
            for asset in result.get("assets", []):
                if asset.get("status") in ("downloaded", "skipped"):
                    counts[asset.get("category")] = counts.get(asset.get("category"), 0) + 1
            writer.writerow(
                [
                    model,
                    result.get("status", "not_processed"),
                    result.get("folder", ""),
                    counts["spec"],
                    counts["report"],
                    counts["certificate"],
                    counts["3d"],
                    " | ".join(result.get("errors", [])),
                ]
            )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=DEFAULT_ROOT)
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()

    root = Path(args.root)
    root.mkdir(parents=True, exist_ok=True)
    manifest_path = root / "download_manifest.json"
    csv_path = root / "\u578b\u53f7\u8d44\u6599\u6e05\u5355.csv"
    manifest = {
        "source": SOURCE_URL,
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "models": {},
    }
    if manifest_path.exists():
        try:
            old = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(old, dict) and isinstance(old.get("models"), dict):
                manifest.update(old)
        except (OSError, json.JSONDecodeError):
            pass

    session = make_session()
    try:
        models = extract_models(session)
    finally:
        session.close()
    print(f"models={len(models)}", flush=True)

    futures = {}
    resumed = 0
    with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 6))) as executor:
        for model in models:
            previous = manifest.get("models", {}).get(model)
            if isinstance(previous, dict) and previous.get("status") == "complete":
                resumed += 1
                continue
            futures[executor.submit(process_model, model, root)] = model

        summary = {
            "complete": 0,
            "partial": 0,
            "no_detail": 0,
            "error": 0,
            "downloaded": 0,
            "skipped": 0,
            "failed_assets": 0,
            "resumed": resumed,
        }
        done = resumed
        for future in as_completed(futures):
            model = futures[future]
            result = future.result()
            with _manifest_lock:
                manifest.setdefault("models", {})[model] = result
                save_manifest(manifest_path, manifest)
            done += 1
            status = result.get("status", "error")
            summary[status] = summary.get(status, 0) + 1
            for asset in result.get("assets", []):
                if asset.get("status") == "downloaded":
                    summary["downloaded"] += 1
                elif asset.get("status") == "skipped":
                    summary["skipped"] += 1
                elif asset.get("status") == "failed":
                    summary["failed_assets"] += 1
            if done % 10 == 0 or done == len(models):
                print(
                    f"progress={done}/{len(models)} model={model} status={status} "
                    f"downloaded={summary['downloaded']} failed_assets={summary['failed_assets']}",
                    flush=True,
                )

    write_csv(csv_path, models, manifest)
    print("DONE", flush=True)
    print(f"root={root}", flush=True)
    print(f"manifest={manifest_path}", flush=True)
    print(f"csv={csv_path}", flush=True)
    print(json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
