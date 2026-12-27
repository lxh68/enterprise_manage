# -*- coding: utf-8 -*-
"""
从孚盟导出的客户 Excel 同步到本地 data/clients.json，
为每条客户加上 bill_code 字段，后续 UI 选中客户后可通过 bill_code
实时调 ERP 拉最新资料 / 联系人列表。

用法:
  python tools/update_clients_from_xlsx.py             # dry-run，预览效果
  python tools/update_clients_from_xlsx.py --apply     # 实际写入（含 .bak 备份）
  python tools/update_clients_from_xlsx.py --xlsx custom.xlsx --apply

Excel 表头自动识别（中英文均可），需要至少包含「客户编号」+「客户名称」两列。
其余列（国家/省市/地址/联系人/电话/邮箱/whatsapp）如果存在会一并同步。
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

from openpyxl import load_workbook
from config import CLIENTS_FILE


# 表头别名 → 标准字段
HEADER_ALIASES = {
    "bill_code": [
        "客户编号", "客户编码", "客户code", "billcode", "bill_code",
        "客户号", "编号", "code",
    ],
    "company_name": [
        "客户名称", "客户名", "公司名称", "公司名", "company", "company_name",
        "custname", "name",
    ],
    "address_country": [
        "国家", "country", "countryid", "country_id",
    ],
    "address_province_city": [
        "省市", "省/市", "省份城市", "province", "province_city", "city",
    ],
    "address_detail": [
        "地址", "详细地址", "客户地址", "address", "addr", "custaddr",
    ],
    "region": [
        "区域", "地区", "region", "area", "所属区域", "客户区域",
    ],
    "customer_key_id": [
        "客户简码", "简码", "customerkeyid", "customer_key_id", "keyid", "shortcode",
    ],
    "attn": [
        "联系人", "联系人姓名", "主联系人", "contact", "contname", "attn",
    ],
    "tel": [
        "电话", "手机", "tel", "mobile", "phone",
    ],
    "email": [
        "邮箱", "电子邮箱", "email", "mail", "mailaddress",
    ],
    "whatsapp": [
        "whatsapp", "wp", "实际whatsapp", "realwp", "realwhatsapp",
    ],
}


def _normalize_header(text):
    """统一格式：去空格、小写、去常见标点"""
    if text is None:
        return ""
    s = str(text).strip().lower()
    for ch in (" ", "_", "-", "/", "(", ")", "（", "）", "："):
        s = s.replace(ch, "")
    return s


def detect_columns(header_row):
    """根据表头自动识别列索引，返回 {标准字段: 列index}"""
    col_map = {}
    normalized = [_normalize_header(h) for h in header_row]

    for std_field, aliases in HEADER_ALIASES.items():
        for alias in aliases:
            key = _normalize_header(alias)
            for idx, h in enumerate(normalized):
                if h == key:
                    col_map[std_field] = idx
                    break
            if std_field in col_map:
                break
    return col_map


def load_xlsx(xlsx_path):
    """读 Excel，返回 list[dict]，每项是一条客户记录"""
    wb = load_workbook(xlsx_path, read_only=True, data_only=True)
    all_clients = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        all_rows = list(ws.iter_rows(values_only=True))
        if len(all_rows) < 2:
            continue

        header = all_rows[0]
        col_map = detect_columns(header)

        # 必须有 bill_code 和 company_name
        if "bill_code" not in col_map or "company_name" not in col_map:
            print(f"[WARN] sheet '{sheet_name}' 表头未识别到「客户编号」或「客户名称」，跳过")
            print(f"       识别到的列: {list(col_map.keys())}")
            print(f"       原始表头: {header}")
            continue

        for row in all_rows[1:]:
            if not row:
                continue

            def _get(field):
                idx = col_map.get(field)
                if idx is None or idx >= len(row):
                    return ""
                v = row[idx]
                return ("" if v is None else str(v)).strip()

            bc = _get("bill_code")
            name = _get("company_name")
            if not bc or not name:
                continue

            all_clients.append({
                "bill_code": bc,
                "company_name": name,
                "region": _get("region"),
                "customer_key_id": _get("customer_key_id"),
                "address_country": _get("address_country"),
                "address_province_city": _get("address_province_city"),
                "address_detail": _get("address_detail"),
                "attn": _get("attn"),
                "tel": _get("tel"),
                "email": _get("email"),
                "whatsapp": _get("whatsapp"),
            })
    wb.close()
    return all_clients


def merge_clients(xlsx_rows, existing_clients):
    """
    合并策略：
      - bill_code 已存在的客户 → Excel 优先（更新所有非空字段）
      - 本地有但 Excel 没有 → 完全保留
      - Excel 有但本地无 → 新增
    通过 bill_code（优先）或 company_name 匹配
    """
    # 索引
    by_bill_code = {}
    by_name = {}
    for c in existing_clients:
        if not isinstance(c, dict):
            continue
        bc = (c.get("bill_code") or "").strip()
        nm = (c.get("company_name") or "").strip().upper()
        if bc:
            by_bill_code[bc] = c
        if nm:
            by_name[nm] = c

    output = []
    used_ids = set()
    stats = {
        "xlsx_total": len(xlsx_rows),
        "updated_by_bc": 0,
        "updated_by_name": 0,
        "new_clients": 0,
        "kept_existing": 0,
    }

    for row in xlsx_rows:
        bc = row["bill_code"]
        nm_key = row["company_name"].strip().upper()
        match = by_bill_code.get(bc) or by_name.get(nm_key)

        if match:
            # 更新非空字段
            merged = dict(match)
            for k, v in row.items():
                if v:
                    merged[k] = v
            output.append(merged)
            used_ids.add(id(match))
            if by_bill_code.get(bc):
                stats["updated_by_bc"] += 1
            else:
                stats["updated_by_name"] += 1
        else:
            output.append(row)
            stats["new_clients"] += 1

    # 保留 Excel 中没有的本地客户
    for c in existing_clients:
        if isinstance(c, dict) and id(c) not in used_ids:
            output.append(c)
            stats["kept_existing"] += 1

    return output, stats


def load_existing(json_path):
    if not os.path.exists(json_path):
        return []
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("clients", []) if isinstance(data, dict) else []
    except Exception:
        return []


def backup(json_path):
    if not os.path.exists(json_path):
        return None
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak = f"{json_path}.bak_{ts}"
    shutil.copy2(json_path, bak)
    return bak


def save_clients(json_path, clients):
    data = {"clients": clients}
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(description="从 Excel 同步 clients.json")
    parser.add_argument(
        "--xlsx",
        default=os.path.join(PROJECT_ROOT, "data", "billcode_clients.xlsx"),
        help="Excel 文件路径（默认 data/billcode_clients.xlsx）",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="实际写入（默认仅 dry-run 预览效果）",
    )
    args = parser.parse_args()

    if not os.path.exists(args.xlsx):
        print(f"[ERROR] Excel 文件不存在: {args.xlsx}")
        print(f"        请将客户 Excel 放在该路径，或用 --xlsx 指定其他路径")
        sys.exit(1)

    print(f"读取 Excel: {args.xlsx}")
    rows = load_xlsx(args.xlsx)
    print(f"  → Excel 有效客户数: {len(rows)}\n")

    existing = load_existing(CLIENTS_FILE)
    print(f"已有 clients.json 客户数: {len(existing)}\n")

    clients, stats = merge_clients(rows, existing)
    print("=== 合并统计 ===")
    for k, v in stats.items():
        print(f"  {k:>22}: {v}")
    print(f"  {'output_total':>22}: {len(clients)}")
    print()

    # 展示前 5 条样本
    print("=== 输出样本（前 5 条）===")
    for c in clients[:5]:
        print(
            f"  bill_code={c.get('bill_code', ''):<14} "
            f"name={c.get('company_name', '')[:30]:<32} "
            f"country={c.get('address_country', '')[:20]}"
        )

    if not args.apply:
        print("\n[dry-run] 没有实际写入。要应用请加 --apply")
        return

    # 备份 + 写入
    print("\n=== 写入 ===")
    bak = backup(CLIENTS_FILE)
    if bak:
        print(f"  备份: {CLIENTS_FILE} → {bak}")
    save_clients(CLIENTS_FILE, clients)
    print(f"  写入: {CLIENTS_FILE}")
    print("\n✓ 完成")


if __name__ == "__main__":
    main()
