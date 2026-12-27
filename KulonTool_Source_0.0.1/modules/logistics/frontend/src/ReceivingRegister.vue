<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { call } from './api'

interface Order { purchase_no:string; supplier:string; sales:string; status:string; quantity:number; accepted:number; direct:number }
interface Line { id:string; model:string; order:string; quantity:number; remaining:number; paid_at:string }
interface Receipt { id:string; demand_line:string; arrived:number; accepted:number; archived:number; received_at:string; warehouse:string; receiver:string; notice_status:string|null; notice_error:string; salesperson:string }
interface Direct { id:string; line_id:string; tracking_no:string; quantity:number; signed:number; stage:string|null; ship_date:string; signatures:{signed_date:string;signer:string;quantity:number}[] }
interface Detail { number:string; lines:Line[]; receipts:Receipt[]; direct:Direct[]; photos:Record<string,{id:string;name:string}> }
const statuses=['待到货','部分入库','已入库','直发待签收','已交付']
const query=ref(''), filter=ref(''), offset=ref(0), more=ref(false)
const rows=ref<Order[]>([]), detail=ref<Detail>(), editable=ref(false)
const busy=ref(false), error=ref(''), message=ref('')
const today=()=>new Date(Date.now()+8*3600000).toISOString().slice(0,10)
const lineId=ref(''), date=ref(today()), arrived=ref(1), warehouse=ref('杭州仓'), receiver=ref('')
const file=ref<File>(), preview=ref(''), photoKey=ref(0), signer=ref(''), signQty=ref(1), archiveQty=ref(1)
const requestId=ref(crypto.randomUUID())
const available=computed(()=>detail.value?.lines.filter(l=>l.remaining>0)??[])
const line=computed(()=>available.value.find(l=>l.id===lineId.value))
function model(id:string){return detail.value?.lines.find(l=>l.id===id)?.model||id}
async function run(fn:()=>Promise<void>){
  if(busy.value)return
  busy.value=true; error.value=''; message.value=''
  try{await fn()}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{busy.value=false}
}
async function list(){
  const result=await call<{items:Order[];more:boolean;editable:boolean}>('receiving.list',{query:query.value,status:filter.value,offset:offset.value})
  rows.value=result.items; more.value=result.more; editable.value=result.editable
}
function search(start:number){void run(async()=>{offset.value=start;detail.value=undefined;await list()})}
function resetForm(){
  lineId.value=available.value[0]?.id??''; arrived.value=line.value?.remaining??1
  file.value=undefined; photoKey.value++; preview.value=''; date.value=today()
  signer.value=''; signQty.value=archiveQty.value=1; requestId.value=crypto.randomUUID()
}
async function load(number:string){
  detail.value=await call<Detail>('receiving.detail',{number}); resetForm()
}
function selectLine(){arrived.value=line.value?.remaining??1}
function chooseFile(e:Event){file.value=(e.target as HTMLInputElement).files?.[0]}
async function encoded(f:File) {
  if(f.size>5*1024*1024)throw new Error('凭证照片请小于 5 MB')
  return new Promise<string>((resolve,reject)=>{
    const r=new FileReader();r.onerror=()=>reject(new Error('无法读取照片'))
    r.onload=()=>resolve(String(r.result).split(',')[1]);r.readAsDataURL(f)
  })
}
async function write(action:string,input:object){
  const number=detail.value!.number
  await call('receiving.'+action,{request_id:requestId.value,input})
  await load(number);await list();message.value='已保存'
}
function receive(){void run(async()=>{
  if(!file.value||!line.value)throw new Error('请选择待收商品并上传凭证')
  await write('receive',{purchaseNo:detail.value!.number,lineId:line.value.id,date:date.value,
    warehouse:warehouse.value,receiver:receiver.value,arrived:arrived.value,accepted:arrived.value,
    photo:{name:file.value.name,content:await encoded(file.value)}})
})}
const noticeLabels:Record<string,string>={pending:'待通知',sending:'发送中',sent:'已通知',failed:'发送失败'}
function retryNotice(batch:string){void run(async()=>{
  const number=detail.value!.number
  await call('receiving.notify',{batch})
  await load(number)
})}
function photo(batch:string){void run(async()=>{
  const info=detail.value!.photos[batch]
  const result=await call<{name:string;content:string}>('receiving.photo',{batch,photo:info.id})
  preview.value='data:image/'+(result.name.toLowerCase().endsWith('.png')?'png':'jpeg')+';base64,'+result.content
})}
onMounted(()=>search(0))
</script>
<template>
<section class="receiving">
  <header><h2>仓库到货登记</h2><form @submit.prevent="search(0)">
    <input aria-label="查找采购单" placeholder="采购单号 / 销售单号 / 供应商" v-model="query">
    <select aria-label="交付状态" v-model="filter" @change="search(0)"><option value="">全部状态</option><option v-for="s in statuses" :key="s">{{s}}</option></select>
    <button :disabled="busy">查询</button></form></header>
  <p v-if="error" role="alert">{{error}}</p><p v-if="message" role="status">{{message}}</p>
  <table><thead><tr><th>采购单 / 销售单</th><th>供应商</th><th>采购数量</th><th>已入库</th><th>供应商直发</th><th>交付状态</th></tr></thead>
    <tbody><tr v-for="r in rows" :key="r.purchase_no"><td><button :disabled="busy" @click="run(()=>load(r.purchase_no))">{{r.purchase_no}}</button><small>{{r.sales}}</small></td>
      <td>{{r.supplier}}</td><td>{{r.quantity}}</td><td>{{r.accepted}}</td><td>{{r.direct}}</td><td>{{r.status}}</td></tr></tbody></table>
  <p v-if="!rows.length&&!busy">暂无匹配的已付款采购单</p>
  <nav v-if="offset||more"><button :disabled="busy||!offset" @click="search(offset-30)">上一页</button><button :disabled="busy||!more" @click="search(offset+30)">下一页</button></nav>
  <section v-if="detail"><h3>{{detail.number}}</h3>
    <form v-if="editable&&available.length" @submit.prevent="receive"><fieldset :disabled="busy"><legend>登记到货入库</legend>
      <label>采购商品<select v-model="lineId" @change="selectLine"><option v-for="l in available" :key="l.id" :value="l.id">{{l.order}} · {{l.model}} · 待收 {{l.remaining}}</option></select></label>
      <label>到货日期<input type="date" required :min="line?.paid_at" :max="today()" v-model="date"></label>
      <label>仓库<input required v-model.trim="warehouse"></label><label>收货人<input required v-model.trim="receiver"></label>
      <label>到货数量<input required type="number" min="1" :max="line?.remaining" v-model.number="arrived"></label>
      <label>交付凭证照片<input :key="photoKey" type="file" required accept="image/jpeg,image/png" @change="chooseFile"></label>
      <button>确认入库</button></fieldset></form>
    <h4>入库批次</h4><p v-if="!detail.receipts.length">暂无入库记录</p>
    <article v-for="b in detail.receipts" :key="b.id"><strong>{{model(b.demand_line)}} · {{b.id}}</strong>
      <p>{{b.received_at}} · {{b.warehouse}} · 收货人 {{b.receiver}} · 到货 {{b.arrived}} · 入库 {{b.accepted}} · 已归档 {{b.archived}}</p>
      <button v-if="detail.photos[b.id]" :disabled="busy" @click="photo(b.id)">查看凭证</button>
      <div v-if="b.notice_status">
        <span>到仓通知 · {{ b.salesperson || '业务员未匹配' }} · {{ noticeLabels[b.notice_status] }} {{ b.notice_error }}</span>
        <button v-if="editable && b.notice_status !== 'sent'" :disabled="busy" @click="retryNotice(b.id)">重试通知</button>
      </div>
      <form v-if="editable&&b.archived<b.accepted" @submit.prevent="run(()=>write('archive',{receiptNo:b.id,quantity:archiveQty}))">
        <label>归档数量<input type="number" required min="1" :max="b.accepted-b.archived" v-model.number="archiveQty"></label><button :disabled="busy">归档</button></form></article>
    <template v-if="detail.direct.length"><h4>供应商直发记录</h4>
      <article v-for="b in detail.direct" :key="b.id"><strong>{{model(b.line_id)}} · {{b.tracking_no}}</strong>
        <p>{{b.ship_date}} · 直发 {{b.quantity}} 件</p>
        <p v-for="s in b.signatures" :key="s.signed_date+s.signer+s.quantity">{{s.signed_date}} · {{s.signer}} 签收 {{s.quantity}} 件</p>
        <button v-if="detail.photos[b.id]" :disabled="busy" @click="photo(b.id)">查看凭证</button>
        <p v-if="b.stage==='handed'">已交接，签收进展见运输跟踪。</p>
        <form v-else-if="editable&&b.signed<b.quantity" @submit.prevent="run(()=>write('sign',{directNo:b.id,date:date,signer,quantity:signQty}))">
          <label>签收人<input required v-model.trim="signer"></label><label>签收日期<input type="date" required :min="b.ship_date" :max="today()" v-model="date"></label>
          <label>签收数量<input required type="number" min="1" :max="b.quantity-b.signed" v-model.number="signQty"></label><button :disabled="busy">登记历史批次签收</button></form>
      </article></template>
    <figure v-if="preview"><button @click="preview=''">关闭凭证</button><img :src="preview" alt="交付凭证"></figure>
  </section>
</section>
</template>
<style scoped>
.receiving{font:14px/1.5 'Microsoft YaHei',sans-serif;color:#21392f}.receiving header,.receiving form,.receiving nav{display:flex;align-items:end;gap:8px;flex-wrap:wrap}.receiving header{justify-content:space-between}.receiving h2{margin:8px 0}.receiving table{border-collapse:collapse;width:100%;margin:12px 0}.receiving td,.receiving th,.receiving article{padding:7px;text-align:left;border-bottom:1px solid #dae4de}.receiving small,.receiving label{display:block}.receiving label{display:grid}.receiving fieldset{display:flex;flex-wrap:wrap;gap:10px;align-items:end;border:1px solid #bacdc3;border-radius:6px}.receiving button,.receiving input,.receiving select{font:inherit;border:1px solid #b9c9c0;border-radius:5px;background:white;padding:5px 8px}.receiving button{cursor:pointer;color:#155e45}.receiving [role=alert]{color:#a12b22}.receiving img{display:block;max-width:100%;max-height:420px}
</style>
