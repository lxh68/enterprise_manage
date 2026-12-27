# -*- coding: utf-8 -*-
"""通用文本清洗工具。"""
import re

# 匹配公司名里的「（已背调）」标记。孚盟导出的客户名格式很乱，需兼容：
#   - 全角（已背调） / 半角(已背调) / 混用（已背调) (已背调）
#   - 只有一边括号、甚至没有括号：Colsein(已背调 、 Marc Pascal已背调)
#   - 中间带杂符：（已背调·）
#   - 重复右括号：（已背调)）
#   - 标记出现在中间而非末尾：REDMOND GARY（已背调）LTD
# 思路：把「可选左括号 + 已背调 + 可选杂符 + 任意个右括号」整段替换成一个空格，
#       再把多余空格收拢、首尾去空格。
_BG_CHECK_RE = re.compile(r"\s*[（(]?\s*已背调\s*[·.、，,]*\s*[）)]*\s*")
_MULTISPACE_RE = re.compile(r"\s{2,}")


def strip_background_check(name):
    """去掉公司名里的「（已背调）」标记（孚盟导入客户带的背调标记）。

    仅用于对外文档（报价单 / PI），客户列表里仍保留该标记以便业务员识别。
    兼容全/半角括号、缺括号、中间杂符、重复括号、标记在中间等各种乱格式。
    """
    if not name:
        return name
    if "已背调" not in str(name):
        return name
    cleaned = _BG_CHECK_RE.sub(" ", str(name))
    cleaned = _MULTISPACE_RE.sub(" ", cleaned)
    return cleaned.strip()


# 生成客户简码时忽略的通用后缀/法定形式词。
# 这些词占掉一个字母位会把简称撑长：NuVision Electronics → NVE，
# 业务员认的是 NV。整家公司名都用通用词时（如 Electronics Ltd）才退回原词表。
_COMPANY_STOPWORDS = {
    "CO", "LTD", "INC", "LLC", "CORP", "CORPORATION", "GMBH", "SA", "AG",
    "BV", "PTE", "PVT", "LIMITED", "COMPANY", "GROUP", "INTERNATIONAL",
    "INTL", "INDUSTRIES", "INDUSTRY", "ELECTRONICS", "ELECTRONIC",
    "TECHNOLOGY", "TECHNOLOGIES", "TECH", "TRADING", "TRADE", "IMPORT",
    "EXPORT", "ENTERPRISE", "ENTERPRISES", "SOLUTIONS", "SYSTEMS",
    "AND", "THE", "OF", "FOR",
}

_PAREN_RE = re.compile(r"[（(].*?[)）]")
_WORD_RE = re.compile(r"[A-Za-z0-9]+")
_INVOICE_CUSTOMER_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .&_]{0,39}$")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

# 驼峰边界：NuVision -> Nu | Vision，iRobot -> i | Robot，ABCdef -> ABC | def
_CAMEL_1 = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_CAMEL_2 = re.compile(r"(?<=[A-Z])(?=[A-Z][a-z])")


def _split_camel(name):
    return _CAMEL_2.sub(" ", _CAMEL_1.sub(" ", name))


def make_short_code(company_name, max_len=6):
    """从公司名生成客户简码（拆驼峰 + 剔除通用词后按单词数取码）。

    规则（业务确认，2026-12-07）：
    - 先去掉「（已背调）」标记和括号内补充说明，再拆驼峰
      （``NuVision`` → ``Nu`` + ``Vision``）；
    - 剔除 Co./Ltd./Inc./Electronics/Trading 等通用词，只拿有区分度的词取码
      （``NuVision Electronics (Pty) Ltd`` → ``Nu`` + ``Vision`` → ``NV``）；
    - 只有 1 个单词：取该单词前 3 个字母；
    - 2 个单词：取两个单词的首字母；
    - 3 个单词：取三个单词的首字母；
    - 超过 3 个单词：取前三个单词的首字母；
    - 没有英文/数字时退回取公司名前 max_len 个汉字。
    返回值仅作默认建议（客户没有维护简称时的兜底），业务员可直接改写单号。
    """
    if not company_name:
        return ""
    name = strip_background_check(str(company_name)).strip()
    name = _PAREN_RE.sub(" ", name)

    words = _WORD_RE.findall(_split_camel(name))
    if words:
        meaningful = [word for word in words if word.upper() not in _COMPANY_STOPWORDS]
        chosen = meaningful or words
        if len(chosen) == 1:
            return chosen[0][:3].upper()
        return "".join(word[0] for word in chosen[:3]).upper()

    cjk = _CJK_RE.findall(name)
    if cjk:
        return "".join(cjk[:max_len])
    return ""


def extract_customer_code_from_invoice_no(invoice_no, max_len=40):
    """Return the customer-code tail from a PI invoice number.

    KulonTool invoice numbers use KL-USER-YYMMDD-CODE. Numbers without the
    fourth CODE segment are ignored so the date is never treated as a customer
    code.

    The tail is a customer short name by default, so spaces, dots and ``&`` are
    allowed and the original case is kept — this value is stored on the document
    so people can see which name produced the number.
    """
    value = str(invoice_no or "").strip()
    parts = [part.strip() for part in value.split("-") if part.strip()]
    if len(parts) < 4:
        return ""

    tail = parts[-1]
    if len(tail) > max_len:
        return ""
    if not _INVOICE_CUSTOMER_CODE_RE.fullmatch(tail):
        return ""
    if not any(ch.isalpha() for ch in tail):
        return ""
    return tail
