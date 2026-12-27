"""Private CRM contract, owner isolation and conservative eligibility; no external requests."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from controlled.authority import ServiceError
from controlled.private_development import PrivateDevelopmentBackend, PrivateDevelopmentStore, marketing_gate
from modules.private_development.policy import empty_document, validate, normalize, eligibility
from test_fumamx_client import QueueSession, token_response, api_response, make_client
from modules.marketing.providers import Credentials
from modules.private_development.store import ResearchStore


def customer(identity='one', owner='owner-d1', **fields):
    fields.setdefault('countryId', 'DE')
    return dict(key_id=identity, custName='Customer '+identity, ownerCtId=owner,
                seasFlag='1', delState='0', custState='prospect', custStage='potential', **fields)


class Authority:
    def __init__(self, data):
        self.data, self.lock = Path(data), threading.RLock()
        self.users = {name: {'username': name, 'role': 'salesperson', 'enabled': True,
                     'region': '欧洲区', 'permissions': ['tab.private_development']} for name in ('one', 'two')}
        self.users['admin'] = {'username': 'admin', 'role': 'admin', 'enabled': True}

    def _account(self, token):
        if token not in self.users:
            raise ServiceError('unauthorized', '未登录')
        return deepcopy(self.users[token])


class PrivateDevelopmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.authority = Authority(self.tmp.name)
        self.client = Mock()
        self.client.list_records.return_value = ([customer(), customer('two', 'owner-d0')], 'ok')
        self.backend = PrivateDevelopmentBackend(self.authority, lambda: self.client, snapshot_ttl=0, stale_window=0)
        self.users_patch = patch('controlled.private_development.auth.load_users', lambda: list(self.authority.users.values()))
        self.users_patch.start()
        self.document = empty_document()
        self.document['bindings'] = {'one': ['owner-d1'], 'two': ['owner-d0']}
        self.document['rules'].update(eligible_states=['prospect'], eligible_stages=['potential'],
                                      active_states=['trading'], blocked_states=['do-not-contact'])
        self.save(self.document)

    def tearDown(self):
        self.users_patch.stop(); self.tmp.cleanup()

    def call(self, action, body=None, token='one'):
        return self.backend.handle('private_development.'+action, body or {}, token)

    def save(self, document):
        response = self.call('config', token='admin')
        return self.call('save_config', {'document': deepcopy(document), 'revision': response['revision']}, 'admin')

    def test_exact_owner_not_region_display_or_client_supplied_identity(self):
        other = customer('three', 'owner-d10', _convert={'ownerCtId': 'owner-d1'})
        self.client.list_records.return_value[0].append(other)
        response = self.call('customers', {'ownerCtId': 'owner-d0', 'username': 'two', 'region': '全区域'})
        self.assertEqual([r['id'] for r in response['rows']], ['one'])
        self.assertNotIn('Customer two', str(response))
        self.assertEqual(response['summary'], {'eligible': 1})
        self.client.list_records.assert_called_once_with('NewBF001', respect_rights=True, page_size=500)

    def test_unbound_user_does_not_read_crm(self):
        self.document['bindings'].pop('one'); self.save(self.document)
        response = self.call('customers')
        self.assertFalse(response['bound']); self.assertEqual(response['rows'], [])
        self.client.list_records.assert_not_called()

    def test_owner_scope_does_not_drop_customers_outside_account_region(self):
        from modules.private_development.filters import validate_filters
        response = self.call('filters')
        self.assertEqual(response['region_scope']['region'], '欧洲区')
        self.assertIn('DE', response['region_scope']['countries'])
        self.assertIn('US', response['region_scope']['countries'])
        filters = validate_filters(); filters['fields'] = {'countries': ['US']}
        self.call('save_filters', {'filters': filters})
        self.client.list_records.return_value = ([customer('us', countryId='US'), customer('unknown', countryId='')], 'ok')
        response = self.call('customers', {'filters': filters})
        self.assertEqual([r['id'] for r in response['rows']], ['us', 'unknown'])
        self.assertEqual(response['screening_summary']['pending'], 1)
        self.assertEqual(self.call('customers', {'view': 'unmatched', 'filters': filters})['total'], 0)
        self.assertEqual(self.call('detail', {'customer_id': 'unknown'})['customer']['id'], 'unknown')
        self.assertEqual(self.call('customers')['total'], 2)

    def test_saved_country_filters_are_not_removed_by_account_region_change(self):
        from modules.private_development.filters import validate_filters
        filters = validate_filters(); filters['fields'] = {'countries': ['DE']}
        self.call('save_filters', {'filters': filters})
        self.authority.users['one']['region'] = '北美区'
        response = self.call('filters')
        self.assertEqual(response['filters']['fields']['countries'], ['DE'])
        self.assertIn('DE', response['region_scope']['countries'])
        self.assertEqual([r['id'] for r in self.call('customers', {'filters': response['filters']})['rows']], ['one'])

    def test_two_owner_bindings_and_pagination_count_only_own_customers(self):
        self.document['bindings'] = {'one': ['owner-d1', 'owner-d0']}; self.save(self.document)
        response = self.call('customers', {'limit': 1, 'offset': 1})
        self.assertEqual(response['total'], 2)
        self.assertEqual([r['id'] for r in response['rows']], ['two'])

    def test_other_customer_detail_is_denied(self):
        with self.assertRaises(ServiceError):
            self.call('detail', {'customer_id': 'two'})
        self.assertEqual(self.call('detail', {'customer_id': 'one'})['customer']['id'], 'one')

    def test_permission_revocation_during_remote_read_discards_result(self):
        def fetch(*args, **kwargs):
            self.authority.users['one']['permissions'] = []
            return [customer()], 'ok'
        self.client.list_records.side_effect = fetch
        with self.assertRaises(ServiceError):
            self.call('customers')

    def test_binding_changed_during_read_discards_result(self):
        def fetch(*args, **kwargs):
            self.document['bindings'].pop('one'); self.save(self.document)
            return [customer()], 'ok'
        self.client.list_records.side_effect = fetch
        with self.assertRaises(ServiceError):
            self.call('customers')

    def test_customer_transfer_visible_on_next_read_and_detail_denied(self):
        self.assertEqual(self.call('customers')['total'], 1)
        self.client.list_records.return_value = ([customer(owner='owner-d0')], 'ok')
        self.assertEqual(self.call('customers')['total'], 0)
        with self.assertRaises(ServiceError):
            self.call('detail', {'customer_id': 'one'})

    def test_employees_cannot_read_admin_catalog_or_mutate_config(self):
        for action in ('config', 'catalog', 'save_config'):
            with self.assertRaises(ServiceError):
                self.call(action, {'document': self.document})

    def test_stale_save_and_duplicate_owner_assignment_rejected(self):
        old = self.call('config', token='admin')
        self.document['rules']['recent_days'] = 45; self.save(self.document)
        with self.assertRaises(ValueError):
            self.call('save_config', old, 'admin')
        self.document['bindings']['two'] = ['owner-d1']
        with self.assertRaises(ValueError):
            self.save(self.document)

    def test_deleted_account_binding_removed_no_inheritance(self):
        PrivateDevelopmentStore(self.authority.data).remove_account('one')
        self.assertFalse(self.call('customers')['bound'])
        self.assertIn('two', self.backend.store.load()['bindings'])

    def test_corrupt_configuration_no_fallback_to_all_region(self):
        self.backend.store.filename.write_text('{broken', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.call('customers')
        self.client.list_records.assert_not_called()

    def test_failed_crm_read_does_not_reuse_old_customers(self):
        self.assertEqual(self.call('customers')['total'], 1)
        self.client.list_records.return_value = (None, 'Unavailable')
        with self.assertRaises(ValueError):
            self.call('customers')

    def test_list_snapshot_reuses_reads_but_force_and_expiry_reload(self):
        self.backend.snapshot_ttl = 30
        first = self.call('customers')
        second = self.call('customers', {'query': 'Customer', 'view': 'all'})
        self.assertEqual(self.client.list_records.call_count, 1)
        self.assertTrue(second['snapshot']['cached'])
        self.assertEqual(first['read_at'], second['read_at'])
        self.call('customers', {'force_refresh': True})
        self.assertEqual(self.client.list_records.call_count, 2)
        self.backend.snapshot['completed'] -= 31
        self.call('customers')
        self.assertEqual(self.client.list_records.call_count, 3)

    def test_cached_rows_are_copies_and_current_permissions_and_binding_still_apply(self):
        self.backend.snapshot_ttl = 30
        response = self.call('customers')
        response['rows'][0]['custName'] = 'Mutated client response'
        self.assertEqual(self.call('customers')['rows'][0]['custName'], 'Customer one')
        self.assertEqual([r['id'] for r in self.call('customers', token='two')['rows']], ['two'])
        self.assertEqual(self.client.list_records.call_count, 1)
        self.authority.users['one']['permissions'] = []
        with self.assertRaises(ServiceError): self.call('customers')
        self.assertEqual(self.client.list_records.call_count, 1)

    def test_forced_failure_invalidates_snapshot_without_stale_fallback(self):
        self.backend.snapshot_ttl = 30
        self.call('customers')
        self.client.list_records.return_value = (None, 'Unavailable')
        with self.assertRaises(ValueError): self.call('customers', {'force_refresh': True})
        self.assertIsNone(self.backend.snapshot)
        with self.assertRaises(ValueError): self.call('customers')

    def test_detail_rechecks_live_owner_instead_of_using_cached_list(self):
        self.backend.snapshot_ttl = 30
        self.call('customers')
        self.assertEqual(self.call('detail', {'customer_id': 'one'})['customer']['id'], 'one')
        self.assertEqual(self.client.list_records.call_count, 2)
        self.client.list_records.return_value = ([customer(owner='owner-d0')], 'ok')
        with self.assertRaises(ServiceError): self.call('detail', {'customer_id': 'one'})
        self.client.detail.assert_not_called()

    def test_detail_failure_never_uses_cached_ownership(self):
        self.backend.snapshot_ttl = 30
        self.call('customers')
        self.client.list_records.return_value = (None, 'Unavailable')
        with self.assertRaises(ValueError): self.call('detail', {'customer_id': 'one'})
        self.assertEqual(self.client.list_records.call_count, 2)

    def test_simultaneous_list_requests_share_one_upstream_fetch(self):
        from concurrent.futures import ThreadPoolExecutor
        self.backend.snapshot_ttl = 30
        entered, release = threading.Event(), threading.Event()
        def upstream(*args, **kwargs):
            entered.set(); self.assertTrue(release.wait(2)); return [customer()], 'ok'
        self.client.list_records.side_effect = upstream
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.call, 'customers')
            self.assertTrue(entered.wait(2))
            second = pool.submit(self.call, 'customers')
            release.set()
            self.assertEqual(first.result()['total'], 1)
            self.assertEqual(second.result()['total'], 1)
        self.assertEqual(self.client.list_records.call_count, 1)

    def test_stale_window_serves_snapshot_and_refreshes_once_in_background(self):
        self.backend.snapshot_ttl, self.backend.stale_window = 30, 600
        entered, release = threading.Event(), threading.Event()
        upstream_calls = []
        def upstream(*args, **kwargs):
            upstream_calls.append(1)
            if len(upstream_calls) == 1:
                return [customer(), customer('two', 'owner-d0')], 'ok'
            entered.set(); self.assertTrue(release.wait(2)); return [customer()], 'ok'
        self.client.list_records.side_effect = upstream
        first = self.call('customers')
        self.backend.snapshot['completed'] -= 31  # Beyond the TTL, inside the stale window.
        second = self.call('customers')
        self.assertTrue(second['snapshot']['cached'])
        self.assertTrue(second['snapshot']['stale_while_revalidate'])
        self.assertEqual(first['read_at'], second['read_at'])  # Old data served instantly.
        thread = self.backend._refresh_thread
        self.assertIsNotNone(thread)
        self.assertTrue(entered.wait(2))  # The background refresh reached the network.
        release.set()
        thread.join(5)
        refreshed = self.call('customers', {'query': '', 'view': 'all'})
        self.assertNotEqual(first['read_at'], refreshed['read_at'])  # Background refresh landed.
        self.assertEqual(self.client.list_records.call_count, 2)

    def test_stale_window_only_runs_one_background_refresh_at_a_time(self):
        self.backend.snapshot_ttl, self.backend.stale_window = 0, 600
        entered, release = threading.Event(), threading.Event()
        upstream_calls = []
        def upstream(*args, **kwargs):
            upstream_calls.append(1)
            if len(upstream_calls) == 1:
                return [customer()], 'ok'  # Initial load returns immediately.
            entered.set(); self.assertTrue(release.wait(2)); return [customer()], 'ok'
        self.client.list_records.side_effect = upstream
        self.call('customers')
        self.backend.snapshot['completed'] -= 1
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(self.call, 'customers') for _ in range(3)]
            for future in futures:
                self.assertEqual(future.result()['total'], 1)
        self.assertTrue(entered.wait(2))  # Exactly one background refresh reached the network.
        release.set()
        thread = self.backend._refresh_thread
        if thread is not None:
            thread.join(5)
        # One blocking initial load + exactly one background revalidation.
        self.assertEqual(self.client.list_records.call_count, 2)

    def test_failed_background_refresh_keeps_the_stale_snapshot(self):
        self.backend.snapshot_ttl, self.backend.stale_window = 30, 600
        entered, release = threading.Event(), threading.Event()
        upstream_calls = []
        def upstream(*args, **kwargs):
            upstream_calls.append(1)
            if len(upstream_calls) == 1:
                return [customer()], 'ok'
            entered.set(); self.assertTrue(release.wait(2)); return None, 'Unavailable'
        self.client.list_records.side_effect = upstream
        self.call('customers')
        self.backend.snapshot['completed'] -= 31
        response = self.call('customers')  # Serves stale rows immediately.
        self.assertEqual(response['total'], 1)
        self.assertEqual(response['snapshot']['stale_while_revalidate'], True)
        thread = self.backend._refresh_thread
        self.assertIsNotNone(thread)
        self.assertTrue(entered.wait(2))
        release.set()
        thread.join(5)
        self.assertIsNotNone(self.backend.snapshot)  # Failure did not wipe the stale data.
        self.assertEqual(self.call('customers')['total'], 1)
        # Once the window fully expires, a failing read surfaces instead of older data.
        self.backend.snapshot['completed'] -= self.backend.stale_window
        with self.assertRaises(ValueError):
            self.call('customers')
        self.assertIsNone(self.backend.snapshot)

    def test_unknown_customer_state_still_requires_review(self):
        row = normalize(customer()); row['custState'] = 'unknown'
        result = eligibility(row, self.document['rules'])
        self.assertEqual(result['status'], 'review')
        self.assertTrue(result['manual_allowed'])
        row['eligibility'] = result
        self.assertFalse(marketing_gate(row, {}))
        self.assertTrue(marketing_gate(row, {'status_confirmed': True}))

    def test_sent_or_replied_review_cannot_be_manually_overridden(self):
        row = normalize(customer(), 'customstr99'); row['marketing_value'] = '2'
        field = {'values': {'sent': '2', 'replied': '3'}}
        row['eligibility'] = eligibility(row, self.document['rules'], marketing_field=field)
        self.assertEqual(row['eligibility']['status'], 'review')
        self.assertFalse(row['eligibility']['manual_allowed'])
        self.assertFalse(marketing_gate(row, {'status_confirmed': True}))

    def test_sea_flag_is_not_a_marketing_prerequisite_even_with_legacy_config(self):
        rules = deepcopy(self.document['rules']);rules['seas_private_values'] = ['1']
        for value in ('0', '1', '', 'unknown'):
            row = normalize(customer());row['seasFlag'] = value
            with self.subTest(value=value):
                self.assertEqual(eligibility(row, rules)['status'], 'eligible')

    def test_owned_customer_with_zero_sea_flag_is_eligible_in_customer_list(self):
        raw = customer();raw['seasFlag'] = 0
        self.client.list_records.return_value = ([raw], 'Fixture')
        result = self.call('customers')
        self.assertEqual(result['rows'][0]['seasFlag'], '0')
        self.assertEqual(result['rows'][0]['eligibility']['status'], 'eligible')

    def test_blocked_and_trading_still_restrict_customers_with_zero_sea_flag(self):
        row = normalize(customer()); row['seasFlag'] = '0'
        for state, status in [('do-not-contact', 'blocked'), ('trading', 'active')]:
            row['custState'] = state
            self.assertEqual(eligibility(row, self.document['rules'])['status'], status)

    def test_recent_order_is_a_confirmation_signal_not_claim_of_active_transaction(self):
        row = normalize(customer(orderCreateDate='2026-10-28 12:00:00'))
        result = eligibility(row, self.document['rules'], datetime(2026, 10, 29, tzinfo=timezone.utc))
        self.assertEqual(result['status'], 'eligible'); self.assertIn('重点核实', result['reason'])

    def test_old_business_record_does_not_prove_trade_is_closed(self):
        row = normalize(customer(orderCreateDate='2020-01-01'))
        row['custState'] = 'trading'
        self.assertEqual(eligibility(row, self.document['rules'])['status'], 'active')

    def test_stage_allowlist_is_not_required_and_explicit_block_still_wins(self):
        row = normalize(customer()); row['custStage'] = ''
        self.assertEqual(eligibility(row, self.document['rules'])['status'], 'eligible')
        rules = deepcopy(self.document['rules']); rules['blocked_states'].append('prospect')
        document = deepcopy(self.document); document['rules'] = rules
        validate(document)
        self.assertEqual(eligibility(row, rules)['status'], 'blocked')

    def test_production_fumamx_states_are_classified_without_admin_allowlists(self):
        rules = empty_document()['rules']
        for code, label in [('1','线索'),('2','意向'),('3','成交')]:
            raw = customer(); raw['custState'] = code; raw['custStage'] = '15'
            raw['_convert'] = {'custState':label,'custStage':'潜在客户'}
            with self.subTest(code=code,label=label):
                self.assertEqual(eligibility(normalize(raw), rules)['status'], 'eligible')

    def test_fumamx_negotiation_stage_no_longer_blocks_marketable_states(self):
        # Business rule (2026-11-19): a locally marketable state wins over a
        # stale CRM stage; the mismatch is flagged read-side, never written back.
        rules = empty_document()['rules']
        for code, label, expected in [('15','潜在客户','eligible'),('16','洽谈客户','eligible'),
                                      ('17','搁置客户','eligible'),('18','成交客户','eligible')]:
            raw = customer(); raw['custState'] = '1'; raw['custStage'] = code
            raw['_convert'] = {'custState':'线索','custStage':label}
            with self.subTest(code=code,label=label):
                self.assertEqual(eligibility(normalize(raw), rules)['status'], expected)

    def test_missing_fumamx_state_still_requires_manual_review(self):
        raw = customer(); raw['custState'] = ''; raw['custStage'] = '15'
        raw['_convert'] = {'custStage':'潜在客户'}
        result = eligibility(normalize(raw), empty_document()['rules'])
        self.assertEqual(result['status'], 'review'); self.assertIn('未填写', result['reason'])

    def test_backend_returns_no_unknown_raw_fields(self):
        rows, _ = self.client.list_records.return_value
        rows[0]['internal_secret'] = 'Never transmit'; rows[0]['_convert'] = {'ownerCtId': '欧洲D1'}
        response = self.call('customers')
        self.assertNotIn('Never transmit', str(response))
        self.assertEqual(response['rows'][0]['ownerCtId'], 'owner-d1')
        self.assertEqual(response['rows'][0]['labels']['ownerCtId'], '欧洲D1')

    def test_duplicate_ids_or_invalid_paging_fail_closed(self):
        self.client.list_records.return_value = ([customer(), customer()], 'ok')
        with self.assertRaises(ValueError):
            self.call('customers')
        for body in ({'limit': 1000}, {'offset': -1}, {'limit': True}, {'status': 'anything'}):
            with self.assertRaises(ValueError):
                self.call('customers', body)

    def test_rights_flag_and_all_pages_are_requested_without_disabling_crm_rights(self):
        session = QueueSession(token_response(), api_response({'list': [{'key_id': 'a'}, {'key_id': 'b'}], 'totalNum': 3}),
                               api_response({'list': [{'key_id': 'c'}], 'totalNum': 3}))
        rows, message = make_client(session).list_records('NewBF001', page_size=2, respect_rights=True)
        self.assertEqual(message, 'ok'); self.assertEqual(len(rows), 3)
        payloads = [c[2]['json'] for c in session.calls[1:]]
        self.assertEqual([p['page']['from'] for p in payloads], [0, 2])
        self.assertTrue(all(p['withoutRight'] is False for p in payloads))

    def wait_job(self, identity):
        deadline = time.monotonic()+3
        while time.monotonic() < deadline:
            job = self.call('job', {'job_id': identity})
            if job['status'] != 'running':
                return job
            time.sleep(.01)
        self.fail('Synthetic job did not complete')

    def test_async_analysis_and_draft_persist_separate_pending_sync_states(self):
        self.authority.users['one']['permissions'].append('tab.email')
        with patch('modules.marketing.providers.Credentials.load', return_value=Credentials('https://invalid.example', 'fixture', 'fixture')), \
                patch('modules.private_development.research.CustomerResearch') as factory:
            factory.return_value.analyze.return_value = {'facts': [], 'strategy': {'template_id': 'din-rail-power'}}
            factory.return_value.draft.return_value = {'company': 'Customer one', 'content': {'subject': 'Fixture'}, 'product_policy': 'template_default'}
            analyzed = self.wait_job(self.call('analyze', {'customer_id': 'one'})['job_id'])
            self.assertEqual(analyzed['status'], 'done')
            with self.assertRaises(ValueError):
                self.call('draft', {'customer_id': 'one', 'confirmed': True, 'confirmation': '已核实',
                                   'campaign': {'objective': 'cross_sell', 'dimensions': ['website'], 'collect_contacts': False}})
            with self.assertRaises(ValueError):
                self.call('draft', {'customer_id': 'one', 'confirmed': False})
            drafted = self.wait_job(self.call('draft', {'customer_id': 'one', 'confirmed': True,
                                                       'confirmation': '已核实无进行中的交易'})['job_id'])
            self.assertEqual(drafted['status'], 'done', drafted)
            self.assertEqual(drafted['result']['sync_status'], 'pending')
            records = self.call('research', {'customer_id': 'one'})['events']
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]['customer_sync'], 'pending_configuration')
            self.assertFalse(records[0]['sent'])
            with self.assertRaises(ServiceError):
                self.call('job', {'job_id': drafted['id']}, token='two')
            retried = self.wait_job(self.call('sync', {'customer_id': 'one', 'event_id': records[0]['id']})['job_id'])
            self.assertEqual(retried['status'], 'done')
            self.assertNotIn('customer_status_sync', retried['result'])
            self.assertEqual(len(self.call('research', {'customer_id': 'one'})['events']), 1)

    def test_sync_only_adds_followup_even_with_legacy_marketing_field_configuration(self):
        self.authority.users['one']['permissions'].append('tab.email')
        self.document['marketing_field'] = {'enabled': True, 'verified': True, 'field_code': 'customstr99',
                                           'values': {'draft_generated': 1}}
        self.save(self.document)
        current = self.call('detail', {'customer_id': 'one'})['customer']
        store = ResearchStore(self.authority.data, 'one')
        identity = store.create_event(current, {'content': {'subject': 'Fixture'}}, '已核实')
        with patch('modules.private_development.followup.FollowupGateway') as followup, \
                patch('modules.private_development.status_sync.CustomerStatusGateway') as retired:
            followup.return_value.sync.return_value = {'status': 'synced', 'message': '跟进已新增', 'remote_id': 'followup-one'}
            result = self.wait_job(self.call('sync', {'customer_id': 'one', 'event_id': identity})['job_id'])
            self.assertEqual(result['result']['status'], 'synced', result)
            self.assertNotIn('customer_status_sync', result['result'])
            followup.return_value.sync.assert_called_once()
            retired.assert_not_called()
            result = self.wait_job(self.call('sync', {'customer_id': 'one', 'event_id': identity})['job_id'])
            self.assertEqual(result['result']['status'], 'synced', result)
            followup.return_value.sync.assert_called_once()

    def test_transfer_during_async_ai_discards_result(self):
        def analyze(*args, **kwargs):
            self.client.list_records.return_value = ([customer(owner='owner-d0')], 'ok')
            return {'facts': []}
        with patch('modules.marketing.providers.Credentials.load', return_value=Credentials('https://invalid.example', 'fixture', 'fixture')), \
                patch('modules.private_development.research.CustomerResearch') as factory:
            factory.return_value.analyze.side_effect = analyze
            result = self.wait_job(self.call('analyze', {'customer_id': 'one'})['job_id'])
            self.assertEqual(result['status'], 'error')
            self.assertIsNone(ResearchStore(self.authority.data, 'one').analysis(normalize(customer())))

    def test_current_trading_customer_cannot_generate_from_old_analysis(self):
        self.authority.users['one']['permissions'].append('tab.email')
        rows, _ = self.client.list_records.return_value
        rows[0]['custState'] = 'trading'
        with self.assertRaises(ServiceError):
            self.call('draft', {'customer_id': 'one', 'confirmed': True, 'confirmation': '核实说明'})

    def test_marketing_only_permission_cannot_call_private_routes(self):
        self.authority.users['one']['permissions'] = ['tab.marketing']
        with self.assertRaises(ServiceError):
            self.call('customers')

    def test_do_not_contact_change_during_draft_blocks_result_and_sync(self):
        self.authority.users['one']['permissions'].append('tab.email')
        self.document['marketing_field'] = {'enabled': True, 'verified': True, 'field_code': 'customstr99',
                                           'values': {'draft_generated': 1, 'do_not_contact': 4}}
        self.save(self.document)
        rows, _ = self.client.list_records.return_value; rows[0]['customstr99'] = ''
        current = self.call('detail', {'customer_id': 'one'})['customer']
        store = ResearchStore(self.authority.data, 'one'); store.save_analysis(current, {'facts': []})
        def draft(*args):
            rows[0]['customstr99'] = 4
            return {'company': 'Customer one', 'content': {'subject': 'Fixture'}}
        with patch('modules.marketing.providers.Credentials.load', return_value=Credentials('https://invalid.example', 'fixture', 'fixture')), \
                patch('modules.private_development.research.CustomerResearch') as factory:
            factory.return_value.draft.side_effect = draft
            result = self.wait_job(self.call('draft', {'customer_id': 'one', 'confirmed': True,
                                                      'confirmation': '先前核实说明'})['job_id'])
            self.assertEqual(result['status'], 'error')
            self.assertEqual(store.events(current), [])

    def test_filter_audit_and_facets_never_leak_other_owner_customers(self):
        rows, _ = self.client.list_records.return_value
        rows[0]['countryId'] = 'DE'; rows[1]['countryId'] = 'US'
        from modules.private_development.filters import validate_filters
        filters = validate_filters(); filters['fields'] = {'countryId': ['NL']}
        response = self.call('customers', {'filters': filters, 'view': 'unmatched'})
        self.assertEqual([r['id'] for r in response['rows']], ['one'])
        self.assertEqual(response['screening_summary'], {'owned': 1, 'matched': 0, 'unmatched': 1, 'pending': 0,
                         'reasons': {'不符合：国家／地区为DE': 1}})
        self.assertEqual(response['filter_options']['countryId'], [{'value':'DE','label':'DE'}])
        self.assertNotIn('Customer two', str(response['rows']))
        self.assertNotIn('US', str(response['filter_options']))
        self.call('save_filters', {'filters': filters, 'username': 'two'})
        self.assertEqual(self.call('filters')['filters'], filters)
        self.assertEqual(self.call('filters', token='two')['filters']['fields'], {})


if __name__ == '__main__':
    unittest.main()
