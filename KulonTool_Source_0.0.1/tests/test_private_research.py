"""Research, additive follow-up and single-field marketing status contracts; synthetic inputs only."""
from copy import deepcopy
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import Mock
import requests

from modules.private_development.policy import normalize, empty_document, validate, eligibility
from modules.private_development.research import CustomerResearch, TEMPLATES
from modules.private_development.store import ResearchStore
from modules.private_development.followup import FollowupGateway, FIELDS
from modules.private_development.status_sync import CustomerStatusGateway, URL
from modules.marketing.providers import ProviderError
from test_private_development import customer
from test_fumamx_client import FakeResponse
from modules.private_development.local_report import PrivateCustomerReport
from openpyxl import load_workbook
from modules.private_development.campaign import campaign_options


def record():
    raw = customer(web='https://fixture.example/', cId='company', ownerDeptKey='dept', contId='person',
                   _convert={'countryId': '德国', 'industry': '工业自动化'})
    raw['custName'] = 'Fixture company'
    raw['customstr99'] = ''
    return normalize(raw, 'customstr99')


def mapping():
    return {'enabled': True, 'verified': True, 'field_code': 'customstr99',
            'values': {'unmarketed': 0, 'draft_generated': 1, 'sent': 2, 'replied': 3, 'do_not_contact': 4}}


class PrivateResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.search, self.reader, self.ai = Mock(), Mock(), Mock()
        self.search.search.return_value = [{'url': 'https://news.example/', 'title': 'Public clue', 'snippet': 'Unverified'}]
        self.reader.read.side_effect = lambda url, cancel=None: {
            'url': url, 'text': 'Fixture company builds industrial automation control cabinets.',
            'emails': ['sales@fixture.example'], 'phones': ['+49 12345'], 'links': []}
        self.analysis_raw = {'facts': [{'source_id': 0, 'text': '客户生产工业控制柜',
            'quote': 'builds industrial automation control cabinets.'}],
            'inferences': ['可能有电源配套需求，尚未确认'], 'questions': ['请确认电压需求'],
            'strategy': {'type': '交叉推荐', 'template_id': 'din-rail-power', 'reason': '根据已核实的控制柜业务询问需求'}}
        self.ai.complete.return_value = (self.analysis_raw, {'total_tokens': 10})
        self.researcher = CustomerResearch(self.search, self.reader, self.ai)
        self.client = Mock(); self.client._get_token.return_value = 'synthetic-token'
        self.session = Mock(); self.session.post.return_value = FakeResponse(data={'code': '0', 'data': 'new-track-id'})

    def tearDown(self):
        self.tmp.cleanup()

    def test_research_grounds_facts_and_separates_social_search_clues(self):
        result = self.researcher.analyze(record())
        self.assertEqual(len(result['facts']), 1)
        self.assertEqual(result['facts'][0]['dimension'], 'website')
        self.assertEqual(result['contacts'][0]['value'], 'sales@fixture.example')
        self.assertEqual(result['dimensions']['social']['verified_pages'], 0)
        self.assertTrue(any(g['dimension'] == 'social' for g in result['gaps']))
        self.assertEqual(self.search.search.call_count, 5)
        self.assertTrue(all(c.kwargs['country'] == 'de' for c in self.search.search.call_args_list))
        self.assertNotIn('lastTrackInfo', str(self.ai.complete.call_args))

    def test_invalid_mail_template_opens_editor_on_builtin_template_with_note(self):
        self.analysis_raw['strategy']['template_id']=['not-a-template']
        result=self.researcher.analyze(record())
        self.assertEqual(result['analysis_status'],'partial')
        self.assertEqual(result['strategy_status'],'needs_retry')
        self.assertTrue(result['facts'])
        self.assertTrue(result['contacts'])
        self.assertTrue(result['sources'])
        self.assertTrue(result['warnings'])
        self.assertEqual(result['strategy']['template_id'],'')
        keys=('subject','intro','closing')
        self.ai.complete.return_value=({k:'Fixture '+k for k in keys},{})
        # The salesperson is never stopped one step before the editor: a built-in
        # template opens and the missing recommendation is named as a note.
        draft=self.researcher.draft(record(),result)
        self.assertIn(draft['template_id'],TEMPLATES)
        self.assertTrue(any('邮件模板' in note for note in draft['content_notes']))

    def test_provider_failure_still_returns_an_empty_draft_for_the_editor(self):
        result=self.researcher.analyze(record())
        self.ai.complete.side_effect=ProviderError('模型服务暂时不可用')
        draft=self.researcher.draft(record(),result)
        # No exception: the editor opens with an empty body and the reason attached.
        self.assertEqual(draft['content'],{'subject':'','intro':'','closing':''})
        self.assertIn(draft['template_id'],TEMPLATES)
        self.assertTrue(any('模型服务暂时不可用' in note for note in draft['content_notes']))

    def test_saved_prompt_template_drives_the_draft_prompt_and_reset_restores_default(self):
        from modules.marketing.prompt_templates import PromptTemplateStore, default_text
        result=self.researcher.analyze(record())
        store=PromptTemplateStore(self.root/'prompt_templates.json','tester')
        store.save('private_draft', default_text('private_draft')+' CUSTOM-PROMPT-MARKER.')
        self.ai.complete.return_value=({'subject':'Fixture subject','intro':'Fixture intro','closing':''},{})
        researcher=CustomerResearch(self.search,self.reader,self.ai,prompt_templates=store)
        researcher.draft(record(),result)
        prompt=self.ai.complete.call_args.args[0]
        self.assertIn('CUSTOM-PROMPT-MARKER.',prompt)
        # The {{slots}} are still filled from code, never left for the model.
        self.assertIn('subject,intro,closing',prompt)
        self.assertNotIn('{{fields}}',prompt)
        store.reset('private_draft')
        researcher.draft(record(),result)
        self.assertNotIn('CUSTOM-PROMPT-MARKER.',self.ai.complete.call_args.args[0])

    def test_template_identifier_normalization_uses_only_trusted_ids(self):
        self.analysis_raw['strategy']['template_id']='  DIN-RAIL-POWER  '
        result=self.researcher.analyze(record())
        self.assertEqual(result['strategy']['template_id'],'din-rail-power')
        self.assertEqual(result['strategy_status'],'ready')

    def test_manual_template_drives_ai_context_and_draft_without_replacing_recommendation(self):
        result=self.researcher.analyze(record())
        original=deepcopy(result['strategy'])
        keys=('subject','hero_title','hero_highlight','hero_description','intro','fit_reason','next_step','cta_label','closing')
        self.ai.complete.return_value=({k:'Fixture '+k for k in keys},{})
        draft=self.researcher.draft(record(),result,template_id='enclosed-power')
        self.assertEqual(draft['template_id'],'enclosed-power')
        self.assertEqual(draft['template_selection']['source'],'manual')
        self.assertEqual(result['strategy'],original)
        payload=self.ai.complete.call_args.args[1]
        self.assertEqual(payload['strategy']['template_id'],'enclosed-power')
        self.assertEqual(payload['kulon_reference']['selected_template']['id'],'enclosed-power')

    def test_manual_builtin_template_recovers_invalid_ai_template_without_reanalysis(self):
        self.analysis_raw['strategy']['template_id']='invalid-template'
        result=self.researcher.analyze(record())
        keys=('subject','hero_title','hero_highlight','hero_description','intro','fit_reason','next_step','cta_label','closing')
        self.ai.complete.return_value=({k:'Fixture '+k for k in keys},{})
        draft=self.researcher.draft(record(),result,template_id='din-rail-power')
        self.assertEqual(draft['template_id'],'din-rail-power')
        self.assertEqual(result['strategy']['template_id'],'')
        # An unknown manual template id falls back to a built-in one instead of
        # blocking the editor; the note tells the salesperson to confirm it there.
        fallback=self.researcher.draft(record(),result,template_id='unknown-template')
        self.assertIn(fallback['template_id'],TEMPLATES)
        self.assertTrue(any('模板' in note for note in fallback['content_notes']))

    def test_missing_recommendation_preserves_facts_and_records_retry_requirement(self):
        self.analysis_raw['strategy']=None
        result=self.researcher.analyze(record())
        self.assertTrue(result['facts'])
        self.assertEqual(result['strategy_status'],'needs_retry')
        self.assertEqual(result['strategy']['type'],'首次触达')

    def test_selected_dimensions_control_real_searches_and_contact_collection(self):
        campaign = {'objective': 'cross_sell', 'dimensions': ['website'], 'collect_contacts': False}
        result = self.researcher.analyze(record(), campaign=campaign)
        self.assertEqual(self.search.search.call_count, 2)  # company identity and operating signals only
        self.assertEqual(self.reader.read.call_count, 1)
        self.assertEqual(result['contacts'], [])
        self.assertEqual(result['strategy']['type'], '交叉推荐')
        self.assertEqual(result['campaign'], campaign)
        self.assertEqual(self.ai.complete.call_args.args[1]['selected_objective'], '交叉推荐')

    def test_no_website_selection_drafts_conservatively_without_reading_site(self):
        campaign = {'objective': 'reactivation', 'dimensions': ['social'], 'collect_contacts': True}
        result = self.researcher.analyze(record(), campaign=campaign)
        self.reader.read.assert_not_called()
        self.assertEqual(self.search.search.call_count, 1)
        self.assertEqual(result['strategy']['type'], '客户唤醒')
        # Soft condition: missing website evidence never blocks the editor; the
        # body is written conservatively and a note tells the salesperson.
        self.ai.complete.return_value = ({k: 'Fixture '+k for k in ('subject','intro','closing')}, {})
        draft = self.researcher.draft(record(), result)
        self.assertEqual(draft['website_basis'], 'unverified_conservative')
        self.assertTrue(any('核对' in note for note in draft['content_notes']))
        self.assertEqual(self.ai.complete.call_args.args[1]['facts'], [])

    def test_invalid_campaign_dimensions_and_objective_are_rejected(self):
        for value in ({'objective': [], 'dimensions': ['website'], 'collect_contacts': True},
                      {'objective': 'first_contact', 'dimensions': [], 'collect_contacts': True},
                      {'objective': 'first_contact', 'dimensions': ['website','website'], 'collect_contacts': True}):
            with self.assertRaises(ValueError):
                campaign_options(value)

    def test_unsupported_quotes_and_social_claims_do_not_become_verified_facts(self):
        self.analysis_raw['facts'].append({'source_id': 100, 'text': '假社媒事实', 'quote': 'unverified social text'})
        self.analysis_raw['facts'].append({'source_id': 0, 'text': '不支持事实', 'quote': 'not present in source page'})
        result = self.researcher.analyze(record())
        self.assertEqual(len(result['facts']), 1)

    def test_inaccessible_sources_are_reported_as_gaps_not_invented(self):
        self.reader.read.side_effect = ProviderError('Unavailable')
        result = self.researcher.analyze(record())
        self.assertEqual(result['facts'], [])
        self.assertTrue(result['gaps'])
        # Soft condition: the editor still opens with a conservative body and a note.
        self.ai.complete.side_effect = None
        self.ai.complete.return_value = ({k: 'Fixture '+k for k in ('subject','intro','closing')}, {})
        draft = self.researcher.draft(record(), result)
        self.assertEqual(draft['website_basis'], 'unverified_conservative')
        self.assertTrue(any('核对' in note for note in draft['content_notes']))
        self.assertEqual(self.ai.complete.call_args.args[1]['facts'], [])

    def test_crm_site_challenge_preserves_address_and_allows_confirmed_conservative_draft(self):
        challenge = {'url': 'https://fixture.example/', 'text': 'Verify you are human. Checking your browser.',
                     'identity_text': 'Verify you are human.', 'quality': 'challenge', 'method': 'static_html',
                     'links': [], 'emails': [], 'phones': []}
        self.reader.read.side_effect = lambda url, cancel=None: dict(challenge, url=url)
        result = self.researcher.analyze(record(), campaign={
            'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': False})
        discovery = result['due_diligence']['identity']['website_discovery']
        self.assertEqual(discovery['status'], 'crm_read_restricted')
        self.assertEqual(discovery['url'], 'https://fixture.example/')
        self.assertEqual(result['facts'], [])
        keys = ('subject','hero_title','hero_highlight','hero_description','intro','fit_reason','next_step','cta_label','closing')
        self.ai.complete.return_value = ({key: 'Fixture '+key for key in keys}, {})
        # Unconfirmed: soft condition, a conservative draft plus a visible note.
        unconfirmed = self.researcher.draft(record(), result)
        self.assertEqual(unconfirmed['website_basis'], 'unverified_conservative')
        self.assertTrue(any('核对' in note for note in unconfirmed['content_notes']))
        # A ticked confirmation stands for any state: older clients never echo
        # website_status, and a stale echo must not block the manual path either.
        draft = self.researcher.draft(record(), result, website_confirmed=True)
        self.assertEqual(draft['website_basis'], 'business_confirmed_read_restricted')
        self.assertIn('conservative exploratory', self.ai.complete.call_args.args[0])
        mismatched = self.researcher.draft(record(), result, website_confirmed=True, website_status='candidate_review')
        self.assertEqual(mismatched['website_basis'], 'business_confirmed_read_restricted')

    def test_candidate_review_website_gets_manual_confirmation_path(self):
        keys = ('subject','intro','fit_reason','next_step','closing')
        self.ai.complete.return_value = ({k: 'Fixture '+k for k in keys}, {})
        analysis = {'strategy': {'template_id': 'din-rail-power'},
                    'facts': [{'dimension': 'website', 'text': 'candidate page', 'quote': 'page', 'url': 'https://c.example/'}],
                    'due_diligence': {'identity': {'status': 'needs_confirmation',
                        'website_discovery': {'status': 'candidate_review', 'url': 'https://c.example/',
                                              'candidates': [{'url': 'https://c.example/', 'host': 'c.example'}]}}}}
        # Without confirmation the draft still opens: conservative plus a note.
        unconfirmed = self.researcher.draft(record(), analysis)
        self.assertEqual(unconfirmed['website_basis'], 'unverified_conservative')
        self.assertTrue(any('核对' in note for note in unconfirmed['content_notes']))
        # Confirmed: conservative exploratory draft without the blocking note.
        draft = self.researcher.draft(record(), analysis, website_confirmed=True, website_status='candidate_review')
        self.assertEqual(draft['website_basis'], 'business_confirmed_read_restricted')
        self.assertFalse(any('核对' in note for note in draft['content_notes']))
        self.assertIn('conservative exploratory', self.ai.complete.call_args.args[0])
        # Unverified candidate facts are never fed to the model.
        self.assertEqual(self.ai.complete.call_args.args[1]['facts'], [])

    def test_any_website_state_gets_manual_confirmation_path(self):
        keys = ('subject','intro','fit_reason','next_step','closing')
        self.ai.complete.return_value = ({k: 'Fixture '+k for k in keys}, {})
        # Including crm_needs_confirmation: every state can be manually confirmed,
        # and the confirmation never needs a matching website_status echo.
        for status in ('not_found', 'crm_address_invalid', 'crm_needs_confirmation'):
            with self.subTest(status=status):
                analysis = {'strategy': {'template_id': 'din-rail-power'}, 'facts': [],
                            'due_diligence': {'identity': {'status': 'needs_confirmation',
                                'website_discovery': {'status': status}}}}
                unconfirmed = self.researcher.draft(record(), analysis)
                self.assertEqual(unconfirmed['website_basis'], 'unverified_conservative')
                draft = self.researcher.draft(record(), analysis, website_confirmed=True)
                self.assertEqual(draft['website_basis'], 'business_confirmed_read_restricted')

    def test_crm_site_with_different_company_name_never_facts_the_draft(self):
        row = dict(record(), custName='Unrelated Business')
        result = self.researcher.analyze(row, campaign={'objective': 'first_contact', 'dimensions': ['website'], 'collect_contacts': False})
        self.assertEqual(result['due_diligence']['identity']['status'], 'needs_confirmation')
        self.assertEqual(result['facts'], [])
        self.assertEqual(result['due_diligence']['identity']['website_discovery']['status'], 'crm_needs_confirmation')
        # Soft condition: the draft still opens, but the contradicting CRM site
        # content is never fed as facts and a note warns the salesperson.
        self.ai.complete.return_value = ({k: 'Fixture '+k for k in ('subject','intro','closing')}, {})
        draft = self.researcher.draft(row, result)
        self.assertEqual(draft['website_basis'], 'unverified_conservative')
        self.assertEqual(self.ai.complete.call_args.args[1]['facts'], [])
        self.assertTrue(any('核对' in note for note in draft['content_notes']))

    def test_draft_preserves_template_products_and_does_not_mark_sent(self):
        analysis = self.researcher.analyze(record())
        keys = ('subject', 'hero_title', 'hero_highlight', 'hero_description', 'intro', 'fit_reason', 'next_step', 'cta_label', 'closing')
        self.ai.complete.return_value = ({k: 'Fixture '+k for k in keys}, {})
        draft = self.researcher.draft(record(), analysis)
        self.assertEqual(draft['product_policy'], 'template_default')
        self.assertEqual(draft['models'], [])
        self.assertEqual(draft['template_id'], 'din-rail-power')
        self.assertNotIn('sent', draft)
        self.assertEqual(set(draft['content']), {'subject', 'intro', 'closing'})
        self.assertEqual(draft['content']['intro'], 'Fixture intro\n\nFixture fit_reason\n\nFixture next_step')
        self.assertEqual(draft['copy_layout'], 'body_first_v1')
        self.assertIn('BODY', self.ai.complete.call_args.args[0])

    def test_store_isolates_accounts_owner_transfers_and_invalidates_changed_facts(self):
        one, two = ResearchStore(self.root, 'one'), ResearchStore(self.root, 'two')
        row = record(); one.save_analysis(row, {'facts': []})
        self.assertIsNone(two.analysis(row))
        changed = dict(row, ownerCtId='other'); self.assertIsNone(one.analysis(changed))
        changed = dict(row, web='https://other.example/'); self.assertIsNone(one.analysis(changed))
        changed = dict(row, marketing_value='1'); self.assertIsNotNone(one.analysis(changed))

    def test_crm_fill_that_matches_verified_website_keeps_analysis(self):
        store = ResearchStore(self.root, 'one')
        row = dict(record(), web='')
        analysis = {'due_diligence': {'identity': {'status': 'consistent_clues', 'website_host': 'fixture.example'}}}
        store.save_analysis(row, analysis)
        current = dict(row, web='https://www.fixture.example/', remarks='新备注', custStage='updated')
        self.assertEqual(store.analysis(current), analysis)
        self.assertIsNone(store.analysis(dict(current, web='https://other.example/')))

    def test_missing_crm_website_reuses_and_rechecks_verified_public_site(self):
        row = dict(record(), web='', mailAddress='sales@fixture.example')
        previous = {'due_diligence': {'identity': {'status': 'consistent_clues',
                    'website_discovery': {'url': 'https://fixture.example/'}}}}
        campaign = {'objective': 'cross_sell', 'dimensions': ['website'], 'collect_contacts': False}
        result = self.researcher.analyze(row, campaign=campaign, previous=previous)
        discovery = result['due_diligence']['identity']['website_discovery']
        self.assertEqual(discovery['source'], '沿用已核实官网并重新核对')
        self.assertEqual(discovery['status'], 'discovered_verified')
        self.assertEqual(self.search.search.call_count, 2)

    def test_verified_company_with_sparse_evidence_gets_exploratory_draft(self):
        analysis = {'strategy': {'template_id': 'din-rail-power'}, 'facts': [],
                    'due_diligence': {'identity': {'status': 'consistent_clues'}}}
        self.ai.complete.return_value = ({k: 'Fixture '+k for k in ('subject','intro','fit_reason','next_step','closing')}, {})
        draft = self.researcher.draft(record(), analysis)
        self.assertEqual(draft['website_basis'], 'verified_identity_only')
        self.assertEqual(self.ai.complete.call_args.args[1]['facts'], [])

    def test_missing_followup_contract_does_not_write_or_query(self):
        result = FollowupGateway(self.client, self.root/'missing.json', self.session).sync(record(), 'event', {}, 'one')
        self.assertEqual(result['status'], 'pending_configuration')
        self.session.post.assert_not_called(); self.client.list_records.assert_not_called()

    def followup_contract(self):
        base = {k: '' for k in FIELDS}; base.update(trackMode='12', trackStage='15', delState='0')
        path = self.root/'followup.json'
        path.write_text(json.dumps({'verified': True, 'server_generates_ids': True, 'base': base,
                                    'authors': {'one': 'crm-person'}}), encoding='utf-8')
        return path

    def event(self):
        return {'status': 'pending_configuration', 'draft': {'content': {'subject': 'Fixture subject'}},
                'confirmation': '已核实无进行中的交易'}

    def test_followup_uses_only_add_endpoint_and_no_customer_or_owner_edit(self):
        self.client.list_records.return_value = ([], 'ok')
        result = FollowupGateway(self.client, self.followup_contract(), self.session).sync(record(), 'event', self.event(), 'one')
        self.assertEqual(result['status'], 'synced')
        args, kwargs = self.session.post.call_args
        self.assertTrue(args[0].endswith('/add_one'))
        self.assertEqual(kwargs['json']['moduleCode'], 'NewBF004')
        row = kwargs['json']['bill']['1']
        self.assertEqual(row['custId'], 'one'); self.assertEqual(row['ownerCtId'], 'owner-d1')
        self.assertIn('尚未发送', row['trackContent'])
        self.assertFalse(kwargs['allow_redirects'])

    def test_followup_does_not_require_or_write_sea_flag(self):
        self.client.list_records.return_value = ([], 'ok')
        for value in ('0', '1', None):
            customer = record()
            if value is None:
                customer.pop('seasFlag', None)
            else:
                customer['seasFlag'] = value
            with self.subTest(seas_flag=value):
                result = FollowupGateway(self.client, self.followup_contract(), self.session).sync(customer, 'event', self.event(), 'one')
                self.assertEqual(result['status'], 'synced')
                self.assertNotIn('seasFlag', self.session.post.call_args.kwargs['json']['bill']['1'])

    def test_followup_timeout_is_not_blindly_retried(self):
        self.client.list_records.return_value = ([], 'ok')
        self.session.post.side_effect = requests.Timeout()
        gateway = FollowupGateway(self.client, self.followup_contract(), self.session)
        result = gateway.sync(record(), 'event', self.event(), 'one')
        self.assertEqual(result['status'], 'uncertain')
        event = self.event(); event['status'] = 'uncertain'
        self.assertEqual(gateway.sync(record(), 'event', event, 'one')['status'], 'uncertain')
        self.assertEqual(self.session.post.call_count, 1)

    def test_existing_followup_marker_is_reconciled_without_second_write(self):
        self.client.list_records.return_value = ([{'custId': 'one', 'key_id': 'existing',
                                                  'trackContent': '[KULON-PRIVATE:event]'}], 'ok')
        result = FollowupGateway(self.client, self.followup_contract(), self.session).sync(record(), 'event', self.event(), 'one')
        self.assertEqual(result['remote_id'], 'existing'); self.session.post.assert_not_called()

    def test_followup_customer_transfer_stops_before_post(self):
        self.client.list_records.return_value = ([], 'ok')
        gateway = FollowupGateway(self.client, self.followup_contract(), self.session,
                                  before_write=lambda: dict(record(), ownerCtId='other'))
        self.assertEqual(gateway.sync(record(), 'event', self.event(), 'one')['status'], 'failed')
        self.session.post.assert_not_called()

    def test_status_sync_patches_exactly_one_custom_field_and_verifies_readback(self):
        row = record(); updated = dict(row, marketing_value='1')
        reader = Mock(side_effect=[row, updated])
        result = CustomerStatusGateway(self.client, mapping(), reader, self.session).sync_draft(row)
        self.assertEqual(result['status'], 'synced')
        args, kwargs = self.session.post.call_args
        self.assertEqual(args[0], URL)
        self.assertEqual(kwargs['json'], {'keyId': 'one', 'moduleCode': 'NewBF001',
                                          'modify': {'customstr99': 1}, 'subModifyList': []})
        self.assertNotIn('ownerCtId', str(kwargs['json'])); self.assertNotIn('delState', str(kwargs['json']))

    def test_status_sync_disabled_unreturned_or_changed_owner_never_writes(self):
        for field, row in [(empty_document()['marketing_field'], record()),
                           (mapping(), dict(record(), marketing_field_present=False)),
                           (mapping(), dict(record(), ownerCtId='other'))]:
            CustomerStatusGateway(self.client, field, lambda: row, self.session).sync_draft(record())
        self.session.post.assert_not_called()

    def test_status_sync_preserves_newer_sent_reply_and_do_not_contact(self):
        for value in ('2', '3', '4'):
            row = dict(record(), marketing_value=value)
            result = CustomerStatusGateway(self.client, mapping(), lambda: row, self.session).sync_draft(row)
            self.assertEqual(result['status'], 'superseded')
        self.session.post.assert_not_called()

    def test_unknown_marketing_value_conflicts_and_existing_draft_is_idempotent(self):
        for value, expected in [('unknown', 'conflict'), ('1', 'synced')]:
            row = dict(record(), marketing_value=value)
            result = CustomerStatusGateway(self.client, mapping(), lambda: row, self.session).sync_draft(row)
            self.assertEqual(result['status'], expected)
        self.session.post.assert_not_called()

    def test_status_write_failure_never_reports_success(self):
        self.session.post.return_value = FakeResponse(data={'code': '-1'})
        self.assertEqual(CustomerStatusGateway(self.client, mapping(), record, self.session).sync_draft(record())['status'], 'failed')
        self.session.post.return_value = FakeResponse(data={'code': '0'})
        self.assertEqual(CustomerStatusGateway(self.client, mapping(), record, self.session).sync_draft(record())['status'], 'uncertain')

    def test_mapping_cannot_target_existing_state_owner_or_delete_fields(self):
        for name in ('custState', 'custStage', 'ownerCtId', 'delState', 'customstr2'):
            document = empty_document(); document['marketing_field'] = dict(mapping(), field_code=name)
            with self.assertRaises(ValueError):
                validate(document)

    def test_do_not_contact_marketing_status_blocks_generation(self):
        row = dict(record(), marketing_value='4')
        result = eligibility(row, empty_document()['rules'], marketing_field=mapping())
        self.assertEqual(result['status'], 'blocked')

    def test_local_event_retains_draft_and_independent_sync_results(self):
        store = ResearchStore(self.root, 'one'); row = record()
        identity = store.create_event(row, {'content': {'subject': 'Fixture'}}, 'Verified')
        store.event_status(identity, 'synced', 'track-id')
        store.customer_status_sync(identity, 'pending_configuration')
        event = store.event(row, identity)
        self.assertFalse(event['sent']); self.assertEqual(event['draft']['content']['subject'], 'Fixture')
        summary = store.events(row)[0]
        self.assertEqual(summary['status'], 'synced'); self.assertEqual(summary['customer_sync'], 'pending_configuration')
        self.assertEqual(summary['marketing_status'], 'draft_generated')

    def test_local_report_accumulates_without_deleting_rows_or_evaluating_crm_formulas(self):
        row = record(); row['custName'] = '=1+1'; row['eligibility'] = {'status': 'review', 'reason': '核实'}
        report = PrivateCustomerReport('one'); path = report.sync(self.root/'selected', [row])
        changed = dict(row, custName='Updated'); report.sync(self.root/'selected', [changed])
        second = dict(row, id='second'); report.sync(self.root/'selected', [second])
        book = load_workbook(path)
        try:
            self.assertEqual(book.active.max_row, 3)
            self.assertEqual(book.active['B2'].value, 'Updated')
            self.assertEqual(book.active['B3'].data_type, 's')
            self.assertEqual(book.active['B3'].value, '=1+1')
        finally:
            book.close()
        self.assertNotEqual(path, report.sync(self.root/'new-selected', [row]))


if __name__ == '__main__':
    unittest.main()
