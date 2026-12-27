"""Report presentation data derived from saved evidence; no network or GUI."""
import re
from urllib.parse import unquote

EMAIL = r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'


def contact_details(lead, live=True):
    rows, seen = [], set()

    def add(kind, value, source):
        key = (kind, re.sub(r'\s+', '', value).casefold())
        if key not in seen:
            seen.add(key)
            rows.append(f'{kind}：{value}\n来源：{source}')

    for page in lead.get('pages', []):
        source, text = page['url'], page.get('text', '')
        emails = list(page.get('emails', [])) + re.findall(EMAIL, text)
        for email in emails:
            if re.fullmatch(EMAIL, email):
                add('公开邮箱', email, source)
        phones = list(page.get('phones', []))
        # Require a phone label or an international prefix; avoid product numbers and dates.
        phones += re.findall(r'(?:\b(?:tel(?:ephone)?|phone|mobile|whatsapp|telefoon)\b\s*[:.]?\s*|电话\s*[:：]?\s*)(\+?\d[\d ()\-]{6,28}\d)', text, re.I)
        phones += re.findall(r'(?<![\w\d])\+\d[\d ()\-]{6,28}\d', text)
        for phone in phones:
            phone = unquote(phone).strip()
            if re.fullmatch(r'\+?[\d ()\-.]+', phone) and 7 <= len(re.sub(r'\D', '', phone)) <= 15:
                add('公开电话（待核实）', phone, source)
    if not live and lead.get('email'):
        add('演示邮箱', lead['email'], '虚构演示资料')
    if not rows:
        rows.append('邮箱／电话：已读取的官网页面中未找到，需进一步核实。')
    contact = lead.get('contact', '')
    if not live and contact:
        rows.insert(0, f'演示联系人：{contact} · {lead.get("role", "待核实")}')
    else:
        rows.insert(0, '具名联系人／职位：尚未核实；公开邮箱不代表采购负责人邮箱。')
    if lead.get('url'):
        rows.append('企业官网：'+lead['url'])
    return '\n\n'.join(rows)


def email_advice(result):
    strategy = result['strategy']
    facts = result.get('facts', [])
    opening = facts[0] if result.get('grounded_facts') and facts else '先核实客户主营业务，以简短的业务介绍开场。'
    models = strategy.get('models', [])
    product = ('可围绕 '+ '、'.join(models)+' 说明选型支持，型号及规格需客户确认。') if models else '先询问应用、电压、功率及安装要求，暂不承诺具体型号适配。'
    if strategy.get('product_policy') == 'template_default':
        product = '保留模板中维护的产品；正文根据客户业务沟通，不自动替换型号或宣称已确认适配。'
    return '\n\n'.join([
        '开场依据：'+opening,
        '正文切入：'+strategy['reason'],
        '产品介绍：'+product,
        '结尾行动：询问是否方便提供需求，或请对方转交采购／技术负责人；仅提出一个明确下一步。',
        '措辞建议：英文、简短分段；未核实姓名时使用 Dear Team。潜在需求用问句表达，不写成已有采购计划。'])
