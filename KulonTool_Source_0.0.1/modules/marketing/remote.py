"""Desktop marketing adapter. No search/AI credentials or CRM-wide customer records."""
from copy import deepcopy
import time

from modules.marketing.customer_policy import RegionScope
from modules.marketing.local_report import LocalCustomerReport
from modules.marketing.providers import ProviderError
from modules.marketing.rules import RULE_VERSION


class RemoteMarketingService:
    live = True
    remote = True

    def __init__(self, client, directory_provider):
        self.client = client
        self.scope = RegionScope(lambda: deepcopy(client.user))
        self.report = LocalCustomerReport(client.username, directory_provider)
        self.report_path, self.report_error = None, ''
        self.registry = True
        self.refresh()

    def call(self, action, body=None):
        from controlled.client import RemoteError
        try:
            return self.client.call('marketing.'+action, body or {})
        except RemoteError as error:
            raise ProviderError(str(error)) from None

    def apply(self, snapshot):
        self.profiles, self.leads = snapshot['profiles'], snapshot['leads']
        self.analyses = {key: lead['analysis'] for key, lead in self.leads.items() if lead.get('analysis')}
        self.model, self.started = snapshot['model'], snapshot['started']
        self._channel_stats = snapshot.get('channel_stats', {})
        self.apollo_available = snapshot.get('apollo_available', False)
        self.apollo_minimum_score = snapshot.get('apollo_minimum_score', 75)
        self.deleted = list(snapshot.get('deleted', []))
        try:
            self.report_path = self.report.sync(self.leads.values(), self.client.user.get('region', '全区域'),
                                                removed=self.deleted)
            self.report_error = ''
        except (OSError, ValueError) as error:
            self.report_error = str(error)

    def refresh(self):
        snapshot = self.call('snapshot', {'paged': True})
        cursor = snapshot.pop('cursor')
        total = snapshot.pop('total')
        while cursor:
            page = self.call('snapshot', {'cursor': cursor})
            snapshot['leads'].update(page['leads'])
            cursor = page['cursor']
        if len(snapshot['leads']) != total:
            raise ProviderError('获客数据未完整加载，请刷新重试')
        self.apply(snapshot)

    def reload(self):
        # Job completion already supplied an authenticated snapshot; no network on Tk polling.
        return self.leads

    def save_profile(self, profile, original_name=None):
        self.call('save_profile', {'profile': profile, 'original_name': original_name, 'paged': True})
        self.refresh()
        return list(self.profiles)

    def plan(self, profile, searches=3):
        return self.call('plan', {'profile': profile, 'searches': searches})

    def channel_stats(self):
        return deepcopy(self._channel_stats)

    def resumable(self, profile):
        return self.call('resumable', {'profile': profile})

    def job(self, action, body, progress=lambda *_: None):
        identity = self.call(action, body)['job_id']
        last = None
        while True:
            status = self.call('job', {'job_id': identity, 'paged': True})
            if status['status'] == 'done':
                self.refresh()
                return status['result']
            if status['status'] == 'error':
                self.refresh()
                raise ProviderError(status['message'])
            if last != status.get('progress'):
                last = status.get('progress')
                progress(last or '任务运行中')
            time.sleep(1)

    def discover(self, profile, settings, progress=lambda *_: None):
        return self.job('discover', {'profile': profile, 'settings': settings}, lambda text: progress(text, 0, 0))

    def analyze(self, identity, progress=lambda *_: None):
        return self.job('analyze', {'id': identity, 'model': self.leads[identity].get('analysis_model', self.model)}, progress)

    def confirm_candidate(self, identity):
        return self.job('review', {'id': identity})

    def first_marketing(self, identity, template_id=None):
        return self.job('draft', {'id': identity, **({'template_id': template_id} if template_id is not None else {})})

    def stop(self):
        self.call('stop')

    def analysis_is_current(self, identity):
        return self.analyses.get(identity, {}).get('rules_version') == RULE_VERSION

    def can_market(self, identity):
        result = self.analyses.get(identity, {})
        try:
            self.scope.lead(result or {'decision': {'judgments': []}})
        except ValueError:
            return False
        return (self.analysis_is_current(identity) and result['decision']['grade'] != '排除'
            and result.get('registry_check', {}).get('status') == 'clear' and self.leads[identity].get('reviewed', False))
