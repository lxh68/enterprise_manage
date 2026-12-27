"""Source-only local UI review. Synthetic customers/AI; never contacts CRM or AI APIs.

Run with the approved Python, optionally --browser --port 18762 for browser QA.
Native mode needs the existing staged tkwry package on PYTHONPATH.
"""
from copy import deepcopy
from pathlib import Path
import argparse
import json
import sys
import time
from types import SimpleNamespace
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modules.private_development.campaign import campaign_options
from modules.private_development.filters import account_region, validate_filters
from modules.private_development.policy import normalize

USER = {'username': 'preview', 'display_name': '欧洲业务 · 模拟验证', 'role': 'salesperson', 'region': '欧洲区'}


class FixtureClient:
    token, username = 'synthetic-token', 'preview'

    def __init__(self, invalid_template=False):
        self.invalid_template = invalid_template
        self.filters = validate_filters()
        self.jobs, self.analyses, self.events = {}, {}, {}
        self.calls = []
        self.rows = []
        for i, name in enumerate(('Nordwerk Control Systems', 'Lumen Engineering BV', 'Rhein Automation GmbH',
                                  'Atlas Panel Solutions', 'Vesta Industrial Lighting', 'Elbe Manufacturing',
                                  'Delta Electric Systems', 'Westhaven Technology', 'Nexus Process Control',
                                  'Orion Cabinet Engineering', 'Nova Industrial Solutions', 'Greenfield Automation')):
            row = normalize({'key_id': f'fixture-{i}', 'custName': name, 'billCode': f'DE-TEST-{i+1:03}',
                             'ownerCtId': 'fixture-europe-d1', 'custState': '1', 'custStage': '15',
                             'seasFlag': '1', 'delState': '0', 'countryId': 'DE' if i%2==0 else 'NL',
                             'industry': '工业自动化', 'productRange': '工业控制柜、导轨电源',
                             'contName': 'Alex Example', 'mailAddress': f'contact{i}@example.invalid',
                             'web': 'https://example.invalid', 'lastTrackDate': '2026-08-12',
                             '_convert': {'ownerCtId':'欧洲D1（模拟）','countryId':'德国' if i%2==0 else '荷兰',
                                          'custState':'线索' if i!=2 else '成交','custStage':'潜在客户','industry':'工业自动化'}})
            row.update(eligibility={'status': 'active' if i==2 else 'eligible', 'reason':'模拟：正在交易' if i==2 else '模拟：通过初筛'},
                       screening={'matched':True,'pending':False,'reasons':[]})
            if i==0:
                row['lastTrackDate']='2026-01-10'
            elif i==1:
                row.update(lastTrackDate='',lastTrackInfo='从未跟进')
            elif i==3:
                row['labels']['custState']='成交'
            elif i==4:
                row.update(lastTrackDate='',lastTrackInfo='')
            self.rows.append(row)

    def call(self, operation, data):
        action = operation.removeprefix('private_development.')
        self.calls.append((action, deepcopy(data)))
        if action == 'filters':
            return {'filters':deepcopy(self.filters), 'region_scope':account_region(USER)}
        if action == 'save_filters':
            self.filters = validate_filters(data['filters'])
            return self.call('private_development.filters', {})
        if action == 'customers':
            time.sleep(1.3)  # Visible centered loading, with no external request.
            from modules.private_development.filters import evaluate_filters
            rows = [deepcopy(r) for r in self.rows if evaluate_filters(r, self.filters)['matched']]
            return {'rows':rows[data.get('offset',0):data.get('offset',0)+100], 'total':len(rows),
                    'bound':True,'owners':['fixture-europe-d1'],'region_scope':account_region(USER),
                    'read_at':'2026-10-30T04:30:00+00:00','snapshot':{'cached':not data.get('force_refresh')},
                    'filter_options':{},'filter_conditions':[]}
        if action in ('analyze','draft','sync'):
            if action == 'analyze':
                plan=campaign_options(data['campaign'])
                result={'facts':[{'text':'模拟客户展示了工业控制柜与自动化集成业务。','quote':'Industrial control panels and integration.',
                                  'dimension':'website','url':'https://example.invalid/applications'}],
                        'inferences':['控制柜项目可能需要紧凑型导轨电源，实际需求需向客户确认。'],
                        'questions':['近期是否有需要评估 24V 导轨电源的控制柜项目？'],
                        'contacts':[{'kind':'email','value':'sales@example.invalid','status':'模拟公开信息，待确认','source':'https://example.invalid/contact'}],
                        'strategy':{'type':plan['objective'],'template_id':'din-rail-power','reason':'客户涉及控制柜应用，可从安装空间与可靠性切入。'},
                        'writing_advice':['引用已核实的控制柜业务，说明联系原因。','用简短正文询问供电与安装要求。','以一个具体问题结尾，避免假设客户已有采购计划。'],
                        'clues':[], 'gaps':[{'dimension':'social','reason':'模拟社媒动态尚未核实'}], 'campaign':plan}
                if self.invalid_template:
                    result.update(analysis_status='partial', strategy_status='needs_retry', warnings=[
                        'AI 未推荐有效模板，客户资料与分析已保留；可手动选择内置模板，或重新分析。'])
                    result['strategy']['template_id']=''
                self.analyses[data['customer_id']]=deepcopy(result)
            elif action == 'draft':
                row=next(r for r in self.rows if r['id']==data['customer_id'])
                if row['eligibility']['status']!='eligible':
                    raise ValueError('当前客户正在交易，不生成营销邮件')
                event={'id':uuid4().hex,'created_at':'2026-10-30T04:40:00+00:00','status':'pending_configuration'}
                self.events.setdefault(row['id'],[]).append(event)
                result={'company':row['custName'],'contact':row['contName'],'market':'德国','template_id':data.get('template_id') or 'din-rail-power',
                        'models':[],'product_policy':'template_default','recipient':row['mailAddress'],
                        'content':{'subject':'Power supply selection for control cabinets','intro':'We noticed your work in control panel integration.',
                                   'fit_reason':'Could we support power supply selection for your next panel project?',
                                   'next_step':'What output voltage and mounting space do you typically require?'},
                        'event_id':event['id'],'sync_status':'pending','sync_message':'模拟跟进记录，未写入真实孚盟'}
            else:
                result={'status':'pending','message':'验证模式：未写入真实孚盟。'}
            key=uuid4().hex; self.jobs[key]={'status':'done','progress':'模拟处理完成','result':result}
            return {'job_id':key}
        if action == 'job':
            return deepcopy(self.jobs[data['job_id']])
        if action == 'stop':
            return {'stopping':True}
        if action == 'research':
            return {'analysis':deepcopy(self.analyses.get(data['customer_id'])), 'events':deepcopy(self.events.get(data['customer_id'],[]))}
        raise ValueError('验证模式未开放此操作')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--browser',action='store_true');parser.add_argument('--port',type=int,default=18762)
    parser.add_argument('--invalid-template',action='store_true')
    args=parser.parse_args();client=FixtureClient(args.invalid_template)
    if args.browser:
        from http.server import ThreadingHTTPServer
        from modules.private_development.desktop import AssetHandler
        from modules.private_development.native_bridge import NativePrivateBridge
        bridge=NativePrivateBridge(client,USER,open_email=lambda *_:None)
        class PreviewHandler(AssetHandler):
            def send_header(self,key,value):
                if key=='Content-Security-Policy':value=value.replace("connect-src 'none'","connect-src 'self'")
                super().send_header(key,value)
            def do_GET(self):
                if self.path=='/private/web/api.js' and self.headers.get('Host')==f'127.0.0.1:{self.server.server_port}':
                    body=b"globalThis.PrivateAPI={async call(action,data={}){const r=await fetch('/preview-rpc',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,data})});const v=await r.json();if(!v.ok)throw new Error(v.error.message);return v.result;}};"
                    self.send_response(200);self.send_header('Content-Type','text/javascript');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
                else:super().do_GET()
            def do_POST(self):
                origin=f'http://127.0.0.1:{self.server.server_port}'
                if self.path!='/preview-rpc' or self.headers.get('Host')!=origin[7:] or self.headers.get('Origin')!=origin:
                    self.send_error(403);return
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=131072:self.send_error(400);return
                result=bridge.invoke(json.loads(self.rfile.read(size)))
                body=json.dumps(result,ensure_ascii=False).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        print(f'SYNTHETIC_UI http://127.0.0.1:{args.port}/private/web/',flush=True)
        ThreadingHTTPServer(('127.0.0.1',args.port),PreviewHandler).serve_forever()
    else:
        import tkinter as tk
        from tkinter import ttk
        from ui.private_development_component import PrivateDevelopmentComponent
        root=tk.Tk();root.title('KULON 私域客户开发 · Element Plus 验证（模拟客户 / 模拟 AI）');root.geometry('1480x900')
        ttk.Label(root,text='本地界面验证 · 仅模拟客户和分析，不访问孚盟 / AI，不发送邮件',foreground='#9b691b').pack(fill='x',padx=18,pady=6)
        host=ttk.Frame(root);host.pack(fill='both',expand=True)
        def show_email(draft):
            window=tk.Toplevel(root);window.title('邮件正文联动 · 模拟草稿');window.geometry('780x560')
            box=tk.Text(window,wrap='word',font=('Microsoft YaHei UI',12));box.pack(fill='both',expand=True);box.insert('end',json.dumps(draft,ensure_ascii=False,indent=2))
        app=SimpleNamespace(root=root,current_user=USER,_wb_titles=['私域客户开发','邮件生成器'],output_dir='',
                            _show_workbench_page=lambda _:None,email_component=SimpleNamespace(module=None,apply_marketing=show_email))
        component=PrivateDevelopmentComponent(app,client);component.setup(host);component.on_show()
        root.protocol('WM_DELETE_WINDOW',lambda:(component.close(),root.destroy()));root.mainloop()


if __name__=='__main__':main()
