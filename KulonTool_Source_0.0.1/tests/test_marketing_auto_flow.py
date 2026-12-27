# -*- coding: utf-8 -*-
"""End-to-end overnight run with the real acquisition service and fake providers."""
from copy import deepcopy
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from modules.marketing import auto_acquisition as policy
from modules.marketing.customer_policy import CompanyRegistry, RegionScope
from modules.marketing.providers import Credentials
from modules.marketing.service import AcquisitionService
from modules.marketing.store import MarketingStore

TEXT = ('Fictional Fixture Automation GmbH is based in Germany. We manufacture industrial control panels, '
        'automation production lines and DIN rail systems. Our team has 80 employees. Contact fixture@example.test. ')


def analysis(profile):
    from modules.marketing.rules import conditions
    judgments = []
    for rule in conditions(profile):
        judgments.append({'id': rule['id'], 'status': '不符合' if rule['kind'] == 'exclude' else '符合',
                          'matched_codes': [r['code'] for r in rule['target']] if isinstance(rule['target'], list) else [],
                          'reason': '测试判断', 'evidence_basis': 'explicit', 'match_type': 'direct',
                          'evidence': [{'page_id': 0, 'quote': TEXT[:120]}]})
    return {'judgments': judgments, 'company_name': {'value': 'Fictional Fixture Automation GmbH',
            'evidence': [{'page_id': 0, 'quote': TEXT[:120]}]},
            'facts': [{'text': '测试企业制造自动化控制柜。', 'evidence': [{'page_id': 0, 'quote': TEXT[:120]}]}],
            'inferences': ['可能涉及控制柜供电。'], 'strategy_reason': '先询问应用和电气规格。'}


class GrowingSearch:
    """Every search returns three brand-new domains so each round adds customers."""

    def __init__(self):
        self.round = 0

    def search(self, query, gl, page=1):
        self.round += 1
        return [{'title': 'Fixture %d-%d' % (self.round, index),
                 'url': 'https://fixture-%d-%d.example/' % (self.round, index), 'snippet': ''}
                for index in range(3)]


class FakeReader:
    def read(self, url, cancel=None):
        # Source pages expose an official link so every channel (website/b2b/exhibition)
        # can resolve a company, like a real listing page does.
        return {'url': url, 'text': TEXT, 'links': [], 'emails': ['fixture@example.test'],
                'external_links': ['https://fixture-site-%d.example/' % (abs(hash(url)) % 100000)]}


class User:
    def __init__(self):
        self.data = Path(tempfile.mkdtemp())
        self.department_access = True
        self.lock = threading.RLock()
        self.user = {'username': 'MAD1', 'role': 'salesperson', 'enabled': True, 'region': '中非区',
                     'department_name': '国际商务部', 'permissions': ['tab.marketing']}

    def departments(self):
        return self


class FakeBackend:
    def __init__(self, service):
        self.service = service

    def service_for(self, user, account_provider=None):
        return self.service


class AutoFlowTests(unittest.TestCase):
    def service(self):
        root = Path(tempfile.mkdtemp())
        account = {'username': 'MAD1', 'role': 'salesperson', 'enabled': True, 'region': '中非区'}
        return AcquisitionService(MarketingStore(root / 'acquisition.sqlite3'), GrowingSearch(), FakeReader(),
                                  Credentials('https://invalid.example', 'not-a-real-key', 'not-a-real-key'),
                                  scope=RegionScope(lambda: account),
                                  registry=CompanyRegistry(lambda: ([], True)))

    def test_one_night_adds_and_analyses_customers_serially_up_to_the_cap(self):
        from controlled.marketing_auto import AutoAcquisitionScheduler
        service = self.service()
        authority = User()
        scheduler = AutoAcquisitionScheduler(authority, backend=FakeBackend(service))
        order = []
        original = service.analyze

        def analyze(identity, progress=lambda *_: None):
            order.append(identity)
            return original(identity, progress)

        service.analyze = analyze
        with patch('modules.marketing.service.AIClient.complete', return_value=(analysis(policy.random_profile()), {})):
            state = scheduler.run_account(authority.user)
        self.assertEqual(state['added'], policy.NIGHT_LIMIT)
        self.assertEqual(len(service.leads), policy.NIGHT_LIMIT)
        self.assertEqual(len(order), policy.NIGHT_LIMIT)
        self.assertEqual(len(set(order)), policy.NIGHT_LIMIT)
        self.assertTrue(all(service.leads[identity].get('analysis') for identity in order))
        self.assertEqual(state['last_night'], policy.night_of(policy.now_shanghai()).isoformat())
        self.assertFalse(state['running'])
        # The hidden persona never shows up in the salesperson's profile list.
        from controlled.marketing_service import MarketingBackend
        snapshot = MarketingBackend.snapshot(service)
        self.assertNotIn(policy.PROFILE_NAME, snapshot['profiles'])
        self.assertEqual(len(snapshot['leads']), policy.NIGHT_LIMIT)


if __name__ == '__main__':
    unittest.main()
