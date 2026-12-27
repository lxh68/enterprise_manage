<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { ElButton, ElDialog, ElDrawer, ElInput, ElTable, ElTableColumn, ElTag, ElTooltip } from 'element-plus'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/drawer/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/table-column/style/css'
import 'element-plus/es/components/tag/style/css'
import 'element-plus/es/components/tooltip/style/css'
import { buildWorkflowReview } from '../workflowReview'
import { useReviewSession } from '../reviewSession'
import ReviewActionDialog, { type ActionMode } from '../components/ReviewActionDialog.vue'
import AttachmentPreviewDialog from '../components/AttachmentPreviewDialog.vue'
import DeliveryDetailDrawer from '../components/DeliveryDetailDrawer.vue'
import PaginationBar from '../components/PaginationBar.vue'
import PaymentDetailDrawer from '../components/PaymentDetailDrawer.vue'
import PurchaseOrderDocument from '../components/PurchaseOrderDocument.vue'
import SalesOrderLink from '../components/SalesOrderLink.vue'
import { procurementApi, type AttachmentPreview } from '../api'
import { useModuleStore } from '../store'
import { useSalesTrace } from '../traceStore'

const props = defineProps<{ page: keyof ReturnType<typeof buildWorkflowReview>; title: string; embedded?: boolean }>()
const review = useReviewSession()
const trace = useSalesTrace()
const moduleStore = useModuleStore()
const lookup = (id: string) => review.state.lists.find(order => order.id === id)
function canRevise(id: string) {
  const request = lookup(id)?.purchaseReview
  return moduleStore.info?.can_purchase && request?.status === 'rejected'
    && request.applicant.toLowerCase() === moduleStore.info.actor.toLowerCase()
}
async function adopt(id: string) {
  try { feedback.value = await review.submit({ type: 'adopt_purchase', purchaseNo: id }, crypto.randomUUID()) }
  catch (error) { feedback.value = error instanceof Error ? error.message : '无法接手采购单' }
}
const config = computed(() => buildWorkflowReview(review.state, review.orders)[props.page])
const orderColumnWidths: Partial<Record<string, number>> = {
  date: 106, total: 132, payment: 106, accepted: 104, archived: 76, status: 104,
}
const actionOpen = ref(false)
const action = ref<{ mode: ActionMode; purchaseNo?: string; receiptNo?: string; directNo?: string; orderNo?: string; lineKeys?: string[] }>({ mode: 'create' })
const feedback = ref('')
function start(mode: ActionMode, id?: string, revise = false) {
  const row = id ? filtered.value.find(entry => entry.id === id) : undefined
  action.value = {
    mode, purchaseNo: mode === 'pay' || mode === 'approve_payment' || mode === 'reject_payment' ? String(row?.cells.purchaseNo ?? '')
      : mode === 'reduce' || mode === 'apply_payment' || mode === 'upload_contract' || revise ? row?.id : undefined,
    receiptNo: mode === 'archive' ? row?.id : undefined,
    directNo: mode === 'sign_direct' ? row?.id : undefined,
    orderNo: mode === 'ship' ? row?.id : undefined,
    lineKeys: mode === 'create' ? row?.lineKeys : undefined,
  }
  actionOpen.value = true
}
const query = ref('')
const status = ref('')
const readiness = ref('')
const selectedId = ref('')
const selected = computed(() => config.value.rows.find(row => row.id === selectedId.value))
const detailsOpen = ref(false)
const photoPreviewOpen = ref(false)
const photoPreviewName = ref('')
const photoPreviewLoader = shallowRef<(index: number) => Promise<AttachmentPreview>>()
function previewDeliveryPhoto(batchId: string, photo: { id: string; name: string }) {
  photoPreviewName.value = photo.name
  photoPreviewLoader.value = index => procurementApi.workflow.previewAttachment({ batchId, photoId: photo.id }, index)
  photoPreviewOpen.value = true
}
watch(photoPreviewOpen, open => { if (!open) photoPreviewLoader.value = undefined })
const badges: Record<string, 'success' | 'warning' | 'primary'> = {
  已归档: 'success', 已付全款: 'success', 已分配: 'success',
  已入库: 'success', 待出库: 'warning', 部分出库: 'primary',
  待管理员审核: 'warning', 待审批: 'warning', 待申请付款: 'warning',
  待归档: 'warning', 待付款: 'warning', 待采购: 'warning', 待到货: 'warning', 待分配: 'warning',
  部分入库: 'primary', 部分分配: 'primary', 履行中: 'primary',
  直发待签收: 'warning', 部分签收: 'primary', 部分交付: 'primary', 客户已签收: 'success', 交付完成: 'success',
}
const badge = (value: string) => badges[value] ?? 'info'
const statuses = computed(() => [...new Set(config.value.rows.map(row => row.status))])
const filtered = computed(() => {
  const search = query.value.trim().toLowerCase()
  return config.value.rows.filter(row => {
    if (status.value && row.status !== status.value) return false
    if (props.page === 'supplier-lists' && readiness.value && row.cells.readiness !== readiness.value) return false
    if (!search) return true
    const values = [row.id, ...Object.values(row.cells), ...row.fields.map(field => field.value)]
    for (const detail of row.details) {
      for (const related of detail.rows) values.push(...Object.values(related))
    }
    return values.some(value => String(value).toLowerCase().includes(search))
  })
})
const listPage = ref(1)
const pageSize = 8
const pageRows = computed(() => filtered.value.slice((listPage.value - 1) * pageSize, listPage.value * pageSize))
const emptyText = computed(() => {
  if (!review.ready) return '正在加载记录…'
  if (config.value.rows.length) return '没有匹配的记录'
  if (props.page === 'supplier-lists') return '暂无采购订单。可从采购需求创建采购单。'
  if (props.page === 'payments') return '创建采购订单后，可在此登记全款。'
  if (props.page === 'receipts') return '可登记已付款采购单的仓库到货或供应商直发。'
  if (props.page === 'orders') return '销售订单关联采购单后，可在此查看履行进度。'
  return '暂无记录'
})
watch([query, status, readiness, () => props.page], () => { listPage.value = 1 })
watch(() => filtered.value.length, count => {
  listPage.value = Math.min(listPage.value, Math.max(1, Math.ceil(count / pageSize)))
})

function open(id: string) {
  const row = filtered.value.find(entry => entry.id === id)
  if (!row) return
  if (props.page === 'orders') {
    trace.open(row.id)
    return
  }
  selectedId.value = row.id
  detailsOpen.value = true
}

watch(() => props.page, () => {
  query.value = ''
  status.value = ''
  detailsOpen.value = false
  selectedId.value = ''
  actionOpen.value = false
  feedback.value = ''
})
</script>

<template>
  <section class="procurement-screen workflow" :class="{ 'workflow-embedded': embedded }">
    <header v-if="!embedded" class="workflow-heading">
      <div>
        <p>采购管理</p>
        <h1>{{ title }}</h1>
        <span>{{ config.description }}</span>
      </div>
      <div class="workflow-actions">
        <ElTag v-if="!review.persistent" type="info" effect="plain">操作演练</ElTag>
        <ElButton v-if="page === 'receipts'" type="primary" :disabled="!review.ready" @click="start('receive')">登记交付</ElButton>
      </div>
    </header>
    <p v-if="feedback" class="workflow-feedback" role="status">{{ feedback }}</p>
    <section class="procurement-list-card" :aria-label="config.listTitle">
      <div class="workflow-tools">
        <h2>{{ config.listTitle }} <span>{{ config.rows.length }} 条</span></h2>
        <label class="workflow-search">
          <span>搜索</span>
          <ElInput v-model="query" clearable :placeholder="config.search" />
        </label>
        <label v-if="page === 'supplier-lists'">采购齐货状态
          <select v-model="readiness"><option value="">全部</option><option>待齐货</option><option>采购已齐</option><option>已取消</option></select>
        </label>
        <div class="workflow-filters" aria-label="状态筛选">
          <ElButton size="small" :type="status === '' ? 'primary' : 'default'" :aria-pressed="status === ''" @click="status = ''">全部</ElButton>
          <ElButton
            v-for="option in statuses" :key="option" size="small"
            :type="status === option ? 'primary' : 'default'" :aria-pressed="status === option" @click="status = option"
          >{{ option }}</ElButton>
        </div>
        <ElButton v-if="embedded && page === 'receipts'" type="primary" :disabled="!review.ready" @click="start('receive')">登记交付</ElButton>
      </div>
      <ElTable :data="pageRows" row-key="id" stripe size="small" :empty-text="emptyText">
        <ElTableColumn v-for="column in config.columns" :key="column.key" :label="column.label"
          :width="page === 'supplier-lists' ? orderColumnWidths[column.key] : undefined"
          :min-width="Math.round((column.width ?? 110) * 0.78)" :align="column.align">
          <template #default="{ row }">
            <ElTag v-if="column.key === 'status'" :type="badge(row.status)" size="small">{{ row.status }}</ElTag>
            <span v-else-if="column.key === 'salesNos'" class="workflow-sales">
              <SalesOrderLink v-for="number in row.salesNos ?? []" :key="number" :order-no="number" />
              <template v-if="!row.salesNos?.length">—</template>
            </span>
            <SalesOrderLink v-else-if="page === 'orders' && column.key === 'no'" :order-no="row.id" />
            <template v-else-if="page === 'receipts' && column.key === 'photo'">
              <ElButton v-if="row.deliveryPhoto && review.persistent" link type="primary" @click="previewDeliveryPhoto(row.id, row.deliveryPhoto)">查看照片</ElButton>
              <span v-else>{{ row.deliveryPhoto?.name || '—' }}</span>
            </template>
            <span v-else>{{ row.cells[column.key] === '' ? '—' : row.cells[column.key] }}</span>
          </template>
        </ElTableColumn>
        <ElTableColumn label="操作" :width="page === 'supplier-lists' ? (review.persistent ? 228 : 72) : 148" align="center" fixed="right">
          <template #default="{ row }">
            <div class="workflow-row-actions">
              <ElButton link type="primary" @click="open(row.id)">{{ page === 'summary' ? '看来源' : page === 'orders' ? '全流程' : '查看' }}</ElButton>
              <ElButton v-if="page === 'summary' && !review.persistent && Number(row.cells.remaining) > 0" link type="primary" :disabled="!review.ready" @click="start('create', row.id)">创建采购单</ElButton>
              <ElTooltip v-if="page === 'supplier-lists' && review.persistent && ['待申请付款', '审批驳回'].includes(row.status)"
                :disabled="moduleStore.info?.can_purchase === true" content="请使用有采购权限的账号上传采购合同" placement="top">
                <span :tabindex="moduleStore.info?.can_purchase ? undefined : 0">
                  <ElButton link type="primary" :disabled="!review.ready || !moduleStore.info?.can_purchase"
                    @click="start('upload_contract', row.id)">上传合同</ElButton>
                </span>
              </ElTooltip>
              <ElTooltip v-if="page === 'supplier-lists' && review.persistent && ['待申请付款', '审批驳回'].includes(row.status)"
                :disabled="moduleStore.info?.can_purchase === true && Boolean(row.attachments?.length)"
                :content="!moduleStore.info?.can_purchase ? '请使用有采购权限的账号创建付款申请' : '请先点击「上传合同」上传采购合同附件'"
                placement="top">
                <span :tabindex="moduleStore.info?.can_purchase && row.attachments?.length ? undefined : 0">
                  <ElButton link type="primary" :disabled="!review.ready || !moduleStore.info?.can_purchase || !row.attachments?.length"
                    @click="start('apply_payment', row.id)">创建付款申请</ElButton>
                </span>
              </ElTooltip>
              <ElButton v-if="page === 'supplier-lists' && canRevise(row.id)" link type="primary"
                :disabled="!review.ready" @click="start('create', row.id, true)">修改并重提</ElButton>
              <ElButton v-if="page === 'supplier-lists' && moduleStore.info?.can_purchase && !moduleStore.info?.can_approve_payments
                && lookup(row.id)?.purchaseReview?.needsBuyer && ['待管理员审核', '管理员审核驳回'].includes(row.status)"
                link type="primary" :disabled="!review.ready || review.saving" @click="adopt(row.id)">接手历史单</ElButton>
              <ElButton v-if="page === 'payments' && row.status === '待付款' && (!review.persistent || moduleStore.info?.can_record_payments)" link type="primary" :disabled="!review.ready" @click="start('pay', row.id)">登记全款</ElButton>
              <ElButton v-if="page === 'receipts' && (row.directOutstanding ?? 0) > 0" link type="primary" :disabled="!review.ready" @click="start('sign_direct', row.id)">登记签收</ElButton>
              <ElButton v-if="page === 'receipts' && row.directOutstanding == null && row.cells.accepted > row.cells.archived" link type="primary" :disabled="!review.ready" @click="start('archive', row.id)">归档</ElButton>
              <ElButton v-if="page === 'orders' && review.persistent && row.cells.canShip" link type="primary" :disabled="!review.ready" @click="start('ship', row.id)">登记出库</ElButton>
            </div>
          </template>
        </ElTableColumn>
      </ElTable>
      <PaginationBar v-model:page="listPage" :total="config.rows.length" :matches="filtered.length" :page-size="pageSize" />
    </section>

    <ReviewActionDialog v-model="actionOpen" :mode="action.mode" :purchase-no="action.purchaseNo" :receipt-no="action.receiptNo"
      :direct-no="action.directNo" :order-no="action.orderNo" :line-keys="action.lineKeys" @done="feedback = $event" />
    <ElDialog v-if="page === 'supplier-lists'" v-model="detailsOpen" title="采购订单详情"
      width="min(1208px, calc(100% - 32px))" top="3vh" class="purchase-order-detail-dialog" destroy-on-close>
      <PurchaseOrderDocument v-if="selected" :order="selected" :status-type="badge(selected.status)" />
    </ElDialog>
    <PaymentDetailDrawer
      v-else-if="page === 'payments'"
      v-model="detailsOpen"
      :row="selected"
      :purchase="selected ? lookup(String(selected.cells.purchaseNo ?? '')) : undefined"
    />
    <DeliveryDetailDrawer
      v-else-if="page === 'receipts'"
      v-model="detailsOpen"
      :row="selected"
      :persistent="review.persistent"
    />
    <ElDrawer v-else v-model="detailsOpen" :title="title + ' · 明细'" size="min(940px, 94vw)">
      <template v-if="selected">
        <div class="workflow-detail-heading">
          <h2>{{ selected.cells.no ?? selected.cells.model }}</h2>
          <ElTag :type="badge(selected.status)">{{ selected.status }}</ElTag>
        </div>
        <dl class="workflow-fields">
          <div v-for="field in selected.fields" :key="field.label"><dt>{{ field.label }}</dt><dd>{{ field.value === '' ? '—' : field.value }}</dd></div>
        </dl>
        <section v-for="detail in selected.details" :key="detail.title" class="workflow-detail-section">
          <h3>{{ detail.title }}</h3>
          <ElTable :data="detail.rows" stripe size="small" empty-text="暂无记录">
            <ElTableColumn
              v-for="column in detail.columns" :key="column.key" :prop="column.key"
              :label="column.label" :min-width="Math.round((column.width ?? 110) * 0.78)" :align="column.align"
            />
          </ElTable>
        </section>
      </template>
    </ElDrawer>
    <AttachmentPreviewDialog v-model="photoPreviewOpen" :name="photoPreviewName" :load="photoPreviewLoader" />
  </section>
</template>

<style scoped>
.workflow {
  --ink: #182b35;
  --muted: #62737e;
  --line: #dce5ea;
  --accent: #116e67;
  --el-color-primary: #116e67;
  --el-color-primary-light-3: #438b86;
  --el-color-primary-light-5: #87aaa7;
  --el-color-primary-light-7: #b2cfcb;
  --el-color-primary-light-9: #e9f5f1;
  --el-color-primary-dark-2: #0d524d;
  color: var(--ink);
}
.workflow.workflow-embedded { padding: 0; }
.workflow-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
.workflow-actions { display: flex; align-items: center; gap: 10px; }
.workflow-feedback { margin: 0 0 12px; color: var(--accent); }
.workflow-heading p { margin: 0; font-size: 12px; color: var(--accent); font-weight: 700; }
.workflow-heading h1 { margin: 2px 0 4px; font-size: 26px; line-height: 1.15; }
.workflow-heading span { color: var(--muted); }
.workflow-tools { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; padding: 10px 12px; border-bottom: 1px solid var(--line); }
.workflow-tools h2 { margin: 0; font-size: 16px; }
.workflow-tools h2 span { margin-left: 5px; font-size: 12px; font-weight: 400; color: var(--muted); }
.workflow-search { display: flex; align-items: center; gap: 8px; color: var(--muted); }
.workflow-search :deep(.el-input) { width: min(260px, 55vw); }
.workflow-filters { display: flex; flex-wrap: wrap; gap: 5px; }
.workflow-filters :deep(.el-button + .el-button) { margin-left: 0; }
.workflow-sales { display: flex; flex-wrap: wrap; gap: 2px 8px; }
.workflow-row-actions { display: flex; flex-wrap: nowrap; justify-content: center; align-items: center; gap: 10px; white-space: nowrap; }
.workflow-row-actions :deep(.el-button) { flex-shrink: 0; margin: 0; }
.workflow :deep(.el-table) { --el-table-header-bg-color: #f1f5f7; --el-table-header-text-color: #415764; }
.workflow-detail-heading { display: flex; align-items: center; gap: 10px; margin-bottom: 16px; }
.workflow-detail-heading h2 { margin: 0; color: var(--ink); font-size: 21px; overflow-wrap: anywhere; }
.workflow-fields {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(145px, 1fr));
  gap: 12px 16px;
  margin: 0;
  padding: 14px;
  background: #f7fafb;
  border: 1px solid var(--line);
  border-radius: 7px;
}
.workflow-fields dt { color: var(--muted); font-size: 12px; }
.workflow-fields dd { margin: 4px 0 0; overflow-wrap: anywhere; color: var(--ink); }
.workflow-detail-section { margin-top: 10px; }
.workflow-detail-section h3 { margin: 0 0 8px; color: var(--ink); font-size: 15px; }
.workflow-photo-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  padding: 10px 14px; border: 1px solid var(--line); border-radius: 7px; background: #f7fafb;
}
.workflow-photo-name { overflow-wrap: anywhere; color: var(--ink); font-size: 13px; }
.workflow-photo-actions { display: flex; align-items: center; gap: 10px; flex-shrink: 0; }
</style>
