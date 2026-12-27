const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const root=path.join(__dirname,'../modules/marketing/web');
function model(){const ctx={Vue:{h:()=>{}}};vm.createContext(ctx);vm.runInContext(fs.readFileSync(path.join(root,'customer-card.js'),'utf8'),ctx);return ctx.KulonCustomerInformation;}
test('private card keeps CRM contacts when a mail recommendation is incomplete',()=>{
  const info=model()({custName:'Fixture Company',contName:'Alex',mailAddress:'alex@example.test',tel:'+49 12345678',
    productRange:'Industrial panels',remarks:'Internal-only note',labels:{countryId:'德国',industry:'自动化'}},
    {strategy_status:'needs_retry',facts:[],strategy:{reason:'方案待重试'},campaign:{collect_contacts:false}},'private');
  assert.equal(info.company,'Fixture Company');assert.equal(info.summary[0].text,'主营产品／业务：Industrial panels');
  assert.ok(info.contacts.some(c=>c.value==='alex@example.test' && c.sources[0]==='孚盟资料'));
  assert.ok(!JSON.stringify(info).includes('Internal-only note'));assert.ok(info.collectionNote);
});
test('country news cannot become a company biography and unquoted facts are omitted',()=>{
  const info=model()({custName:'Fixture'}, {facts:[
    {dimension:'country',topic:'business',text:'Market grew 50%',quote:'Market grew 50%'},
    {dimension:'website',topic:'business',text:'Builds control panels',quote:'We build control panels',url:'https://example.test/about'},
    {dimension:'website',topic:'business',text:'Unquoted assertion'}]},'private');
  assert.equal(info.summary.length,1);assert.equal(info.summary[0].text,'Builds control panels');
});
test('website and CRM contacts retain both sources without duplicate rows',()=>{
  const info=model()({custName:'Fixture',mailAddress:'sales@example.test'},
    {contacts:[{kind:'email',value:'sales@example.test',source:'https://example.test/contact',status:'待确认'}]},'private');
  assert.equal(info.contacts.length,1);assert.equal(info.contacts[0].sources.length,2);
  assert.equal(info.contacts[0].urls[0],'https://example.test/contact');
});
test('new prospect card uses supported facts and real collected contacts only',()=>{
  const info=model()({name:'New Fixture',country:'德国',email:'sales@example.test',public_emails:['sales@example.test'],
    contact:'未找到联系人',pages:[{url:'https://example.test/contact',emails:['sales@example.test'],phones:['+49 12345678']}]},
    {grounded_facts:[{text:'Builds equipment',evidence:[{quote:'We build equipment',url:'https://example.test'}]},
      {text:'Unsupported claim',evidence:[]}],strategy:{reason:'先询问设备供电需求'}},'marketing');
  assert.equal(info.contacts.length,2);assert.equal(info.summary.length,1);
  assert.equal(info.direction,'先询问设备供电需求');assert.ok(!info.contacts.some(c=>c.kind==='person'));
});
test('missing information is explicit and does not inherit a previous customer',()=>{
  const info=model()({custName:'Second Fixture'},null,'private');
  assert.equal(info.pending,true);assert.equal(info.summary.length,0);assert.equal(info.contacts.length,0);
  assert.equal(info.company,'Second Fixture');
});
test('both entry pages load the same local runtime-only customer card',()=>{
  for(const module of ['marketing','private_development']){
    const index=fs.readFileSync(path.join(__dirname,'../modules',module,'web/index.html'),'utf8');
    assert.ok(index.includes('customer-card.css'));assert.ok(index.includes('customer-card.js'));
    assert.ok(index.indexOf('customer-card.js')<index.indexOf('src="app.js"'));
  }
  const code=fs.readFileSync(path.join(root,'customer-card.js'),'utf8');
  assert.ok(!code.includes('innerHTML'));assert.ok(!code.includes('new Function'));
});
