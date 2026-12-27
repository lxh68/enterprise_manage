# -*- coding: utf-8 -*-
"""Overnight automatic acquisition: eligibility, schedule, cap and serial analysis."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random
import tempfile
import unittest

from modules.marketing import auto_acquisition as policy
from modules.marketing.customer_policy import RegionScope
from modules.marketing.profiles import normalize_profile

SHANGHAI = timezone(timedelta(hours=8))


def user(**changes):
    base = {'username': 'MAD1', 'role': 'salesperson', 'enabled': True,
            'department_name': '国际商务部', 'region': '中非区'}
    base.update(changes)
    return base


class FakeStore:
    def __init__(self):
        self.rows = []

    def tasks(self):
        return list(self.rows)


class FakeService:
    def __init__(self, *, per_round=3, analyse_fail=False):
        self.scope = RegionScope(lambda: user())
        self.model = 'gpt-6.1-sol'
        self.leads = {}
        self.store = FakeStore()
        self.per_round = per_round
        self.analyse_fail = analyse_fail
        self.discovered = 0
        self.analysed = []
        self.saved = []

    def save_profile(self, profile, original_name=None):
        normalize_profile(profile)
        self.saved.append((profile, original_name))

    def discover(self, profile, settings, progress=lambda *_: None):
        self.discovered += 1
        added = 0
        for index in range(self.per_round):
            identity = 'lead-%d-%d' % (self.discovered, index)
            if identity in self.leads:
                continue
            self.leads[identity] = {'id': identity, 'name': 'Customer ' + identity}
            added += 1
        if not added:
            raise AssertionError('fake discover must not run twice without new leads')

    def analyze(self, identity, progress=lambda *_: None):
        if self.analyse_fail:
            raise RuntimeError('model unavailable')
        self.analysed.append(identity)


class FakeBackend:
    def __init__(self, service):
        self.service = service

    def service_for(self, user, account_provider=None):
        return self.service


class FakeAuthority:
    def __init__(self, root, users):
        self.data = Path(root)
        self.department_access = True
        self.lock = __import__('threading').RLock()
        self.users = users

    def departments(self):
        raise AssertionError('not used')


class Departments:
    @staticmethod
    def apply(user):
        return dict(user)


class SchedulerTests(unittest.TestCase):
    def scheduler(self, service, users=(), clock=None, rng=None, root=None):
        from controlled.marketing_auto import AutoAcquisitionScheduler
        self.root = root or tempfile.mkdtemp()
        authority = FakeAuthority(self.root, list(users))
        authority.departments = Departments()
        return AutoAcquisitionScheduler(authority, backend=FakeBackend(service), clock=clock, rng=rng)

    def test_eligible_is_limited_to_enabled_international_department(self):
        self.assertTrue(policy.eligible(user()))
        self.assertFalse(policy.eligible(user(department_name='市场部')))
        self.assertFalse(policy.eligible(user(enabled=False)))
        self.assertFalse(policy.eligible(user(role='admin', department_name='国际商务部')))
        self.assertFalse(policy.eligible(user(must_change_password=True)))
        self.assertFalse(policy.eligible(None))

    def test_due_starts_at_2200_and_runs_once_per_night(self):
        at = lambda hour, minute=0, day=12: datetime(2026, 11, day, hour, minute, tzinfo=SHANGHAI)
        empty = policy.default_state()
        self.assertFalse(policy.due(at(21, 59), empty))
        self.assertTrue(policy.due(at(22), empty))
        self.assertTrue(policy.due(at(23, 30), empty))
        ran = dict(empty, last_night='2026-11-12')
        self.assertFalse(policy.due(at(22, 5), ran))
        self.assertFalse(policy.due(at(23, 59), ran))
        # A missed night may still run before 06:00 and belongs to the previous evening.
        self.assertFalse(policy.due(at(3, 0, 13), ran))
        self.assertTrue(policy.due(at(3, 0, 13), empty))
        self.assertEqual(policy.night_of(at(3, 0, 13)).isoformat(), '2026-11-12')
        self.assertEqual(policy.night_of(at(22, 0, 12)).isoformat(), '2026-11-12')
        self.assertFalse(policy.due(at(7, 0, 13), empty))

    def test_random_profile_is_valid_and_scoped_to_one_region(self):
        from modules.marketing.profiles import REGION_COUNTRIES
        for seed in range(20):
            profile = policy.random_profile(random.Random(seed))
            normalized = normalize_profile(profile)
            self.assertEqual(normalized['name'], policy.PROFILE_NAME)
            self.assertEqual(len(normalized['regions']), 1)
            region = normalized['regions'][0]
            self.assertEqual(len(normalized['countries']), 2)
            self.assertTrue(set(normalized['countries']) <= {code for code, _ in REGION_COUNTRIES[region]})
            self.assertEqual(normalized['daily_quota'], policy.NIGHT_LIMIT)
            self.assertTrue(normalized['is_enabled'])
            self.assertIn('led_power_supply', normalized['product_lines'])
            self.assertLessEqual(len(normalized['industries']), 2)

    def test_state_defaults_to_enabled_and_survives_restart(self):
        directory = tempfile.mkdtemp()
        state = policy.load_state(directory)
        self.assertTrue(state['enabled'])
        policy.save_state(directory, dict(state, enabled=False, last_night='2026-11-12', added=12))
        again = policy.load_state(directory)
        self.assertFalse(again['enabled'])
        self.assertEqual(again['added'], 12)
        self.assertFalse(again['running'])

    def test_night_run_collects_at_most_thirty_and_analyses_serially(self):
        service = FakeService(per_round=3)
        scheduler = self.scheduler(service)
        state = scheduler.run_account(user())
        self.assertEqual(service.discovered, 10)
        self.assertEqual(len(service.analysed), 30)
        self.assertEqual(service.analysed, sorted(service.analysed, key=service.analysed.index))
        self.assertEqual(state['added'], 30)
        self.assertFalse(state['running'])
        self.assertIn('上限', state['message'])
        self.assertEqual(service.saved[0][1], policy.PROFILE_NAME)

    def test_run_stops_when_no_new_customer_or_analysis_fails(self):
        service = FakeService(per_round=3)
        service.discover = lambda *args, **kwargs: None
        scheduler = self.scheduler(service)
        state = scheduler.run_account(user())
        self.assertEqual(state['added'], 0)
        self.assertIn('没有新增', state['message'])
        service = FakeService(per_round=3, analyse_fail=True)
        scheduler = self.scheduler(service)
        state = scheduler.run_account(user())
        self.assertEqual(state['added'], 3)
        self.assertEqual(service.analysed, [])

    def test_manual_task_deferrs_the_night_run(self):
        service = FakeService(per_round=3)
        service.store.rows = [{'status': '运行中'}]
        scheduler = self.scheduler(service)
        state = scheduler.run_account(user())
        self.assertEqual(service.discovered, 0)
        self.assertIn('手动获客', state['message'])

    def test_toggle_requires_the_international_department(self):
        scheduler = self.scheduler(FakeService())
        self.assertFalse(scheduler.toggle(user(), False)['enabled'])
        self.assertTrue(scheduler.toggle(user(), True)['enabled'])
        with self.assertRaises(ValueError):
            scheduler.toggle(user(department_name='市场部'), False)
        status = scheduler.status(user(department_name='市场部'))
        self.assertFalse(status['eligible'])

    def test_status_reports_progress_and_limit(self):
        scheduler = self.scheduler(FakeService())
        status = scheduler.status(user())
        self.assertTrue(status['eligible'])
        self.assertTrue(status['enabled'])
        self.assertEqual(status['limit'], 30)
        self.assertEqual(status['start_hour'], 22)
        self.assertIn('22:00', status['summary'])


if __name__ == '__main__':
    unittest.main()
