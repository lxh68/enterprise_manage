"""Authenticated private development. CRM rows stay behind exact owner filtering."""
from copy import deepcopy
from collections import Counter
from datetime import datetime, timezone
import threading
import time
import uuid

from controlled.authority import reject
from core import auth
from core.permissions import PermissionChecker
from modules.private_development.policy import (empty_document, validate, normalize, owns,
                                                eligibility, INITIAL_BINDING_SUGGESTIONS)
from utils import json_storage as storage


def marketing_gate(customer, body):
    """Allow only catalog-approved states or an explicit audit trail for unknown/missing states."""
    value = customer.get('eligibility') or {}
    if value.get('status') == 'eligible':
        return True
    return bool(value.get('status') == 'review' and value.get('manual_allowed') is True
                and body.get('status_confirmed') is True)


class PrivateDevelopmentStore:
    def __init__(self, data):
        self.filename = data / 'private_development.json'

    def load(self):
        document = storage.load_json_data(self.filename, empty_document())
        if not getattr(document, '_json_writable', False):
            raise ValueError('私域客户归属配置不可读，请保留原件并联系维护人员')
        if 'marketing_field' not in document:
            document['marketing_field'] = empty_document()['marketing_field']
        if 'groups' not in document:
            document['groups'] = {}
        validate(document)
        return document

    def read(self):
        document = self.load()
        return {'document': dict(document), 'revision': document._json_version}

    def save(self, body, users):
        document = self.load()
        if body.get('revision', object()) != document._json_version:
            raise ValueError('归属配置已变更，请刷新后重试')
        incoming = deepcopy(body.get('document'))
        validate(incoming, {u['username'].casefold() for u in users})
        document.clear(); document.update(incoming)
        if not storage.save_json_data(self.filename, document):
            raise ValueError('保存结果未确认，请刷新核对')
        return {'revision': document._json_version}

    def remove_account(self, username):
        if not self.filename.exists():
            return
        document = self.load()
        if username in document['bindings']:
            document['bindings'].pop(username)
            if not storage.save_json_data(self.filename, document):
                raise ValueError('私域所属人绑定解除未确认，账号操作未执行')


class PrivateDevelopmentBackend:
    def __init__(self, authority, client_factory=None, snapshot_ttl=30, stale_window=600):
        self.authority = authority
        self.store = PrivateDevelopmentStore(authority.data)
        self.client_factory = client_factory
        self.fetch_lock = threading.Lock()
        self.jobs_lock = threading.Lock()
        self.jobs, self.busy = {}, set()
        self.sync_lock = threading.Lock()
        self.snapshot_ttl = snapshot_ttl
        # Snapshots younger than the stale window are served immediately while one
        # background refresh runs (stale-while-revalidate); only the first load,
        # forced loads and fully expired snapshots block on the network.
        self.stale_window = stale_window
        self.snapshot = None
        self._refresh_lock = threading.Lock()
        self._refresh_thread = None

    def account(self, token, admin=False):
        with self.authority.lock:
            user = self.authority._account(token)
            if user.get('must_change_password') or user.get('enabled') is False:
                reject('forbidden', '当前账号不可用或需要修改密码')
            if admin:
                if user.get('role') != 'admin':
                    reject('forbidden', '只有管理员可以配置孚盟所属人及营销规则')
            elif not PermissionChecker(user).can('tab.private_development'):
                reject('forbidden', '当前账号未开放私域客户开发')
            return deepcopy(user)

    def context(self, token):
        with self.authority.lock:
            user = self.account(token)
            document = self.store.load()
            owners = document['bindings'].get(user['username'].casefold(), [])
            return user, document, owners

    def client(self):
        if self.client_factory:
            return self.client_factory()
        from controlled import service_credentials
        from utils.fumamx_client import FumamxClient
        return FumamxClient(service_credentials.settings())

    def _field_code(self):
        with self.authority.lock:
            field = self.store.load()['marketing_field']
        return field['field_code'] if field['enabled'] else ''

    def fetch(self, force=False):
        """Serve customer lists stale-while-revalidate; never block the whole service.

        First loads, forced loads and snapshots older than the stale window block
        on the Fumamx network call (bounded by fetch_lock). Snapshots inside the
        window return immediately and trigger a single background refresh; a
        failed background refresh keeps the stale snapshot for the next retry.
        """
        requested = time.perf_counter()
        snapshot = self.snapshot
        if snapshot is not None and not force and snapshot['field_code'] == self._field_code():
            age = time.perf_counter() - snapshot['completed']
            if age < self.snapshot_ttl or age < self.stale_window:
                if age >= self.snapshot_ttl:
                    self._refresh_in_background()
                return deepcopy(snapshot['rows']), dict(snapshot['metadata'], cached=True,
                        age_seconds=round(time.perf_counter() - snapshot['completed'], 1),
                        stale_while_revalidate=age >= self.snapshot_ttl)
        return self._load_snapshot(requested, force)

    def _refresh_in_background(self):
        with self._refresh_lock:
            thread = self._refresh_thread
            if thread is not None and thread.is_alive():
                return

            def work():
                try:
                    self._load_snapshot(time.perf_counter(), False, clear_on_error=False)
                except Exception:
                    pass  # Keep serving the stale snapshot; the next request retries.
                finally:
                    with self._refresh_lock:
                        if self._refresh_thread is threading.current_thread():
                            self._refresh_thread = None
            self._refresh_thread = threading.Thread(target=work, daemon=True, name='fumamx-swr-refresh')
            self._refresh_thread.start()

    def _load_snapshot(self, requested, force, clear_on_error=True):
        # Network work does not hold the authority lock or expose raw company rows to a desktop.
        if not self.fetch_lock.acquire(timeout=40):
            reject('busy', '孚盟客户读取正在进行，请稍后重试')
        try:
            field_code = self._field_code()
            snapshot = self.snapshot
            if (snapshot and snapshot['field_code'] == field_code
                    and time.perf_counter()-snapshot['completed'] < self.snapshot_ttl
                    and (not force or snapshot['completed'] >= requested)):
                return deepcopy(snapshot['rows']), dict(snapshot['metadata'], cached=True,
                        age_seconds=round(time.perf_counter()-snapshot['completed'], 1))
            client = self.client()
            from utils.fumamx_client import CUSTOMER_MODULE
            rows, message = client.list_records(CUSTOMER_MODULE, respect_rights=True, page_size=500)
            if rows is None:
                raise ValueError('孚盟客户读取失败：'+str(message))
            if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
                raise ValueError('孚盟客户列表格式异常，未使用不完整数据')
            rows = [normalize(row, field_code) for row in rows]
            metadata = {'read_at': datetime.now(timezone.utc).isoformat(), 'cached': False, 'age_seconds': 0,
                        'ttl_seconds': self.snapshot_ttl, 'load_seconds': round(time.perf_counter()-requested, 3)}
            self.snapshot = {'rows': rows, 'metadata': metadata, 'completed': time.perf_counter(), 'field_code': field_code}
            return deepcopy(rows), metadata
        except BaseException:
            if clear_on_error:
                self.snapshot = None
            raise
        finally:
            self.fetch_lock.release()

    def fetch_detail(self, identity):
        if not isinstance(identity, str) or not identity or len(identity) > 128:
            raise ValueError('客户标识无效')
        # The vendor's detail endpoint failed live verification. Keep the proven fresh
        # list path for critical ownership/state checks instead of trusting cached data.
        rows, _ = self.fetch(force=True)
        return [r for r in rows if r['id'] == identity]

    def handle(self, operation, body, token):
        action = operation.removeprefix('private_development.')
        if action in ('filters', 'save_filters'):
            from modules.private_development.store import ResearchStore
            from modules.private_development.filters import account_region, regional_filters
            user, _, _ = self.context(token)
            store = ResearchStore(self.authority.data, user['username'])
            scope = account_region(user)
            if action == 'save_filters' and 'filters' not in body:
                raise ValueError('缺少筛选条件')
            if action == 'save_filters':
                result = store.filter_preferences(regional_filters(body['filters'], scope, strict=True))
            else:
                result = regional_filters(store.filter_preferences(), scope)
            self.account(token)
            return {'filters': result, 'region_scope': scope}
        if action in ('prompt_template', 'save_prompt_template', 'reset_prompt_template'):
            # Per-account draft prompt; reads stay outside the writer gate,
            # saves re-check the account under the authority lock.
            from modules.marketing.prompt_templates import PromptTemplateStore
            user, _, _ = self.context(token)
            store = PromptTemplateStore(self.authority.data/'prompt_templates.json', user['username'])
            if action == 'prompt_template':
                result = store.entry('private_draft')
                self.account(token)
                return result
            with self.authority.lock:
                self.account(token)
                if action == 'save_prompt_template':
                    return store.save('private_draft', body.get('text'))
                return store.reset('private_draft')
        if action in ('analyze', 'confirm', 'draft', 'job', 'stop', 'research', 'sync'):
            return self.research_action(action, body, token)
        if action in ('config', 'save_config', 'catalog'):
            self.account(token, admin=True)
            if action == 'catalog':
                rows, metadata = self.fetch(force=True)
                self.account(token, admin=True)
                result = {}
                for field in ('ownerCtId', 'custState', 'custStage', 'seasFlag'):
                    counts = Counter((r[field], r['labels'].get(field, r[field])) for r in rows)
                    result[field] = [{'value': k[0], 'label': k[1], 'count': v} for k, v in sorted(counts.items())]
                return {'fields': result, 'read_at': metadata['read_at'],
                        'source': '孚盟客户列表实际值；缺少的字典项不代表不存在'}
            with self.authority.lock:
                self.account(token, admin=True)
                users = auth.load_users()
                if action == 'save_config':
                    return self.store.save(body, users)
                return dict(self.store.read(), users=[{'username': u['username'],
                    'display_name': u.get('display_name', ''), 'enabled': u.get('enabled', True)} for u in users],
                    suggestions=deepcopy(INITIAL_BINDING_SUGGESTIONS))
        if action not in ('customers', 'detail'):
            reject('invalid', '不支持的私域客户操作')
        user, document, owners = self.context(token)
        if not owners:
            return {'rows': [], 'total': 0, 'bound': False, 'owners': [], 'summary': {},
                    'message': '尚未绑定孚盟所属人，请联系管理员配置'}
        limit, offset = body.get('limit', 100), body.get('offset', 0)
        query, status = body.get('query', ''), body.get('status', '')
        if (type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or not 0 <= offset <= 50000
                or not isinstance(query, str) or len(query) > 200
                or status not in ('', 'candidates', 'eligible', 'active', 'blocked', 'review', 'excluded')):
            raise ValueError('客户筛选或分页参数无效')
        if type(body.get('force_refresh', False)) is not bool:
            raise ValueError('刷新参数无效')
        from modules.private_development.filters import evaluate_filters, facets, describe, account_region, regional_filters
        filters = regional_filters(body.get('filters'), account_region(user), strict=True)
        view = body.get('view', 'matched')
        if view not in ('matched', 'unmatched', 'all'):
            raise ValueError('筛选结果视图无效')
        if action == 'detail':
            rows = self.fetch_detail(body.get('customer_id'))
            metadata = {'read_at': datetime.now(timezone.utc).isoformat(), 'cached': False}
        else:
            rows, metadata = self.fetch(force=body.get('force_refresh', False))
        # Re-read identity, permissions and bindings after every remote read. Transfers cannot race this snapshot.
        with self.authority.lock:
            current, fresh, current_owners = self.context(token)
            if (current['username'] != user['username'] or fresh._json_version != document._json_version
                    or current_owners != owners):
                reject('changed', '账号归属或规则已变更，请刷新后重试')
            rows = [r for r in rows if r['id'] and owns(r, owners)]
            seen = set()
            unique = []
            for row in rows:
                if row['id'] in seen:
                    raise ValueError('客户标识重复，停止返回以避免混淆归属')
                seen.add(row['id'])
                row['eligibility'] = eligibility(row, fresh['rules'], marketing_field=fresh['marketing_field'])
                unique.append(row)
            if action == 'detail':
                customer = next((r for r in unique if r['id'] == body.get('customer_id')), None)
                if customer is None:
                    reject('forbidden', '客户不存在或已不属于当前业务员')
                return {'customer': customer, 'read_at': metadata['read_at']}
            summary = dict(Counter(r['eligibility']['status'] for r in unique))
            options = facets(unique)
            scope = account_region(current)
            filters = regional_filters(filters, scope, strict=True)
            for row in unique:
                row['screening'] = evaluate_filters(row, filters, status, query)
            matched = sum(r['screening']['matched'] for r in unique)
            screening_summary = {'owned': len(unique), 'matched': matched, 'unmatched': len(unique)-matched,
                                 'pending': sum(r['screening']['matched'] and r['screening'].get('pending', False) for r in unique),
                                 'reasons': dict(Counter(reason for r in unique for reason in r['screening']['reasons'] if reason.startswith('不符合：')))}
            if view != 'all':
                unique = [r for r in unique if r['screening']['matched'] == (view == 'matched')]
            conditions = describe(filters, options, status, query)
            conditions.insert(1, '客户范围：仅管理员绑定的孚盟所属人（ownerCtId）；账号区域仅作展示，不额外排除客户')
            conditions.append(f"近期业务核实窗口：{fresh['rules']['recent_days']} 天；创建时间不直接等同正在交易")
            conditions.append('客户状态：孚盟“线索、意向、成交”自动允许继续；未填写或未知状态人工核实')
            conditions.append('客户阶段：孚盟“洽谈客户”自动视为正在交易；其他阶段不单独拦截')
            for field in ('active_states', 'active_stages', 'blocked_states', 'blocked_stages'):
                raw = 'custStage' if field.endswith('stages') else 'custState'
                labels = {r['value']: r['label'] for r in options.get(raw, [])}
                title = {'active_states':'额外交易中状态', 'active_stages':'额外交易中阶段', 'blocked_states':'禁止营销状态',
                         'blocked_stages':'禁止营销阶段'}[field]
                conditions.append(title+'：'+('、'.join(labels.get(v,v) for v in fresh['rules'][field]) or '未配置，未知项待核实'))
            return {'rows': unique[offset:offset+limit], 'total': len(unique), 'bound': True,
                    'owners': list(owners), 'summary': summary,
                    'filter_options': options, 'filter_conditions': conditions, 'screening_summary': screening_summary, 'region_scope': scope,
                    'read_at': metadata['read_at'], 'snapshot': metadata,
                    'message': '按孚盟所属人精确筛选；状态为初筛，尚未接入订单／商机实时状态核验。'
                               +('使用 '+str(metadata['age_seconds'])+' 秒前的客户快照（最多 30 秒）。' if metadata['cached'] else '已读取孚盟最新客户快照。')}

    def research_action(self, action, body, token):
        from modules.private_development.store import ResearchStore, research_inputs, research_matches
        from modules.private_development.campaign import campaign_options
        user, document, owners = self.context(token)
        name = user['username'].casefold()
        if action in ('job', 'stop'):
            with self.jobs_lock:
                job = self.jobs.get(body.get('job_id'))
                if not job or job['owner'] != name or job['owner_id'] not in owners:
                    reject('forbidden', '任务不属于当前账号或所属人绑定已变更')
                if job['revision'] != document._json_version:
                    reject('changed', '所属人绑定或营销规则已变更，请刷新客户')
                if action == 'stop':
                    if job.get('operation') == 'sync':
                        reject('invalid', '孚盟同步正在进行，请等待结果；中断无法撤回已提交的请求')
                    job['cancel'].set()
                    return {'stopping': True}
                return deepcopy({k: v for k, v in job.items() if k not in ('owner', 'cancel', 'revision', 'owner_id')})
        detail = self.handle('private_development.detail', {'customer_id': body.get('customer_id')}, token)
        customer = detail.get('customer')
        if customer is None:
            reject('forbidden', '尚未绑定所属人，不能分析客户')
        store = ResearchStore(self.authority.data, name)
        if action == 'research':
            return {'analysis': store.analysis(customer), 'events': store.events(customer)}
        if action == 'sync':
            if not PermissionChecker(user).can('tab.email'):
                reject('forbidden', '当前账号未开放邮件生成器')
            store.event(customer, body.get('event_id'))
        confirmation_id = None
        analysis = None
        if action in ('confirm', 'draft'):
            if not PermissionChecker(user).can('tab.email'):
                reject('forbidden', '当前账号未开放邮件生成器')
            if not marketing_gate(customer, body):
                reject('forbidden', '当前客户未通过营销初筛：'+customer['eligibility']['reason'])
            if body.get('confirmed') is not True or not isinstance(body.get('confirmation'), str) or not 3 <= len(body['confirmation']) <= 1000:
                reject('private_confirmation_required', '请确认已核实当前无进行中的交易，并填写核实说明')
            analysis = store.analysis(customer)
            if not analysis:
                reject('private_analysis_required', '客户资料已变化或没有有效分析，请重新分析')
            if campaign_options(body.get('campaign')) != campaign_options(analysis.get('campaign')):
                reject('private_campaign_changed', '营销方向或分析依据已变化，请重新生成分析概览和邮件建议')
            confirmation_id = body.get('confirmation_id')
            if confirmation_id is not None or action == 'confirm':
                if not isinstance(confirmation_id, str) or len(confirmation_id) != 36:
                    reject('private_confirmation_invalid', '人工确认编号无效，请关闭弹窗后重新确认')
                manual_verification = {
                    'status_confirmed': body.get('status_confirmed') is True,
                    'website_confirmed': body.get('website_confirmed') is True,
                    'website_status': body.get('website_status'),
                }
                try:
                    saved = self.authority._analytics().record_private_dev_action(
                        user, 'confirm', customer, {'manual_verification': manual_verification},
                        event_id=confirmation_id,
                    )
                except Exception:
                    saved = False
                if action == 'confirm':
                    if not saved:
                        reject('storage', '人工确认暂未保存，请重试')
                    return {'confirmed': True}
        campaign = campaign_options(body.get('campaign')) if action == 'analyze' else None
        from modules.marketing.providers import Credentials, SerperSearch, WebsiteReader, AIClient, DEFAULT_MODEL
        from modules.private_development.research import CustomerResearch
        from pathlib import Path
        import os
        researcher = None
        if action != 'sync':
            credentials = Credentials.load(Path(os.environ.get('KULONTOOL_MARKETING_KEYS') or self.authority.data/'marketing_keys.txt'))
            from modules.marketing.retrieval import research_providers
            from modules.marketing.prompt_templates import PromptTemplateStore
            search, reader = research_providers(credentials)
            researcher = CustomerResearch(search, reader, AIClient(credentials, DEFAULT_MODEL),
                prompt_templates=PromptTemplateStore(self.authority.data/'prompt_templates.json', name))
        with self.jobs_lock:
            if name in self.busy or len(self.busy) >= 4:
                reject('busy', '当前账号或后台已有研究任务，请稍后重试')
            self.jobs = {k: v for k, v in self.jobs.items() if v['status'] == 'running' or v['owner'] != name}
            identity = uuid.uuid4().hex
            cancel = threading.Event()
            job = {'id': identity, 'owner': name, 'owner_id': customer['ownerCtId'], 'revision': document._json_version,
                   'status': 'running', 'operation': action, 'progress': '任务已开始', 'result': None, 'cancel': cancel}
            self.jobs[identity] = job; self.busy.add(name)

        def run():
            try:
                if action == 'sync':
                    result = self.sync_event(customer, body['event_id'], store, name, token)
                    self.account(token)
                    try:
                        self.authority._analytics().record_private_dev_action(
                            user, 'sync', customer, result, store_event_id=str(body.get('event_id') or ''),
                        )
                    except Exception:
                        pass
                    with self.jobs_lock:
                        job.update(status='done', result=result, progress='同步处理完成')
                    return
                if action == 'analyze':
                    result = researcher.analyze(customer, lambda text: job.update(progress=text), cancel,
                                                 campaign=campaign, previous=store.analysis(customer))
                else:
                    result = researcher.draft(customer, analysis, template_id=body.get('template_id'),
                                              website_confirmed=body.get('website_confirmed') is True,
                                              website_status=body.get('website_status'),
                                              progress=lambda text: job.update(progress=text))
                if cancel.is_set():
                    raise ValueError('任务已停止，未采用结果')
                fresh = self.handle('private_development.detail', {'customer_id': customer['id']}, token).get('customer')
                fresh_user, fresh_document, _ = self.context(token)
                if action == 'draft' and not PermissionChecker(fresh_user).can('tab.email'):
                    reject('forbidden', '邮件权限已变更，未采用草稿')
                if action == 'draft' and fresh and not marketing_gate(fresh, body):
                    reject('forbidden', '客户最新状态不适合营销，未采用草稿：'+fresh['eligibility']['reason'])
                evidence = result if action == 'analyze' else analysis
                if (not fresh or fresh['ownerCtId'] != customer['ownerCtId']
                        or fresh.get('delState') != customer.get('delState')
                        or not research_matches(research_inputs(customer), fresh, evidence)
                        or fresh_document._json_version != document._json_version):
                    raise ValueError('客户归属、状态或资料已变化，未采用本次结果，请刷新')
                if action == 'draft' and any(fresh.get(key) != customer.get(key) for key in (
                        'custState', 'custStage', 'quotationCreateDate', 'businessCreateDate', 'orderCreateDate',
                        'marketing_value', 'mailAddress', 'contName')):
                    raise ValueError('交易状态或联系人资料已变化，请刷新后重新确认')
                if action == 'analyze':
                    store.save_analysis(fresh, result)
                    try:
                        self.authority._analytics().record_private_dev_action(fresh_user, 'analyze', fresh, result)
                    except Exception:
                        pass
                else:
                    result['manual_verification'] = {
                        'status_confirmed': body.get('status_confirmed') is True,
                        'website_confirmed': body.get('website_confirmed') is True,
                        'website_status': body.get('website_status'),
                    }
                    result['event_id'] = store.create_event(customer, result, body['confirmation'])
                    synced = self.sync_event(customer, result['event_id'], store, name, token)
                    result['sync_status'], result['sync_message'] = synced['status'], synced['message']
                    try:
                        self.authority._analytics().record_private_dev_action(
                            fresh_user, 'draft', fresh, result, store_event_id=str(result.get('event_id') or ''),
                            event_id=confirmation_id or '',
                        )
                    except Exception:
                        pass
                with self.jobs_lock:
                    job.update(status='done', result=result, progress='已完成')
            except Exception as error:
                safe = str(error) if isinstance(error, ValueError) else '客户研究暂时失败，请稍后重试'
                with self.jobs_lock:
                    job.update(status='error', message=safe)
            finally:
                with self.jobs_lock:
                    self.busy.discard(name)
        threading.Thread(target=run, name='private-development-'+action, daemon=True).start()
        return {'job_id': identity}

    def sync_event(self, customer, identity, store, name, token):
        from modules.private_development.followup import FollowupGateway
        if not self.sync_lock.acquire(blocking=False):
            return {'status': 'pending_configuration', 'message': '其他跟进正在同步，请稍后重试'}
        try:
            user, document, owners = self.context(token)
            if customer['ownerCtId'] not in owners:
                reject('forbidden', '客户归属绑定已变更')
            event = store.event(customer, identity)
            if self.client_factory:
                client = self.client_factory()
            else:
                from controlled import service_credentials
                from utils.fumamx_client import FumamxClient
                client = FumamxClient(service_credentials.settings())
            def read_current():
                _, current_document, _ = self.context(token)
                if current_document._json_version != document._json_version:
                    raise ValueError('营销规则或所属人绑定已变化，请刷新')
                return self.handle('private_development.detail', {'customer_id': customer['id']}, token).get('customer')
            gateway = FollowupGateway(client, self.authority.data/'private_followup_contract.json', before_write=read_current)
            if event['status'] == 'synced':
                result = {'status': 'synced', 'message': '本次草稿跟进已同步，未重复新增'}
            else:
                store.event_status(identity, 'syncing')
                try:
                    result = gateway.sync(customer, identity, event, name)
                except Exception:
                    result = {'status': 'uncertain', 'message': '跟进同步结果未确认，请先在孚盟核对'}
                store.event_status(identity, result['status'], result.get('remote_id', ''))
            return {'status': 'synced' if result['status'] == 'synced' else 'pending',
                    'followup_status': result['status'], 'message': result['message']}
        finally:
            self.sync_lock.release()
