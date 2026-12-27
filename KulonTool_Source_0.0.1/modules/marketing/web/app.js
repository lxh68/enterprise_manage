/* Runtime-only Vue 3. Requests and mail handoff use the native host. */
(() => {
  const {ref, reactive, computed, onMounted, onBeforeUnmount, watch, nextTick} = Vue;
  Vue.createApp({render: globalThis.KulonMarketingRender, setup() {
    const state = reactive({profiles:{}, rows:[], options:{}, titles:{}, models:[], channel_stats:{}});
    const loading=ref(false), error=ref(''), notice=ref(''), profileName=ref(''), selectedId=ref('');
    const checkedIds=ref([]);
    const query=ref(''), grade=ref('全部判断'), status=ref('全部状态'), starFilter=ref('全部客户'), page=ref(1), model=ref('');
    const editor=ref(false), taskDialog=ref(false), originalName=ref(null), form=ref({});
    const settings=reactive({batch:3, searches:3, model:'deepseek-flash', ai_plan:false});
    const plan=ref([]), logs=ref([]), job=ref(null), pollingError=ref(false), draftKey=ref('');
    const pendingAction=ref(''), verificationDialog=ref(false), verificationTarget=ref('');
    const detailScroll=ref(null);
    const apolloCompanyOpen=ref(false);
    const customerCardOpen=ref(false);
    const promptDialog=ref(false), promptText=ref(''), promptMeta=ref({customized:false,updated_at:'',placeholders:[]}), promptBusy=ref(false), promptError=ref('');
    const autoOn=ref(false), autoBusy=ref(false);
    const verificationBusy=computed(()=>pendingAction.value==='review' || job.value?.action==='review');
    const verificationCustomer=computed(()=>state.rows.find(row=>row.id===verificationTarget.value));
    const verification=computed(()=>verificationCustomer.value?.verification);
    let timer=null, disposed=false;
    const busy=computed(()=>loading.value || !!job.value);
    const profile=computed(()=>state.profiles[profileName.value]);
    const selected=computed(()=>state.rows.find(row=>row.id===selectedId.value));
    const analysis=computed(()=>selected.value?.analysis);
    const templateChoices=reactive({});
    const templateRecommendation=computed(()=>globalThis.KulonTemplateRecommendation(analysis.value,'marketing'));
    const selectedTemplate=computed(()=>templateChoices[selectedId.value] ?? templateRecommendation.value.template_id);
    const templateReady=computed(()=>Boolean(state.templates?.some(item=>item.id===selectedTemplate.value)));
    function selectTemplate(value){templateChoices[selectedId.value]=value;draftKey.value='';notice.value=value?'邮件模板已切换，请使用所选模板生成草稿。':'请选择内置邮件模板。';}
    function restoreTemplate(){delete templateChoices[selectedId.value];draftKey.value='';notice.value='已恢复推荐模板，请重新生成草稿。';}
    async function generateDraft(){
      if(!templateReady.value || !selected.value) return;
      if(duplicateExcluded(selected.value)){notice.value='该客户与孚盟已有客户重复，已自动排除，不能生成首次营销草稿。';return;}
      await start('draft',{id:selected.value.id,template_id:selectedTemplate.value});
    }
    // A confirmed company-wide CRM duplicate is excluded outright; an
    // unavailable/incomplete snapshot stays a soft note and never excludes.
    function duplicateExcluded(row){
      const status=row?.analysis?.registry_check?.status;
      return Boolean(status) && status!=='clear' && status!=='unavailable';
    }
    function onSelectionChange(rows){checkedIds.value=(rows||[]).map(row=>row.id);}
    const filtered=computed(()=>state.rows.filter(row=>{
      const judgment=row.analysis?.decision?.grade || '待分析';
      return (!query.value || [row.name,row.country,row.website].join(' ').toLowerCase().includes(query.value.toLowerCase()))
        && (starFilter.value==='全部客户' || !!row.starred)
        && (grade.value==='全部判断' || judgment===grade.value)
        && (status.value==='全部状态' || (status.value==='已分析' ? !!row.analysis : !row.analysis));
    }));
    const visible=computed(()=>filtered.value.slice((page.value-1)*12,page.value*12));
    const metrics=computed(()=>[state.rows.length,state.rows.filter(r=>r.analysis).length,state.rows.filter(r=>r.can_market).length]);
    async function apply(data) {
      const rows=[...data.rows];
      let cursor=data.page_cursor;
      while(cursor) {
        const next=await MarketingAPI.call('page',{cursor});
        rows.push(...next.rows);
        cursor=next.page_cursor;
      }
      data={...data,rows,page_cursor:null};
      Object.assign(state,data);
      if(data.auto) {state.auto=data.auto; autoOn.value=!!data.auto.enabled;}
      // Keep the multi-select in sync after a delete or a refreshed snapshot.
      if(checkedIds.value.length){const alive=new Set((data.rows||[]).map(row=>row.id));checkedIds.value=checkedIds.value.filter(id=>alive.has(id));}
      if(!state.profiles[profileName.value]) profileName.value=Object.keys(state.profiles)[0] || '';
      if(!selected.value) selectedId.value=state.rows[0]?.id || '';
      model.value=state.models.includes(model.value) ? model.value : (state.models.includes(state.model) ? state.model : state.models[0]);
    }
    async function toggleAuto(value) {
      if(autoBusy.value) return;
      autoBusy.value=true;
      try {
        const next=await MarketingAPI.call('auto_toggle',{enabled:!!value});
        state.auto=next; autoOn.value=!!next.enabled;
        notice.value=next.enabled ? '已开启自动获客：每晚 22:00 开始，单晚最多 '+next.limit+' 家。' : '已关闭自动获客。';
      } catch(e) {autoOn.value=!value; error.value=e.message;}
      finally {autoBusy.value=false;}
    }
    async function execute(work) {
      loading.value=true; error.value='';
      try {return await work();} catch(e) {error.value=e.message;} finally {loading.value=false;}
    }
    async function bootstrap() {await execute(async()=>apply(await MarketingAPI.call('bootstrap')));}
    async function refresh() {if(!busy.value) await execute(async()=>apply(await MarketingAPI.call('refresh')));}
    function editProfile(isNew=false) {
      originalName.value=isNew ? null : profileName.value;
      form.value=JSON.parse(JSON.stringify(isNew ? state.default_profile : profile.value));
      // Target regions and countries belong to the salesperson, so an existing
      // profile always keeps what was saved and a new one starts from the default.
      if(!Array.isArray(form.value.regions)) form.value.regions=[];
      if(!Array.isArray(form.value.countries)) form.value.countries=[];
      if(isNew) {let i=1; while(state.profiles['新客户画像 '+i]) i++; form.value.name='新客户画像 '+i;}
      form.value.required_text=(form.value.required_signals || []).join('\n');
      form.value.exclude_text=(form.value.exclude_signals || []).join('\n');
      editor.value=true;
    }
    // Target countries are the countries of the selected regions, so the two
    // dropdowns can never contradict each other.
    function regionCountryCodes() {
      const map=state.region_countries || {};
      const chosen=form.value.regions || [];
      if(!chosen.length) return null;
      return new Set(chosen.flatMap(region=>map[region] || []));
    }
    function optionsFor(key) {
      if(key!=='countries') return state.options[key] || [];
      const allowed=regionCountryCodes();
      // 东区 repeats countries of other regions: list each country once.
      const seen=new Set();
      return (state.options.countries || []).filter(pair=>{
        if(seen.has(pair[0]) || (allowed && !allowed.has(pair[0]))) return false;
        seen.add(pair[0]);
        return true;
      });
    }
    function onRegions() {
      const allowed=regionCountryCodes();
      if(!allowed) return;
      const kept=(form.value.countries || []).filter(code=>allowed.has(code));
      if(kept.length!==(form.value.countries || []).length) {
        form.value.countries=kept;
        notice.value='已按目标地区调整目标国家，请确认后保存。';
      }
    }
    async function saveProfile() {
      await execute(async()=>{
        const {required_text,exclude_text,...payload}=form.value;
        payload.required_signals=required_text.split('\n').map(v=>v.trim()).filter(Boolean);
        payload.exclude_signals=exclude_text.split('\n').map(v=>v.trim()).filter(Boolean);
        await apply(await MarketingAPI.call('save_profile',{profile:payload,original_name:originalName.value}));
        profileName.value=payload.name; editor.value=false; notice.value='客户画像已保存。';
      });
    }
    async function planTask() {
      await execute(async()=>{plan.value=await MarketingAPI.call('plan',{profile:profile.value,searches:settings.searches});});
    }
    async function showTask() {taskDialog.value=true; await planTask();}
    async function start(action,data) {
      if(busy.value) return;
      pendingAction.value=action;
      await execute(async()=>{
        const started=await MarketingAPI.call(action,data);
        draftKey.value=''; job.value={...started,action,customerId:data.id}; pollingError.value=false;
        notice.value=action==='review' ? '正在核实客户分析、规则版本与账号业务区域…' : '任务已开始；已有客户结果会保留。'; logs.value=[notice.value];
        timer=setTimeout(poll,700);
      });
      pendingAction.value='';
    }
    function failedVerification(customerId,message,stage='review') {
      const row=state.rows.find(row=>row.id===customerId);
      if(!row) return;
      row.reviewed=false; row.can_market=false;
      if(row.verification?.allowed!==false || row.verification?.checks?.[0]?.id==='request') row.verification={stage,checked_at:'',allowed:false,summary:message,
        checks:[{id:'request',label:'本次核实',status:'blocked',message},
          {id:'eligibility',label:'首次营销资格',status:'blocked',message:'本次核实未通过，已暂停生成草稿，请重新核实。'}]};
      verificationTarget.value=customerId; verificationDialog.value=true;
    }
    async function poll() {
      if(disposed || !job.value) return;
      try {
        const result=await MarketingAPI.call('job',{job_id:job.value.job_id});
        pollingError.value=false; error.value='';
        if(result.status==='done') {
          const operation=job.value;
          await apply(result.snapshot); draftKey.value=result.draft_key || ''; job.value=null;
          if(operation.action==='analyze'){delete templateChoices[operation.customerId];nextTick(()=>{if(detailScroll.value)detailScroll.value.scrollTop=0;});}
          if(operation.action==='review') {
            verificationTarget.value=operation.customerId;
            const row=verificationCustomer.value;
            if(row && !row.verification) row.verification={allowed:!!row.can_market,checked_at:'',summary:row.can_market ? '核实通过，可以生成首次营销草稿。' : '本次核实未通过，请查看归属状态。',
              checks:[{id:'registry',label:'孚盟客户库核查',status:row.can_market?'passed':'blocked',message:row.analysis?.registry_check?.reason || row.duplicate || '请重新核实。'}]};
            notice.value=verification.value?.summary || '客户核实已完成。'; verificationDialog.value=true;
          } else if(operation.action==='apollo_company') {
            notice.value='Apollo 企业查询已完成。';
          } else if(operation.action==='apollo') {
            const row=state.rows.find(row=>row.id===operation.customerId);
            notice.value=row?.apollo?.contacts?.length ? '已找到 Apollo 联系人，请选择要获取邮箱的人。' : 'Apollo 暂无符合条件的联系人。';
          } else if(operation.action==='apollo_email') {
            notice.value='Apollo 邮箱查询完成，请查看所选联系人的结果。';
          } else {
            notice.value=draftKey.value ? '首次营销草稿已生成，点击“带入邮件生成器”继续。' : '任务完成，客户统计表已同步；请查看分析依据。';
            // A failed check never blocks the editor: show the list, then hand the draft over.
            if(draftKey.value) {
              const row=state.rows.find(row=>row.id===operation.customerId);
              if(row?.verification?.allowed===false && row.verification.checks?.some(item=>item.status==='blocked')) {
                verificationTarget.value=operation.customerId; verificationDialog.value=true;
                notice.value='草稿已生成，但核实有未通过项；请查看提示后带入邮件生成器核对修改。';
              }
            }
          }
          logs.value.push(notice.value); return;
        }
        if(result.status==='error') {
          const operation=job.value;
          // Keep actions disabled until the failure snapshot has been applied.
          if(result.snapshot) await apply(result.snapshot);
          else try {await apply(await MarketingAPI.call('refresh'));} catch(e) {error.value=result.message+' '+e.message;}
          if(operation.action==='review' || operation.action==='draft' && /孚盟|归属|核实|规则/.test(result.message))
            failedVerification(operation.customerId,result.message,operation.action);
          notice.value='本次任务未完成，请查看结果说明。';
          job.value=null; error.value=result.message; logs.value.push(result.message);
          return;
        }
        notice.value=result.progress || '任务执行中…';
        if(logs.value.at(-1)!==notice.value) logs.value.push(notice.value);
        timer=setTimeout(poll,1000);
      } catch(e) {error.value=e.message; pollingError.value=true;}
    }
    function retryPoll() {pollingError.value=false; poll();}
    async function stop() {await execute(async()=>{await MarketingAPI.call('stop'); notice.value='已请求停止，等待当前网络请求结束。';});}
    async function discover() {await start('discover',{profile:profile.value,settings:{...settings}});}
    async function resume() {
      let saved;
      await execute(async()=>{saved=await MarketingAPI.call('resumable',{profile:profile.value}); if(!saved) notice.value='没有可继续的失败、停止或中断任务。';});
      if(saved) await start('discover',{profile:profile.value,settings:{...saved.settings,resume_id:saved.id}});
    }
    const apolloEligible = computed(()=>Boolean(state.apollo_available && selected.value?.analysis
      && selected.value?.website && Number.isFinite(selected.value?.score)
      && Number.isFinite(state.apollo_minimum_score) && selected.value.score>=state.apollo_minimum_score));
    async function researchApollo() {
      const customer=selected.value;
      if(busy.value || !apolloEligible.value || customer.apollo?.contacts) return;
      await start('apollo',{id:customer.id});
    }
    async function revealApolloEmail(contact) {
      const customer=selected.value;
      if(busy.value || !apolloEligible.value || contact.status!=='available') return;
      try {
        await ElementPlus.ElMessageBox.confirm(
          '获取 '+contact.name+' 的工作邮箱可能消耗 Apollo 额度。查询结果会保存在当前客户记录中。',
          '获取 Apollo 工作邮箱',{confirmButtonText:'确认获取',cancelButtonText:'取消',type:'warning'});
      } catch {return;}
      await start('apollo_email',{id:customer.id,person_id:contact.id});
    }
    async function review() {
      if(busy.value || !selected.value) return;
      const customer=selected.value;
      try {await ElementPlus.ElMessageBox.confirm('请确认官网依据及客户资料。后台将再次核查孚盟客户库；未通过项会逐条列出并带入邮件生成器提示，不再阻止生成草稿。','确认资料与客户归属',{confirmButtonText:'确认并核查',cancelButtonText:'取消',type:'warning'});}
      catch {return;}
      verificationTarget.value=customer.id; verificationDialog.value=true;
      customer.reviewed=false; customer.can_market=false;
      await start('review',{id:customer.id});
      if(!job.value && error.value) failedVerification(customer.id,error.value);
    }
    async function openEmail() {await execute(async()=>{await MarketingAPI.call('open_email',{draft_key:draftKey.value}); draftKey.value=''; notice.value='已提交邮件生成器，请在邮件页面确认。';});}
    async function openPrompt() {
      promptError.value=''; promptBusy.value=true; promptDialog.value=true;
      try {const entry=await MarketingAPI.call('prompt_template'); promptText.value=entry.text; promptMeta.value=entry;}
      catch(e) {promptError.value=e.message;}
      finally {promptBusy.value=false;}
    }
    async function savePrompt() {
      promptError.value=''; promptBusy.value=true;
      try {const entry=await MarketingAPI.call('save_prompt_template',{text:promptText.value}); promptText.value=entry.text; promptMeta.value=entry; ElementPlus.ElMessage.success('提示词模板已保存。');}
      catch(e) {promptError.value=e.message;}
      finally {promptBusy.value=false;}
    }
    async function resetPrompt() {
      try {await ElementPlus.ElMessageBox.confirm('恢复默认将删除当前自定义提示词并还原系统默认模板，确定继续吗？','恢复默认',{confirmButtonText:'恢复默认',cancelButtonText:'取消',type:'warning'});}
      catch {return;}
      promptError.value=''; promptBusy.value=true;
      try {const entry=await MarketingAPI.call('reset_prompt_template'); promptText.value=entry.text; promptMeta.value=entry; ElementPlus.ElMessage.success('已恢复默认提示词模板。');}
      catch(e) {promptError.value=e.message;}
      finally {promptBusy.value=false;}
    }
    async function removeCustomer() {
      if(busy.value || !selected.value?.analysis) return;
      const customer=selected.value;
      try {await ElementPlus.ElMessageBox.confirm('确定删除“'+customer.name+'”？删除后该客户的分析结果、核实记录和草稿将一并移除，后续获客不会再次添加该官网，今日已用配额不退回。','删除客户',{confirmButtonText:'删除',cancelButtonText:'取消',type:'warning',confirmButtonClass:'el-button--danger'});}
      catch {return;}
      await execute(async()=>{
        const data=await MarketingAPI.call('delete',{id:customer.id});
        delete templateChoices[customer.id]; draftKey.value='';
        if(selectedId.value===customer.id) selectedId.value='';
        await apply(data); notice.value='已删除客户：'+customer.name; logs.value.push(notice.value);
      });
    }
    async function removeCustomers() {
      if(busy.value || !checkedIds.value.length) return;
      const ids=checkedIds.value.slice(), targets=state.rows.filter(row=>ids.includes(row.id));
      if(targets.some(row=>!row.analysis)){ElementPlus.ElMessage.warning('所选客户中有尚未分析的客户，请先完成分析或取消勾选。');return;}
      try {await ElementPlus.ElMessageBox.confirm(
        '确定删除选中的 '+targets.length+' 家客户？删除后这些客户的分析结果、核实记录和草稿将一并移除，后续获客不会再次添加这些官网，今日已用配额不退回。',
        '批量删除客户',{confirmButtonText:'删除',cancelButtonText:'取消',type:'warning',confirmButtonClass:'el-button--danger'});}
      catch {return;}
      await execute(async()=>{
        const data=await MarketingAPI.call('delete_batch',{ids});
        for(const id of ids) delete templateChoices[id];
        draftKey.value='';
        if(ids.includes(selectedId.value)) selectedId.value='';
        checkedIds.value=[];
        await apply(data); notice.value='已批量删除 '+targets.length+' 家客户'; logs.value.push(notice.value);
      });
    }
    async function toggleStar(row) {
      if(busy.value) return;
      try {
        const result=await MarketingAPI.call('star',{id:row.id,starred:!row.starred});
        row.starred=result.starred;
        notice.value=result.starred ? '已标记重点客户：'+row.name : '已取消星标：'+row.name;
      } catch(e) {error.value=e.message;}
    }
    async function copyCustomerInfo(value) {try {await navigator.clipboard.writeText(String(value)); ElementPlus.ElMessage.success('已复制');} catch {error.value='复制未完成，可选择文字后按 Ctrl+C。';}}
    function choose(row) {if(row) selectedId.value=row.id;}
    function label(key,code) {return state.options[key]?.find(v=>v[0]===code)?.[1] || code;}
    function text(value) {return typeof value==='string' ? value : JSON.stringify(value,null,2);}
    watch([query,grade,status,starFilter],()=>{page.value=1;});
    watch(filtered,()=>{page.value=Math.max(1,Math.min(page.value,Math.ceil(filtered.value.length/12)));});
    watch(selectedId,()=>{draftKey.value='';if(selected.value?.analysis_model && state.models.includes(selected.value.analysis_model)) model.value=selected.value.analysis_model;nextTick(()=>{if(detailScroll.value)detailScroll.value.scrollTop=0;});});
    onMounted(bootstrap); onBeforeUnmount(()=>{disposed=true; clearTimeout(timer);});
    return {pendingAction,apolloCompanyOpen,researchApollo,revealApolloEmail,apolloEligible,state,loading,error,notice,profileName,profile,selected,analysis,query,grade,status,starFilter,page,visible,filtered,metrics,
      model,editor,taskDialog,originalName,form,settings,plan,logs,job,pollingError,draftKey,busy,bootstrap,refresh,editProfile,saveProfile,
      showTask,planTask,discover,resume,start,stop,review,openEmail,removeCustomer,removeCustomers,toggleStar,checkedIds,onSelectionChange,duplicateExcluded,choose,label,text,retryPoll,optionsFor,onRegions,
      verificationDialog,verificationTarget,verificationCustomer,verification,verificationBusy,copyCustomerInfo,detailScroll,customerCardOpen,
      templateRecommendation,selectedTemplate,templateReady,selectTemplate,restoreTemplate,generateDraft,
      promptDialog,promptText,promptMeta,promptBusy,promptError,openPrompt,savePrompt,resetPrompt,
      autoOn,autoBusy,toggleAuto};
  }}).component('customer-information-card',globalThis.KulonCustomerCard).component('email-template-picker',globalThis.KulonTemplatePicker).use(ElementPlus,{locale:ElementPlusLocaleZhCn}).mount('#app');
})();
