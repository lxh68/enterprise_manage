const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const root=path.join(__dirname,'../modules/private_development/web');
function api(invoke){
  const context={tkwry:{invoke},setTimeout:fn=>fn()};vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(root,'api.js'),'utf8'),context);
  return context.PrivateAPI;
}
const cancelled=()=>Object.assign(new Error('rpc cancelled by navigation'),{name:'RpcCancelledError'});
test('initial navigation cancellation retries only a read',async()=>{
  let calls=0;const client=api(async()=>{if(++calls===1)throw cancelled();return {ok:true,result:{rows:[]}};});
  assert.equal((await client.call('customers')).rows.length,0);assert.equal(calls,2);
});
test('side effects are never automatically replayed',async()=>{
  for(const action of ['confirm','draft','analyze','sync','save_filters','clear_filters','save_config','open_email']){
    let calls=0;const client=api(async()=>{calls++;throw cancelled();});
    await assert.rejects(client.call(action));assert.equal(calls,1,action);
  }
});
test('permission errors are not retried and no fallback transport exists',async()=>{
  let calls=0;const client=api(async()=>{calls++;return {ok:false,error:{message:'权限已变化'}};});
  await assert.rejects(client.call('bootstrap'),/权限已变化/);assert.equal(calls,1);
});
test('busy responses retry safe actions because busy means the call never executed',async()=>{
  const busy={ok:false,error:{code:'busy',message:'后台繁忙'}};
  for(const action of ['job','research','bootstrap','customers','analyze','draft']){
    let calls=0;const client=api(async()=>++calls===1?busy:{ok:true,result:{status:'done'}});
    assert.equal((await client.call(action)).status,'done');assert.equal(calls,2,action);
  }
  for(const [action,expectedCalls] of [['draft',4],['analyze',4],['job',4]]){
    let calls=0;const client=api(async()=>{calls++;return busy;});
    await assert.rejects(client.call(action),/后台繁忙/);assert.equal(calls,expectedCalls,action);
  }
  for(const action of ['confirm','sync','save_filters','clear_filters','save_config','open_email']){
    let calls=0;const client=api(async()=>{calls++;return busy;});
    await assert.rejects(client.call(action),/后台繁忙/);assert.equal(calls,1,action);
  }
});
test('production scripts parse without a runtime compiler',()=>{
  for(const name of ['api.js','app.js','view.js'])assert.doesNotThrow(()=>new vm.Script(fs.readFileSync(path.join(root,name),'utf8')));
  const compiled=fs.readFileSync(path.join(root,'view.js'),'utf8');
  assert.ok(compiled.includes('KulonPrivateRender'));assert.ok(!compiled.includes('new Function'));
});

function workflow(failAction, customersHandler){
  const calls=[],jobs={};let state;
  const context={console,crypto:require('node:crypto').webcrypto,setTimeout:fn=>fn(),navigator:{clipboard:{writeText:async()=>{}}},
    ElementPlus:{ElMessage:()=>{}},KulonPrivateRender:()=>{},
    PrivateAPI:{async call(action,data){
      calls.push({action,data});
      if(action===failAction)throw new Error('请重新分析');
      if(action==='bootstrap')return {options:{},region_scope:{},filters:{fields:{}}};
      if(action==='customers')return customersHandler?customersHandler(calls):{rows:[],total:0};
      if(action==='analyze'){const id='job-'+calls.length;jobs[id]={status:'done',result:{campaign:data.campaign,facts:[]}};return {job_id:id};}
      if(action==='draft')return {job_id:'draft-job'};
      if(action==='job')return jobs[data.job_id];
      return {};
    }}};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(root,'vendor/vue.runtime.global.prod.js'),'utf8'),context);
  vm.runInContext(fs.readFileSync(path.join(root,'../../marketing/web/template-picker.js'),'utf8'),context);
  context.Vue={...context.Vue,onMounted:()=>{},createApp:definition=>({component(){return this;},use(){return this;},mount(){state=definition.setup();}})};
  vm.runInContext(fs.readFileSync(path.join(root,'app.js'),'utf8'),context);
  return {state,calls,vue:context.Vue};
}
test('failed customer refresh keeps the previous list instead of clearing to zero',async()=>{
  let fail=false;
  const {state}=workflow(null,()=>{ if(fail)throw new Error('后台繁忙');
    return {rows:[{id:'a',custName:'A'}],total:1,bound:true,region_scope:{},read_at:'t1',screening_summary:{}}; });
  await state.refresh();
  assert.equal(state.total.value,1);assert.equal(state.rows.value.length,1);assert.equal(state.focused.value.id,'a');
  fail=true;await state.refresh();
  assert.equal(state.total.value,1,'total must keep the previous value');
  assert.equal(state.rows.value.length,1,'rows must keep the previous value');
  assert.equal(state.focused.value.id,'a','focus must be restored');
  assert.match(state.error.value,/后台繁忙/);
});
function row(id,objective){return {id,custName:id,eligibility:{status:'eligible'},campaign_recommendation:{objective,reason:'Fixture history'}};}
test('batch submits each customer objective separately and preserves manual changes on revisits',async()=>{
  const {state,calls}=workflow();state.selectionChanged([row('a','reactivation'),row('b','reorder')]);state.go(1);
  assert.equal(state.currentDirection.value.objective,'reactivation');
  state.setDirection('cross_sell');state.go(0);state.go(1);
  assert.equal(state.currentDirection.value.objective,'cross_sell');
  assert.equal(state.customerCampaigns.b.objective,'reorder');
  await state.analyze();
  const analyses=calls.filter(c=>c.action==='analyze');assert.equal(analyses.length,2);
  assert.deepEqual(analyses.map(c=>[c.data.customer_id,c.data.campaign.objective]),[['a','cross_sell'],['b','reorder']]);
  assert.equal(state.results.a.analysis.campaign.objective,'cross_sell');
  state.campaignCustomer.value='a';state.restoreDirection();assert.equal(state.currentDirection.value.objective,'reactivation');
  assert.equal(Object.keys(state.results).length,0);
});
test('unknown history requires a deliberate choice and deselection discards stale objectives',async()=>{
  const {state,calls}=workflow();state.selectionChanged([row('a',''),row('b','reorder')]);state.go(1);
  assert.equal(state.directionsReady.value,false);await state.analyze();assert.equal(calls.length,0);
  state.setDirection('first_contact');assert.equal(state.directionsReady.value,true);
  state.selectionChanged([row('b','reorder')]);assert.equal(state.customerCampaigns.a,undefined);
  state.selectionChanged([row('a','reactivation'),row('b','reorder')]);
  assert.equal(state.customerCampaigns.a.objective,'reactivation');
});
test('changing evidence invalidates earlier analyses without changing per-customer objectives',async()=>{
  const {state,vue}=workflow();state.selectionChanged([row('a','reactivation')]);state.go(1);await state.analyze();
  assert.equal(Object.keys(state.results).length,1);state.campaign.dimensions=['website'];await vue.nextTick();
  assert.equal(Object.keys(state.results).length,0);assert.equal(state.customerCampaigns.a.objective,'reactivation');
});

test('customer card follows the selected analysis and keeps base contacts on failures',()=>{
  const {state}=workflow();
  state.selectionChanged([{...row('a','first_contact'),mailAddress:'a@example.test'}, {...row('b','reactivation'),mailAddress:'b@example.test'}]);
  state.go(2);assert.equal(state.activeCustomer.value.mailAddress,'a@example.test');
  state.results.a={analysis:{strategy:{template_id:'',reason:'建议待重试'},strategy_status:'needs_retry',facts:[]}};
  assert.equal(state.strategyReady.value,false);
  state.activeResult.value='b';assert.equal(state.activeCustomer.value.mailAddress,'b@example.test');
  assert.equal(state.analysis.value,null);
});

test('private template overrides are per customer and restoring uses the AI recommendation',()=>{
  const {state:s}=workflow();s.boot.value={templates:[{id:'din-rail-power'},{id:'enclosed-power'}]};
  s.selectionChanged([row('a','first_contact'),row('b','reactivation')]);s.go(2);
  s.results.a={analysis:{strategy:{template_id:'din-rail-power'}}};s.results.b={analysis:{strategy:{template_id:'enclosed-power'}}};
  assert.equal(s.selectedTemplate.value,'din-rail-power');s.selectTemplate('enclosed-power');
  s.activeResult.value='b';assert.equal(s.selectedTemplate.value,'enclosed-power');s.selectTemplate('din-rail-power');
  s.activeResult.value='a';assert.equal(s.selectedTemplate.value,'enclosed-power');
  s.restoreTemplate();assert.equal(s.selectedTemplate.value,'din-rail-power');
  assert.equal(s.results.a.analysis.strategy.template_id,'din-rail-power');
});

test('private manual selection recovers missing AI template and clearing blocks drafts',()=>{
  const {state:s}=workflow();s.boot.value={templates:[{id:'din-rail-power'}]};s.selectionChanged([row('a','first_contact')]);s.go(2);
  s.results.a={analysis:{strategy:{template_id:''},strategy_status:'needs_retry'}};
  assert.equal(s.strategyReady.value,false);s.selectTemplate('din-rail-power');assert.equal(s.strategyReady.value,true);
  s.selectTemplate('');assert.equal(s.strategyReady.value,false);
});

test('customer status review is explained before confirmation and cannot submit a draft',async()=>{
  const {state:s,calls}=workflow();s.boot.value={email_available:true,templates:[{id:'din-rail-power'}]};
  const customer=row('a','first_contact');customer.eligibility={status:'review',reason:'客户状态尚未配置为可营销'};
  s.selectionChanged([customer]);s.go(2);
  s.results.a={analysis:{strategy:{template_id:'din-rail-power'},facts:[{dimension:'website'}],due_diligence:{identity:{status:'consistent_clues'}}}};
  assert.equal(s.strategyReady.value,true);assert.equal(s.canDraft.value,false);
  assert.match(s.draftBlockReason.value,/客户状态尚未配置/);
  s.openConfirmation();assert.equal(s.confirmOpen.value,false);
  s.confirmation.value='已核实当前交易';await s.draft();
  assert.equal(calls.filter(c=>c.action==='draft').length,0);
});

test('missing or unknown CRM state can proceed only after explicit manual confirmation',async()=>{
  const {state:s,calls}=workflow();s.boot.value={email_available:true,templates:[{id:'din-rail-power'}]};
  const customer=row('a','first_contact');customer.eligibility={status:'review',manual_allowed:true,reason:'孚盟状态未填写'};
  s.selectionChanged([customer]);s.go(2);
  s.results.a={analysis:{campaign:{objective:'first_contact',dimensions:['website','social','country','industry'],collect_contacts:true},strategy:{template_id:'din-rail-power'},facts:[{dimension:'website'}],due_diligence:{identity:{status:'consistent_clues'}}}};
  assert.equal(s.canDraft.value,true);s.openConfirmation();assert.equal(s.confirmOpen.value,true);
  s.confirmation.value='已核实当前无交易';await s.draft();assert.equal(calls.filter(c=>c.action==='draft').length,0);
  s.statusConfirmed.value=true;await s.draft();
  const request=calls.find(c=>c.action==='draft');assert.equal(request.data.status_confirmed,true);
});

test('standalone confirmation sends no draft and shares its ID with a later draft',async()=>{
  const {state:s,calls}=workflow();s.boot.value={email_available:true,templates:[{id:'din-rail-power'}]};
  s.selectionChanged([row('a','first_contact')]);s.go(2);
  s.results.a={analysis:{campaign:{objective:'first_contact',dimensions:['website','social','country','industry'],collect_contacts:true},strategy:{template_id:'din-rail-power'},facts:[{dimension:'website'}],due_diligence:{identity:{status:'consistent_clues'}}}};
  s.openConfirmation();s.confirmation.value='Confirmed no ongoing transaction';
  await s.draft(true);
  const saved=calls.find(c=>c.action==='confirm');
  assert.ok(saved.data.confirmation_id);
  assert.equal(calls.some(c=>c.action==='draft'),false);
  s.openConfirmation();await s.draft();
  assert.equal(calls.find(c=>c.action==='draft').data.confirmation_id,saved.data.confirmation_id);
});

test('confirmation and draft failures keep the modal open with the reason and allow recovery',async()=>{
  for(const action of ['confirm','draft','job']){
    const {state:s}=workflow(action);
    s.boot.value={options:{},email_available:true,templates:[{id:'din-rail-power'}]};
    s.selectionChanged([row('a','first_contact')]);s.go(2);
    s.results.a={analysis:{campaign:{objective:'first_contact',dimensions:['website','social','country','industry'],collect_contacts:true},strategy:{template_id:'din-rail-power'},facts:[{dimension:'website'}],due_diligence:{identity:{status:'consistent_clues'}}}};
    s.openConfirmation();s.confirmation.value='已核实当前无交易';
    await s.draft(action==='confirm');
    // Keep the dialog open: closing it hid both the reason and the retry button.
    assert.equal(s.confirmOpen.value,true,action);
    assert.equal(s.busy.value,false,action);
    assert.equal(s.jobId.value,'',action);
    assert.equal(s.draftError.value,'请重新分析',action);
    assert.equal(s.confirmation.value,'已核实当前无交易',action);
    s.go(1);
    assert.equal(s.stage.value,1,action);
    assert.equal(s.selected.value[0].id,'a',action);
    await s.refresh();
    assert.equal(s.stage.value,0,action);
    assert.equal(s.selected.value.length,0,action);
  }
});

test('read-restricted CRM website drafts softly and records the ticked confirmation',async()=>{
  const {state:s,calls}=workflow();s.boot.value={email_available:true,templates:[{id:'din-rail-power'}]};
  s.selectionChanged([row('a','first_contact')]);s.go(2);
  s.results.a={analysis:{campaign:{objective:'first_contact',dimensions:['website','social','country','industry'],collect_contacts:true},strategy:{template_id:'din-rail-power'},facts:[],due_diligence:{identity:{status:'needs_confirmation',website_discovery:{status:'crm_read_restricted',url:'https://fixture.example/'}}}}};
  assert.equal(s.canDraft.value,true);s.openConfirmation();s.confirmation.value='已核实当前无交易';
  // Soft condition: without the tick the draft still runs, just unconfirmed.
  await s.draft();assert.equal(calls.filter(c=>c.action==='draft').length,1);
  assert.equal(calls.find(c=>c.action==='draft').data.website_confirmed,false);
  s.websiteConfirmed.value=true;await s.draft();
  const request=calls.filter(c=>c.action==='draft').pop();assert.equal(request.data.website_confirmed,true);
  assert.equal(request.data.website_status,'crm_read_restricted');
});

test('candidate review and missing websites get per-status manual confirmation',async()=>{
  const {state:s,calls}=workflow();s.boot.value={email_available:true,templates:[{id:'din-rail-power'}]};
  s.selectionChanged([row('a','first_contact')]);s.go(2);
  for(const status of ['candidate_review','crm_address_invalid','not_found']){
    s.results.a={analysis:{campaign:{objective:'first_contact',dimensions:['website','social','country','industry'],collect_contacts:true},strategy:{template_id:'din-rail-power'},facts:[],
      due_diligence:{identity:{status:'needs_confirmation',website_discovery:{status,url:'https://c.example/'}}}}};
    assert.equal(s.canDraft.value,true,status);
    assert.ok(s.websiteConfirmText.value.length>0,status);
    s.resetConfirmations ? null : (s.confirmOpen.value=false);
    s.openConfirmation();s.confirmation.value='已核对候选官网与客户主体';
    await s.draft();assert.equal(calls.filter(c=>c.action==='draft').length,1,status);
    s.websiteConfirmed.value=true;await s.draft();
    const request=calls.filter(c=>c.action==='draft').pop();assert.ok(request,status);
    assert.equal(request.data.website_confirmed,true,status);
    assert.equal(request.data.website_status,status,status);
    calls.length=0;s.websiteConfirmed.value=false;
  }
});

test('crm needs-confirmation website now gets the manual confirmation path too',()=>{
  const {state:s}=workflow();s.boot.value={email_available:true,templates:[{id:'din-rail-power'}]};
  s.selectionChanged([row('a','first_contact')]);s.go(2);
  s.results.a={analysis:{campaign:{objective:'first_contact',dimensions:['website','social','country','industry'],collect_contacts:true},strategy:{template_id:'din-rail-power'},facts:[],
    due_diligence:{identity:{status:'needs_confirmation',website_discovery:{status:'crm_needs_confirmation',url:'https://x.example/'}}}}};
  assert.equal(s.canDraft.value,true);
  assert.equal(s.draftBlockReason.value,'');
  assert.equal(s.websiteNeedsConfirmation.value,true);
  assert.ok(s.websiteConfirmText.value.length>0);
});

test('sea flag zero does not block an eligible owned customer or appear in admin rules',()=>{
  const {state:s}=workflow();s.boot.value={email_available:true,templates:[{id:'din-rail-power'}]};
  const customer=row('a','first_contact');customer.seasFlag='0';s.selectionChanged([customer]);s.go(2);
  s.results.a={analysis:{strategy:{template_id:'din-rail-power'},facts:[{dimension:'website'}],due_diligence:{identity:{status:'consistent_clues'}}}};
  assert.equal(s.canDraft.value,true);s.openConfirmation();assert.equal(s.confirmOpen.value,true);
  assert.equal('seas_private_values' in s.ruleTitles,false);
});

test('sparse evidence never blocks the editor; identity check only steers the draft',()=>{
  const {state:s}=workflow();s.boot.value={email_available:true,templates:[{id:'din-rail-power'}]};
  s.selectionChanged([row('a','first_contact')]);s.go(2);
  s.results.a={analysis:{strategy:{template_id:'din-rail-power'},facts:[],due_diligence:{identity:{status:'needs_confirmation'}}}};
  assert.equal(s.canDraft.value,true);assert.equal(s.draftBlockReason.value,'');
  s.openConfirmation();assert.equal(s.confirmOpen.value,true);
  assert.equal(s.websiteNeedsConfirmation.value,true);
  s.results.a.analysis.due_diligence.identity.status='consistent_clues';
  assert.equal(s.canDraft.value,true);
  assert.equal(s.websiteNeedsConfirmation.value,false);
});

test('confirmation closes if the selected customer loses eligibility',async()=>{
  const {state:s,vue}=workflow();s.boot.value={email_available:true,templates:[{id:'din-rail-power'}]};
  s.selectionChanged([row('a','first_contact')]);s.go(2);
  s.results.a={analysis:{strategy:{template_id:'din-rail-power'},facts:[{dimension:'website'}],due_diligence:{identity:{status:'consistent_clues'}}}};
  s.openConfirmation();assert.equal(s.confirmOpen.value,true);
  s.selected.value[0].eligibility={status:'active',reason:'当前交易中'};
  await vue.nextTick();assert.equal(s.confirmOpen.value,false);assert.equal(s.canDraft.value,false);
});
