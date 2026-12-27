"""Notify the salesperson after a Hangzhou receipt commits."""
import logging
import time


def send_to_salesperson(name, key, text):
    from core.auth import load_users
    from modules.logistics.domain import owner_identity
    from modules.logistics.feedback import send

    name = name.strip().casefold()
    matches = [user for user in load_users() if user.get('enabled') and name and name in
               (user['username'].casefold(), (user.get('display_name') or '').strip().casefold())]
    if len(matches) != 1:
        raise ValueError('销售单业务员未能唯一匹配到启用的员工账号')
    return send(owner_identity(matches[0]), key, text)


def deliver(repository, batch, sender=None):
    return _deliver(repository, batch, 'procurement_arrival_notices', 'receipt_id', sender)


def deliver_cargo(repository, confirmation, sender=None):
    return _deliver(repository, confirmation, 'logistics_cargo_confirmations', 'id', sender)


def _deliver(repository, key, table, id_column, sender):
    with repository.connect(write=True) as db:
        notice = db.execute(f'SELECT * FROM {table} WHERE {id_column}=?', (key,)).fetchone()
        if not notice or notice['status'] == 'not_required':
            return None
        attempt = time.time()
        if notice['status'] == 'sent' or (notice['status'] == 'sending' and attempt - notice['attempt'] < 60):
            return notice['status']
        db.execute(f"UPDATE {table} SET status='sending', attempt=?, error='' WHERE {id_column}=?",
                   (attempt, key))
    try:
        receipt = (sender or send_to_salesperson)(notice['salesperson'], notice['message_key'], notice['text'])
        status, error = 'sent', ''
    except ValueError as exc:
        status, error, receipt = 'failed', str(exc), ''
    except Exception:
        logging.getLogger(__name__).exception('Arrival notification failed for %s', key)
        status, error, receipt = 'failed', '通知服务暂不可用', ''
    with repository.connect(write=True) as db:
        db.execute(f'UPDATE {table} SET status=?, error=?, message_id=? WHERE {id_column}=? AND attempt=?',
                   (status, error, receipt, key, attempt))
    return status
