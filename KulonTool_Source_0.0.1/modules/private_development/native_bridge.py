"""Fixed native RPC surface for the private customer web UI. No credentials in JS."""
from copy import deepcopy
import json
import threading
from uuid import uuid4

from controlled.client import RemoteError
from modules.marketing.profiles import OPTIONS
from modules.marketing.template_selection import template_options
from .filters import PROFILE_FIELDS, validate_filters
from .campaign import OBJECTIVES, EVIDENCE


class NativePrivateBridge:
    CONFIRMATION_ERRORS = {
        'private_confirmation_required': '请确认已核实当前无进行中的交易，并填写核实说明。',
        'private_analysis_required': '客户资料已变化或没有有效分析，请重新分析。',
        'private_campaign_changed': '营销方向或分析依据已变化，请重新生成分析概览和邮件建议。',
        'private_confirmation_invalid': '人工确认编号无效，请关闭弹窗后重新确认。',
        'storage': '人工确认暂未保存，请稍后重试。',
    }

    ACTIONS = {
        'customers': {'offset', 'limit', 'force_refresh', 'query'},
        'save_filters': {'filters'}, 'research': {'customer_id'},
        'analyze': {'customer_id', 'campaign'},
        'draft': {'customer_id', 'campaign', 'confirmed', 'confirmation', 'template_id',
                  'confirmation_id', 'status_confirmed', 'website_confirmed', 'website_status'},
        'confirm': {'customer_id', 'campaign', 'confirmed', 'confirmation', 'confirmation_id',
                    'status_confirmed', 'website_confirmed', 'website_status'},
        'job': {'job_id'}, 'stop': {'job_id'}, 'sync': {'customer_id', 'event_id'},
        'prompt_template': set(), 'save_prompt_template': {'text'}, 'reset_prompt_template': set(),
        'config': set(), 'catalog': set(), 'save_config': {'document', 'revision'},
    }

    def __init__(self, client, user, *, output_directory='', open_email=None, email_available=True):
        self.client, self.user = client, deepcopy(user)
        self.identity = (client.token, client.username)
        self.directory, self.open_email = output_directory, open_email
        self.email_available = email_available
        self.closed = threading.Event()
        self.lock = threading.RLock()
        self.drafts, self.jobs = {}, {}

    def close(self):
        self.closed.set()
        with self.lock:
            self.drafts.clear()
            self.jobs.clear()

    def check(self):
        if self.closed.is_set() or not self.identity[0] or self.identity != (self.client.token, self.client.username):
            raise PermissionError('session changed')

    def call(self, action, data):
        self.check()
        result = self.client.call('private_development.' + action, data)
        self.check()
        return result

    def invoke(self, payload=None):
        action = None
        try:
            self.check()
            if not isinstance(payload, dict):
                raise ValueError('请选择有效操作')
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False)
            if len(raw.encode('utf-8')) > 128 * 1024 or set(payload) != {'action', 'data'}:
                raise ValueError('请求格式或长度无效')
            request = json.loads(raw)
            action, data = request['action'], request['data']
            if not isinstance(data, dict):
                raise ValueError('请求格式无效')
            if action == 'bootstrap' and not data:
                result = self.call('filters', {})
                result.update(titles=PROFILE_FIELDS, options=OPTIONS, objectives=OBJECTIVES, evidence=EVIDENCE, templates=template_options(),
                              email_available=self.email_available, is_admin=self.user.get('role') == 'admin',
                              display_name=self.user.get('display_name') or self.user.get('username', ''))
            elif action == 'clear_filters' and not data:
                result = self.call('save_filters', {'filters': validate_filters()})
            elif action == 'open_email' and set(data) == {'draft_key'}:
                with self.lock:
                    draft = self.drafts.get(data['draft_key'])
                if not draft or not self.email_available or self.open_email is None:
                    raise ValueError('邮件草稿已失效，请重新生成')
                # Fresh server authorization before posting a host UI event.
                self.call('filters', {})
                from modules.marketing.search_terms import country_en
                if draft.get('market'):
                    # The email is English: never hand a Chinese CRM label over.
                    draft['market'] = country_en(draft['market'])
                self.open_email(deepcopy(draft), self.identity)
                with self.lock:
                    self.drafts.pop(data['draft_key'], None)
                result = {'queued': True}
            elif action in self.ACTIONS and set(data) <= self.ACTIONS[action]:
                if action in ('config', 'catalog', 'save_config') and self.user.get('role') != 'admin':
                    raise PermissionError('admin required')
                if action == 'customers':
                    # The browser cannot supply identity, owner IDs, region or a hidden status filter.
                    saved = self.call('filters', {})
                    data.update(status='', view='matched', filters=saved['filters'])
                    result = self.call(action, data)
                    from .campaign import recommend_objective
                    for row in result.get('rows', []):
                        row['campaign_recommendation'] = recommend_objective(row)
                    if self.directory and result.get('bound'):
                        from .local_report import PrivateCustomerReport
                        try:
                            with self.lock:
                                self.check()
                                path = PrivateCustomerReport(self.identity[1]).sync(self.directory, result['rows'])
                            result['report_path'] = str(path)
                        except (OSError, ValueError):
                            result['report_error'] = '本地统计表未更新，请关闭表格并检查个人保存位置后刷新重试。'
                else:
                    result = self.call(action, data)
                if action in ('draft', 'analyze', 'sync'):
                    with self.lock:
                        self.jobs[result['job_id']] = action
                if action == 'job' and result.get('status') == 'done':
                    with self.lock:
                        operation = self.jobs.get(data.get('job_id'))
                        if operation == 'draft':
                            draft = deepcopy(result['result'])
                            key = uuid4().hex
                            # Bound the handoff cache even if the user repeatedly previews drafts.
                            self.drafts.clear()
                            self.drafts[key] = draft
                            result = deepcopy(result)
                            result['result']['draft_key'] = key
            else:
                raise ValueError('此操作未开放')
            self.check()
            return {'ok': True, 'result': result}
        except Exception as error:
            code = getattr(error, 'code', '')
            if action in ('confirm', 'draft') and code in self.CONFIRMATION_ERRORS:
                message = self.CONFIRMATION_ERRORS[code]
            elif isinstance(error, PermissionError) or code in ('unauthorized', 'permissions_changed', 'forbidden'):
                message = '当前登录或权限已变化，请在设置中刷新页面；登录过期时需重新登录。'
            elif code == 'busy':
                return {'ok': False, 'error': {'code': 'busy', 'message': '后台繁忙，请稍后重试。若已开始分析，可查看已保存的概览。'}}
            elif isinstance(error, ValueError):
                message = str(error)[:300]
            elif isinstance(error, RemoteError):
                # Transport and remote-service failures (无法访问受控数据服务、
                # 服务器证书校验失败、服务端 reject 文案) carry curated, user-safe
                # messages; surface them instead of hiding the real cause.
                message = (str(error).strip() or '操作暂未完成，请稍后重试；若仍失败，请联系管理员。')[:300]
            else:
                message = '操作暂未完成，请稍后重试；若仍失败，请联系管理员。'
            return {'ok': False, 'error': {'message': message}}
