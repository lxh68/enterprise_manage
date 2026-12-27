<script setup lang="ts">
import { procurementPerson } from '../procurementPerson'
import { computed, reactive, ref, shallowRef, watch } from 'vue'
import { ElAlert, ElButton, ElDialog, ElForm, ElFormItem, ElInput, ElInputNumber, ElOption, ElSelect } from 'element-plus'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/form/style/css'
import 'element-plus/es/components/form-item/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/input-number/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/option/style/css'
import { useReviewSession, type ReviewAction } from '../reviewSession'
import { allocated, dispatchAvailable, salesDeliveryRemaining, sourcesFor, sourceFor, type PurchaseLine } from '../workflowReview'
import { procurementApi, type PurchaseAttachmentInput, type AttachmentPreview, type SupplierQuote } from '../api'
import { savePaymentForm } from '../paymentForm'
import SupplierQuotePanel from './SupplierQuotePanel.vue'
import AttachmentList from './AttachmentList.vue'
import AttachmentPreviewDialog from './AttachmentPreviewDialog.vue'
import TraceIcon from './TraceIcon.vue'
import type { Demand } from '../demandReview'
import type { ReviewSupplier } from '../supplierReview'
import { useModuleStore } from '../store'

export type ActionMode = Exclude<ReviewAction['type'], 'saveSupplier' | 'review_payment' | 'adopt_purchase' | 'direct_ship'> | 'approve_payment' | 'reject_payment'
const props = defineProps<{ mode: ActionMode; orderNo?: string; purchaseNo?: string; receiptNo?: string; directNo?: string; lineKeys?: string[]; sourceOrders?: Demand[] }>()
const visible = defineModel<boolean>({ required: true })
const emit = defineEmits<{ done: [message: string] }>()
const review = useReviewSession()
const store = useModuleStore()
const revisionVersion = ref<number>()
const revising = computed(() => props.mode === 'create' && !!props.purchaseNo)
const live = computed(() => review.persistent || store.info?.live_sales_orders === true)
const actualSuppliers = ref<ReviewSupplier[]>([])
const suppliersLoading = ref(false)
const suppliers = computed(() => live.value ? actualSuppliers.value : review.state.suppliers)
const title = { apply_payment: '创建付款单', approve_payment: '通过付款申请', reject_payment: '驳回付款申请', create: '创建供应商采购单', upload_contract: '上传采购合同', pay: '登记供应商全款', receive: '交付登记',
  archive: '归档合格入库数量', ship: '登记销售订单出库', sign_direct: '登记客户签收', reduce: '减少或取消采购数量' }
const localDate = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
const blankPayment = () => ({ supplierBank: '', supplierAccount: '', requestedMethod: '', bankMemo: '' })
const deliveryRoute = ref<'warehouse' | 'direct'>('warehouse')
const direct = computed(() => deliveryRoute.value === 'direct')
const styledDialog = computed(() => props.mode === 'create' || props.mode === 'upload_contract' || props.mode === 'apply_payment' || props.mode === 'receive')
function selectDeliveryRoute(route: 'warehouse' | 'direct') {
  if (deliveryRoute.value === route) return
  deliveryRoute.value = route
  changeDeliveryRoute()
}
const blankDirect = () => ({ trackingNo: '', signer: '' })
const form = reactive({
  line: '', supplier: '', quantity: 1, unitPrice: 0, currency: 'CNY', date: localDate(),
  purchase: '', method: '银行转账', voucher: '', warehouse: '杭州仓', receiver: '', arrived: 1, accepted: 1, reference: '', reason: '',
  ...blankPayment(), ...blankDirect(),
})
const buyerCode = ref('QL')
const requestId = ref('')
type DraftPurchaseLine = PurchaseLine & { taxRate?: number }
const purchaseLines = ref<DraftPurchaseLine[]>([])
const purchaseLimit = 10_000_000
const salesLimit = (line: PurchaseLine) => Math.min(availableToAllocate(keyFor(line), line), purchaseLimit)
const error = ref('')
const notice = ref('')
const attachmentInput = ref<HTMLInputElement>()
const attachments = ref<File[]>([])
const removedAttachmentIds = ref<string[]>([])
const deliveryPhotoInput = ref<HTMLInputElement>()
const deliveryPhoto = ref<File | null>(null)
const deliveryPhotoUrl = ref('')
const deliveryPhotoError = ref('')
const isDraggingPhoto = ref(false)
const photoTypes = '.png,.jpg,.jpeg'
function setDeliveryPhoto(file: File | null) {
  deliveryPhotoUrl.value = ''
  deliveryPhotoError.value = ''
  if (!file) {
    deliveryPhoto.value = null
    return
  }
  if (!/\.(png|jpe?g)$/i.test(file.name)) {
    deliveryPhotoError.value = '交付凭证照片仅支持 PNG、JPG、JPEG 图片格式。'
    return
  }
  if (!file.size || file.size > 5 * megabyte) {
    deliveryPhotoError.value = '照片不能为空，且不能超过 5 MB。'
    return
  }
  deliveryPhoto.value = file
  const reader = new FileReader()
  reader.onload = () => {
    if (deliveryPhoto.value === file) deliveryPhotoUrl.value = String(reader.result || '')
  }
  reader.readAsDataURL(file)
}
function pickDeliveryPhoto(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0] ?? null
  input.value = ''
  if (file) setDeliveryPhoto(file)
}
function dropDeliveryPhoto(event: DragEvent) {
  isDraggingPhoto.value = false
  if (review.saving || preparing.value) return
  const file = event.dataTransfer?.files?.[0] ?? null
  if (file) setDeliveryPhoto(file)
}
const previewOpen = ref(false)
const previewName = ref('')
const previewLoader = shallowRef<(index: number) => Promise<AttachmentPreview>>()
function previewFile(file: File) {
  previewName.value = file.name
  let pendingFile: Promise<PurchaseAttachmentInput> | undefined
  previewLoader.value = async index => {
    pendingFile ??= readAttachment(file)
    return procurementApi.workflow.previewAttachment({ file: await pendingFile }, index)
  }
  previewOpen.value = true
}
function previewSavedAttachment(id: string, name: string) {
  if (!form.purchase) return
  previewName.value = name
  previewLoader.value = index => procurementApi.workflow.previewAttachment({ purchaseNo: form.purchase, attachmentId: id }, index)
  previewOpen.value = true
}
watch(previewOpen, open => { if (!open) previewLoader.value = undefined })
const attachmentError = ref('')
const isDraggingAttachment = ref(false)
const preparing = ref(false)
const megabyte = 1024 * 1024
const attachmentTypes = '.pdf,.doc,.docx,.xls,.xlsx,.png,.jpg,.jpeg'
function addAttachmentFiles(added: File[]) {
  if (!added.length) return
  const next = [...attachments.value, ...added]
  const totalCount = retainedAttachments.value.length + next.length
  const retainedBytes = retainedAttachments.value.reduce((size, file) => size + (file.size || 0), 0)
  attachmentError.value = ''
  if (totalCount > 5) attachmentError.value = '每张采购单最多保留或添加 5 个合同附件。'
  else if (added.some(file => !/\.(pdf|docx?|xlsx?|png|jpe?g)$/i.test(file.name))) attachmentError.value = '请选择 PDF、Word、Excel 或图片文件。'
  else if (added.some(file => !file.size || file.size > 5 * megabyte)) attachmentError.value = '附件不能为空，单个附件最多 5 MB。'
  else if (retainedBytes + next.reduce((size, file) => size + file.size, 0) > 6 * megabyte) attachmentError.value = '附件合计最多 6 MB。'
  else attachments.value = next
}
function pickAttachments(event: Event) {
  const input = event.target as HTMLInputElement
  const added = Array.from(input.files ?? [])
  input.value = ''
  addAttachmentFiles(added)
}
function dropAttachments(event: DragEvent) {
  isDraggingAttachment.value = false
  if (review.saving || preparing.value) return
  addAttachmentFiles(Array.from(event.dataTransfer?.files ?? []))
}
function readAttachment(file: File): Promise<PurchaseAttachmentInput> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = reader.onabort = () => reject(new Error('无法读取附件：' + file.name))
    reader.onload = () => resolve({ name: file.name, content: String(reader.result).split(',', 2)[1] ?? '' })
    reader.readAsDataURL(file)
  })
}
const formElement = ref<InstanceType<typeof ElForm>>()
const lineKey = (orderNo: string | undefined, lineId: string) => JSON.stringify([orderNo, lineId])
const keyFor = (line: PurchaseLine) => lineKey(line.orderNo, line.demandLine)
const demandOptions = computed(() => sourcesFor(props.sourceOrders ?? review.orders)
  .filter(({ order }) => !props.orderNo || order.orderNo === props.orderNo)
  .map(({ order, line }) => ({
    ...line, key: lineKey(order.orderNo, line.id), orderNo: order.orderNo, deliveryDate: line.deliveryDate || order.deliveryDate,
    remaining: Math.floor(line.quantity - allocated(revising.value ? review.state.lists.filter(order => order.id !== props.purchaseNo) : review.state.lists, line.id, order.orderNo)),
  })).filter(line => line.remaining > 0))
const quotedProducts = computed(() => {
  const products = new Map<string, { code: string; model: string; due: string }>()
  for (const item of purchaseLines.value) {
    const line = demandFor(item)
    if (!line?.code) continue
    const prior = products.get(line.code)
    if (!prior || (line.deliveryDate && (!prior.due || line.deliveryDate < prior.due))) {
      products.set(line.code, { code: line.code, model: line.model, due: line.deliveryDate })
    }
  }
  return [...products.values()]
})
function remainingFor(purchaseNo: string, line: PurchaseLine) {
  const id = line.id ?? line.demandLine
  const received = review.state.receipts.filter(batch => batch.purchaseNo === purchaseNo && (batch.lineId ?? batch.demandLine) === id)
    .reduce((sum, batch) => sum + batch.accepted, 0)
  const dispatched = (review.state.directShipments ?? []).filter(batch => batch.purchaseNo === purchaseNo && batch.lineId === id)
    .reduce((sum, batch) => sum + batch.quantity, 0)
  if (!direct.value) return line.quantity - received - dispatched
  const { order } = sourceFor(line.demandLine, review.orders, line.orderNo)
  return Math.min((line.allocatedQuantity ?? line.quantity) - received - dispatched,
    salesDeliveryRemaining(review.state, order, line.demandLine))
}
const paidPurchases = computed(() => review.state.lists.filter(list => !!list.paidAt
  && list.lines.some(line => remainingFor(list.id, line) > 0)))
const list = computed(() => review.state.lists.find(row => row.id === form.purchase))
const retainedAttachments = computed(() => props.mode === 'upload_contract'
  ? (list.value?.attachments ?? []).filter(file => !removedAttachmentIds.value.includes(file.id)) : [])
const receivingLines = computed(() => list.value?.lines.map(line => {
  const { order, line: source } = sourceFor(line.demandLine, review.orders, line.orderNo)
  const id = line.id ?? line.demandLine
  return { id, model: source.model, unit: source.unit, orderNo: order.orderNo, customer: order.customer,
    remaining: remainingFor(form.purchase, line) }
}).filter(line => line.remaining > 0) ?? [])
const reducibleLines = computed(() => list.value?.lines.filter(line => line.quantity > 0).map(line => ({
  id: line.id ?? line.demandLine, model: sourceFor(line.demandLine, review.orders, line.orderNo).line.model,
  orderNo: line.orderNo, quantity: line.quantity,
})) ?? [])
const reductionLimit = computed(() => reducibleLines.value.find(line => line.id === form.line)?.quantity ?? 0)
const receipt = computed(() => review.state.receipts.find(row => row.id === props.receiptNo))
const archivable = computed(() => receipt.value ? receipt.value.accepted - receipt.value.archived : 0)
const directBatch = computed(() => review.state.directShipments?.find(row => row.id === props.directNo))
const signable = computed(() => directBatch.value ? directBatch.value.quantity - directBatch.value.signed : 0)
const selectedSupplier = computed(() => suppliers.value.find(supplier => supplier.id === form.supplier))
const demandByKey = (key: string) => demandOptions.value.find(line => line.key === key)
const demandFor = (line: PurchaseLine) => demandByKey(keyFor(line))
function matchedCount(supplier: ReviewSupplier) {
  return purchaseLines.value.filter(line => supplier.products.some(product => product.code === demandFor(line)?.code)).length
}
const supplierOptions = computed(() => [...suppliers.value].sort((a, b) => matchedCount(b) - matchedCount(a)))
const available = (line: PurchaseLine) => selectedSupplier.value?.products.find(product => product.code === demandFor(line)?.code)
const suggestedQuantity = (line: PurchaseLine) => {
  const demand = demandFor(line)
  const supply = available(line)?.available
  if (!demand || supply == null) return 0
  const usedByOtherLines = purchaseLines.value
    .filter(item => item !== line && demandFor(item)?.code === demand.code)
    .reduce((sum, item) => sum + (item.quantity || 0), 0)
  return Math.min(salesLimit(line), Math.max(0, supply - usedByOtherLines))
}
const integerFormat = new Intl.NumberFormat('zh-CN')
function grossMinor(line: PurchaseLine) {
  const unitMinor = Math.round((line.unitPrice || 0) * 100)
  const quantity = Math.trunc(line.quantity || 0)
  if (!Number.isSafeInteger(unitMinor) || !Number.isSafeInteger(quantity)) return 0n
  return BigInt(unitMinor) * BigInt(quantity)
}
function netMinor(line: DraftPurchaseLine) {
  if (line.includedTax === false) return grossMinor(line)
  if (line.includedTax !== true || line.taxRate == null) return null
  const rate = Math.round(line.taxRate * 100)
  if (!Number.isSafeInteger(rate) || rate < 0) return null
  const scale = 10000n
  const divisor = scale + BigInt(rate)
  return (grossMinor(line) * scale + divisor / 2n) / divisor
}
function displayMoney(minor: bigint | null) {
  if (minor === null) return '—'
  return form.currency + ' ' + integerFormat.format(minor / 100n) + '.' + (minor % 100n).toString().padStart(2, '0')
}
const purchaseTotal = computed(() => purchaseLines.value.reduce((sum, line) => sum + grossMinor(line), 0n))
const hasTaxIncludedLines = computed(() => purchaseLines.value.some(line => line.includedTax === true))
const purchaseNetTotal = computed(() => {
  let total = 0n
  for (const line of purchaseLines.value) {
    const net = netMinor(line)
    if (net === null) return null
    total += net
  }
  return total
})
function availableToAllocate(key: string, except?: PurchaseLine) {
  const used = purchaseLines.value.filter(line => line !== except && keyFor(line) === key)
    .reduce((total, line) => total + (line.quantity || 0), 0)
  return Math.max(0, (demandByKey(key)?.remaining ?? 0) - used)
}
const availableDemands = computed(() => demandOptions.value.filter(line => availableToAllocate(line.key) > 0))
const canAddLine = computed(() => availableDemands.value.length > 0 && purchaseLines.value.length < 100
  && purchaseLines.value.every(line => Boolean(line.demandLine)))
function addInitialLine(option: typeof demandOptions.value[number]) {
  const quantity = Math.min(purchaseLimit, availableToAllocate(option.key))
  purchaseLines.value.push({ demandLine: option.id, orderNo: option.orderNo, quantity,
    unitPrice: 0, urgent: false, arrivalDate: '', note: '' })
}
function addLine() {
  if (!canAddLine.value) return
  purchaseLines.value.push({ demandLine: '', quantity: 0, unitPrice: 0, urgent: false, arrivalDate: '', note: '' })
}
function changeLine(line: DraftPurchaseLine, key: string) {
  const option = demandByKey(key)
  if (!option) return
  const quantity = Math.min(purchaseLimit, availableToAllocate(key, line))
  Object.assign(line, { demandLine: option.id, orderNo: option.orderNo, quantity,
    unitPrice: 0, includedTax: null, taxRate: undefined, arrivalDate: '' })
}
function fillQuantity(line: PurchaseLine, quantity: number | undefined) {
  line.quantity = quantity ?? 0
}
const hasTerms = (line: PurchaseLine) => line.unitPrice > 0 || !!line.arrivalDate || line.includedTax != null
function changeSupplier(id: string) {
  if (id === form.supplier) return
  form.supplier = id
  error.value = ''
  notice.value = purchaseLines.value.some(hasTerms) ? '已更换供应商，请重新确认采购单价、含税情况和到货时间。' : ''
  for (const line of purchaseLines.value) Object.assign(line, { unitPrice: 0, includedTax: null, taxRate: undefined, arrivalDate: '' })
}
function changeCurrency(currency: string) {
  if (currency === form.currency) return
  form.currency = currency
  error.value = ''
  notice.value = purchaseLines.value.some(line => line.unitPrice > 0) ? '已更换币种，请按新币种重新填写采购单价。' : ''
  for (const line of purchaseLines.value) line.unitPrice = 0
}
function applyQuote(code: string, quote: SupplierQuote) {
  const matching = purchaseLines.value.filter(line => demandFor(line)?.code === code)
  if (!matching.length || (quote.unit_price == null && !quote.arrival_date)) {
    error.value = matching.length ? '该供应商仅提供了可供数量，请手动确认单价和到货时间。' : '请先在本采购单添加该商品行。'
    return
  }
  if (!suppliers.value.some(supplier => supplier.id === quote.supplier_id)) {
    error.value = '该供应商当前不可选，请在供应商管理中核对状态。'
    return
  }
  if (form.supplier !== quote.supplier_id && purchaseLines.value.some(hasTerms)) {
    error.value = '报价来自另一家供应商。请先在上方切换供应商，再采用报价。'
    return
  }
  if (quote.unit_price != null && quote.currency !== form.currency && purchaseLines.value.some(line => line.unitPrice > 0)) {
    error.value = '报价币种与当前采购单不同。请先在上方切换币种，再采用报价。'
    return
  }
  changeSupplier(quote.supplier_id)
  if (quote.unit_price != null) changeCurrency(quote.currency)
  error.value = ''
  for (const line of matching) {
    if (quote.unit_price != null) line.unitPrice = quote.unit_price
    if (quote.arrival_date) line.arrivalDate = quote.arrival_date
  }
}
const chosenReceiptLine = computed(() => receivingLines.value.find(line => line.id === form.line))
const shippingLines = computed(() => {
  const order = review.orders.find(row => row.orderNo === props.orderNo)
  return order?.lines.map(line => ({ ...line, remaining: dispatchAvailable(review.state, order, line.id) }))
    .filter(line => line.remaining > 0) ?? []
})
const chosenShippingLine = computed(() => shippingLines.value.find(line => line.id === form.line))
const payable = computed(() => list.value ? list.value.currency + ' ' + list.value.lines.reduce(
  (amount, line) => amount + line.quantity * line.unitPrice, 0,
).toFixed(2) : '—')
const approvalMode = computed(() => props.mode === 'approve_payment' || props.mode === 'reject_payment')
const requestMode = computed(() => props.mode === 'apply_payment' || approvalMode.value)
const paymentDetails = computed(() => list.value?.paymentRequest)
const unavailable = computed(() => (props.mode === 'create' && (!purchaseLines.value.length || !selectedSupplier.value))
  || (props.mode === 'upload_contract' && (!list.value || list.value.purchaseReview?.status !== 'approved' || (!attachments.value.length && !removedAttachmentIds.value.length) || (retainedAttachments.value.length + attachments.value.length) < 1))
  || (props.mode === 'pay' && (!list.value || !!list.value.paidAt || (review.persistent && list.value.paymentRequest?.status !== 'approved')))
  || (requestMode.value && (!list.value || !!list.value.paidAt || !list.value.lines.some(line => line.quantity > 0)))
  || (approvalMode.value && list.value?.paymentRequest?.status !== 'pending')
  || (props.mode === 'approve_payment' && !paymentDetails.value?.supplierBankAccount)
  || (props.mode === 'reject_payment' && !form.reason.trim())
  || (props.mode === 'apply_payment' && (!list.value?.attachments?.length || !form.supplierBank.trim() || !form.supplierAccount.trim() || !form.requestedMethod || !form.reason.trim()))
  || (props.mode === 'receive' && (!chosenReceiptLine.value || !form.date || !deliveryPhoto.value || (direct.value && (!form.trackingNo.trim() || !form.quantity))))
  || (props.mode === 'sign_direct' && (!signable.value || !form.signer.trim() || !form.date || !form.quantity))
  || (props.mode === 'archive' && !archivable.value)
  || (props.mode === 'ship' && !chosenShippingLine.value)
  || (props.mode === 'reduce' && !reductionLimit.value))
watch(visible, async (open, _, onCleanup) => {
  if (!open) return
  deliveryRoute.value = 'warehouse'
  requestId.value = crypto.randomUUID()
  Object.assign(form, {
    line: '', supplier: '', quantity: 1, unitPrice: 0, currency: 'CNY', date: localDate(),
    purchase: props.purchaseNo || (props.mode === 'receive' ? paidPurchases.value[0]?.id || '' : ''),
    method: '银行转账', voucher: '', warehouse: '杭州仓', receiver: '', arrived: 1, accepted: 1, reference: '', reason: '',
    ...blankPayment(), ...blankDirect(),
  })
  error.value = ''
  notice.value = ''
  attachments.value = []
  removedAttachmentIds.value = []
  attachmentError.value = ''
  setDeliveryPhoto(null)
  revisionVersion.value = undefined
  if (props.mode === 'create') {
    const previous = revising.value ? list.value : undefined
    revisionVersion.value = previous?.purchaseReview?.version
    purchaseLines.value = []
    if (previous) {
      purchaseLines.value = previous.lines.filter(line => line.quantity > 0).map(line => ({
        orderNo: line.orderNo, demandLine: line.demandLine, quantity: line.quantity, unitPrice: line.unitPrice,
        urgent: !!line.urgent, includedTax: line.includedTax ?? null, arrivalDate: line.arrivalDate || '', note: line.note || '',
      }))
      form.currency = previous.currency
      form.date = previous.confirmedAt
      buyerCode.value = previous.buyerCode || 'QL'
    } else if (props.lineKeys?.length) {
      const selectedKeys = new Set(props.lineKeys)
      demandOptions.value.filter(option => selectedKeys.has(option.key)).forEach(addInitialLine)
    } else addLine()
    form.supplier = supplierOptions.value[0]?.id || ''
    if (live.value) {
      actualSuppliers.value = []
      form.supplier = ''
      suppliersLoading.value = true
      let current = true
      onCleanup(() => { current = false; suppliersLoading.value = false })
      try {
        const rows: ReviewSupplier[] = []
        let offset = 0
        while (current) {
          const result = await procurementApi.suppliers.list('', offset, 100)
          rows.push(...result.items.map(supplier => ({ ...supplier, products: [] })))
          offset += result.items.length
          if (!result.items.length || offset >= result.total) break
        }
        if (current) {
          actualSuppliers.value = rows
          form.supplier = previous?.supplierId || supplierOptions.value[0]?.id || ''
        }
      } catch (reason) {
        if (current) error.value = reason instanceof Error ? reason.message : '无法读取供应商'
      } finally {
        if (current) suppliersLoading.value = false
      }
    }
  }
  if (props.mode === 'receive') form.line = receivingLines.value[0]?.id || ''
  if (props.mode === 'archive') form.quantity = archivable.value
  if (props.mode === 'sign_direct') form.quantity = signable.value
  if (props.mode === 'ship') form.line = shippingLines.value[0]?.id || ''
  if (props.mode === 'reduce') form.line = reducibleLines.value[0]?.id || ''
})
function changePurchase() {
  form.line = receivingLines.value[0]?.id || ''
  resetDeliveryCounts()
}
function changeDeliveryRoute() {
  if (!paidPurchases.value.some(entry => entry.id === form.purchase)) form.purchase = paidPurchases.value[0]?.id || ''
  if (!receivingLines.value.some(line => line.id === form.line)) form.line = receivingLines.value[0]?.id || ''
  resetDeliveryCounts()
}
function resetDeliveryCounts() {
  form.quantity = 1
  form.arrived = 1
  form.accepted = 1
}
function validatePurchaseDraft() {
  if (!selectedSupplier.value || !purchaseLines.value.length) throw new Error('请选择供应商和采购商品。')
  for (const [index, line] of purchaseLines.value.entries()) {
    const demand = demandFor(line)
    const label = `第 ${index + 1} 行${demand ? `（${demand.orderNo} · ${demand.model}）` : ''}`
    if (!line.demandLine) throw new Error(`${label}请选择销售单和商品。`)
    if (!demand) throw new Error(`${label}已无待采购数量，请移除该行。`)
    if (!Number.isInteger(line.quantity) || line.quantity < 1 || line.quantity > purchaseLimit) throw new Error(`${label}请填写有效的向供应商购买数量。`)
    if (line.quantity > salesLimit(line)) {
      throw new Error(`${label}采购数量超过剩余需求，本行最多可采购 ${salesLimit(line)} ${demand.unit}。`)
    }
    if (typeof line.includedTax !== 'boolean') throw new Error(`${label}请选择是否含税。`)
    if (!Number.isFinite(line.unitPrice) || line.unitPrice <= 0 || line.unitPrice > 10000000) {
      throw new Error(`${label}请填写有效的采购单价。`)
    }
  }
}

async function save() {
  if (preparing.value || review.saving) return
  preparing.value = true
  error.value = ''
  try {
    if (props.mode === 'create') validatePurchaseDraft()
    const action: ReviewAction = props.mode === 'create'
      ? { type: 'create', revision: revising.value ? { purchaseNo: form.purchase, version: revisionVersion.value ?? 0 } : undefined, supplierId: form.supplier, buyerCode: buyerCode.value,
          lines: purchaseLines.value.map(({ taxRate: _taxRate, ...line }) => line), currency: form.currency, date: form.date,
          sourceOrders: props.sourceOrders, supplier: live.value ? selectedSupplier.value : undefined }
      : props.mode === 'upload_contract'
        ? { type: 'upload_contract', purchaseNo: form.purchase,
            attachments: attachments.value.length ? await Promise.all(attachments.value.map(readAttachment)) : undefined,
            removedAttachmentIds: removedAttachmentIds.value.length ? removedAttachmentIds.value : undefined }
      : props.mode === 'apply_payment'
        ? { type: 'apply_payment', purchaseNo: form.purchase, note: form.reason,
            requestedMethod: form.requestedMethod, supplierBankAccount: form.supplierBank.trim() + '；账号：' + form.supplierAccount.trim(), bankMemo: form.bankMemo }
      : props.mode === 'approve_payment' || props.mode === 'reject_payment'
        ? { type: 'review_payment', purchaseNo: form.purchase, applicationId: list.value?.paymentRequest?.id || '',
            decision: props.mode === 'approve_payment' ? 'approved' : 'rejected', note: form.reason }
      : props.mode === 'pay'
        ? { type: 'pay', purchaseNo: form.purchase, date: form.date, method: form.method, voucher: form.voucher }
        : props.mode === 'sign_direct'
          ? { type: 'sign_direct', directNo: props.directNo || '', date: form.date, signer: form.signer, quantity: form.quantity }
        : props.mode === 'receive'
          ? direct.value
            ? { type: 'direct_ship', purchaseNo: form.purchase, lineId: form.line, date: form.date,
                trackingNo: form.trackingNo, quantity: form.quantity, photo: await readAttachment(deliveryPhoto.value!) }
            : { type: 'receive', purchaseNo: form.purchase, lineId: form.line, date: form.date, warehouse: form.warehouse,
                receiver: form.receiver, arrived: form.arrived, accepted: form.accepted, photo: await readAttachment(deliveryPhoto.value!) }
          : props.mode === 'ship'
            ? { type: 'ship', orderNo: props.orderNo || '', lineId: form.line, date: form.date,
                reference: form.reference, quantity: form.quantity }
            : props.mode === 'reduce'
              ? { type: 'reduce', purchaseNo: form.purchase, lineId: form.line, quantity: form.quantity, reason: form.reason }
              : { type: 'archive', receiptNo: props.receiptNo || '', quantity: form.quantity }
    const applicationId = requestId.value
    let message = await review.submit(action, applicationId)
    if (action.type === 'apply_payment') {
      try {
        const order = review.state.lists.find(item => item.id === action.purchaseNo)
        const saved = await savePaymentForm(order, applicationId)
        message += saved ? '。付款申请单已保存。' : '。已取消保存，可在采购订单详情补存。'
      } catch (reason) {
        message += '。Excel 未保存：' + (reason instanceof Error ? reason.message : '请检查保存路径') + '。可在采购订单详情补存。'
      }
    }
    visible.value = false
    emit('done', message)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '保存失败'
    formElement.value?.$el?.scrollTo?.({ top: 0 })
    formElement.value?.$el?.parentElement?.scrollTo?.({ top: 0 })
  } finally {
    preparing.value = false
  }
}
</script>

<template>
  <ElDialog
    v-model="visible"
    :title="revising ? '修改并重提采购单' : title[mode]"
    :width="mode === 'create' ? 'min(1060px, 84vw)' : mode === 'receive' ? 'min(680px, calc(100% - 32px))' : (mode === 'upload_contract' || mode === 'apply_payment') ? 'min(660px, calc(100% - 32px))' : 'min(590px, calc(100% - 32px))'"
    :class="['review-action-dialog', { 'po-create-dialog': styledDialog }]"
    top="4vh"
    append-to-body
    :show-close="!styledDialog && !(review.saving || preparing)"
    :close-on-click-modal="false"
    :close-on-press-escape="!(review.saving || preparing)"
  >
    <template v-if="styledDialog" #header>
      <div class="po-dialog-header">
        <div class="po-dialog-brand">
          <span class="po-dialog-icon" aria-hidden="true">
            <TraceIcon :name="mode === 'upload_contract' ? 'upload' : mode === 'apply_payment' ? 'payment' : mode === 'receive' ? (direct ? 'truck' : 'warehouse') : 'document'" :size="20" />
          </span>
          <div class="po-dialog-titles">
            <h2>{{ mode === 'upload_contract' ? '上传采购合同' : mode === 'apply_payment' ? '创建付款单' : mode === 'receive' ? '交付登记' : (revising ? '修改并重提采购单' : '创建供应商采购单') }}</h2>
            <p>{{ mode === 'upload_contract' ? '核对采购订单信息并上传采购合同附件，保存后即可发起付款申请' : mode === 'apply_payment' ? '核对采购订单与合同信息，填写供应商收款账户及摘要后提交审批' : mode === 'receive' ? (direct ? '选择已付款采购单与商品，登记供应商直发客户的发货及物流信息' : '选择已付款采购单与商品，登记到货验收及入库信息') : '填写采购信息，确认后提交采购审核' }}</p>
          </div>
        </div>
        <button
          v-if="!(review.saving || preparing)"
          type="button"
          class="po-dialog-close"
          aria-label="关闭弹框"
          title="关闭"
          @click="visible = false"
        >
          <TraceIcon name="close" :size="18" />
        </button>
      </div>
    </template>

    <ElForm ref="formElement" label-position="top" :disabled="review.saving || preparing" @submit.prevent="save">
      <ElAlert v-if="error" :title="error" type="error" :closable="false" class="po-top-alert" />
      <template v-if="mode === 'create'">
        <ElAlert v-if="revising" title="修改采购信息后将重新提交采购审核。若更换供应商，原供应商合同附件将失效；原付款申请也将失效。" type="info" :closable="false" class="po-top-alert" />
        <ElAlert v-if="notice" :title="notice" type="info" :closable="false" class="po-top-alert" />

        <!-- 一、基本信息区域 -->
        <section class="po-section" aria-label="基本信息">
          <header class="po-section-head">
            <div class="po-section-title">
              <span class="po-section-accent" aria-hidden="true" />
              <span class="po-section-icon"><TraceIcon name="supplier" :size="17" /></span>
              <h3>基本信息</h3>
            </div>
          </header>

          <div class="po-basic-grid">
            <ElFormItem class="po-field-item">
              <template #label>供应商 <span class="po-required-star">*</span></template>
              <ElSelect
                :model-value="form.supplier"
                filterable
                :loading="suppliersLoading"
                placeholder="选择供应商"
                no-data-text="请先在「供应商管理」新增供应商"
                @change="changeSupplier"
              >
                <ElOption
                  v-for="supplier in supplierOptions"
                  :key="supplier.id"
                  :value="supplier.id"
                  :label="supplier.name + (matchedCount(supplier) ? ' · 常供匹配 ' + matchedCount(supplier) + ' 项' : '')"
                />
              </ElSelect>
            </ElFormItem>

            <ElFormItem label="采购员简称" class="po-field-item">
              <ElInput v-model="buyerCode" :disabled="revising" maxlength="10" placeholder="如 QL" />
            </ElFormItem>

            <ElFormItem label="币种" class="po-field-item">
              <ElSelect :model-value="form.currency" @change="changeCurrency">
                <ElOption value="CNY" label="CNY" />
                <ElOption value="USD" label="USD" />
              </ElSelect>
            </ElFormItem>
          </div>

          <div v-if="selectedSupplier" class="po-supplier-strip">
            <span class="po-supplier-pin"><TraceIcon name="location" :size="15" /></span>
            <span class="po-supplier-text">
              地址：{{ selectedSupplier.address || '—' }}
              <span class="po-supplier-sep">·</span>
              联系人：{{ selectedSupplier.contact || '—' }}
              <span class="po-supplier-sep">·</span>
              电话：{{ selectedSupplier.phone || '—' }}
            </span>
          </div>

          <SupplierQuotePanel
            v-if="review.persistent && visible && !revising"
            :products="quotedProducts"
            :supplier-id="form.supplier"
            :currency="form.currency"
            @apply="applyQuote"
          />
        </section>

        <!-- 二、采购商品区域 -->
        <section class="po-section" aria-label="采购商品">
          <header class="po-section-head">
            <div class="po-section-title">
              <span class="po-section-accent" aria-hidden="true" />
              <span class="po-section-icon"><TraceIcon name="package" :size="17" /></span>
              <h3>采购商品</h3>
              <span class="po-count-badge">{{ purchaseLines.length }} 项</span>
            </div>
            <span class="po-section-hint">按销售需求选择商品</span>
          </header>

          <div class="po-lines-stack">
            <article v-for="(line, index) in purchaseLines" :key="index" class="po-line-card">
              <header class="po-line-card-head">
                <strong>商品 {{ index + 1 }}</strong>
                <button
                  type="button"
                  class="po-line-remove"
                  :disabled="review.saving || preparing"
                  @click="purchaseLines.splice(index, 1)"
                >
                  <TraceIcon name="trash" :size="14" />
                  <span>移除</span>
                </button>
              </header>

              <div class="po-line-card-body">
                <!-- 商品选择（左标签 + 右搜索下拉） -->
                <div class="po-demand-row">
                  <label class="po-demand-label">
                    需求商品 / 销售 PI 号 <span class="po-required-star">*</span>
                  </label>
                  <div class="po-demand-control">
                    <ElSelect
                      :model-value="line.demandLine ? keyFor(line) : ''"
                      filterable
                      placeholder="搜索销售 PI 号或型号"
                      @change="key => changeLine(line, key)"
                    >
                      <template #prefix>
                        <TraceIcon name="search" :size="15" />
                      </template>
                      <ElOption
                        v-for="option in demandOptions"
                        :key="option.key"
                        :value="option.key"
                        :disabled="option.key !== keyFor(line) && availableToAllocate(option.key, line) <= 0"
                        :label="option.orderNo + ' · ' + option.model + ' · 可采购 ' + availableToAllocate(option.key, line) + ' ' + option.unit"
                      />
                    </ElSelect>
                  </div>
                </div>

                <div v-if="demandFor(line) || available(line)?.available != null" class="po-demand-meta">
                  <span v-if="demandFor(line)">
                    {{ demandFor(line)?.name }} · {{ demandFor(line)?.brand || '品牌未填写' }}
                    · 单位 {{ demandFor(line)?.unit }} · 要求交期 {{ demandFor(line)?.deliveryDate || '—' }}
                  </span>
                  <span v-if="available(line)?.available != null" class="po-supply-hint">
                    供应商可供参考 {{ available(line)?.available }}（{{ available(line)?.updatedAt || '日期未填' }}）
                    <ElButton
                      v-if="suggestedQuantity(line) > 0"
                      link
                      type="primary"
                      @click="fillQuantity(line, suggestedQuantity(line))"
                    >按可供量填入</ElButton>
                  </span>
                </div>

                <!-- 五列横向录入字段 -->
                <div class="po-line-fields-grid">
                  <ElFormItem label="采购数量" class="po-field-item">
                    <ElInputNumber
                      :model-value="line.quantity || undefined"
                      :min="1"
                      :max="Math.max(1, salesLimit(line))"
                      :disabled="salesLimit(line) < 1"
                      :precision="0"
                      @update:model-value="value => fillQuantity(line, value)"
                    />
                    <small class="po-limit-hint">本行最多可采购 {{ salesLimit(line) }} {{ demandFor(line)?.unit }}</small>
                  </ElFormItem>

                  <ElFormItem
                    :label="(line.includedTax === true ? '含税单价' : line.includedTax === false ? '未税单价' : '采购单价') + ` (${form.currency})`"
                    class="po-field-item"
                  >
                    <ElInputNumber v-model="line.unitPrice" :min="0" :step="0.01" :precision="2" />
                  </ElFormItem>

                  <ElFormItem class="po-field-item">
                    <template #label>是否含税 <span class="po-required-star">*</span></template>
                    <ElSelect v-model="line.includedTax" placeholder="请选择">
                      <ElOption label="是" :value="true" />
                      <ElOption label="否" :value="false" />
                    </ElSelect>
                  </ElFormItem>

                  <ElFormItem label="是否紧急" class="po-field-item">
                    <ElSelect v-model="line.urgent">
                      <ElOption label="否" :value="false" />
                      <ElOption label="是" :value="true" />
                    </ElSelect>
                  </ElFormItem>

                  <ElFormItem label="预计到货时间" class="po-field-item">
                    <ElInput v-model="line.arrivalDate" type="date" />
                  </ElFormItem>
                </div>

                <ElFormItem v-if="line.includedTax === true" label="税率（%）" class="po-field-item po-tax-rate">
                  <ElInputNumber v-model="line.taxRate" :min="0" :precision="2" :controls="false" placeholder="输入供应商确认的税率" />
                </ElFormItem>

                <p
                  v-if="line.arrivalDate && demandFor(line)?.deliveryDate && line.arrivalDate > (demandFor(line)?.deliveryDate || '')"
                  class="po-late-warn"
                >预计到货晚于销售要求交期，请核对。</p>

                <!-- 商品备注单独一行 -->
                <ElFormItem label="备注" class="po-field-item po-note-item">
                  <ElInput
                    v-model="line.note"
                    maxlength="150"
                    show-word-limit
                    placeholder="填写商品采购说明（选填）"
                  />
                </ElFormItem>

                <!-- 商品小计（底部右对齐） -->
                <div class="po-line-subtotal">
                  <span v-if="line.includedTax === true" class="po-line-net">
                    未税金额 {{ displayMoney(netMinor(line)) }}
                  </span>
                  <span class="po-line-subtotal-label">
                    {{ line.includedTax === true ? '含税小计' : line.includedTax === false ? '未税小计' : '商品小计' }}
                  </span>
                  <strong class="po-line-subtotal-val">{{ displayMoney(grossMinor(line)) }}</strong>
                </div>
              </div>
            </article>
          </div>

          <button
            type="button"
            class="po-add-line-btn"
            :disabled="!canAddLine || review.saving || preparing"
            @click="addLine()"
          >
            <TraceIcon name="plus" :size="15" />
            <span>添加商品行</span>
          </button>
        </section>

        <!-- 三、其他信息区域 -->
        <section class="po-section po-section-other" aria-label="其他信息">
          <header class="po-section-head">
            <div class="po-section-title">
              <span class="po-section-accent" aria-hidden="true" />
              <span class="po-section-icon"><TraceIcon name="calendar" :size="17" /></span>
              <h3>其他信息</h3>
            </div>
          </header>

          <div class="po-other-grid is-single-col">
            <ElFormItem label="采购日期" class="po-field-item">
              <ElInput v-model="form.date" type="date" :disabled="revising" />
            </ElFormItem>
          </div>
        </section>
      </template>
      <template v-else-if="mode === 'upload_contract'">
        <!-- 一、采购单信息 -->
        <section class="po-section" aria-label="采购单信息">
          <header class="po-section-head">
            <div class="po-section-title">
              <span class="po-section-accent" aria-hidden="true" />
              <span class="po-section-icon"><TraceIcon name="document" :size="17" /></span>
              <h3>采购单信息</h3>
            </div>
            <span
              class="po-contract-status-badge"
              :class="list?.purchaseReview?.status === 'approved' ? 'is-approved' : 'is-pending'"
            >
              <TraceIcon :name="list?.purchaseReview?.status === 'approved' ? 'check' : 'alert'" :size="13" />
              <span>{{ list?.purchaseReview?.status === 'approved' ? '审核已通过' : '待审核' }}</span>
            </span>
          </header>

          <dl class="payment-request po-contract-meta-card">
            <div class="po-contract-meta-item">
              <dt>采购订单编号</dt>
              <dd class="is-mono">{{ form.purchase || '—' }}</dd>
            </div>
            <div class="po-contract-meta-item">
              <dt>采购员</dt>
              <dd>{{ procurementPerson(list?.buyerCode) }}</dd>
            </div>
            <div class="po-contract-meta-item">
              <dt>合同金额</dt>
              <dd class="is-amount">{{ payable }}</dd>
            </div>
            <div class="po-contract-meta-item">
              <dt>采购审核状态</dt>
              <dd>{{ list?.purchaseReview?.status === 'approved' ? '已通过' : '待审核' }}</dd>
            </div>
            <div class="po-contract-meta-item is-full">
              <dt>供应商名称</dt>
              <dd>{{ list?.supplier || '—' }}</dd>
            </div>
          </dl>
        </section>

        <!-- 二、采购合同附件 -->
        <section class="po-section" aria-label="采购合同附件">
          <header class="po-section-head">
            <div class="po-section-title">
              <span class="po-section-accent" aria-hidden="true" />
              <span class="po-section-icon"><TraceIcon name="paperclip" :size="17" /></span>
              <h3>采购合同附件</h3>
              <span class="po-count-badge">{{ retainedAttachments.length + attachments.length }} / 5 份</span>
            </div>
            <span class="po-section-hint">支持 PDF、Word、Excel 或图片格式</span>
          </header>

          <ElFormItem label="采购合同附件" required class="po-field-item po-attachment-item">
            <template #label>采购合同附件 <span class="po-required-star">*</span></template>
            <div class="po-attachment-col" aria-label="采购合同附件">
              <input ref="attachmentInput" type="file" multiple :accept="attachmentTypes" hidden @change="pickAttachments" />
              <div
                class="po-upload-dropzone po-contract-dropzone"
                :class="{ 'is-dragging': isDraggingAttachment }"
                role="button"
                tabindex="0"
                @click="attachmentInput?.click()"
                @keydown.enter.prevent="attachmentInput?.click()"
                @keydown.space.prevent="attachmentInput?.click()"
                @dragover.prevent="isDraggingAttachment = true"
                @dragleave.prevent="isDraggingAttachment = false"
                @drop.prevent="dropAttachments"
              >
                <span class="po-contract-upload-badge" aria-hidden="true">
                  <TraceIcon name="upload" :size="20" />
                </span>
                <div class="po-contract-upload-copy">
                  <div class="po-upload-main">
                    <span>点击上传采购合同，或拖拽文件到此处</span>
                  </div>
                  <span class="po-upload-limit">支持 PDF / Word / Excel / 图片 · 最多 5 个文件，单个 ≤ 5 MB，合计 ≤ 6 MB</span>
                </div>
              </div>
              <p v-if="attachmentError" class="po-attachment-error" role="alert">{{ attachmentError }}</p>
              <div v-if="retainedAttachments.length" class="po-attachment-group">
                <div class="po-attachment-group-title">已保存合同附件（{{ retainedAttachments.length }}）</div>
                <AttachmentList :files="retainedAttachments">
                  <template #default="{ index }">
                    <ElButton link type="primary" @click="previewSavedAttachment(retainedAttachments[index]!.id, retainedAttachments[index]!.name)">预览</ElButton>
                    <ElButton link type="danger" @click="removedAttachmentIds.push(retainedAttachments[index]!.id)">移除已传合同</ElButton>
                  </template>
                </AttachmentList>
              </div>
              <div v-if="attachments.length" class="po-attachment-group">
                <div class="po-attachment-group-title">本次待上传（{{ attachments.length }}）</div>
                <AttachmentList :files="attachments">
                  <template #default="{ index }">
                    <ElButton link type="primary" @click="previewFile(attachments[index]!)">预览</ElButton>
                    <ElButton link type="danger" :aria-label="'移除附件 ' + attachments[index]?.name" @click="attachments.splice(index, 1)">移除</ElButton>
                  </template>
                </AttachmentList>
              </div>
            </div>
          </ElFormItem>
        </section>
      </template>
      <template v-else-if="mode === 'apply_payment'">
        <ElAlert v-if="!list?.attachments?.length"
          title="请先在采购订单列表点击「上传合同」上传采购合同附件，再提交付款申请。"
          type="warning" :closable="false" class="po-top-alert" />

        <!-- 一、采购单信息 -->
        <section class="po-section" aria-label="采购单信息">
          <header class="po-section-head">
            <div class="po-section-title">
              <span class="po-section-accent" aria-hidden="true" />
              <span class="po-section-icon"><TraceIcon name="document" :size="17" /></span>
              <h3>采购单信息</h3>
            </div>
            <span
              class="po-contract-status-badge"
              :class="list?.attachments?.length ? 'is-approved' : 'is-pending'"
            >
              <TraceIcon :name="list?.attachments?.length ? 'check' : 'alert'" :size="13" />
              <span>{{ list?.attachments?.length ? '合同已上传' : '待上传合同' }}</span>
            </span>
          </header>

          <dl class="payment-request po-contract-meta-card">
            <div class="po-contract-meta-item">
              <dt>采购订单编号</dt>
              <dd class="is-mono">{{ form.purchase || '—' }}</dd>
            </div>
            <div class="po-contract-meta-item">
              <dt>采购员</dt>
              <dd>{{ procurementPerson(list?.buyerCode) }}</dd>
            </div>
            <div class="po-contract-meta-item">
              <dt>供应商名称</dt>
              <dd>{{ list?.supplier || '—' }}</dd>
            </div>
            <div class="po-contract-meta-item">
              <dt>合同金额</dt>
              <dd class="is-amount">{{ payable }}</dd>
            </div>
            <div class="po-contract-meta-item">
              <dt>付款比例</dt>
              <dd class="is-mono">100%</dd>
            </div>
            <div class="po-contract-meta-item">
              <dt>付款金额</dt>
              <dd class="is-amount">{{ payable }}</dd>
            </div>
            <div class="po-contract-meta-item is-full">
              <dt>采购合同附件</dt>
              <dd>
                <template v-if="list?.attachments?.length">{{ list.attachments.map(file => file.name).join('、') }}</template>
                <template v-else>暂无附件</template>
              </dd>
            </div>
          </dl>
        </section>

        <!-- 二、付款申请信息 -->
        <section class="po-section" aria-label="付款申请信息">
          <header class="po-section-head">
            <div class="po-section-title">
              <span class="po-section-accent" aria-hidden="true" />
              <span class="po-section-icon"><TraceIcon name="payment" :size="17" /></span>
              <h3>付款申请信息</h3>
            </div>
            <span class="po-section-hint">请填写供应商收款账户与付款事由</span>
          </header>

          <div class="po-payment-fields">
            <ElFormItem label="供应商开户行名称" required class="po-field-item po-required-item">
              <template #label>供应商开户行名称 <span class="po-required-star">*</span></template>
              <ElInput v-model="form.supplierBank" maxlength="124" autocomplete="off" placeholder="请输入供应商收款开户行名称" />
            </ElFormItem>
            <ElFormItem label="供应商银行账号" required class="po-field-item po-required-item">
              <template #label>供应商银行账号 <span class="po-required-star">*</span></template>
              <ElInput v-model="form.supplierAccount" maxlength="72" autocomplete="off" placeholder="请输入供应商收款账号" />
            </ElFormItem>
            <ElFormItem label="付款方式" required class="po-field-item po-required-item">
              <template #label>付款方式 <span class="po-required-star">*</span></template>
              <ElSelect v-model="form.requestedMethod" placeholder="请选择付款方式" aria-label="付款方式">
                <ElOption v-for="method in ['电汇', '支票', '其他']" :key="method" :value="method" :label="method" />
              </ElSelect>
            </ElFormItem>
            <ElFormItem label="付款摘要" required class="po-field-item po-required-item">
              <template #label>付款摘要 <span class="po-required-star">*</span></template>
              <ElInput v-model="form.reason" maxlength="300" placeholder="请输入付款摘要说明" />
            </ElFormItem>
            <ElFormItem label="银行备注" class="po-field-item">
              <ElInput v-model="form.bankMemo" maxlength="300" placeholder="填写银行转账附言或备注（选填）" />
            </ElFormItem>
          </div>
        </section>
      </template>
      <template v-else-if="approvalMode">
        <dl class="payment-request">
          <div><dt>采购订单编号</dt><dd>{{ form.purchase }}</dd></div>
          <div><dt>采购员</dt><dd>{{ procurementPerson(list?.buyerCode) }}</dd></div>
          <div><dt>供应商名称</dt><dd>{{ list?.supplier || '—' }}</dd></div>
          <div><dt>合同金额</dt><dd>{{ payable }}</dd></div>
          <div><dt>付款比例</dt><dd>100%</dd></div>
          <div><dt>付款金额</dt><dd>{{ payable }}</dd></div>
          <div><dt>采购合同附件</dt><dd>
            <template v-if="list?.attachments?.length">{{ list.attachments.map(file => file.name).join('、') }}</template>
            <template v-else>暂无附件</template>
          </dd></div>
          <div><dt>申请人</dt><dd>{{ procurementPerson(paymentDetails?.applicant) }}</dd></div>
          <div><dt>供应商开户行及账号</dt><dd>{{ paymentDetails?.supplierBankAccount || '—' }}</dd></div>
          <div v-if="paymentDetails?.payerBankAccount"><dt>我司付款开户行及账号</dt><dd>{{ paymentDetails?.payerBankAccount || '—' }}</dd></div>
          <div><dt>付款摘要</dt><dd>{{ paymentDetails?.note || '—' }}</dd></div>
          <div><dt>银行备注</dt><dd>{{ paymentDetails?.bankMemo || '—' }}</dd></div>
        </dl>
        <ElFormItem :label="mode === 'reject_payment' ? '驳回原因' : '审批意见'" :required="mode === 'reject_payment'">
          <ElInput v-model="form.reason" type="textarea" :rows="3" maxlength="300" />
        </ElFormItem>
      </template>
      <template v-else-if="mode === 'pay'">
        <p>采购单 {{ form.purchase }} · 应付全款 {{ payable }}</p>
        <dl v-if="paymentDetails" class="payment-request">
          <div><dt>供应商开户行及账号</dt><dd>{{ paymentDetails.supplierBankAccount || '—' }}</dd></div>
          <div v-if="paymentDetails?.payerBankAccount"><dt>我司付款开户行及账号</dt><dd>{{ paymentDetails.payerBankAccount || '—' }}</dd></div>
          <div><dt>付款摘要</dt><dd>{{ paymentDetails.note || '—' }}</dd></div>
          <div><dt>银行备注</dt><dd>{{ paymentDetails.bankMemo || '—' }}</dd></div>
        </dl>
        <ElFormItem label="付款方式"><ElInput v-model="form.method" maxlength="30" /></ElFormItem>
        <ElFormItem label="凭证编号"><ElInput v-model="form.voucher" maxlength="60" /></ElFormItem>
      </template>
      <template v-else-if="mode === 'receive'">
        <!-- 一、交付来源 -->
        <section class="po-section" aria-label="交付来源">
          <header class="po-section-head">
            <div class="po-section-title">
              <span class="po-section-accent" aria-hidden="true" />
              <span class="po-section-icon"><TraceIcon name="package" :size="17" /></span>
              <h3>交付来源</h3>
            </div>
            <span class="po-contract-status-badge is-approved">
              <TraceIcon :name="direct ? 'truck' : 'warehouse'" :size="13" />
              <span>{{ direct ? '供应商直发客户' : '发到我司仓库' }}</span>
            </span>
          </header>

          <div v-if="review.persistent" class="po-route-picker" role="radiogroup" aria-label="交付方式">
            <button
              type="button"
              role="radio"
              :aria-checked="!direct"
              class="po-route-card"
              :class="{ 'is-selected': !direct }"
              :disabled="review.saving || preparing"
              @click="selectDeliveryRoute('warehouse')"
            >
              <span class="po-route-icon"><TraceIcon name="warehouse" :size="18" /></span>
              <span class="po-route-copy">
                <strong>发到我司仓库</strong>
                <small>到货质检后登记入库批次</small>
              </span>
            </button>
            <button
              type="button"
              role="radio"
              :aria-checked="direct"
              class="po-route-card"
              :class="{ 'is-selected': direct }"
              :disabled="review.saving || preparing"
              @click="selectDeliveryRoute('direct')"
            >
              <span class="po-route-icon"><TraceIcon name="truck" :size="18" /></span>
              <span class="po-route-copy">
                <strong>供应商直发客户</strong>
                <small>由供应商直接发货并录入运单</small>
              </span>
            </button>
          </div>

          <div class="po-payment-fields">
            <ElFormItem label="供应商采购单" class="po-field-item">
              <ElSelect v-model="form.purchase" placeholder="选择已付全款的采购单" filterable @change="changePurchase">
                <ElOption v-for="entry in paidPurchases" :key="entry.id" :value="entry.id" :label="entry.id + ' · ' + entry.supplier" />
              </ElSelect>
            </ElFormItem>
            <ElFormItem label="采购商品" class="po-field-item">
              <ElSelect v-model="form.line" :placeholder="direct ? '选择可直发商品' : '选择待入库商品'" filterable @change="resetDeliveryCounts">
                <ElOption v-for="line in receivingLines" :key="line.id" :value="line.id"
                  :label="[line.orderNo, direct ? line.customer : '', line.model, (direct ? '可直发 ' : '待入库 ') + line.remaining + ' ' + line.unit].filter(Boolean).join(' · ')" />
              </ElSelect>
            </ElFormItem>
          </div>

          <div v-if="chosenReceiptLine" class="po-supplier-strip">
            <span class="po-supplier-pin"><TraceIcon name="clipboard" :size="15" /></span>
            <span class="po-supplier-text">
              销售单号：{{ chosenReceiptLine.orderNo }}
              <template v-if="direct && chosenReceiptLine.customer">
                <span class="po-supplier-sep">·</span>
                客户：{{ chosenReceiptLine.customer }}
              </template>
              <span class="po-supplier-sep">·</span>
              型号：{{ chosenReceiptLine.model }}
              <span class="po-supplier-sep">·</span>
              {{ direct ? '可直发余量' : '待入库余量' }}：<strong>{{ chosenReceiptLine.remaining }} {{ chosenReceiptLine.unit }}</strong>
            </span>
          </div>
        </section>

        <!-- 二、交付明细 -->
        <section class="po-section" :aria-label="direct ? '直发物流信息' : '到货验收与入库信息'">
          <header class="po-section-head">
            <div class="po-section-title">
              <span class="po-section-accent" aria-hidden="true" />
              <span class="po-section-icon"><TraceIcon :name="direct ? 'truck' : 'warehouse'" :size="17" /></span>
              <h3>{{ direct ? '直发物流信息' : '到货验收与入库信息' }}</h3>
            </div>
            <span class="po-section-hint">{{ direct ? '填写发货数量、日期与物流单号' : '填写到货合格数、入库仓库与到货日期' }}</span>
          </header>

          <template v-if="direct">
            <div class="po-receive-grid">
              <ElFormItem label="本次直发数量" required class="po-field-item po-required-item">
                <template #label>本次直发数量 <span class="po-required-star">*</span></template>
                <ElInputNumber v-model="form.quantity" :min="1" :max="chosenReceiptLine?.remaining ?? 1" :precision="0" />
              </ElFormItem>
              <ElFormItem label="发货日期" required class="po-field-item po-required-item">
                <template #label>发货日期 <span class="po-required-star">*</span></template>
                <ElInput v-model="form.date" type="date" :min="list?.paidAt" />
              </ElFormItem>
            </div>
            <ElFormItem label="物流公司及运单号" required class="po-field-item po-required-item po-receive-tracking">
              <template #label>物流公司及运单号 <span class="po-required-star">*</span></template>
              <ElInput v-model="form.trackingNo" maxlength="128" placeholder="请输入物流公司名称及运单号" />
            </ElFormItem>
          </template>
          <template v-else>
            <div class="po-receive-grid">
              <ElFormItem label="到货数量" class="po-field-item">
                <ElInputNumber v-model="form.arrived" :min="1" :max="chosenReceiptLine?.remaining ?? 1" :precision="0" @change="form.accepted = Math.min(form.accepted, form.arrived)" />
              </ElFormItem>
              <ElFormItem label="合格数量" class="po-field-item">
                <ElInputNumber v-model="form.accepted" :min="0" :max="form.arrived" :precision="0" />
              </ElFormItem>
            </div>
            <div class="po-rejected-strip" :class="{ 'has-rejected': form.arrived > form.accepted }">
              <TraceIcon :name="form.arrived > form.accepted ? 'alert' : 'check'" :size="15" />
              <span>不合格数量：<strong>{{ Math.max(0, form.arrived - form.accepted) }}</strong> {{ chosenReceiptLine?.unit || '' }}</span>
            </div>
            <div class="po-receive-meta-grid">
              <ElFormItem label="入库仓库" class="po-field-item">
                <ElInput v-model="form.warehouse" maxlength="30" placeholder="如 杭州仓" />
              </ElFormItem>
              <ElFormItem label="验收人" class="po-field-item">
                <ElInput v-model="form.receiver" maxlength="30" placeholder="请输入验收人（选填）" />
              </ElFormItem>
              <ElFormItem label="到货日期" required class="po-field-item po-required-item">
                <template #label>到货日期 <span class="po-required-star">*</span></template>
                <ElInput v-model="form.date" type="date" :min="list?.paidAt" />
              </ElFormItem>
            </div>
          </template>
        </section>

        <!-- 三、交付凭证照片 -->
        <section class="po-section" aria-label="交付凭证照片">
          <header class="po-section-head">
            <div class="po-section-title">
              <span class="po-section-accent" aria-hidden="true" />
              <span class="po-section-icon"><TraceIcon name="upload" :size="17" /></span>
              <h3>交付凭证照片</h3>
              <span class="po-required-star">*</span>
            </div>
            <span class="po-section-hint">{{ direct ? '请上传发货现场或物流运单照片' : '请上传到货实物或入库验收照片' }}</span>
          </header>

          <input ref="deliveryPhotoInput" type="file" :accept="photoTypes" hidden @change="pickDeliveryPhoto" />
          <div
            v-if="!deliveryPhoto"
            class="po-upload-dropzone po-contract-dropzone"
            :class="{ 'is-dragging': isDraggingPhoto }"
            role="button"
            tabindex="0"
            @click="deliveryPhotoInput?.click()"
            @keydown.enter.prevent="deliveryPhotoInput?.click()"
            @keydown.space.prevent="deliveryPhotoInput?.click()"
            @dragover.prevent="isDraggingPhoto = true"
            @dragleave.prevent="isDraggingPhoto = false"
            @drop.prevent="dropDeliveryPhoto"
          >
            <span class="po-contract-upload-badge" aria-hidden="true">
              <TraceIcon name="upload" :size="20" />
            </span>
            <div class="po-contract-upload-copy">
              <div class="po-upload-main">
                <span>点击上传交付凭证照片，或拖拽图片到此处</span>
              </div>
              <span class="po-upload-limit">支持 PNG / JPG / JPEG 图片 · 单张 ≤ 5 MB</span>
            </div>
          </div>
          <div v-else class="po-photo-preview-card">
            <img :src="deliveryPhotoUrl" :alt="deliveryPhoto.name" class="po-photo-thumb" @click="previewFile(deliveryPhoto)" />
            <div class="po-photo-info">
              <strong class="po-photo-name" :title="deliveryPhoto.name">{{ deliveryPhoto.name }}</strong>
              <span class="po-photo-size">{{ Math.max(1, Math.round(deliveryPhoto.size / 1024)) }} KB</span>
            </div>
            <div class="po-photo-actions">
              <ElButton link type="primary" @click="previewFile(deliveryPhoto)">预览</ElButton>
              <ElButton link type="primary" @click="deliveryPhotoInput?.click()">更换</ElButton>
              <ElButton link type="danger" @click="setDeliveryPhoto(null)">移除</ElButton>
            </div>
          </div>
          <p v-if="deliveryPhotoError" class="po-attachment-error" role="alert">{{ deliveryPhotoError }}</p>
        </section>
      </template>
      <template v-else-if="mode === 'sign_direct'">
        <p>{{ directBatch?.id }} · {{ directBatch?.orderNo }} · {{ directBatch?.trackingNo }}</p>
        <p>发货日期 {{ directBatch?.date }} · 待签收 {{ signable }}</p>
        <div class="review-form-row">
          <ElFormItem label="本次签收数量" required>
            <ElInputNumber v-model="form.quantity" :min="1" :max="Math.max(1, signable)" :precision="0" />
          </ElFormItem>
          <ElFormItem label="签收人" required><ElInput v-model="form.signer" maxlength="30" /></ElFormItem>
        </div>
      </template>
      <template v-else-if="mode === 'ship'">
        <p>销售订单 {{ orderNo }}</p>
        <ElFormItem label="出库商品">
          <ElSelect v-model="form.line" @change="form.quantity = 1">
            <ElOption v-for="line in shippingLines" :key="line.id" :value="line.id"
              :label="line.model + ' · 可出库 ' + line.remaining + ' ' + line.unit" />
          </ElSelect>
        </ElFormItem>
        <div class="review-form-row">
          <ElFormItem label="出库数量">
            <ElInputNumber v-model="form.quantity" :min="1" :max="chosenShippingLine?.remaining ?? 1" :precision="0" />
          </ElFormItem>
          <ElFormItem label="出库凭证编号"><ElInput v-model="form.reference" maxlength="64" /></ElFormItem>
        </div>
      </template>
      <template v-else-if="mode === 'reduce'">
        <p>采购单 {{ form.purchase }}</p>
        <ElFormItem label="采购商品">
          <ElSelect v-model="form.line" @change="form.quantity = 1">
            <ElOption v-for="line in reducibleLines" :key="line.id" :value="line.id"
              :label="[line.orderNo, line.model, '可减少 ' + line.quantity].filter(Boolean).join(' · ')" />
          </ElSelect>
        </ElFormItem>
        <ElFormItem label="减少数量"><ElInputNumber v-model="form.quantity" :min="1" :max="Math.max(1, reductionLimit)" :precision="0" /></ElFormItem>
        <ElFormItem label="原因"><ElInput v-model="form.reason" maxlength="150" /></ElFormItem>
      </template>
      <template v-else>
        <p>批次 {{ receiptNo }} · 待归档 {{ archivable }}</p>
        <ElFormItem label="本次归档数量"><ElInputNumber v-model="form.quantity" :min="1" :max="Math.max(1, archivable)" :precision="0" /></ElFormItem>
      </template>
      <ElFormItem v-if="mode !== 'create' && mode !== 'upload_contract' && mode !== 'receive' && !requestMode && mode !== 'archive' && mode !== 'reduce'" :label="mode === 'pay' ? '付款日期' : mode === 'sign_direct' ? '签收日期' : mode === 'ship' ? '出库日期' : '采购日期'">
        <ElInput v-model="form.date" type="date" :min="mode === 'sign_direct' ? directBatch?.date : undefined" :disabled="revising" />
      </ElFormItem>
    </ElForm>
    <template #footer>
      <div v-if="styledDialog" class="po-dialog-footer">
        <div v-if="mode === 'create'" class="po-footer-summary">
          <span class="po-footer-icon"><TraceIcon name="coins" :size="18" /></span>
          <span class="po-footer-label">{{ hasTaxIncludedLines ? '含税合计' : '采购合计' }} · {{ purchaseLines.length }} 项商品</span>
          <span class="po-footer-divider" aria-hidden="true" />
          <span v-if="hasTaxIncludedLines" class="po-footer-net">未税合计 {{ displayMoney(purchaseNetTotal) }}</span>
          <strong class="po-footer-total">{{ displayMoney(purchaseTotal) }}</strong>
        </div>
        <div v-else-if="mode === 'upload_contract'" class="po-footer-summary">
          <span class="po-footer-icon"><TraceIcon name="paperclip" :size="18" /></span>
          <span class="po-footer-label">合同附件 · 已选 {{ retainedAttachments.length + attachments.length }} / 5 份</span>
          <span class="po-footer-divider" aria-hidden="true" />
          <span class="po-footer-net">合同金额</span>
          <strong class="po-footer-total is-compact">{{ payable }}</strong>
        </div>
        <div v-else-if="mode === 'receive'" class="po-footer-summary">
          <span class="po-footer-icon"><TraceIcon :name="direct ? 'truck' : 'warehouse'" :size="18" /></span>
          <template v-if="direct">
            <span class="po-footer-label">供应商直发</span>
            <span class="po-footer-divider" aria-hidden="true" />
            <span class="po-footer-net">本次直发</span>
            <strong class="po-footer-total is-compact">{{ form.quantity }} {{ chosenReceiptLine?.unit || '' }}</strong>
          </template>
          <template v-else>
            <span class="po-footer-label">仓库到货 · 合格 {{ form.accepted }} / {{ form.arrived }}</span>
            <span class="po-footer-divider" aria-hidden="true" />
            <span class="po-footer-net">不合格 {{ Math.max(0, form.arrived - form.accepted) }}</span>
          </template>
        </div>
        <div v-else class="po-footer-summary">
          <span class="po-footer-icon"><TraceIcon name="coins" :size="18" /></span>
          <span class="po-footer-label">本次申请付款 · 比例 100%</span>
          <span class="po-footer-divider" aria-hidden="true" />
          <span class="po-footer-net">付款金额</span>
          <strong class="po-footer-total is-compact">{{ payable }}</strong>
        </div>
        <div class="po-footer-actions">
          <button
            type="button"
            class="po-btn-cancel"
            :disabled="review.saving || preparing"
            @click="visible = false"
          >取消</button>
          <ElButton
            type="primary"
            class="po-btn-submit"
            :loading="review.saving || preparing"
            :disabled="unavailable || !review.ready"
            @click="save"
          >{{ mode === 'upload_contract' ? '保存合同' : mode === 'apply_payment' ? '提交审批' : mode === 'receive' ? '确认登记' : (revising ? '重新提交审核' : '提交采购审核') }}</ElButton>
        </div>
      </div>
      <template v-else>
        <ElButton :disabled="review.saving || preparing" @click="visible = false">取消</ElButton>
        <ElButton type="primary" :loading="review.saving || preparing" :disabled="unavailable || !review.ready" @click="save">{{ mode === 'approve_payment' ? '确认通过' : mode === 'reject_payment' ? '确认驳回' : '保存' }}</ElButton>
      </template>
    </template>
  </ElDialog>
  <AttachmentPreviewDialog v-model="previewOpen" :name="previewName" :load="previewLoader" />
</template>

<style scoped>
.payment-request { display: grid; gap: 8px; margin: 0 0 14px; }
.payment-request > div { display: grid; grid-template-columns: 11em minmax(0, 1fr); gap: 8px; }
.payment-request dt { color: #62737e; }
.payment-request dd { margin: 0; overflow-wrap: anywhere; }
.review-form-row { display: flex; flex-wrap: wrap; gap: 0 12px; }
.review-form-row .el-form-item { flex: 1 1 120px; min-width: 0; }
.el-input-number, .el-select { width: 100%; }
.review-rejected { margin: 0 0 14px; color: #62737e; }
.el-form { max-height: 72vh; overflow-y: auto; padding-right: 8px; }

/* 创建供应商采购单弹框（顶部固定 + 中部滚动 + 底部固定，严禁双重滚动条） */
:global(.po-create-dialog.el-dialog) {
  display: flex;
  flex-direction: column;
  max-width: 1180px;
  max-height: 92vh;
  margin: 4vh auto !important;
  padding: 0;
  border-radius: 10px;
  border: 1px solid #E2E8F0;
  background: #FFFFFF;
  box-shadow: 0 12px 32px rgba(16, 24, 40, 0.12);
  overflow: hidden;
  --el-color-primary: #087F5B;
  --el-color-primary-light-3: #2E9B78;
  --el-color-primary-dark-2: #076B4D;
}
:global(.po-create-dialog .el-dialog__header) {
  flex-shrink: 0;
  margin: 0;
  padding: 12px 22px;
  border-bottom: 1px solid #E2E8F0;
  background: #FFFFFF;
}
:global(.po-create-dialog .el-dialog__body) {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding: 14px 22px;
  color: #344054;
}
:global(.po-create-dialog .el-dialog__body > .el-form) {
  max-height: none;
  overflow: visible;
  padding-right: 0;
}
:global(.po-create-dialog .el-dialog__footer) {
  flex-shrink: 0;
  margin: 0;
  padding: 12px 22px;
  border-top: 1px solid #E2E8F0;
  background: #FFFFFF;
}

/* 顶部标题区 */
.po-dialog-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.po-dialog-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.po-dialog-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 8px;
  background: #F0F7F4;
  color: #087F5B;
  flex-shrink: 0;
}
.po-dialog-titles h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  color: #182230;
  line-height: 1.25;
}
.po-dialog-titles p {
  margin: 2px 0 0;
  font-size: 12px;
  color: #667085;
}
.po-dialog-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #667085;
}
.po-dialog-close:hover {
  background: #F2F4F7;
  color: #182230;
}

.po-top-alert {
  margin-bottom: 12px;
}

/* 模块通用头部 */
.po-section + .po-section {
  margin-top: 14px;
}
.po-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}
.po-section-title {
  display: flex;
  align-items: center;
  gap: 7px;
}
.po-section-accent {
  width: 3px;
  height: 15px;
  border-radius: 2px;
  background: #087F5B;
  flex-shrink: 0;
}
.po-section-icon {
  display: inline-flex;
  align-items: center;
  color: #087F5B;
}
.po-section-title h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: #182230;
}
.po-count-badge {
  display: inline-flex;
  align-items: center;
  padding: 1px 9px;
  border-radius: 999px;
  background: #E6F4EF;
  color: #087F5B;
  font-size: 12px;
  font-weight: 600;
}
.po-section-hint {
  font-size: 12px;
  color: #667085;
}

/* 统一输入框 / 下拉框高度与圆角 */
.po-field-item {
  margin-bottom: 0;
}
.po-field-item :deep(.el-form-item__label) {
  margin-bottom: 5px !important;
  padding-bottom: 0 !important;
  line-height: 1.35;
  font-size: 12px;
  font-weight: 600;
  color: #344054;
}
.po-field-item :deep(.el-form-item__content) {
  line-height: normal;
}
.po-field-item :deep(.el-input),
.po-field-item :deep(.el-select),
.po-field-item :deep(.el-input-number) {
  height: 36px;
}
.po-field-item :deep(.el-input__wrapper),
.po-field-item :deep(.el-select__wrapper),
.po-demand-control :deep(.el-select__wrapper) {
  height: 36px;
  min-height: 36px;
  box-sizing: border-box;
  border-radius: 6px;
  box-shadow: 0 0 0 1px #D0D5DD inset;
}
.po-field-item :deep(.el-input__wrapper.is-focus),
.po-field-item :deep(.el-select__wrapper.is-focused),
.po-demand-control :deep(.el-select__wrapper.is-focused) {
  box-shadow: 0 0 0 1px #087F5B inset !important;
}
.po-field-item :deep(.el-input-number) {
  width: 100%;
  line-height: 34px;
}

/* 一、基础信息 */
.po-basic-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  align-items: start;
}
.po-supplier-strip {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 10px;
  padding: 8px 12px;
  border-radius: 6px;
  background: #F0F7F4;
  color: #344054;
  font-size: 12px;
  line-height: 1.5;
}
.po-supplier-pin {
  color: #087F5B;
  flex-shrink: 0;
  margin-top: 1px;
}
.po-supplier-text {
  overflow-wrap: anywhere;
}
.po-supplier-sep {
  margin: 0 6px;
  color: #98A2B3;
}

/* 二、采购商品卡片 */
.po-lines-stack {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.po-line-card {
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  background: #FFFFFF;
  overflow: hidden;
}
.po-line-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 14px;
  background: #F0F7F4;
  border-bottom: 1px solid #E2E8F0;
}
.po-line-card-head strong {
  font-size: 13px;
  font-weight: 700;
  color: #182230;
}
.po-line-remove {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: #DC2626;
  font-size: 12px;
  font-weight: 600;
}
.po-line-remove:hover:not(:disabled) {
  background: #FEE2E2;
}
.po-line-card-body {
  padding: 12px 14px 10px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.po-demand-row {
  display: flex;
  align-items: center;
  gap: 12px;
}
.po-demand-label {
  flex-shrink: 0;
  font-size: 12px;
  font-weight: 600;
  color: #344054;
}
.po-required-star {
  color: #DC2626;
}
.po-demand-control {
  flex: 1;
  min-width: 0;
}
.po-demand-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 14px;
  padding: 6px 10px;
  border-radius: 6px;
  background: #F8FAFC;
  font-size: 12px;
  color: #667085;
}
.po-supply-hint {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.po-line-fields-grid {
  display: grid;
  grid-template-columns: 1.15fr 1.15fr 0.85fr 0.85fr 1fr;
  gap: 12px;
  align-items: start;
}
.po-limit-hint {
  display: block;
  margin-top: 3px;
  font-size: 11px;
  color: #667085;
  line-height: 1.35;
}
.po-tax-rate {
  max-width: 220px;
}
.po-late-warn {
  margin: 0;
  font-size: 12px;
  color: #D97706;
}
.po-line-subtotal {
  display: flex;
  align-items: baseline;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
  padding-top: 4px;
}
.po-line-net {
  margin-right: 8px;
  font-size: 12px;
  color: #667085;
}
.po-line-subtotal-label {
  font-size: 12px;
  color: #667085;
}
.po-line-subtotal-val {
  font-size: 15px;
  font-weight: 700;
  color: #087F5B;
  font-variant-numeric: tabular-nums;
}

.po-add-line-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-top: 10px;
  height: 34px;
  padding: 0 14px;
  border: 1px solid #087F5B;
  border-radius: 6px;
  background: #FFFFFF;
  color: #087F5B;
  font-size: 13px;
  font-weight: 600;
  transition: background-color 0.15s;
}
.po-add-line-btn:hover:not(:disabled) {
  background: #F0F7F4;
}
.po-add-line-btn:disabled {
  border-color: #D0D5DD;
  color: #98A2B3;
  cursor: not-allowed;
}

/* 三、其他信息 */
.po-other-grid {
  display: grid;
  grid-template-columns: minmax(190px, 0.65fr) minmax(0, 1.35fr);
  gap: 16px;
  align-items: start;
}
.po-other-grid.is-single-col {
  grid-template-columns: minmax(190px, 320px);
}
.po-attachment-col {
  display: flex;
  flex-direction: column;
  width: 100%;
  min-width: 0;
}
.po-upload-dropzone {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: nowrap;
  gap: 10px;
  width: 100%;
  height: 36px;
  min-height: 36px;
  box-sizing: border-box;
  padding: 0 14px;
  border: 1px dashed #D0D5DD;
  border-radius: 6px;
  background: #FAFAFB;
  cursor: pointer;
  transition: border-color 0.15s, background-color 0.15s;
}
.po-upload-dropzone:hover,
.po-upload-dropzone.is-dragging {
  border-color: #087F5B;
  background: #F0F7F4;
}
.po-upload-main {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  font-weight: 500;
  color: #344054;
}
.po-upload-icon {
  display: inline-flex;
  color: #667085;
}
.po-upload-divider {
  width: 1px;
  height: 14px;
  background: #E2E8F0;
}
.po-upload-limit {
  font-size: 11px;
  color: #667085;
}
.po-attachment-error {
  margin: 6px 0 0;
  font-size: 12px;
  color: #DC2626;
}

/* 上传采购合同弹框专属卡片与上传区 */
.po-contract-status-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
}
.po-contract-status-badge.is-approved {
  background: #E6F4EF;
  color: #087F5B;
}
.po-contract-status-badge.is-pending {
  background: #FEF3C7;
  color: #D97706;
}
.po-contract-meta-card {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 16px;
  margin: 0;
  padding: 12px 16px;
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  background: #F8FAFC;
}
.po-contract-meta-card > .po-contract-meta-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.po-contract-meta-card > .po-contract-meta-item.is-full {
  grid-column: 1 / -1;
  padding-top: 8px;
  border-top: 1px dashed #E2E8F0;
}
.po-contract-meta-item dt {
  font-size: 12px;
  color: #667085;
  line-height: 1.35;
}
.po-contract-meta-item dd {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: #182230;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.po-contract-meta-item dd.is-mono {
  font-variant-numeric: tabular-nums;
}
.po-contract-meta-item dd.is-amount {
  font-size: 15px;
  font-weight: 700;
  color: #087F5B;
  font-variant-numeric: tabular-nums;
}
.po-attachment-item :deep(.el-form-item__label::before),
.po-required-item :deep(.el-form-item__label::before) {
  display: none;
}
.po-payment-fields {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.po-contract-dropzone {
  justify-content: flex-start;
  gap: 14px;
  height: auto;
  min-height: 76px;
  padding: 14px 16px;
  border-radius: 8px;
  background: #F8FAFC;
}
.po-contract-upload-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 8px;
  background: #E6F4EF;
  color: #087F5B;
  flex-shrink: 0;
}
.po-contract-upload-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.po-contract-upload-copy .po-upload-main {
  font-size: 13px;
  font-weight: 600;
  color: #182230;
}
.po-attachment-group {
  margin-top: 10px;
}
.po-attachment-group-title {
  margin-bottom: 6px;
  font-size: 12px;
  font-weight: 600;
  color: #475467;
}
.po-attachment-group :deep(.attachment-list) {
  margin-top: 0;
}
.po-footer-total.is-compact {
  font-size: 16px;
}

/* 四、底部固定操作区 */
.po-dialog-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  width: 100%;
}
.po-footer-summary {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.po-footer-icon {
  display: inline-flex;
  color: #087F5B;
}
.po-footer-label {
  font-size: 13px;
  color: #344054;
  font-weight: 500;
}
.po-footer-divider {
  width: 1px;
  height: 16px;
  background: #E2E8F0;
}
.po-footer-net {
  font-size: 12px;
  color: #667085;
}
.po-footer-total {
  font-size: 20px;
  font-weight: 800;
  color: #087F5B;
  font-variant-numeric: tabular-nums;
}
.po-footer-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.po-btn-cancel {
  height: 36px;
  padding: 0 18px;
  border: 1px solid #D0D5DD;
  border-radius: 6px;
  background: #FFFFFF;
  color: #344054;
  font-size: 13px;
  font-weight: 600;
}
.po-btn-cancel:hover:not(:disabled) {
  border-color: #98A2B3;
  background: #F8FAFC;
}
.po-btn-submit {
  height: 36px;
  padding: 0 18px;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 600;
}

@media (max-width: 900px) {
  .po-line-fields-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .po-other-grid {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 640px) {
  .po-basic-grid,
  .po-line-fields-grid {
    grid-template-columns: 1fr;
  }
  .po-demand-row {
    flex-direction: column;
    align-items: stretch;
    gap: 6px;
  }
}

/* 交付登记弹框专属样式 */
.po-route-picker {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}
.po-route-card {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  background: #FFFFFF;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.15s, background-color 0.15s;
}
.po-route-card:hover:not(:disabled) {
  border-color: #087F5B;
  background: #F8FCFA;
}
.po-route-card.is-selected {
  border-color: #087F5B;
  background: #EDF7F3;
}
.po-route-card:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.po-route-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 7px;
  background: #F2F4F7;
  color: #475467;
  flex-shrink: 0;
}
.po-route-card.is-selected .po-route-icon {
  background: #087F5B;
  color: #FFFFFF;
}
.po-route-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.po-route-copy strong {
  font-size: 13px;
  font-weight: 700;
  color: #182230;
  line-height: 1.3;
}
.po-route-copy small {
  font-size: 11px;
  color: #667085;
  line-height: 1.35;
}
.po-receive-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  align-items: start;
}
.po-receive-meta-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  align-items: start;
}
.po-receive-tracking {
  margin-top: 12px;
}
.po-rejected-strip {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 10px 0 12px;
  padding: 7px 12px;
  border: 1px solid #DCECE5;
  border-radius: 6px;
  background: #F4FAF7;
  color: #087F5B;
  font-size: 12px;
}
.po-rejected-strip.has-rejected {
  border-color: #FED7AA;
  background: #FFF7ED;
  color: #D97706;
}
.po-rejected-strip strong {
  font-variant-numeric: tabular-nums;
}
.po-photo-preview-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid #DCECE5;
  border-radius: 8px;
  background: #F8FAFC;
}
.po-photo-thumb {
  width: 56px;
  height: 56px;
  object-fit: cover;
  border-radius: 6px;
  border: 1px solid #E2E8F0;
  cursor: pointer;
  flex-shrink: 0;
}
.po-photo-info {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  flex: 1;
}
.po-photo-name {
  font-size: 13px;
  font-weight: 600;
  color: #182230;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.po-photo-size {
  font-size: 12px;
  color: #667085;
  font-variant-numeric: tabular-nums;
}
.po-photo-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
@media (max-width: 640px) {
  .po-route-picker,
  .po-receive-grid,
  .po-receive-meta-grid {
    grid-template-columns: 1fr;
  }
}
</style>
