<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElDialog } from 'element-plus'
import 'element-plus/es/components/dialog/style/css'
import { call } from '../api'
import { methodLabels, states } from '../shipmentTypes'
import '../logistics-icons.css'

type Method = keyof typeof methodLabels
interface Archive {order_no:string; customer:string; method:Method; handed_at:string; file_count:number}
interface Attachment {id:string; kind:'photo'|'document'; filename:string; mime:string}
interface RecordDetail extends Omit<Archive,'file_count'> {
  location:string; carrier:string; contact:string; handed_by:string
  bills:{number:string; status:keyof typeof states}[]; files:Attachment[]
}
const rows = ref<Archive[]>([]), detail = ref<RecordDetail>(), selected = ref('')
const query = ref(''), applied = ref(''), method = ref(''), more = ref(false)
const loading = ref(false), fetching = ref(false), listError = ref(''), detailError = ref(''), fileError = ref('')
const preview = ref(''), previewName = ref(''), busy = ref('')
const pickup = computed(() => detail.value?.method === 'customer_pickup')
let listRequest = 0, detailRequest = 0
const sections = computed(() => [
  {title:pickup.value?'提货凭证':'随货单据', icon:'document', files:detail.value?.files.filter(f=>f.kind==='document') || [],
   empty:pickup.value?'发货登记中未附提货凭证。':'发货登记中未附商业发票（CI）、装箱单（PL）或其他单据。'},
  {title:'发货照片', icon:'image', files:detail.value?.files.filter(f=>f.kind==='photo') || [], empty:'这笔交接记录未附货物照片。'}
])
function time(value:string) {
  const d=new Date(value)
  return Number.isNaN(d.getTime())?'—':d.toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})
}
function message(e:unknown) {return e instanceof Error?e.message:String(e)}
async function select(order:string) {
  const id=++detailRequest
  selected.value=order; detail.value=undefined; detailError.value=''; fileError.value=''; preview.value=''; busy.value=''
  fetching.value=!!order
  if (!order) return
  try {
    const result=await call<RecordDetail>('documents.detail',{order})
    if(id===detailRequest) detail.value=result
  } catch(e) {if(id===detailRequest) detailError.value=message(e)}
  finally {if(id===detailRequest) fetching.value=false}
}
async function search(append=false) {
  const id=++listRequest
  if(!append){applied.value=query.value.trim(); rows.value=[]; more.value=false; void select('')}
  loading.value=true; listError.value=''
  try {
    const page=await call<{items:Archive[];more:boolean}>('documents.list',{query:applied.value,method:method.value,offset:rows.value.length})
    if(id!==listRequest)return
    rows.value.push(...page.items); more.value=page.more
    if(!selected.value && rows.value.length) void select(rows.value[0].order_no)
  } catch(e){if(id===listRequest)listError.value=message(e)}
  finally {if(id===listRequest)loading.value=false}
}
async function open(file:Attachment, save=false) {
  const id=detailRequest, payload={order:selected.value,id:file.id}
  fileError.value='';busy.value=file.id
  try {
    if(save || !file.mime.startsWith('image/')){
      const reply=await window.tkwry?.invoke('logistics_save_document',{payload}) as {ok:boolean;message?:string}|undefined
      if(!reply?.ok)throw Error(reply?.message||'附件保存失败')
    }else{
      const result=await call<{mime:string;content:string}>('documents.file',payload)
      if(id===detailRequest){previewName.value=file.filename;preview.value='data:'+result.mime+';base64,'+result.content}
    }
  } catch(e){if(id===detailRequest)fileError.value=message(e)}
  finally{if(id===detailRequest)busy.value=''}
}
onMounted(()=>search())
</script>

<template>
  <main class="archive">
    <header class="mast"><span class="mark logistics-icon icon-document"></span><div><h1>物流单据管理</h1><p>按销售订单查阅交接凭证、随货单据和运单</p></div></header>
    <form class="tools" @submit.prevent="search()">
      <input v-model="query" aria-label="搜索订单" placeholder="销售订单号 / 客户名称 / 运单号" type="search">
      <select v-model="method" aria-label="发货方式" @change="search()"><option value="">全部发货方式</option><option v-for="(label,key) in methodLabels" :key="key" :value="key">{{label}}</option></select>
      <button class="primary">查询</button>
    </form>
    <div class="layout">
      <aside class="panel"><h2>已交接订单</h2>
        <p v-if="listError" class="error" role="alert">{{listError}} <button @click="search(!!rows.length)">重试</button></p>
        <p v-if="!rows.length && !listError" class="muted">{{loading?'正在读取订单…':'没有符合条件的已交接订单'}}</p>
        <button v-for="row in rows" :key="row.order_no" class="order" :aria-pressed="selected===row.order_no" @click="select(row.order_no)">
          <strong>{{row.order_no}}</strong><span>{{row.customer}}</span>
          <small>{{methodLabels[row.method] || '待确认'}} · {{row.file_count}} 个附件</small>
        </button>
        <button v-if="more" class="more" :disabled="loading" @click="search(true)">{{loading?'读取中…':'加载更多订单'}}</button>
      </aside>
      <article class="panel dossier">
        <template v-if="detail">
          <header class="identity"><div><small>销售订单</small><h2>{{detail.order_no}}</h2><p>{{detail.customer}}</p></div><span class="tag">{{methodLabels[detail.method] || '待确认'}}</span></header>
          <dl><div><dt>交接时间（北京时间）</dt><dd>{{time(detail.handed_at)}}</dd></div><div><dt>交接地点</dt><dd>{{detail.location || '未登记'}}</dd></div>
            <div><dt>{{pickup?'提货人 / 单位':'交接人'}}</dt><dd>{{detail.contact || '未登记'}}</dd></div><div><dt>经办人</dt><dd>{{detail.handed_by || '未登记'}}</dd></div></dl>
          <section v-if="!pickup"><h3><i class="logistics-icon icon-truck"></i>承运与运单</h3>
            <p class="carrier">{{detail.carrier || '承运方未登记'}}</p>
            <div v-for="bill in detail.bills" :key="bill.number" class="entry"><strong>{{bill.number}}</strong><span class="tag">{{states[bill.status]}}</span></div>
            <p v-if="!detail.bills.length" class="muted">未登记运单号</p>
          </section>
          <p v-if="fileError" role="alert" class="error">{{fileError}}</p>
          <section v-for="group in sections" :key="group.icon"><h3><i class="logistics-icon" :class="'icon-'+group.icon"></i>{{group.title}}<small>{{group.files.length}}</small></h3>
            <div v-for="file in group.files" :key="file.id" class="entry"><span>{{file.filename}}</span><div class="actions"><button v-if="file.mime.startsWith('image/')" :disabled="!!busy" @click="open(file)">预览</button><button :disabled="!!busy" @click="open(file,true)">另存为</button></div></div>
            <p v-if="!group.files.length" class="muted">{{group.empty}}</p>
          </section>
        </template>
        <p v-else-if="detailError" class="error" role="alert">{{detailError}} <button @click="select(selected)">重试</button></p>
        <p v-else class="muted">{{fetching?'正在读取单据…':'选择订单查看单据'}}</p>
      </article>
    </div>
    <ElDialog :model-value="!!preview" :title="previewName" width="min(840px, 90vw)" @close="preview=''"><img class="preview" :src="preview || undefined" :alt="previewName"></ElDialog>
  </main>
</template>

<style scoped>
.archive{max-width:1480px;margin:auto;color:#19333e;font:14px/1.5 "Microsoft YaHei UI",sans-serif}.mast,.tools,.identity,.entry,.actions,h3{display:flex;align-items:center;gap:10px}.mast{margin:4px 0 18px}.mark{background:#dcf3e9;color:#08745b;width:46px;height:46px;border-radius:12px;font-size:25px}h1,h2,h3,p,dl,dd{margin:0}h1{font-size:23px}.mast p,small,dt,.muted{color:#526b78}.tools{margin-bottom:14px;flex-wrap:wrap}.tools input,.tools select,button{font:inherit;border:1px solid #cddbd8;border-radius:6px;background:white;color:inherit;padding:7px 11px}.tools input{width:min(350px,100%)}button{cursor:pointer}button:disabled{opacity:.6;cursor:wait}.tools .primary{background:#126c5a;color:white;border-color:#126c5a;padding-inline:20px}.layout{display:grid;grid-template-columns:minmax(225px,.38fr) minmax(0,1fr);gap:16px;align-items:start}.panel{background:white;border:1px solid #d9e3e5;border-radius:12px;padding:17px;min-width:0}.panel h2{font-size:17px}.order{display:grid;gap:3px;text-align:left;width:100%;margin-top:9px;padding:10px 12px;overflow-wrap:anywhere}.order:hover,.entry button:hover{background:#f1f7f5}.order[aria-pressed=true]{background:#eaf6f1;border-color:#4e9d84;box-shadow:inset 3px 0 #147459}.order strong,.identity h2,.entry strong{font-variant-numeric:tabular-nums}.identity{justify-content:space-between;align-items:flex-start}.identity h2{font-size:23px}.tag{background:#eaf4ef;color:#25684f;padding:3px 9px;border-radius:5px;font-size:12px;white-space:nowrap}dl{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:16px 0;background:#f5f8f8;padding:14px;border-radius:8px}dt,small{font-size:12px}dd,.entry,.identity{overflow-wrap:anywhere}.dossier section{padding:15px 0 4px;border-top:1px solid #dce6e5;margin-top:12px}h3{font-size:15px}h3 i{color:#12816b}h3 small{font-weight:normal}.entry{justify-content:space-between;border-bottom:1px solid #edf2f1;padding:9px 0}.entry button,.error button,.more{color:#116c58;padding:4px 9px}.actions{flex-shrink:0;gap:6px}.carrier,.muted,.error,.more{margin-top:9px}.error{color:#9d352c}.preview{display:block;max-width:100%;max-height:68vh;object-fit:contain;margin:auto}@media(max-width:700px){.layout{grid-template-columns:1fr}.layout aside{max-height:280px;overflow:auto}}
</style>
