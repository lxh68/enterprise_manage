<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElAlert, ElButton, ElInput, ElMessage, ElOption, ElSelect, ElTag } from 'element-plus'
import 'element-plus/es/components/message/style/css'
import InquiryDialog from './InquiryDialog.vue'
import InquiryGroup from './InquiryGroup.vue'
import InquiryField from './InquiryField.vue'
import InquiryPhotos from './InquiryPhotos.vue'
import InquiryPhotoTile from './InquiryPhotoTile.vue'
import InquiryRequestSections from './InquiryRequestSections.vue'
import { qqInquiry } from '../qqQuote'
import { buyerAction, localDateTime, encodeImage, amount, formatTime, outcomes, roundNames,
  type Attachment, type AuditItem, type Capability, type Inquiry, type Outcome } from '../quotation'

const props = defineProps<{
  inquiry?: Inquiry; capabilities: Capability; busy: boolean; loading: boolean; error: string
  log: AuditItem[]; next: number | null
  loadSaved: (file: Attachment, inquiryId: string) => Promise<string>
}>()
const emit = defineEmits<{
  edit: []; action: [action: string, body?: object]; preview: [attachment: Attachment]; history: []
}>()
const open = defineModel<boolean>({ default: false })
const outcome = ref<Outcome>('accepted')
const note = ref('')
const confirmFile = ref<File>()
const fileInput = ref<HTMLInputElement>()
const confirmationError = ref('')
const showInquiryText = ref(false)
let confirmationRequest = ''
const version = computed(() => props.inquiry?.versions[0])
const productImages = computed(() => new Map((props.inquiry?.product_images || []).map(file => [file.model, file])))
function photoFor(model: string) { return productImages.value.get(model.trim().toLowerCase()) }
const canConfirm = computed(() => props.capabilities.sales && props.inquiry?.status === 'pending_customer' && !!version.value)
const inquiryText = computed(() => props.inquiry ? qqInquiry(props.inquiry.number, props.inquiry.requirement) : '')
const workingQuotes = computed(() => (props.inquiry?.quotes?.filter(quote => !quote.replaced) || [])
  .sort((a, b) => Number(!!a.comparison_issue) - Number(!!b.comparison_issue)
    || a.currency.localeCompare(b.currency) || Number(a.cost) - Number(b.cost)))
const selected = computed(() => workingQuotes.value.find(q => q.id === props.inquiry?.selected_quote))
const activeBuyer = computed(() => props.capabilities.buy && ['submitted', 'in_progress'].includes(props.inquiry?.status || ''))
function blankOffer() {
  return { price: '', currency: 'CNY', transport: '', arrival: '', carrierName: '' }
}
const offer = ref(blankOffer())
const offerError = ref('')
const requestedTransport = computed(() => props.inquiry?.requirement.transport.trim() || '')
function transportMatches(actual: string) {
  const normalize = (value: string) => value.toLowerCase().replace(/[\s()（）/\-]/g, '')
    .replace(/^(?:快递)?(dhl|fedex|tnt|ups)(?:快递)?$/, '快递$1')
  const requested = normalize(requestedTransport.value)
  const method = normalize(actual)
  if (requested === '快递') return /^快递(?:dhl|fedex|tnt|ups)?$/.test(method)
  if (requested === '海运' || requested === '空运') return method === requested || method === requested + 'ddp'
  return !requested || requested === method
}
const transportOptions = computed(() => [...new Set([
  ...props.capabilities.inquiry_transport_methods,
  ...[requestedTransport.value, offer.value.transport].filter(Boolean),
])])
const transportError = computed(() => offer.value.transport && !transportMatches(offer.value.transport)
  ? `本单指定「${requestedTransport.value}」，当前填写的是「${offer.value.transport}」。请核对物流公司的实际报价方式。` : '')
const finalFeeScope = '物流公司报价总价（含附加费用）'
const recordedOffer = computed(() => {
  // A saved result can outlive an interrupted selection request.
  const event = props.log.find(item => ['quote_added', 'quote_revised', 'solution_selected', 'started', 'reopened'].includes(item.action))
  const pending = workingQuotes.value.find(quote => quote.id === event?.reference && !quote.published
    && !quote.channel_id && quote.fee_scope === finalFeeScope)
  return pending || (selected.value?.published ? undefined : selected.value)
})
const savedOffer = computed(() => {
  const quote = recordedOffer.value
  return quote && { price: quote.cost, currency: quote.currency, transport: quote.transport, arrival: quote.transit,
    carrierName: quote.carrier_name || '' }
})
const matchesSaved = computed(() => {
  const saved = savedOffer.value
  return saved && saved.price === offer.value.price && saved.currency === offer.value.currency
    && saved.transport === offer.value.transport && saved.arrival === offer.value.arrival
    && saved.carrierName === offer.value.carrierName.trim()
})
watch([open, () => props.inquiry?.id, requestedTransport, () => recordedOffer.value?.id], () => {
  offer.value = { ...blankOffer(), transport: requestedTransport.value, ...savedOffer.value }
  offerError.value = ''
}, { immediate: true })
const feedbackHint = computed(() => {
  if (transportError.value) return transportError.value
  if (!offer.value.price.trim() || !offer.value.transport || !offer.value.arrival.trim()) return '请先填写完整的最终询价结果。'
  if (matchesSaved.value && recordedOffer.value?.comparison_issue) return recordedOffer.value.comparison_issue
  if (!matchesSaved.value || !selected.value || recordedOffer.value?.id !== selected.value.id || selected.value.published)
    return '请先保存询价结果，再确认反馈。'
  return ''
})
function saveOffer() {
  if (transportError.value || props.busy) return
  const { price, currency, transport, arrival, carrierName } = offer.value
  if (!price.trim() || !transport.trim() || !arrival.trim()) {
    offerError.value = '请填写总价、实际运输方式和预计到货信息'
    return
  }
  offerError.value = ''
  const previous = recordedOffer.value
  if (matchesSaved.value && previous && !previous.comparison_issue) {
    emit('action', 'quote.select', { quote_id: previous.id })
    return
  }
  emit('action', 'saveFinalOffer', {
    ...(previous && !previous.channel_id ? { supersedes: previous.id } : {}),
    quote: { channel_id: '', base: price.trim(), currency, transport, extras: '0', fee_scope: finalFeeScope,
      transit: arrival.trim(), carrier_name: carrierName.trim(), quoted_at: localDateTime() + ':00+08:00' },
  })
}
const currencies = computed(() => new Set(workingQuotes.value.filter(quote => !quote.comparison_issue).map(quote => quote.currency)).size)
function copyInquiry() {
  const field = document.createElement('textarea')
  field.value = inquiryText.value
  field.readOnly = true
  field.style.cssText = 'position:fixed;opacity:0;pointer-events:none'
  // Keep selection inside the active dialog and its focus trap.
  const target = document.activeElement?.closest('.inquiry-detail-dialog') || document.body
  target.appendChild(field)
  field.select()
  let copied = false
  try {
    copied = document.execCommand('copy')
  } catch {
    // The embedded host can disable programmatic clipboard access.
  } finally {
    field.remove()
  }
  if (copied) ElMessage.success('询价文案已复制')
  else showInquiryText.value = true
}
const auditLabels: Record<string, string> = {
  created: '创建草稿', draft_saved: '保存草稿', submitted: '提交询价', started: '开始询价',
  reopened: '重新询价', cancelled: '取消询价', published: '发布客户运输方案',
  product_image_added: '添加产品图片', product_image_removed: '移除产品图片',
  dispatch_triggered: '生成第二轮询价', dispatch_sync: '更新发货条件', dispatch_cancelled: '取消发货需求',
  quote_added: '登记渠道报价', quote_revised: '修订渠道报价', solution_selected: '选定运输方案',
  baseline_exception: '报价基准待核实', customer_accepted: outcomes.accepted,
  customer_not_accepted: outcomes.not_accepted, customer_follow_up: outcomes.follow_up,
}
const progressLabels: Record<string, string> = {
  submitted: '业务员已提交询价', started: '采购已开始询价', reopened: '已重新询价',
  quote_added: '已登记物流报价', quote_revised: '已修订物流报价', solution_selected: '已选定运输方案',
  published: '已确认运输方案', baseline_exception: '报价基准待核实',
  customer_accepted: outcomes.accepted, customer_not_accepted: outcomes.not_accepted,
  customer_follow_up: outcomes.follow_up, cancelled: '询价已取消',
  dispatch_triggered: '已发起第二轮询价', dispatch_sync: '发货条件已更新', dispatch_cancelled: '发货需求已取消',
}
const progress = computed(() => {
  const quotes = new Map(props.inquiry?.quotes?.map(quote => [quote.id, quote]))
  const versions = new Map(props.inquiry?.versions.map(item => [item.id, item]))
  return props.log.filter(item => progressLabels[item.action]).sort((a, b) => a.id - b.id).map(item => {
    const quote = quotes.get(item.reference || '')
    const published = versions.get(item.reference || '')
    let result = ''
    if (quote) {
      result = [quote.cost_pending ? '价格待核实' : amount(quote.cost, quote.currency), quote.transport, quote.transit].filter(Boolean).join(' · ')
    } else if (published) {
      result = `方案版本 ${published.version}`
    }
    return { ...item, title: progressLabels[item.action], result }
  })
})
function resetConfirmation() {
  outcome.value = 'accepted'
  note.value = ''
  confirmFile.value = undefined
  confirmationError.value = ''
  confirmationRequest = ''
  if (fileInput.value) fileInput.value.value = ''
}
watch(() => version.value?.id, resetConfirmation)
watch([outcome, note, confirmFile], () => { confirmationRequest = '' })
async function recordConfirmation() {
  const current = version.value
  if (!current) return
  confirmationError.value = ''
  try {
    const file = confirmFile.value ? await encodeImage(confirmFile.value) : undefined
    if (!confirmationRequest) {
      confirmationRequest = Array.from(crypto.getRandomValues(new Uint8Array(16)),
        value => value.toString(16).padStart(2, '0')).join('')
    }
    emit('action', 'customer.confirm', { version_id: current.id, outcome: outcome.value, note: note.value,
      request_id: confirmationRequest, ...(file ? { file } : {}) })
  } catch (cause) {
    confirmationError.value = cause instanceof Error ? cause.message : String(cause)
  }
}
function pick(event: Event) { confirmFile.value = (event.target as HTMLInputElement).files?.[0] }
defineExpose({ quoteError: (error: string) => { offerError.value = error }, resetConfirmation })
</script>

<template>
  <InquiryDialog v-model="open" class="inquiry-detail-dialog" :drawer="capabilities.buy" :title="capabilities.buy && inquiry ? buyerAction(inquiry.status) : '询价申请详情'"
    :number="inquiry?.number" :status="inquiry?.status" :busy="busy" close-on-backdrop destroy-on-close>
    <template v-if="activeBuyer && !loading" #header-action>
      <ElButton class="buyer-copy" plain type="primary" :disabled="busy" @click="copyInquiry">复制询价</ElButton>
    </template>
    <template v-if="inquiry" #subtitle>
      <span>{{ roundNames[inquiry.round] }}</span><span>业务员 {{ inquiry.owner }}</span>
    </template>
    <ElAlert v-if="error" :title="error" type="error" :closable="false" />
    <p v-if="loading" role="status">正在读取询价详情…</p>
    <template v-else-if="inquiry">
      <div class="application-sections">
      <InquiryRequestSections :cargo="inquiry.requirement" read-only>
        <template #product-image="{ item }">
          <ul v-if="photoFor(item.model)" class="product-row-photos">
            <InquiryPhotoTile v-for="photo in [photoFor(item.model)!]" :key="photo.id" name="产品 PDF 图片"
              :load="() => loadSaved(photo, inquiry?.id || '')" @preview="emit('preview', photo)" />
          </ul>
        </template>
        <template v-if="inquiry.files.length" #legacy-photos>
          <InquiryPhotos :saved="inquiry.files" read-only @preview="emit('preview', $event)" />
        </template>
      </InquiryRequestSections>
      <InquiryGroup title="询价信息" icon="task">
        <div class="inquiry-field-grid">
          <InquiryField label="提交时间" :value="formatTime(inquiry.submitted_at)" read-only />
          <InquiryField v-if="inquiry.orders.length" label="销售订单" :value="inquiry.orders.join('、')" read-only />
        </div>
      </InquiryGroup>
      </div>
      <InquiryGroup v-if="capabilities.buy && inquiry.status === 'in_progress'" title="最终询价结果" icon="tag">
        <form class="buyer-offer" @submit.prevent="saveOffer">
          <label>物流公司（选填）<ElInput v-model="offer.carrierName" maxlength="120" placeholder="请输入物流公司" aria-label="物流公司" /></label>
          <label>询到的总价（含附加费）
            <ElInput v-model="offer.price" inputmode="decimal" aria-label="询到的总价">
              <template #append><select v-model="offer.currency" aria-label="报价币种"><option v-for="c in capabilities.currencies" :key="c">{{ c }}</option></select></template>
            </ElInput>
          </label>
          <label>实际运输方式
            <ElSelect v-model="offer.transport" filterable placeholder="请选择运输方式" aria-label="实际运输方式">
              <ElOption v-for="m in transportOptions" :key="m" :value="m" />
            </ElSelect>
          </label>
          <label>预计到货信息<ElInput v-model="offer.arrival" maxlength="160" placeholder="如 5–7 个工作日" /></label>
          <ElButton native-type="submit" type="primary" :loading="busy" :disabled="!!transportError || (!!matchesSaved && (!!recordedOffer?.comparison_issue || recordedOffer?.id === selected?.id))">保存询价结果</ElButton>
        </form>
        <p v-if="offerError" role="alert">{{ offerError }}</p>
        <div v-if="!feedbackHint && inquiry.feedback_preview?.text" class="feedback-message-preview">
          <strong>飞书反馈预览 · 收件人 {{ inquiry.owner }}</strong>
          <p style="white-space: pre-line">{{ inquiry.feedback_preview.text }}</p>
        </div>
      </InquiryGroup>
      <InquiryGroup v-if="!activeBuyer || version" :class="{ 'buyer-first': capabilities.buy && !activeBuyer }" :title="inquiry.shipment_cost ? '发货方案与我方运费' : '运输方案与客户运费'" icon="truck">
        <div class="inquiry-outcomes">
          <div v-if="capabilities.buy && inquiry.notification" role="status">
            <strong>飞书通知 · {{ inquiry.notification.status === 'sent' ? '已发送' : inquiry.notification.error || '待发送' }}</strong>
            <ElButton v-if="inquiry.notification.status !== 'sent'" link type="primary" :disabled="busy"
              @click="emit('action', 'quote.notify', { version_id: version?.id })">重试发送</ElButton>
            <p>收件人 {{ inquiry.owner }}</p>
            <p style="white-space: pre-line">{{ inquiry.notification.text }}</p>
          </div>
          <ElAlert v-if="version?.baseline_pending"
            :title="version.exception || '报价基准待核实，当前发货受限'" type="warning" :closable="false" />
          <ElAlert v-if="inquiry.release"
            :title="inquiry.release.allowed ? '发货放行校验通过' : '禁止发货 · ' + inquiry.release.reasons.join('；')"
            :type="inquiry.release.allowed ? 'success' : 'error'" :closable="false" />
          <dl v-if="version" class="detail-pairs">
            <template v-if="version.solution">
              <template v-if="version.solution.provider && version.solution.provider !== '未指定物流公司'">
                <dt>物流公司</dt><dd>{{ version.solution.provider }}<template v-if="version.solution.channel"> / {{ version.solution.channel }}</template></dd>
              </template>
              <dt>运输方式及时效</dt><dd>{{ version.solution.transport }} · {{ version.solution.transit }}</dd>
            </template>
            <template v-if="inquiry.round === 2 && !inquiry.shipment_cost">
              <dt>原客户运费</dt><dd>{{ amount(version.original, version.currency) }}</dd>
              <dt>客户运费变化</dt><dd>{{ amount(version.difference, version.currency) }}</dd>
              <dt>确认状态</dt><dd>{{ version.confirmations.length ? outcomes[version.confirmations[version.confirmations.length - 1].outcome] : version.pending ? '待客户确认' : '—' }}</dd>
              <template v-if="capabilities.internal">
                <dt>第一轮成本</dt><dd>{{ amount(version.baseline_cost, version.currency) }}</dd>
                <dt>第二轮成本</dt><dd>{{ amount(version.cost, version.currency) }}</dd>
                <dt>成本变化</dt><dd>{{ amount(version.cost_difference, version.currency) }}</dd>
              </template>
            </template>
            <template v-if="inquiry.shipment_cost">
              <template v-if="version.baseline_cost"><dt>原报价成本</dt><dd>{{ amount(version.baseline_cost, version.currency) }}</dd></template>
              <dt>本次我方运费</dt><dd>{{ amount(version.cost, version.currency) }}</dd>
            </template>
            <template v-else><dt>当前有效客户运费</dt><dd><strong>{{ amount(version.effective, version.currency) }}</strong></dd></template>
            <template v-if="version.pending">
              <dt>最新待确认运费</dt><dd class="warning-text"><strong>{{ amount(version.pending, version.currency) }}</strong></dd>
            </template>
          </dl>
          <p v-else class="muted">暂无已反馈方案</p>
        </div>
      </InquiryGroup>
      <InquiryGroup v-if="canConfirm" title="记录客户沟通结果" icon="communication">
          <div class="confirmation-form">
            <ElAlert v-if="confirmationError" :title="confirmationError" type="error" :closable="false" />
            <ElSelect v-model="outcome" aria-label="客户沟通结果">
              <ElOption v-for="(label, key) in outcomes" :key="key" :value="key" :label="label" />
            </ElSelect>
            <ElInput v-model="note" type="textarea" maxlength="1000" placeholder="客户沟通备注" aria-label="客户沟通备注" />
            <label>确认凭证（可选）<input ref="fileInput" type="file" accept=".png,.jpg,.jpeg" @change="pick" /></label>
          </div>
      </InquiryGroup>
      <InquiryGroup v-if="capabilities.internal && !capabilities.buy" title="渠道报价对比" icon="tag">
        <ElAlert v-if="currencies > 1" type="warning" title="不同币种金额不可直接比较。按价格比较时，请取得统一核算币种的有效报价依据。" :closable="false" />
        <div class="comparison" tabindex="0" aria-label="渠道报价横向对比">
          <table v-if="workingQuotes.length">
            <thead>
              <tr>
                <th scope="col">比价项目</th>
                <th v-for="quote in workingQuotes" :key="quote.id" scope="col" :class="{ chosen: inquiry.selected_quote === quote.id }">
                  {{ quote.channel.provider }} / {{ quote.channel.name }}
                  <ElTag v-if="inquiry.selected_quote === quote.id" type="success" size="small">已选方案</ElTag>
                  <ElTag v-if="quote.comparison_issue" type="warning" size="small">{{ quote.comparison_issue }}</ElTag>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr><th scope="row">运输方式</th><td v-for="quote in workingQuotes" :key="quote.id">{{ quote.transport }}</td></tr>
              <tr><th scope="row">物流总成本</th><td v-for="quote in workingQuotes" :key="quote.id">
                <strong>{{ amount(quote.cost, quote.currency) }}</strong>
              </td></tr>
              <tr><th scope="row">基础运费 / 附加费用</th><td v-for="quote in workingQuotes" :key="quote.id">{{ quote.base }} / {{ amount(quote.extras, quote.currency) }}</td></tr>
              <tr><th scope="row">上浮 5% 后客户报价</th><td v-for="quote in workingQuotes" :key="quote.id">{{ amount(quote.calculated, quote.currency) }}</td></tr>
              <tr><th scope="row">预计到货时间</th><td v-for="quote in workingQuotes" :key="quote.id">{{ quote.transit }}</td></tr>
              <tr><th scope="row">费用口径</th><td v-for="quote in workingQuotes" :key="quote.id">{{ quote.fee_scope }}</td></tr>
              <tr><th scope="row">有效至</th><td v-for="quote in workingQuotes" :key="quote.id">{{ quote.valid_until || '—' }}</td></tr>
              <tr><th scope="row">报价时间</th><td v-for="quote in workingQuotes" :key="quote.id">{{ formatTime(quote.quoted_at) }}</td></tr>
              <tr><th scope="row">物流信息</th><td v-for="quote in workingQuotes" :key="quote.id">{{ quote.service || '—' }}</td></tr>
              <tr><th scope="row">内部备注</th><td v-for="quote in workingQuotes" :key="quote.id">{{ quote.notes || '—' }}</td></tr>
              <tr v-if="workingQuotes.some(quote => quote.source_reply)"><th scope="row">QQ 原文</th>
                <td v-for="quote in workingQuotes" :key="quote.id">
                  <details v-if="quote.source_reply">
                    <summary>查看供应商回复</summary>
                    <div style="white-space: pre-wrap; overflow-wrap: anywhere">{{ quote.source_reply }}</div>
                  </details>
                  <span v-else>—</span>
                </td>
              </tr>
              <tr><th scope="row">报价凭证</th><td v-for="quote in workingQuotes" :key="quote.id">
                <div v-for="file in quote.files" :key="file.id"><ElButton link type="primary" @click="emit('preview', file)">{{ file.filename }}</ElButton></div>
                <span v-if="!quote.files.length">—</span>
              </td></tr>

            </tbody>
          </table>
          <p v-else class="muted">暂无渠道报价</p>
        </div>
        <details v-if="inquiry.quotes?.some(quote => quote.replaced)">
          <summary>已修订的渠道报价</summary>
          <ul class="record-list">
            <li v-for="quote in inquiry.quotes.filter(quote => quote.replaced)" :key="quote.id">
              <strong>{{ quote.channel.provider }} / {{ quote.channel.name }} · {{ amount(quote.cost, quote.currency) }}</strong>
              <span>{{ quote.transport }} · {{ quote.transit }} · {{ formatTime(quote.quoted_at) }}</span>
              <span>{{ quote.fee_scope }} · {{ quote.notes || '无内部备注' }}</span>
              <details v-if="quote.source_reply">
                <summary>查看供应商回复</summary>
                <div style="white-space: pre-wrap; overflow-wrap: anywhere">{{ quote.source_reply }}</div>
              </details>
              <ElButton v-for="file in quote.files" :key="file.id" link type="primary" @click="emit('preview', file)">{{ file.filename }}</ElButton>
            </li>
          </ul>
        </details>
      </InquiryGroup>
      <InquiryGroup :class="{ 'buyer-history': capabilities.buy && !activeBuyer }" title="询价记录" icon="history">
        <details>
          <summary>报价版本与客户确认</summary>
          <ul v-if="inquiry.versions.length" class="record-list">
            <li v-for="item in inquiry.versions" :key="item.id">
              <strong>版本 {{ item.version }} · {{ formatTime(item.created_at) }} · {{ item.actor }}</strong>
              <span>发货可引用至 {{ item.usable_until }}</span>
              <span v-if="item.solution">
                <template v-if="item.solution.provider && item.solution.provider !== '未指定物流公司'">
                  {{ item.solution.provider }}<template v-if="item.solution.channel"> / {{ item.solution.channel }}</template> ·
                </template>
                {{ item.solution.transport }} · {{ item.solution.transit }}
              </span>
              <span v-if="item.baseline_pending">{{ item.exception || '报价基准待核实' }}</span>
              <span v-else>有效运费 {{ amount(item.effective, item.currency) }}<template v-if="item.pending"> · 待确认 {{ amount(item.pending, item.currency) }}</template></span>
              <span v-for="communication in item.confirmations" :key="communication.id">
                {{ outcomes[communication.outcome] }} · {{ communication.actor }} · {{ formatTime(communication.created_at) }}
                <template v-if="communication.note"> · {{ communication.note }}</template>
                <ElButton v-for="file in communication.files" :key="file.id" link type="primary" @click="emit('preview', file)">{{ file.filename }}</ElButton>
              </span>
            </li>
          </ul>
          <p v-else class="muted">暂无报价版本</p>
        </details>
        <details v-if="capabilities.buy">
          <summary>询价进展</summary>
          <ul v-if="progress.length" class="record-list">
            <li v-for="item in progress" :key="item.id">
              <strong>{{ item.title }}</strong>
              <span v-if="item.result">{{ item.result }}</span>
              <small class="muted">{{ formatTime(item.created_at) }} · 经办人 {{ item.actor }}</small>
            </li>
          </ul>
          <p v-else class="muted">{{ next ? '本页暂无询价进展' : '暂无询价进展' }}</p>
          <ElButton v-if="next" :disabled="busy" @click="emit('history')">查看更早进展</ElButton>
        </details>
        <details v-else>
          <summary>操作记录</summary>
          <ul class="record-list"><li v-for="item in log" :key="item.id">{{ auditLabels[item.action] || item.action }} · {{ item.actor }} · {{ formatTime(item.created_at) }}</li></ul>
          <ElButton v-if="next" :disabled="busy" @click="emit('history')">更多记录</ElButton>
          <p v-if="!log.length" class="muted">暂无操作记录</p>
        </details>
      </InquiryGroup>
      <InquiryDialog v-if="capabilities.buy" v-model="showInquiryText" title="QQ 询价文案" :max-width="620"
        description="选中下方文案，按 Ctrl+C 后粘贴到物流群。" destroy-on-close>
        <ElInput :model-value="inquiryText" type="textarea" :rows="9" readonly aria-label="QQ 询价文案" />
      </InquiryDialog>
    </template>
    <template #footer>
      <div v-if="capabilities.buy && selected && inquiry?.status === 'in_progress'" class="buyer-feedback-preview">
        <strong v-if="!inquiry.shipment_cost">{{ inquiry.feedback_preview?.pending ? '待客户确认运费' : '对客运费' }}
          {{ amount(inquiry.feedback_preview?.amount ?? (inquiry.round === 1 ? selected.calculated : null), selected.currency) }}</strong>
        <span>询价总价 {{ amount(selected.cost, selected.currency) }} · {{ selected.transport }} · {{ selected.transit }}</span>
        <span v-if="selected.service">{{ selected.service }}</span>
        <span v-if="inquiry.feedback_preview?.exception">{{ inquiry.feedback_preview.exception }}</span>
      </div>
      <ElButton :disabled="busy" @click="open = false">关闭</ElButton>
      <template v-if="inquiry">
        <ElButton v-if="capabilities.sales && inquiry.round === 1 && ['draft', 'submitted'].includes(inquiry.status)"
          type="danger" plain :disabled="busy" @click="emit('action', 'inquiry.cancel')">取消询价</ElButton>
        <ElButton v-if="capabilities.sales && inquiry.status === 'draft'" type="primary" :disabled="busy" @click="emit('edit')">
          <i class="logistics-icon icon-edit" aria-hidden="true"></i>编辑草稿
        </ElButton>
        <ElButton v-if="capabilities.buy && ['submitted', 'feedback', 'pending_customer', 'completed'].includes(inquiry.status)"
          type="primary" :loading="busy" @click="emit('action', 'inquiry.start')">
          {{ inquiry.status === 'submitted' ? '开始询价' : '重新询价' }}
        </ElButton>
        <template v-if="capabilities.buy && inquiry.status === 'in_progress'">
          <span v-if="feedbackHint" class="muted" role="status">{{ feedbackHint }}</span>
          <ElButton type="primary" :loading="busy" :disabled="!!feedbackHint"
            @click="emit('action', 'quote.publish')">{{ inquiry.shipment_cost ? '确认本单发货报价' : '确认并反馈业务员' }}</ElButton>
        </template>
        <ElButton v-if="canConfirm" type="primary" :loading="busy" @click="recordConfirmation">
          {{ outcome === 'accepted' ? '确认客户已接受' : '保存沟通结果' }}
        </ElButton>
      </template>
    </template>
  </InquiryDialog>
</template>
