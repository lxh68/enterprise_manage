"""Read-only capability query on the existing service business database."""
import logging
import sqlite3

from controlled.authority import ServiceError
from modules.procurement.repository import BusinessRepository

log = logging.getLogger(__name__)


def module_info(data_dir, username, page):
    repository = BusinessRepository(data_dir)
    try:
        if page in ('quotation', 'shipment', 'receiving', 'tracking', 'statistics') and not repository.path.exists():
            schema_version = 0
        else:
            with repository.connect(read_only=True) as db:
                schema_version = db.execute('PRAGMA schema_version').fetchone()[0]
    except sqlite3.Error as error:
        log.warning('Logistics database read failed (%s)', type(error).__name__)
        raise ServiceError('storage', '业务数据库暂不可读，请联系管理员') from error
    log.info('Logistics page opened actor=%s page=%s', username, page)
    return {'actor': username, 'page': page, 'schema_version': schema_version}
