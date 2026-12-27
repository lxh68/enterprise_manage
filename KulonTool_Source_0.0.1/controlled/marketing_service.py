"""Authenticated marketing jobs. Credentials and company-wide CRM stay on server."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import threading
import time
import uuid

from controlled.authority import reject
from core.permissions import PermissionChecker
from modules.marketing import apollo
from modules.marketing.customer_policy import RegionScope, CompanyRegistry
from modules.marketing.providers import Credentials, ProviderError, SerperSearch, WebsiteReader
from modules.marketing.prompt_templates import PromptTemplateStore
from modules.marketing.retrieval import research_providers
from modules.marketing.service import AcquisitionService
from modules.marketing.store import MarketingStore


class MarketingBackend:
    def __init__(self, authority, credentials=None, registry_factory=None):
        self.authority = authority
        self.credentials = credentials
        self.registry_factory = registry_factory
        self.lock = threading.RLock()
        self.jobs, self.busy = {}, set()
        self.snapshot_pages = {}

    def account(self, token):
        with self.authority.lock:
            user = self.authority._account(token)
            if user.get('must_change_password') or not PermissionChecker(user).can('tab.marketing'):
                reject('forbidden', '当前账号未开放智能营销，或需要先修改密码')
            catalog = getattr(self.authority, 'module_catalog', None)
            if catalog is not None and not catalog.allowed('marketing.acquisition', user):
                reject('forbidden', '新客开发已停用或不在账号开放范围内')
            return deepcopy(user)

    def service(self, token):
        user = self.account(token)
        return self.service_for(user, lambda: self.account(token))

    def service_for(self, user, account_provider=None):
        """Build a service for an already-authorised account snapshot.

        The overnight scheduler uses this directly; browser/desktop requests keep
        re-reading the token on every scope check.
        """
        provider = account_provider or (lambda: user)
        catalog = getattr(self.authority, 'module_catalog', None)
        if catalog is not None:
            original_provider = provider
            def provider():
                if account_provider is None:
                    from core import auth
                    with self.authority.lock:
                        current = next((row for row in auth.load_users()
                                        if row['username'].casefold() == user['username'].casefold()), None)
                        if not current or not current.get('enabled'):
                            reject('forbidden', '账号已停用')
                        current = self.authority._effective(current)
                else:
                    current = original_provider()
                if not PermissionChecker(current).can('tab.marketing') or not catalog.allowed('marketing.acquisition', current):
                    reject('forbidden', '新客开发已停用或不在账号开放范围内')
                return current
            provider()
        identity = hashlib.sha256(user['username'].strip().casefold().encode()).hexdigest()
        credentials = self.credentials
        if credentials is None:
            path = Path(os.environ.get('KULONTOOL_MARKETING_KEYS') or self.authority.data/'marketing_keys.txt')
            credentials = Credentials.load(path)
        if self.registry_factory:
            registry = self.registry_factory()
        else:
            from utils.fumamx_client import FumamxClient
            from controlled import service_credentials
            from controlled.contact_email_index import shared_index
            # The contact-email index is warmed in the background; the dedup
            # check only reads its in-memory snapshot, never a per-customer call.
            registry = CompanyRegistry.from_fumamx(
                FumamxClient(service_credentials.settings()),
                contact_email_provider=shared_index(self.authority.data).emails)
        search, reader = research_providers(credentials, discovery=True)
        return AcquisitionService(MarketingStore(self.authority.data/'marketing'/identity/'acquisition.sqlite3'),
            search, reader, credentials,
            scope=RegionScope(provider), registry=registry,
            prompt_templates=PromptTemplateStore(self.authority.data/'prompt_templates.json', user['username']))

    @staticmethod
    def snapshot(service):
        from modules.marketing.auto_acquisition import PROFILE_NAME
        deleted = getattr(service.store, 'deleted_leads', None)
        return {'profiles': {name: deepcopy(profile) for name, profile in service.profiles.items()
                             if name != PROFILE_NAME},
                'leads': deepcopy(service.leads), 'apollo_available': bool(apollo.load_key()),
                'apollo_minimum_score': apollo.minimum_score(),
                'model': service.model, 'started': service.started, 'channel_stats': service.channel_stats(),
                'deleted': [row['id'] for row in deleted()] if deleted else []}

    def snapshot_page(self, name, snapshot=None, cursor=None):
        """Keep one consistent account snapshot while sending bounded response pages."""
        now = time.monotonic()
        self.snapshot_pages = {key: value for key, value in self.snapshot_pages.items()
                               if now - value['created'] < 120}
        if cursor is None:
            if len(self.snapshot_pages) >= 8:
                oldest = min(self.snapshot_pages, key=lambda key: self.snapshot_pages[key]['created'])
                self.snapshot_pages.pop(oldest)
            cursor = uuid.uuid4().hex
            self.snapshot_pages[cursor] = {'owner': name, 'created': now, 'snapshot': snapshot}
        entry = self.snapshot_pages.get(cursor)
        if not entry or entry['owner'] != name:
            reject('invalid', '获客数据已变化，请重新刷新页面')
        source = entry['snapshot']
        offset = entry.get('offset', 0)
        items = list(source['leads'].items())
        page = {}
        size = 0
        while offset < len(items) and len(page) < 20:
            key, lead = items[offset]
            row_size = len(json.dumps({key: lead}, ensure_ascii=False, allow_nan=False).encode('utf-8'))
            if page and size + row_size > 4 * 1024 * 1024:
                break
            if row_size > 20 * 1024 * 1024:
                reject('invalid', '单条客户资料过大，请联系管理员处理')
            page[key] = lead
            size += row_size
            offset += 1
        result = {'leads': deepcopy(page), 'cursor': cursor if offset < len(items) else None,
                  'total': len(items)}
        if entry.get('offset', 0) == 0:
            result.update({key: deepcopy(value) for key, value in source.items() if key != 'leads'})
        if result['cursor']:
            entry['offset'] = offset
        else:
            self.snapshot_pages.pop(cursor, None)
        return result

    def scheduler(self):
        scheduler = getattr(self.authority, '_marketing_auto', None)
        if scheduler is None:
            from controlled.marketing_auto import AutoAcquisitionScheduler
            scheduler = AutoAcquisitionScheduler(self.authority, backend=self)
            self.authority._marketing_auto = scheduler
        return scheduler

    def handle(self, operation, body, token):
        user = self.account(token)
        name = user['username'].strip().casefold()
        action = operation.removeprefix('marketing.')
        if action in ('reminder_check', 'reminder_ack'):
            if user.get('role') != 'salesperson':
                return {'due':False, 'used_today':False, 'next_check_seconds':60}
            from modules.marketing.reminders import ReminderStore
            identity = hashlib.sha256(name.encode()).hexdigest()
            reminder = ReminderStore(self.authority.data/'marketing'/identity)
            if action == 'reminder_check':
                return reminder.check()
            return reminder.acknowledge(body.get('day'),body.get('lease'))
        with self.lock:
            if action == 'auto_status':
                return self.scheduler().status(user)
            if action == 'auto_toggle':
                try:
                    return self.scheduler().toggle(user, body.get('enabled'))
                except ValueError as error:
                    reject('forbidden', str(error))
            if action == 'job':
                job = self.jobs.get(body.get('job_id'))
                if not job or job['owner'] != name:
                    reject('forbidden', '无权访问此营销任务')
                excluded = ('owner', 'service', 'snapshot') if body.get('paged') is True else ('owner', 'service')
                return deepcopy({k: v for k, v in job.items() if k not in excluded})
            if action == 'stop':
                for job in self.jobs.values():
                    if job['owner'] == name and job['status'] == 'running' and job['operation'] == 'discover':
                        job['service'].stop()
                return True
            # Prompt template management is per-account and never touches the
            # job queue: reads stay lock-free, saves re-check the account first.
            if action in ('prompt_template', 'save_prompt_template', 'reset_prompt_template'):
                store = PromptTemplateStore(self.authority.data/'prompt_templates.json', name)
                if action == 'prompt_template':
                    return store.entry('marketing_draft')
                with self.authority.lock:
                    self.account(token)
                    if action == 'save_prompt_template':
                        return store.save('marketing_draft', body.get('text'))
                    return store.reset('marketing_draft')
            if action == 'snapshot' and 'cursor' in body:
                cursor = body['cursor']
                if not isinstance(cursor, str) or len(cursor) != 32:
                    reject('invalid', '获客数据分页参数无效')
                return self.snapshot_page(name, cursor=cursor)
            if name in self.busy:
                reject('busy', '当前账号已有营销任务，请等待完成')
            service = self.service(token)
            if action == 'snapshot':
                snapshot = self.snapshot(service)
                return self.snapshot_page(name, snapshot=snapshot) if body.get('paged') is True else snapshot
            if action == 'save_profile':
                service.save_profile(body.get('profile'), body.get('original_name'))
                return {'saved': True} if body.get('paged') is True else self.snapshot(service)
            if action == 'plan':
                return service.plan(service.scope.automatic_profile(body.get('profile')), body.get('searches', 3))
            if action == 'resumable':
                return service.resumable(body.get('profile'))
            if action == 'delete':
                if body.get('id') not in service.leads:
                    reject('forbidden', '此客户不在当前账号的业务区域内或已删除')
                service.delete_lead(body['id'])
                return {'deleted': True} if body.get('paged') is True else self.snapshot(service)
            if action == 'delete_batch':
                # Same account-scoped lead store and same delete_lead routine as
                # the single delete; no CRM write, no permission or binding data.
                ids = body.get('ids')
                if (not isinstance(ids, list) or not ids or len(ids) > 50
                        or any(not isinstance(item, str) or not item for item in ids)
                        or len(set(ids)) != len(ids)):
                    reject('invalid', '批量删除的客户列表无效')
                if any(item not in service.leads for item in ids):
                    reject('forbidden', '所选客户中有客户不在当前账号的业务区域内或已删除')
                for item in ids:
                    service.delete_lead(item)
                return {'deleted': True} if body.get('paged') is True else self.snapshot(service)
            if action == 'star':
                identity, starred = body.get('id'), body.get('starred')
                if identity not in service.leads:
                    reject('forbidden', '此客户不在当前账号的业务区域内或已删除')
                if type(starred) is not bool:
                    reject('invalid', '星标状态无效')
                lead = service.leads[identity]
                lead['starred'] = starred
                service.store.save_lead(lead)
                return {'id': identity, 'starred': starred}
            if action not in ('discover', 'analyze', 'review', 'draft', 'apollo_company', 'apollo', 'apollo_email'):
                reject('forbidden', '不支持的营销操作')
            if len(self.busy) >= 4:
                reject('busy', '营销后台任务已满，请稍后重试')
            identity = body.get('id')
            if action != 'discover' and identity not in service.leads:
                reject('forbidden', '此客户不在当前账号的业务区域内')
            if action in ('apollo_company', 'apollo', 'apollo_email'):
                person_id = body.get('person_id') if action == 'apollo_email' else None
                if action == 'apollo_email' and not isinstance(person_id, str):
                    reject('invalid', '请选择一位 Apollo 联系人。')
                threshold = apollo.minimum_score()
                if action != 'apollo_company':
                    domain = apollo.check_action(service.leads[identity], threshold, person_id)
                apollo_key = apollo.load_key()
                if not apollo_key:
                    reject('invalid', 'Apollo 尚未配置，请联系管理员。')
            if action == 'analyze':
                service.leads[identity]['analysis_model'] = body.get('model', service.model)
            job_id = uuid.uuid4().hex
            job = {'owner': name, 'status': 'running', 'operation': action, 'progress': '任务已开始',
                   'service': service, 'result': None}
            self.jobs = {k: v for k, v in self.jobs.items() if v['status'] == 'running' or v['owner'] != name}
            self.jobs[job_id] = job
            self.busy.add(name)

        def run():
            try:
                self.account(token)
                before_leads = set(service.leads.keys()) if action == 'discover' else set()
                if action == 'discover':
                    service.discover(service.scope.automatic_profile(body.get('profile')), body.get('settings', {}),
                        lambda text, *_: job.update(progress=text))
                    result = {'customers': len(service.leads)}
                elif action == 'analyze':
                    result = service.analyze(identity, lambda text: job.update(progress=text))
                elif action == 'review':
                    result = service.confirm_candidate(identity, lambda text: job.update(progress=text))
                elif action == 'apollo_company':
                    service.reload()
                    lead = service.leads.get(identity)
                    if not lead:
                        raise ValueError('客户已删除或不在当前业务区域内。')
                    job.update(progress='正在查询 Apollo 企业资料')
                    result = apollo.research_company(service.store, lead, apollo_key)
                elif action in ('apollo', 'apollo_email'):
                    service.reload()
                    lead = service.leads.get(identity)
                    if not lead or apollo.check_action(lead, threshold, person_id) != domain:
                        raise ValueError('客户资料已变化，请刷新后重试。')
                    if action == 'apollo':
                        job.update(progress='正在按官网域名搜索 Apollo 联系人')
                        result = apollo.save_search(service.store, lead, domain, apollo_key)
                    else:
                        job.update(progress='正在获取所选联系人的工作邮箱')
                        result = apollo.save_email(service.store, lead, domain, person_id, apollo_key)
                else:
                    result = service.first_marketing(identity, template_id=body.get('template_id'))
                self.account(token)
                service.reload()
                try:
                    analytics = self.authority._analytics()
                    if action == 'discover':
                        for lid in sorted(set(service.leads.keys()) - before_leads):
                            analytics.record_acquisition_action(user, 'discover', service.leads[lid])
                    elif action not in ('apollo_company', 'apollo', 'apollo_email') and identity in service.leads:
                        analytics.record_acquisition_action(user, action, service.leads[identity])
                except Exception:
                    pass
                with self.lock:
                    job.update(status='done', result=result, snapshot=self.snapshot(service))
            except Exception as error:
                safe = str(error) if isinstance(error, ValueError) else '营销任务失败，已保存已有数据，请刷新后重试。'
                failure_snapshot = {}
                try:
                    self.account(token)
                    service.reload()
                    failure_snapshot = {'snapshot': self.snapshot(service)}
                except Exception:
                    pass
                with self.lock:
                    job.update(status='error', message=safe, **failure_snapshot)
            finally:
                with self.lock:
                    self.busy.discard(name)
        threading.Thread(target=run, name='marketing-'+action, daemon=True).start()
        return {'job_id': job_id}
