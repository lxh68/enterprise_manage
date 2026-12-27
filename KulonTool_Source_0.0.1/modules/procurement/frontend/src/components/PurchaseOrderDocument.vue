<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { ElButton, ElTag } from 'element-plus'
import 'element-plus/es/components/tag/style/css'
import 'element-plus/es/components/button/style/css'
import { procurementApi, type AttachmentPreview } from '../api'
import type { ReviewRow } from '../workflowReview'
import kulonLogo from '../assets/kulon-logo.png?inline'
import { payableRmbInWords } from './purchaseAmountDisplay'
import SalesOrderLink from './SalesOrderLink.vue'
import { useReviewSession } from '../reviewSession'
import { savePaymentForm } from '../paymentForm'
import PaymentFormPreview from './PaymentFormPreview.vue'
import AttachmentList from './AttachmentList.vue'
import AttachmentPreviewDialog from './AttachmentPreviewDialog.vue'

const props = defineProps<{ order: ReviewRow; statusType: 'success' | 'warning' | 'primary' | 'info' }>()
const fields = computed(() => new Map(props.order.fields.map(field => [field.label, field.value])))
const value = (label: string) => fields.value.get(label) ?? '—'
const payable = computed(() => value('应付金额'))
const upperAmount = computed(() => props.order.cells.currency === 'CNY' ? payableRmbInWords(payable.value) : '')
const items = computed(() => props.order.details[0])
const hasLegacyStock = computed(() => items.value?.rows.some(row => Number(row.quantity) > Number(row.allocatedQuantity)))
const money = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const itemRows = computed(() => {
  const merged = new Map<string, { row: Record<string, string | number>; orders: Set<string> }>()
  for (const row of items.value?.rows ?? []) {
    if (!Number(row.quantity)) continue
    const key = JSON.stringify([row.code, row.model, row.name, row.brand, row.spec, row.unit,
      row.priceValue, row.tax, row.arrival, row.urgent, row.note])
    const existing = merged.get(key)
    if (existing) {
      existing.row.quantity = Number(existing.row.quantity) + Number(row.quantity)
      existing.orders.add(String(row.orderNo))
    } else {
      merged.set(key, { row: { ...row, index: merged.size + 1 }, orders: new Set([String(row.orderNo)]) })
    }
  }
  return [...merged.values()].map(({ row, orders }) => ({
    ...row, index: row.index, orderNo: [...orders].join('、'),
    amount: props.order.cells.currency + ' ' + money.format(Number(row.quantity) * Number(row.priceValue)),
  }))
})
const previewOpen = ref(false)
const previewName = ref('')
const previewLoader = shallowRef<(index: number) => Promise<AttachmentPreview>>()
function preview(id: string, name: string) {
  const source = { purchaseNo: props.order.id, attachmentId: id }
  previewName.value = name
  previewLoader.value = index => procurementApi.workflow.previewAttachment(source, index)
  previewOpen.value = true
}
watch(previewOpen, open => { if (!open) previewLoader.value = undefined })
const downloading = ref('')
const attachmentIssue = ref('')
const review = useReviewSession()
const sourceOrder = computed(() => review.state.lists.find(item => item.id === props.order.id))
const exporting = ref(false)
const formPreview = ref(false)
async function exportPayment() {
  if (exporting.value) return
  exporting.value = true
  attachmentIssue.value = ''
  try {
    await savePaymentForm(sourceOrder.value, sourceOrder.value?.paymentRequest?.id)
  } catch (reason) {
    attachmentIssue.value = reason instanceof Error ? reason.message : '无法保存付款申请单'
  } finally {
    exporting.value = false
  }
}
async function download(id: string) {
  if (downloading.value) return
  downloading.value = id
  attachmentIssue.value = ''
  try {
    await procurementApi.workflow.downloadAttachment(props.order.id, id)
  } catch (error) {
    attachmentIssue.value = error instanceof Error ? error.message : '无法下载附件'
  } finally {
    downloading.value = ''
  }
}
</script>

<template>
  <article class="purchase-document" aria-label="采购订单单据">
    <header class="document-brand">
      <img :src="kulonLogo" alt="KULON 科伦电子" width="208" height="65" />
      <h2 class="document-title">采购订单</h2>
    </header>

    <div class="document-header">
      <dl class="document-party">
        <div><dt>供应商名称</dt><dd class="supplier-name">{{ value('供应商名称') }}</dd></div>
        <div><dt>供应商地址</dt><dd>{{ value('供应商地址') }}</dd></div>
        <div><dt>联系人</dt><dd>{{ value('联系人') }}</dd></div>
        <div><dt>联系电话</dt><dd>{{ value('电话') }}</dd></div>
      </dl>
      <dl class="document-meta">
        <div><dt>采购订单编号</dt><dd class="document-number">{{ order.id }}</dd></div>
        <div><dt>采购日期</dt><dd>{{ value('采购日期') }}</dd></div>
        <div v-if="fields.get('采购审核状态') && fields.get('采购审核状态') !== '—'">
          <dt>采购审核</dt><dd>{{ value('采购审核状态') }}</dd>
        </div>
        <div><dt>采购状态</dt><dd><ElTag :type="statusType" size="small" effect="light">{{ order.status }}</ElTag></dd></div>
      </dl>
    </div>

    <p v-if="fields.get('采购审核意见') && fields.get('采购审核意见') !== '—'" class="document-empty">采购审核意见：{{ value('采购审核意见') }}</p>
    <div v-if="items" class="document-scroll" tabindex="0" role="region" aria-label="采购商品明细，可横向滚动">
      <table class="document-grid document-items" aria-label="采购商品明细">
        <colgroup><col v-for="column in items.columns" :key="column.key" :class="'col-' + column.key"></colgroup>
        <thead>
          <tr><th v-for="column in items.columns" :key="column.key" :class="{ 'numeric': column.align === 'right' }" scope="col">{{ column.label }}</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in itemRows" :key="row.index">
            <td v-for="column in items.columns" :key="column.key"
              :class="{ numeric: column.align === 'right', 'product-model': column.key === 'model' }">{{ (row as Record<string, string | number>)[column.key] ?? '—' }}</td>
          </tr>
          <tr v-if="!itemRows.length"><td :colspan="items.columns.length">采购数量已全部取消</td></tr>
        </tbody>
      </table>
    </div>
    <p v-else class="document-empty">暂无采购商品明细</p>

    <div class="document-total">
      <div v-if="upperAmount" class="total-words"><span>人民币大写：</span><strong>{{ upperAmount }}</strong></div>
      <div class="total-payable"><span>应付合计：</span><strong>{{ payable }}</strong></div>
    </div>

    <section v-if="items?.rows.length" class="document-section" aria-label="货物交付登记">
      <h3 class="document-section-title">货物交付登记</h3>
      <p>{{ order.cells.readiness }}<template v-if="order.cells.readiness === '采购已齐'"> · 全款支付日期 {{ order.cells.paidAt }}</template></p>
      <table class="document-grid" aria-label="销售 PI 分配明细">
        <thead><tr><th>销售 PI 号</th><th>型号</th><th class="numeric">采购数量</th><th class="numeric">已齐数量</th><th>单位</th><th v-if="hasLegacyStock" class="numeric">分配数量</th><th v-if="hasLegacyStock" class="numeric">历史备货</th></tr></thead>
        <tbody>
          <tr v-for="row in items.rows" :key="row.index">
            <td><SalesOrderLink :order-no="String(row.orderNo)" /></td><td>{{ row.model }}</td>
            <td class="numeric">{{ row.quantity }}</td>
            <td class="numeric">{{ order.cells.readiness === '采购已齐' ? row.quantity : 0 }}</td><td>{{ row.unit }}</td>
            <td v-if="hasLegacyStock" class="numeric">{{ row.allocatedQuantity }}</td>
            <td v-if="hasLegacyStock" class="numeric">{{ Number(row.quantity) - Number(row.allocatedQuantity) }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section class="document-section document-attachments" aria-label="采购单附件">
      <h3 class="document-section-title">采购单附件</h3>
      <PaymentFormPreview v-if="sourceOrder?.paymentRequest?.supplierBankAccount" v-model="formPreview" :purchase-no="sourceOrder.id" :buyer-code="sourceOrder.buyerCode" :supplier="sourceOrder.supplier" :payment="sourceOrder.paymentRequest" />
      <ElButton v-if="sourceOrder?.paymentRequest?.supplierBankAccount" size="small" @click="formPreview = true">预览付款申请单</ElButton>
      <ElButton v-if="sourceOrder?.paymentRequest?.supplierBankAccount" size="small" :loading="exporting" @click="exportPayment">保存付款申请单（Excel）</ElButton>
      <p v-if="attachmentIssue" role="alert">{{ attachmentIssue }}</p>
      <AttachmentList v-if="order.attachments?.length" :files="order.attachments">
        <template #default="{ index }">
          <ElButton link type="primary" @click="preview(order.attachments![index]!.id, order.attachments![index]!.name)">预览</ElButton>
          <ElButton link type="primary" :disabled="!!downloading" :loading="downloading === order.attachments![index]!.id"
            @click="download(order.attachments![index]!.id)">下载</ElButton>
        </template>
      </AttachmentList>
      <p v-else class="document-empty">暂无附件</p>
      <AttachmentPreviewDialog v-model="previewOpen" :name="previewName" :load="previewLoader" />
    </section>

    <section class="document-tracking" aria-label="付款信息">
      <dl class="document-payment">
        <div><dt>付款单号</dt><dd>{{ value('付款单号') }}</dd></div>
        <div><dt>付款状态</dt><dd>{{ value('付款状态') }}</dd></div>
      </dl>
    </section>
  </article>
</template>

<style scoped>
:global(.el-dialog.purchase-order-detail-dialog) {
  display: flex;
  flex-direction: column;
  max-height: 94vh;
}
:global(.purchase-order-detail-dialog > .el-dialog__header) { flex-shrink: 0; }
:global(.purchase-order-detail-dialog > .el-dialog__body) {
  min-height: 0;
  overflow: auto;
}
.purchase-document {
  zoom: 0.8;
  --document-brand: #0b5046;
  --document-ink: #182d29;
  --document-border: #afc4bf;
  --document-tint: #e6f1ed;
  --document-muted: #536963;
  padding: clamp(12px, 1.5vw, 18px);
  border: 1px solid var(--document-brand);
  background: #fff;
  color: var(--document-ink);
  line-height: 1.5;
}
.document-brand {
  display: grid;
  grid-template-columns: minmax(85px, 1fr) minmax(max-content, 2.3fr) minmax(85px, 1fr);
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  border-bottom: 2px solid var(--document-brand);
  padding-bottom: 8px;
}
.document-brand img { display: block; width: 150px; height: auto; max-width: 100%; }
.document-title {
  display: flex;
  margin: 0;
  align-items: center;
  justify-content: center;
  gap: clamp(10px, 3vw, 34px);
  color: var(--document-brand);
  font-size: clamp(24px, 3vw, 40px);
  letter-spacing: .13em;
  font-weight: 750;
}
.document-title::before, .document-title::after {
  content: '';
  width: min(24%, 160px);
  border-top: 1px solid var(--document-border);
}
.document-header {
  display: grid;
  grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr);
  gap: 14px 24px;
  margin-bottom: 12px;
}
.document-party, .document-meta, .document-payment { margin: 0; }
.document-party, .document-meta { display: flex; flex-direction: column; border: 1px solid var(--document-border); }
.document-party > div, .document-meta > div {
  display: grid;
  grid-template-columns: 112px minmax(0, 1fr);
  flex: 1 0 auto;
}
.document-header dl > div + div { border-top: 1px solid var(--document-border); }
.purchase-document dt { font-weight: 650; color: var(--document-brand); }
.purchase-document dd { min-width: 0; margin: 0; overflow-wrap: anywhere; }
.document-header dt, .document-header dd { padding: 6px 10px; }
.document-header dt { background: var(--document-tint); border-right: 1px solid var(--document-border); }
.supplier-name, .document-number, .product-model { font-weight: 700; }

.document-scroll { max-width: 100%; overflow-x: auto; }
.document-grid { width: 100%; border-collapse: collapse; table-layout: fixed; font-size: 12px; }
.document-grid th, .document-grid td {
  padding: 6px 7px;
  border: 1px solid var(--document-border);
  text-align: left;
  vertical-align: middle;
  overflow-wrap: anywhere;
}
.document-grid thead th { background: var(--document-tint); color: var(--document-brand); font-weight: 700; }
.document-grid tbody tr:nth-child(even) { background: #f8fbfa; }
.document-grid .numeric { text-align: right; font-variant-numeric: tabular-nums; }
.document-items { min-width: 1140px; }
.document-items thead th { background: var(--document-brand); color: #fff; white-space: nowrap; }
.document-items td { white-space: pre-line; }

.col-index { width: 45px; }
.col-urgent { width: 67px; }
.col-name { width: 134px; }
.col-brand { width: 67px; }
.col-model { width: 102px; }
.col-quantity { width: 74px; }
.col-unit { width: 56px; }
.col-unitPrice, .col-amount { width: 102px; }
.col-tax { width: 64px; }
.col-arrival { width: 96px; }
.col-orderNo { width: 124px; }
.document-total {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 0 16px;
  margin-top: 12px;
  border: 1px solid var(--document-border);
  background: var(--document-tint);
  color: var(--document-brand);
}
.total-words, .total-payable { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; padding: 8px 12px; }
.total-words strong { overflow-wrap: anywhere; }
.total-payable { margin-left: auto; font-weight: 700; }
.total-payable strong { font-size: clamp(18px, 2vw, 25px); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.document-section, .document-tracking { margin-top: 12px; }
.document-section-title {
  display: table;
  margin: 0 0 7px;
  border-left: 4px solid #75a697;
  background: var(--document-brand);
  color: white;
  padding: 4px 12px;
  font-size: 14px;
  font-weight: 650;
}
.document-payment {
  display: grid;
  grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr) minmax(0, .7fr);
  border: 1px solid var(--document-border);
  background: var(--document-tint);
}
.document-payment > div { display: flex; flex-wrap: wrap; align-items: baseline; gap: 3px 9px; padding: 8px 12px; }
.document-payment > div + div { border-left: 1px solid var(--document-border); }
.document-empty { margin: 0; padding: 9px; border: 1px solid var(--document-border); background: #f6faf8; color: var(--document-muted); text-align: center; }
.document-attachments :deep(.attachment-list li) { border-color: var(--document-border); background: #f8fbfa; }
.document-attachments :deep(.file-info strong) { white-space: normal; overflow-wrap: anywhere; }
.document-attachments :deep(.type) { color: white; background: var(--document-brand); clip-path: polygon(0 0, 75% 0, 100% 25%, 100% 100%, 0 100%); }
.document-attachments :deep(.actions .el-button.is-link:not(.is-disabled)) { color: var(--document-brand); }
@media (max-width: 430px) {
  .document-brand { grid-template-columns: minmax(70px, 1fr) auto minmax(0, .6fr); }
  .document-title::before, .document-title::after { display: none; }
}
@media (max-width: 760px) {
  .document-header, .document-payment { grid-template-columns: minmax(0, 1fr); }
  .document-payment > div + div { border-left: 0; border-top: 1px solid var(--document-border); }
  .document-attachments :deep(.attachment-list li) { grid-template-columns: auto minmax(0, 1fr); }
  .document-attachments :deep(.actions) { grid-column: 2; flex-wrap: wrap; }
}
</style>
