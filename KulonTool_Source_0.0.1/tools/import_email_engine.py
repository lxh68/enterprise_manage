"""Import only the approved rendering kernel; never import a server or configuration."""

import argparse
import hashlib
import json
import re
from pathlib import Path

FILES = (
    "compiler.js", "schema.js", "templates.js", "salespeople.js", "email-compat.js",
    "compatible-signature.js", "email-export.js", "medical-template.js",
    "adaptor-template.js", "charger-template.js", "din-rail-template.js", "display-template.js",
    "enclosed-template.js", "grow-light-template.js", "indoor-led-template.js",
    "inverter-template.js", "knx-template.js", "outdoor-led-template.js", "pcb-template.js",
    "rainproof-template.js", "security-power-template.js", "signage-template.js",
)
ADAPTED_FILES = frozenset({'schema.js', 'compiler.js', 'medical-template.js'})
# Local showcase customization, applied after the original upstream import.
CUSTOMIZED_FILES = frozenset({'templates.js', 'indoor-led-template.js', 'inverter-template.js', 'pcb-template.js', 'grow-light-template.js', 'rainproof-template.js', 'security-power-template.js', 'display-template.js', 'signage-template.js', 'outdoor-led-template.js'})


def adapt_schema(raw):
    code = raw.decode("utf-8-sig")
    old_original = 'const origPrice = Number.isFinite(Number(prod.originalPrice)) ? Number(prod.originalPrice) : (Number.isFinite(Number(prod.price)) ? Number(prod.price) : null);'
    old_current = 'const customPrice = prod.price !== undefined ? (Number.isFinite(Number(prod.price)) && Number(prod.price) > 0 ? Number(prod.price) : null) : origPrice;'
    if old_original not in code or old_current not in code:
        raise ValueError("upstream price normalizer changed; review adaptation")
    helper = '''function knownPrice(value) {
  if (value === null || value === undefined || typeof value === 'boolean' || String(value).trim() === '') return null;
  const number = Number(value);
  return Number.isFinite(number) && number > 0 ? number : null;
}

'''
    code = code.replace('export function normalizeEmailData', helper + 'export function normalizeEmailData', 1)
    code = code.replace(old_original, 'const origPrice = prod.originalPrice === undefined ? knownPrice(prod.price) : knownPrice(prod.originalPrice);', 1)
    code = code.replace(old_current, 'const customPrice = prod.price === undefined ? origPrice : knownPrice(prod.price);', 1)
    anchor = "      model: clean(prod.model),"
    if code.count(anchor) != 1:
        raise ValueError('upstream product normalizer changed; review description adaptation')
    code = code.replace(anchor, anchor + "\n      ...(prod.descriptionOverride !== undefined ? { descriptionOverride: clean(prod.descriptionOverride) } : {}),", 1)
    return ("\n".join(line.rstrip() for line in code.splitlines()) + "\n").encode("utf-8")


def adapt_product_copy(raw, name):
    code = raw.decode('utf-8-sig')
    replacements = {
        'medical-template.js': [('const category = configuredSeries ?',
            'const category = p.descriptionOverride !== undefined ? p.descriptionOverride : configuredSeries ?')],
        'compiler.js': [('export function productFitCopy(product) {',
            "export function productFitCopy(product) {\n  if (product.descriptionOverride !== undefined) return clean(product.descriptionOverride);"),
            ('- ${p.model} (${p.category})', '- ${p.model} (${p.descriptionOverride !== undefined ? p.descriptionOverride : p.category})')],
    }
    for before, after in replacements[name]:
        if code.count(before) != 1:
            raise ValueError(f'upstream {name} changed; review description adaptation')
        code = code.replace(before, after, 1)
    return ('\n'.join(line.rstrip() for line in code.splitlines()) + '\n').encode('utf-8')


def import_engine(source: Path, destination: Path):
    source, destination = source.resolve(), destination.resolve()
    if source == destination or source in destination.parents or destination in source.parents:
        raise ValueError("source and destination must be separate")
    contents = {name: (source / "core" / name).read_bytes() for name in FILES}
    copies = {**contents, "schema.js": adapt_schema(contents["schema.js"])}
    for name in ('compiler.js', 'medical-template.js'):
        copies[name] = adapt_product_copy(contents[name], name)
    for name, raw in contents.items():
        imports = re.findall(r"from\s+['\"]([^'\"]+)['\"]", raw.decode("utf-8-sig"))
        for dependency in imports:
            if dependency == "node:crypto" and name == "email-export.js":
                continue
            if not dependency.startswith("./") or dependency[2:] not in FILES:
                raise ValueError(f"unapproved kernel dependency in {name}: {dependency}")
    template_ids = re.findall(r"\bid:\s*'([^']+)'", contents["templates.js"].decode("utf-8-sig"))
    signature_keys = re.findall(r'"key":\s*"([^\"]+)"', contents["salespeople.js"].decode("utf-8-sig"))
    people, _ = json.JSONDecoder().raw_decode(contents['salespeople.js'].decode('utf-8-sig').split(
        'export const salespeople = ', 1)[1].lstrip())
    signature_emails = {person['key']: person['email'] for person in people}
    if len(template_ids) != 16 or len(set(template_ids)) != 16 or not signature_keys:
        raise ValueError("template/signature inventory differs; review import explicitly")
    destination.mkdir(parents=True, exist_ok=False)
    core = destination / "core"
    core.mkdir()
    for name, raw in copies.items():
        (core / name).write_bytes(raw)
    (destination / "registry.py").write_text(
        '# Generated inventory of the approved JS snapshot, not employee authorization.\n'
        f'TEMPLATE_IDS = frozenset({tuple(template_ids)!r})\n'
        f'SIGNATURE_KEYS = frozenset({tuple(signature_keys)!r})\n'
        f'SIGNATURE_EMAILS = {signature_emails!r}\n', encoding="utf-8")
    lines = ["# 邮件渲染内核来源快照", "", f"来源：`{source}`；导入日期：2026-10-28。",
             "仅复制下列22个文件；未复制server、AI、产品数据、配置、日志、运行时或控制令牌。",
             "schema.js保留空价/未知原价为null，并传递显式产品描述；compiler.js和medical-template.js支持当前邮件的描述覆盖（包含清空）。其余文件字节不改。",
             "三处适配由导入工具重复生成，锚点变化则拒绝导入；展示及业务适配器放在上层。",
             "签名清单仅用于识别旧渲染器key，不代表已完成账号映射或给员工授权。",
             "", "| 文件 | 来源 SHA256 | 副本 SHA256 |", "|---|---|---|"]
    lines.extend(f"| core/{name} | {hashlib.sha256(raw).hexdigest()} | {hashlib.sha256(copies[name]).hexdigest()} |" for name, raw in contents.items())
    (destination / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--destination", required=True, type=Path)
    args = parser.parse_args()
    import_engine(args.source, args.destination)
