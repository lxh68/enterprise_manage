import { defineStore } from 'pinia'
import { computed, ref, shallowRef } from 'vue'
import { allocated, initialReviewState, sourceFor, type PurchaseLine, type ReviewState } from './workflowReview'
import { reviewDemands, type Demand } from './demandReview'
import type { ReviewSupplier } from './supplierReview'
import { useModuleStore } from './store'
import { procurementApi, type PurchaseAttachmentInput } from './api'

export type ReviewAction =
  | { type: 'create'; revision?: { purchaseNo: string; version: number }; supplierId: string; buyerCode: string; lines: PurchaseLine[]; currency: string; date: string;
      sourceOrders?: Demand[]; supplier?: ReviewSupplier }
  | { type: 'saveSupplier'; supplier: ReviewSupplier }
  | { type: 'adopt_purchase'; purchaseNo: string }
  | { type: 'upload_contract'; purchaseNo: string; attachments?: PurchaseAttachmentInput[]; removedAttachmentIds?: string[] }
  | { type: 'apply_payment'; purchaseNo: string; note: string; supplierBankAccount: string; requestedMethod: string; bankMemo: string }
  | { type: 'review_payment'; purchaseNo: string; applicationId: string; decision: 'approved' | 'rejected'; note: string }
  | { type: 'pay'; purchaseNo: string; date: string; method: string; voucher: string }
  | { type: 'receive'; purchaseNo: string; lineId: string; date: string; warehouse: string; receiver: string; arrived: number; accepted: number; photo: PurchaseAttachmentInput }
  | { type: 'direct_ship'; purchaseNo: string; lineId: string; date: string; trackingNo: string; quantity: number; photo: PurchaseAttachmentInput }
  | { type: 'sign_direct'; directNo: string; date: string; signer: string; quantity: number }
  | { type: 'archive'; receiptNo: string; quantity: number }
  | { type: 'ship'; orderNo: string; lineId: string; date: string; reference: string; quantity: number }
  | { type: 'reduce'; purchaseNo: string; lineId: string; reason: string; quantity: number }

interface Snapshot { revision: number; state: ReviewState | null; orderViews?: string[] }
interface BridgeReply { ok: boolean; result?: Snapshot; message?: string }
const nextNo = (prefix: string, length: number) => 'DEMO-' + prefix + '-' + String(length + 1).padStart(3, '0')

async function request(action: 'reviewRead' | 'reviewSave', data: Record<string, unknown> = {}): Promise<Snapshot> {
  const bridge = window.tkwry
  if (!bridge) throw new Error('客户端演练连接尚未就绪')
  const reply = await bridge.invoke('procurement_rpc', { payload: { action, data } }) as BridgeReply
  if (!reply?.ok || !reply.result) throw new Error(reply?.message || '读取演练记录失败')
  return reply.result
}

function count(value: number, limit: number, label: string, minimum = 1) {
  if (!Number.isInteger(value) || value < minimum || value > limit) {
    throw new Error(label + '应在 ' + minimum + ' 至 ' + limit + ' 之间')
  }
}

function purchaseNo(state: ReviewState, date: string, buyer: string) {
  const day = date.replaceAll('-', '').slice(2)
  const pattern = new RegExp('^KLPO-[A-Z0-9]+-' + day + '(\\d+)$')
  const last = Math.max(0, ...state.lists.map(order => Number(pattern.exec(order.id)?.[1] ?? 0)))
  return 'KLPO-' + buyer + '-' + day + String(last + 1).padStart(2, '0')
}

function apply(state: ReviewState, action: ReviewAction, orders: Demand[]): string {
  if (action.type === 'ship' || action.type === 'reduce' || action.type === 'adopt_purchase' || action.type === 'upload_contract' || action.type === 'apply_payment' || action.type === 'review_payment') throw new Error('当前服务未启用此操作')
  if (action.type === 'saveSupplier') {
    const supplier = action.supplier
    const name = supplier.name.trim()
    if (!name) throw new Error('请填写供应商名称')
    if (state.suppliers.some(row => row.id !== supplier.id && row.name === name)) throw new Error('已存在同名供应商')
    const index = state.suppliers.findIndex(row => row.id === supplier.id)
    if (index < 0) state.suppliers.push({ ...supplier, name, id: crypto.randomUUID() })
    else state.suppliers[index] = { ...supplier, name }
    return '已保存供应商资料'
  }
  if (action.type !== 'archive' && !/^\d{4}-\d{2}-\d{2}$/.test(action.date)) throw new Error('请选择业务日期')
  if (action.type === 'create') {
    const supplier = action.supplier?.id === action.supplierId
      ? action.supplier : state.suppliers.find(row => row.id === action.supplierId)
    if (!supplier) throw new Error('请选择供应商')
    const buyer = action.buyerCode.trim().toUpperCase()
    if (!/^[A-Z0-9]{1,10}$/.test(buyer)) throw new Error('采购员简称需为字母或数字')
    if (!action.lines.length) throw new Error('请选择采购商品')
    if (new Set(action.lines.map(line => line.orderNo + '\u0000' + line.demandLine)).size !== action.lines.length) throw new Error('采购明细有重复的需求行')
    for (const item of action.lines) {
      const { order, line } = sourceFor(item.demandLine, orders, item.orderNo)
      count(item.quantity, line.quantity - allocated(state.lists, line.id, order.orderNo), line.model + ' 采购数量')
      if (!Number.isFinite(item.unitPrice) || item.unitPrice <= 0 || item.unitPrice > 10000000) throw new Error('请填写有效的采购单价')
    }
    if (!['CNY', 'USD'].includes(action.currency)) throw new Error('请选择币种')
    const id = purchaseNo(state, action.date, buyer)
    state.lists.push({
      id, supplier: supplier.name, supplierAddress: supplier.address, supplierContact: supplier.contact,
      supplierPhone: supplier.phone, confirmedAt: action.date, paymentNo: nextNo('PAY', state.lists.length),
      currency: action.currency, lines: action.lines,
    })
    return '已创建采购单 ' + id + '，可在「付款清单」登记全款。'
  }
  if (action.type === 'archive') {
    const receipt = state.receipts.find(row => row.id === action.receiptNo)
    if (!receipt || receipt.accepted <= receipt.archived) throw new Error('该批次没有待归档数量')
    count(action.quantity, receipt.accepted - receipt.archived, '归档数量')
    receipt.archived += action.quantity
    return '已归档 ' + receipt.id + ' 的 ' + action.quantity + ' 件。'
  }
  if (action.type === 'direct_ship' || action.type === 'sign_direct') throw new Error('直发登记需要连接采购服务')
  const list = state.lists.find(row => row.id === action.purchaseNo)
  if (!list) throw new Error('采购单不存在，请刷新后重试')
  if (action.type === 'pay') {
    if (list.paidAt) throw new Error('该采购单已付全款')
    if (!action.method.trim() || !action.voucher.trim()) throw new Error('请填写付款方式和凭证编号')
    list.paidAt = action.date
    list.paymentMethod = action.method.trim()
    list.voucher = action.voucher.trim()
    return '已登记全款 ' + list.paymentNo + '。'
  }
  if (!list.paidAt) throw new Error('请先完成全款登记')
  const planned = list.lines.find(line => line.demandLine === action.lineId)
  if (!planned) throw new Error('请选择采购单商品')
  const received = state.receipts.filter(row => row.purchaseNo === list.id && row.demandLine === action.lineId)
    .reduce((total, row) => total + row.accepted, 0)
  const remaining = planned.quantity - received
  if (remaining <= 0) throw new Error('该商品已全部入库')
  count(action.arrived, remaining, '到货数量')
  count(action.accepted, action.arrived, '合格数量', 0)
  if (!action.receiver.trim() || !action.warehouse.trim()) throw new Error('请填写仓库和验收人')
  if (!action.photo?.name || !action.photo?.content) throw new Error('请上传交付凭证照片')
  const id = nextNo('GR', state.receipts.length)
  state.receipts.push({
    id, purchaseNo: list.id, demandLine: action.lineId, date: action.date, warehouse: action.warehouse.trim(),
    receiver: action.receiver.trim(), arrived: action.arrived, accepted: action.accepted, archived: 0,
    photo: { id: crypto.randomUUID(), name: action.photo.name, size: Math.floor((action.photo.content.length * 3) / 4) },
  })
  return '已登记到货批次 ' + id + '。'
}

export const useReviewSession = defineStore('procurement-review', () => {
  const moduleStore = useModuleStore()
  const live = computed(() => moduleStore.info?.live_sales_orders === true)
  const persistent = computed(() => moduleStore.info?.persistent_workflow === true)
  const state = shallowRef<ReviewState>(window.tkwry ? { lists: [], receipts: [], suppliers: [] } : initialReviewState())
  const ready = ref(!window.tkwry)
  const saving = ref(false)
  const fixture = shallowRef<Demand | Demand[] | null>(null)
  const imported = computed(() => Array.isArray(fixture.value))
  const orders = computed(() => {
    if (persistent.value) return state.value.sourceOrders ?? []
    if (live.value && (ready.value || state.value.sourceOrders)) return state.value.sourceOrders ?? []
    const data = fixture.value
    return Array.isArray(data) ? data : data ? [data, ...reviewDemands] : reviewDemands
  })
  let fixtureLoaded = false
  const issue = ref('')
  const orderViews = shallowRef<string[]>(new URLSearchParams(location.search).get('preview') === '1'
    ? ['payments', 'receipts'] : [])
  let revision = -1
  let pending: Promise<void> | undefined

  async function refresh(force = false): Promise<void> {
    if (!window.tkwry || saving.value) return
    if (pending) {
      if (!force) return
      await pending
      return refresh(true)
    }
    pending = readSnapshot(force)
    try {
      await pending
    } finally {
      pending = undefined
    }
  }

  async function readSnapshot(force: boolean) {
    const bridge = window.tkwry
    if (!bridge) return
    try {
      const result = persistent.value
        ? await procurementApi.workflow.read(ready.value && !force ? revision : undefined)
        : await request('reviewRead')
      if (saving.value) return
      if (result.orderViews) orderViews.value = result.orderViews
      if (!persistent.value && !fixtureLoaded) {
        const reply = await bridge.invoke('procurement_rpc', { payload: { action: 'reviewOrder', data: {} } }) as { ok: boolean; result?: Demand | Demand[] | null; message?: string }
        if (!reply.ok) throw new Error(reply.message || '本地订单读取失败')
        fixture.value = reply.result ?? null
        fixtureLoaded = true
      }
      if (persistent.value) {
        if (result.state) state.value = result.state
        revision = result.revision
      } else if (!ready.value || result.revision > revision) {
        const defaults = initialReviewState()
        if (imported.value || live.value) {
          defaults.lists = []
          defaults.receipts = []
          defaults.suppliers = []
        }
        state.value = result.state ? { ...result.state, suppliers: result.state.suppliers ?? defaults.suppliers } : defaults
        revision = result.revision
      }
      ready.value = true
      issue.value = ''
    } catch (error) {
      issue.value = error instanceof Error ? error.message : '加载采购记录失败'
    }
  }

  async function submit(action: ReviewAction, requestId: string) {
    if (saving.value || !ready.value) throw new Error('采购记录正在加载或保存')
    saving.value = true
    try {
      if (persistent.value) {
        if (action.type === 'saveSupplier') throw new Error('请在供应商管理维护供应商')
        if (action.type === 'create') {
          const { supplierId, buyerCode, lines, currency, date, revision } = action
          const input = { supplierId, buyerCode, lines, currency, date, ...revision }
          return (await procurementApi.workflow.submit(revision ? 'revise_purchase' : 'create', requestId, input)).message
        }
        const { type, ...data } = action
        return (await procurementApi.workflow.submit(type, requestId, data)).message
      }
      const updated: ReviewState = JSON.parse(JSON.stringify(state.value))
      let sourceOrders = orders.value
      if (action.type === 'create' && action.sourceOrders?.length) {
        const received = new Map(action.sourceOrders.map(order => [order.orderNo, order]))
        sourceOrders = [...sourceOrders.filter(order => !received.has(order.orderNo)), ...received.values()]
        updated.sourceOrders = sourceOrders
      }
      const message = apply(updated, action, sourceOrders)
      if (window.tkwry) {
        const saved = await request('reviewSave', { revision, state: updated })
        revision = saved.revision
      }
      state.value = updated
      return message
    } finally {
      saving.value = false
      await refresh(true)
    }
  }
  return { state, orders, imported, persistent, ready, saving, issue, orderViews, refresh, submit }
})
