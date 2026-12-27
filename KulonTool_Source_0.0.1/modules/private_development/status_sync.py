"""Patch one verified marketing custom field only; no customer deletion or owner mutation."""
import requests
from modules.private_development.policy import empty_document, validate

URL = 'https://opengw.fumamx.com/bill-server/pure/modifyStructFieldData'


class CustomerStatusGateway:
    def __init__(self, client, mapping, read_current, session=None):
        self.client, self.mapping, self.read_current, self.session = client, mapping, read_current, session

    def sync_draft(self, customer):
        mapping = self.mapping
        document = empty_document(); document['marketing_field'] = mapping
        validate(document)
        if not mapping['enabled']:
            return {'status': 'pending_configuration', 'message': '营销状态字段尚未创建或映射，工具内已记录草稿状态'}
        target = str(mapping['values']['draft_generated'])
        fresh = self.read_current()
        if not fresh or fresh['id'] != customer['id'] or fresh['ownerCtId'] != customer['ownerCtId']:
            return {'status': 'conflict', 'message': '客户归属已变化，未更新营销状态'}
        if not fresh.get('marketing_field_present'):
            return {'status': 'pending_configuration', 'message': '孚盟未返回配置的营销字段，需核实字段编码及接口权限'}
        value = fresh.get('marketing_value', '')
        if value == target:
            return {'status': 'synced', 'message': '孚盟营销状态已是草稿已生成，未重复写入'}
        protected = {str(mapping['values'][k]) for k in ('sent', 'replied', 'do_not_contact') if k in mapping['values']}
        if value in protected:
            return {'status': 'superseded', 'message': '孚盟已有发送、回复或禁止营销状态，保留其较新结果'}
        allowed = {'', str(mapping['values'].get('unmarketed', ''))}
        if value not in allowed:
            return {'status': 'conflict', 'message': '孚盟营销状态与预期不符，未覆盖未知状态'}
        payload = {'keyId': fresh['id'], 'moduleCode': 'NewBF001',
                   'modify': {mapping['field_code']: mapping['values']['draft_generated']},
                   'subModifyList': []}
        session = self.session or requests.Session()
        try:
            token = self.client._get_token()
            response = session.post(URL, json=payload, headers={'accessToken': token},
                                    timeout=(8, 30), allow_redirects=False)
            try:
                if response.status_code != 200:
                    raise ValueError()
                result = response.json()
                if not isinstance(result, dict) or 'code' not in result:
                    raise ValueError()
                if str(result['code']) != '0':
                    return {'status': 'failed', 'message': '孚盟拒绝更新营销状态，保留工具内记录'}
            finally:
                response.close()
            checked = self.read_current()
            if (checked and checked['ownerCtId'] == customer['ownerCtId']
                    and checked.get('marketing_value') == target):
                return {'status': 'synced', 'message': '孚盟营销状态已更新为草稿已生成，并已回读核验'}
            return {'status': 'uncertain', 'message': '营销状态回读未确认，需刷新核对；未标记已发送'}
        except (requests.RequestException, ValueError, OSError):
            return {'status': 'uncertain', 'message': '营销状态更新结果未确认，请刷新核对'}
        finally:
            if self.session is None:
                session.close()
