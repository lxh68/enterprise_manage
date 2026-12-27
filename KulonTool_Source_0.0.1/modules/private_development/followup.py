"""Narrow additive CRM writer. No customer edits, ownership changes or delete endpoints."""
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import requests

URL = 'https://opengw.fumamx.com/bill-server/pure/add_one'
FIELDS = {'auditState', 'billCode', 'cId', 'contId', 'contName', 'createCtId', 'createDate',
          'custId', 'custName', 'custOwner', 'delState', 'key_id', 'main_id', 'modifyCtId',
          'modifyDate', 'nextTrackDate', 'nextTrackDesc', 'nodeId', 'orderNo', 'ownerCtId',
          'ownerDeptKey', 'sourceCode', 'sourceId', 'sourceModule', 'trackContent',
          'trackDate', 'trackMode', 'trackStage'}


class FollowupGateway:
    def __init__(self, client, contract_path, session=None, before_write=None):
        self.client, self.contract_path = client, Path(contract_path)
        self.session = session
        self.before_write = before_write

    def sync(self, customer, event_id, event, username):
        try:
            contract = json.loads(self.contract_path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return {'status': 'pending_configuration', 'message': '尚未核实新建跟进的编号生成方式及必填默认值，未调用写接口'}
        if (not isinstance(contract, dict) or contract.get('verified') is not True or contract.get('server_generates_ids') is not True
                or not isinstance(contract.get('base'), dict) or set(contract['base']) != FIELDS
                or any(not isinstance(v, str) for v in contract['base'].values())
                or not isinstance(contract.get('authors'), dict)
                or not isinstance(contract['authors'].get(username), str) or not contract['authors'][username]):
            return {'status': 'pending_configuration', 'message': '跟进写入契约或创建人映射尚未完成核实'}
        marker = '[KULON-PRIVATE:'+event_id+']'
        rows, _ = self.client.list_records('NewBF004', respect_rights=True)
        if rows is None:
            return {'status': 'failed', 'message': '无法核对既有跟进，未执行新增'}
        matches = [r for r in rows if str(r.get('custId')) == customer['id'] and marker in str(r.get('trackContent', ''))]
        if len(matches) == 1 and matches[0].get('key_id'):
            return {'status': 'synced', 'remote_id': str(matches[0]['key_id']), 'message': '已核对孚盟已有本次跟进记录'}
        if matches or event['status'] in ('uncertain', 'syncing'):
            return {'status': 'uncertain', 'message': '此前写入结果未确认，请在孚盟核对，未重复新增'}
        row = dict(contract['base'])
        if any(row[k] for k in ('billCode', 'key_id', 'main_id')):
            return {'status': 'pending_configuration', 'message': '新增编号必须由孚盟生成，不能复用已有跟进编号'}
        if not customer['cId'] or not customer['ownerDeptKey'] or not customer['contId']:
            return {'status': 'pending_configuration', 'message': '客户企业标识、所属部门或联系人 ID 缺失，未猜测必填字段'}
        author = contract['authors'][username]
        timestamp = datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')
        row.update(cId=customer['cId'], custId=customer['id'], custName=customer['custName'],
                   custOwner=customer['ownerCtId'], ownerCtId=customer['ownerCtId'],
                   ownerDeptKey=customer['ownerDeptKey'], contId=customer['contId'], contName=customer['contName'],
                   createCtId=author, modifyCtId=author, createDate=timestamp, modifyDate=timestamp,
                   trackDate=timestamp, trackContent=marker+'\n营销草稿已生成（尚未发送）\n主题：'
                   +event['draft']['content']['subject']+'\n业务核实说明：'+event['confirmation'])
        if not row['trackMode'] or not row['trackStage']:
            return {'status': 'pending_configuration', 'message': '跟进方式或阶段字典未配置'}
        payload = {'moduleCode': 'NewBF004', 'optCode': 'otNew', 'bill': {'1': row}}
        session = self.session or requests.Session()
        try:
            token = self.client._get_token()
            if self.before_write:
                fresh = self.before_write()
                if not fresh or fresh['id'] != customer['id'] or fresh['ownerCtId'] != customer['ownerCtId']:
                    return {'status': 'failed', 'message': '客户归属已变化，未新增跟进'}
            response = session.post(URL, json=payload, headers={'accessToken': token},
                                    timeout=(8, 30), allow_redirects=False)
            try:
                if response.status_code != 200:
                    return {'status': 'uncertain', 'message': '孚盟写入响应异常，需核对后再处理'}
                result = response.json()
                if not isinstance(result, dict) or 'code' not in result:
                    raise ValueError()
                if str(result['code']) != '0':
                    return {'status': 'failed', 'message': '孚盟拒绝新增跟进，客户资料未修改'}
                remote_id = result.get('data')
                if not isinstance(remote_id, (str, int)) or not str(remote_id):
                    raise ValueError()
                return {'status': 'synced', 'remote_id': str(remote_id), 'message': '营销草稿跟进已同步孚盟，未发送邮件'}
            finally:
                response.close()
        except (requests.RequestException, ValueError, OSError):
            return {'status': 'uncertain', 'message': '写入结果未确认，保留草稿，先核对孚盟后再处理'}
        finally:
            if self.session is None:
                session.close()
