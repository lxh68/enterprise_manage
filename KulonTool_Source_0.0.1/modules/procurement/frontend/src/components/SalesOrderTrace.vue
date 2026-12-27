<script setup lang="ts">
import { computed, reactive, ref, shallowRef, watch } from 'vue'
import { ElButton, ElDialog, ElDrawer } from 'element-plus'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/drawer/style/css'
import type { Demand, DemandLine } from '../demandReview'
import { procurementApi, type PiPage } from '../api'
import { useModuleStore } from '../store'
import { useReviewSession } from '../reviewSession'
import { useSalesTrace } from '../traceStore'
import { buildWorkflowReview, traceSalesOrder, type TraceLine } from '../workflowReview'
import PurchaseOrderDocument from './PurchaseOrderDocument.vue'
import TraceIcon from './TraceIcon.vue'

type StatusTone = 'completed' | 'in_progress' | 'warning' | 'not_started' | 'danger'

const trace = useSalesTrace()
const review = useReviewSession()
const moduleStore = useModuleStore()
const live = computed(() => moduleStore.info?.live_sales_orders === true)

const fetched = shallowRef<Demand | null>(null)
const loading = ref(false)
const error = ref('')
const showPi = ref(false)
const piPage = ref<PiPage>()
const showMoreInfo = ref(false)
const failedImages = reactive(new Set<string>())

const sections = reactive({
  purchases: true,
  receipts: true,
  shipments: true,
  directShipments: true,
})

/** 优先使用调用方传入的最新订单；其次孚盟实时数据；最后是采购流程保存的销售单快照。 */
const order = computed<Demand | null>(() => trace.hint ?? fetched.value
  ?? review.orders.find(row => row.orderNo === trace.orderNo) ?? null)
const detail = computed(() => order.value ? traceSalesOrder(review.state, order.value) : null)

watch(() => [trace.visible, trace.opened] as const, async ([open], _, onCleanup) => {
  if (!open) return
  let current = true
  onCleanup(() => { current = false })
  fetched.value = null
  error.value = ''
  showPi.value = false
  piPage.value = undefined
  showMoreInfo.value = false
  failedImages.clear()
  loading.value = false
  if (trace.hint || !live.value) return
  loading.value = true
  try {
    const result = await procurementApi.salesOrder(trace.orderNo)
    if (!current) return
    if (result) {
      const lines = result.lines.flatMap(line => line.quantity == null ? [] : [{ ...line, quantity: line.quantity }])
      fetched.value = { ...result, status: '待采购', lines }
    } else if (!review.orders.some(row => row.orderNo === trace.orderNo)) {
      error.value = '孚盟未返回销售单 ' + trace.orderNo
    }
  } catch (reason) {
    if (current && !review.orders.some(row => row.orderNo === trace.orderNo)) {
      error.value = reason instanceof Error ? reason.message : '无法读取销售订单'
    }
  } finally {
    if (current) loading.value = false
  }
}, { immediate: true })

watch(detail, value => {
  if (!value) return
  sections.purchases = value.purchases.length > 0
  sections.receipts = value.receipts.length > 0
  sections.shipments = value.shipments.length > 0
  sections.directShipments = value.directShipments.length > 0
}, { immediate: true })

const statusTypes: Record<string, 'success' | 'warning' | 'primary' | 'info'> = {
  待管理员审核: 'warning', 待申请付款: 'warning',
  已归档: 'success', 已入库: 'success', 已付全款: 'success', 待出库: 'warning', 部分出库: 'primary', 履行中: 'primary',
  待采购: 'warning', 待付款: 'warning', 待到货: 'warning', 部分入库: 'primary', 已取消: 'info',
  直发待签收: 'warning', 部分交付: 'primary', 客户已签收: 'success', 交付完成: 'success',
}
const badge = (status: string) => statusTypes[status] ?? 'info'

function statusTone(status: string): StatusTone {
  if (['已归档', '已入库', '已付全款', '客户已签收', '交付完成', '已完成', '采购单已建齐'].includes(status)) return 'completed'
  if (['管理员审核驳回', '审批驳回', '不合格', '异常'].includes(status)) return 'danger'
  if (['履行中', '部分出库', '部分入库', '部分交付', '部分签收', '部分采购', '进行中'].includes(status)) return 'in_progress'
  if (['已取消', '未开始'].includes(status)) return 'not_started'
  return 'warning'
}

const quantity = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 6 })
const money = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const cnyRate = computed(() => {
  const value = order.value
  if (value?.currency === 'CNY') return 1
  return value?.cnyRate && Number.isFinite(value.cnyRate) && value.cnyRate > 0 ? value.cnyRate : undefined
})

const date = (value?: string) => value || '—'

function salesAmount(amount: number, currency: string) {
  const original = `${currency} ${money.format(amount)}`
  if (currency === 'CNY') return `¥${money.format(amount)}`
  const rate = currency === order.value?.currency ? cnyRate.value : undefined
  return rate ? `¥${money.format(amount * rate)}（${original}）` : original
}

const piAmounts = computed(() => piPage.value?.amounts ?? order.value?.pi?.amounts)

/** 顶部订单金额展示：严格沿用原有币种、金额及汇率换算逻辑，不重新发明计算公式。 */
const orderAmountDisplay = computed(() => {
  const current = order.value
  if (!current) return { primary: '—', secondary: '' }
  const rawAmount = current.productTotal ?? piAmounts.value?.total ?? null
  const currency = (current.productTotal != null ? current.currency : piAmounts.value?.currency) || current.currency || ''
  if (rawAmount == null || !Number.isFinite(rawAmount)) return { primary: '—', secondary: '' }
  const original = `${currency} ${money.format(rawAmount)}`.trim()
  if (currency === 'CNY') {
    return { primary: `¥${money.format(rawAmount)}`, secondary: '' }
  }
  const rate = currency === current.currency ? cnyRate.value : undefined
  if (rate) {
    return { primary: `¥${money.format(rawAmount * rate)}`, secondary: `(${original})` }
  }
  return { primary: original, secondary: '' }
})

/** 订单级真实数量汇总（均按 traceSalesOrder 限定在本销售单范围内，避免跨单合并采购重复计算）。 */
const totals = computed(() => {
  const value = detail.value
  const lines = value?.lines ?? []
  const demand = lines.reduce((acc, line) => acc + line.quantity, 0)
  const purchased = lines.reduce((acc, line) => acc + Math.min(line.purchased, line.quantity), 0)
  const remaining = lines.reduce((acc, line) => acc + line.remaining, 0)
  const purchaseRate = demand > 0 ? Math.min(100, Math.round((purchased / demand) * 100)) : 0
  const units = [...new Set(lines.map(l => l.unit).filter(Boolean))]
  const unitLabel = units.length === 1 ? units[0]! : '件'
  return {
    demand,
    purchased,
    remaining,
    purchaseRate,
    unitLabel,
  }
})

/** 顶部第 4 项「当前待处理」动态口径：严格按实际订单生命周期阶段与现有字段计算。 */
const procurementStatus = computed(() => totals.value.demand > 0 && !totals.value.remaining
  ? '采购单已建齐' : totals.value.purchased ? '部分采购' : '待采购')
const pendingBanner = computed(() => {
  const value = detail.value
  if (!value || !value.lines.length) {
    return { number: '0', unitText: '暂无商品明细', subText: '', tone: 'not_started' as StatusTone, icon: 'cart' as const }
  }
  const activePurchases = value.purchases.filter(row => row.status !== '已取消')
  const rejectedPurchases = activePurchases.filter(row => row.status === '管理员审核驳回' || row.status === '审批驳回')
  const t = totals.value

  if (t.remaining > 0) {
    return {
      number: quantity.format(t.remaining),
      unitText: `${t.unitLabel}待采购`,
      subText: t.purchased > 0 ? `已采购 ${quantity.format(t.purchased)} ${t.unitLabel}` : '',
      tone: 'warning' as StatusTone,
      icon: 'cart' as const,
    }
  }
  if (rejectedPurchases.length > 0) {
    return {
      number: String(rejectedPurchases.length),
      unitText: '张采购单需修改/重提',
      subText: rejectedPurchases[0]?.status ?? '',
      tone: 'danger' as StatusTone,
      icon: 'cart' as const,
    }
  }
  const unpaidPurchases = activePurchases.filter(row => !row.paidAt)
  if (unpaidPurchases.length > 0) {
    const pendingReview = unpaidPurchases.some(row => row.status === '待管理员审核' || row.status === '待审批')
    return {
      number: String(unpaidPurchases.length),
      unitText: pendingReview ? '张采购单待审核/付款' : '张采购单待付款',
      subText: '',
      tone: 'warning' as StatusTone,
      icon: 'payment' as const,
    }
  }
  return {
    number: '0',
    unitText: `${t.unitLabel}待采购 · 采购付款已完成`,
    subText: '',
    tone: 'completed' as StatusTone,
    icon: 'delivery' as const,
  }
})

export interface FlowStage {
  index: number
  key: string
  label: string
  statusText: string
  metricText: string
  tone: StatusTone
}

/** 销售需求、采购和付款进度。 */
const flowStages = computed<FlowStage[]>(() => {
  const value = detail.value
  if (!value) return []
  const lines = value.lines
  const totalLines = lines.length
  const activePurchases = value.purchases.filter(row => row.status !== '已取消')
  const t = totals.value

  // 1. 销售需求
  const stage1Done = totalLines > 0 && t.demand > 0
  const stage1: FlowStage = {
    index: 1,
    key: 'demand',
    label: '销售需求',
    statusText: stage1Done ? '已完成' : '待确认',
    metricText: `${totalLines} 行`,
    tone: stage1Done ? 'completed' : 'warning',
  }

  // 2. 采购建单
  const purchasedLinesCount = lines.filter(l => l.remaining === 0 && l.purchased >= l.quantity).length
  const allLinesPurchased = stage1Done && purchasedLinesCount === totalLines
  const hasPurchaseRejected = activePurchases.some(p => p.status === '管理员审核驳回')
  const hasPurchasePendingReview = activePurchases.some(p => p.status === '待管理员审核')
  const hasAnyPurchase = activePurchases.length > 0 || t.purchased > 0

  let stage2Tone: StatusTone = 'not_started'
  let stage2Text = '未开始'
  if (!stage1Done) {
    stage2Tone = 'not_started'
    stage2Text = '未开始'
  } else if (hasPurchaseRejected) {
    stage2Tone = 'danger'
    stage2Text = '审核驳回'
  } else if (allLinesPurchased && !hasPurchasePendingReview && activePurchases.length > 0) {
    stage2Tone = 'completed'
    stage2Text = '已完成'
  } else if (allLinesPurchased && hasPurchasePendingReview) {
    stage2Tone = 'in_progress'
    stage2Text = '待审核'
  } else if (hasAnyPurchase) {
    stage2Tone = 'in_progress'
    stage2Text = '进行中'
  } else {
    stage2Tone = 'in_progress'
    stage2Text = '进行中'
  }
  const stage2: FlowStage = {
    index: 2,
    key: 'purchase',
    label: '采购建单',
    statusText: stage2Text,
    metricText: `${purchasedLinesCount} / ${totalLines} 行`,
    tone: stage2Tone,
  }

  // 3. 付款（所有需求必须已建采购单且所有有效采购单均已付款才算已完成）
  const paidPurchasesCount = activePurchases.filter(p => Boolean(p.paidAt)).length
  const hasPaymentRejected = activePurchases.some(p => p.status === '审批驳回')
  const hasPaymentActivity = paidPurchasesCount > 0
    || activePurchases.some(p => ['待申请付款', '待审批', '待付款'].includes(p.status))

  let stage3Tone: StatusTone = 'not_started'
  let stage3Text = '未开始'
  if (hasPaymentRejected) {
    stage3Tone = 'danger'
    stage3Text = '审批驳回'
  } else if (allLinesPurchased && activePurchases.length > 0 && paidPurchasesCount === activePurchases.length) {
    stage3Tone = 'completed'
    stage3Text = '已完成'
  } else if (paidPurchasesCount > 0 || (stage2Tone === 'completed' && activePurchases.length > 0) || hasPaymentActivity) {
    stage3Tone = 'in_progress'
    stage3Text = '进行中'
  }
  const stage3: FlowStage = {
    index: 3,
    key: 'payment',
    label: '付款齐货',
    statusText: stage3Text,
    metricText: activePurchases.length ? `${paidPurchasesCount} / ${activePurchases.length} 张` : '0 张',
    tone: stage3Tone,
  }

  return [stage1, stage2, stage3]
})

function lineStatusInfo(line: TraceLine): { label: string; tone: StatusTone } {
  if (line.purchased >= line.quantity && line.quantity > 0) {
    return { label: '采购单已建齐', tone: 'completed' }
  }
  if (line.purchased > 0) {
    return { label: '部分采购', tone: 'in_progress' }
  }
  return { label: '待采购', tone: 'warning' }
}

const enrichedLines = computed(() => {
  const currentOrder = order.value
  const currentDetail = detail.value
  if (!currentOrder || !currentDetail) return []
  const rawById = new Map<string, DemandLine>(currentOrder.lines.map(l => [l.id, l]))
  return currentDetail.lines.map(line => {
    const raw = rawById.get(line.id)
    const maybeImage = (raw as (DemandLine & { imageUrl?: string; image?: string }) | undefined)
    const imageUrl = line.imageUrl || maybeImage?.imageUrl || maybeImage?.image || ''
    const purchaseRate = line.quantity > 0
      ? Math.min(100, Math.round((Math.min(line.purchased, line.quantity) / line.quantity) * 100))
      : 0
    return {
      ...line,
      brand: raw?.brand || '',
      spec: raw?.spec || '',
      price: raw?.price ?? null,
      amount: raw?.amount ?? null,
      imageUrl,
      purchaseRate,
      lineStatus: lineStatusInfo(line),
    }
  })
})

/** 环形图与柱状图数据计算 */
const chartMetrics = computed(() => {
  const stages = flowStages.value
  const completedStages = stages.filter(s => s.tone === 'completed').length
  const inProgressStages = stages.filter(s => s.tone === 'in_progress' || s.tone === 'warning' || s.tone === 'danger').length
  const notStartedStages = stages.filter(s => s.tone === 'not_started').length

  const t = totals.value
  const radius = 38
  const circumference = 2 * Math.PI * radius
  const completedArc = (t.purchaseRate / 100) * circumference

  // 柱状图刻度：优先按 4 等分或 3 等分生成整洁刻度（如 600->600/450/300/150/0，200->200/150/100/50/0，150->150/100/50/0）
  const maxVal = Math.max(t.demand, t.purchased, t.remaining, 1)
  let yMax = maxVal
  let ticks: number[] = []
  if (maxVal >= 4 && maxVal % 4 === 0) {
    const step = maxVal / 4
    ticks = [maxVal, step * 3, step * 2, step, 0]
  } else if (maxVal >= 3 && maxVal % 3 === 0) {
    const step = maxVal / 3
    ticks = [maxVal, step * 2, step, 0]
  } else {
    const step = Math.ceil(maxVal / 4)
    yMax = step * 4
    ticks = [yMax, step * 3, step * 2, step, 0]
  }

  const bars = [
    { key: 'demand', label: '需求', value: t.demand, heightPct: Math.round((t.demand / yMax) * 100), tone: 'completed' as const },
    { key: 'purchased', label: '已采购', value: t.purchased, heightPct: Math.round((t.purchased / yMax) * 100), tone: 'in_progress' as const },
    { key: 'remaining', label: '待采购', value: t.remaining, heightPct: Math.round((t.remaining / yMax) * 100), tone: 'warning' as const },
  ]

  return {
    radius,
    circumference,
    completedArc,
    completedStages,
    inProgressStages,
    notStartedStages,
    ticks,
    bars,
  }
})

// 关联采购单单据详情查看（只读）
const purchaseOpen = ref(false)
const purchaseNo = ref('')
const purchaseRow = computed(() => {
  if (!purchaseNo.value) return undefined
  try {
    return buildWorkflowReview(review.state, review.orders)['supplier-lists'].rows.find(row => row.id === purchaseNo.value)
  } catch {
    return undefined
  }
})
function openPurchase(id: string) {
  purchaseNo.value = id
  purchaseOpen.value = true
}

// PI 附件预览
const piLoading = ref(false)
const piError = ref('')
const piZoom = ref(false)
let piRequest = 0
watch(showPi, open => {
  if (!open) {
    piRequest += 1
    piLoading.value = false
  }
}, { flush: 'sync' })

async function viewPi() {
  piPage.value = undefined
  piZoom.value = false
  piError.value = ''
  showPi.value = true
  if (order.value?.pi?.originalPdf) await loadPiPage(1)
}
async function loadPiPage(page: number) {
  const current = order.value
  if (!current?.pi) return
  const request = ++piRequest
  const opened = trace.opened
  const isCurrent = () => request === piRequest && trace.visible && trace.opened === opened && showPi.value
  piLoading.value = true
  piError.value = ''
  try {
    if (live.value) {
      const result = await procurementApi.salesOrderPi(current.orderNo, page)
      if (isCurrent()) piPage.value = result
    } else {
      const documentId = current.pi.documentId
      const data = documentId ? { page, documentId } : { page }
      const result = await window.tkwry?.invoke('procurement_rpc', { payload: { action: 'reviewPiPage', data } }) as
        { ok: boolean; result?: PiPage; message?: string } | undefined
      if (!isCurrent()) return
      if (!result?.ok || !result.result) throw new Error(result?.message || '请在本地客户端预览 PDF 原件')
      piPage.value = result.result
    }
  } catch (reason) {
    if (isCurrent()) piError.value = reason instanceof Error ? reason.message : '无法预览 PDF 原件'
  } finally {
    if (isCurrent()) piLoading.value = false
  }
}
</script>

<template>
  <ElDrawer
    v-model="trace.visible"
    size="min(1040px, 96vw)"
    class="sales-trace-drawer"
    :show-close="false"
    append-to-body
  >
    <template #header>
      <div class="trace-header-bar">
        <div class="trace-title">
          <span class="trace-title-accent" aria-hidden="true" />
          <span class="trace-title-label">销售订单采购进度</span>
          <strong class="trace-title-no">{{ trace.orderNo }}</strong>
          <span v-if="detail" class="trace-status-pill" :class="'tone-' + statusTone(procurementStatus)">
            {{ procurementStatus }}
          </span>
        </div>
        <div class="trace-header-actions">
          <button v-if="order?.pi" type="button" class="trace-pi-btn" @click="viewPi">
            <TraceIcon name="pdf" :size="16" />
            <span>{{ order.pi.originalPdf ? '查看 PI (PDF)' : '查看 PI' }}</span>
          </button>
          <button type="button" class="trace-close-btn" aria-label="关闭销售订单采购进度抽屉" title="关闭" @click="trace.visible = false">
            <TraceIcon name="close" :size="18" />
          </button>
        </div>
      </div>
    </template>

    <p v-if="loading && !order" class="trace-message" role="status">正在读取销售订单…</p>
    <p v-else-if="error" class="trace-message trace-error" role="alert">{{ error }}</p>

    <div v-else-if="order && detail" class="trace-body">
      <!-- 三、顶部订单概览（4项核心指标） -->
      <section class="trace-overview" aria-label="顶部订单概览">
        <div class="trace-overview-group">
          <div class="trace-overview-item">
            <span class="trace-overview-icon">
              <TraceIcon name="customer" :size="20" />
            </span>
            <div class="trace-overview-content">
              <span class="trace-overview-label">客户</span>
              <strong class="trace-overview-value" :title="order.customer || '—'">{{ order.customer || '—' }}</strong>
            </div>
          </div>

          <div class="trace-overview-item">
            <span class="trace-overview-icon">
              <TraceIcon name="money" :size="20" />
            </span>
            <div class="trace-overview-content">
              <span class="trace-overview-label">订单金额</span>
              <strong class="trace-overview-value">{{ orderAmountDisplay.primary }}</strong>
              <small v-if="orderAmountDisplay.secondary" class="trace-overview-sub">{{ orderAmountDisplay.secondary }}</small>
            </div>
          </div>

          <div class="trace-overview-item">
            <span class="trace-overview-icon">
              <TraceIcon name="product" :size="20" />
            </span>
            <div class="trace-overview-content">
              <span class="trace-overview-label">商品行数</span>
              <strong class="trace-overview-value">{{ detail.lines.length }} <span class="trace-overview-unit">行</span></strong>
            </div>
          </div>
        </div>

        <div class="trace-pending-card" :class="'tone-' + pendingBanner.tone">
          <span class="trace-pending-icon">
            <TraceIcon :name="pendingBanner.icon" :size="22" />
          </span>
          <div class="trace-pending-content">
            <span class="trace-pending-label">当前待处理</span>
            <div class="trace-pending-main">
              <strong class="trace-pending-num">{{ pendingBanner.number }}</strong>
              <span class="trace-pending-unit">{{ pendingBanner.unitText }}</span>
            </div>
            <small v-if="pendingBanner.subText" class="trace-pending-sub">{{ pendingBanner.subText }}</small>
          </div>
        </div>
      </section>

      <!-- 四、横向销售流程进度（5个阶段） -->
      <section class="trace-flow-bar" aria-label="采购进度">
        <ol class="trace-flow-list">
          <li
            v-for="(stage, idx) in flowStages"
            :key="stage.key"
            class="trace-flow-node"
            :class="'tone-' + stage.tone"
          >
            <div class="trace-flow-track">
              <span
                class="trace-flow-line trace-flow-line-prev"
                :class="{
                  'is-hidden': idx === 0,
                  'is-done': idx > 0 && flowStages[idx - 1]?.tone === 'completed' && stage.tone === 'completed',
                  'is-active': idx > 0 && flowStages[idx - 1]?.tone === 'completed' && stage.tone !== 'completed',
                }"
              />
              <span class="trace-flow-dot">
                <TraceIcon v-if="stage.tone === 'completed'" name="check" :size="14" />
                <TraceIcon v-else-if="stage.tone === 'danger'" name="alert" :size="14" />
                <span v-else>{{ stage.index }}</span>
              </span>
              <span
                class="trace-flow-line trace-flow-line-next"
                :class="{
                  'is-hidden': idx === flowStages.length - 1,
                  'is-done': stage.tone === 'completed' && flowStages[idx + 1]?.tone === 'completed',
                  'is-active': stage.tone === 'completed' && flowStages[idx + 1]?.tone !== 'completed',
                }"
              />
            </div>
            <strong class="trace-flow-title">{{ stage.label }}</strong>
            <span class="trace-status-pill trace-flow-tag" :class="'tone-' + stage.tone">{{ stage.statusText }}</span>
            <small class="trace-flow-metric">{{ stage.metricText }}</small>
          </li>
        </ol>
      </section>

      <!-- 五、左右分栏布局（50% : 50%） -->
      <div class="trace-split-grid">
        <!-- 左侧：商品采购情况 + 采购可视化 -->
        <section class="trace-panel trace-panel-left" aria-label="商品采购情况">
          <header class="trace-panel-head">
            <div class="trace-panel-title">
              <span class="trace-section-icon"><TraceIcon name="package" :size="18" /></span>
              <h3>商品采购情况</h3>
            </div>
            <span class="trace-panel-meta">共 {{ detail.lines.length }} 个商品行</span>
          </header>

          <p v-if="!enrichedLines.length" class="trace-empty-inline">该销售单暂无可采购商品行</p>

          <div v-else class="trace-product-list">
            <article v-for="item in enrichedLines" :key="item.id" class="trace-product-card">
              <div class="trace-product-top">
                <div class="trace-product-media">
                  <img
                    v-if="item.imageUrl && !failedImages.has(item.id)"
                    :src="item.imageUrl"
                    :alt="item.model"
                    class="trace-product-img"
                    @error="failedImages.add(item.id)"
                  >
                  <div v-else class="trace-product-img-fallback" aria-hidden="true">
                    <TraceIcon name="package" :size="24" />
                  </div>
                </div>
                <div class="trace-product-identity">
                  <div class="trace-product-title-row">
                    <strong class="trace-product-model">{{ item.model || '—' }}</strong>
                    <span class="trace-status-pill" :class="'tone-' + item.lineStatus.tone">
                      {{ item.lineStatus.label }}
                    </span>
                  </div>
                  <p class="trace-product-desc">
                    {{ [item.name, item.spec, item.code].filter(Boolean).join(' · ') || '—' }}
                  </p>
                  <p v-if="item.due || item.brand" class="trace-product-meta">
                    <span v-if="item.brand">品牌：{{ item.brand }}</span>
                    <span v-if="item.due">要求交期：{{ date(item.due) }}</span>
                  </p>
                </div>
              </div>

              <div class="trace-product-metrics">
                <div class="trace-metric-cell">
                  <span class="trace-metric-label">需求数量</span>
                  <strong class="trace-metric-val">{{ quantity.format(item.quantity) }}</strong>
                  <small v-if="item.unit" class="trace-metric-unit">{{ item.unit }}</small>
                </div>
                <div class="trace-metric-cell">
                  <span class="trace-metric-label">已采购</span>
                  <strong class="trace-metric-val">{{ quantity.format(item.purchased) }}</strong>
                </div>
                <div class="trace-metric-cell" :class="{ 'is-highlight-pending': item.remaining > 0 }">
                  <span class="trace-metric-label">待采购</span>
                  <strong class="trace-metric-val">{{ quantity.format(item.remaining) }}</strong>
                </div>
              </div>

              <div class="trace-progress-row">
                <span class="trace-progress-label">采购建单完成率</span>
                <div class="trace-progress-track" role="progressbar" :aria-valuenow="item.purchaseRate" aria-valuemin="0" aria-valuemax="100">
                  <div
                    class="trace-progress-fill"
                    :class="item.purchaseRate >= 100 ? 'is-complete' : item.purchaseRate > 0 ? 'is-active' : ''"
                    :style="{ width: item.purchaseRate + '%' }"
                  />
                </div>
                <strong class="trace-progress-pct">{{ item.purchaseRate }}%</strong>
              </div>
            </article>
          </div>

          <!-- 商品采购可视化（订单级真实数据汇总） -->
          <div v-if="enrichedLines.length && totals.demand > 0" class="trace-charts-grid">
            <div class="trace-chart-card">
              <div class="trace-chart-head">
                <h4>订单采购进度</h4>
              </div>
              <div class="trace-donut-wrap">
                <div class="trace-donut-figure">
                  <svg viewBox="0 0 100 100" class="trace-donut-svg" aria-hidden="true">
                    <circle cx="50" cy="50" :r="chartMetrics.radius" class="trace-donut-track" />
                    <circle
                      v-if="totals.purchaseRate > 0"
                      cx="50"
                      cy="50"
                      :r="chartMetrics.radius"
                      class="trace-donut-arc"
                      :class="totals.purchaseRate >= 100 ? 'is-complete' : 'is-active'"
                      :stroke-dasharray="`${chartMetrics.completedArc} ${chartMetrics.circumference}`"
                    />
                  </svg>
                  <div class="trace-donut-center">
                    <strong>{{ totals.purchaseRate }}%</strong>
                    <span>采购建单完成率</span>
                  </div>
                </div>
                <ul class="trace-donut-legend">
                  <li>
                    <span class="trace-legend-dot is-completed" />
                    <span class="trace-legend-name">已完成</span>
                    <strong>{{ chartMetrics.completedStages }} 项</strong>
                  </li>
                  <li>
                    <span class="trace-legend-dot is-in-progress" />
                    <span class="trace-legend-name">进行中</span>
                    <strong>{{ chartMetrics.inProgressStages }} 项</strong>
                  </li>
                  <li>
                    <span class="trace-legend-dot is-not-started" />
                    <span class="trace-legend-name">未开始</span>
                    <strong>{{ chartMetrics.notStartedStages }} 项</strong>
                  </li>
                </ul>
              </div>
            </div>

            <div class="trace-chart-card">
              <div class="trace-chart-head">
                <h4>数量对比 ({{ totals.unitLabel }})</h4>
              </div>
              <div class="trace-bars-wrap">
                <div class="trace-bars-yaxis" aria-hidden="true">
                  <span v-for="tick in chartMetrics.ticks" :key="tick">{{ quantity.format(tick) }}</span>
                </div>
                <div class="trace-bars-stage">
                  <div v-for="bar in chartMetrics.bars" :key="bar.key" class="trace-bar-col">
                    <div class="trace-bar-plot">
                      <strong class="trace-bar-val" :class="'tone-' + bar.tone">{{ quantity.format(bar.value) }}</strong>
                      <div
                        class="trace-bar-pillar"
                        :class="'tone-' + bar.tone"
                        :style="{ height: Math.max(bar.value > 0 ? 10 : 3, bar.heightPct) + '%' }"
                      />
                    </div>
                    <span class="trace-bar-label">{{ bar.label }}</span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        <!-- 右侧：订单基本信息 + 业务关联记录 -->
        <div class="trace-right-col">
          <!-- 右侧上方：订单基本信息 -->
          <section class="trace-panel trace-panel-info" aria-label="订单基本信息">
            <header class="trace-panel-head">
              <div class="trace-panel-title">
                <span class="trace-section-icon"><TraceIcon name="document" :size="18" /></span>
                <h3>订单基本信息</h3>
              </div>
              <button type="button" class="trace-expand-btn" @click="showMoreInfo = !showMoreInfo">
                <span>{{ showMoreInfo ? '收起' : '展开更多' }}</span>
                <TraceIcon name="chevron" :size="15" :class="{ 'is-rotated': showMoreInfo }" />
              </button>
            </header>

            <dl class="trace-info-grid">
              <div>
                <dt>客户名称</dt>
                <dd :title="order.customer || '—'">{{ order.customer || '—' }}</dd>
              </div>
              <div>
                <dt>国家 / 地区</dt>
                <dd>{{ order.country || '—' }}</dd>
              </div>
              <div>
                <dt>业务员</dt>
                <dd>{{ order.salesperson || '—' }}</dd>
              </div>
              <div>
                <dt>贸易条款</dt>
                <dd>{{ order.tradeTerms || '—' }}</dd>
              </div>
              <div>
                <dt>结算汇率</dt>
                <dd>{{ cnyRate && order.currency !== 'CNY' ? `1 ${order.currency} = ${cnyRate} CNY` : (order.currency || '—') }}</dd>
              </div>
              <div>
                <dt>商品金额合计</dt>
                <dd>{{ order.productTotal == null ? '—' : salesAmount(order.productTotal, order.currency) }}</dd>
              </div>
              <div>
                <dt>要求交货时间</dt>
                <dd>{{ date(order.deliveryDate) }}</dd>
              </div>
              <template v-if="showMoreInfo">
                <div>
                  <dt>销售单号</dt>
                  <dd>{{ order.orderNo || '—' }}</dd>
                </div>
                <div>
                  <dt>结算币种</dt>
                  <dd>{{ order.currency || '—' }}</dd>
                </div>
                <div>
                  <dt>当前采购状态</dt>
                  <dd>{{ procurementStatus || '—' }}</dd>
                </div>
                <div v-if="piAmounts">
                  <dt>PI 总金额</dt>
                  <dd>{{ salesAmount(piAmounts.total, piAmounts.currency) }}</dd>
                </div>
                <div v-if="order.pi?.fileName">
                  <dt>PI 附件</dt>
                  <dd>{{ order.pi.fileName }}</dd>
                </div>
              </template>
            </dl>
          </section>

          <!-- 右侧下方：业务关联记录（只读跟踪，严禁任何新建入口） -->
          <section class="trace-panel trace-panel-records" aria-label="业务关联记录">
            <header class="trace-panel-head">
              <div class="trace-panel-title">
                <span class="trace-section-icon"><TraceIcon name="records" :size="18" /></span>
                <h3>业务关联记录</h3>
              </div>
              <span class="trace-panel-meta">按业务阶段查看明细</span>
            </header>

            <div class="trace-records-stack">
              <!-- 1. 采购单 -->
              <div class="trace-record-box">
                <button
                  type="button"
                  class="trace-record-head"
                  :aria-expanded="sections.purchases"
                  @click="sections.purchases = !sections.purchases"
                >
                  <span class="trace-record-icon"><TraceIcon name="shopping" :size="18" /></span>
                  <div class="trace-record-summary">
                    <div class="trace-record-title-line">
                      <strong>采购单</strong>
                      <span class="trace-record-count">{{ detail.purchases.length }} 张</span>
                    </div>
                    <span v-if="!detail.purchases.length" class="trace-record-empty">暂无采购单</span>
                  </div>
                  <TraceIcon name="chevron" :size="16" class="trace-record-chevron" :class="{ 'is-rotated': sections.purchases }" />
                </button>

                <div v-if="sections.purchases && detail.purchases.length" class="trace-record-body">
                  <div v-for="po in detail.purchases" :key="po.id" class="trace-record-item">
                    <div class="trace-record-item-top">
                      <button type="button" class="trace-link" @click="openPurchase(po.id)">{{ po.id }}</button>
                      <span class="trace-status-pill" :class="'tone-' + statusTone(po.status)">{{ po.status }}</span>
                    </div>
                    <div class="trace-record-item-meta">
                      <span>供应商：<strong>{{ po.supplier || '—' }}</strong></span>
                      <span>日期：{{ date(po.date) }}</span>
                      <span>分配本单：<strong>{{ quantity.format(po.allocated) }}</strong></span>
                      <span>本单金额：<strong>{{ po.currency }} {{ money.format(po.amount) }}</strong></span>
                      <span>付款：{{ po.paidAt ? '已付 ' + po.paidAt : po.status === '已取消' ? '—' : po.status }}</span>
                    </div>
                  </div>
                </div>
              </div>

            </div>
          </section>
        </div>
      </div>
    </div>

    <p v-else class="trace-message" role="status">{{ loading ? '正在读取销售订单…' : '未找到销售单 ' + trace.orderNo }}</p>

    <ElDialog v-model="purchaseOpen" title="采购订单详情" width="min(1208px, calc(100% - 32px))" top="3vh" class="purchase-order-detail-dialog" append-to-body destroy-on-close>
      <PurchaseOrderDocument v-if="purchaseRow" :order="purchaseRow" :status-type="badge(purchaseRow.status)" />
      <p v-else class="trace-message">采购单 {{ purchaseNo }} 尚未同步，请稍后重试。</p>
    </ElDialog>

    <ElDialog v-model="showPi" :title="order?.pi?.fileName || 'PI 附件'" width="min(960px, calc(100% - 32px))" top="4vh" append-to-body>
      <div v-if="piPage" class="trace-pdf-tools">
        <ElButton :disabled="piLoading || piPage.page <= 1" @click="loadPiPage(piPage.page - 1)">上一页</ElButton>
        <span>{{ piPage.page }} / {{ piPage.pages }}</span>
        <ElButton :disabled="piLoading || piPage.page >= piPage.pages" @click="loadPiPage(piPage.page + 1)">下一页</ElButton>
        <ElButton @click="piZoom = !piZoom">{{ piZoom ? '适合窗口' : '放大' }}</ElButton>
      </div>
      <p v-if="piLoading" role="status">正在读取 PDF…</p>
      <p v-if="piError" class="trace-error" role="alert">{{ piError }}</p>
      <div v-if="piPage" class="trace-pdf-scroll" :class="{ 'trace-pdf-zoomed': piZoom }">
        <img :src="'data:image/jpeg;base64,' + piPage.image" :alt="`PI PDF 第 ${piPage.page} 页`">
      </div>
      <p v-else-if="!piLoading && !piError && order?.pi" class="trace-message">{{ order.pi.fileName }} · 演练样例无 PDF 原件</p>
    </ElDialog>
  </ElDrawer>
</template>

<style scoped>
.trace-header-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
}
.trace-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  min-width: 0;
  color: #182230;
}
.trace-title-accent {
  width: 3px;
  height: 18px;
  border-radius: 2px;
  background: #087F5B;
  flex-shrink: 0;
}
.trace-title-label {
  font-size: 15px;
  font-weight: 600;
  color: #344054;
}
.trace-title-no {
  font-size: 20px;
  font-weight: 700;
  color: #182230;
  letter-spacing: 0.2px;
  overflow-wrap: anywhere;
}
.trace-header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.trace-pi-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  border: 1px solid #E2E8F0;
  border-radius: 6px;
  background: #FFFFFF;
  color: #182230;
  font-size: 13px;
  font-weight: 500;
  transition: border-color 0.15s, background-color 0.15s;
}
.trace-pi-btn:hover {
  border-color: #087F5B;
  color: #087F5B;
  background: #F8FAFC;
}
.trace-close-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: #667085;
}
.trace-close-btn:hover {
  background: #F2F4F7;
  color: #182230;
}

/* 状态胶囊 */
.trace-status-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 2px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  white-space: nowrap;
}
.trace-status-pill.tone-completed {
  background: #DCFCE7;
  color: #16A34A;
}
.trace-status-pill.tone-in_progress {
  background: #DBEAFE;
  color: #2563EB;
}
.trace-status-pill.tone-warning {
  background: #FFEDD5;
  color: #EA7600;
}
.trace-status-pill.tone-not_started {
  background: #F2F4F7;
  color: #667085;
}
.trace-status-pill.tone-danger {
  background: #FEE2E2;
  color: #DC2626;
}

.trace-body {
  flex: 1;
  min-height: 0;
  height: 100%;
  display: flex;
  flex-direction: column;
  gap: 11px;
  color: #182230;
}

:global(.sales-trace-drawer .el-drawer__header) {
  margin-bottom: 0;
  padding: 12px 18px;
  border-bottom: 1px solid #E2E8F0;
}

:global(.sales-trace-drawer .el-drawer__body) {
  display: flex;
  flex-direction: column;
  padding: 12px 18px 14px;
  overflow: hidden;
}

/* 顶部订单概览：自适应内容高度，不参与无意义拉伸 */
.trace-overview {
  flex-shrink: 0;
  display: grid;
  grid-template-columns: minmax(0, 2.35fr) minmax(210px, 1fr);
  gap: 12px;
  align-items: stretch;
}
.trace-overview-group {
  display: grid;
  grid-template-columns: minmax(0, 1.3fr) minmax(0, 1.15fr) minmax(105px, 0.75fr);
  border: 1px solid #E2E8F0;
  border-radius: 10px;
  background: #FFFFFF;
}
.trace-overview-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  min-width: 0;
}
.trace-overview-item + .trace-overview-item {
  border-left: 1px solid #E2E8F0;
}
.trace-overview-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 9px;
  background: #EAF6F2;
  color: #087F5B;
  flex-shrink: 0;
}
.trace-overview-content {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.trace-overview-label {
  font-size: 12px;
  color: #667085;
}
.trace-overview-value {
  margin-top: 2px;
  font-size: 17px;
  font-weight: 700;
  color: #182230;
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
}
.trace-overview-unit {
  font-size: 14px;
  font-weight: 600;
}
.trace-overview-sub {
  margin-top: 1px;
  font-size: 12px;
  color: #667085;
  font-variant-numeric: tabular-nums;
}

.trace-pending-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  border-radius: 10px;
  border: 1px solid #FED7AA;
  background: #FFF7ED;
}
.trace-pending-card.tone-completed {
  border-color: #BBF7D0;
  background: #F0FDF4;
}
.trace-pending-card.tone-danger {
  border-color: #FECACA;
  background: #FEF2F2;
}
.trace-pending-card.tone-not_started {
  border-color: #E2E8F0;
  background: #F8FAFC;
}
.trace-pending-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 9px;
  background: rgba(234, 118, 0, 0.12);
  color: #EA7600;
  flex-shrink: 0;
}
.trace-pending-card.tone-completed .trace-pending-icon {
  background: rgba(22, 163, 74, 0.12);
  color: #16A34A;
}
.trace-pending-card.tone-danger .trace-pending-icon {
  background: rgba(220, 38, 38, 0.12);
  color: #DC2626;
}
.trace-pending-content {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.trace-pending-label {
  font-size: 12px;
  font-weight: 600;
  color: #182230;
}
.trace-pending-main {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 2px;
}
.trace-pending-num {
  font-size: 24px;
  font-weight: 800;
  line-height: 1.1;
  color: #EA7600;
  font-variant-numeric: tabular-nums;
}
.trace-pending-card.tone-completed .trace-pending-num {
  color: #16A34A;
}
.trace-pending-card.tone-danger .trace-pending-num {
  color: #DC2626;
}
.trace-pending-unit {
  font-size: 14px;
  font-weight: 600;
  color: #9A3412;
}
.trace-pending-card.tone-completed .trace-pending-unit {
  color: #166534;
}
.trace-pending-card.tone-danger .trace-pending-unit {
  color: #991B1B;
}
.trace-pending-sub {
  margin-top: 2px;
  font-size: 12px;
  color: #667085;
}

/* 横向5阶段流程进度：自适应内容高度，不参与无意义拉伸 */
.trace-flow-bar {
  flex-shrink: 0;
  padding: 12px 12px 10px;
  border: 1px solid #E2E8F0;
  border-radius: 10px;
  background: #FFFFFF;
}
.trace-flow-list {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin: 0;
  padding: 0;
  list-style: none;
}
.trace-flow-node {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  min-width: 0;
}
.trace-flow-track {
  display: flex;
  align-items: center;
  width: 100%;
  margin-bottom: 8px;
}
.trace-flow-line {
  flex: 1;
  height: 2px;
  background: #E2E8F0;
}
.trace-flow-line.is-hidden {
  visibility: hidden;
}
.trace-flow-line.is-done {
  background: #16A34A;
}
.trace-flow-line.is-active {
  background: linear-gradient(90deg, #16A34A 0%, #2563EB 100%);
}
.trace-flow-dot {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: 1.5px solid #D0D5DD;
  background: #FFFFFF;
  color: #667085;
  font-size: 12px;
  font-weight: 700;
  flex-shrink: 0;
}
.trace-flow-node.tone-completed .trace-flow-dot {
  border-color: #16A34A;
  background: #16A34A;
  color: #FFFFFF;
}
.trace-flow-node.tone-in_progress .trace-flow-dot {
  border-color: #2563EB;
  background: #2563EB;
  color: #FFFFFF;
}
.trace-flow-node.tone-warning .trace-flow-dot {
  border-color: #EA7600;
  background: #FFF7ED;
  color: #EA7600;
}
.trace-flow-node.tone-danger .trace-flow-dot {
  border-color: #DC2626;
  background: #DC2626;
  color: #FFFFFF;
}
.trace-flow-title {
  font-size: 13px;
  font-weight: 600;
  color: #182230;
}
.trace-flow-node.tone-completed .trace-flow-title {
  color: #087F5B;
}
.trace-flow-node.tone-in_progress .trace-flow-title {
  color: #2563EB;
}
.trace-flow-node.tone-not_started .trace-flow-title {
  color: #667085;
}
.trace-flow-tag {
  margin-top: 4px;
}
.trace-flow-metric {
  margin-top: 3px;
  font-size: 11px;
  color: #667085;
  font-variant-numeric: tabular-nums;
}

/* 左右 50% : 50% 分栏：合理使用剩余可用高度，按内容与展开状态动态分配 */
.trace-split-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  grid-template-rows: minmax(0, 1fr);
  gap: 12px;
  align-items: stretch;
  overflow: hidden;
}
.trace-panel-left {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
  overflow: hidden;
}
.trace-right-col {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
  min-height: 0;
  height: 100%;
  overflow: hidden;
}
.trace-panel-info {
  flex: 0 0 auto;
}
.trace-panel-records {
  flex: 0 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.trace-panel {
  padding: 13px 15px;
  border: 1px solid #E2E8F0;
  border-radius: 10px;
  background: #FFFFFF;
  min-width: 0;
}
.trace-panel-head {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}
.trace-panel-title {
  display: flex;
  align-items: center;
  gap: 8px;
}
.trace-panel-title h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: #182230;
}
.trace-section-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #087F5B;
}
.trace-panel-meta {
  font-size: 12px;
  color: #667085;
}
.trace-empty-inline {
  margin: 0;
  padding: 14px 12px;
  border-radius: 8px;
  background: #F8FAFC;
  color: #667085;
  font-size: 13px;
  text-align: center;
}

/* 左侧商品采购卡片：单商品不预留空白，多商品局部滚动且不把底部图表挤出可视区 */
.trace-product-list {
  flex: 0 1 auto;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-right: 2px;
}
.trace-product-card {
  flex-shrink: 0;
  padding: 11px 13px;
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  background: #F8FAFC;
}
.trace-product-top {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.trace-product-media {
  width: 56px;
  height: 44px;
  border-radius: 6px;
  border: 1px solid #E2E8F0;
  background: #FFFFFF;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  overflow: hidden;
}
.trace-product-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.trace-product-img-fallback {
  color: #087F5B;
  opacity: 0.78;
}
.trace-product-identity {
  flex: 1;
  min-width: 0;
}
.trace-product-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.trace-product-model {
  font-size: 15px;
  font-weight: 700;
  color: #182230;
  overflow-wrap: anywhere;
}
.trace-product-desc {
  margin: 3px 0 0;
  font-size: 12px;
  color: #667085;
  overflow-wrap: anywhere;
}
.trace-product-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  margin: 3px 0 0;
  font-size: 12px;
  color: #667085;
}

.trace-product-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid #E2E8F0;
}
.trace-metric-cell {
  display: flex;
  flex-direction: column;
  padding: 6px 8px;
  border-radius: 6px;
  min-width: 0;
}
.trace-metric-cell.is-highlight-pending {
  background: #FFF7ED;
  border: 1px solid #FED7AA;
}
.trace-metric-label {
  font-size: 12px;
  color: #667085;
}
.trace-metric-cell.is-highlight-pending .trace-metric-label {
  color: #C2410C;
  font-weight: 600;
}
.trace-metric-val {
  margin-top: 2px;
  font-size: 16px;
  font-weight: 700;
  color: #182230;
  font-variant-numeric: tabular-nums;
}
.trace-metric-cell.is-highlight-pending .trace-metric-val {
  color: #EA7600;
}
.trace-metric-unit {
  font-size: 11px;
  color: #667085;
}

.trace-progress-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 10px;
}
.trace-progress-label {
  font-size: 12px;
  color: #667085;
  flex-shrink: 0;
}
.trace-progress-track {
  flex: 1;
  height: 7px;
  border-radius: 999px;
  background: #E2E8F0;
  overflow: hidden;
}
.trace-progress-fill {
  height: 100%;
  border-radius: 999px;
  background: #98A2B3;
  transition: width 0.25s ease;
}
.trace-progress-fill.is-active {
  background: #2563EB;
}
.trace-progress-fill.is-complete {
  background: #16A34A;
}
.trace-progress-pct {
  font-size: 12px;
  font-weight: 700;
  color: #182230;
  font-variant-numeric: tabular-nums;
  min-width: 34px;
  text-align: right;
}

/* 商品采购可视化：紧随商品列表排列，存在剩余空间时优先适当增加图表高度 */
.trace-charts-grid {
  flex: 1 0 164px;
  min-height: 156px;
  margin-top: 12px;
  display: grid;
  grid-template-columns: minmax(0, 1.08fr) minmax(0, 0.92fr);
  gap: 10px;
  padding-top: 12px;
  border-top: 1px solid #E2E8F0;
  align-items: stretch;
}
.trace-chart-card {
  display: flex;
  flex-direction: column;
  padding: 11px 13px;
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  background: #F8FAFC;
  min-width: 0;
  min-height: 0;
}
.trace-chart-head {
  flex-shrink: 0;
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px;
  margin-bottom: 8px;
}
.trace-chart-head h4 {
  margin: 0;
  font-size: 13px;
  font-weight: 700;
  color: #182230;
}
.trace-donut-wrap {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.trace-donut-figure {
  position: relative;
  width: clamp(86px, 11.5vh, 112px);
  height: clamp(86px, 11.5vh, 112px);
  flex-shrink: 0;
}
.trace-donut-svg {
  width: 100%;
  height: 100%;
  transform: rotate(-90deg);
}
.trace-donut-track {
  fill: none;
  stroke: #E2E8F0;
  stroke-width: 10;
}
.trace-donut-arc {
  fill: none;
  stroke: #2563EB;
  stroke-width: 10;
  stroke-linecap: round;
}
.trace-donut-arc.is-complete {
  stroke: #16A34A;
}
.trace-donut-center {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
}
.trace-donut-center strong {
  font-size: 17px;
  font-weight: 800;
  color: #182230;
  line-height: 1.1;
}
.trace-donut-center span {
  margin-top: 3px;
  font-size: 10px;
  color: #667085;
  white-space: nowrap;
}
.trace-donut-legend {
  flex: 1;
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 10px;
  font-size: 12px;
  min-width: 0;
}
.trace-donut-legend li {
  display: flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}
.trace-donut-legend li strong {
  margin-left: auto;
  color: #182230;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.trace-legend-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
}
.trace-legend-dot.is-completed { background: #16A34A; }
.trace-legend-dot.is-in-progress { background: #2563EB; }
.trace-legend-dot.is-not-started { background: #98A2B3; }
.trace-legend-name {
  color: #667085;
  white-space: nowrap;
}

.trace-bars-wrap {
  flex: 1;
  min-height: 104px;
  display: flex;
  align-items: stretch;
  gap: 10px;
  padding-top: 4px;
}
.trace-bars-yaxis {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding-bottom: 20px;
  font-size: 11px;
  color: #667085;
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.trace-bars-stage {
  flex: 1;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  align-items: stretch;
}
.trace-bar-col {
  display: flex;
  flex-direction: column;
  align-items: center;
}
.trace-bar-plot {
  flex: 1;
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-end;
  border-bottom: 1px solid #E2E8F0;
  padding-top: 14px;
}
.trace-bar-val {
  font-size: 11px;
  font-weight: 700;
  margin-bottom: 3px;
  font-variant-numeric: tabular-nums;
}
.trace-bar-val.tone-completed { color: #087F5B; }
.trace-bar-val.tone-in_progress { color: #2563EB; }
.trace-bar-val.tone-warning { color: #EA7600; }
.trace-bar-pillar {
  width: min(28px, 65%);
  border-radius: 4px 4px 0 0;
}
.trace-bar-pillar.tone-completed { background: #087F5B; }
.trace-bar-pillar.tone-in_progress { background: #2563EB; }
.trace-bar-pillar.tone-warning { background: #EA7600; }
.trace-bar-label {
  margin-top: 4px;
  font-size: 11px;
  color: #667085;
}

/* 右侧上方：订单基本信息 */
.trace-expand-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: #667085;
  font-size: 12px;
}
.trace-expand-btn:hover {
  background: #F2F4F7;
  color: #182230;
}
.trace-info-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px 14px;
  margin: 0;
}
.trace-info-grid dt {
  font-size: 12px;
  color: #667085;
}
.trace-info-grid dd {
  margin: 2px 0 0;
  font-size: 13px;
  font-weight: 600;
  color: #182230;
  overflow-wrap: anywhere;
}

/* 右侧下方：业务关联记录 —— 紧凑纵向排列、固定间距，展开超出时局部滚动，空状态自然收缩 */
.trace-records-stack {
  flex: 0 1 auto;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  gap: 10px;
  padding-right: 2px;
}
.trace-record-box {
  flex: 0 0 auto;
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  background: #F8FAFC;
  overflow: hidden;
}
.trace-record-head {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 10px 13px;
  border: 0;
  background: transparent;
  text-align: left;
  color: #182230;
}
.trace-record-head:hover {
  background: #F1F5F9;
}
.trace-record-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 7px;
  background: #EAF6F2;
  color: #087F5B;
  flex-shrink: 0;
}
.trace-record-summary {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.trace-record-title-line {
  display: flex;
  align-items: baseline;
  gap: 6px;
}
.trace-record-title-line strong {
  font-size: 14px;
  color: #182230;
}
.trace-record-count {
  font-size: 13px;
  font-weight: 600;
  color: #344054;
}
.trace-record-empty {
  margin-top: 2px;
  font-size: 12px;
  color: #98A2B3;
}
.trace-record-chevron {
  color: #667085;
  transition: transform 0.18s ease;
}
.is-rotated {
  transform: rotate(180deg);
}
.trace-record-body {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 0 12px 12px;
}
.trace-record-item {
  padding: 9px 11px;
  border: 1px solid #E2E8F0;
  border-radius: 6px;
  background: #FFFFFF;
}
.trace-record-item-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 5px;
}
.trace-record-date {
  font-size: 12px;
  color: #667085;
}
.trace-record-item-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  font-size: 12px;
  color: #667085;
}
.trace-record-item-meta strong {
  color: #182230;
}

.trace-link {
  padding: 0;
  border: 0;
  background: none;
  color: #087F5B;
  font: inherit;
  font-weight: 650;
  cursor: pointer;
  text-decoration: underline dotted;
  text-underline-offset: 3px;
}
.trace-link:hover {
  text-decoration: underline;
  color: #065F46;
}

.trace-message { color: #667085; padding: 12px 0; }
.trace-error { color: #DC2626; }
.trace-pdf-tools { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
.trace-pdf-tools :deep(.el-button + .el-button) { margin-left: 0; }
.trace-pdf-scroll { max-height: 73vh; overflow: auto; background: #e8edf0; padding: 10px; }
.trace-pdf-scroll img { display: block; width: min(100%, 780px); height: auto; margin: auto; }
.trace-pdf-scroll.trace-pdf-zoomed img { width: 1200px; max-width: none; }

@media (max-height: 760px) {
  :global(.sales-trace-drawer .el-drawer__header) {
    padding: 9px 16px;
  }
  :global(.sales-trace-drawer .el-drawer__body) {
    padding: 10px 16px 12px;
  }
  .trace-body,
  .trace-split-grid,
  .trace-right-col {
    gap: 9px;
  }
  .trace-overview-item,
  .trace-pending-card {
    padding: 9px 12px;
  }
  .trace-flow-bar {
    padding: 9px 10px 8px;
  }
  .trace-panel {
    padding: 10px 13px;
  }
  .trace-info-grid {
    gap: 8px 12px;
  }
  .trace-records-stack {
    gap: 8px;
  }
  .trace-record-head {
    padding: 8px 11px;
  }
}

@media (max-height: 580px) {
  :global(.sales-trace-drawer .el-drawer__body) {
    overflow-y: auto;
  }
  .trace-body {
    height: auto;
    min-height: min-content;
  }
  .trace-split-grid {
    overflow: visible;
  }
}

@media (max-width: 880px) {
  :global(.sales-trace-drawer .el-drawer__body) {
    overflow-y: auto;
  }
  .trace-body {
    height: auto;
    min-height: min-content;
  }
  .trace-overview {
    grid-template-columns: 1fr;
  }
  .trace-split-grid {
    grid-template-columns: 1fr;
    overflow: visible;
  }
  .trace-panel-left,
  .trace-right-col {
    height: auto;
    overflow: visible;
  }
}
@media (max-width: 640px) {
  .trace-overview-group {
    grid-template-columns: 1fr;
  }
  .trace-overview-item + .trace-overview-item {
    border-left: 0;
    border-top: 1px solid #E2E8F0;
  }
  .trace-flow-list {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }
  .trace-flow-line {
    display: none;
  }
  .trace-charts-grid {
    grid-template-columns: 1fr;
  }
  .trace-info-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
