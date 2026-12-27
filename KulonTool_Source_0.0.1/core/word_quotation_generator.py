# -*- coding: utf-8 -*-
"""
Word 报价单生成器
=================
基于 python-docx，按 (template_path, output_path, data) 填充模板。
支持两种 Word 模板：
  - 详细版：templates/Quote from Kulon.docx          (含公司介绍 / 资质 / 物流 / 服务展示)
      商品行 2 行/型号（KGS 行 + CBM 行），客户信息在表格外的段落中。
  - 简洁版：templates/Quote from Kulon(Simple).docx   (所有内容在一张大表中)
      商品行 1 行/型号，客户信息在表格 Row 0-5。

商品行采用动态克隆，不会出现 Excel 模板那种"行数不够"或"下方内容被覆盖"的问题。
"""
import copy
import os
from datetime import date, datetime
from typing import Optional, Dict, List
from utils.calculations import money_amount, line_amount, money_total, fee_display_and_amount
from utils.word_tables import set_printable_grid_borders

from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.oxml.ns import qn
from docx.enum.text import WD_ALIGN_PARAGRAPH

try:
    from utils.text_utils import strip_background_check
except Exception:  # pragma: no cover - 兜底，避免导入失败影响生成
    def strip_background_check(name):
        return name


# 顶部客户信息块统一字体（与 Purchaser/Address/Attn 等行一致）
_HEADER_FONT = "微软雅黑"

# 通用「联系人」邮箱/部门名（非真人），命中则称呼用 "Dear <公司> Team"
_GENERIC_ATTN = {
    "info", "sales", "sale", "purchasing", "purchase", "procurement",
    "admin", "office", "support", "service", "contact", "marketing",
    "export", "import", "accounts", "account", "finance", "enquiry",
    "inquiry", "general", "team", "hello", "mail", "order", "orders",
}

_TITLE_PREFIXES = ("Mr.", "Ms.", "Mrs.", "Dr.", "Mr ", "Ms ", "Mrs ", "Dr ")

DEFAULT_QUOTATION_INTRO = (
    "Warmest wishes to you! It's truly our pleasure to support you on behalf of KULON "
    "\u2014 KULON is a Mean Well authorized professional service partner for over 20 "
    "years. We're delighted to provide you with a full range of high-quality power "
    "supply solutions, backed by expert technical support tailored to your needs. "
    "Below, you'll find the most competitive pricing we've secured for you, along with "
    "Mean Well-certified lead times - all carefully aligned with your requirements. "
    "Should you have any questions or need further assistance, we're always here to "
    "help. Thank you so much for your trust and confirmation!"
)

_ENGLISH_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


def normalize_quotation_date(value) -> str:
    """Return quotation dates as dd-MMM-yy with a locale-independent month."""
    parsed = None
    if isinstance(value, datetime):
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    else:
        text = str(value or "").strip()
        if not text:
            return ""
        for fmt in (
            "%Y-%m-%d", "%Y/%m/%d", "%d-%b-%y", "%d-%b-%Y",
            "%d-%B-%y", "%d-%B-%Y", "%d/%m/%Y", "%d-%m-%Y",
        ):
            try:
                parsed = datetime.strptime(text, fmt).date()
                break
            except ValueError:
                continue
        if parsed is None:
            try:
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00")).date()
            except ValueError:
                return text
    return f"{parsed.day:02d}-{_ENGLISH_MONTHS[parsed.month - 1]}-{parsed.year % 100:02d}"


def _set_run_font_name(run, name):
    """强制设置 run 的字体（ascii/hAnsi/eastAsia/cs 全部），避免继承到模板默认字体。"""
    try:
        run.font.name = name
        rPr = run._element.get_or_add_rPr()
        rFonts = rPr.find(qn("w:rFonts"))
        if rFonts is None:
            rFonts = rPr.makeelement(qn("w:rFonts"), {})
            rPr.append(rFonts)
        for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
            rFonts.set(qn(attr), name)
    except Exception:
        pass


def _build_greeting(attn, company):
    """生成称呼行：
      - 有真实联系人  -> "Dear Mr. XXX"（已带 Mr./Ms. 前缀则原样）
      - 无联系人/通用邮箱名 -> "Dear <公司> Team"
      - 都没有 -> "Dear Sir/Madam"
    """
    attn = (attn or "").strip()
    company = strip_background_check((company or "").strip())
    key = attn.lower().strip(" .")
    if attn and key not in _GENERIC_ATTN:
        if attn.startswith(_TITLE_PREFIXES):
            return f"Dear {attn}"
        return f"Dear Mr. {attn}"
    if company:
        return f"Dear {company} Team"
    return "Dear Sir/Madam"


# ============================================================
# 详细版模板常量
# ============================================================
# 商品表的物理特征（可识别该表）：9 行 × 11 列
_QUOTE_TABLE_ROWS = 9
_QUOTE_TABLE_COLS = 11
# 原模板示例商品行的索引（R1=KGS 行, R2=CBM 行, R3-R4=第二个商品占的两行）
_TEMPLATE_KGS_ROW_IDX = 1
_TEMPLATE_CBM_ROW_IDX = 2
_TEMPLATE_SAMPLE_ROW_INDICES = (1, 2, 3, 4)

# ============================================================
# 简洁版模板常量（新版：22行 x 18列）
# 列布局：0=No 1=No 2=Photo 3=Photo 4=Model 5=Model 6=Brand 7=Qty 8=Qty 9=pcs 10=pcs
#         11=UnitPrice 12=Amount(USD) 13=G.W.(KGS) 14=Volume(CBM) 15=Volume 16=LeadTime 17=LeadTime
# 行布局：R0=公司名 R1=QuoteNo R2=Purchaser/Date R3=WhatsApp/Attn R4=Email/WhatsApp
#         R5=Product Quotation 标题 R6=Dear Mr.+开场白
#         R7=表头 R8-R11=商品(4条) R12=Total Payment for Goods
#         R13=List of Shipping Methods  R14=Terms of Trade+Shipping Costs
#         R15=Total Amount  R16-R17=KULON Services & Pricing
#         R18=Served by  R19=Whatsapp ID/E-mail  R20-R21=Kulon Address
# ============================================================
_SIMPLE_TABLE_ROWS = 22
_SIMPLE_TABLE_COLS = 18
_SIMPLE_HEADER_ROW = 7          # 表头行索引
_SIMPLE_PRODUCT_START = 8       # 第一条示例商品行
_SIMPLE_PRODUCT_END = 11        # 最后一条示例商品行（含）
_SIMPLE_TOTAL_ROW = 12          # Total 行索引
# 商品行列索引
_SCOL_NO = 0
_SCOL_PHOTO = 2
_SCOL_MODEL = 4
_SCOL_BRAND = 6
_SCOL_QTY = 7
_SCOL_UNIT = 9
_SCOL_PRICE = 11
_SCOL_AMOUNT = 12
_SCOL_GW = 13


def _find_simple_header_row_idx(table) -> int:
    """动态定位简洁版商品表的表头行索引（含 Model + Unit Price/Photo 的那一行）。

    模板版本不同会上下错位：旧版表头在 R7，新版把称呼/开场白拆成两行后表头下移到 R8。
    因此按文字识别，识别失败回退到常量 _SIMPLE_HEADER_ROW。
    """
    for i, row in enumerate(table.rows):
        joined = " ".join(c.text.strip() for c in row.cells if c.text.strip()).lower()
        if "model" in joined and ("unit price" in joined or "photo" in joined):
            return i
    return _SIMPLE_HEADER_ROW


def _get_simple_col_map(table):
    """返回简洁版商品表各数据列的网格索引。

    不同版本模板的列数/合并方式不一致（曾出现 15/17/18/19 列），靠固定列号
    会错位（整体偏移一列）。这里改为按表头文字定位每一列，取该表头合并区的
    首个网格索引（写入合并单元格任一格即可）。识别失败时回退到按列数推断的旧逻辑。
    """
    num_cols = len(table.columns)
    # 回退默认值（旧逻辑）
    if num_cols >= 19:
        fallback = {"no": _SCOL_NO, "photo": _SCOL_PHOTO, "model": _SCOL_MODEL,
                    "qty": _SCOL_QTY, "price": _SCOL_PRICE, "amount": _SCOL_AMOUNT,
                    "gw": _SCOL_GW, "vol": 15, "lead": 17}
    elif num_cols >= 17:
        fallback = {"no": _SCOL_NO, "photo": _SCOL_PHOTO, "model": _SCOL_MODEL,
                    "qty": _SCOL_QTY, "price": _SCOL_PRICE, "amount": _SCOL_AMOUNT,
                    "gw": _SCOL_GW, "vol": 14, "lead": 16}
    else:
        # 新版 15 列模板（No=0 Photo=1 Model=3 Brand=5 Qty=6 pcs=8
        # UnitPrice=10 Amount=11 G.W.=12 Volume=13 LeadTime=14）
        fallback = {"no": 0, "photo": 1, "model": 3, "qty": 6, "price": 10,
                    "amount": 11, "gw": 12, "vol": 13, "lead": 14}

    try:
        header_cells = table.rows[_find_simple_header_row_idx(table)].cells
    except Exception:
        return fallback

    # 表头关键字 → 列键（小写匹配，取首次出现的网格索引）
    keymap = [
        ("no", ("no.", "no．")),
        ("photo", ("photo",)),
        ("model", ("model",)),
        ("qty", ("qty",)),
        ("price", ("unit price",)),
        ("amount", ("amount",)),
        ("gw", ("g.w", "g．w")),
        ("vol", ("volume",)),
        ("lead", ("lead",)),
    ]
    found = {}
    for idx, cell in enumerate(header_cells):
        txt = (cell.text or "").strip().lower()
        if not txt:
            continue
        for key, needles in keymap:
            if key in found:
                continue
            if any(n in txt for n in needles):
                found[key] = idx

    # 至少要认出单价/金额/毛重三列才采用表头识别结果
    if {"price", "amount", "gw"} <= set(found):
        return {
            "no": found.get("no", fallback["no"]),
            "photo": found.get("photo", fallback["photo"]),
            "model": found.get("model", fallback["model"]),
            "qty": found.get("qty", fallback["qty"]),
            "price": found["price"],
            "amount": found["amount"],
            "gw": found["gw"],
            "vol": found.get("vol", fallback["vol"]),
            "lead": found.get("lead", fallback["lead"]),
        }
    return fallback


def _set_run_black(run):
    """把 run 字体颜色强制设为黑色（用于详细版动态填入的数据：模板里是红色标注，
    生成时需改黑）。"""
    try:
        run.font.color.rgb = RGBColor(0x00, 0x00, 0x00)
    except Exception:
        pass


def _recolor_cell_black(cell):
    """把单元格内所有 run 的字体颜色改黑，但不改动文本（用于保留模板默认文案、
    仅去掉红色标注的列，如商品名列）。"""
    for p in cell.paragraphs:
        for r in p.runs:
            if r.text.strip():
                _set_run_black(r)


def _set_cell_text(cell, text, align=None, black=False):
    """清空单元格段落并写入新文本（保留段落格式与首 run 的字体样式）
    align: None=保留原格式, 'left'/'center'/'right' 强制对齐
    black: True=把写入文本的字体颜色强制改为黑色"""
    if not cell.paragraphs:
        return
    para = cell.paragraphs[0]
    # 清空所有 runs 的文本（保留 run 对象以保留字体格式）
    for run in para.runs:
        run.text = ""
    if para.runs:
        para.runs[0].text = str(text)
        run0 = para.runs[0]
    else:
        run0 = para.add_run(str(text))
    if black:
        _set_run_black(run0)
    # 后续段落清空
    for p in cell.paragraphs[1:]:
        for r in p.runs:
            r.text = ""
    # 设置对齐
    if align == "left":
        para.alignment = WD_ALIGN_PARAGRAPH.LEFT
    elif align == "center":
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    elif align == "right":
        para.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def _force_paragraph_align(cell, align):
    """仅修改单元格段落对齐方式，不动文本内容"""
    if not cell.paragraphs:
        return
    a = {"left": WD_ALIGN_PARAGRAPH.LEFT,
         "center": WD_ALIGN_PARAGRAPH.CENTER,
         "right": WD_ALIGN_PARAGRAPH.RIGHT}.get(align)
    if a is None:
        return
    for p in cell.paragraphs:
        p.alignment = a


def _insert_picture_in_cell(cell, img_path, width_cm=2.0):
    """在单元格首段落首 run 插入图片，替换原内容"""
    if not img_path or not os.path.isfile(img_path):
        return False
    if not cell.paragraphs:
        return False
    para = cell.paragraphs[0]
    for run in para.runs:
        run.text = ""
    if para.runs:
        run = para.runs[0]
    else:
        run = para.add_run()
    try:
        run.add_picture(img_path, width=Cm(width_cm))
        return True
    except Exception:
        return False


def _clear_cell_media(cell):
    """Remove template drawings from a cloned cell before optional image insertion."""
    for paragraph in cell.paragraphs:
        for run in paragraph.runs:
            for tag in ("w:drawing", "w:pict"):
                media = run._r.find(qn(tag))
                if media is not None:
                    run._r.remove(media)


def _replace_paragraph_text(para, new_text):
    """整段替换为新文本，保留首 run 的字体样式"""
    for run in para.runs:
        run.text = ""
    if para.runs:
        para.runs[0].text = str(new_text)
    else:
        para.add_run(str(new_text))


def _format_detailed_contact_paragraph(para, font_size=8.5):
    """Keep the seller contact block readable when Word reflows a long address."""
    para.paragraph_format.space_before = Pt(0)
    para.paragraph_format.space_after = Pt(0)
    para.paragraph_format.line_spacing = 1
    for run in para.runs:
        run.font.size = Pt(font_size)


def _find_quote_table(doc) -> Optional[object]:
    """识别详细版商品表（9×11，且第一行首格不含公司名）"""
    for t in doc.tables:
        if len(t.rows) >= _QUOTE_TABLE_ROWS and len(t.columns) == _QUOTE_TABLE_COLS:
            # 排除简洁版的大表（20行、Row0 含公司名）
            if len(t.rows) >= _SIMPLE_TABLE_ROWS:
                continue
            return t
    return None


def _find_simple_table(doc) -> Optional[object]:
    """识别简洁版大表（>=18 行，列数 16-20，Row0 含公司名 "Kulon"）
    兼容新旧模板：18列(新版) 或 19列(旧版) 或其他变体
    """
    # 第一轮：严格匹配（含内容关键词）
    for t in doc.tables:
        if len(t.rows) >= 18 and len(t.columns) >= 14 and len(t.columns) <= 20:
            first_cell_text = (t.rows[0].cells[0].text or "").strip()
            # Row0 通常包含公司名
            if "Kulon" in first_cell_text or "kulon" in first_cell_text.lower():
                return t
            # 备选：Row5 包含 "Product Quotation"
            row5_text = (t.rows[5].cells[0].text or "").strip() if len(t.rows) > 5 else ""
            if "Product" in row5_text or "Quotation" in row5_text:
                return t
    # 第二轮：宽松匹配（仅按行列数 + 行数远大于详细版9行）
    for t in doc.tables:
        if len(t.rows) >= 18 and len(t.columns) >= 14 and len(t.columns) <= 20:
            # 只要行数>=18且不是详细版(9×11)，就认为是简洁版
            if not (len(t.rows) <= 12 and len(t.columns) == 11):
                return t
    return None


def _is_simple_template(doc, template_path: str = "") -> bool:
    """判断文档是否为简洁版模板
    优先按文件名判断（Simple），再按表格结构判断
    """
    # 文件名含 "Simple" 则一定是简洁版
    if template_path and "simple" in os.path.basename(template_path).lower():
        return True
    return _find_simple_table(doc) is not None


def _row_distinct_cells(row):
    """返回 [(grid_index, cell), ...]，合并单元格只保留首个网格位置。"""
    out = []
    seen = set()
    for i, c in enumerate(row.cells):
        key = id(c._tc)
        if key in seen:
            continue
        seen.add(key)
        out.append((i, c))
    return out


def _find_detailed_customer_table(doc):
    """识别详细版顶部「客户信息表」（含 Quote No / Purchaser / Attn 标签的小表）。
    新版模板把客户信息从段落改成了表格，需要单独定位填充。"""
    for t in doc.tables:
        if len(t.columns) > 8 or len(t.rows) > 10:
            continue
        joined = " ".join(c.text for r in t.rows for c in r.cells)
        if "Quote No" in joined and "Purchaser" in joined and "Attn" in joined:
            return t
    return None


def _fill_detailed_customer_table(doc, data: Dict) -> bool:
    """填充新版详细模板顶部客户信息表。
    每行按标签单元格定位，把客户值写入其右侧的第一个单元格，并强制改黑。"""
    table = _find_detailed_customer_table(doc)
    if table is None:
        return False

    purchaser = strip_background_check((data.get("purchaser") or "").strip())
    # The detailed template has a customer contact table and a separate
    # seller contact block.  ``email``/``whatsapp`` historically referred to
    # the seller, while the workflow also supplies explicit customer fields.
    # Prefer the explicit customer values and keep the fallback for callers
    # that still use the legacy data shape.
    customer_email = (data.get("customer_email") or "").strip()
    customer_whatsapp = (data.get("customer_whatsapp") or "").strip()
    values = {
        "quote no": (data.get("quote_no") or "").strip(),
        "quote date": (data.get("quote_date") or "").strip(),
        "purchaser": purchaser,
        "address": (data.get("address") or "").strip(),
        "attn": (data.get("attn") or "").strip(),
        "whatsapp": customer_whatsapp if "customer_whatsapp" in data else (data.get("whatsapp") or "").strip(),
        "email": customer_email if "customer_email" in data else (data.get("email") or "").strip(),
    }

    def _label_key(text: str):
        t = (text or "").strip().lower().rstrip("：:").strip()
        if not t:
            return None
        if t.startswith("quote no"):
            return "quote no"
        if t.startswith("quote date"):
            return "quote date"
        if t.startswith("purchaser"):
            return "purchaser"
        if t.startswith("address"):
            return "address"
        if t.startswith("attn"):
            return "attn"
        if t.startswith("whatsapp") or t.startswith("whatsap"):
            return "whatsapp"
        if t.startswith("e-mail") or t.startswith("email") or t.startswith("e-mai"):
            return "email"
        return None

    for row in table.rows:
        cells = _row_distinct_cells(row)
        for pos, (ci, cell) in enumerate(cells):
            key = _label_key(cell.text)
            if key and pos + 1 < len(cells):
                _set_cell_text(cells[pos + 1][1], values.get(key, ""),
                               align="left", black=True)
    return True


def _fill_detailed_intro(doc, data: Dict) -> bool:
    """把开场白填入详细版模板。
    新版模板把称呼与开场白拆成两段正文（"Dear XXX" 加粗 + 下一段开场白不加粗），
    旧版则放在 1 行 × 1 列的长文本单元格里。两者都兼容：
      1) 优先填入称呼(Dear)行下方的第一段非空正文（保留其不加粗样式）；
      2) 回退到 1×1 单格表。
    """
    intro_text = (data.get("intro_text") or "").strip()
    if not intro_text:
        return False
    # 1) 新版：称呼(Dear)下方的正文段
    paras = doc.paragraphs
    dear_idx = None
    for i, p in enumerate(paras):
        if p.text.strip().lower().startswith("dear "):
            dear_idx = i
            break
    if dear_idx is not None:
        for j in range(dear_idx + 1, min(dear_idx + 5, len(paras))):
            if paras[j].text.strip():
                _replace_paragraph_text(paras[j], intro_text)
                return True
    # 2) 旧版：1×1 长文本单格表
    for t in doc.tables:
        if len(t.rows) == 1 and len(t.columns) == 1:
            cell = t.rows[0].cells[0]
            if len((cell.text or "").strip()) >= 40:
                _replace_paragraph_text(cell.paragraphs[0], intro_text)
                for p in cell.paragraphs[1:]:
                    for r in p.runs:
                        r.text = ""
                return True
    return False


def _fill_header_paragraphs(doc, data: Dict):
    """填充顶部业务员名片块（Kulon Attn / WhatsApp / E-mail）+ 称呼 + 底部业务员块。
    基于段落文本前缀做匹配，避免位置硬编码。
    注意：客户信息表（Quote No/Purchaser/Address/Attn/WhatsApp/E-mail）已由
    _fill_detailed_customer_table 单独处理，这里需排除该表，避免误改标签格。"""
    quote_no = (data.get("quote_no") or "").strip()
    purchaser = strip_background_check((data.get("purchaser") or "").strip())
    quote_date = (data.get("quote_date") or "").strip()
    address = (data.get("address") or "").strip()
    attn = (data.get("attn") or "").strip()
    # 顶部块使用业务员联系方式；详细版的客户信息表由
    # ``_fill_detailed_customer_table`` 单独填充客户联系方式。
    email = (data.get("email") or "").strip()
    whatsapp = (data.get("whatsapp") or "").strip()
    intro_text = (data.get("intro_text") or "").strip()

    # 底部业务员块（详细版模板下方有 "Served by:"、"Whatsapp ID:"、"E-mail: Rick@kulon.com" 等段落）
    operator_title = (data.get("operator_title") or "Mr.").strip()
    operator_name = (data.get("operator_name") or "").strip()
    operator_phone = (data.get("operator_phone") or "").strip()
    operator_email = (data.get("operator_email") or "").strip()
    operator_full = (f"{operator_title} {operator_name}".strip()
                     if operator_name else "")
    seller_line1 = (data.get("address_line1") or "").strip()
    seller_line2 = (data.get("address_line2") or "").strip()
    seller_post_code = ""
    if "Post Code" in seller_line2:
        seller_line2, _, seller_post_code = seller_line2.partition("Post Code")
        seller_line2 = seller_line2.strip(" ,")
        seller_post_code = seller_post_code.lstrip(" :：")

    # 收集所有段落（顶层段落 + 表格内段落），但排除客户信息表（由专用函数填充）
    customer_table = _find_detailed_customer_table(doc)
    customer_tbl_el = customer_table._tbl if customer_table is not None else None
    all_paragraphs = list(doc.paragraphs)
    for tbl in doc.tables:
        if customer_tbl_el is not None and tbl._tbl is customer_tbl_el:
            continue
        for row in tbl.rows:
            for cell in row.cells:
                all_paragraphs.extend(cell.paragraphs)

    for para in all_paragraphs:
        text = para.text
        ts = text.strip()
        ts_low = ts.lower()

        if ts_low.startswith(("kulon attn", "whatsapp", "telephone", "e-mail", "add.", "post code", "city")):
            _format_detailed_contact_paragraph(para)

        # The seller address occupies two compact template paragraphs. Fill both
        # from settings and keep the postal code on its own line.
        if ts_low.startswith("add."):
            if seller_line1:
                _replace_paragraph_text(para, f"Add.:  {seller_line1}")
            continue
        if ts_low.startswith("city"):
            if seller_line2:
                _replace_paragraph_text(para, f" {seller_line2}")
            continue
        if ts_low.startswith("post code"):
            if seller_post_code:
                _replace_paragraph_text(para, f"Post Code:  {seller_post_code}")
            continue

        # ============ 底部业务员块（优先匹配，避免被其它分支抢） ============
        # "Served by:" 行
        if ts_low.startswith("served by"):
            if operator_full:
                _replace_paragraph_text(para, f"Served by:  {operator_full}")
            continue
        # "Whatsapp ID:" 行（业务员的 WhatsApp）
        if ts_low.startswith("whatsapp id"):
            if operator_phone:
                _replace_paragraph_text(para, f"Whatsapp ID:  {operator_phone}")
            continue
        # 底部 "E-mail: Rick@kulon.com" / "E-mail: Allen@kulon.com" → 替换成业务员 email
        if ts_low.startswith("e-mail") and ("@kulon.com" in ts_low):
            if operator_email:
                _replace_paragraph_text(para, f"E-mail:  {operator_email}")
            continue

        # ============ 顶部 KULON 名片块（卖方业务员信息）============
        # "Kulon Attn：Allen Lang" → 当前选中业务员姓名
        if ts.startswith("Kulon Attn"):
            if operator_name:
                _replace_paragraph_text(para, f"Kulon Attn:   {operator_name}")
            continue

        # ============ 顶部客户信息块 ============
        if ts.startswith("Quote No.:"):
            _replace_paragraph_text(para, f"Quote No.:   {quote_no}")
            # 统一字体：模板里 Quote No. 行用了等宽字体，和其它行不一致
            if para.runs:
                _set_run_font_name(para.runs[0], _HEADER_FONT)
        elif "Purchaser" in text and "Quote Date" in text:
            # 同段含两个字段，用空格保持视觉对齐
            _replace_paragraph_text(
                para,
                f"Purchaser:   {purchaser}                   Quote Date:  {quote_date}"
            )
        elif ts.startswith("Address"):
            _replace_paragraph_text(para, f"Address:  {address}")
        elif ts.startswith("Attn"):
            _replace_paragraph_text(para, f"Attn:    {attn}")
        elif ts_low.startswith("whatsapp"):
            # 顶部 KULON 名片块的 "WhatsApp:" → 业务员的 WhatsApp 号（不是客户的）
            if operator_phone:
                _replace_paragraph_text(para, f"WhatsApp:  {operator_phone}")
        elif ts.startswith("E-mail"):
            # 顶部 E-mail（已在前面排除含 @kulon.com 的业务员行）
            _replace_paragraph_text(para, f"E-mail:  {email}")
        elif ts.startswith("Dear "):
            _replace_paragraph_text(para, _build_greeting(attn, purchaser))
        # 客户化开场白：识别原模板里 "We are a professional Mean Well..." 这一段
        elif intro_text and ts.startswith("We are a professional Mean Well"):
            _replace_paragraph_text(para, intro_text)


def _fill_product_table(table, products: List[Dict], currency_symbol: str = "$"):
    """
    动态填充商品表：
      - 删除原模板中 4 行示例商品行（R1-R4）
      - 按 products 列表克隆 (KGS 行, CBM 行) 一对插入到表头之后
      - 每个商品占 2 行
    返回 (total_amount, total_qty, total_gw, total_vol)
    """
    # 1. 提取行模板（深拷贝 R1 + R2 的 XML）
    row_kgs_template = copy.deepcopy(table.rows[_TEMPLATE_KGS_ROW_IDX]._tr)
    row_cbm_template = copy.deepcopy(table.rows[_TEMPLATE_CBM_ROW_IDX]._tr)

    # 2. 删除原 4 行示例商品（一次收集 _tr 引用，再删除，避免索引漂移）
    tbl = table._tbl
    sample_rows_tr = [table.rows[i]._tr for i in _TEMPLATE_SAMPLE_ROW_INDICES]
    for tr in sample_rows_tr:
        tbl.remove(tr)

    # 3. 在表头 R0 之后逐个克隆插入
    from docx.table import _Row
    insert_after = table.rows[0]._tr
    total_amount = money_amount(0)
    total_qty = 0.0
    total_gw = 0.0
    total_vol = 0.0

    for prod in products:
        model = (prod.get("model") or "").strip()
        qty = float(prod.get("qty") or 0)
        price = money_amount(prod.get("unit_price"), strict=True)
        amount = money_amount(prod['amount'], strict=True) if prod.get('amount') is not None else line_amount(prod.get('qty'), prod.get('unit_price'), strict=True)
        gw = float(prod.get("gw") or 0)
        vol = float(prod.get("volume") or 0)
        lead_time = (prod.get("lead_time") or "Available").strip()
        image_path = prod.get("image_path") or ""

        total_amount += amount
        total_qty += qty
        total_gw += gw
        total_vol += vol

        # 克隆一对行
        new_kgs = copy.deepcopy(row_kgs_template)
        insert_after.addnext(new_kgs)
        insert_after = new_kgs
        new_cbm = copy.deepcopy(row_cbm_template)
        insert_after.addnext(new_cbm)
        insert_after = new_cbm

        kgs_row = _Row(new_kgs, table)
        cbm_row = _Row(new_cbm, table)

        # 填充各列（新版模板网格列索引，含合并：
        #   0=Item Photo, 1=Product Name, 2=Model No., 3=QTY.,
        #   4=Unit Price, 5(+6)=Amount, 7(+8,9)=Weight/Volume, 10=Lead time)
        # 写入合并单元格任一网格位即可；动态数据统一改黑。
        # 第 1 列：图片仅放 KGS 行
        _clear_cell_media(kgs_row.cells[0])
        if image_path:
            _insert_picture_in_cell(kgs_row.cells[0], image_path, width_cm=2.0)
        # 第 2 列：保留模板默认文案 "Switching Power Supply"，仅去红改黑
        _recolor_cell_black(kgs_row.cells[1])
        _recolor_cell_black(cbm_row.cells[1])
        # 第 3 列：型号
        _set_cell_text(kgs_row.cells[2], model, black=True)
        _set_cell_text(cbm_row.cells[2], model, black=True)
        # 第 4 列：QTY（整数显示）
        qty_str = f"{int(qty)}" if qty == int(qty) else f"{qty:g}"
        _set_cell_text(kgs_row.cells[3], qty_str, black=True)
        _set_cell_text(cbm_row.cells[3], qty_str, black=True)
        # 第 5 列：单价
        _set_cell_text(kgs_row.cells[4], f"{currency_symbol} {price:.2f}", black=True)
        _set_cell_text(cbm_row.cells[4], f"{currency_symbol} {price:.2f}", black=True)
        # 第 6 列：金额（合并 5-6）
        _set_cell_text(kgs_row.cells[5], f"{currency_symbol} {amount:.2f}", black=True)
        _set_cell_text(cbm_row.cells[5], f"{currency_symbol} {amount:.2f}", black=True)
        # Weight/Volume（合并 7-9）：KGS 行重量、CBM 行体积
        _set_cell_text(kgs_row.cells[7], f"{gw:.2f} KGS", black=True)
        _set_cell_text(cbm_row.cells[7], f"{vol:.3f} CBM", black=True)
        # Lead time（第 10 列）
        _set_cell_text(kgs_row.cells[10], lead_time, black=True)
        _set_cell_text(cbm_row.cells[10], lead_time, black=True)

    return total_amount, total_qty, total_gw, total_vol


def _fill_detailed_summary_rows(table, data: Dict, total_amount: float,
                                total_qty: float, total_gw: float, total_vol: float,
                                currency_symbol: str = "$"):
    """填充新版详细模板商品表下方的汇总行（按内容定位，写入合并单元格首格并改黑）：
      - Total amount of goods: 货物小计（总数量 + 商品总额）
      - Logistics costs: 运费 + Mode of transport(运输方式)
      - CO. & B/L Fees: 单证费 + Packaging(总毛重/总体积)
      - Total: 含运费与单证费的总金额 + Terms of Trade(贸易方式)

    商品行动态插入后行号会偏移，故全部按行内文本匹配定位。
    """
    shipping_costs = (data.get("shipping_costs") or "").strip()
    co_bl_fee = (data.get("co_bl_fee") or "").strip()
    delivery_method = (data.get("delivery_method") or "").strip()
    price_term = (data.get("price_term") or "").strip()
    qty_str = f"{int(total_qty)}" if total_qty == int(total_qty) else f"{total_qty:g}"

    # 运费 / 单证费支持待定文字（如 TBD）：数字计入合计，文字原样显示。
    shipping_costs, shipping_fee, shipping_numeric = fee_display_and_amount(shipping_costs)
    co_bl_fee, co_bl_amount, co_bl_numeric = fee_display_and_amount(co_bl_fee)
    # 合计 = 货物总额 + 运费 + 单证费
    grand_total = money_total([total_amount, shipping_fee, co_bl_amount], strict=True)

    for row in table.rows:
        cells = row.cells
        joined = " ".join((c.text or "").strip() for c in cells
                          if (c.text or "").strip())
        if not joined or len(cells) < 11:
            continue

        # 这些行模板自带红色示例值（$102.00 / By SEA / DDP 等），无论是否有值都要
        # 覆盖，避免示例数据泄漏到成品中。
        if "Total amount of goods" in joined:
            _set_cell_text(cells[3], qty_str, black=True)
            _set_cell_text(cells[4], f"{currency_symbol} {total_amount:.2f}", black=True)
        elif "Logistics costs" in joined:
            _set_cell_text(cells[3],
                           (f"{currency_symbol}{shipping_costs}" if shipping_numeric
                            else shipping_costs) if shipping_costs else "",
                           black=True)
            _set_cell_text(cells[8], delivery_method, black=True)
        elif "B/L Fees" in joined:
            _set_cell_text(cells[3],
                           (f"{currency_symbol}{co_bl_fee}" if co_bl_numeric
                            else co_bl_fee) if co_bl_fee else "",
                           black=True)
            _set_cell_text(cells[6], f"{total_gw:.2f} KGS", black=True)
            _set_cell_text(cells[9], f"{total_vol:.3f} CBM", black=True)
        elif joined.startswith("Total") and "Validity" not in joined:
            _set_cell_text(cells[3], f"{currency_symbol} {grand_total:.2f}", black=True)
            _set_cell_text(cells[8], price_term, black=True)
    return True


# ============================================================
# 简洁版模板：表格内客户信息填充
# ============================================================
def _fill_simple_header(table, data: Dict):
    """填充简洁版表格表头区（客户信息行 + 称呼行 + 开场白行）。

    不同版本模板的列数/合并方式会变（曾 18 列，新版 15 列），且新版把称呼与开场
    白拆成两行。因此表头区改为按标签文字定位（同详细版客户表），把值写入标签右侧的
    下一个距单元格；称呼/开场白按文字定位后填入。
    """
    quote_no = (data.get("quote_no") or "").strip()
    purchaser = strip_background_check((data.get("purchaser") or "").strip())
    quote_date = (data.get("quote_date") or "").strip()
    attn = (data.get("attn") or "").strip()
    # Simple template row 4 is the customer's e-mail.  Do not fall back to
    # the seller address when the workflow explicitly provides an empty
    # customer value, otherwise a missing customer e-mail leaks an internal
    # @kulon.com address into the quotation.
    email = (
        (data.get("customer_email") or "").strip()
        if "customer_email" in data
        else (data.get("email") or "").strip()
    )
    kulon_attn = (data.get("kulon_attn") or "").strip()
    operator_phone = (data.get("operator_phone") or "").strip()
    intro_text = (data.get("intro_text") or "").strip()

    header_idx = _find_simple_header_row_idx(table)

    def _simple_label_key(text):
        t = (text or "").strip().lower().rstrip("：:").strip()
        if not t:
            return None
        if t.startswith("quote no"):
            return "quote_no"
        if t.startswith("quote date"):
            return "quote_date"
        if t.startswith("purchaser"):
            return "purchaser"
        if t.startswith("kulon attn"):
            return "kulon_attn"
        if t.startswith("attn"):
            return "attn"
        if t.startswith("e-mail") or t.startswith("email") or t.startswith("e-mai"):
            return "email"
        if t.startswith("whatsap"):
            return "whatsapp"
        return None

    # 右侧 WhatsAPP 为业务员号码；Kulon Attn 为业务员姓名
    values = {
        "quote_no": quote_no,
        "quote_date": quote_date,
        "purchaser": purchaser,
        "attn": attn,
        "kulon_attn": kulon_attn,
        "email": email,
        "whatsapp": operator_phone,
    }
    # 客户侧字段：即使为空也写入（清除模板里的示例客户信息，防泄漏）
    # Kulon 侧字段（kulon_attn / whatsapp=业务员号码）：仅在有值时写入，保留模板默认
    always_clear = {"quote_no", "quote_date", "purchaser", "attn", "email"}
    # 表头行之前的客户信息行：按标签定位，值写入标签右侧的下一个距单元格
    for ri in range(0, header_idx):
        cells = _row_distinct_cells(table.rows[ri])
        for pos, (ci, cell) in enumerate(cells):
            key = _simple_label_key(cell.text)
            if not key or pos + 1 >= len(cells):
                continue
            val = values.get(key, "")
            if key in always_clear or val:
                _set_cell_text(cells[pos + 1][1], val, align="left")

    # 称呼 + 开场白：新版模板把称呼(如 R6)与开场白(如 R7)拆成两行；旧版合并在同一格。两者都兼容。
    greeting = _build_greeting(attn, purchaser)
    greet_idx = None
    for ri in range(0, header_idx):
        if table.rows[ri].cells[0].text.strip().lower().startswith("dear"):
            greet_idx = ri
            break
    if greet_idx is not None:
        intro_row = None
        nxt = greet_idx + 1
        if nxt < header_idx:
            nt = table.rows[nxt].cells[0].text.strip().lower()
            if nt and not nt.startswith("no.") and "photo" not in nt and "model" not in nt:
                intro_row = nxt
        if intro_row is not None:
            _set_cell_text(table.rows[greet_idx].cells[0], greeting)
            if intro_text:
                _set_cell_text(table.rows[intro_row].cells[0], intro_text)
        else:
            dear_text = greeting + (f"\n      {intro_text}" if intro_text else "")
            _set_cell_text(table.rows[greet_idx].cells[0], dear_text)


# ============================================================
# 简洁版模板：单行商品填充
# ============================================================
def _fill_simple_product_table(table, products: List[Dict], currency_symbol: str = "$"):
    """
    简洁版商品填充：每商品 1 行。
    删除示例商品行，克隆模板后逐条插入。
    列布局：0=No. 2=Photo 4=Model 6=Brand 7=Qty 9=pcs 11=UnitPrice
            12=Amount 13=GW 14/15=Vol 16/17=LeadTime (18/19列自适应)
    返回 (total_amount, total_gw, total_vol)
    """
    col_map = _get_simple_col_map(table)
    col_no = col_map["no"]
    col_photo = col_map["photo"]
    col_model = col_map["model"]
    col_qty = col_map["qty"]
    col_price = col_map["price"]
    col_amount = col_map["amount"]
    col_gw = col_map["gw"]
    col_vol = col_map["vol"]
    col_lead = col_map["lead"]

    # 1. 动态定位表头行与示例商品行：表头行之后、"Total Payment" 行之前的所有行
    #    （不同模板表头行位置/示例行数量不一，避免硬编码误删合计/运输行）
    header_idx = _find_simple_header_row_idx(table)
    total_idx = None
    for i, r in enumerate(table.rows):
        jt = " ".join(c.text.strip() for c in r.cells if c.text.strip())
        if "Total Payment" in jt and "Total Amount" not in jt:
            total_idx = i
            break
    if total_idx is None:
        total_idx = _SIMPLE_TOTAL_ROW
    product_start = header_idx + 1
    product_end = total_idx - 1  # 含
    if product_end < product_start:
        product_end = product_start

    # 深拷贝第一条示例行作为模板
    row_template = copy.deepcopy(table.rows[product_start]._tr)

    # 2. 删除全部示例商品行
    tbl = table._tbl
    sample_trs = [table.rows[i]._tr for i in range(product_start, product_end + 1)]
    for tr in sample_trs:
        tbl.remove(tr)

    # 3. 在表头行后逐条克隆插入
    from docx.table import _Row
    insert_after = table.rows[header_idx]._tr
    total_amount = money_amount(0)
    total_gw = 0.0
    total_vol = 0.0

    for idx, prod in enumerate(products, start=1):
        model = (prod.get("model") or "").strip()
        qty = float(prod.get("qty") or 0)
        price = money_amount(prod.get("unit_price"), strict=True)
        amount = money_amount(prod['amount'], strict=True) if prod.get('amount') is not None else line_amount(prod.get('qty'), prod.get('unit_price'), strict=True)
        gw = float(prod.get("gw") or 0)
        vol = float(prod.get("volume") or 0)
        lead_time = (prod.get("lead_time") or "In Stock").strip()
        image_path = prod.get("image_path") or ""

        total_amount += amount
        total_gw += gw
        total_vol += vol

        # 克隆一行
        new_tr = copy.deepcopy(row_template)
        insert_after.addnext(new_tr)
        insert_after = new_tr
        row = _Row(new_tr, table)

        # 填充各列（列索引均按表头文字动态识别）
        _set_cell_text(row.cells[col_no], str(idx))                      # No.
        _clear_cell_media(row.cells[col_photo])
        if image_path:
            _insert_picture_in_cell(row.cells[col_photo], image_path, width_cm=1.8)
        _set_cell_text(row.cells[col_model], model)                      # Model
        # Brand 列保留模板默认（如 MEAN WELL）
        qty_str = f"{int(qty)}" if qty == int(qty) else f"{qty:g}"
        _set_cell_text(row.cells[col_qty], qty_str)                      # Qty
        # _SCOL_UNIT "pcs" 保留模板默认
        _set_cell_text(row.cells[col_price], f"{currency_symbol}{price:.2f}")          # Unit Price
        _set_cell_text(row.cells[col_amount], f"{currency_symbol}{amount:.2f}")        # Amount
        _set_cell_text(row.cells[col_gw], f"{gw:.2f}")                 # G.W.
        _set_cell_text(row.cells[col_vol], f"{vol:.3f}")                  # Volume
        _set_cell_text(row.cells[col_lead], lead_time)                    # Lead time

    return total_amount, total_gw, total_vol


def _fill_simple_total_row(table, quote_no: str, total_amount: float, total_gw: float, total_vol: float, currency_symbol: str = "$"):
    """更新简洁版 Total Payment for Goods 行（用内容搜索定位）。

    模板 R12 单元格布局：
      cell[0-1]  = 空（与No./Photo列对应）
      cell[2-10] = "Total Payment for Goods：" 标签（已合并）
      cell[11]   = 金额值区域（模板中为空）
      cell[13]   = "USD" 币种标签（保留不动）
    """
    for row in table.rows:
        cell_texts = [c.text.strip() for c in row.cells]
        joined = " ".join(t for t in cell_texts if t)
        # 匹配 Total Payment for Goods 行（区分于 Total Amount 行）
        if "Total Payment" in joined and "Total Amount" not in joined:
            col_map = _get_simple_col_map(table)
            _set_cell_text(row.cells[col_map["amount"]], f"{currency_symbol}{total_amount:.2f}")
            _set_cell_text(row.cells[col_map["gw"]], f"{total_gw:.2f}")
            _set_cell_text(row.cells[col_map["vol"]], f"{total_vol:.2f}")
            return True
    return False


def _fill_simple_footer_rows(table, data: Dict, currency_symbol: str = "$"):
    """填充简洁版底部行（用内容搜索定位，不依赖固定行索引）。

    商品行动态插入后行号会偏移，因此必须按内容匹配行。
    模板单元格布局：
      Terms of Trade 行: cell[0-3]=标签, cell[4]=贸易方式值, cell[6-9]=Shipping Costs标签,
                          cell[11]=运费值, cell[13]=USD标签
      Total Amount 行:   cell[0-10]=标签, cell[11]=总金额值, cell[13]=USD标签
      Served by 行:      cell[1-4]=标签, cell[5]=业务员名
      Whatsapp ID 行:    cell[1-4]=标签, cell[5]=电话, cell[8-9]=E-mail标签, cell[10]=邮箱
    """
    # 从 data 获取值
    operator_title = (data.get("operator_title") or "Mr.").strip()
    operator_name = (data.get("operator_name") or "").strip()
    operator_phone = (data.get("operator_phone") or "").strip()
    operator_email = (data.get("operator_email") or "").strip()
    operator_full = f"{operator_title} {operator_name}".strip() if operator_name else ""
    price_term = (data.get("price_term") or "").strip()
    shipping_costs, _fee, shipping_numeric = fee_display_and_amount(data.get("shipping_costs"))
    delivery_method = (data.get("delivery_method") or "").strip()
    co_bl_fee, _fee, co_bl_numeric = fee_display_and_amount(data.get("co_bl_fee"))
    total_amount_with_shipping = (data.get("total_amount_with_shipping") or "").strip()

    for row in table.rows:
        # 收集行内所有非空文本，用于识别行类型
        cell_texts = [c.text.strip() for c in row.cells]
        joined = " ".join(t for t in cell_texts if t)

        # Terms of Trade 行（同时包含 "Terms of Trade" 和 "Shipping Costs"）
        if "Terms of Trade" in joined and "Shipping Costs" in joined:
            if price_term:
                _set_cell_text(row.cells[4], price_term)
            if shipping_costs:
                _set_cell_text(row.cells[11],
                               f"{currency_symbol}{shipping_costs}" if shipping_numeric
                               else shipping_costs)

        # Delivery Method 行（同时包含 "Delivery Method" 和 "CO. & B/L Fees"）
        elif "Delivery Method" in joined:
            if delivery_method:
                _set_cell_text(row.cells[4], delivery_method)
            if co_bl_fee:
                _set_cell_text(row.cells[11],
                               f"{currency_symbol}{co_bl_fee}" if co_bl_numeric
                               else co_bl_fee)

        # Total Amount 行（区分于 "Total Payment for Goods" 行）
        elif "Total Amount" in joined and "Total Payment" not in joined:
            if total_amount_with_shipping:
                _set_cell_text(row.cells[11], f"{currency_symbol}{total_amount_with_shipping}")

        # 业务员行（旧模板 "Served by" / 新模板 "VIP Service Manager"）
        elif "Served by" in joined or "VIP Service Manager" in joined:
            if operator_full:
                _set_cell_text(row.cells[5], operator_full)

        # Whatsapp ID 行（含 E-mail）
        elif "Whatsapp ID" in joined:
            if operator_phone:
                _set_cell_text(row.cells[5], operator_phone)
            if operator_email:
                _set_cell_text(row.cells[10], operator_email)


def _fill_simple_currency_labels(table, currency_code: str):
    """Replace the simple template's USD placeholders with the selected currency."""
    code = str(currency_code or "USD").strip().upper() or "USD"
    seen = set()
    for row in table.rows:
        for cell in row.cells:
            cell_xml = cell._tc
            if cell_xml in seen:
                continue
            seen.add(cell_xml)
            text = cell.text or ""
            if "USD" in text:
                _set_cell_text(cell, text.replace("USD", code))


# ============================================================
# 主入口
# ============================================================
def generate_word_quotation(template_path: str, output_path: str, data: Dict) -> Dict:
    """
    生成 Word 报价单（自动识别详细版 / 简洁版模板）。

    参数:
      template_path: Word 模板文件路径（详细版或简洁版）
      output_path:   输出 .docx 路径
      data: 报价单数据，需包含字段:
        - quote_no, quote_date
        - purchaser, address, attn, email
        - products: list[dict]，每条 dict 至少含
            model, qty, unit_price, amount, gw, volume, lead_time
            (可选) image_path
        - (详细版可选) intro_text: 自定义开场白

    返回 {"docx": output_path, "error": str|None, "totals": {...}}
    """
    if not os.path.isfile(template_path):
        return {"docx": None, "error": f"模板文件不存在: {template_path}", "totals": {}}
    if not data.get("products"):
        return {"docx": None, "error": "products 为空，请至少录入一条商品。", "totals": {}}

    data = dict(data)
    data["quote_date"] = normalize_quotation_date(data.get("quote_date"))
    data["intro_text"] = str(data.get("intro_text") or "").strip() or DEFAULT_QUOTATION_INTRO

    try:
        doc = Document(template_path)
    except Exception as e:
        return {"docx": None, "error": f"打开模板失败: {e}", "totals": {}}

    quote_no = (data.get("quote_no") or "Quotation").strip()
    currency_symbol = (data.get("currency_symbol") or "$").strip()

    if _is_simple_template(doc, template_path):
        # ---------- 简洁版路径 ----------
        table = _find_simple_table(doc)
        if table is None:
            return {"docx": None, "error": "简洁版模板格式不匹配，请检查模板文件是否为最新版本", "totals": {}}
        try:
            _fill_simple_header(table, data)
            total_amount, total_gw, total_vol = _fill_simple_product_table(table, data["products"], currency_symbol)
            _fill_simple_total_row(table, quote_no, total_amount, total_gw, total_vol, currency_symbol)
            _fill_simple_footer_rows(table, data, currency_symbol)
            _fill_simple_currency_labels(table, data.get("currency_code"))
            header_idx = _find_simple_header_row_idx(table)
            set_printable_grid_borders(table, header_idx + 1, header_idx + len(data["products"]) + 2)
        except (IndexError, KeyError, AttributeError) as e:
            return {"docx": None, "error": f"简洁版模板填充失败（模板可能不是最新版本）: {e}", "totals": {}}
    else:
        # ---------- 详细版路径 ----------
        _fill_header_paragraphs(doc, data)
        _fill_detailed_customer_table(doc, data)
        _fill_detailed_intro(doc, data)
        table = _find_quote_table(doc)
        if table is None:
            return {"docx": None, "error": "在模板中找不到商品表（应为 9×11）", "totals": {}}
        try:
            total_amount, total_qty, total_gw, total_vol = _fill_product_table(
                table, data["products"], currency_symbol)
            _fill_detailed_summary_rows(table, data, total_amount, total_qty,
                                        total_gw, total_vol, currency_symbol)
            set_printable_grid_borders(table, 1, len(table.rows))
        except (IndexError, KeyError, AttributeError) as e:
            return {"docx": None, "error": f"详细版模板填充失败（模板可能不是最新版本）: {e}", "totals": {}}

    # 保存
    try:
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        doc.save(output_path)
    except Exception as e:
        return {"docx": None, "error": f"保存失败: {e}", "totals": {}}

    return {
        "docx": output_path,
        "error": None,
        "totals": {
            "amount": float(money_amount(total_amount, strict=True)),
            "gw": round(total_gw, 2),
            "vol": round(total_vol, 3),
            "items": len(data["products"]),
        },
    }


# ============================================================
# Word → PDF 导出（优先 Microsoft Word，次选 WPS Word）
# ============================================================
def export_docx_to_pdf(docx_path: str, pdf_path: Optional[str] = None) -> Optional[str]:
    """
    把 .docx 导出为 PDF。优先使用 Microsoft Word，次选 WPS 文字。
    成功返回 PDF 路径，失败返回 None。
    """
    if not os.path.isfile(docx_path):
        return None
    if not pdf_path:
        pdf_path = os.path.splitext(docx_path)[0] + ".pdf"
    abs_docx = os.path.abspath(docx_path)
    abs_pdf = os.path.abspath(pdf_path)

    # 1. 尝试 Microsoft Word
    result = _export_with_word(abs_docx, abs_pdf)
    if result:
        return result

    # 2. 尝试 WPS 文字
    result = _export_with_wps_word(abs_docx, abs_pdf)
    if result:
        return result

    return None


def _export_with_word(docx_path: str, pdf_path: str) -> Optional[str]:
    """通过 Microsoft Word COM 导出 PDF"""
    try:
        import win32com.client as win32
        import pythoncom
    except ImportError:
        return None

    word = None
    doc = None
    try:
        pythoncom.CoInitialize()
        word = win32.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0  # wdAlertsNone
        doc = word.Documents.Open(docx_path, ReadOnly=True)
        # 17 = wdFormatPDF
        doc.SaveAs(pdf_path, FileFormat=17)
        return pdf_path if os.path.isfile(pdf_path) else None
    except Exception:
        return None
    finally:
        try:
            if doc is not None:
                doc.Close(SaveChanges=False)
        except Exception:
            pass
        try:
            if word is not None:
                word.Quit()
        except Exception:
            pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def _export_with_wps_word(docx_path: str, pdf_path: str) -> Optional[str]:
    """通过 WPS 文字 COM 导出 PDF"""
    try:
        import win32com.client as win32
        import pythoncom
    except ImportError:
        return None

    app = None
    doc = None
    pythoncom.CoInitialize()
    # WPS 文字的 ProgID 可能是 kwps.Application 或 Wps.Application
    for prog_id in ("kwps.Application", "Wps.Application", "wps.Application"):
        try:
            app = win32.DispatchEx(prog_id)
            break
        except Exception:
            app = None
    if app is None:
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass
        return None

    try:
        try:
            app.Visible = False
        except Exception:
            pass
        doc = app.Documents.Open(docx_path)
        # WPS 中也支持 SaveAs(FileFormat=17) 导出 PDF
        doc.SaveAs(pdf_path, FileFormat=17)
        return pdf_path if os.path.isfile(pdf_path) else None
    except Exception:
        return None
    finally:
        try:
            if doc is not None:
                doc.Close(SaveChanges=False)
        except Exception:
            pass
        try:
            if app is not None:
                app.Quit()
        except Exception:
            pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass
