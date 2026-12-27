"""Explicit opt-in paid model QA with four fictional website texts; no CRM or sending.

Uses only existing configured provider credentials. Never writes keys to reports.
"""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from modules.marketing.providers import Credentials, AIClient, DEFAULT_MODEL, ProviderError
from modules.private_development.research import CustomerResearch
from modules.private_development.policy import normalize

CASES = (
    ('automation','Fictional North Panel Engineering','We manufacture industrial automation control cabinets and PLC panels for equipment builders.'),
    ('lighting','Fictional Luma Design','We design outdoor LED luminaires and dimmable commercial lighting systems for architectural projects.'),
    ('medical','Fictional Clinical Instruments','We manufacture medical diagnostic instruments and laboratory analysers for clinical laboratories.'),
    ('unrelated','Fictional Language Studio','We provide translation and copyediting services for fiction publishers. Our work is delivered as edited manuscripts.'),
)


class Reader:
    def __init__(self,text):self.text=text
    def read(self,url,cancel=None):return {'url':url,'text':self.text,'links':[],'emails':[],'phones':[]}


class NoSearch:
    def search(self,*args,**kwargs):raise AssertionError('Live search is not enabled in this synthetic QA')


class Meter:
    def __init__(self,client):self.client=client;self.requests=0;self.usage=[]
    def complete(self,*args,**kwargs):
        self.requests+=1
        if self.requests>8:raise ValueError('Synthetic QA request budget exceeded')
        try:
            result,usage=self.client.complete(*args,**kwargs);self.usage.append(usage);return result,usage
        except ProviderError as error:
            self.usage.append({'failed':True,**error.details.get('usage',{})});raise


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--live',action='store_true');parser.add_argument('--credentials',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cases',nargs='+',choices=[c[0] for c in CASES],help='Explicitly rerun selected failed synthetic cases only')
    parser.add_argument('--drafts-from',type=Path,help='Reuse a prior synthetic analysis to test only body generation')
    args=parser.parse_args()
    if not args.live:raise SystemExit('Explicit --live is required; up to eight paid AI calls, no customer emails.')
    meter=Meter(AIClient(Credentials.load(args.credentials),DEFAULT_MODEL))
    report={'synthetic_only':True,'model':DEFAULT_MODEL,'crm_requests':0,'search_requests':0,'emails_sent':0,'cases':[]}
    previous={}
    if args.drafts_from:
        saved=json.loads(args.drafts_from.read_text(encoding='utf-8'))
        if saved.get('synthetic_only') is not True:raise SystemExit('Only a prior synthetic QA report is accepted')
        previous={c['id']:c for c in saved['cases']}
        report['analysis_reused_from']=args.drafts_from.name
    args.output.parent.mkdir(parents=True,exist_ok=True)
    def save():
        report.update(ai_requests=meter.requests,usage=meter.usage)
        args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    for case,name,text in CASES:
        if args.cases and case not in args.cases:continue
        print('CASE_START '+case,flush=True);started=time.monotonic()
        row=normalize({'key_id':case,'custName':name,'web':'https://synthetic.example.invalid/',
                       'countryId':'DE','industry':'','productRange':'','contName':'','mailAddress':''})
        researcher=CustomerResearch(NoSearch(),Reader(text),meter)
        result={'id':case,'company':name,'synthetic_website':text}
        try:
            if args.drafts_from:
                saved=previous.get(case,{})
                if saved.get('synthetic_website')!=text or saved.get('company')!=name or not saved.get('analysis'):
                    raise ValueError('No matching synthetic analysis available')
                analysis=saved['analysis']
            else:
                analysis=researcher.analyze(row,campaign={'objective':'first_contact','dimensions':['website'],'collect_contacts':False})
            result['analysis']=analysis
            result['draft']=researcher.draft(row,analysis)
            result['status']='generated_for_review'
        except (ProviderError,ValueError) as error:
            # ProviderError is already sanitised by the existing adapter.
            result.update(status='not_generated',message=str(error)[:250])
        result['elapsed_seconds']=round(time.monotonic()-started,2);report['cases'].append(result);save()
        print('CASE_END '+case+' '+result['status'],flush=True)
    print('SYNTHETIC_QA_RECORDED '+str(args.output),flush=True)
    return 0 if all(c['status']=='generated_for_review' for c in report['cases']) else 1


if __name__=='__main__':raise SystemExit(main())
