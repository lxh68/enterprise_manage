"""Lifecycle for inquiry requests, drafts and their product pictures."""
from json import loads

from . import attachments
from .dispatch import Conflict
from .quotations import revise, touch
from .repository import audit, now, pack
from .validation import fields, requirement, string, token


def edit(db, inquiry, body, actor):
    fields(body, ('revision', 'requirement'))
    revise(db, inquiry, body['revision'])
    if inquiry['round'] != 1 or inquiry['status'] != 'draft':
        raise Conflict('仅草稿可修改原始物流需求，已提交需求请重新询价')
    cargo = requirement(body['requirement'])
    models = {item['model'].lower() for item in cargo['items']}
    for photo in attachments.product_rows(db, inquiry['id']):
        if photo['model'] not in models:
            db.execute('UPDATE logistics_attachments SET active = 0 WHERE id = ?', (photo['id'],))
            audit(db, inquiry['id'], 'product_image_removed', actor, reference=photo['id'])
    db.execute('UPDATE logistics_inquiries SET requirement = ?, revision = revision + 1 WHERE id = ?',
               (pack(cargo), inquiry['id']))
    audit(db, inquiry['id'], 'draft_saved', actor)


def submit(db, inquiry, body, actor):
    fields(body, ('revision',))
    if (inquiry['round'] == 1 and inquiry['status'] == 'submitted'
            and type(body['revision']) is int and body['revision'] == inquiry['revision'] - 1):
        return
    revise(db, inquiry, body['revision'])
    if inquiry['round'] != 1 or inquiry['status'] != 'draft':
        raise Conflict('仅草稿可提交')
    requirement(loads(inquiry['requirement']), complete=True)
    touch(db, inquiry, status='submitted')
    db.execute('UPDATE logistics_inquiries SET submitted_at = ? WHERE id = ?', (now(), inquiry['id']))
    audit(db, inquiry['id'], 'submitted', actor)


def start(db, inquiry, body, actor):
    fields(body, ('revision',))
    revise(db, inquiry, body['revision'])
    if inquiry['status'] not in ('submitted', 'feedback', 'pending_customer', 'completed'):
        raise Conflict('当前询价不能开始处理或重新询价')
    touch(db, inquiry, status='in_progress')
    audit(db, inquiry['id'], 'started' if inquiry['status'] == 'submitted' else 'reopened', actor)


def cancel(db, inquiry, body, actor):
    fields(body, ('revision',))
    revise(db, inquiry, body['revision'])
    if inquiry['round'] != 1 or inquiry['status'] not in ('draft', 'submitted'):
        raise Conflict('只有尚未处理的第一轮询价可以取消')
    touch(db, inquiry, status='cancelled')
    audit(db, inquiry['id'], 'cancelled', actor)


def add_image(db, inquiry, body, actor):
    fields(body, ('revision', 'file'), ('model',))
    revise(db, inquiry, body['revision'])
    key = inquiry['id']
    if inquiry['round'] != 1 or inquiry['status'] != 'draft':
        raise Conflict('仅草稿可增删产品图片')
    model = string(body.get('model', ''), '产品型号', required='model' in body).lower()
    if model and not any(item['model'].lower() == model for item in loads(inquiry['requirement'])['items']):
        raise ValueError('该型号不在询价产品明细中')
    kind, target = ('product_row', model) if model else ('product', key)
    existing = attachments.metadata(db, key, kind, target)
    if model and existing:
        return
    if len(existing) >= attachments.MAX_IMAGES:
        raise ValueError('最多保留 12 张产品图片')
    result = attachments.insert(db, key, kind, target, attachments.image(body['file']), actor)
    touch(db, inquiry)
    audit(db, key, 'product_image_added', actor, reference=result['id'])


def remove_image(db, inquiry, body, actor):
    fields(body, ('revision', 'file_id'))
    revise(db, inquiry, body['revision'])
    if inquiry['round'] != 1 or inquiry['status'] != 'draft':
        raise Conflict('仅草稿可增删产品图片')
    key, file_id = inquiry['id'], token(body['file_id'])
    updated = db.execute('''UPDATE logistics_attachments SET active = 0
        WHERE id = ? AND inquiry_id = ? AND kind IN ('product', 'product_row') AND active = 1''', (file_id, key))
    if updated.rowcount != 1:
        raise ValueError('产品图片不存在')
    touch(db, inquiry)
    audit(db, key, 'product_image_removed', actor, reference=file_id)
