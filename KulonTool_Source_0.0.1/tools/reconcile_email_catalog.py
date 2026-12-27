"""Offline review reports only. Does not produce or publish a merged product store."""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from modules.product_catalog.application import reconcile
from modules.product_catalog.domain import CONTRACT_VERSION
from modules.product_catalog.infrastructure import JsonCatalogSource


def write_csv(path, rows, fields):
    with path.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            values = {key: json.dumps(value, ensure_ascii=False) if isinstance(value, list)
                      else value for key, value in row.items()}
            # Neutralize spreadsheet formula interpretation in review CSVs.
            writer.writerow({k: "'" + v if isinstance(v, str) and v.lstrip().startswith(
                ("=", "+", "-", "@")) else v for k, v in values.items()})


def run(inputs, output, brand):
    output = output.resolve()
    for path, _date in inputs.values():
        source_path = path.resolve()
        if output == source_path.parent or output in source_path.parents or source_path.parent in output.parents:
            raise ValueError("output must be outside every source directory")
    source = JsonCatalogSource(inputs)
    report = reconcile(source, brand)
    # No output until all input/schema checks have completed. Never reuse an old report directory.
    output.mkdir(parents=True, exist_ok=False)
    for name, rows in report.associations.items():
        write_csv(output / f"{name}.csv", rows, ["brand", "model", "official_indexes",
                  "email_indexes", "official_raw_models", "email_raw_models", "email_quote_dates"])
    write_csv(output / "conflicts.csv", report.reviews,
              ["code", "source_id", "indexes", "brand", "model", "detail"])
    write_csv(output / "asset_references.csv", report.assets,
              ["brand", "model", "source_id", "index", "kind", "scope", "ref", "url", "local_reference"])
    lines = ["# 产品目录离线关联报告", "", f"契约：`{CONTRACT_VERSION}`；默认品牌：`{brand}`。",
             "", "仅首尾去空白及大写匹配；索引从0开始。身份匹配不等于字段合并或正式产品发布。",
             "不包含价格副本；报价、包装、营销字段仍由公司人工维护。库存文字不是实时库存。",
             "产品页图片/规格书按系列引用，reportUrls保留型号报告范围；邮件图保留原imageSource，未知范围不推断。未访问图片/PDF或T盘。",
             "", "## 统计", "", "| 项目 | 数量 |", "|---|---:|"]
    lines.extend(f"| {name} | {value} |" for name, value in report.counts.items())
    lines.extend(["", "## 输入来源与版本", "", "SHA256覆盖实际读取的原始字节；日期由调用者显式提供，不伪装为重新抓取时间。", ""])
    for doc in source.loaded.values():
        lines.extend([f"- {doc.source_id}：`{doc.path}`", f"  - 来源日期：{doc.source_date}；SHA256：`{doc.sha256}`"])
    lines.extend(["", "## 待审类别", "", "多页引用仅是归属复核项，不自动判定官网错误。缺失及重复不会静默覆盖。", ""])
    lines.extend(f"- {code}：{count}" for code, count in sorted(Counter(r["code"] for r in report.reviews).items()))
    lines.extend(["", "## 输出完整性", ""])
    for path in sorted(output.glob("*.csv")):
        lines.append(f"- {path.name}：`{hashlib.sha256(path.read_bytes()).hexdigest()}`")
    (output / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official-models", required=True, type=Path)
    parser.add_argument("--official-catalog", required=True, type=Path)
    parser.add_argument("--email-products", required=True, type=Path)
    parser.add_argument("--official-date", required=True)
    parser.add_argument("--email-date", required=True)
    parser.add_argument("--brand", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    inputs = {"official_models": (args.official_models, args.official_date),
              "official_catalog": (args.official_catalog, args.official_date),
              "email_products": (args.email_products, args.email_date)}
    report = run(inputs, args.output, args.brand)
    print(json.dumps(report.counts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
