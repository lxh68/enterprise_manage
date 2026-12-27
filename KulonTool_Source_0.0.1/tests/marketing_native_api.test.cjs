const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const root=path.join(__dirname,'../modules/marketing/web');
test('navigation retries reads without replaying mutations',async()=>{
  for(const action of ['bootstrap','refresh','plan','resumable','job','discover','analyze','review','draft','save_profile','stop','open_email']) {
    let calls=0;
    const ctx={setTimeout:fn=>fn(),tkwry:{invoke:async()=>{
      if(++calls===1)throw Object.assign(new Error('rpc cancelled by navigation'),{name:'RpcCancelledError'});
      return {ok:true,result:{}};
    }}};
    vm.createContext(ctx);vm.runInContext(fs.readFileSync(path.join(root,'api.js'),'utf8'),ctx);
    if(['bootstrap','refresh','plan','resumable','job'].includes(action)) {await ctx.MarketingAPI.call(action);assert.equal(calls,2);}
    else {await assert.rejects(ctx.MarketingAPI.call(action));assert.equal(calls,1);}
  }
});
test('transport busy backs off and retries because the call never executed',async()=>{
  const busy={ok:false,error:{message:'服务忙，请稍后重试'}};
  for(const action of ['bootstrap','job','discover','draft']) {
    let calls=0;
    const ctx={setTimeout:fn=>fn(),tkwry:{invoke:async()=>++calls===1?busy:{ok:true,result:{status:'done'}}}};
    vm.createContext(ctx);vm.runInContext(fs.readFileSync(path.join(root,'api.js'),'utf8'),ctx);
    assert.equal((await ctx.MarketingAPI.call(action)).status,'done');assert.equal(calls,2,action);
  }
  let calls=0;
  const ctx={setTimeout:fn=>fn(),tkwry:{invoke:async()=>{calls++;return busy;}}};
  vm.createContext(ctx);vm.runInContext(fs.readFileSync(path.join(root,'api.js'),'utf8'),ctx);
  await assert.rejects(ctx.MarketingAPI.call('job'),/服务忙/);assert.equal(calls,4);
  // An account-level busy answer means something else is running: no blind retry.
  let side=0;
  const ctx2={setTimeout:fn=>fn(),tkwry:{invoke:async()=>{side++;return {ok:false,error:{message:'当前账号已有营销任务，请等待完成'}};}}};
  vm.createContext(ctx2);vm.runInContext(fs.readFileSync(path.join(root,'api.js'),'utf8'),ctx2);
  await assert.rejects(ctx2.MarketingAPI.call('draft'),/已有营销任务/);assert.equal(side,1);
});
function workflow(options={}) {
  let state;const timers=[],calls=[];
  const snapshot={profiles:{p:{name:'p',is_enabled:true}},rows:[{id:'a',name:'Alpha',country:'德国',analysis:null},{id:'b',name:'Beta',country:'法国',analysis:{decision:{grade:'排除'}}}],models:['deepseek-v4-pro'],default_profile:{regions:[],countries:['DE']}};
  const ctx={console,setTimeout:fn=>timers.push(fn),clearTimeout:()=>{},ElementPlus:{},ElementPlusLocaleZhCn:{},
    MarketingAPI:{call:async(action,data)=>{calls.push({action,data});
      if(options.call) {const override=await options.call(action,data,snapshot);if(override!==undefined)return override;}
      if(action==='bootstrap' || action==='refresh')return snapshot;
      if(action==='job')return {status:'done',snapshot,draft_key:'native-key'};
      return {job_id:'job1'};
    }}};
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(root,'../../private_development/web/vendor/vue.runtime.global.prod.js'),'utf8'),ctx);
  vm.runInContext(fs.readFileSync(path.join(root,'template-picker.js'),'utf8'),ctx);
  ctx.Vue={...ctx.Vue,onMounted:()=>{},onBeforeUnmount:()=>{},createApp:d=>({component(){return this;},use(){return this;},mount(){state=d.setup();}})};
  vm.runInContext(fs.readFileSync(path.join(root,'app.js'),'utf8'),ctx);
  return {state,calls,timers,snapshot};
}
test('customer search and status filters preserve selection',async()=>{
  const {state:s}=workflow();await s.bootstrap();
  assert.equal(s.selected.value.id,'a');
  s.query.value='Beta';assert.equal(s.filtered.value.length,1);
  s.query.value='';s.grade.value='排除';assert.equal(s.filtered.value[0].id,'b');
  s.grade.value='全部判断';s.status.value='待分析';assert.equal(s.filtered.value[0].id,'a');
});
test('candidate pages merge before display and stars can be filtered',async()=>{
  const {state:s,calls,snapshot}=workflow({call:async(action,data)=>{
    if(action==='page')return {rows:[{id:'b',name:'Beta',country:'法国',analysis:null}],page_cursor:null};
    if(action==='star') {snapshot.rows[0].starred=data.starred;return {id:data.id,starred:data.starred};}
  }});
  snapshot.rows=snapshot.rows.slice(0,1);snapshot.page_cursor='next-page';
  await s.bootstrap();
  assert.equal(s.state.rows.length,2);
  assert.ok(calls.some(call=>call.action==='page' && call.data.cursor==='next-page'));
  await s.toggleStar(s.state.rows[0]);
  s.starFilter.value='仅看星标';
  assert.equal(s.filtered.value.map(row=>row.id).join(','),'a');
  await s.refresh();
  assert.equal(s.filtered.value[0].starred,true);
});
test('job completion supplies a native draft key and never sends mail',async()=>{
  const {state:s,calls,timers}=workflow();await s.bootstrap();
  await s.start('draft',{id:'a'});assert.equal(s.busy.value,true);
  await timers.shift()();assert.equal(s.busy.value,false);assert.equal(s.draftKey.value,'native-key');
  await s.openEmail();assert.equal(s.draftKey.value,'');
  assert.equal(calls.at(-1).action,'open_email');assert.equal(calls.at(-1).data.draft_key,'native-key');
  assert.ok(!calls.some(c=>c.action==='send'));
});
test('production scripts parse and precompiled template avoids runtime compilation',()=>{
  for(const file of ['api.js','app.js','view.js'])new vm.Script(fs.readFileSync(path.join(root,file),'utf8'));
  const compiled=fs.readFileSync(path.join(root,'view.js'),'utf8');
  assert.ok(compiled.includes('KulonMarketingRender'));assert.ok(!compiled.includes('new Function'));
});

test('review has a pending state and displays persisted per-item results',async()=>{
  const report={allowed:true,summary:'核实通过',checks:[{id:'registry',label:'孚盟客户库',status:'passed',message:'核查通过'}]};
  const {state:s,timers}=workflow({call:async(action,data,snapshot)=>{
    if(action==='job') {snapshot.rows[0].verification=report;return {status:'done',snapshot};}
  }});
  await s.bootstrap();await s.start('review',{id:'a'});
  assert.equal(s.verificationBusy.value,true);
  await timers.shift()();
  assert.equal(s.verificationBusy.value,false);assert.equal(s.verificationDialog.value,true);
  assert.equal(s.verification.value.checks[0].message,'核查通过');
});

test('old backend failure cannot restore a stale approval after refresh',async()=>{
  const {state:s,timers,snapshot}=workflow({call:async action=>action==='job'?{status:'error',message:'孚盟全公司客户数据不完整'}:undefined});
  snapshot.rows[0].reviewed=true;snapshot.rows[0].can_market=true;
  await s.bootstrap();await s.start('review',{id:'a'});await timers.shift()();
  assert.equal(s.selected.value.reviewed,false);assert.equal(s.selected.value.can_market,false);
  assert.equal(s.verification.value.allowed,false);assert.equal(s.verificationDialog.value,true);
  assert.equal(s.busy.value,false);
});

test('failure snapshot stays bound to the submitted customer after selection changes',async()=>{
  const {state:s,timers}=workflow({call:async(action,data,snapshot)=>{
    if(action==='job') {snapshot.rows[0].verification={allowed:false,summary:'域名重复',checks:[{id:'registry',status:'blocked',message:'域名重复'}]};return {status:'error',message:'孚盟域名重复',snapshot};}
  }});
  await s.bootstrap();await s.start('review',{id:'a'});s.choose({id:'b'});await timers.shift()();
  assert.equal(s.verificationCustomer.value.id,'a');assert.equal(s.selected.value.id,'b');
  assert.equal(s.verification.value.summary,'域名重复');assert.equal(s.verificationBusy.value,false);
});

test('new prospect drafts use the selected template and changes discard stale drafts',async()=>{
  const {state:s,snapshot,calls,timers}=workflow();
  snapshot.templates=[{id:'din-rail-power'},{id:'enclosed-power'}];
  snapshot.rows[0].analysis={template_recommendation:{template_id:'din-rail-power',source:'ai'},strategy:{template_id:'din-rail-power'}};
  await s.bootstrap();assert.equal(s.selectedTemplate.value,'din-rail-power');
  s.selectTemplate('enclosed-power');await s.generateDraft();
  assert.equal(calls.find(c=>c.action==='draft').data.template_id,'enclosed-power');
  await timers.shift()();assert.equal(s.draftKey.value,'native-key');
  s.restoreTemplate();assert.equal(s.selectedTemplate.value,'din-rail-power');assert.equal(s.draftKey.value,'');
  assert.equal(s.analysis.value.template_recommendation.template_id,'din-rail-power');
  s.selectTemplate('');assert.equal(s.templateReady.value,false);
});
