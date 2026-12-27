# -*- coding: utf-8 -*-
"""
清理 products.json + products_backen.json 中数据不完整的产品。
规则：packing 或 bill_code 任一为空就删除（缺一不可）。

用法:
  python tools/clean_incomplete_products.py             # dry-run
  python tools/clean_incomplete_products.py --apply     # 实际写入（含 .bak 备份）
"""
import argparse
import json
import os
import shutil
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, PROJECT_ROOT)

from config import PRODUCTS_FILE, PRODUCTS_BACKEN_FILE


def load_products(path):
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("products", []) if isinstance(data, dict) else []
    except Exception:
        return []


def filter_complete(products):
    """保留 packing 和 bill_code 都非空的产品"""
    kept = []
    removed = []
    for p in products:
        if not isinstance(p, dict):
            continue
        packing = (p.get("packing") or "").strip() if isinstance(p.get("packing"), str) else ""
        if isinstance(p.get("packing"), dict):
            packing = (p["packing"].get("raw") or "").strip()
        bc = (p.get("bill_code") or "").strip()
        if packing and bc:
            kept.append(p)
        else:
            reason = []
            if not packing:
                reason.append("packing")
            if not bc:
                reason.append("bill_code")
            removed.append((p.get("name", ""), "+".join(reason) + " 空"))
    return kept, removed


def backup(path):
    if not os.path.exists(path):
        return None
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak = f"{path}.bak_{ts}"
    shutil.copy2(path, bak)
    return bak


def save_products(path, products):
    data = {"products": products}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="实际写入（默认 dry-run）")
    args = parser.parse_args()

    for path in (PRODUCTS_BACKEN_FILE, PRODUCTS_FILE):
        print("=" * 60)
        print(f"文件: {path}")
        products = load_products(path)
        kept, removed = filter_complete(products)
        print(f"  原始: {len(products)} 条")
        print(f"  保留 (packing + bill_code 都有): {len(kept)}")
        print(f"  删除: {len(removed)}")
        # 删除原因细分
        reasons = {"packing 空": 0, "bill_code 空": 0, "packing+bill_code 空": 0}
        for _, reason in removed:
            if reason == "packing 空":
                reasons["packing 空"] += 1
            elif reason == "bill_code 空":
                reasons["bill_code 空"] += 1
            else:
                reasons["packing+bill_code 空"] += 1
        for k, v in reasons.items():
            print(f"    - {k}: {v}")

        # 删除清单输出到报告
        report_path = os.path.join(
            SCRIPT_DIR,
            f"removed_products_{os.path.basename(path).replace('.json', '')}.txt"
        )
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(f"# 从 {os.path.basename(path)} 删除的不完整产品 (共 {len(removed)} 条)\n\n")
            for name, reason in removed:
                f.write(f"{name}\t{reason}\n")
        print(f"  删除清单写入: {report_path}")

        if not args.apply:
            print("  [dry-run] 未写入")
            continue

        bak = backup(path)
        print(f"  备份: {bak}")
        save_products(path, kept)
        print(f"  写入完成 (剩余 {len(kept)} 条)")


if __name__ == "__main__":
    main()
