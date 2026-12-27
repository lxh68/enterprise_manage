"""Expose the allowlisted functions of the page pinned by the native host."""
from controlled.client import RemoteError
from .domain import PAGES, PAGE_ACTIONS


class LogisticsBridge:
    def __init__(self, client, page):
        if page not in PAGES:
            raise ValueError('物流页面未注册')
        self.client, self.page = client, page
        self.identity = (client.token, client.username)
        self.closed = False

    def close(self):
        self.closed = True

    def check_session(self):
        if self.closed or not self.identity[0] or self.identity != (self.client.token, self.client.username):
            raise PermissionError('登录状态已变化，请重新打开物流模块')

    def invoke(self, payload=None):
        try:
            self.check_session()
            if not isinstance(payload, dict) or not isinstance(payload.get('action'), str):
                raise ValueError('不支持的物流操作')
            action = payload['action']
            if action == 'info' and payload == {'action': 'info'}:
                body = {}
            elif (action in PAGE_ACTIONS.get(self.page, ()) and set(payload) == {'action', 'body'}
                  and isinstance(payload['body'], dict) and 'page' not in payload['body']):
                body = payload['body']
            else:
                raise ValueError('不支持的物流操作')
            result = self.client.call('logistics.' + action, {**body, 'page': self.page})
            self.check_session()
            return {'ok': True, 'result': result}
        except (RemoteError, PermissionError, ValueError) as error:
            return {'ok': False, 'message': str(error)[:300]}
