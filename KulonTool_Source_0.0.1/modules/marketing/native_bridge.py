"""Narrow desktop RPC adapter for the embedded acquisition workbench."""
from copy import deepcopy
import json
import threading
from uuid import uuid4

from controlled.client import RemoteError
from .profiles import DEFAULT_PROFILE, OPTIONS, REGION_COUNTRIES, TITLES
from .remote import RemoteMarketingService
from .report_details import contact_details, email_advice
from .providers import MODELS, ProviderError
from .discovery import CHANNELS
from .template_selection import template_options


class NativeMarketingBridge:
    ACTIONS = {'bootstrap': set(), 'refresh': set(), 'save_profile': {'profile', 'original_name'},
               'plan': {'profile', 'searches'}, 'resumable': {'profile'},
               'discover': {'profile', 'settings'}, 'analyze': {'id', 'model'},
               'review': {'id'}, 'apollo_company': {'id'}, 'apollo': {'id'}, 'apollo_email': {'id', 'person_id'}, 'draft': {'id', 'template_id'}, 'job': {'job_id'}, 'stop': set(),
               'open_email': {'draft_key'}, 'delete': {'id'}, 'delete_batch': {'ids'},
               'star': {'id', 'starred'}, 'page': {'cursor'},
               'prompt_template': set(), 'save_prompt_template': {'text'},
               'reset_prompt_template': set(),
               'auto_status': set(), 'auto_toggle': {'enabled'}}

    def __init__(self, client, directory_provider, *, open_email=None, email_available=True):
        self.client = client
        self.identity = (client.token, client.username)
        self.directory_provider = directory_provider
        self.open_email, self.email_available = open_email, email_available
        self.service = None
        self.closed = threading.Event()
        self.lock = threading.RLock()
        self.jobs, self.drafts, self.completed = {}, {}, {}
        self.ui_pages = None

    def check(self):
        if self.closed.is_set() or not self.identity[0] or self.identity != (self.client.token, self.client.username):
            raise PermissionError('登录状态已变化，请重新打开新客开发。')

    def close(self):
        self.closed.set()
        with self.lock:
            self.drafts.clear()
            self.completed.clear()
            self.ui_pages = None

    def call(self, action, data=None):
        self.check()
        result = self.service.call(action, data)
        self.check()
        return result

    def snapshot(self):
        service = self.service
        rows = []
        for lead in service.leads.values():
            row = deepcopy(lead)
            row.update(can_market=service.can_market(row['id']),
                       analysis_current=service.analysis_is_current(row['id']),
                       contact_details=contact_details(row, live=True))
            if row.get('analysis'):
                row['email_advice'] = email_advice(row['analysis'])
            rows.append(row)
        return dict(profiles=service.profiles, rows=rows, model=service.model,
                    channel_stats=service.channel_stats(), apollo_available=service.apollo_available, apollo_minimum_score=service.apollo_minimum_score,
                    report_path=str(service.report_path or ''),
                    report_error=service.report_error)

    def paged_snapshot(self):
        snapshot = self.snapshot()
        cursor = uuid4().hex
        self.ui_pages = {'cursor': cursor, 'rows': snapshot.pop('rows'), 'offset': 0}
        return {**snapshot, **self.ui_page(cursor)}

    def ui_page(self, cursor):
        pages = self.ui_pages
        if not pages or cursor != pages['cursor']:
            raise ValueError('客户列表加载已失效，请刷新重试')
        rows = pages['rows']
        offset = pages['offset']
        result = []
        size = 0
        while offset < len(rows) and len(result) < 20:
            row = rows[offset]
            row_size = len(json.dumps(row, ensure_ascii=False, allow_nan=False).encode('utf-8'))
            if result and size + row_size > 4 * 1024 * 1024:
                break
            if row_size > 8 * 1024 * 1024:
                raise ValueError('单条客户资料过大，请联系管理员处理')
            result.append(row)
            size += row_size
            offset += 1
        pages['offset'] = offset
        next_cursor = cursor if offset < len(rows) else None
        if next_cursor is None:
            self.ui_pages = None
        return {'rows': result, 'page_cursor': next_cursor}

    def invoke(self, payload=None):
        try:
            self.check()
            if not isinstance(payload, dict) or set(payload) != {'action', 'data'}:
                raise ValueError('请求格式无效')
            if len(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()) > 128 * 1024:
                raise ValueError('请求内容过长')
            action, data = payload['action'], deepcopy(payload['data'])
            if not isinstance(action, str) or action not in self.ACTIONS or not isinstance(data, dict):
                raise ValueError('此操作或参数未开放')
            if set(data) != self.ACTIONS[action] and not (action == 'draft' and set(data) == {'id'}):
                raise ValueError('此操作或参数未开放')
            with self.lock:
                self.check()
                if self.service is None:
                    self.service = RemoteMarketingService(self.client, self.directory_provider)
                    self.check()
                if action == 'page':
                    result = self.ui_page(data['cursor'])
                elif action in ('bootstrap', 'refresh'):
                    if action == 'refresh' or getattr(self, 'bootstrapped', False):
                        self.service.refresh()
                    result = self.paged_snapshot()
                    if action == 'bootstrap':
                        result.update(options=OPTIONS, titles=TITLES, models=MODELS, channels=CHANNELS, templates=template_options(),
                            # The target-country dropdown cascades from the chosen regions.
                            region_countries={region: [code for code, _ in rows]
                                              for region, rows in REGION_COUNTRIES.items()},
                            default_profile=self.service.scope.automatic_profile(DEFAULT_PROFILE),
                            email_available=self.email_available,
                            auto=self.call('auto_status'),
                            region=self.client.user.get('region', '全区域'))
                        self.bootstrapped = True
                elif action in ('auto_status', 'auto_toggle', 'prompt_template', 'save_prompt_template',
                                'reset_prompt_template'):
                    result = self.call(action, data)
                elif action in ('save_profile', 'delete', 'delete_batch'):
                    if action == 'delete':
                        if not (self.service.leads.get(data['id']) or {}).get('analysis'):
                            raise ValueError('仅可删除已分析的客户')
                    elif action == 'delete_batch':
                        ids = data['ids']
                        if (not isinstance(ids, list) or not ids or len(ids) > 50
                                or any(not isinstance(item, str) or not item for item in ids)
                                or len(set(ids)) != len(ids)):
                            raise ValueError('批量删除的客户列表无效')
                        for item in ids:
                            row = self.service.leads.get(item)
                            if row is None:
                                raise ValueError('所选客户中有客户不在当前账号的业务区域内或已删除')
                            if not row.get('analysis'):
                                raise ValueError('仅可删除已分析的客户')
                    self.call(action, {**data, 'paged': True})
                    self.service.refresh()
                    if action in ('delete', 'delete_batch'):
                        self.drafts.clear()
                    result = self.paged_snapshot()
                elif action == 'star':
                    result = self.call('star', data)
                    self.service.leads[data['id']]['starred'] = result['starred']
                elif action == 'open_email':
                    draft = self.drafts.get(data['draft_key'])
                    if not draft or not self.email_available or self.open_email is None:
                        raise ValueError('草稿已失效或当前账号未开放邮件生成器')
                    self.service.refresh()  # Fresh authorization before the native UI handoff.
                    from modules.marketing.search_terms import country_en
                    if draft.get('market'):
                        # The email is English: never hand a Chinese CRM label over.
                        draft['market'] = country_en(draft['market'])
                    self.open_email(deepcopy(draft), self.identity)
                    self.drafts.pop(data['draft_key'], None)
                    result = {'queued': True}
                elif action == 'job':
                    job_id = data['job_id']
                    if job_id not in self.jobs:
                        raise ValueError('任务已失效，请刷新后重试')
                    result = self.call(action, {**data, 'paged': True})
                    if result['status'] == 'error':
                        self.service.refresh()
                        result = dict(status='error', message=result['message'], snapshot=self.paged_snapshot())
                    if result['status'] == 'done':
                        if job_id not in self.completed:
                            self.service.refresh()
                            extra = {'snapshot': self.paged_snapshot()}
                            if self.jobs[job_id] == 'draft':
                                key = uuid4().hex
                                self.drafts.clear()
                                self.drafts[key] = deepcopy(result['result'])
                                extra['draft_key'] = key
                            self.completed[job_id] = extra
                        result = dict(status='done', **self.completed[job_id])
                else:
                    if action == 'draft' and not self.service.analyses.get(data['id']):
                        # Only a missing analysis blocks; verification results are
                        # reported as notes so the editor always opens.
                        raise ValueError('请先完成客户分析，再生成首次营销草稿。')
                    result = self.call(action, data)
                    if action in ('discover', 'analyze', 'review', 'draft', 'apollo_company', 'apollo', 'apollo_email'):
                        self.jobs = {result['job_id']: action}
                        self.completed.clear()
                        self.drafts.clear()
                self.check()
                return {'ok': True, 'result': deepcopy(result)}
        except Exception as error:
            # ValueError/ProviderError carry curated user messages; RemoteError
            # (transport failure or remote reject) likewise. Surface the real
            # cause instead of hiding every failure behind one generic line.
            if isinstance(error, (ValueError, PermissionError, ProviderError, RemoteError)):
                message = (str(error).strip() or '操作暂未完成，请重试；若持续失败，请联系管理员。')[:300]
            else:
                message = '操作暂未完成，请重试；若持续失败，请联系管理员。'
            return {'ok': False, 'error': {'message': message}}
