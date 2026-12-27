<script setup lang="ts">
import { procurementPerson } from '../procurementPerson'
import { computed } from 'vue'
import { ElDrawer } from 'element-plus'
import 'element-plus/es/components/drawer/style/css'
import type { PurchaseList, ReviewRow } from '../workflowReview'
import SalesOrderLink from './SalesOrderLink.vue'
import TraceIcon from './TraceIcon.vue'

type StatusTone = 'completed' | 'in_progress' | 'warning' | 'not_started' | 'danger'

interface FlowStep {
  index: number
  key: string
  label: string
  statusText: string
  tone: StatusTone
}

const props = defineProps<{
  row?: ReviewRow
  purchase?: PurchaseList
}>()

const visible = defineModel<boolean>({ required: true })

const fieldMap = computed(() => new Map((props.row?.fields ?? []).map(item => [item.label, item.value])))
const fieldText = (label: string) => {
  const val = fieldMap.value.get(label)
  return val === undefined || val === null || val === '' ? '—' : String(val)
}

const moneyFormatter = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const beijingDateTimeFormatter = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
})

function formatDateTime(raw?: string | number | null): string {
  if (raw === undefined || raw === null) return '—'
  const text = String(raw).trim()
  if (!text || text === '—') return '—'
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return text
  const parsed = new Date(text)
  if (Number.isNaN(parsed.getTime())) return '—'
  return beijingDateTimeFormatter.format(parsed)
}

function statusTone(status: string): StatusTone {
  if (['已付全款', '已付款', '审批通过'].includes(status)) return 'completed'
  if (['审批中', '部分付款'].includes(status)) return 'in_progress'
  if (['审批驳回', '管理员审核驳回', '已驳回'].includes(status)) return 'danger'
  if (['已取消'].includes(status)) return 'not_started'
  return 'warning'
}

const currentStatus = computed(() => props.row?.status || '—')
const currentTone = computed<StatusTone>(() => statusTone(currentStatus.value))

const supplierName = computed(() => props.purchase?.supplier || String(props.row?.cells.supplier || '—'))
const purchaseNo = computed(() => props.purchase?.id || String(props.row?.cells.purchaseNo || fieldText('采购单号')))
const salesNos = computed(() => props.row?.salesNos ?? [])

const currency = computed(() => props.purchase?.currency || String(props.row?.cells.currency || ''))

const totalAmountNumber = computed<number | null>(() => {
  if (!props.purchase) return null
  return props.purchase.lines.reduce((sum, line) => sum + line.quantity * line.unitPrice, 0)
})

const paidAmountNumber = computed<number | null>(() => {
  if (!props.purchase) return null
  if (props.purchase.paidAt) return totalAmountNumber.value
  return 0
})

const totalDisplay = computed(() => {
  if (totalAmountNumber.value !== null && currency.value) {
    return `${currency.value} ${moneyFormatter.format(totalAmountNumber.value)}`
  }
  return String(props.row?.cells.total || '—')
})

/** 顶部概览已付金额：未实际发生付款时保持「—」，不把空值强转为 0 */
const overviewPaidDisplay = computed(() => {
  if (props.purchase?.paidAt && totalAmountNumber.value !== null && currency.value) {
    return `${currency.value} ${moneyFormatter.format(totalAmountNumber.value)}`
  }
  const raw = props.row?.cells.paid
  return raw === undefined || raw === null || raw === '' ? '—' : String(raw)
})

const recordSummary = computed(() => {
  const total = totalAmountNumber.value
  const paid = paidAmountNumber.value
  if (total === null || paid === null || !currency.value) {
    return {
      hasNumeric: false,
      paidText: overviewPaidDisplay.value,
      totalText: totalDisplay.value,
      unpaidLabel: '',
      unpaidText: '',
      unpaidTone: 'warning' as StatusTone,
    }
  }
  const unpaid = Math.max(0, total - paid)
  const paidText = `${currency.value} ${moneyFormatter.format(paid)}`
  const totalText = `${currency.value} ${moneyFormatter.format(total)}`
  if (unpaid === 0 && props.purchase?.paidAt) {
    return {
      hasNumeric: true,
      paidText,
      totalText,
      unpaidLabel: '已全额付款',
      unpaidText: '',
      unpaidTone: 'completed' as StatusTone,
    }
  }
  const isApprovedReady = currentStatus.value === '待付款'
  return {
    hasNumeric: true,
    paidText,
    totalText,
    unpaidLabel: isApprovedReady ? '待付款' : '未付金额',
    unpaidText: `${currency.value} ${moneyFormatter.format(unpaid)}`,
    unpaidTone: currentTone.value === 'danger' ? 'danger' as StatusTone : 'warning' as StatusTone,
  }
})

const basicFields = computed(() => {
  const req = props.purchase?.paymentRequest
  return {
    purchaseNo: purchaseNo.value,
    applicant: procurementPerson(req?.applicant || fieldText('申请人')),
    appliedAt: formatDateTime(req?.appliedAt ?? fieldText('申请时间')),
    reviewer: req?.reviewer || fieldText('审批人'),
    reviewedAt: formatDateTime(req?.reviewedAt ?? fieldText('审批时间')),
    paidAt: formatDateTime(props.purchase?.paidAt ?? fieldText('付款日期')),
    paymentMethod: props.purchase?.paymentMethod || fieldText('付款方式'),
    voucher: props.purchase?.voucher || fieldText('凭证编号'),
    note: req?.note || fieldText('付款摘要'),
    decisionNote: req?.decisionNote || fieldText('审批意见'),
  }
})

/** 三阶段横向付款流程：严格依据真实付款单、采购审核与付款记录映射 */
const flowSteps = computed<FlowStep[]>(() => {
  const p = props.purchase
  const req = p?.paymentRequest
  const st = currentStatus.value

  // 1. 付款申请
  let step1Tone: StatusTone = 'not_started'
  let step1Text = '未开始'
  if (p?.paidAt || req) {
    step1Tone = 'completed'
    step1Text = '已提交'
  } else if (st === '待申请付款') {
    step1Tone = 'warning'
    step1Text = '待申请'
  } else if (st === '已取消') {
    step1Tone = 'not_started'
    step1Text = '已取消'
  }

  // 2. 付款审批
  let step2Tone: StatusTone = 'not_started'
  let step2Text = '未开始'
  if (st === '待管理员审核') {
    step2Tone = 'warning'
    step2Text = '待管理员审核'
  } else if (st === '管理员审核驳回') {
    step2Tone = 'danger'
    step2Text = '管理员审核驳回'
  } else if (p?.paidAt || req?.status === 'approved' || st === '待付款') {
    step2Tone = 'completed'
    step2Text = '已通过'
  } else if (req?.status === 'pending' || st === '待审批') {
    step2Tone = 'warning'
    step2Text = '待审批'
  } else if (req?.status === 'rejected' || st === '审批驳回') {
    step2Tone = 'danger'
    step2Text = '审批驳回'
  }

  // 3. 付款完成
  let step3Tone: StatusTone = 'not_started'
  let step3Text = '未开始'
  if (p?.paidAt || st === '已付全款') {
    step3Tone = 'completed'
    step3Text = '已付全款'
  } else if (st === '待付款' || req?.status === 'approved') {
    step3Tone = 'warning'
    step3Text = '待付款'
  } else if (st === '部分付款') {
    step3Tone = 'in_progress'
    step3Text = '部分付款'
  }

  return [
    { index: 1, key: 'apply', label: '付款申请', statusText: step1Text, tone: step1Tone },
    { index: 2, key: 'approve', label: '付款审批', statusText: step2Text, tone: step2Tone },
    { index: 3, key: 'complete', label: '付款完成', statusText: step3Text, tone: step3Tone },
  ]
})

const rejectionReason = computed(() => {
  if (currentTone.value !== 'danger') return ''
  const reason = basicFields.value.decisionNote
  return reason && reason !== '—' ? reason : ''
})

const recordColumns = computed(() => {
  const detail = props.row?.details[0]
  if (detail?.columns?.length) return detail.columns
  return [
    { key: 'date', label: '付款日期' },
    { key: 'method', label: '付款方式' },
    { key: 'voucher', label: '凭证编号' },
    { key: 'amount', label: '实际付款', align: 'right' as const },
  ]
})

const recordRows = computed(() => {
  const rows = props.row?.details[0]?.rows ?? []
  return rows.map(item => ({
    ...item,
    date: formatDateTime(item.date),
  }))
})

const emptyHint = computed(() => {
  const st = currentStatus.value
  if (st === '待审批') return '审批通过并完成付款后生成记录'
  if (st === '待付款') return '财务完成全款登记后生成付款记录'
  if (st === '审批驳回' || st === '管理员审核驳回') return '当前申请已驳回，重新提交审批并通过付款后生成记录'
  if (st === '待管理员审核') return '采购单经管理员审核通过并完成付款后生成记录'
  return '完成付款登记后将在此展示付款记录'
})
</script>

<template>
  <ElDrawer
    v-model="visible"
    size="min(920px, 94vw)"
    class="payment-detail-drawer"
    :show-close="false"
    append-to-body
  >
    <template #header>
      <div class="pay-header">
        <div class="pay-header-top">
          <div class="pay-header-title">
            <span class="pay-title-accent" aria-hidden="true" />
            <span class="pay-title-label">付款明细</span>
          </div>
          <button
            type="button"
            class="pay-close-btn"
            aria-label="关闭付款明细抽屉"
            title="关闭"
            @click="visible = false"
          >
            <TraceIcon name="close" :size="18" />
          </button>
        </div>
        <div v-if="row" class="pay-header-main">
          <strong class="pay-number">{{ row.id }}</strong>
          <span class="pay-status-pill" :class="'tone-' + currentTone">{{ currentStatus }}</span>
        </div>
      </div>
    </template>

    <div v-if="row" class="pay-body">
      <!-- 二、核心付款信息概览（五项横向指标） -->
      <section class="pay-overview" aria-label="核心付款信息概览">
        <div class="pay-overview-item">
          <span class="pay-overview-icon">
            <TraceIcon name="supplier" :size="20" />
          </span>
          <div class="pay-overview-content">
            <span class="pay-overview-label">供应商</span>
            <strong class="pay-overview-value pay-overview-supplier" :title="supplierName">{{ supplierName }}</strong>
          </div>
        </div>

        <div class="pay-overview-item">
          <span class="pay-overview-icon">
            <TraceIcon name="order" :size="20" />
          </span>
          <div class="pay-overview-content">
            <span class="pay-overview-label">关联销售单</span>
            <div class="pay-overview-sales">
              <SalesOrderLink v-for="no in salesNos" :key="no" :order-no="no" />
              <strong v-if="!salesNos.length" class="pay-overview-value">—</strong>
            </div>
          </div>
        </div>

        <div class="pay-overview-item">
          <span class="pay-overview-icon">
            <TraceIcon name="coins" :size="20" />
          </span>
          <div class="pay-overview-content">
            <span class="pay-overview-label">应付金额</span>
            <strong class="pay-overview-value is-amount">{{ totalDisplay }}</strong>
          </div>
        </div>

        <div class="pay-overview-item">
          <span class="pay-overview-icon">
            <TraceIcon name="money" :size="20" />
          </span>
          <div class="pay-overview-content">
            <span class="pay-overview-label">已付金额</span>
            <strong class="pay-overview-value is-amount" :class="{ 'is-paid': !!purchase?.paidAt }">{{ overviewPaidDisplay }}</strong>
          </div>
        </div>

        <div class="pay-overview-item">
          <span class="pay-overview-icon" :class="'tone-' + currentTone">
            <TraceIcon name="clipboard" :size="20" />
          </span>
          <div class="pay-overview-content">
            <span class="pay-overview-label">当前状态</span>
            <strong class="pay-overview-value" :class="'text-' + currentTone">{{ currentStatus }}</strong>
          </div>
        </div>
      </section>

      <!-- 三、基本信息 -->
      <section class="pay-card" aria-label="基本信息">
        <header class="pay-card-head">
          <div class="pay-card-title">
            <span class="pay-section-icon"><TraceIcon name="document" :size="18" /></span>
            <h3>基本信息</h3>
          </div>
        </header>

        <dl class="pay-info-grid">
          <div class="pay-info-item">
            <dt>采购单号</dt>
            <dd class="is-strong is-mono">{{ basicFields.purchaseNo }}</dd>
          </div>
          <div class="pay-info-item">
            <dt>申请人</dt>
            <dd class="is-strong">{{ basicFields.applicant }}</dd>
          </div>
          <div class="pay-info-item">
            <dt>申请时间</dt>
            <dd class="is-mono">{{ basicFields.appliedAt }}</dd>
          </div>
          <div class="pay-info-item">
            <dt>审批人</dt>
            <dd>{{ basicFields.reviewer }}</dd>
          </div>
          <div class="pay-info-item">
            <dt>审批时间</dt>
            <dd class="is-mono">{{ basicFields.reviewedAt }}</dd>
          </div>
          <div class="pay-info-item">
            <dt>付款日期</dt>
            <dd class="is-mono">{{ basicFields.paidAt }}</dd>
          </div>
          <div class="pay-info-item">
            <dt>付款方式</dt>
            <dd>{{ basicFields.paymentMethod }}</dd>
          </div>
          <div class="pay-info-item">
            <dt>凭证编号</dt>
            <dd class="is-mono">{{ basicFields.voucher }}</dd>
          </div>
          <div class="pay-info-item is-wide">
            <dt>付款摘要</dt>
            <dd class="is-strong">{{ basicFields.note }}</dd>
          </div>
          <div class="pay-info-item is-wide">
            <dt>审批意见</dt>
            <dd>{{ basicFields.decisionNote }}</dd>
          </div>
        </dl>
      </section>

      <!-- 四、付款流程 -->
      <section class="pay-card" aria-label="付款流程">
        <header class="pay-card-head">
          <div class="pay-card-title">
            <span class="pay-section-icon"><TraceIcon name="workflow" :size="18" /></span>
            <h3>付款流程</h3>
          </div>
        </header>

        <ol class="pay-stepper">
          <li v-for="(step, idx) in flowSteps" :key="step.key" class="pay-step" :class="'tone-' + step.tone">
            <div class="pay-step-track">
              <span
                class="pay-step-line is-left"
                :class="{
                  'is-hidden': idx === 0,
                  'is-done': idx > 0 && flowSteps[idx - 1]?.tone === 'completed',
                  'is-active': idx > 0 && (step.tone === 'in_progress' || step.tone === 'warning'),
                  'is-danger': idx > 0 && step.tone === 'danger',
                }"
              />
              <span class="pay-step-dot" :class="'tone-' + step.tone">
                <TraceIcon v-if="step.tone === 'completed'" name="check" :size="14" />
                <TraceIcon v-else-if="step.tone === 'danger'" name="alert" :size="14" />
                <span v-else>{{ step.index }}</span>
              </span>
              <span
                class="pay-step-line is-right"
                :class="{
                  'is-hidden': idx === flowSteps.length - 1,
                  'is-done': step.tone === 'completed',
                  'is-active': step.tone === 'in_progress',
                }"
              />
            </div>
            <div class="pay-step-label">{{ step.label }}</div>
            <span class="pay-status-pill is-compact" :class="'tone-' + step.tone">{{ step.statusText }}</span>
          </li>
        </ol>

        <p v-if="rejectionReason" class="pay-reject-banner" role="alert">
          <TraceIcon name="alert" :size="15" />
          <span>驳回原因：{{ rejectionReason }}</span>
        </p>
      </section>

      <!-- 五、付款记录 -->
      <section class="pay-card" aria-label="付款记录">
        <header class="pay-card-head pay-records-head">
          <div class="pay-card-title">
            <span class="pay-section-icon"><TraceIcon name="records" :size="18" /></span>
            <h3>付款记录</h3>
          </div>
          <div class="pay-records-summary">
            <span class="pay-summary-text">
              已付 <strong>{{ recordSummary.paidText }}</strong>
              <span class="pay-summary-sep">/</span>
              应付 <strong>{{ recordSummary.totalText }}</strong>
            </span>
            <span
              v-if="recordSummary.unpaidLabel"
              class="pay-unpaid-badge"
              :class="'tone-' + recordSummary.unpaidTone"
            >
              <span>{{ recordSummary.unpaidLabel }}</span>
              <strong v-if="recordSummary.unpaidText">{{ recordSummary.unpaidText }}</strong>
            </span>
          </div>
        </header>

        <div class="pay-table-wrap">
          <table class="pay-records-table" aria-label="付款记录列表">
            <thead>
              <tr>
                <th
                  v-for="col in recordColumns"
                  :key="col.key"
                  :class="{ 'is-right': col.align === 'right' }"
                  scope="col"
                >{{ col.label }}</th>
              </tr>
            </thead>
            <tbody v-if="recordRows.length">
              <tr v-for="(item, idx) in recordRows" :key="idx">
                <td
                  v-for="col in recordColumns"
                  :key="col.key"
                  :class="{
                    'is-right': col.align === 'right',
                    'is-amount': col.key === 'amount',
                    'is-mono': col.key === 'date' || col.key === 'voucher',
                  }"
                >{{ (item as Record<string, string | number>)[col.key] ?? '—' }}</td>
              </tr>
            </tbody>
          </table>

          <div v-if="!recordRows.length" class="pay-records-empty">
            <span class="pay-empty-icon" aria-hidden="true">
              <TraceIcon name="empty-record" :size="28" />
            </span>
            <strong class="pay-empty-title">暂无付款记录</strong>
            <p class="pay-empty-desc">{{ emptyHint }}</p>
          </div>
        </div>
      </section>
    </div>
  </ElDrawer>
</template>

<style scoped>
:global(.payment-detail-drawer .el-drawer__header) {
  margin-bottom: 0;
  padding: 16px 22px 14px;
  border-bottom: 1px solid #E2E8F0;
  background: #FFFFFF;
}
:global(.payment-detail-drawer .el-drawer__body) {
  padding: 16px 22px 22px;
  background: #F8FAFC;
  overflow-y: auto;
  color: #344054;
}

/* 一、顶部标题与付款单号 */
.pay-header {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}
.pay-header-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.pay-header-title {
  display: flex;
  align-items: center;
  gap: 8px;
}
.pay-title-accent {
  width: 3px;
  height: 16px;
  border-radius: 2px;
  background: #087F5B;
  flex-shrink: 0;
}
.pay-title-label {
  font-size: 14px;
  font-weight: 600;
  color: #475467;
}
.pay-close-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #667085;
  cursor: pointer;
}
.pay-close-btn:hover {
  background: #F2F4F7;
  color: #182230;
}
.pay-header-main {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.pay-number {
  font-size: 21px;
  font-weight: 700;
  color: #182230;
  letter-spacing: 0.2px;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

/* 状态标签 */
.pay-status-pill {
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
.pay-status-pill.is-compact {
  padding: 1px 9px;
  font-size: 11px;
}
.pay-status-pill.tone-completed {
  background: #DCFCE7;
  color: #16A34A;
}
.pay-status-pill.tone-in_progress {
  background: #DBEAFE;
  color: #2563EB;
}
.pay-status-pill.tone-warning {
  background: #FFF4E8;
  color: #EA7600;
}
.pay-status-pill.tone-not_started {
  background: #F2F4F7;
  color: #667085;
}
.pay-status-pill.tone-danger {
  background: #FEE2E2;
  color: #DC2626;
}

.pay-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

/* 二、核心付款信息概览 */
.pay-overview {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(0, 1.1fr) minmax(0, 1fr) minmax(0, 0.85fr) minmax(0, 0.85fr);
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  background: #FFFFFF;
}
.pay-overview-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 14px 14px;
  min-width: 0;
}
.pay-overview-item + .pay-overview-item {
  border-left: 1px solid #E2E8F0;
}
.pay-overview-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 8px;
  background: #F0F7F4;
  color: #087F5B;
  flex-shrink: 0;
  margin-top: 1px;
}
.pay-overview-icon.tone-warning {
  background: #FFF4E8;
  color: #EA7600;
}
.pay-overview-icon.tone-completed {
  background: #DCFCE7;
  color: #16A34A;
}
.pay-overview-icon.tone-in_progress {
  background: #DBEAFE;
  color: #2563EB;
}
.pay-overview-icon.tone-danger {
  background: #FEE2E2;
  color: #DC2626;
}
.pay-overview-icon.tone-not_started {
  background: #F2F4F7;
  color: #98A2B3;
}
.pay-overview-content {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  flex: 1;
}
.pay-overview-label {
  font-size: 12px;
  color: #667085;
  line-height: 1.35;
}
.pay-overview-value {
  font-size: 14px;
  font-weight: 700;
  color: #182230;
  line-height: 1.4;
  overflow-wrap: anywhere;
}
.pay-overview-supplier {
  font-size: 13px;
}
.pay-overview-value.is-amount {
  font-size: 15px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.pay-overview-value.is-paid {
  color: #16A34A;
}
.pay-overview-value.text-warning { color: #EA7600; }
.pay-overview-value.text-completed { color: #16A34A; }
.pay-overview-value.text-in_progress { color: #2563EB; }
.pay-overview-value.text-danger { color: #DC2626; }
.pay-overview-value.text-not_started { color: #667085; }
.pay-overview-sales {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  font-size: 13px;
  font-weight: 600;
}

/* 通用模块卡片 */
.pay-card {
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  background: #FFFFFF;
  padding: 16px;
}
.pay-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 14px;
  margin-bottom: 14px;
  padding-bottom: 10px;
  border-bottom: 1px solid #F1F5F9;
}
.pay-card-title {
  display: flex;
  align-items: center;
  gap: 8px;
}
.pay-section-icon {
  display: inline-flex;
  align-items: center;
  color: #087F5B;
}
.pay-card-title h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: #182230;
}

/* 三、基本信息网格 */
.pay-info-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px 18px;
  margin: 0;
}
.pay-info-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.pay-info-item.is-wide {
  grid-column: span 2;
}
.pay-info-item dt {
  font-size: 12px;
  color: #667085;
  line-height: 1.35;
}
.pay-info-item dd {
  margin: 0;
  font-size: 13px;
  color: #344054;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.pay-info-item dd.is-strong {
  font-weight: 600;
  color: #182230;
}
.pay-info-item dd.is-mono {
  font-variant-numeric: tabular-nums;
}

/* 四、付款流程步骤条 */
.pay-stepper {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  list-style: none;
  margin: 4px 0 0;
  padding: 0;
}
.pay-step {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.pay-step-track {
  display: flex;
  align-items: center;
  width: 100%;
}
.pay-step-line {
  flex: 1;
  height: 2px;
  background: #E2E8F0;
}
.pay-step-line.is-hidden {
  visibility: hidden;
}
.pay-step-line.is-done {
  background: #16A34A;
}
.pay-step-line.is-active {
  background: #2563EB;
}
.pay-step-line.is-danger {
  background: #DC2626;
}
.pay-step-dot {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  font-size: 13px;
  font-weight: 700;
  flex-shrink: 0;
}
.pay-step-dot.tone-completed {
  background: #16A34A;
  color: #FFFFFF;
}
.pay-step-dot.tone-in_progress {
  background: #2563EB;
  color: #FFFFFF;
}
.pay-step-dot.tone-warning {
  background: #FFF4E8;
  border: 2px solid #EA7600;
  color: #EA7600;
  box-sizing: border-box;
}
.pay-step-dot.tone-danger {
  background: #DC2626;
  color: #FFFFFF;
}
.pay-step-dot.tone-not_started {
  background: #FFFFFF;
  border: 2px solid #CBD5E1;
  color: #98A2B3;
  box-sizing: border-box;
}
.pay-step-label {
  font-size: 13px;
  font-weight: 700;
  color: #182230;
}
.pay-step.tone-completed .pay-step-label {
  color: #087F5B;
}
.pay-step.tone-not_started .pay-step-label {
  color: #667085;
}
.pay-reject-banner {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 12px 0 0;
  padding: 8px 12px;
  border-radius: 6px;
  border: 1px solid #FECACA;
  background: #FEF2F2;
  color: #DC2626;
  font-size: 12px;
  line-height: 1.5;
}

/* 五、付款记录 */
.pay-records-summary {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.pay-summary-text {
  font-size: 13px;
  color: #667085;
  font-variant-numeric: tabular-nums;
}
.pay-summary-text strong {
  color: #182230;
  font-weight: 700;
}
.pay-summary-sep {
  margin: 0 6px;
  color: #CBD5E1;
}
.pay-unpaid-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.pay-unpaid-badge.tone-warning {
  background: #FFF4E8;
  color: #EA7600;
}
.pay-unpaid-badge.tone-completed {
  background: #DCFCE7;
  color: #16A34A;
}
.pay-unpaid-badge.tone-danger {
  background: #FEE2E2;
  color: #DC2626;
}
.pay-unpaid-badge strong {
  font-weight: 700;
}

.pay-table-wrap {
  overflow-x: auto;
  border: 1px solid #E2E8F0;
  border-radius: 6px;
}
.pay-records-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.pay-records-table thead th {
  padding: 9px 14px;
  background: #F8FAFC;
  border-bottom: 1px solid #E2E8F0;
  color: #475467;
  font-size: 12px;
  font-weight: 600;
  text-align: left;
  white-space: nowrap;
}
.pay-records-table tbody td {
  padding: 10px 14px;
  border-bottom: 1px solid #F1F5F9;
  color: #344054;
  vertical-align: middle;
}
.pay-records-table tbody tr:last-child td {
  border-bottom: 0;
}
.pay-records-table .is-right {
  text-align: right;
}
.pay-records-table .is-amount {
  font-weight: 700;
  color: #087F5B;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.pay-records-table .is-mono {
  font-variant-numeric: tabular-nums;
}

.pay-records-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 124px;
  padding: 20px 16px;
  text-align: center;
}
.pay-empty-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #CBD5E1;
  margin-bottom: 6px;
}
.pay-empty-title {
  font-size: 14px;
  font-weight: 600;
  color: #475467;
}
.pay-empty-desc {
  margin: 4px 0 0;
  font-size: 12px;
  color: #98A2B3;
}

/* 响应式适配 */
@media (max-width: 820px) {
  .pay-overview {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .pay-overview-item {
    border-left: 0 !important;
    border-top: 1px solid #E2E8F0;
  }
  .pay-overview-item:nth-child(1),
  .pay-overview-item:nth-child(2) {
    border-top: 0;
  }
  .pay-overview-item:nth-child(even) {
    border-left: 1px solid #E2E8F0 !important;
  }
  .pay-info-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 520px) {
  .pay-overview {
    grid-template-columns: 1fr;
  }
  .pay-overview-item:nth-child(2) {
    border-top: 1px solid #E2E8F0;
  }
  .pay-overview-item:nth-child(even) {
    border-left: 0 !important;
  }
  .pay-info-grid {
    grid-template-columns: 1fr;
  }
  .pay-info-item.is-wide {
    grid-column: span 1;
  }
}
</style>
