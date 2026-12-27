// Contract test: current template owns product cards when applying personalized copy.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const nodes = new Map();
const node = id => {
  if (!nodes.has(id)) nodes.set(id, {value: '', scrollTop: 0});
  return nodes.get(id);
};
const products = [{model: 'USER-EDITED-A'}, {model: 'USER-EDITED-B'}, {model: 'USER-EDITED-C'}];
const context = {
  templateReady: true, loading: false,
  availableTemplates: [{id: 'classic-brand'},{id:'enclosed-power'}], state: {products: []},
  fields: {intro: 'intro', fit_reason: 'fit', next_step: 'next', subject:'subject', hero_title:'hero', hero_description:'hero-description', cta_label:'cta', closing:'closing'}, $: node,
  collect: () => ({}), selected() {}, renderEmail() {},
  window: {scrollTo() {}}, document: {querySelector: node},
  async applyTemplate(id) {
    context.appliedTemplateId=id;context.state.products = structuredClone(products);
    node('hero').value='Short template headline';node('hero-description').value='Short template subtitle';
    node('next').value='Discuss your requirements';node('cta').value='Contact us';node('fit').value='Default template fit';
  },
  api: {products() { throw Error('Template products must not be looked up or replaced by marketing'); }},
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(__dirname, '../modules/marketing/web/email-demo-handoff.js'), 'utf8'), context);
(async () => {
  await context.kulonMarketingDemo.apply({template_id: 'classic-brand', product_policy: 'template_default',
    models: [], company: 'Fixture', contact: '', market: 'Germany',
    content: {intro: 'Verified company-specific opening', fit_reason: 'Relevant support angle', next_step: 'One precise question'}});
  assert.deepEqual(context.state.products, products);
  assert.equal(node('intro').value, 'Verified company-specific opening');
  assert.equal(node('fit').value, 'Relevant support angle');
  assert.equal(node('next').value, 'One precise question');
  const editor = fs.readFileSync(path.join(__dirname, '../modules/email/web/editor.js'), 'utf8');
  vm.runInContext(editor.slice(editor.indexOf('globalThis.kulonMarketing = {')), context);
  await context.kulonMarketing.apply({template_id: 'classic-brand', product_policy: 'template_default',
    company: 'Formal fixture', market: 'Germany', content: {intro: 'Formal customer-specific copy'}});
  assert.deepEqual(context.state.products, products);
  assert.equal(node('intro').value, 'Formal customer-specific copy');
  assert.equal(context.kulonMarketingApplied, 'Formal fixture');
  await context.kulonMarketing.apply({template_id:'enclosed-power',product_policy:'template_default',company:'Manual template fixture',market:'Germany',content:{intro:'Copy for the selected built-in template'}});
  assert.equal(context.appliedTemplateId,'enclosed-power');
  assert.equal(node('template-select').value,'enclosed-power');
  assert.deepEqual(context.state.products,products);
  const opening='We noticed your industrial control panel business.';
  const angle='Could we discuss power supply needs for your panel applications?';
  const question='Who would be the right contact for this discussion?';
  await context.kulonMarketing.apply({template_id:'enclosed-power',product_policy:'template_default',company:'Legacy split copy',market:'Germany',content:{
    subject:'Power supply cooperation',intro:opening,fit_reason:angle,next_step:question,
    hero_title:'Long generated hero must not replace the template',hero_description:'Unwanted repeated analysis',cta_label:'Long generated button copy',closing:'Thank you.'}});
  assert.equal(node('intro').value,opening+'\n\n'+angle+'\n\n'+question);
  assert.equal(node('fit').value,'');
  assert.equal(node('next').value,'Discuss your requirements');
  assert.equal(node('hero').value,'Short template headline');
  assert.equal(node('hero-description').value,'Short template subtitle');
  assert.equal(node('cta').value,'Contact us');
  assert.equal(node('closing').value,'Thank you.');
  assert.deepEqual(context.state.products,products);
  // Both acquisition and private drafts use this same native editor contract.
  for(const company of ['New prospect','Private customer']) {
    await context.kulonMarketing.apply({template_id:'classic-brand',product_policy:'template_default',company,market:'Germany',
      copy_layout:'body_first_v1',content:{subject:'Focused question',intro:opening+'\n\n'+question,closing:''}});
    assert.equal(node('intro').value,opening+'\n\n'+question);
    assert.equal(node('fit').value,'');
    assert.equal(node('closing').value,'');
    assert.equal(node('hero').value,'Short template headline');
  }
  assert.equal(context.kulonMarketing.bodyCopy({intro:opening+'\n\n'+question,fit_reason:opening,next_step:question}).intro,opening+'\n\n'+question);
  // Since 4b49ead (3.0.46) an empty body is accepted on purpose: a draft whose
  // generation failed still opens the editor instead of dropping the handoff.
  await context.kulonMarketing.apply({template_id:'enclosed-power',product_policy:'template_default',content:{intro:''}});
  assert.equal(context.appliedTemplateId,'enclosed-power');
  console.log('MARKETING_HANDOFF_OK: template products preserved; personalized body applied.');
})().catch(error => { console.error(error); process.exitCode = 1; });
