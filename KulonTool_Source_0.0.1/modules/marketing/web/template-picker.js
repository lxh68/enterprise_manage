/* Shared built-in template picker. The recommendation remains immutable. */
(() => {
  const {h,computed,resolveComponent}=Vue;
  globalThis.KulonTemplateRecommendation=(analysis,mode='marketing')=>{
    if(mode==='private')return {template_id:analysis?.strategy?.template_id || '',reason:analysis?.strategy?.reason || '',source:'ai'};
    return analysis?.template_recommendation || {template_id:analysis?.strategy?.template_id || '',reason:analysis?.strategy?.reason || '',source:'rules'};
  };
  globalThis.KulonTemplatePicker={
    props:{modelValue:{type:String,default:''},options:{type:Array,default:()=>[]},recommendation:{type:Object,default:()=>({})},disabled:Boolean},
    emits:['update:modelValue','restore'],
    setup(props,{emit}){
      const recommended=computed(()=>props.options.find(item=>item.id===props.recommendation.template_id));
      const chosen=computed(()=>props.options.find(item=>item.id===props.modelValue));
      return ()=>h('section',{class:'email-template-picker'},[
        h('h3','邮件模板选择'),
        h('div',{class:'template-recommendation'},[
          h('small',props.recommendation.source==='rules'?'历史规则建议':'AI 推荐模板'),
          h('strong',recommended.value?.name || '尚无有效推荐，请手动选择内置模板'),
          props.recommendation.reason?h('p',props.recommendation.reason):null
        ]),
        h('label',{class:'template-choice-label'},'本次实际使用的模板'),
        h(resolveComponent('ElSelect'),{modelValue:props.modelValue,disabled:props.disabled,filterable:true,clearable:true,
          placeholder:'选择邮件生成器内置模板','aria-label':'本次邮件模板',
          'onUpdate:modelValue':value=>emit('update:modelValue',typeof value==='string'?value:'')},
          ()=>props.options.map(item=>h(resolveComponent('ElOption'),{key:item.id,label:item.name,value:item.id}))),
        h('div',{class:'template-choice-status'},[
          h('span',chosen.value ? (props.modelValue===recommended.value?.id ? props.recommendation.source==='rules'?'沿用历史规则建议':'采用 AI 推荐' : '已手动切换模板') : '尚未选择模板'),
          h(resolveComponent('ElButton'),{link:true,type:'primary',disabled:props.disabled || !recommended.value || props.modelValue===recommended.value?.id,
            onClick:()=>emit('restore')},()=>props.recommendation.source==='rules'?'使用规则建议':'恢复 AI 推荐')
        ]),
        chosen.value?h('p',{class:'template-showcase'},'模板展示产品：'+(chosen.value.showcase_models?.join('、') || '以邮件生成器内维护的产品为准')):null,
        h('p',{class:'template-policy'},'生成正文和带入邮件生成器均使用本次所选模板。模板产品为固定展示，具体适配需确认。')
      ]);
    }
  };
})();
