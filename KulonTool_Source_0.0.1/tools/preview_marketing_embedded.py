"""Local synthetic preview; never connects to search, AI, CRM or mail services."""
from copy import deepcopy
import argparse
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modules.marketing.desktop import AssetHandler
from modules.marketing.profiles import DEFAULT_PROFILE, TITLES, OPTIONS
from modules.marketing.native_bridge import MODELS
from modules.marketing.rules import RULE_VERSION
from modules.marketing.template_selection import template_options

profile = deepcopy(DEFAULT_PROFILE)
analysis = {'rules_version': RULE_VERSION, 'fit': '官网展示工业控制柜与设备集成业务，存在电源选型及配套供货的交叉关联。',
            'facts': ['企业官网展示自动化控制柜设计与工业设备集成服务。', '产品页面列出设备电气与控制系统的项目案例。'],
            'inferences': ['可能需要用于设备配套的工业电源，实际规格及采购计划待进一步确认。'],
            'decision': {'grade': '优先推荐', 'judgments': [{'id': 'industries', 'title': '目标行业', 'status': '符合', 'evidence': '测试官网的工业自动化页面'}]},
            'strategy': {'reason': '从控制柜电源选型与供货支持切入，以一个具体问题开启沟通。', 'models': [], 'template': '工业电源方案'},
            'evidence': '仅供本地界面验证的虚构资料，不代表真实客户或业务结果。'}
analysis['grounded_facts']=[{'text':analysis['facts'][0], 'evidence':[{'quote':'Industrial control panels and integration.', 'url':'https://example.test/about'}]}]
analysis['template_recommendation']={'template_id':'din-rail-power','source':'ai','reason':analysis['strategy']['reason']}
rows = []
for i, name in enumerate(['Nordwerk Automation GmbH', 'Lumen Controls B.V.', 'Atelier Industrial Systems', 'Vela Lighting Solutions', 'Hansa Engineering Group']):
    rows.append(dict(id=str(i), name=name, country=['德国','荷兰','法国','意大利','德国'][i],
        customer_type='工程商', size='51–200 人', website='example.test', duplicate='待后台核查', owner='待核实',
        score=86-i*3, reviewed=i==0, analysis_current=True, can_market=i==0, analysis=analysis if i<2 else None,
        contact_details='具名联系人／职位尚未核实；公开邮箱不代表采购负责人邮箱。',email_advice='正文围绕客户官网已核实业务，简短询问配套电源需求。'))
    rows[-1]['pages']=[{'url':'https://example.test/contact','emails':['sales@example.test'],'phones':['+49 12345678']}]
snapshot = dict(profiles={profile['name']:profile},rows=rows,models=MODELS,titles=TITLES,options=OPTIONS,
    default_profile=profile,email_available=True,region='欧洲区 · 本地预览',model=MODELS[-1],
    channel_stats={},templates=template_options(),report_path='本地预览 · 不写入客户统计表',report_error='')
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--review-result',choices=('passed','unavailable'),default='passed')
args=parser.parse_args() if __name__=='__main__' else parser.parse_args([])
script = 'const previewFailure = '+str(args.review_result=='unavailable').lower()+'; const sample = '+json.dumps(snapshot,ensure_ascii=False)+';\n'+'''
let previewAction='',previewId='',previewPolls=0;
globalThis.tkwry={async invoke(name,{payload:{action,data}}){
  let result=sample;
  if(action==='plan') result=[{gl:'de',channel:'企业官网',page:1,q:'industrial automation control cabinet Germany'}];
  if(action==='resumable')result=null;
  if(action==='save_profile'){sample.profiles[data.profile.name]=data.profile;result=sample;}
  if(['discover','analyze','review','draft'].includes(action)){
    previewAction=action;previewId=data.id;previewPolls=0;result={job_id:'preview-job'};
  }
  if(action==='job'){
    if(previewAction==='review' && ++previewPolls<5) result={status:'running',progress:'正在读取孚盟全公司客户库并核对域名、名称和公开邮箱…'};
    else {
      if(previewAction==='review') {
        const row=sample.rows.find(row=>row.id===previewId);
        row.reviewed=row.can_market=!previewFailure;
        row.verification={allowed:!previewFailure,checked_at:'2026-11-04 10:30:00（虚构预览）',summary:previewFailure?'读取孚盟客户库超时，请稍后重新核实':'核实通过，可以生成首次营销草稿。',checks:[
          {id:'analysis',label:'客户分析',status:'passed',message:'已有客户分析。'},
          {id:'rules',label:'判断规则',status:'passed',message:'分析使用当前规则。'},
          {id:'country',label:'国家与业务区域',status:'passed',message:'客户所在国家已通过账号业务区域核验。'},
          {id:'registry',label:'孚盟全公司客户库',status:previewFailure?'blocked':'passed',message:previewFailure?'读取超时，无法确认数据完整性。':'已成功读取完整快照，未发现相同记录。'}]};
      }
      result=previewAction==='review' && previewFailure?{status:'error',snapshot:sample,message:'读取孚盟客户库超时，请稍后重新核实'}:{status:'done',snapshot:sample};
    }
  }
  return {ok:true,result};
}};
'''
script += (Path(__file__).resolve().parents[1]/'modules/marketing/web/api.js').read_text(encoding='utf-8-sig')


class PreviewHandler(AssetHandler):
    def do_GET(self):
        if self.path == '/marketing/web/api.js' and self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}':
            content=script.encode()
            self.send_response(200)
            self.send_header('Content-Type','text/javascript; charset=utf-8')
            self.send_header('Content-Length',str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        else:
            super().do_GET()


if __name__ == '__main__':
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler)
    print(f'http://127.0.0.1:{server.server_port}/marketing/web/',flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
