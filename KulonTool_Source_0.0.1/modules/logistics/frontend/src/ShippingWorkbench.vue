<script setup lang="ts">
import { computed, onMounted, ref, shallowRef } from 'vue'
import { call } from './api'

const props = defineProps<{tracking?: boolean}>()
import { deliveryStatusLabel, methodLabels, states, type Row, type Detail, type Bill, type Status } from './shipmentTypes'
import { ElButton, ElHeader, ElInput } from 'element-plus'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/input/style/css'
import { useLogistics } from './store'
import './logistics-icons.css'
import ShipmentForm from './ShipmentForm.vue'
import { ClearField } from './shipmentControlIcons'
const query=ref(''), offset=ref(0), rows=ref<Row[]>([]), more=ref(false), editable=ref(false)
const selected=ref<Detail>(), busy=ref(false), error=ref(''), message=ref('')
const store = useLogistics()
const shipmentForm = ref<InstanceType<typeof ShipmentForm>>()
const pageSize = 30
const filters = [
  { key:'short', label:'待齐货', title:'待齐货订单', icon:'time', description:'尚未确认整单齐货' },
  { key:'pending', label:'待发货', title:'待发货订单', icon:'box', description:'尚未保存发货安排' },
  { key:'planned', label:'待交接', title:'待交接', icon:'truck', description:'已安排，待实际交接' },
  { key:'handed', label:'已发货', title:'已发货', icon:'dispatch-check', description:'已实际交接，含客户自提' },
] as const
type QueueFilter = typeof filters[number]['key'] | 'all'
const activeFilter = ref<QueueFilter>('all')
const searchText = ref('')
const countsReady = ref(false)
const dates = shallowRef<Record<string,string>>({})
function queue(row:Row) {
  if (row.stage === 'handed') return 'handed'
  if (row.status === '待齐货') return 'short'
  return row.stage === 'planned' ? 'planned' : 'pending'
}
const statistics = computed(() => filters.map(filter => ({
  ...filter, count: rows.value.filter(row => queue(row) === filter.key).length,
})))
const matches = computed(() => {
  const filter = filters.find(item => item.key === activeFilter.value)
  return rows.value.filter(row => (!filter || queue(row) === filter.key) &&
    (!searchText.value || [row.order_no,row.customer].some(value => value?.toLowerCase().includes(searchText.value))))
})
const pageRows = computed(() => props.tracking ? rows.value : matches.value.slice(offset.value,offset.value+pageSize))
const hasMore = computed(() => props.tracking ? more.value : offset.value+pageSize < matches.value.length)
const currentRow = computed(() => rows.value.find(row => row.order_no === selected.value?.order))
// Visual tone only; the status text itself comes from shipments.summary_status.
function statusTone(status: string) {
  switch (status) {
    case '待齐货': case '待安排': return 'amber'
    case '待交接': case '运输中': return 'blue'
    case '部分收货': return 'violet'
    case '已提货': case '已完成': return 'green'
    case '运输异常': return 'red'
    default: return 'gray'
  }
}
const prefix=props.tracking?'tracking':'shipment'
const updates=ref<Record<string,{status:Status; note:string; recipient:string}>>({})
const handed=computed(()=>selected.value?.shipment?.stage==='handed')
function stamp(value:string) { return new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}) }
function signed(value:Status) {return value==='customer_signed'||value==='recipient_signed'}
async function run(fn:()=>Promise<void>) {
  if(busy.value)return
  busy.value=true; error.value=''; message.value=''
  try{await fn()}catch(e){error.value=e instanceof Error?e.message:String(e)}finally{busy.value=false}
}
async function list() {
  type Page = {items:Row[]; more:boolean; editable:boolean}
  if (props.tracking) {
    const data=await call<Page>('tracking.list',{query:query.value,offset:offset.value})
    rows.value=data.items; more.value=data.more; editable.value=data.editable
    return
  }
  // Counts cover all authorized orders, even when the visible list is filtered.
  countsReady.value=false
  const all=new Map<string,Row>()
  let start=0
  while (true) {
    const page=await call<Page>('shipment.list',{query:'',offset:start})
    for (const row of page.items) all.set(row.order_no,row)
    editable.value=page.editable
    if (!page.more) break
    if (!page.items.length) throw new Error('销售订单列表未完整返回，请重新查询')
    start+=page.items.length
  }
  rows.value=[...all.values()]
  countsReady.value=true
}
const trackingSites = ['DHL', 'FedEx', 'UPS', '17TRACK'] as const
const activeBillId=ref('')
const activeBill=computed(()=>selected.value?.bills.find(bill=>bill.id===activeBillId.value))
const trackingSite = ref<typeof trackingSites[number]>('17TRACK')
function preferredSite(value:string) {
  if (/DHL|敦豪/i.test(value)) return 'DHL'
  if (/Fed\s*Ex|联邦快递/i.test(value)) return 'FedEx'
  if (/\bUPS\b|联合包裹/i.test(value)) return 'UPS'
}
function lookup(bill:Bill) {
  void run(async()=>{
    let reply
    try {
      reply=await window.tkwry?.invoke('logistics_open_tracking_site', {payload:{
      order:selected.value!.order, bill:bill.id, site:trackingSite.value,
    }}) as {ok:boolean;message?:string}|undefined
    } catch (cause) {
      if (/unknown method.*logistics_open_tracking_site/i.test(String(cause))) {
        throw new Error('请重新启动采购客户端，以启用运单查询入口。')
      }
      throw cause
    }
    if (!reply?.ok) throw new Error(reply?.message || '未能打开物流查询网站')
  })
}
function show(data:Detail) {
  if (props.tracking && selected.value?.order !== data.order) {
    trackingSite.value=preferredSite(data.shipment?.carrier || '') || preferredSite(data.linked_quote?.transport || '') || '17TRACK'
  }
  if (!data.bills.some(bill=>bill.id===activeBillId.value)) activeBillId.value=data.bills[0]?.id||''
  selected.value=data
  const stamp=data.shipment?.handed_at || data.shipment?.planned_at
  if (stamp) dates.value={...dates.value,[data.order]:new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date(stamp))}
  updates.value=Object.fromEntries(data.bills.map(b=>[b.id,{status:signed(b.status)?'exception':'transit',recipient:'',note:''}]))
}
async function selectVisible() {
  if (props.tracking) {
    const order=rows.value.find(row=>row.order_no===selected.value?.order) || rows.value[0]
    if (order) show(await call<Detail>('tracking.detail',{order:order.order_no}))
    else selected.value=undefined
    return
  }
  if (offset.value>=matches.value.length) offset.value=Math.max(0, Math.floor((matches.value.length-1)/pageSize)*pageSize)
  if (pageRows.value.some(row=>row.order_no===selected.value?.order)) return
  selected.value=undefined
  const first=pageRows.value[0]
  if (first) show(await call<Detail>('shipment.detail',{order:first.order_no}))
}
function search(next:number) {
  void run(async()=>{
    offset.value=next
    searchText.value=query.value.trim().toLowerCase()
    await list()
    await selectVisible()
  })
}
function filterOrders(key:QueueFilter) {
  void run(async()=>{
    activeFilter.value=key
    offset.value=0
    await selectVisible()
  })
}
function changePage(next:number) {
  if (props.tracking) { search(next); return }
  void run(async()=>{offset.value=next; await selectVisible()})
}
function open(order:string) {void run(async()=>{show(await call<Detail>(prefix+'.detail',{order}))})}
function save(action:string, data:object, success:string) {
  void run(async()=>{
    show(await call<Detail>(action,{order:selected.value!.order,...data}))
    message.value=success
    await list()
    if (!props.tracking) await selectVisible()
  })
}
function track(b:Bill){save('tracking.update',{bill:b.id,revision:b.revision,...updates.value[b.id]},'已更新运单进展')}
onMounted(()=>search(0))
</script>

<template>
<section class="shipping" :class="tracking?'tracking-mode':'dispatch'" :aria-busy="busy">
  <ElHeader v-if="!tracking" class="dispatch-title">
    <div class="title-group"><span class="dispatch-symbol logistics-icon icon-truck" aria-hidden="true"></span>
      <div><h1>发货管理</h1><p>销售订单发货安排、出库与物流交付管理</p></div>
    </div>
    <div class="summary-cards" aria-label="发货统计">
      <div v-for="stat in statistics" :key="stat.key" class="summary-card" :class="stat.key" :title="stat.description">
        <span class="stat-icon logistics-icon" :class="'icon-'+stat.icon" aria-hidden="true"></span>
        <div class="stat-copy"><span>{{stat.title}}</span><strong>{{countsReady?stat.count:'—'}}</strong></div>
      </div>
    </div>
  </ElHeader>
  <header v-else class="tracking-title"><h1><span class="logistics-icon icon-truck" aria-hidden="true"></span>运输跟踪管理</h1>
    <form @submit.prevent="search(0)"><ElInput v-model="query" aria-label="搜索运单号、销售订单号或客户" placeholder="运单号 / 销售订单号 / 客户" clearable @clear="search(0)" /><ElButton native-type="submit" :disabled="busy">查询</ElButton></form>
  </header>
  <p v-if="error" role="alert" class="error"><span v-if="!tracking" class="logistics-icon icon-warning" aria-hidden="true"></span>{{error}}</p>
  <p v-if="message" role="status"><span v-if="!tracking" class="logistics-icon icon-complete" aria-hidden="true"></span>{{message}}</p>
  <div class="columns"><aside aria-label="销售订单列表">
    <div v-if="!tracking" class="queue-tools">
      <div class="queue-filters" role="group" aria-label="发货状态筛选">
        <button v-for="item in statistics" :key="item.key" type="button" :aria-pressed="activeFilter===item.key" :disabled="busy" :title="item.description" @click="filterOrders(item.key)">
          {{item.label}}<span v-if="countsReady" class="count">{{item.count}}</span>
        </button>
        <button type="button" :aria-pressed="activeFilter==='all'" :disabled="busy" @click="filterOrders('all')">全部</button>
      </div>
      <form class="queue-search" role="search" @submit.prevent="search(0)">
        <ElInput v-model="query" aria-label="搜索销售订单或客户" placeholder="输入销售订单号 / 客户名称" clearable :clear-icon="ClearField" @clear="search(0)">
          <template #suffix>
            <button type="submit" class="search-submit" :disabled="busy" aria-label="查询" title="查询"><span class="logistics-icon icon-search" aria-hidden="true"></span></button>
          </template>
        </ElInput>
      </form>
    </div>
    <h2 v-if="tracking" class="queue-label">跟踪订单</h2>
    <div class="order-list">
    <button v-for="r in pageRows" :key="r.order_no" type="button" class="order" :class="{active:r.order_no===selected?.order}" :aria-current="r.order_no===selected?.order?'true':undefined" :disabled="busy" @click="open(r.order_no)">
      <template v-if="!tracking">
        <span class="order-glyph logistics-icon icon-document" aria-hidden="true"></span>
        <strong class="order-no">{{r.order_no}}</strong>
        <time v-if="dates[r.order_no]" :title="r.stage==='handed'?'交接日期':'安排日期'">{{dates[r.order_no]}}</time>
        <span class="customer">{{r.customer}}</span>
        <span class="order-meta">
          <span class="state-tag" :class="'tone-'+statusTone(r.status)">{{deliveryStatusLabel(r.status)}}</span>
          <span v-if="r.method" class="method" title="发货方式"><span class="logistics-icon icon-truck" aria-hidden="true"></span>{{methodLabels[r.method]}}</span>
        </span>
      </template>
      <template v-else>
        <strong>{{r.order_no}}</strong><span class="customer">{{r.customer}}</span><small class="queue-status">{{deliveryStatusLabel(r.status)}}</small>
      </template>
    </button>
    <p v-if="!pageRows.length && !busy" class="list-empty"><span v-if="!tracking" class="logistics-icon icon-empty" aria-hidden="true"></span>{{tracking?'暂无需要跟踪的运单':'没有符合条件的销售订单'}}</p>
    </div>
    <nav v-if="hasMore||offset"><button type="button" :disabled="busy||!offset" @click="changePage(offset-30)">上一页</button><button type="button" :disabled="busy||!hasMore" @click="changePage(offset+30)">下一页</button></nav>
    <p v-if="!tracking && store.info" class="account"><span class="logistics-icon icon-user" aria-hidden="true"></span>当前账号 · {{store.info.actor}}</p>
  </aside>
  <main v-if="selected" :key="selected.order">
    <div v-if="!tracking" class="detail-title">
      <div class="detail-heading"><h2>{{selected.order}}</h2><p>{{selected.customer}}</p>
        <span v-if="currentRow" class="state-tag" :class="'tone-'+statusTone(currentRow.status)">{{deliveryStatusLabel(currentRow.status)}}</span>
      </div>
      <button v-if="editable && !handed" type="button" class="edit-link" :disabled="busy" @click="shipmentForm?.focusArrangement()"><span class="logistics-icon icon-dispatch-edit" aria-hidden="true"></span>编辑安排</button>
      <span v-else class="readonly-note"><span class="logistics-icon icon-info" aria-hidden="true"></span>{{handed?'已发货订单仅供查看':'当前账号仅可查看'}}</span>
    </div>
    <header v-else class="tracking-summary">
      <div class="summary-heading"><h2>{{selected.order}}</h2><span>{{selected.customer}}</span></div>
      <dl v-if="selected.shipment" class="trip-meta">
        <div><dt>承运方</dt><dd>{{selected.shipment.carrier || '未登记'}}</dd></div>
        <div><dt>发货地点</dt><dd>{{selected.shipment.location || '未登记'}}</dd></div>
        <div><dt>交接时间（北京时间）</dt><dd>{{stamp(selected.shipment.handed_at)}}</dd></div>
      </dl>
      <details class="shipment-notes"><summary>交接详情</summary>
        <p v-if="selected.shipment">{{methodLabels[selected.shipment.method]}} · 经办 {{selected.shipment.handed_by || '未登记'}}<span v-if="selected.shipment.contact"> · 交接人 {{selected.shipment.contact}}</span></p>
        <p v-if="selected.linked_quote">采用报价 {{selected.linked_quote.number}} · V{{selected.linked_quote.version}} · 有效至 {{selected.linked_quote.until}}</p>
      </details>
    </header>
    <ShipmentForm v-if="!tracking" ref="shipmentForm" :key="selected.order" :detail="selected" :editable="editable" :busy="busy" @save="save" @error="error=$event" />
    <template v-if="tracking">
      <div v-if="selected.bills.length>1" class="bill-switcher" role="group" aria-label="选择运单">
        <button v-for="bill in selected.bills" :key="bill.id" type="button" :aria-pressed="activeBillId===bill.id" @click="activeBillId=bill.id">{{bill.number}}</button>
      </div>
      <article v-if="activeBill" :key="activeBill.id" class="route-card">
        <header class="bill-heading">
          <div><span class="field-label">运单号</span><h3>{{activeBill.number}}</h3></div>
          <div class="lookup-controls">
            <label class="site-picker">查件网站
              <select v-model="trackingSite"><option v-for="site in trackingSites" :key="site">{{site}}</option></select>
            </label>
            <button type="button" class="tracking-lookup" :disabled="busy" @click="lookup(activeBill)">在 {{trackingSite}} 查询实时轨迹 ↗</button>
          </div>
        </header>
        <div class="timeline-heading"><h4>已登记轨迹</h4><small>北京时间 · 最近在前</small></div>
        <ol v-if="activeBill.history.length" class="timeline">
          <li v-for="(e,i) in activeBill.history" :key="e.id" :class="{latest:i===0,exception:e.status==='exception'}">
            <time>{{stamp(e.created_at)}}</time>
            <div><strong>{{states[e.status]}}</strong><p v-if="e.note">{{e.note}}</p>
              <small><span v-if="e.recipient">签收人 {{e.recipient}} · </span>经办 {{e.actor}}</small>
            </div>
          </li>
        </ol>
        <p v-else>暂无已登记节点</p>
        <details v-if="editable" class="manual-update"><summary>手动补充进展</summary>
        <form @submit.prevent="track(activeBill)"><fieldset :disabled="busy" class="grid">
          <label>更新状态<select v-model="updates[activeBill.id].status"><option v-for="(s,k) in states" :value="k" :key="k" :disabled="signed(activeBill.status)&&k!=='exception'">{{s}}</option></select></label>
          <label v-if="signed(updates[activeBill.id].status)">签收人<input required v-model.trim="updates[activeBill.id].recipient"></label>
          <label>进展或异常说明<input v-model.trim="updates[activeBill.id].note" :required="!signed(updates[activeBill.id].status)"></label>
          <button class="primary">登记进展</button>
        </fieldset></form></details>
      </article>
      <p v-else class="list-empty">这张订单尚未登记运单号。</p>
    </template>
  </main><main v-else-if="pageRows.length || !tracking" class="no-order"><p><span v-if="!tracking" class="logistics-icon icon-empty" aria-hidden="true"></span>{{busy?'正在读取销售订单…':pageRows.length?'选择销售订单查看明细':'暂无可显示的发货订单'}}</p></main></div>
</section>
</template>
<style scoped>
/* Variables belong to this route, including its Element Plus controls. */
.shipping.dispatch {
  --brand:#00865e; --brand-soft:#e8f5ef; --ink:#172435; --muted:#64748b;
  --line:#e2e8f0; --section-bg:#f8fafb; --table-head:#eaf4f0;
  --el-color-primary:var(--brand); --el-color-primary-light-3:#269674;
  --el-color-primary-light-5:#73bda4; --el-color-primary-light-7:#acdac9;
  --el-color-primary-light-8:#cbe8dc; --el-color-primary-light-9:var(--brand-soft); --el-color-primary-dark-2:#006e4d;
  --el-text-color-primary:var(--ink); --el-text-color-regular:#334155; --el-text-color-placeholder:#758398;
  --el-border-color:#cfd8e3; --el-border-radius-base:6px; --el-component-size:35px; --el-font-size-base:13px;
  display:flex; flex-direction:column; height:100%; min-height:0; min-width:0; gap:12px;
  padding:16px; overflow:hidden; background:#f4f6f9; color:var(--ink);
  font:13px/1.45 'Microsoft YaHei UI','Microsoft YaHei',sans-serif;
}
.dispatch button { font-family:inherit; cursor:pointer; }
.dispatch button:disabled { cursor:default; }
.dispatch .dispatch-title,.dispatch .columns {
  display:grid; grid-template-columns:minmax(260px,26%) minmax(0,1fr); gap:12px; min-width:0;
}
.dispatch .dispatch-title { height:auto; flex:none; margin:0; padding:0; align-items:center; }
.title-group { display:flex; align-items:center; gap:12px; min-width:0; }
.dispatch-symbol { width:44px; height:44px; font-size:24px; border-radius:10px; color:var(--brand); background:#def3e9; }
.title-group h1 { margin:0; font-size:24px; line-height:1.25; font-weight:700; }
.title-group p { margin:3px 0 0; font-size:12px; color:var(--muted); }
.summary-cards { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; }
.summary-card,.dispatch aside,.dispatch main {
  min-width:0; border:1px solid var(--line); border-radius:12px; background:white; box-shadow:0 2px 5px rgb(23 36 53 / 4%);
}
.summary-card { --tone:var(--brand); --tint:#dbf3e8; height:76px; display:flex; align-items:center; gap:14px; padding:0 16px; }
.summary-card.planned { --tone:#1688dd; --tint:#e2f2ff; }
.summary-card.handed { --tone:#7941cc; --tint:#f0e7ff; }
.summary-card.short { --tone:#d57612; --tint:#fff0da; }
.stat-icon { width:44px; height:44px; border-radius:50%; font-size:22px; background:var(--tint); color:var(--tone); }
.icon-dispatch-check::before { content:'\eb7b'; }
.icon-dispatch-edit::before { content:'\ec86'; }
.stat-copy { display:grid; gap:2px; min-width:0; font-size:13px; }
.stat-copy strong,.stat-copy .unavailable-value { font-family:'Segoe UI','Microsoft YaHei',sans-serif; font-size:26px; font-weight:700; line-height:1.1; font-variant-numeric:tabular-nums; }
.unavailable-value { color:var(--tone); }
.dispatch > p[role] { flex:none; display:flex; align-items:center; gap:6px; margin:0; padding:6px 12px;
  border-radius:6px; color:#14664c; background:var(--brand-soft); }
.dispatch > p.error[role] { color:#9a3a22; background:#fff0ea; }
.dispatch .columns { flex:1; min-height:0; grid-template-rows:minmax(0,1fr); }
.dispatch aside,.dispatch main { display:flex; flex-direction:column; min-height:0; overflow:hidden; margin:0; }
.queue-tools { flex:none; display:grid; gap:10px; padding:12px 12px 8px; }
.queue-filters { display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:2px; }
.queue-filters button { min-width:0; min-height:34px; padding:3px 0; border:0; border-radius:6px;
  color:var(--ink); background:white; font-size:13px; white-space:nowrap; }
.queue-filters button:hover:not(:disabled),.search-submit:hover:not(:disabled) { background:var(--brand-soft); color:var(--brand); }
.queue-filters button[aria-pressed=true],.queue-filters button[aria-pressed=true]:hover { background:var(--brand); color:white; font-weight:600; }
.count { font-size:12px; font-variant-numeric:tabular-nums; }
.count::before { content:' ('; } .count::after { content:')'; }
.queue-search :deep(.el-input__wrapper) { padding-right:4px; }
.search-submit { display:grid; place-items:center; width:28px; height:28px; padding:0; border:0; border-radius:4px; color:var(--muted); background:transparent; }
.search-submit .logistics-icon { font-size:15px; }
.dispatch .order-list { flex:1; overflow:auto; min-height:0; min-width:0; padding:4px 12px 12px; overscroll-behavior:contain; }
.order-list::-webkit-scrollbar,.dispatch :deep(.form-scroll::-webkit-scrollbar) { width:5px; height:5px; }
.order-list::-webkit-scrollbar-thumb,.dispatch :deep(.form-scroll::-webkit-scrollbar-thumb) { background:#c9d1d8; border-radius:5px; }
.order-list::-webkit-scrollbar-track,.dispatch :deep(.form-scroll::-webkit-scrollbar-track) { background:transparent; }
.dispatch .order { display:grid; grid-template-columns:28px minmax(0,1fr) auto; gap:2px 8px; align-content:center; align-items:center;
  width:100%; min-height:80px; margin:0 0 8px; padding:8px 12px; border:1px solid var(--line); border-radius:9px;
  text-align:left; color:var(--ink); background:white; line-height:1.35; }
.dispatch .order:last-child { margin-bottom:0; }
.dispatch .order:hover:not(:disabled) { border-color:#9dcbb9; }
.dispatch .order.active { border-color:var(--brand); background:var(--brand-soft); }
.dispatch button:focus-visible { outline:2px solid var(--brand); outline-offset:-2px; }
.order-glyph { grid-column:1; grid-row:1/4; width:28px; height:28px; border-radius:6px; font-size:16px; color:var(--muted); background:#f6f8fa; }
.order.active .order-glyph { background:#dcf2e7; color:var(--brand); }
.order-no { grid-column:2; grid-row:1; font-size:14px; overflow-wrap:anywhere; }
.dispatch .order time { grid-column:3; grid-row:1; font-size:12px; color:var(--muted); font-variant-numeric:tabular-nums; }
.dispatch .customer,.order-meta { grid-column:2/-1; min-width:0; overflow-wrap:anywhere; }
.dispatch .customer { grid-row:2; font-size:13px; color:#334155; }
.order-meta { grid-row:3; display:flex; flex-wrap:wrap; align-items:center; gap:3px 8px; margin-top:2px; }
.method,.account,.readonly-note,.edit-link { display:inline-flex; align-items:center; gap:5px; color:var(--muted); font-size:12px; }
.method .logistics-icon { font-size:14px; }
.account,.dispatch nav { flex:none; margin:0; padding:6px 12px; border-top:1px solid var(--line); }
.dispatch nav { display:flex; justify-content:center; gap:8px; }
.dispatch nav button,.edit-link { border:1px solid var(--el-border-color); border-radius:6px; padding:4px 10px; background:white; }
.dispatch nav button:disabled { opacity:.5; }
.state-tag { display:inline-flex; align-items:center; flex:none; padding:0 8px; border-radius:5px;
  font-size:12px; line-height:19px; white-space:nowrap; color:#526173; background:#edf1f5; }
.tone-amber { color:#995013; background:#ffedcf; }
.tone-blue { color:#285da4; background:#e7efff; }
.tone-violet { color:#6545a3; background:#efe9fb; }
.tone-green { color:#13704c; background:#ddf4e7; }
.tone-red { color:#a33726; background:#fdebe7; }
.detail-title { flex:none; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px 12px; padding:14px 16px; }
.detail-heading { display:flex; flex-wrap:wrap; align-items:center; gap:4px 12px; min-width:0; overflow-wrap:anywhere; }
.detail-heading h2 { margin:0; font-size:20px; font-weight:700; line-height:1.3; }
.detail-heading p { margin:0; font-size:13px; color:var(--muted); }
.edit-link { min-height:32px; color:var(--ink); }
.edit-link:hover { border-color:var(--brand); color:var(--brand); }
.edit-link .logistics-icon,.readonly-note .logistics-icon { font-size:15px; }
.list-empty,.dispatch .no-order p { display:grid; justify-items:center; gap:8px; margin:24px 0; color:var(--muted); }
.dispatch .no-order { display:grid; place-items:center; }
.list-empty .logistics-icon,.no-order .logistics-icon { font-size:24px; }

@media (max-width:1100px) {
  .dispatch .dispatch-title { grid-template-columns:minmax(284px,26%) minmax(0,1fr); }
  .summary-card { gap:8px; padding:0 12px; }
  .queue-filters button { font-size:12px; }
}
@media (max-width:940px) {
  .dispatch .dispatch-title { grid-template-columns:1fr; }
}
@media (max-width:660px) {
  .shipping.dispatch { padding:10px; gap:8px; }
  .dispatch .dispatch-title { gap:8px; }
  .summary-cards { gap:6px; }
  .summary-card { height:auto; min-height:60px; padding:5px 6px; gap:4px; flex-wrap:wrap; }
  .stat-icon { width:26px; height:26px; font-size:20px; }
  .stat-copy { font-size:12px; }
  .stat-copy strong,.stat-copy .unavailable-value { font-size:22px; }
  .dispatch .columns { grid-template-columns:minmax(0,1fr); grid-template-rows:minmax(0,32%) minmax(0,1fr); gap:8px; }
  .queue-tools { grid-template-columns:1fr 1fr; gap:6px; padding:6px; }
  .queue-filters { gap:0; }
  .queue-filters .count { display:none; }
  .dispatch .order-list { padding:2px 6px 6px; }
  .account { display:none; }
  .detail-title { padding:8px 12px; }
}


</style>

<style scoped src="./tracking.css"></style>
