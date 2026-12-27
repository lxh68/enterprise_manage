"""Body-first copy shared by new-customer and private-customer drafts."""
import re

DRAFT_FIELDS = ('subject', 'intro', 'closing')


def body_copy(raw):
    if not isinstance(raw, dict):
        raise ValueError('邮件正文结构无效，请重新生成。')
    subject, intro = raw.get('subject'), raw.get('intro')
    closing = raw.get('closing', '')
    if (not isinstance(subject, str) or not subject.strip() or len(subject.strip()) > 90
            or any(c in subject for c in '\r\n')
            or not isinstance(intro, str) or not intro.strip() or not isinstance(closing, str)
            or len(closing.strip()) > 120):
        raise ValueError('邮件主题或正文格式无效，请重新生成。')
    # Support the previous split-field response without throwing away its
    # customer-specific angle or question. Decorative fields are not transferred.
    paragraphs = []
    for key in ('intro', 'fit_reason', 'next_step'):
        value = raw.get(key, '')
        if not isinstance(value, str):
            raise ValueError('邮件正文结构无效，请重新生成。')
        for paragraph in re.split(r'\n\s*\n', value.strip()):
            paragraph = paragraph.strip()
            normalized = ' '.join(paragraph.casefold().split())
            existing = ' '.join(' '.join(p.casefold().split()) for p in paragraphs)
            if normalized and normalized not in existing:
                paragraphs.append(paragraph)
    body = '\n\n'.join(paragraphs)
    if len(body) > 2200:
        raise ValueError('邮件正文过长，请重新生成简洁正文。')
    return {'subject': subject.strip(), 'intro': body, 'closing': closing.strip()}


def lenient_body_copy(raw):
    """Best-effort copy for the editor: returns ``(copy, notes)`` and never raises.

    A malformed or over-long model response must not stop the salesperson one step
    before the email generator.  Whatever is usable is kept, the rest is named in a
    note so it can be written or shortened in the editor.
    """
    empty = {'subject': '', 'intro': '', 'closing': ''}
    if not isinstance(raw, dict):
        return empty, ['模型返回的正文结构无法识别，请在邮件生成器中手动撰写正文。']
    notes = []
    subject = raw.get('subject')
    subject = subject.strip() if isinstance(subject, str) else ''
    if any(character in subject for character in '\r\n'):
        subject = ' '.join(subject.split())
    if len(subject) > 90:
        subject = subject[:90].rstrip()
        notes.append('主题过长，已截短为 90 个字符，请在编辑器中确认。')
    paragraphs = []
    for key in ('intro', 'fit_reason', 'next_step'):
        value = raw.get(key, '')
        if not isinstance(value, str):
            continue
        for paragraph in re.split(r'\n\s*\n', value.strip()):
            paragraph = paragraph.strip()
            normalized = ' '.join(paragraph.casefold().split())
            existing = ' '.join(' '.join(p.casefold().split()) for p in paragraphs)
            if normalized and normalized not in existing:
                paragraphs.append(paragraph)
    body = '\n\n'.join(paragraphs)
    if len(body) > 2200:
        # Cut at a paragraph boundary so the reader never gets half a sentence.
        kept = []
        for paragraph in paragraphs:
            candidate = '\n\n'.join(kept + [paragraph])
            if len(candidate) > 2200:
                break
            kept.append(paragraph)
        body = '\n\n'.join(kept) or body[:2200].rsplit(' ', 1)[0]
        notes.append('正文超过 2200 个字符，已截断，请在编辑器中补全或精简。')
    closing = raw.get('closing', '')
    closing = closing.strip() if isinstance(closing, str) else ''
    if len(closing) > 120:
        closing = closing[:120].rstrip()
        notes.append('结尾语过长，已截短，请在编辑器中确认。')
    if not subject:
        notes.append('模型没有给出主题，请在编辑器中补写主题。')
    if not body:
        notes.append('模型没有返回可用正文，请在编辑器中手动撰写正文。')
    return {'subject': subject, 'intro': body, 'closing': closing}, notes
