import { procurementPerson } from './procurementPerson'
import { reviewDemands, type Demand } from './demandReview'
import type { PurchaseAttachment } from './api'
import { sampleSuppliers, type ReviewSupplier } from './supplierReview'

export interface PurchaseLine {
  id?: string
  orderNo?: string
  demandLine: string
  quantity: number
  allocatedQuantity?: number
  reducedQuantity?: number
  unitPrice: number
  urgent?: boolean
  includedTax?: boolean | null
  arrivalDate?: string
  note?: string
}

export interface PaymentRequest {
  id: string
  status: 'pending' | 'approved' | 'rejected'
  applicant: string
  appliedAt: string
  note: string
  reviewer: string
  reviewedAt: string
  decisionNote: string
  amount: number
  currency: string
  requestedMethod?: string
  supplierBankAccount?: string
  payerBankAccount?: string
  bankMemo?: string
}
export interface PurchaseReview {
  version: number
  status: 'pending' | 'approved' | 'rejected'
  applicant: string
  needsBuyer: boolean
  note: string
}
export interface PurchaseList {
  purchaseReview?: PurchaseReview | null
  supplierId?: string
  buyerCode?: string
  paymentRequest?: PaymentRequest | null
  attachments?: PurchaseAttachment[]
  id: string
  supplier: string
  supplierAddress?: string
  supplierContact?: string
  supplierPhone?: string
  confirmedAt: string
  paymentNo: string
  paidAt?: string
  paymentMethod?: string
  voucher?: string
  currency: string
  lines: PurchaseLine[]
}

export interface Receipt {
  id: string
  purchaseNo: string
  demandLine: string
  lineId?: string
  orderNo?: string
  date: string
  warehouse: string
  receiver: string
  arrived: number
  accepted: number
  sourceAccepted?: number
  archived: number
  photo?: PurchaseAttachment | null
}

export interface Shipment {
  id: string
  orderNo?: string
  demandLine: string
  quantity: number
  date: string
  reference?: string
}

export interface DirectShipment extends Shipment {
  purchaseNo: string
  lineId: string
  orderNo: string
  trackingNo: string
  signed: number
  signatures: { id: string; date: string; signer: string; quantity: number }[]
  photo?: PurchaseAttachment | null
}

const sampleLists: PurchaseList[] = [
  { id: 'DEMO-PO-001', supplier: '启源电气（样例）', confirmedAt: '2026-11-18',
    paymentNo: 'DEMO-PAY-001', paidAt: '2026-11-18', paymentMethod: '银行转账',
    voucher: 'DEMO-VCH-001', currency: 'CNY', lines: [{ demandLine: 'l-03', quantity: 16, unitPrice: 168 }] },
  { id: 'DEMO-PO-002', supplier: '丰华电子（样例）', confirmedAt: '2026-11-18',
    paymentNo: 'DEMO-PAY-002', currency: 'CNY', lines: [{ demandLine: 'l-03', quantity: 8, unitPrice: 172 }] },
  { id: 'DEMO-PO-003', supplier: '启源电气（样例）', confirmedAt: '2026-11-12',
    paymentNo: 'DEMO-PAY-003', paidAt: '2026-11-12', paymentMethod: '银行转账',
    voucher: 'DEMO-VCH-003', currency: 'CNY', lines: [{ demandLine: 'l-05', quantity: 30, unitPrice: 34 }] },
]

const sampleReceipts: Receipt[] = [
  { id: 'DEMO-GR-001', purchaseNo: 'DEMO-PO-001', demandLine: 'l-03', date: '2026-11-18',
    warehouse: '杭州仓', receiver: '张宁', arrived: 9, accepted: 8, archived: 8 },
  { id: 'DEMO-GR-002', purchaseNo: 'DEMO-PO-001', demandLine: 'l-03', date: '2026-11-18',
    warehouse: '杭州仓', receiver: '张宁', arrived: 4, accepted: 4, archived: 0 },
  { id: 'DEMO-GR-003', purchaseNo: 'DEMO-PO-003', demandLine: 'l-05', date: '2026-11-13',
    warehouse: '杭州仓', receiver: '张宁', arrived: 30, accepted: 30, archived: 30 },
]

const demoShipments: Shipment[] = [{ id: 'DEMO-OUT-001', demandLine: 'l-05', quantity: 30, date: '2026-11-16' }]
export const sourcesFor = (orders: Demand[]) => orders.flatMap(order => order.lines.map(line => ({ order, line })))
const price = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const money = (currency: string, amount: number) => currency + ' ' + price.format(amount)
const sum = <T>(rows: T[], value: (row: T) => number) => rows.reduce((total, row) => total + value(row), 0)

/**
 * 需求行的唯一标识是「销售单号 + 行 ID」。孚盟行 ID 只保证在单张销售单内唯一，
 * 因此所有数量计算都必须带上销售单号；仅演练样例中缺少单号的旧记录按行 ID 兼容。
 */
const sameOrder = (rowOrderNo: string | undefined, orderNo: string | undefined) =>
  !orderNo || !rowOrderNo || rowOrderNo === orderNo

export function sourceFor(id: string, orders = reviewDemands, orderNo?: string) {
  const source = sourcesFor(orders).find(entry => entry.line.id === id && sameOrder(entry.order.orderNo, orderNo))
  if (!source) throw new Error('缺少销售订单明细 ' + (orderNo ? orderNo + ' / ' : '') + id)
  return source
}
function purchaseFor(lists: PurchaseList[], id: string) {
  const list = lists.find(entry => entry.id === id)
  if (!list) throw new Error('评审样例缺少采购清单 ' + id)
  return list
}
export function allocated(lists: PurchaseList[], id: string, orderNo: string) {
  return sum(lists.flatMap(list => list.lines).filter(line => line.demandLine === id && sameOrder(line.orderNo, orderNo)),
    line => line.allocatedQuantity ?? line.quantity)
}
export function inbound(receipts: Receipt[], id: string, orderNo: string) {
  return sum(receipts.filter(receipt => receipt.demandLine === id && sameOrder(receipt.orderNo, orderNo)),
    receipt => receipt.sourceAccepted ?? receipt.accepted)
}
/** 采购单关联的全部销售单号（按出现顺序去重）。 */
export function salesNosOf(list: PurchaseList, orders: Demand[] = reviewDemands) {
  return [...new Set(list.lines.map(line => line.orderNo
    ?? sourcesFor(orders).find(entry => entry.line.id === line.demandLine)?.order.orderNo ?? '').filter(Boolean))]
}
export function paymentStatus(list: PurchaseList) {
  if (list.paidAt) return '已付全款'
  if (list.paymentRequest?.status === 'pending') return '待审批'
  if (list.paymentRequest?.status === 'rejected') return '审批驳回'
  if (list.paymentRequest?.status === 'approved' || list.paymentRequest === undefined) return '待付款'
  return '待申请付款'
}

export function purchaseStatus(list: PurchaseList) {
  if (!list.lines.some(line => line.quantity > 0)) return '已取消'
  if (!list.paidAt && list.purchaseReview?.status === 'pending') return '待管理员审核'
  if (!list.paidAt && list.purchaseReview?.status === 'rejected') return '管理员审核驳回'
  return paymentStatus(list)
}

export function salesDeliveryRemaining(state: ReviewState, order: Demand, lineId: string) {
  const demand = order.lines.find(line => line.id === lineId)?.quantity ?? 0
  const belongs = (row: Shipment) => row.orderNo === order.orderNo && row.demandLine === lineId
  const dispatched = sum([...(state.shipments ?? []), ...(state.directShipments ?? [])].filter(belongs), row => row.quantity)
  return Math.max(0, Math.floor(demand - dispatched))
}

export function dispatchAvailable(state: ReviewState, order: Demand, lineId: string) {
  const shipped = sum((state.shipments ?? []).filter(row => row.orderNo === order.orderNo && row.demandLine === lineId), row => row.quantity)
  return Math.max(0, Math.floor(Math.min(salesDeliveryRemaining(state, order, lineId), inbound(state.receipts, lineId, order.orderNo) - shipped)))
}

export interface TraceLine {
  id: string; model: string; name: string; code: string; unit: string; due: string
  imageUrl?: string
  quantity: number; purchased: number; remaining: number; accepted: number; outbound: number; shippable: number
  directShipped: number; directSigned: number
}
export interface SalesOrderTrace {
  status: string
  lines: TraceLine[]
  purchases: { id: string; supplier: string; date: string; status: string; allocated: number; paidAt: string; currency: string; amount: number }[]
  receipts: { id: string; purchaseNo: string; date: string; model: string; arrived: number; accepted: number; archived: number }[]
  shipments: Shipment[]
  directShipments: (DirectShipment & { model: string })[]
}

function salesOrderStatus(lines: TraceLine[]) {
  if (lines.some(line => line.directShipped > 0)) {
    if (lines.every(line => line.outbound + line.directSigned >= line.quantity)) return '交付完成'
    if (lines.some(line => line.outbound + line.directSigned > 0)) return '部分交付'
    return '直发待签收'
  }
  const completelyShipped = lines.length > 0 && lines.every(line => line.outbound >= line.quantity)
  const readyToShip = lines.some(line => Math.min(line.accepted, line.quantity) - line.outbound >= 1)
  return completelyShipped ? '已归档' : lines.some(line => line.outbound) ? '部分出库'
    : readyToShip ? '待出库' : lines.some(line => line.purchased) ? '履行中' : '待采购'
}

/** 以销售单号为主线汇总一张销售单的需求、采购、付款、到货与出库。 */
export function traceSalesOrder(state: ReviewState, order: Demand): SalesOrderTrace {
  const orderNo = order.orderNo
  const ids = new Set(order.lines.map(line => line.id))
  const belongs = (rowOrderNo: string | undefined, lineId: string) => ids.has(lineId) && sameOrder(rowOrderNo, orderNo)
  const shipments = (state.shipments ?? []).filter(row => row.orderNo === orderNo && ids.has(row.demandLine))
  const directShipments = (state.directShipments ?? []).filter(row => belongs(row.orderNo, row.demandLine))
    .map(row => ({ ...row, model: order.lines.find(line => line.id === row.demandLine)?.model ?? '' }))
  const lines = order.lines.map(line => {
    const purchased = allocated(state.lists, line.id, orderNo)
    const accepted = inbound(state.receipts, line.id, orderNo)
    const outbound = sum(shipments.filter(row => row.demandLine === line.id), row => row.quantity)
    const batches = directShipments.filter(row => row.demandLine === line.id)
    return {
      id: line.id, model: line.model, name: line.name, code: line.code, unit: line.unit,
      imageUrl: line.imageUrl,
      due: line.deliveryDate || order.deliveryDate, quantity: line.quantity, purchased,
      remaining: Math.max(0, Math.floor(line.quantity - purchased)), accepted, outbound,
      shippable: dispatchAvailable(state, order, line.id),
      directShipped: sum(batches, row => row.quantity), directSigned: sum(batches, row => row.signed),
    }
  })
  const purchases = state.lists.filter(list => list.lines.some(line => belongs(line.orderNo, line.demandLine))).map(list => {
    const mine = list.lines.filter(line => belongs(line.orderNo, line.demandLine))
    return {
      id: list.id, supplier: list.supplier, date: list.confirmedAt, status: purchaseStatus(list),
      allocated: sum(mine, line => line.allocatedQuantity ?? line.quantity), paidAt: list.paidAt || '',
      currency: list.currency, amount: sum(mine, line => line.quantity * line.unitPrice),
    }
  })
  const receipts = state.receipts.filter(row => belongs(row.orderNo, row.demandLine)).map(row => ({
    id: row.id, purchaseNo: row.purchaseNo, date: row.date,
    model: order.lines.find(line => line.id === row.demandLine)?.model ?? '',
    arrived: row.arrived, accepted: row.sourceAccepted ?? row.accepted, archived: row.archived,
  }))
  return { status: salesOrderStatus(lines), lines, purchases, receipts, shipments, directShipments }
}

type CellValue = string | number
export interface ReviewColumn { key: string; label: string; width?: number; align?: 'right' }
interface ReviewDetail { title: string; columns: ReviewColumn[]; rows: Record<string, CellValue>[] }
export interface ReviewRow {
  attachments?: PurchaseAttachment[]
  deliveryPhoto?: PurchaseAttachment | null
  directOutstanding?: number
  id: string
  lineKeys?: string[]
  /** 本行关联的销售单号，列表里渲染为可追溯链接。 */
  salesNos?: string[]
  status: string
  cells: Record<string, CellValue>
  fields: { label: string; value: CellValue }[]
  details: ReviewDetail[]
}
export interface ReviewPage {
  description: string
  search: string
  listTitle: string
  columns: ReviewColumn[]
  rows: ReviewRow[]
}

const col = (key: string, label: string, width = 110, align?: 'right'): ReviewColumn => ({ key, label, width, align })
const numberCol = (key: string, label: string, width = 100) => col(key, label, width, 'right')
const fields = (values: Record<string, CellValue>) => Object.entries(values).map(([label, value]) => ({ label, value }))
const statusCol = col('status', '状态', 110)
const sourceColumns = [
  col('orderNo', '订单 / PI 编号', 145), col('customer', '客户', 148),
  numberCol('quantity', '需求数量'), numberCol('allocated', '已分配'), col('due', '要求交货时间', 120),
]
export interface ReviewState {
  lists: PurchaseList[]
  receipts: Receipt[]
  suppliers: ReviewSupplier[]
  sourceOrders?: Demand[]
  shipments?: Shipment[]
  directShipments?: DirectShipment[]
}

export function initialReviewState(): ReviewState {
  return structuredClone({ lists: sampleLists, receipts: sampleReceipts, suppliers: sampleSuppliers })
}

export function reviewOrders({ lists }: ReviewState, orders = reviewDemands) {
  const paid = lists.filter(list => list.paidAt)
  return orders.map(order => ({
    ...order,
    status: order.lines.length > 0 && order.lines.every(line => allocated(paid, line.id, order.orderNo) >= line.quantity) ? '采购完成' as const
      : order.lines.some(line => allocated(lists, line.id, order.orderNo)) ? '采购中' as const : '待采购' as const,
  }))
}

export function buildWorkflowReview({ lists, receipts, shipments = demoShipments, directShipments = [] }: ReviewState, orders = reviewDemands) {
  const sources = sourcesFor(orders)
  const groups = new Map<string, typeof sources>()
  for (const source of sources) {
    const { brand, model, spec, unit } = source.line
    const key = JSON.stringify([brand, model, spec, unit])
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key)!.push(source)
  }
  const summaryRows: ReviewRow[] = Array.from(groups, ([id, rows]) => {
    const { line } = rows[0]!
    const quantity = sum(rows, source => source.line.quantity)
    const assigned = sum(rows, source => allocated(lists, source.line.id, source.order.orderNo))
    const due = rows.map(source => source.line.deliveryDate).filter(Boolean).sort()[0] || '—'
    const salesNos = [...new Set(rows.map(source => source.order.orderNo))]
    return {
      id, lineKeys: rows.map(source => JSON.stringify([source.order.orderNo, source.line.id])), salesNos,
      status: assigned === quantity ? '已分配' : assigned ? '部分分配' : '待分配',
      cells: { model: line.model, product: line.name, brand: line.brand, spec: line.spec, unit: line.unit,
        demand: quantity, assigned, remaining: quantity - assigned, due, salesNos: salesNos.join('、') },
      fields: fields({ 型号: line.model, 品牌: line.brand, 规格: line.spec, 单位: line.unit, 来源订单数: rows.length }),
      details: [{ title: '原始订单需求', columns: sourceColumns, rows: rows.map(({ order, line }) => ({
        orderNo: order.orderNo, customer: order.customer, quantity: line.quantity,
        allocated: allocated(lists, line.id, order.orderNo), due: line.deliveryDate,
      })) }],
    }
  })

  const supplierRows: ReviewRow[] = lists.map(list => {
    const planned = sum(list.lines, row => row.quantity)
    const total = sum(list.lines, row => row.quantity * row.unitPrice)
    const status = purchaseStatus(list)
    const salesNos = salesNosOf(list, orders)
    return {
      id: list.id, status, salesNos, attachments: list.attachments,
      cells: { no: list.id, salesNos: salesNos.join('、'), supplier: list.supplier, date: list.confirmedAt,
        total: money(list.currency, total), currency: list.currency,
        readiness: status === '已取消' ? '已取消' : list.paidAt ? '采购已齐' : '待齐货', paidAt: list.paidAt || '—',
        payment: status === '已取消' ? '已取消' : paymentStatus(list), planned },
      fields: fields({ 采购审核状态: list.purchaseReview?.status === 'approved' ? '已通过'
        : list.purchaseReview?.status === 'rejected' ? '已驳回' : list.purchaseReview ? '待审核' : '—',
        采购审核意见: list.purchaseReview?.note || '—', 采购订单编号: list.id, 采购日期: list.confirmedAt, 供应商名称: list.supplier,
        供应商地址: list.supplierAddress || '—', 联系人: list.supplierContact || '—', 电话: list.supplierPhone || '—',
        关联销售单: salesNos.join('、') || '—', 应付金额: money(list.currency, total),
        付款单号: list.paymentRequest || list.paidAt || list.paymentRequest === undefined ? list.paymentNo : '—', 付款状态: status === '已取消' ? '已取消' : paymentStatus(list) }),
      details: [
        { title: '采购订单明细', columns: [col('index', '序号', 60), col('urgent', '是否紧急', 90),
          col('name', '产品名称'), col('brand', '品牌'), col('model', '型号'), numberCol('quantity', '数量', 72),
          col('unit', '单位', 75), numberCol('unitPrice', '单价', 95), numberCol('amount', '金额', 105),
          col('tax', '是否含税', 80), col('arrival', '预计到货时间', 125), col('orderNo', '销售 PI 号', 150), col('note', '备注')],
          rows: list.lines.map((line, index) => {
            const { order, line: item } = sourceFor(line.demandLine, orders, line.orderNo)
            const flag = (value?: boolean | null) => value == null ? '—' : value ? '是' : '否'
            return { index: index + 1, urgent: flag(line.urgent), name: item.name, brand: item.brand || '—',
              code: item.code, spec: item.spec, priceValue: line.unitPrice,
              allocatedQuantity: line.allocatedQuantity ?? line.quantity, reducedQuantity: line.reducedQuantity ?? 0,
              orderNo: order.orderNo, model: item.model, quantity: line.quantity, unit: item.unit, tax: flag(line.includedTax),
              arrival: line.arrivalDate || '—', note: line.note || '—',
              unitPrice: money(list.currency, line.unitPrice), amount: money(list.currency, line.quantity * line.unitPrice) }
          }) },
      ],
    }
  })

  const paymentRows: ReviewRow[] = lists.filter(list => list.lines.some(line => line.quantity > 0)
    && (list.paymentRequest || list.paidAt || list.paymentRequest === undefined)).map(list => {
    const total = sum(list.lines, row => row.quantity * row.unitPrice)
    const paid = list.paidAt ? money(list.currency, total) : '—'
    const salesNos = salesNosOf(list, orders)
    return {
      id: list.paymentNo,
      status: !list.paidAt && list.purchaseReview && list.purchaseReview.status !== 'approved' ? '待管理员审核' : paymentStatus(list), salesNos,
      cells: { no: list.paymentNo, supplier: list.supplier, purchaseNo: list.id, salesNos: salesNos.join('、'), currency: list.currency,
        total: money(list.currency, total), paid, paidAt: list.paidAt || '—' },
      fields: fields({ 供应商: list.supplier, 采购单号: list.id, 关联销售单: salesNos.join('、') || '—',
        应付金额: money(list.currency, total), 已付金额: paid,
        申请人: procurementPerson(list.paymentRequest?.applicant), 申请时间: list.paymentRequest?.appliedAt || '—',
        付款摘要: list.paymentRequest?.note || '—', 审批人: list.paymentRequest?.reviewer || '—',
        审批时间: list.paymentRequest?.reviewedAt || '—', 审批意见: list.paymentRequest?.decisionNote || '—',
        付款日期: list.paidAt || '—', 付款方式: list.paymentMethod || '—', 凭证编号: list.voucher || '—' }),
      details: [{ title: '付款记录', columns: [col('date', '付款日期'), col('method', '付款方式'),
        col('voucher', '凭证编号', 140), numberCol('amount', '实际付款', 140)],
        rows: list.paidAt ? [{ date: list.paidAt, method: list.paymentMethod || '—', voucher: list.voucher || '—', amount: paid }] : [] }],
    }
  })

  const receiptRows: ReviewRow[] = receipts.map(batch => {
    const list = purchaseFor(lists, batch.purchaseNo)
    const purchaseLine = list.lines.find(line => (line.id ?? line.demandLine) === (batch.lineId ?? batch.demandLine))
    const { order, line } = sourceFor(batch.demandLine, orders, batch.orderNo ?? purchaseLine?.orderNo)
    return {
      id: batch.id, status: batch.accepted === 0 ? '不合格' : batch.archived === batch.accepted ? '已归档' : '待归档',
      deliveryPhoto: batch.photo ?? null,
      salesNos: [order.orderNo],
      cells: { no: batch.id, purchaseNo: list.id, salesNos: order.orderNo, model: line.model, supplier: list.supplier, date: batch.date,
        route: '我司仓库', arrived: batch.arrived, accepted: batch.accepted, rejected: batch.arrived - batch.accepted,
        archived: batch.archived, signed: '—', photo: batch.photo ? batch.photo.name : '' },
      fields: fields({ 采购单号: list.id, 销售单号: order.orderNo, 供应商: list.supplier, 到货日期: batch.date,
        仓库: batch.warehouse, 验收人: batch.receiver, 交付凭证照片: batch.photo ? batch.photo.name : '—' }),
      details: [{
        title: '到货验收与来源分配',
        columns: [col('orderNo', '订单 / PI 编号', 145), col('model', '型号'), col('unit', '单位', 72),
          numberCol('arrived', '到货'), numberCol('accepted', '合格入库'), numberCol('rejected', '不合格'), numberCol('archived', '已归档')],
        rows: [{ orderNo: order.orderNo, model: line.model, unit: line.unit, arrived: batch.arrived,
          accepted: batch.accepted, rejected: batch.arrived - batch.accepted, archived: batch.archived }],
      }],
    }
  })
  for (const batch of directShipments) {
    const list = purchaseFor(lists, batch.purchaseNo)
    const { order, line } = sourceFor(batch.demandLine, orders, batch.orderNo)
    const directOutstanding = batch.quantity - batch.signed
    receiptRows.push({
      id: batch.id, directOutstanding, salesNos: [batch.orderNo],
      deliveryPhoto: batch.photo ?? null,
      status: !directOutstanding ? '客户已签收' : batch.signed ? '部分签收' : '直发待签收',
      cells: { no: batch.id, purchaseNo: list.id, salesNos: batch.orderNo, model: line.model, supplier: list.supplier,
        date: batch.date, route: '直发客户', arrived: batch.quantity, accepted: '—', rejected: '—', archived: '—', signed: batch.signed,
        photo: batch.photo ? batch.photo.name : '' },
      fields: fields({ 采购单号: list.id, 销售单号: batch.orderNo, 客户: order.customer, 型号: line.model, 供应商: list.supplier,
        发货日期: batch.date, 物流及运单号: batch.trackingNo, 直发数量: batch.quantity, 已签收: batch.signed, 待签收: directOutstanding,
        交付凭证照片: batch.photo ? batch.photo.name : '—' }),
      details: [{ title: '客户签收记录',
        columns: [col('date', '签收日期'), col('signer', '签收人'), numberCol('quantity', '签收数量')],
        rows: batch.signatures.map(({ date, signer, quantity }) => ({ date, signer, quantity })) }],
    })
  }
  receiptRows.sort((a, b) => String(b.cells.date).localeCompare(String(a.cells.date)))

  const orderRows: ReviewRow[] = orders.map(order => {
    const cnyRate = order.currency === 'CNY' ? 1 : order.cnyRate
    const trace = traceSalesOrder({ lists, receipts, directShipments, suppliers: [], shipments: shipments.map(row => ({ ...row, orderNo: row.orderNo ?? order.orderNo })) }, order)
    const lines = trace.lines
    const shippableCount = lines.filter(line => line.accepted >= line.quantity).length
    const shippedCount = lines.filter(line => line.outbound + line.directSigned >= line.quantity).length
    return {
      id: order.orderNo, status: trace.status, salesNos: [order.orderNo],
      cells: { no: order.orderNo, customer: order.customer, date: order.deliveryDate,
        lineCount: lines.length, inbound: shippableCount + ' / ' + lines.length, outbound: shippedCount + ' / ' + lines.length,
        canShip: lines.some(line => line.shippable >= 1) ? 1 : 0 },
      fields: fields({ 客户: order.customer, 业务员: order.salesperson, 要求交货时间: order.deliveryDate,
        结算币种: order.currency, 人民币汇率: cnyRate ? `1 ${order.currency} = ${cnyRate} CNY` : '—',
        履行状态: trace.status }),
      details: [
        { title: '逐项履行进度', columns: [col('model', '型号'), col('unit', '单位', 72), numberCol('quantity', '需求'),
          numberCol('purchased', '采购分配'), numberCol('accepted', '合格入库'), numberCol('outbound', '已出库'),
          numberCol('directShipped', '已直发'), numberCol('directSigned', '已签收'), col('due', '交期', 120)],
          rows: lines.map(({ model, unit, quantity, purchased, accepted, outbound, directShipped, directSigned, due }) =>
            ({ model, unit, quantity, purchased, accepted, outbound, directShipped, directSigned, due })) },
        { title: '关联单据', columns: [col('type', '单据类型'), col('no', '单据编号', 145), col('date', '日期')],
          rows: [
            ...trace.purchases.map(row => ({ type: '采购单', no: row.id, date: row.date })),
            ...trace.receipts.map(row => ({ type: '到货批次', no: row.id, date: row.date })),
            ...trace.directShipments.map(row => ({ type: '客户直发批次', no: row.id, date: row.date })),
            ...trace.shipments.map(row => ({ type: '出库单', no: row.reference ? row.id + ' · ' + row.reference : row.id, date: row.date })),
          ] },
      ],
    }
  })

  const salesCol = col('salesNos', '销售单号', 150)
  const workflowReview: Record<'summary' | 'supplier-lists' | 'payments' | 'receipts' | 'orders', ReviewPage> = {
    summary: {
      description: '同品牌、型号、规格和单位的需求合并查看，可展开追溯原始订单。', search: '型号、品牌或销售单号', listTitle: '商品需求',
      columns: [col('model', '型号', 130), col('product', '产品名称'), col('brand', '品牌'), col('spec', '规格', 115),
        col('unit', '单位', 70), numberCol('demand', '需求数量'), numberCol('assigned', '已分配'),
        numberCol('remaining', '待分配'), col('due', '最早交期', 120), salesCol, statusCol], rows: summaryRows,
    },
    'supplier-lists': {
      description: '按供应商核对采购商品、来源分配、采购数量和付款。', search: '采购单号、销售单号或供应商', listTitle: '供应商采购单',
      columns: [col('no', '采购单号', 145), salesCol, col('supplier', '供应商', 150), col('date', '确认日期', 115),
        numberCol('total', '应付金额', 135), col('payment', '付款状态'), col('readiness', '采购齐货状态', 120), numberCol('planned', '采购数量', 100), statusCol], rows: supplierRows,
    },
    payments: {
      description: '按供应商采购单核对应付金额、全款状态及凭证。', search: '付款单号、采购单号、销售单号或供应商', listTitle: '供应商付款',
      columns: [col('no', '付款单号', 145), col('purchaseNo', '采购单号', 145), salesCol, col('supplier', '供应商', 150),
        col('currency', '币种', 75), numberCol('total', '应付金额', 135), numberCol('paid', '已付金额', 135),
        col('paidAt', '付款日期', 115), statusCol], rows: paymentRows,
    },
    receipts: {
      description: '按批次查看仓库验收入库和供应商直发签收。', search: '批次编号、采购单号、销售单号或型号', listTitle: '交付批次',
      columns: [col('no', '批次编号', 130), col('route', '交付方式', 95), col('purchaseNo', '采购单号', 145), salesCol,
        col('model', '型号', 105), col('supplier', '供应商', 135), col('date', '到货 / 发货日期', 120),
        numberCol('arrived', '到货 / 直发', 90), numberCol('accepted', '合格入库', 80),
        numberCol('rejected', '不合格', 65), numberCol('archived', '已归档', 65), numberCol('signed', '已签收', 65),
        col('photo', '交付凭证照片', 100), statusCol], rows: receiptRows,
    },
    orders: {
      description: '以销售单号为主线查看采购分配、付款、入库、出库和整单归档。', search: '销售单号、客户或型号', listTitle: '销售订单',
      columns: [col('no', '销售单号', 152), col('customer', '客户', 152), col('date', '要求交货时间', 133),
        numberCol('lineCount', '商品行数'), col('inbound', '已齐套入库行', 128), col('outbound', '已完成交付行', 128),
        statusCol], rows: orderRows,
    },
  }
  return workflowReview
}
