# -*- coding: utf-8 -*-
"""
从孚盟导出的 Excel (含 商品编号|产品型号|单vol|单gw|箱vol|箱gw 六列)
更新本地 products.json + products_backen.json，包括：
  - bill_code（用于商品图片获取）
  - packing 字符串：单个重量Kg;每箱pcs/整箱毛重Kg/整箱体积<UNIT>
    其中 <UNIT> 为 CBM 或 CUFT（默认 CBM；箱体积异常大时识别为 CUFT 误填）

用法:
  python tools/update_products_from_xlsx.py             # dry-run，只看效果
  python tools/update_products_from_xlsx.py --apply     # 实际写入（含 .bak 备份）
  python tools/update_products_from_xlsx.py --xlsx custom.xlsx --apply
"""
import argparse
import json
import os
import shutil
import sys
import time

# 让本脚本能从仓库根目录被调用
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, PROJECT_ROOT)

from openpyxl import load_workbook
from config import PRODUCTS_FILE, PRODUCTS_BACKEN_FILE, CUFT_TO_CBM


def load_xlsx(xlsx_path):
    """读 Excel，返回 list[dict] 每项含 name/bill_code/unit_vol/unit_gw/ctn_vol/ctn_gw"""
    wb = load_workbook(xlsx_path, read_only=True, data_only=True)
    rows = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        all_rows = list(ws.iter_rows(values_only=True))
        if not all_rows:
            continue
        # 简单按位置识别（已知模板）
        # 列顺序: 商品编号 | 产品型号 | 单个体积 | 单个毛重 | 单箱体积(m3) | 单箱毛重
        for row in all_rows[1:]:
            if not row or len(row) < 6:
                continue
            bc, name = row[0], row[1]
            if not bc or not name:
                continue
            try:
                unit_vol = float(row[2] or 0)
                unit_gw = float(row[3] or 0)
                ctn_vol = float(row[4] or 0)
                ctn_gw = float(row[5] or 0)
            except (TypeError, ValueError):
                unit_vol = unit_gw = ctn_vol = ctn_gw = 0.0
            rows.append({
                "name": str(name).strip(),
                "bill_code": str(bc).strip(),
                "unit_vol": unit_vol,
                "unit_gw": unit_gw,
                "ctn_vol": ctn_vol,
                "ctn_gw": ctn_gw,
            })
    wb.close()
    return rows


def derive_packing(row):
    """
    根据 Excel 一行计算 packing 字符串。
    返回 (packing_str, pcs_per_carton, warning) 三元组：
      packing_str: 失败时为 ""
      warning:     无法计算或可疑时的说明

    单位策略（重要）：
      Excel 列名标的是 "单箱体积(m3)" = CBM (m³)，但实际数据混填了 CUFT。
      通过物理合理性判断每行实际单位：
        - 箱体积 > 0.5 m³（合理外箱通常 < 0.1 m³，500 升一箱不可能）→ 视为 CUFT
        - 单 pcs 体积 > 0.05 m³（一个产品 > 50 升不合理）→ 视为 CUFT
      默认按 CBM 直接存（不做 CUFT 换算，避免精度损失）。
    """
    unit_gw = row["unit_gw"]
    ctn_gw = row["ctn_gw"]
    unit_vol = row["unit_vol"]
    ctn_vol = row["ctn_vol"]

    # 1. 算 pcs/箱：毛重优先，缺失时回退体积
    pcs = 0
    pcs_source = ""
    if unit_gw > 0 and ctn_gw > 0:
        pcs = round(ctn_gw / unit_gw)
        pcs_source = "weight"
    elif unit_vol > 0 and ctn_vol > 0:
        pcs = round(ctn_vol / unit_vol)
        pcs_source = "volume"

    if pcs <= 0:
        return "", 0, "无法计算每箱 pcs（关键值为 0）"

    # 2. 单位智能判断
    inferred_unit = "CBM"   # 默认 CBM（与列名一致）
    unit_vol_per_pcs = (ctn_vol / pcs) if pcs > 0 and ctn_vol > 0 else 0.0
    if ctn_vol > 0.5:
        inferred_unit = "CUFT"  # 一个外箱 0.5 m³ = 17 CUFT，几乎一定是误填
    elif unit_vol_per_pcs > 0.05:
        inferred_unit = "CUFT"  # 一个产品 > 50 升基本不可能

    # 3. 体积值：按推断的单位直接存原值（不换算）
    vol_value = ctn_vol if ctn_vol > 0 else 0.0

    # 4. 一致性检查（重量 vs 体积推导 pcs）
    warning = ""
    if pcs_source == "weight" and unit_vol > 0 and ctn_vol > 0:
        pcs_v = round(ctn_vol / unit_vol)
        if pcs_v > 0 and abs(pcs - pcs_v) / max(pcs, pcs_v) > 0.2:
            warning = f"重量推导={pcs} 与 体积推导={pcs_v} 差距过大（>20%）"

    # 5. 格式化数字
    def _fmt(v, decimals=4):
        s = f"{v:.{decimals}f}".rstrip("0").rstrip(".")
        return s or "0"

    packing = f"{_fmt(unit_gw)}Kg;{pcs}pcs/{_fmt(ctn_gw)}Kg/{_fmt(vol_value)}{inferred_unit}"
    return packing, pcs, warning


def merge_products(xlsx_rows, existing_products):
    """
    合并策略：
      - Excel 有完整 packing 数据 → 用 Excel 计算的 packing 覆盖
      - Excel 数据不全（无法算 pcs）→ 保留本地原 packing；但 bill_code 仍然写入
      - 本地存在但 Excel 没有 → 完全保留（仅 bill_code 留空表示孚盟无对应）
      - Excel 有但本地无 → 新增
    """
    # 索引：upper(name) → 本地原始 product dict
    existing_by_key = {
        (p.get("name") or "").strip().upper(): p
        for p in existing_products
        if isinstance(p, dict) and (p.get("name") or "").strip()
    }

    output = {}  # upper(name) → final dict
    stats = {
        "xlsx_total": len(xlsx_rows),
        "packing_updated": 0,
        "packing_only_local": 0,
        "packing_warning": 0,
        "new_products": 0,
        "kept_existing": 0,
        "bill_code_set": 0,
    }
    warnings = []

    for row in xlsx_rows:
        key = row["name"].upper()
        packing_str, pcs, warn = derive_packing(row)

        # 决定 packing 最终值
        if packing_str:
            final_packing = packing_str
            stats["packing_updated"] += 1
            if warn:
                stats["packing_warning"] += 1
                warnings.append({"name": row["name"], "warning": warn, "packing": packing_str})
        else:
            # 保留本地原 packing
            existing = existing_by_key.get(key)
            final_packing = (existing.get("packing") if existing else "") or ""
            if isinstance(final_packing, dict):
                final_packing = final_packing.get("raw") or ""
            if final_packing:
                stats["packing_only_local"] += 1

        # 决定 name 大小写（优先沿用本地的大小写）
        existing = existing_by_key.get(key)
        if existing:
            display_name = (existing.get("name") or row["name"]).strip()
            stats["kept_existing"] += 1
        else:
            display_name = row["name"].strip()
            stats["new_products"] += 1

        output[key] = {
            "name": display_name,
            "packing": final_packing,
            "bill_code": row["bill_code"],
        }
        if row["bill_code"]:
            stats["bill_code_set"] += 1

    # 加回 Excel 中没有的本地产品（保留完整字段）
    for key, p in existing_by_key.items():
        if key in output:
            continue
        packing = p.get("packing") or ""
        if isinstance(packing, dict):
            packing = packing.get("raw") or ""
        output[key] = {
            "name": p.get("name", ""),
            "packing": packing,
            "bill_code": (p.get("bill_code") or p.get("billCode") or "").strip(),
        }

    products_sorted = sorted(output.values(), key=lambda x: x.get("name", "").lower())
    return products_sorted, stats, warnings


def load_existing(json_path):
    if not os.path.exists(json_path):
        return []
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("products", []) if isinstance(data, dict) else []
    except Exception:
        return []


def backup(json_path):
    if not os.path.exists(json_path):
        return None
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak = f"{json_path}.bak_{ts}"
    shutil.copy2(json_path, bak)
    return bak


def save_products(json_path, products):
    data = {"products": products}
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(description="从 Excel 同步 products.json")
    parser.add_argument(
        "--xlsx", default=os.path.join(PROJECT_ROOT, "data", "billcode_products_v2.xlsx"),
        help="Excel 文件路径"
    )
    parser.add_argument(
        "--apply", action="store_true",
        help="实际写入（默认仅 dry-run 报告效果）"
    )
    args = parser.parse_args()

    if not os.path.exists(args.xlsx):
        print(f"[ERROR] Excel 文件不存在: {args.xlsx}")
        sys.exit(1)

    print(f"读取 Excel: {args.xlsx}")
    rows = load_xlsx(args.xlsx)
    print(f"  → Excel 有效行数: {len(rows)}\n")

    # 用 products_backen.json 作为合并基线（它才是运行时数据源）
    existing = load_existing(PRODUCTS_BACKEN_FILE)
    print(f"已有 products_backen.json 记录数: {len(existing)}\n")

    products, stats, warnings = merge_products(rows, existing)
    print("=== 合并统计 ===")
    for k, v in stats.items():
        print(f"  {k:>22}: {v}")
    print(f"  {'output_total':>22}: {len(products)}")
    print()

    if warnings:
        print(f"=== 警告（重量/体积推导 pcs 差距大）共 {len(warnings)} 条，前 5 条 ===")
        for w in warnings[:5]:
            print(f"  - {w['name']}: {w['warning']}, packing={w['packing']!r}")
        # 完整警告写到报告文件
        report_path = os.path.join(SCRIPT_DIR, "packing_warnings.txt")
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(f"# Packing 数据警告报告\n")
            f.write(f"# 共 {len(warnings)} 条产品的「重量推导 pcs」与「体积推导 pcs」差距 > 20%\n")
            f.write(f"# 表示源 Excel 数据中 单vol/单gw/箱vol/箱gw 至少有一个可能输错\n\n")
            for w in warnings:
                f.write(f"{w['name']}\n")
                f.write(f"  {w['warning']}\n")
                f.write(f"  生成的 packing: {w['packing']}\n\n")
        print(f"  → 完整警告报告已写入: {report_path}")
        print()

    # 展示几个典型样本
    print("=== 输出样本（前 5 条 & 几个 NSP 型号）===")
    show_keys = {p["name"] for p in products[:5]}
    for target in ("NSP-320-60", "NSP-320-24", "NES-150-24", "XDR-75-24"):
        for p in products:
            if p["name"].upper() == target.upper():
                show_keys.add(p["name"])
                break
    for p in products:
        if p["name"] in show_keys:
            print(f"  {p['name']:<25} packing={p['packing']!r:<48} bill_code={p['bill_code']!r}")

    if not args.apply:
        print("\n[dry-run] 没有实际写入。要应用请加 --apply")
        return

    # 备份 + 写入
    print("\n=== 写入 ===")
    for path in (PRODUCTS_BACKEN_FILE, PRODUCTS_FILE):
        bak = backup(path)
        if bak:
            print(f"  备份: {path} → {bak}")
        save_products(path, products)
        print(f"  写入: {path}")
    print("\n✓ 完成")


if __name__ == "__main__":
    main()
