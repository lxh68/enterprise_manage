/* Shared, runtime-only Vue customer dossier. Text is never rendered as HTML. */
(() => {
  const clean=value=>typeof value==='string' ? value.trim() : '';
  const list=value=>Array.isArray(value)?value:[];
  const labels={person:'联系人',email:'邮箱',phone:'电话',mobile:'手机',whatsapp:'WhatsApp'};
  const objectives={first_contact:'首次触达',reactivation:'客户唤醒',reorder:'复购推荐',cross_sell:'交叉推荐'};
  function information(record={},analysis=null,mode='marketing',direction='') {
    const crm=mode==='private', contacts=[], seen=new Map();
    function add(kind,value,source,status,url='') {
      value=clean(value); if(!value)return;
      const key=(kind==='mobile'?'phone':kind)+':'+(kind==='email'?value.toLowerCase():value);
      if(seen.has(key)) {
        const previous=seen.get(key);
        if(!previous.sources.includes(source))previous.sources.push(source);
        if(url && !previous.urls.includes(url))previous.urls.push(url);
        return;
      }
      const entry={kind,label:labels[kind]||'公开联系信息',value,sources:[source],status,urls:url?[url]:[]};
      seen.set(key,entry);contacts.push(entry);
    }
    if(crm) {
      add('person',record.contName,'孚盟资料','联系人身份与职责待确认');
      add('email',record.mailAddress,'孚盟资料','未据此确认采购负责人身份');
      add('mobile',record.mobile,'孚盟资料','待业务员确认');
      add('phone',record.tel,'孚盟资料','待业务员确认');
      add('whatsapp',record.whatsapp || record.realWp,'孚盟资料','待业务员确认');
      for(const contact of list(analysis?.contacts))add(contact.kind,contact.value,'官网公开信息',contact.status,clean(contact.source));
    } else {
      for(const page of list(record.pages)) {
        for(const email of list(page.emails))add('email',email,'官网公开信息','公开邮箱不代表采购负责人邮箱',clean(page.url));
        for(const phone of list(page.phones))add('phone',phone,'官网公开信息','号码用途待确认',clean(page.url));
      }
      for(const email of list(record.public_emails))add('email',email,'官网公开信息','公开邮箱不代表采购负责人邮箱');
      add('email',record.email,'官网公开信息','公开邮箱不代表采购负责人邮箱');
    }
    const facts=crm ? list(analysis?.facts).filter(f=>f.dimension==='website' && clean(f.quote)
      && ['business','product_fit'].includes(f.topic || 'business')).map(f=>({text:clean(f.text),url:clean(f.url)}))
      : list(analysis?.grounded_facts).filter(f=>list(f.evidence).some(e=>clean(e.quote))).map(f=>({text:clean(f.text),url:clean(f.evidence?.[0]?.url)}));
    const summary=facts.filter(f=>f.text).slice(0,3);
    const crmSummary=crm && !summary.length && clean(record.productRange);
    if(crmSummary)summary.push({text:'主营产品／业务：'+crmSummary,url:''});
    const meta=crm ? [['国家／地区',record.labels?.countryId || record.countryId],['行业',record.labels?.industry || record.industry],
      ['企业规模',record.labels?.staffSize || record.staffSize],['客户阶段',record.labels?.custStage || record.custStage]]
      : [['国家／地区',record.country],['行业',record.industry],['企业类型',record.customer_type],['企业规模',record.size]];
    return {company:clean(crm?record.custName:record.name)||'客户信息',
      website:clean(crm?record.web:record.url || record.website) || clean(analysis?.due_diligence?.identity?.website_discovery?.url),
      meta:meta.filter(pair=>clean(pair[1])),contacts,summary,
      summarySource:crmSummary?'孚盟资料，尚未取得官网业务依据':'官网引用摘录，业务解释待复核',
      direction:clean(analysis?.strategy?.reason) || clean(direction) || '完成分析后展示建议沟通切入点。',
      directionTitle:objectives[analysis?.strategy?.type] || clean(analysis?.strategy?.type) || '建议沟通方向',
      nextStep:clean(analysis?.questions?.[0]) || clean(analysis?.due_diligence?.next_actions?.[0]) || '先核实实际需求与负责联系人，再确定下一步。',
      analyzedAt:clean(analysis?.analyzed_at),pending:!analysis,
      collectionNote:crm && analysis?.campaign?.collect_contacts===false?'本次未启用官网联系方式补全，仍展示已有孚盟资料。':''};
  }
  globalThis.KulonCustomerInformation=information;
  const {h}=Vue;
  globalThis.KulonCustomerCard={
    props:{record:{type:Object,default:()=>({})},analysis:{type:Object,default:null},mode:{type:String,default:'marketing'},direction:{type:String,default:''},compact:{type:Boolean,default:false}},
    emits:['copy'],
    setup(props,{emit}) {return ()=>{
      const card=information(props.record,props.analysis,props.mode,props.direction);
      const section=(title,children,extra='')=>h('section',{class:'customer-card-section '+extra},[h('h3',title),...children]);
      return h('article',{class:['customer-information-card',props.compact?'compact-customer-card':'']},[
        h('header',{class:'customer-card-header'},[h('div',[h('div',{class:'customer-card-eyebrow'},'CUSTOMER PROFILE / 客户信息卡'),h('h2',card.company)]),
          h('span',{class:'customer-card-state'},card.pending?'已有资料 · 分析待完成':'分析资料 · 待业务员复核')]),
        h('div',{class:'customer-card-meta'},card.meta.map(([label,value])=>h('div',[h('small',label),h('span',value)]))),
        h('div',{class:'customer-card-columns'},[
          section('公司简介',card.summary.length ? [h('small',{class:'customer-card-source'},card.summarySource),...card.summary.map(item=>h('div',{class:'customer-card-fact'},[h('p',item.text),item.url?h('small',{class:'customer-card-source'},'来源：'+item.url):null]))] : [h('p',{class:'customer-card-muted'},'尚未取得有来源支持的公司简介，请查看分析缺口或补充官网资料。')]),
          section('联系方式',[card.website?h('div',{class:'customer-card-contact'},[h('div',[h('small','官网／已有网址'),h('strong',card.website),h('small',{class:'customer-card-source'},'网址与企业主体请结合分析依据核对')]),h('button',{type:'button',onClick:()=>emit('copy',card.website)},'复制')]):null,
            ...card.contacts.map(item=>h('div',{class:'customer-card-contact'},[h('div',[h('small',item.label),h('strong',item.value),h('small',{class:'customer-card-source'},item.sources.join(' / ')+' · '+item.status),...item.urls.map(url=>h('small',{class:'customer-card-source'},url))]),h('button',{type:'button',onClick:()=>emit('copy',item.value)},'复制')])),
            !card.contacts.length?h('p',{class:'customer-card-muted'},'尚未取得可展示的联系人、邮箱或电话，需进一步核实。'):null,
            card.collectionNote?h('p',{class:'customer-card-muted'},card.collectionNote):null]),
          section('建议切入方向',[h('small',{class:'customer-card-source'},card.directionTitle+' · 沟通建议，实际需求待确认'),h('p',card.direction),h('h4','下一步建议'),h('p',card.nextStep)],'customer-card-angle')
        ]),card.analyzedAt?h('footer',{class:'customer-card-source'},'分析时间：'+card.analyzedAt):null
      ]);
    };}
  };
})();
