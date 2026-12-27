"""Shared reference wiring and bounded fallbacks; fictional companies, zero paid APIs."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from modules.marketing.business_reference import (load_reference, marketing_context, template_reference,
    compact_analysis, validate_marketing_copy, referenced_models, ModelMentionedError, MAX_CONTEXT_CHARS)
from modules.private_development.research import CustomerResearch, TEMPLATES
from modules.private_development.policy import normalize
from modules.marketing.service import AcquisitionService
from modules.marketing.profiles import DEFAULT_PROFILE
from modules.marketing.store import MarketingStore
from modules.marketing.providers import Credentials, ProviderError
from test_marketing_acquisition import analysis, PAGES

CASES = (
    ('automation', 'We manufacture industrial automation control cabinets and PLC panels.', 'din_rail', 'din-rail-power'),
    ('lighting', 'We design outdoor LED luminaires and commercial lighting systems.', 'led', 'outdoor-led-power'),
    ('medical', 'We manufacture medical diagnostic instruments for clinical laboratories.', 'medical', 'medical-power'),
    ('unrelated', 'We provide translation and copyediting services for fiction publishers.', None, 'classic-brand'),
)
KEYS = ('subject','hero_title','hero_highlight','hero_description','intro','fit_reason','next_step','cta_label','closing')


class MarketingReferenceTests(unittest.TestCase):
    def test_reference_is_bounded_and_category_topics_are_not_customer_facts(self):
        for name, text, expected, _ in CASES:
            with self.subTest(name=name):
                context=marketing_context(text)
                self.assertLessEqual(len(json.dumps(context,ensure_ascii=False)),MAX_CONTEXT_CHARS)
                self.assertIn('authorized distributor',context['positioning'])
                ids=[c['id'] for c in context['candidate_categories']]
                self.assertIn(expected,ids) if expected else self.assertFalse(ids)
                if expected is None:self.assertIn('exploratory',context['relevance_note'])
                self.assertNotIn('facts',context)

    def test_led_does_not_match_unrelated_word(self):
        self.assertFalse(marketing_context('We edit ledgers and distribute novels.')['candidate_categories'])

    def test_missing_invalid_and_oversized_reference_fall_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.assertEqual(marketing_context('PLC',root=root),{})
            for raw in ('[broken','company = 42','x="'+'x'*21000+'"'):
                (root/'company.toml').write_text(raw,encoding='utf-8')
                self.assertEqual(marketing_context('PLC',root=root),{})

    def test_template_inventory_matches_actual_editor_and_excludes_copy_claims(self):
        self.assertIn('medical-power',TEMPLATES)
        for _,_,_,template in CASES:
            record=template_reference(template)
            self.assertTrue(record['showcase_models']);self.assertEqual(record['id'],template)
            self.assertNotIn('competitive',json.dumps(record))
            self.assertNotIn('intro',record)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/'templates.json').write_text('{"format":1,"source_sha256":"stale"}',encoding='utf-8')
            self.assertEqual(template_reference('medical-power',tmp),{})

    def test_only_template_products_and_identity_fields_enter_draft(self):
        snapshot=Mock(version='fixture-version')
        def get(identity,version):
            return {'brand':'MEANWELL','model':identity.model,'family':'Fixture','category':'DIN Rail',
                    'price':'12.30','availability':'100 in stock','quoteDate':'2024-01-01','certification':'unverified'}
        snapshot.get_product.side_effect=get
        context=marketing_context('PLC control cabinet','din-rail-power',catalog_provider=lambda:snapshot)
        self.assertEqual([p['model'] for p in context['showcase_product_records']],context['selected_template']['showcase_models'])
        self.assertTrue(all(set(p)=={'brand','model','family','category'} for p in context['showcase_product_records']))
        self.assertNotIn('12.30',json.dumps(context));self.assertNotIn('100 in stock',json.dumps(context))

    def test_unavailable_catalog_is_nonfatal(self):
        context=marketing_context('medical instruments','medical-power',catalog_provider=Mock(side_effect=ValueError('unavailable')))
        self.assertEqual(context['showcase_product_records'],[])
        self.assertEqual(context['selected_template']['id'],'medical-power')

    def test_headless_server_uses_release_verified_inventory_without_renderer_js(self):
        with tempfile.TemporaryDirectory() as tmp,patch('modules.marketing.business_reference.TEMPLATE_SOURCE',Path(tmp)/'absent.js'):
            self.assertTrue(template_reference('medical-power')['showcase_models'])

    def test_low_relevance_omits_unrelated_star_models_without_changing_editor_template(self):
        catalog=Mock()
        context=marketing_context(CASES[-1][1],'classic-brand',catalog_provider=catalog)
        self.assertEqual(context['selected_template']['showcase_models'],[])
        self.assertEqual(context['showcase_product_records'],[]);catalog.assert_not_called()
        self.assertTrue(template_reference('classic-brand')['showcase_models'])

    def test_no_contacts_or_internal_notes_in_analysis_summary(self):
        brief=compact_analysis({'inferences':['Maybe needs a driver'],'questions':['Which dimming method?'],
                                'contacts':['private@example.invalid'],'lastTrackInfo':'private CRM note','sources':['raw pages']})
        self.assertEqual(set(brief),{'inferences','questions'})

    def test_unrelated_office_guesses_are_not_recycled_into_copy(self):
        analysis={'facts':[{'dimension':'website','quote':CASES[-1][1]}],
                  'writing_advice':['Ask about laptops and monitors.','Ask whether procurement is relevant.']}
        self.assertEqual(compact_analysis(analysis)['writing_advice'],['Ask whether procurement is relevant.'])
        with self.assertRaises(ValueError):validate_marketing_copy({'intro':'Do your editors need laptop adapters?'},{},analysis)
        validate_marketing_copy({'intro':'Do you handle power supply procurement?'},{},analysis)
        validate_marketing_copy({'intro':'Would your monitoring systems have any DC supply requirements?'},{},analysis)
        analysis['facts'][0]['quote']='We manufacture desktop workstations.'
        validate_marketing_copy({'intro':'Does your workstation range need internal power supplies?'},{},analysis)

    def test_unsupported_promises_are_rejected_without_mutating_copy(self):
        for text in ('We have these in stock.','Delivery within 3 days.','Get 20% discount.',
                     'We offer 24/7 support.','Our products are certified for all medical devices.','We are the exclusive distributor.'):
            copy={'intro':text};original=deepcopy(copy)
            with self.subTest(text=text),self.assertRaises(ValueError):validate_marketing_copy(copy)
            self.assertEqual(copy,original)
        validate_marketing_copy({'intro':'KULON is an authorized MEAN WELL distributor.',
                                 'next_step':'Which safety standards and leakage current limits does your device require?'})
        reference=marketing_context(CASES[2][1],'medical-power')
        with self.assertRaises(ModelMentionedError):
            validate_marketing_copy({'fit_reason':'Medical enclosed designs like MSP-100-12 fit your device.'},reference)
        with self.assertRaises(ModelMentionedError):
            validate_marketing_copy({'fit_reason':'Our MSP-100 suits your device.'},reference)
        # A bare prefix is also a protocol, a software system or a service name, so it
        # stays allowed; only codes are rejected. This is the KNX false positive.
        validate_marketing_copy({'fit_reason':'Medical enclosed designs like MSP and RPS fit your device.'},reference)
        knx={'selected_template':template_reference('knx-power')}
        validate_marketing_copy({'intro':'We supply KNX power supplies and KNX bus drivers for KNX projects.'},knx)
        with self.assertRaises(ModelMentionedError):
            validate_marketing_copy({'intro':'The KNX-20E-640 sits on your KNX bus.'},knx)
        self.assertEqual(referenced_models({'intro':'The KNX-20E-640 sits on your KNX bus.'},knx),
                         ['KNX-20E-640'])
        self.assertEqual(referenced_models({'intro':'We supply KNX power supplies.'},knx), [])
        validate_marketing_copy({'fit_reason':'Could we discuss the medical power category against your device requirements?'},reference)

    def test_private_analysis_and_body_share_reference_and_preserve_template_policy(self):
        for name,text,category,template in CASES:
            with self.subTest(name=name):
                row=normalize({'key_id':name,'custName':'Fictional '+name,'web':'https://fixture.invalid',
                               'countryId':'DE','industry':'Fixture','contName':'','mailAddress':''})
                # Reference wiring still requires a page belonging to this company.
                reader=Mock();reader.read.return_value={'url':'https://fixture.invalid','text':'Fictional '+name+'. '+text,'links':[]}
                ai=Mock();ai.complete.side_effect=[({'facts':[{'source_id':0,'text':text,'quote':text}],
                    'inferences':['Possible category need; not a purchase intent.'],'questions':['Confirm application needs.'],
                    'writing_advice':['Use one sourced business fact.'],'strategy':{'type':'首次触达','template_id':template,'reason':'Ask an exploratory application question.'}},{}),
                    ({k:'Fixture '+k for k in KEYS},{})]
                research=CustomerResearch(Mock(),reader,ai)
                result=research.analyze(row,campaign={'objective':'first_contact','dimensions':['website'],'collect_contacts':False})
                draft=research.draft(row,result)
                before,after=ai.complete.call_args_list
                self.assertEqual(before.args[1]['kulon_reference']['version'],after.args[1]['kulon_reference']['version'])
                self.assertEqual(after.args[1]['analysis_recommendations']['writing_advice'],result['writing_advice'])
                self.assertEqual(after.args[1]['kulon_reference']['selected_template']['id'],template)
                self.assertEqual(draft['models'],[]);self.assertEqual(draft['product_policy'],'template_default')

    def _knx_research(self, drafts):
        """Analyze a KNX distributor once, then queue the draft replies."""
        row=normalize({'key_id':'knx','custName':'Fictional KNX Integrator','web':'https://fixture.invalid',
                       'countryId':'IT','industry':'Fixture','contName':'','mailAddress':''})
        reader=Mock();reader.read.return_value={'url':'https://fixture.invalid',
            'text':'Fictional KNX Integrator. We integrate KNX building control in Italy.','links':[]}
        ai=Mock();ai.complete.side_effect=[({'facts':[{'source_id':0,'text':'We integrate KNX building control.',
                'quote':'We integrate KNX building control in Italy.'}],
            'inferences':['Possible KNX power supply need; not a purchase intent.'],'questions':['Confirm KNX projects.'],
            'writing_advice':['Use one sourced fact.'],'strategy':{'type':'首次触达','template_id':'knx-power','reason':'Ask about KNX projects.'}},{}),
            *drafts]
        research=CustomerResearch(Mock(),reader,ai)
        analysis=research.analyze(row,campaign={'objective':'first_contact','dimensions':['website'],'collect_contacts':False})
        return research,row,analysis

    def test_model_code_in_body_is_reworded_once_instead_of_blocking(self):
        clean={'subject':'KNX power supplies','intro':'We supply KNX bus power supplies for KNX projects.','closing':'Fixture closing'}
        research,row,analysis=self._knx_research([
            ({'subject':'KNX power supplies','intro':'Our KNX-20E-640 fits your bus.','closing':'Fixture closing'},{}),
            (clean,{})])
        seen=[]
        draft=research.draft(row,analysis,progress=seen.append)
        self.assertEqual(draft['content'],clean);self.assertEqual(draft['content_notes'],[])
        self.assertIn('正文提到型号，正在按产品类别重写…',seen)

    def test_draft_is_kept_with_a_note_when_the_rewrite_still_names_a_code(self):
        dirty={'subject':'KNX power supplies','intro':'Our KNX-20E-640 still fits your bus.','closing':'Fixture closing'}
        research,row,analysis=self._knx_research([(dirty,{}),(dirty,{})])
        draft=research.draft(row,analysis)
        # The salesperson reaches the editor and is told what to fix; the draft is not lost.
        self.assertEqual(draft['content'],dirty)
        self.assertEqual(len(draft['content_notes']),1)
        self.assertIn('KNX-20E-640',draft['content_notes'][0])

    def test_missing_reference_keeps_both_private_ai_calls_working(self):
        from test_private_research import record
        reader=Mock();reader.read.return_value={'url':'https://fixture.example','text':record()['custName']+'. '+CASES[0][1],'links':[]}
        ai=Mock();ai.complete.side_effect=[({'facts':[{'source_id':0,'text':CASES[0][1],'quote':CASES[0][1]}],
             'strategy':{'type':'首次触达','template_id':'din-rail-power','reason':'Confirm application'}},{}),({k:'Fixture '+k for k in KEYS},{})]
        with patch('modules.private_development.research.marketing_context',return_value={}):
            researcher=CustomerResearch(Mock(),reader,ai);result=researcher.analyze(record(),campaign={'objective':'first_contact','dimensions':['website'],'collect_contacts':False})
            self.assertEqual(researcher.draft(record(),result)['product_policy'],'template_default')

    def test_new_acquisition_analysis_and_draft_receive_shared_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            service=AcquisitionService(MarketingStore(Path(tmp)/'fixture.sqlite3'),Mock(),Mock(),Credentials('https://invalid.example','fixture','fixture'))
            profile=deepcopy(DEFAULT_PROFILE);identity='fixture-new'
            service.leads[identity]={'id':identity,'name':'Fictional Fixture Automation GmbH','url':'https://fixture.example',
                'country':'德国','profile':profile,'pages':deepcopy(PAGES),'analysis_model':service.model}
            with patch('modules.marketing.service.AIClient.complete',return_value=(analysis(profile),{})) as complete:
                service.analyze(identity)
                self.assertTrue(all('kulon_reference' in call.args[1] for call in complete.call_args_list))
                self.assertTrue(any('confirmed_values' in call.args[1]['kulon_reference'] for call in complete.call_args_list))
                for call in complete.call_args_list:
                    group=call.args[1]['rules']
                    relevant=any(r['id'] in ('industries','company_types','product_lines','applications') or r.get('kind')=='relevance' for r in group)
                    if not relevant:self.assertEqual(call.args[1]['kulon_reference'],{})
            service.leads[identity]['reviewed']=True
            with patch('modules.marketing.service.AIClient.complete',return_value=({k:'Fixture '+k for k in KEYS},{})) as complete:
                service.first_marketing(identity)
                self.assertIn('selected_template',complete.call_args.args[1]['kulon_reference'])
                self.assertIn('analysis_recommendations',complete.call_args.args[1])
            unsafe={k:'Fixture '+k for k in KEYS};unsafe['intro']='We have these in stock.'
            with patch('modules.marketing.service.AIClient.complete',return_value=(unsafe,{})):
                # Unverified commitments no longer block: the draft opens and the
                # promise is named as a note the salesperson fixes in the editor.
                draft=service.first_marketing(identity)
            self.assertTrue(draft['content']['intro'].startswith('We have these in stock.'))
            self.assertTrue(any('未经核实' in note for note in draft['content_notes']))
            self.assertEqual(service.leads[identity]['draft']['content'],draft)


if __name__=='__main__':unittest.main()
