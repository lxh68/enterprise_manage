<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { ElButton, ElCheckbox, ElDatePicker, ElDialog, ElForm, ElFormItem, ElInput, ElOption, ElSelect, ElTable, ElTableColumn, type UploadUserFile } from 'element-plus'
import 'element-plus/es/components/date-picker/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/form/style/css'
import 'element-plus/es/components/form-item/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/checkbox/style/css'
import ShipmentUpload from './ShipmentUpload.vue'
import { SelectArrow, ClearField, CalendarIcon } from './shipmentControlIcons'
import { methods, methodLabels, legacyLabels, states, type Detail, type Plan } from './shipmentTypes'
import { call } from './api'

const props = defineProps<{detail:Detail; editable:boolean; busy:boolean}>()
const emit = defineEmits<{save:[action:string,data:object,message:string];error:[message:string]}>()
function initial(): Omit<Plan,'method'> & {method:Plan['method']|undefined} {
  const p=props.detail.shipment
  const confirmed=p?null:props.detail.cargo_confirmation
  const applied=props.detail.freight_inquiry ? props.detail.quotes[0] : undefined
  return {method:p?.method==='pending'?undefined:p?.method??'company_arranged',origin:confirmed?.origin??p?.origin??'warehouse',location:confirmed?.location??p?.location??'杭州仓',
    carrier:applied?.provider??p?.carrier??'',version_id:applied?.id??p?.version_id??null,cargo_note:p?.cargo_note??'',expected_at:p?.expected_at??''}
}
// Select and date panels are teleported outside the page theme.
const panelStyle = { '--el-color-primary':'#00865e', '--el-color-primary-light-9':'#e8f5ef' }
const methodSelect = ref<InstanceType<typeof ElSelect>>()
function focusArrangement() { methodSelect.value?.focus() }
defineExpose({ focusArrangement })
const form=ref(initial())
const comparing=ref(false)
const cargo=ref({destination:props.detail.destination, boxes:0, weight:'0', volume:'0', notes:''})
const selectedQuote=computed(()=>props.detail.quotes.find(q=>q.id===form.value.version_id))
function selectQuote(){form.value.carrier=selectedQuote.value?.provider||''}
function requestQuote(){
  if(!cargo.value.destination.trim()){emit('error','请填写本次运输的目的地');return}
  emit('save','shipment.requote',{plan:planData(),cargo:cargo.value},'已提交，请在物流比价管理处理')
}
const photos=ref<UploadUserFile[]>([]), documents=ref<UploadUserFile[]>([])
const waybill=ref(''), contact=ref(''), confirmed=ref(false), reading=ref(false), preview=ref('')
let mounted=true
onUnmounted(()=>{mounted=false})
const handed=computed(()=>props.detail.shipment?.stage==='handed')
const pickup=computed(()=>form.value.method==='customer_pickup')
const fromSupplier=computed(()=>form.value.origin==='supplier')
const locked=computed(()=>props.busy||reading.value||handed.value||!props.editable)
const carrierLabel=computed(()=>pickup.value?'提货单位':'承运方')
const confirmation=computed(()=>props.detail.cargo_confirmation)
const ready=computed(()=>confirmation.value?.origin===form.value.origin &&
  confirmation.value.location===form.value.location.trim())
const noticeLabels:Record<string,string> = {
  pending:'等待通知业务员', sending:'正在通知业务员', sent:'已通知业务员', failed:'业务员通知发送失败',
}
function confirmCargo(){
  const items=props.detail.lines.map(({id,model,quantity})=>({id,model,quantity}))
  emit('save','shipment.confirm_cargo',{origin:form.value.origin,location:form.value.location.trim(),revision:props.detail.shipment?.revision??0,items},'已确认整单齐货')
}
watch(()=>[form.value.origin,form.value.location],()=>{confirmed.value=false})
function prefillWaybill(){
  const known=props.detail.direct_numbers
  waybill.value=fromSupplier.value && !pickup.value && known.length===1 ? known[0]! : ''
}
function changeOrigin(){
  form.value.location=fromSupplier.value?'':'杭州仓'
  confirmed.value=false
  prefillWaybill()
}
function changeMethod(){
  comparing.value=false
  form.value.carrier=''; form.value.version_id=null
  if(pickup.value) form.value.expected_at=''
  prefillWaybill()
}
prefillWaybill()
watch(()=>props.detail,(next,previous)=>{
  confirmed.value=false
  if(next.cargo_confirmation && next.cargo_confirmation.id!==previous.cargo_confirmation?.id) return
  if(next.shipment?.revision===previous.shipment?.revision &&
     next.cargo_confirmation?.status!==previous.cargo_confirmation?.status) return
  form.value=initial()
  comparing.value=false
  if(handed.value){photos.value=[];documents.value=[]}
})
async function encode(files:UploadUserFile[]){
  return Promise.all(files.map(async ({raw})=>{
    if(!raw||raw.size>5*1024*1024) throw new Error('单个文件不能超过 5 MB')
    const content=await new Promise<string>((resolve,reject)=>{
      const reader=new FileReader()
      reader.onload=()=>resolve(String(reader.result).split(',')[1]!)
      reader.onerror=()=>reject(new Error('文件读取失败'))
      reader.readAsDataURL(raw)
    })
    return {name:raw.name,content}
  }))
}
function planData(){
  return {...form.value,revision:props.detail.shipment?.revision??0,expected_at:form.value.expected_at||''}
}
async function submit(send:boolean){
  if(locked.value)return
  try{
    if(!form.value.method)throw new Error('请选择发货方式')
    if(!form.value.location.trim())throw new Error('请填写实际备货地点')
    if(!send){emit('save','shipment.plan',planData(),'发货安排已保存');return}
    if(!pickup.value&&!selectedQuote.value)throw new Error('请沿用有效报价或先完成二次比价')
    if(!pickup.value&&!form.value.carrier.trim())throw new Error('请填写实际承运方')
    if(!ready.value)throw new Error('请先确认该备货地点整单齐货')
    if(pickup.value&&!contact.value.trim())throw new Error('请填写提货人或提货单位')
    if(!pickup.value&&!waybill.value)throw new Error('请填写运单号')
    if(!pickup.value&&/[\s,，;；、]/.test(waybill.value))throw new Error('请只填写一个运单号')
    if(!photos.value.length)throw new Error(pickup.value?'请上传提货时的货物照片':'请上传发货时的货物照片')
    if([...photos.value,...documents.value].reduce((n,f)=>n+(f.raw?.size??0),0)>15*1024*1024)throw new Error('附件合计不能超过 15 MB')
    reading.value=true
    const [pictures,docs]=await Promise.all([encode(photos.value),encode(documents.value)])
    if(mounted)emit('save','shipment.dispatch',{plan:planData(),handover:{numbers:pickup.value?[]:[waybill.value],contact:contact.value,
      photos:pictures,documents:docs}},pickup.value?'已登记客户提货':'已发货，运单已进入运输跟踪')
  }catch(e){if(mounted)emit('error',e instanceof Error?e.message:String(e))}
  finally{reading.value=false}
}
async function openFile(f:Detail['files'][number]){
  try{
    const payload={order:props.detail.order,id:f.id}
    if(f.mime.startsWith('image/')){
      const data=await call<{mime:string;content:string}>('shipment.file',payload)
      if(mounted)preview.value='data:'+data.mime+';base64,'+data.content
    }else{
      const result=await window.tkwry?.invoke('logistics_save_document',{payload}) as {ok:boolean;message?:string}|undefined
      if(!result?.ok)throw new Error(result?.message||'保存失败')
    }
  }catch(e){if(mounted)emit('error',e instanceof Error?e.message:String(e))}
}
</script>
<template>
  <div class="dispatch-form">
    <div class="form-scroll">
      <ElForm label-position="top" :disabled="busy || reading || !editable" class="section-stack" @submit.prevent>
        <section class="form-section">
          <header class="section-head"><h3><span class="section-icon logistics-icon icon-truck" aria-hidden="true"></span>{{handed?'发货记录':'发货安排'}}</h3></header>
          <p v-if="detail.shipment?.method==='pending'" class="hint">发货方式待确认 · 原登记为{{legacyLabels[detail.shipment.legacy_method || ''] || '历史方式'}}</p>
          <dl v-if="handed" class="record-fields">
            <div><dt>发货方式</dt><dd>{{methodLabels[detail.shipment!.method]}}</dd></div>
            <div><dt>{{pickup?'提货地点':'发货地点'}}</dt><dd>{{form.location}}</dd></div>
            <div v-if="form.carrier"><dt>{{carrierLabel}}</dt><dd>{{form.carrier}}</dd></div>
            <div v-if="!pickup"><dt>预计到货时间（北京时间）</dt><dd>{{form.expected_at||'未登记'}}</dd></div>
            <div v-if="detail.shipment?.handed_at"><dt>交接时间（北京时间）</dt><dd>{{new Date(detail.shipment.handed_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})}}</dd></div>
            <div v-if="detail.shipment?.handed_by"><dt>经办人</dt><dd>{{detail.shipment.handed_by}}</dd></div>
            <div v-if="detail.shipment?.contact"><dt>{{pickup?'提货人或提货单位':'交接人'}}</dt><dd>{{detail.shipment.contact}}</dd></div>
          </dl>
          <div v-else class="fields">
            <ElFormItem label="发货方式" required><ElSelect :suffix-icon="SelectArrow" :clear-icon="ClearField" :popper-style="panelStyle" ref="methodSelect" placeholder="选择发货方式" v-model="form.method" @change="changeMethod"><ElOption v-for="(label,key) in methods" :key="key" :value="key" :label="label"/></ElSelect></ElFormItem>
            <ElFormItem label="备货地点类型"><ElSelect :suffix-icon="SelectArrow" :clear-icon="ClearField" :popper-style="panelStyle" v-model="form.origin" @change="changeOrigin"><ElOption value="warehouse" label="杭州仓库"/><ElOption value="supplier" label="其他备货点"/></ElSelect></ElFormItem>
            <ElFormItem label="实际备货地点" required><ElInput v-model.trim="form.location" maxlength="160" placeholder="填写实际备货地点名称或地址"/></ElFormItem>
            <ElFormItem v-if="!pickup" :label="carrierLabel"><ElInput v-model.trim="form.carrier" :readonly="!!selectedQuote?.provider" placeholder="选定报价后带入或填写"/></ElFormItem>
            <ElFormItem v-if="!pickup" label="预计到货时间（北京时间）"><ElDatePicker :prefix-icon="CalendarIcon" :clear-icon="ClearField" :popper-style="panelStyle" v-model="form.expected_at" type="datetime" format="YYYY-MM-DD HH:mm" value-format="YYYY-MM-DD HH:mm" placeholder="选择日期和时间"/></ElFormItem>
            <ElFormItem v-if="!pickup && !handed" label="采用的运费报价"><ElSelect :suffix-icon="SelectArrow" :clear-icon="ClearField" :popper-style="panelStyle" v-model="form.version_id" @change="selectQuote" clearable :value-on-clear="null" placeholder="选择本周有效报价">
              <ElOption v-if="form.version_id && !detail.quotes.some(q=>q.id===form.version_id)" :value="form.version_id" label="原报价已失效，请重新询价" disabled/>
              <ElOption v-for="q in detail.quotes" :key="q.id" :value="q.id" :label="q.label+' · '+q.destination+(q.cost?' · '+q.cost+' '+q.currency:'')+' · 有效至 '+q.until"/>
            </ElSelect></ElFormItem>
          </div>
          <div v-if="pickup" class="freight-line">我方运费　0 元</div>
          <div v-else-if="handed && detail.freight_cost!=null" class="freight-line">我方运费　{{detail.freight_cost}} {{detail.currency}}</div>
          <div v-else-if="!handed && form.method==='company_arranged'" class="freight-line">
            <span v-if="selectedQuote?.cost">我方运费　{{selectedQuote.cost}} {{selectedQuote.currency}}</span>
            <span v-if="detail.freight_inquiry">发货询价 {{detail.freight_inquiry.number}} · {{detail.quotes.length?'已确定报价':'请在物流比价管理处理'}}</span>
            <ElButton v-if="!detail.freight_inquiry || !['submitted','in_progress'].includes(detail.freight_inquiry.status)" :disabled="locked" @click="comparing=!comparing">{{comparing?'收起':'发起二次比价'}}</ElButton>
            <ElButton v-if="detail.freight_inquiry" :disabled="locked" @click="emit('save','shipment.detail',{},'已刷新比价结果')">刷新比价结果</ElButton>
          </div>
          <div v-if="comparing && !pickup && !handed" class="fields">
            <ElFormItem label="目的国家或地区" required><ElInput v-model.trim="cargo.destination"/></ElFormItem>
            <ElFormItem label="实际箱数"><ElInput v-model.number="cargo.boxes" type="number" min="0"/></ElFormItem>
            <ElFormItem label="实际重量（kg）"><ElInput v-model="cargo.weight" type="number" min="0"/></ElFormItem>
            <ElFormItem label="实际体积（m³）"><ElInput v-model="cargo.volume" type="number" min="0"/></ElFormItem>
            <ElFormItem label="运输要求"><ElInput v-model.trim="cargo.notes"/></ElFormItem>
            <ElButton :disabled="locked" @click="requestQuote">提交到物流比价管理</ElButton>
          </div>
        </section>
        <section class="form-section cargo-section">
          <header class="section-head">
            <h3><span class="section-icon logistics-icon icon-box" aria-hidden="true"></span>发货货物<small>共 {{detail.lines.length}} 个型号</small></h3>
            <span v-if="!handed" class="ready-state" :class="{ok:ready}" role="status">
              <span class="logistics-icon" :class="ready?'icon-complete':'icon-warning'" aria-hidden="true"></span>{{ready?'整单货物已齐':'待确认整单齐货'}}
            </span>
          </header>
          <ElTable :data="detail.lines" size="small" class="cargo-table" empty-text="该订单暂无货物明细">
            <ElTableColumn prop="model" label="型号" min-width="160" show-overflow-tooltip/>
            <ElTableColumn prop="quantity" label="订单数量" align="center" min-width="100"/>
          </ElTable>
          <div v-if="ready || (handed && confirmation)" class="cargo-confirmation">
            <span>{{confirmation!.location}} · {{confirmation!.confirmed_by}} · {{new Date(confirmation!.confirmed_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})}}</span>
            <span v-if="noticeLabels[confirmation!.status]" :title="confirmation!.error">{{noticeLabels[confirmation!.status]}}</span>
            <ElButton v-if="editable && ['pending','sending','failed'].includes(confirmation!.status)" type="primary" plain :disabled="busy" @click="emit('save','shipment.notify_cargo',{},'已重试通知，请查看发送状态')">重试通知</ElButton>
          </div>
          <div v-else-if="!handed && editable" class="cargo-confirmation">
            <ElCheckbox v-model="confirmed">已核对全部型号和数量，整单货物已齐</ElCheckbox>
            <ElButton type="primary" plain :disabled="locked || !confirmed || !form.location.trim() || !detail.lines.length" @click="confirmCargo">确认整单齐货</ElButton>
          </div>
        </section>
        <section v-if="!handed || form.cargo_note" class="form-section supplemental">
          <header class="section-head"><h3><span class="section-icon logistics-icon icon-document" aria-hidden="true"></span>货物补充信息</h3></header>
          <div v-if="handed" class="cargo-note-view"><span>货物信息</span><p>{{form.cargo_note}}</p></div>
          <ElFormItem v-else label="货物信息" class="cargo-note"><ElInput v-model="form.cargo_note" type="textarea" :autosize="{minRows:2,maxRows:4}" maxlength="1000" show-word-limit placeholder="可填写实发件数、包装、重量或唛头等信息"/></ElFormItem>
          <template v-if="!handed">
            <div class="handover-fields">
              <ElFormItem class="attachment-slot" :label="pickup?'提货时的货物照片':'发货时的货物照片'" required><ShipmentUpload v-model="photos" photos :disabled="locked" @preview="preview=$event" @error="emit('error',$event)"/></ElFormItem>
              <ElFormItem class="attachment-slot" :label="pickup?'提货或交接凭证':'物流单据'"><ShipmentUpload v-model="documents" :disabled="locked" @preview="preview=$event" @error="emit('error',$event)"/></ElFormItem>
              <ElFormItem v-if="!pickup" label="运单号" required><ElInput v-model.trim="waybill" maxlength="160" placeholder="填写本单运单号"/></ElFormItem>
              <ElFormItem :label="pickup?'提货人或提货单位':'交接人'" :required="pickup"><ElInput v-model.trim="contact" maxlength="160" :placeholder="pickup?'请输入提货人或提货单位':'请输入交接人'"/></ElFormItem>
            </div>
            <p class="hint"><span class="logistics-icon icon-info" aria-hidden="true"></span>照片和单据随确认发货保存。单个文件最大 5 MB，合计最大 15 MB。</p>
          </template>
        </section>
      </ElForm>
      <section v-if="handed" class="form-section saved-files" :class="{'without-files': !detail.files.length}">
        <header class="section-head"><h3><span class="section-icon logistics-icon icon-attachment" aria-hidden="true"></span>货物照片与{{pickup?'提货凭证':'物流单据'}}</h3></header>
        <p v-if="!detail.files.length" class="empty-files">该记录未附文件</p>
        <div v-else class="file-chips">
          <ElButton v-for="f in detail.files" :key="f.id" class="file-chip" @click="openFile(f)">
            <span class="logistics-icon" :class="f.kind==='photo'?'icon-image':'icon-document'" aria-hidden="true"></span>{{f.kind==='photo'?'货物照片':'单据'}} · {{f.filename}}
          </ElButton>
        </div>
      </section>
      <section v-if="handed && detail.linked_quote" class="form-section">
        <header class="section-head"><h3><span class="section-icon logistics-icon icon-inquiry" aria-hidden="true"></span>交接时采用报价</h3></header>
        <p class="quote-record">{{detail.linked_quote.number}} · V{{detail.linked_quote.version}} · 当时有效至 {{detail.linked_quote.until}}</p>
      </section>
      <section v-if="detail.bills.length" class="form-section">
        <header class="section-head"><h3><span class="section-icon logistics-icon icon-history" aria-hidden="true"></span>运单与签收记录</h3></header>
        <article v-for="bill in detail.bills" :key="bill.id" class="bill-record">
          <h4>{{bill.number}} <span>{{states[bill.status]}}</span></h4>
          <ul v-if="bill.history.length">
            <li v-for="event in bill.history" :key="event.id">
              <time :datetime="event.created_at">{{new Date(event.created_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})}}</time>
              <strong>{{states[event.status]}}</strong>
              <span v-if="event.recipient">{{event.recipient}}</span><span v-if="event.note">{{event.note}}</span><span>{{event.actor}}</span>
            </li>
          </ul>
        </article>
      </section>
    </div>
    <footer v-if="editable && !handed" class="form-actions">
      <ElButton type="primary" plain :disabled="locked" @click="submit(false)">保存发货安排</ElButton>
      <ElButton type="primary" :disabled="locked || !ready || (!pickup && !selectedQuote)" :loading="reading" @click="submit(true)"><span v-if="!reading" class="logistics-icon icon-truck" aria-hidden="true"></span>{{pickup?'确认提货交接':'确认发货'}}</ElButton>
    </footer>
  </div>
  <ElDialog :model-value="!!preview" title="附件预览" width="75%" @close="preview=''"><img v-if="preview" :src="preview" alt="发货附件"/></ElDialog>
</template>
<style scoped>
.freight-line {display:flex; flex-wrap:wrap; align-items:center; gap:12px; margin-top:10px;}
.dispatch-form { display:flex; flex-direction:column; flex:1; min-height:0; min-width:0; container-type:inline-size; }
.form-scroll { flex:1; min-width:0; min-height:0; overflow:auto; overscroll-behavior:contain; padding:0 16px 12px; }
.form-scroll,.section-stack { display:grid; align-content:start; gap:12px; }
.form-section { min-width:0; margin:0; padding:12px 16px; border:1px solid var(--line); border-radius:10px; background:var(--section-bg); }
.section-head { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:4px 10px; margin:0 0 8px; }
.section-head h3 { display:flex; align-items:center; gap:6px; margin:0; font-size:16px; font-weight:600; line-height:24px; }
.section-head small,.ready-state,.hint,.empty-files { font-size:12px; font-weight:400; color:var(--muted); }
.section-icon { width:23px; height:23px; font-size:17px; color:var(--brand); background:var(--brand-soft); border-radius:6px; }
.ready-state,.hint { display:flex; align-items:center; gap:5px; }
.ready-state { color:#9b5621; }
.ready-state.ok { color:var(--brand); }
.ready-state .logistics-icon,.hint .logistics-icon { font-size:14px; }
.fields,.handover-fields,.record-fields { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px 16px; align-items:start; }
.section-stack :deep(.el-form-item) { min-width:0; margin:0; }
.section-stack :deep(.el-form-item__label) { margin:0 0 4px; color:#344358; font-size:13px; line-height:18px; }
.section-stack :deep(.el-select),.section-stack :deep(.el-date-editor.el-input) { width:100%; min-width:0; }
.section-stack :deep(.el-select__wrapper) { min-height:35px; border-radius:6px; font-size:13px; }
.section-stack :deep(.el-input__wrapper),.section-stack :deep(.el-textarea__inner) { border-radius:6px; }
.section-stack :deep(.el-textarea__inner) { padding:7px 10px; line-height:21px; resize:vertical; }
.section-stack :deep(.cargo-note) { margin-bottom:10px; }
.cargo-note :deep(.el-input__count) { line-height:14px; color:var(--muted); }
.cargo-section { padding:10px 0 0; overflow:hidden; background:white; }
.cargo-section .section-head { padding:0 16px; }
.cargo-table { width:100%; --el-table-header-bg-color:var(--table-head); --el-table-header-text-color:#35485a;
  --el-table-text-color:var(--ink); --el-table-border-color:var(--line); --el-table-row-hover-bg-color:#f6faf8; }
.cargo-table :deep(.el-table__inner-wrapper::before) { display:none; }
.cargo-table :deep(.el-table__cell) { height:36px; padding:0; }
.cargo-table :deep(.cell) { padding:0 16px; font-size:13px; line-height:18px; font-variant-numeric:tabular-nums; }
.cargo-table :deep(th .cell) { font-weight:600; }
.cargo-confirmation { display:flex; align-items:center; flex-wrap:wrap; gap:4px 12px; padding:8px 16px; border-top:1px solid var(--line); color:var(--muted); font-size:13px; }
.cargo-confirmation :deep(.el-checkbox) { max-width:100%; white-space:normal; }
.attachment-slot :deep(.el-form-item__content) { align-items:flex-start; }
.attachment-slot :deep(.el-form-item__content > div) { min-width:0; width:100%; }
.section-stack :deep(.el-upload-list) { max-width:100%; margin:4px 0 0; }
.section-stack :deep(.el-upload-list:empty) { display:none; }
.hint { margin:10px 0 0; }
.form-actions { flex:none; display:flex; align-items:center; justify-content:flex-end; gap:10px; padding:10px 16px;
  border-top:1px solid var(--line); background:white; }
.form-actions .el-button { min-width:112px; height:35px; margin:0; border-radius:6px; font-weight:600; }
.form-actions .el-button.is-plain { --el-button-bg-color:white; --el-button-border-color:#75c5a9; }
.form-actions .logistics-icon { margin-right:6px; font-size:16px; }
.record-fields { margin:0; gap:10px 16px; }
.record-fields dt,.cargo-note-view > span { font-size:12px; color:var(--muted); }
.record-fields dd { margin:2px 0 0; color:var(--ink); font-size:14px; line-height:19px; font-weight:500; overflow-wrap:anywhere; }
.cargo-note-view p,.quote-record { margin:2px 0 0; overflow-wrap:anywhere; white-space:pre-wrap; }
.without-files { display:flex; align-items:center; flex-wrap:wrap; gap:4px 12px; }
.without-files .section-head,.empty-files { margin:0; }
.file-chips { display:flex; flex-wrap:wrap; gap:6px; }
.file-chip.el-button { max-width:100%; margin:0; color:var(--ink); }
.file-chip :deep(> span) { min-width:0; display:block; overflow:hidden; text-overflow:ellipsis; }
.file-chip .logistics-icon { margin-right:5px; color:var(--brand); vertical-align:middle; }
.bill-record + .bill-record { margin-top:8px; padding-top:8px; border-top:1px solid var(--line); }
.bill-record h4 { display:flex; align-items:center; flex-wrap:wrap; gap:8px; margin:0; font-size:13px; overflow-wrap:anywhere; }
.bill-record h4 span { padding:1px 6px; border-radius:4px; background:#eaf0f5; color:#475569; font-size:12px; font-weight:500; }
.bill-record ul { margin:6px 0 0 4px; padding:0; list-style:none; }
.bill-record li { position:relative; display:flex; flex-wrap:wrap; align-items:baseline; gap:2px 8px; padding:2px 0 4px 14px;
  border-left:1px solid #d2e5dd; font-size:12px; color:var(--muted); overflow-wrap:anywhere; }
.bill-record li::before { content:''; position:absolute; left:-3px; top:8px; width:5px; height:5px; border-radius:50%; background:#79b9a1; }
.bill-record li strong { color:var(--ink); font-weight:500; }
img { max-width:100%; max-height:70vh; object-fit:contain; }
@container (max-width:750px) {
  .fields,.record-fields,.handover-fields { grid-template-columns:repeat(2,minmax(0,1fr)); }
}
@container (max-width:410px) {
  .form-scroll { padding-inline:8px; }
  .form-section { padding-inline:10px; }
  .cargo-section { padding-inline:0; }
  .fields,.record-fields,.handover-fields { gap:8px; }
}


</style>
