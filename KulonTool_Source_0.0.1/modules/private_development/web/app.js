/* Vue runtime-only application; view.js is compiled before packaging. */
(() => {
  const {ref, reactive, computed, onMounted, watch, nextTick} = Vue;
  const clone = value => JSON.parse(JSON.stringify(value));
  const defaults = () => ({fields:{},product_keywords:[],contact:'any',inactive_days:0,include_unknown_last_contact:false});
  const campaignDefault = () => ({objective:'first_contact',dimensions:['website','social','country','industry'],collect_contacts:true});
  Vue.createApp({
    render: globalThis.KulonPrivateRender,
    setup() {
      const boot=ref({}), scope=ref({}), stage=ref(0), rows=ref([]), selected=ref([]), focused=ref(null), table=ref(null);
      const total=ref(0), page=ref(1), bound=ref(true), readAt=ref(''), screening=ref({}), reportError=ref(''), error=ref('');
      const searchText=ref(''), customerQuery=ref('');
      const loading=ref(false), working=ref(false), progress=ref(''), filters=ref(defaults()), filtersOpen=ref(false), editing=ref(defaults());
      const campaign=reactive(campaignDefault()), results=reactive({}), activeResult=ref(''), jobId=ref('');
      const customerCampaigns=reactive({}), campaignCustomer=ref('');
      const currentDirection=computed(()=>customerCampaigns[campaignCustomer.value] || {objective:'',reason:'请选择客户',manual:false});
      const directionsReady=computed(()=>selected.value.length>0 && selected.value.every(row=>Boolean(customerCampaigns[row.id]?.objective)));
      const confirmOpen=ref(false), confirmation=ref(''), statusConfirmed=ref(false), websiteConfirmed=ref(false), adminOpen=ref(false), adminBusy=ref(false), admin=ref({}), catalog=ref({}), adminUser=ref(''), adminTab=ref('bindings');
      // Last failed draft attempt; shown inside the dialog so retrying is one click.
      const draftError=ref('');
      const promptDialog=ref(false), promptText=ref(''), promptMeta=ref({customized:false,updated_at:'',placeholders:[]}), promptBusy=ref(false), promptError=ref('');
      let generation=0, cancelRequested=false;
      const busy=computed(()=>loading.value || working.value);
      const analysis=computed(()=>results[activeResult.value]?.analysis || null);
      const activeCustomer=computed(()=>selected.value.find(row=>row.id===activeResult.value) || null);
      const templateChoices=reactive({});
      const templateRecommendation=computed(()=>globalThis.KulonTemplateRecommendation(analysis.value,'private'));
      const selectedTemplate=computed(()=>templateChoices[activeResult.value] ?? templateRecommendation.value.template_id);
      const strategyReady=computed(()=>Boolean(boot.value.templates?.some(item=>item.id===selectedTemplate.value)));
      const needsStatusConfirmation=computed(()=>activeCustomer.value?.eligibility?.status==='review' && activeCustomer.value?.eligibility?.manual_allowed===true);
      const websiteStatus=computed(()=>analysis.value?.due_diligence?.identity?.website_discovery?.status || '');
      // Automatic identity check failed for any reason: the salesperson can always
      // confirm manually (soft condition, never a dead-end), with per-status wording.
      // Business rule (2026-11-19): "孚盟官网地址无效 / 暂无可用官网" no longer
      // needs a manual tick. The draft is still written conservatively (no
      // website facts). Page-restricted and candidate sites still require it.
      const WEBSITE_CONFIRM_EXEMPT=['crm_address_invalid','not_found'];
      const websiteNeedsConfirmation=computed(()=>Boolean(analysis.value)
        && analysis.value.due_diligence?.identity?.status!=='consistent_clues'
        && !WEBSITE_CONFIRM_EXEMPT.includes(websiteStatus.value));
      const restrictedWebsite=computed(()=>websiteStatus.value==='crm_read_restricted');
      const websiteConfirmText=computed(()=>({
        crm_read_restricted:'我已打开并核对孚盟官网地址，确认与当前客户一致',
        candidate_review:'我已人工核对此候选官网属于当前客户，确认企业主体一致',
        crm_address_invalid:'我已核实孚盟官网地址无效，该客户暂无可用官网，同意生成不引用官网事实的正文',
        not_found:'我已确认该客户暂无可用官网，同意生成不引用官网事实的正文'}[websiteStatus.value]
        || '我已人工核实该客户企业主体与官网归属，确认一致，同意生成保守正文'));
      const draftBlockReason=computed(()=>{
        if(!analysis.value)return '请先完成客户分析。';
        if(!activeCustomer.value)return '请先选择要生成邮件的客户。';
        if(activeCustomer.value.eligibility?.status!=='eligible' && !needsStatusConfirmation.value)return activeCustomer.value.eligibility?.reason || '客户状态仍待核实，暂不能生成营销邮件。';
        if(!boot.value.email_available)return '当前账号未开放邮件生成器。';
        if(!strategyReady.value)return '请选择有效的内置邮件模板。';
        // Website identity is a soft condition: it never blocks the editor, only
        // steers the draft to a conservative body plus a visible note.
        return '';
      });
      const canDraft=computed(()=>!draftBlockReason.value);
      function openConfirmation(){
        if(busy.value)return;
        if(draftBlockReason.value){notify(draftBlockReason.value,'warning');return;}
        draftError.value='';confirmOpen.value=true;
      }
      let confirmationKey, confirmationId;
      function resetConfirmations(){confirmationKey=null;confirmationId=null;confirmation.value='';statusConfirmed.value=false;websiteConfirmed.value=false;}
      function selectTemplate(value){templateChoices[activeResult.value]=value;resetConfirmations();progress.value=value?'已选择模板，将使用该模板生成针对性正文。':'请选择内置邮件模板。';}
      function restoreTemplate(){delete templateChoices[activeResult.value];resetConfirmations();progress.value='已恢复 AI 推荐模板。';}
      const events=computed(()=>results[activeResult.value]?.events || []);
      const hasFilters=computed(()=>Object.values(filters.value.fields).some(v=>v.length) || filters.value.contact!=='any' || filters.value.inactive_days>0);
      const filterTags=computed(()=>{
        const tags=[];
        for(const [key,values] of Object.entries(filters.value.fields)) {
          if(key==='regions' || !values.length) continue;
          const labels=Object.fromEntries(boot.value.options?.[key] || []);
          tags.push(`${boot.value.titles?.[key] || key}：${values.map(v=>labels[v] || v).join('、')}`);
        }
        if(filters.value.contact!=='any') tags.push(contactOptions[filters.value.contact]);
        if(filters.value.inactive_days) tags.push(`至少 ${filters.value.inactive_days} 天未跟进`);
        return tags;
      });
      const steps=['筛选客户','选择营销维度','分析概览与邮件建议'];
      const stepHints=['从本人客户中找到目标','确定沟通方向与分析依据','查看洞察并生成正文'];
      const objectiveHints={first_contact:'以客户业务为切入点，建立首次联系',reactivation:'结合近期信息，重新开启沉默客户对话',reorder:'围绕实际应用，了解补货与新采购计划',cross_sell:'发现交叉应用，介绍相关产品方案'};
      const evidenceHints={website:'核实产品、应用与公司业务',social:'寻找近期动态与公开社媒线索',country:'了解所在国家的市场环境',industry:'结合行业与应用的发展情况'};
      const contactOptions={any:'联系方式不限',available:'有任意联系方式',missing:'缺少联系方式',email:'有邮箱'};
      const ruleTitles={blocked_states:'额外禁止营销的客户状态',blocked_stages:'额外禁止营销的客户阶段',active_states:'额外交易中的客户状态',active_stages:'额外交易中的客户阶段'};
      const notify=(message,type='success')=>ElementPlus.ElMessage({message,type,duration:4500,showClose:true});
      const fail=e=>{error.value=e.message || '操作失败，请重试。'; notify(error.value,'error');};
      const invalidate=()=>{for(const key of Object.keys(results)) delete results[key];for(const key of Object.keys(templateChoices))delete templateChoices[key];activeResult.value=''; resetConfirmations();};
      const formatDate=value=>{const d=new Date(value);return Number.isNaN(d.getTime())?value:d.toLocaleString('zh-CN',{hour12:false});};
      async function init() {
        loading.value=true; error.value='';
        try { const data=await PrivateAPI.call('bootstrap'); boot.value=data; scope.value=data.region_scope; filters.value=data.filters; }
        catch(e){fail(e);loading.value=false;return;}
        loading.value=false; await refresh(false);
      }
      async function refresh(force=false) {
        if(busy.value) return;
        if(!boot.value.options) return init();
        const seq=++generation;
        stage.value=0;
        // Keep the last list snapshot so a failed refresh can restore it instead of showing zero rows.
        const previous={rows:rows.value,total:total.value,bound:bound.value,readAt:readAt.value,
          screening:screening.value,focused:focused.value};
        loading.value=true; error.value=''; rows.value=[]; focused.value=null; selected.value=[]; invalidate();
        for(const id of Object.keys(customerCampaigns))delete customerCampaigns[id];campaignCustomer.value='';
        try {
          const saved=await PrivateAPI.call('bootstrap');
          if(seq!==generation)return;
          boot.value=saved;filters.value=saved.filters;scope.value=saved.region_scope;
          const data=await PrivateAPI.call('customers',{offset:(page.value-1)*100,limit:100,force_refresh:force,query:customerQuery.value});
          if(seq!==generation)return;
          rows.value=data.rows;total.value=data.total;bound.value=data.bound;scope.value=data.region_scope;readAt.value=data.read_at;
          screening.value=data.screening_summary || {};
          reportError.value=data.report_error || '';
          if(data.report_error) notify(data.report_error,'warning');
          focused.value=data.rows[0] || null;
          if(!data.bound) notify(data.message || '尚未配置孚盟所属人，请联系管理员。','warning');
          if(page.value>1 && !data.rows.length && data.total){page.value=1;loading.value=false;return refresh(force);}
          if(force) notify('孚盟客户已同步');
        }catch(e){
          if(seq===generation){
            rows.value=previous.rows;total.value=previous.total;bound.value=previous.bound;
            readAt.value=previous.readAt;screening.value=previous.screening;
            focused.value=previous.rows.some(r=>r.id===previous.focused?.id)?previous.focused:(previous.rows[0]||null);
            fail(e);
          }
        }
        finally {if(seq===generation)loading.value=false;}
      }
      async function changePage(value){page.value=value;await refresh(false);}
      async function searchCustomers(){
        if(busy.value)return;
        customerQuery.value=searchText.value.trim();
        page.value=1;
        await refresh(false);
      }
      function selectionChanged(value){
        const retained=new Set(value.map(row=>row.id));
        for(const id of Object.keys(customerCampaigns))if(!retained.has(id))delete customerCampaigns[id];
        selected.value=value;prepareDirections();invalidate();
      }
      function prepareDirections(){
        for(const row of selected.value){
          if(!customerCampaigns[row.id]){
            const recommended=row.campaign_recommendation || {objective:'',reason:'历史信息暂未核实，请手动选择营销方向。'};
            customerCampaigns[row.id]={objective:recommended.objective || '',reason:recommended.reason,manual:false,recommended:recommended.objective || ''};
          }
        }
        if(!selected.value.some(row=>row.id===campaignCustomer.value))campaignCustomer.value=selected.value[0]?.id || '';
      }
      function setDirection(objective){
        if(busy.value || !customerCampaigns[campaignCustomer.value])return;
        customerCampaigns[campaignCustomer.value].objective=objective;
        customerCampaigns[campaignCustomer.value].manual=true;
        invalidate();
      }
      function restoreDirection(){
        if(busy.value || !customerCampaigns[campaignCustomer.value])return;
        const entry=customerCampaigns[campaignCustomer.value];entry.objective=entry.recommended;entry.manual=false;invalidate();
      }
      // Split the old catch-all warning by reason: 交易中 / 禁止营销 / 已删除.
      function ineligibleMessage(rows){
        const kinds=new Set((rows||[]).filter(row=>['active','blocked','excluded'].includes(row.eligibility?.status))
          .map(row=>row.eligibility?.kind || ({active:'trading',blocked:'blocked',excluded:'excluded'}[row.eligibility?.status])));
        const parts=[];
        if(kinds.has('excluded'))parts.push('已删除');
        if(kinds.has('blocked'))parts.push('禁止营销');
        if(kinds.has('trading'))parts.push('交易中');
        return '所选客户中有'+(parts.join('、')||'不适合营销')+'的客户，请调整选择。';
      }
      function go(value){
        if(busy.value)return;
        if(value>0 && (!selected.value.length || selected.value.length>3)){notify('请选择 1 至 3 家客户后继续。','warning');return;}
        if(value===1 && selected.value.some(row=>['active','blocked','excluded'].includes(row.eligibility?.status))){notify(ineligibleMessage(selected.value),'warning');return;}
        stage.value=value;
        if(value===1)prepareDirections();
        if(value===2 && !activeResult.value)activeResult.value=selected.value[0]?.id || '';
      }
      function editFilters(){editing.value=clone(filters.value);for(const key of Object.keys(boot.value.titles || {}))editing.value.fields[key] ||= [];filtersOpen.value=true;}
      function optionsFor(key){const values=boot.value.options?.[key] || [];return key==='countries'?values.filter(([code])=>(scope.value.countries||[]).includes(code)):values;}
      async function saveFilters(){
        if(busy.value)return;
        loading.value=true;error.value='';
        try{const payload=clone(editing.value);delete payload.fields.regions;for(const key of Object.keys(payload.fields))if(!payload.fields[key].length)delete payload.fields[key];
          const data=await PrivateAPI.call('save_filters',{filters:payload});filters.value=data.filters;scope.value=data.region_scope;filtersOpen.value=false;page.value=1;notify('画像已保存');}
        catch(e){fail(e);loading.value=false;return;}
        loading.value=false;await refresh(false);
      }
      async function clearFilters(){
        if(busy.value)return;loading.value=true;error.value='';
        try{const data=await PrivateAPI.call('clear_filters');filters.value=data.filters;scope.value=data.region_scope;page.value=1;notify('画像条件已清空；仍只显示本人孚盟所属人客户');}
        catch(e){fail(e);loading.value=false;return;}
        loading.value=false;await refresh(false);
      }
      const currentCampaign=(id=activeResult.value)=>({...clone(campaign),objective:customerCampaigns[id]?.objective || '',collect_contacts:campaign.collect_contacts && campaign.dimensions.includes('website')});
      async function runJob(action,data){
        const started=await PrivateAPI.call(action,data);jobId.value=started.job_id;
        try{
          for(;;){
            await new Promise(resolve=>setTimeout(resolve,1000));
            const job=await PrivateAPI.call('job',{job_id:started.job_id});progress.value=job.progress || '正在处理…';
            if(job.status==='error')throw new Error(job.message || '任务未完成');
            if(job.status==='done')return job.result;
          }
        }finally{jobId.value='';}
      }
      async function analyze(){
        if(busy.value || !campaign.dimensions.length || !directionsReady.value)return;
        if(!selected.value.length || selected.value.length>3)return;
        if(selected.value.some(r=>['active','blocked','excluded'].includes(r.eligibility?.status))){notify(ineligibleMessage(selected.value),'warning');return;}
        working.value=true;cancelRequested=false;error.value='';invalidate();stage.value=2;
        try{for(const row of selected.value){if(cancelRequested)break;activeResult.value=row.id;progress.value='正在分析 '+row.custName;
          const value=await runJob('analyze',{customer_id:row.id,campaign:currentCampaign(row.id)});results[row.id]={analysis:value,events:[]};}
          if(!cancelRequested){const partial=Object.values(results).some(value=>value.analysis?.strategy_status==='needs_retry');notify(partial?'客户资料与分析已保留，部分邮件方案待重试。':'客户分析已完成',partial?'warning':'success');}}
        catch(e){fail(e);}finally{working.value=false;progress.value=cancelRequested?'分析已停止':error.value?'分析未完成，请查看错误提示后重试。':draftBlockReason.value?'客户分析已保留；'+draftBlockReason.value:'分析完成，可核对建议并生成正文。';}
      }
      async function loadSaved(){
        if(busy.value)return;working.value=true;stage.value=2;error.value='';
        try{for(const row of selected.value){const value=await PrivateAPI.call('research',{customer_id:row.id});results[row.id]=value;}activeResult.value=selected.value[0]?.id || '';notify('已读取保存的概览');}
        catch(e){fail(e);}finally{working.value=false;}
      }
      async function stopJob(){cancelRequested=true;if(jobId.value){try{await PrivateAPI.call('stop',{job_id:jobId.value});notify('已请求停止，请等待当前步骤结束。','info');}catch(e){fail(e);}}}
      async function draft(confirmOnly=false){
        if(busy.value)return;
        if(draftBlockReason.value){notify(draftBlockReason.value,'warning');return;}
        if(confirmation.value.trim().length<3)return;
        if(needsStatusConfirmation.value && !statusConfirmed.value){notify('请确认已人工核实孚盟客户状态。','warning');return;}
        if(websiteNeedsConfirmation.value && !websiteConfirmed.value){notify('未勾选「'+websiteConfirmText.value+'」，正文将按保守探索式生成，请人工核实后自行修改。','warning');}
        if(JSON.stringify(analysis.value.campaign)!==JSON.stringify(currentCampaign())){
          // Compare normalized dimension sets, not object serialization order.
          const a=analysis.value.campaign,b=currentCampaign();
          if(!a || a.objective!==b.objective || a.collect_contacts!==b.collect_contacts || [...a.dimensions].sort().join()!==[...b.dimensions].sort().join()){notify('营销维度已变化，请重新分析。','warning');return;}
        }
        working.value=true;error.value='';draftError.value='';
        try{
          const data={customer_id:activeResult.value,campaign:currentCampaign(),confirmed:true,confirmation:confirmation.value.trim(),status_confirmed:statusConfirmed.value,website_confirmed:websiteConfirmed.value,website_status:websiteStatus.value};
          const key=JSON.stringify(data);
          if(key!==confirmationKey){confirmationId=crypto.randomUUID();confirmationKey=key;}
          data.confirmation_id=confirmationId;
          if(confirmOnly){
            await PrivateAPI.call('confirm',data);
            notify('人工确认已记录。');
            confirmOpen.value=false;
            return;
          }
          const value=await runJob('draft',{...data,template_id:selectedTemplate.value});
          confirmOpen.value=false;confirmationKey=null;
          const note=(value.content_notes || []).join(' ');
          const hasBody=!!((value.content && value.content.intro) || '').trim();
          progress.value=hasBody
            ? '邮件草稿已生成；'+(value.sync_message || '跟进同步待确认')+'；尚未发送。'
            : '已打开邮件生成器：正文为空或未生成，请在编辑器中手动撰写；尚未发送。';
          notify(progress.value,hasBody?'success':'warning');
          if(note) notify(note,'warning');
          try{await PrivateAPI.call('open_email',{draft_key:value.draft_key});}
          catch(openError){notify('草稿已生成，但邮件生成器未能打开：'+(openError.message || '请稍后重试'),'warning');}
          results[activeResult.value]=await PrivateAPI.call('research',{customer_id:activeResult.value});}
        catch(e){
          // Keep the dialog open: closing it hid both the reason and the retry button.
          draftError.value=e.message || '邮件草稿未生成，请重试。';
          progress.value='邮件草稿未生成：'+draftError.value;
          notify(draftError.value,'error');
        }finally{working.value=false;}
      }
      async function syncEvent(eventId){if(busy.value)return;working.value=true;try{const value=await runJob('sync',{customer_id:activeResult.value,event_id:eventId});notify(value.message,value.status==='synced'?'success':'warning');results[activeResult.value]=await PrivateAPI.call('research',{customer_id:activeResult.value});}catch(e){fail(e);}finally{working.value=false;}}
      async function copy(value){try{await navigator.clipboard.writeText(String(value));notify('已复制');}catch{notify('复制未完成，可选择文字后按 Ctrl+C。','warning');}}
      function copyAnalysis(){if(analysis.value)copy(JSON.stringify(analysis.value,null,2));}
      function customerDetails(row){return [['联系人',row.contName],['邮箱',row.mailAddress],['电话',row.mobile || row.tel],['WhatsApp',row.whatsapp || row.realWp],['所属行业',row.labels?.industry || row.industry],['主营产品',row.productRange],['客户阶段',row.labels?.custStage],['最近跟进',row.lastTrackDate],['官网与社媒',row.web],['备注',row.remarks]];}
      function tableRowClass({row}){return ['active','blocked','excluded'].includes(row.eligibility?.status)?'restricted-row':'';}
      async function openAdmin(){if(busy.value)return;adminBusy.value=true;try{admin.value=await PrivateAPI.call('config');adminUser.value=admin.value.users?.[0]?.username.toLowerCase() || '';adminOpen.value=true;}catch(e){fail(e);}finally{adminBusy.value=false;}}
      async function loadCatalog(){if(adminBusy.value)return;adminBusy.value=true;try{catalog.value=(await PrivateAPI.call('catalog')).fields;notify('已读取孚盟实际值');}catch(e){fail(e);}finally{adminBusy.value=false;}}
      function ruleOptions(key){return catalog.value[key.includes('states')?'custState':key.includes('stages')?'custStage':''] || [];}
      async function saveAdmin(){if(adminBusy.value)return;adminBusy.value=true;try{const value=await PrivateAPI.call('save_config',{document:clone(admin.value.document),revision:admin.value.revision});admin.value.revision=value.revision;notify('配置保存成功，员工刷新页面即可生效');adminOpen.value=false;await refresh(false);}catch(e){fail(e);}finally{adminBusy.value=false;}}
      async function openPrompt(){promptError.value='';promptBusy.value=true;promptDialog.value=true;try{const entry=await PrivateAPI.call('prompt_template');promptText.value=entry.text;promptMeta.value=entry;}catch(e){promptError.value=e.message || '提示词加载失败，请重试。';}finally{promptBusy.value=false;}}
      async function savePrompt(){promptError.value='';promptBusy.value=true;try{const entry=await PrivateAPI.call('save_prompt_template',{text:promptText.value});promptText.value=entry.text;promptMeta.value=entry;notify('提示词模板已保存，仅对本账号生效。');}catch(e){promptError.value=e.message || '保存失败，请重试。';}finally{promptBusy.value=false;}}
      async function resetPrompt(){try{await ElementPlus.ElMessageBox.confirm('恢复默认将删除当前自定义提示词并还原系统默认模板，确定继续吗？','恢复默认',{confirmButtonText:'恢复默认',cancelButtonText:'取消',type:'warning'});}catch{return;}promptError.value='';promptBusy.value=true;try{const entry=await PrivateAPI.call('reset_prompt_template');promptText.value=entry.text;promptMeta.value=entry;notify('已恢复默认提示词模板。');}catch(e){promptError.value=e.message || '恢复默认失败，请重试。';}finally{promptBusy.value=false;}}
      watch(()=>JSON.stringify(campaign),()=>{invalidate();});
      watch(activeResult,()=>{resetConfirmations();},{flush:'sync'});
      watch(draftBlockReason,value=>{if(value && confirmOpen.value)confirmOpen.value=false;});
      watch(stage,value=>{if(value===2)nextTick(()=>{if(typeof window!=='undefined')window.scrollTo({top:0,behavior:'instant'});});});
      onMounted(async()=>{await nextTick();await init();});
      return {boot,scope,stage,rows,searchText,customerQuery,searchCustomers,selected,focused,table,total,page,bound,readAt,screening,reportError,error,loading,working,progress,filters,filtersOpen,editing,campaign,customerCampaigns,campaignCustomer,currentDirection,directionsReady,setDirection,restoreDirection,results,activeResult,jobId,confirmOpen,confirmation,statusConfirmed,websiteConfirmed,draftError,needsStatusConfirmation,restrictedWebsite,websiteStatus,websiteNeedsConfirmation,websiteConfirmText,adminOpen,adminBusy,admin,catalog,adminUser,adminTab,busy,analysis,activeCustomer,strategyReady,draftBlockReason,canDraft,openConfirmation,events,hasFilters,filterTags,steps,stepHints,objectiveHints,evidenceHints,contactOptions,ruleTitles,formatDate,refresh,changePage,selectionChanged,go,editFilters,optionsFor,saveFilters,clearFilters,analyze,loadSaved,stopJob,draft,syncEvent,copy,copyAnalysis,customerDetails,tableRowClass,openAdmin,loadCatalog,ruleOptions,saveAdmin,templateRecommendation,selectedTemplate,selectTemplate,restoreTemplate,promptDialog,promptText,promptMeta,promptBusy,promptError,openPrompt,savePrompt,resetPrompt};
    }
  }).component('customer-information-card',globalThis.KulonCustomerCard).component('email-template-picker',globalThis.KulonTemplatePicker).use(ElementPlus,{locale:globalThis.ElementPlusLocaleZhCn}).mount('#app');
})();
