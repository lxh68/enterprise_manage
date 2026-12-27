<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { ElButton, ElDrawer } from 'element-plus'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/drawer/style/css'
import type { ReviewRow } from '../workflowReview'
import { procurementApi, type AttachmentPreview } from '../api'
import AttachmentPreviewDialog from './AttachmentPreviewDialog.vue'
import SalesOrderLink from './SalesOrderLink.vue'
import TraceIcon from './TraceIcon.vue'

const props = defineProps<{
  row?: ReviewRow
  persistent?: boolean
}>()

const visible = defineModel<boolean>({ required: true })

const isDirect = computed(() => props.row?.directOutstanding != null)
const fieldMap = computed(() => new Map((props.row?.fields ?? []).map(item => [item.label, item.value])))
const fieldText = (label: string) => {
  const value = fieldMap.value.get(label)
  return value === undefined || value === null || value === '' ? '—' : String(value)
}

const statusTone = computed(() => {
  const status = props.row?.status || ''
  if (['已归档', '客户已签收'].includes(status)) return 'completed'
  if (['部分签收'].includes(status)) return 'in_progress'
  if (['不合格'].includes(status)) return 'danger'
  return 'warning'
})

const photoSrc = ref('')
const photoLoading = ref(false)
const photoError = ref('')
const zoomOpen = ref(false)
const zoomLoader = shallowRef<(index: number) => Promise<AttachmentPreview>>()

let loadToken = 0

async function loadInlinePhoto() {
  const token = ++loadToken
  photoSrc.value = ''
  photoError.value = ''
  const row = props.row
  if (!visible.value || !row?.deliveryPhoto || !props.persistent) return
  photoLoading.value = true
  try {
    const preview = await procurementApi.workflow.previewAttachment(
      { batchId: row.id, photoId: row.deliveryPhoto.id },
      1,
    )
    if (token !== loadToken) return
    if (preview.kind === 'image' && preview.image) {
      photoSrc.value = 'data:image/jpeg;base64,' + preview.image
    } else {
      photoError.value = '该凭证文件暂不支持直接预览，请下载查看。'
    }
  } catch (error) {
    if (token !== loadToken) return
    photoError.value = error instanceof Error ? error.message : '交付凭证照片加载失败'
  } finally {
    if (token === loadToken) photoLoading.value = false
  }
}

watch([visible, () => props.row?.id, () => props.row?.deliveryPhoto?.id], () => {
  void loadInlinePhoto()
}, { immediate: true })

function openZoom() {
  const row = props.row
  if (!row?.deliveryPhoto || !props.persistent) return
  zoomLoader.value = index => procurementApi.workflow.previewAttachment(
    { batchId: row.id, photoId: row.deliveryPhoto!.id },
    index,
  )
  zoomOpen.value = true
}

watch(zoomOpen, open => {
  if (!open) zoomLoader.value = undefined
})

const downloadError = ref('')
async function downloadPhoto() {
  const row = props.row
  if (!row?.deliveryPhoto || !props.persistent) return
  downloadError.value = ''
  try {
    await procurementApi.workflow.downloadDeliveryPhoto(row.id, row.deliveryPhoto.id)
  } catch (error) {
    downloadError.value = error instanceof Error ? error.message : '无法下载交付凭证照片'
  }
}

function formatSize(bytes?: number) {
  if (!bytes || bytes <= 0) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

const infoPairs = computed(() => {
  if (!props.row) return []
  const skip = new Set(['采购单号', '销售单号', '供应商', '到货日期', '发货日期', '交付凭证照片'])
  return props.row.fields
    .filter(item => !skip.has(item.label))
    .map(item => ({ label: item.label, value: item.value === '' ? '—' : String(item.value) }))
})
</script>

<template>
  <ElDrawer
    v-model="visible"
    size="min(920px, 94vw)"
    class="delivery-detail-drawer"
    :show-close="false"
    append-to-body
  >
    <template #header>
      <div class="dd-header">
        <div class="dd-header-brand">
          <span class="dd-header-icon" aria-hidden="true">
            <TraceIcon :name="isDirect ? 'truck' : 'warehouse'" :size="20" />
          </span>
          <div class="dd-header-titles">
            <div class="dd-title-row">
              <h2>{{ row?.id || '交付登记明细' }}</h2>
              <span v-if="row" class="dd-status-pill" :class="'is-' + statusTone">{{ row.status }}</span>
              <span class="dd-route-pill">{{ isDirect ? '供应商直发客户' : '发到我司仓库' }}</span>
            </div>
            <p>查看交付批次、验收数量与交付凭证照片</p>
          </div>
        </div>
        <button type="button" class="dd-close-btn" aria-label="关闭抽屉" title="关闭" @click="visible = false">
          <TraceIcon name="close" :size="18" />
        </button>
      </div>
    </template>

    <div v-if="row" class="dd-body">
      <!-- 一、核心概览 -->
      <section class="dd-overview" aria-label="交付批次概览">
        <div class="dd-overview-item">
          <span class="dd-overview-icon"><TraceIcon name="clipboard" :size="20" /></span>
          <div class="dd-overview-text">
            <span class="dd-overview-label">采购单号</span>
            <strong class="dd-overview-value is-mono">{{ fieldText('采购单号') }}</strong>
          </div>
        </div>
        <div class="dd-overview-item">
          <span class="dd-overview-icon"><TraceIcon name="document" :size="20" /></span>
          <div class="dd-overview-text">
            <span class="dd-overview-label">销售单号</span>
            <div class="dd-overview-links">
              <SalesOrderLink v-for="no in row.salesNos ?? []" :key="no" :order-no="no" />
              <strong v-if="!row.salesNos?.length" class="dd-overview-value">—</strong>
            </div>
          </div>
        </div>
        <div class="dd-overview-item">
          <span class="dd-overview-icon"><TraceIcon name="supplier" :size="20" /></span>
          <div class="dd-overview-text">
            <span class="dd-overview-label">供应商</span>
            <strong class="dd-overview-value">{{ fieldText('供应商') }}</strong>
          </div>
        </div>
        <div class="dd-overview-item">
          <span class="dd-overview-icon"><TraceIcon name="calendar" :size="20" /></span>
          <div class="dd-overview-text">
            <span class="dd-overview-label">{{ isDirect ? '发货日期' : '到货日期' }}</span>
            <strong class="dd-overview-value is-mono">{{ isDirect ? fieldText('发货日期') : fieldText('到货日期') }}</strong>
          </div>
        </div>
      </section>

      <!-- 二、基本信息 -->
      <section v-if="infoPairs.length" class="dd-section" aria-label="基本信息">
        <header class="dd-section-head">
          <span class="dd-section-accent" aria-hidden="true" />
          <span class="dd-section-icon"><TraceIcon name="document" :size="16" /></span>
          <h3>基本信息</h3>
        </header>
        <div class="dd-kv-grid">
          <div v-for="item in infoPairs" :key="item.label" class="dd-kv-cell">
            <span class="dd-kv-label">{{ item.label }}</span>
            <span class="dd-kv-value">{{ item.value }}</span>
          </div>
        </div>
      </section>

      <!-- 三、交付凭证照片（直接加载展示） -->
      <section class="dd-section" aria-label="交付凭证照片">
        <header class="dd-section-head">
          <span class="dd-section-accent" aria-hidden="true" />
          <span class="dd-section-icon"><TraceIcon name="upload" :size="16" /></span>
          <h3>交付凭证照片</h3>
          <div v-if="row.deliveryPhoto && persistent" class="dd-photo-head-actions">
            <ElButton link type="primary" @click="openZoom">查看大图</ElButton>
            <ElButton link type="primary" @click="downloadPhoto">下载原图</ElButton>
          </div>
        </header>

        <div v-if="row.deliveryPhoto" class="dd-photo-card">
          <div class="dd-photo-stage">
            <div v-if="photoLoading" class="dd-photo-placeholder">正在加载交付凭证照片…</div>
            <img
              v-else-if="photoSrc"
              :src="photoSrc"
              :alt="row.deliveryPhoto.name"
              class="dd-photo-img"
              title="点击查看大图"
              @click="openZoom"
            />
            <div v-else-if="photoError" class="dd-photo-placeholder is-error">{{ photoError }}</div>
            <div v-else class="dd-photo-placeholder">{{ row.deliveryPhoto.name }}</div>
          </div>
          <div class="dd-photo-meta">
            <span class="dd-photo-name" :title="row.deliveryPhoto.name">{{ row.deliveryPhoto.name }}</span>
            <span v-if="formatSize(row.deliveryPhoto.size)" class="dd-photo-size is-mono">{{ formatSize(row.deliveryPhoto.size) }}</span>
          </div>
          <p v-if="downloadError" class="dd-photo-error">{{ downloadError }}</p>
        </div>
        <div v-else class="dd-photo-empty">暂无交付凭证照片</div>
      </section>

      <!-- 四、验收/签收明细表格 -->
      <section v-for="detail in row.details" :key="detail.title" class="dd-section" :aria-label="detail.title">
        <header class="dd-section-head">
          <span class="dd-section-accent" aria-hidden="true" />
          <span class="dd-section-icon"><TraceIcon name="package" :size="16" /></span>
          <h3>{{ detail.title }}</h3>
        </header>
        <div class="dd-table-wrap">
          <table class="dd-table">
            <thead>
              <tr>
                <th v-for="col in detail.columns" :key="col.key" :class="{ 'is-right': col.align === 'right' }">
                  {{ col.label }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(item, idx) in detail.rows" :key="idx">
                <td v-for="col in detail.columns" :key="col.key" :class="{ 'is-right is-mono': col.align === 'right', 'is-mono': col.key === 'orderNo' || col.key === 'date' }">
                  {{ item[col.key] === '' || item[col.key] === undefined ? '—' : item[col.key] }}
                </td>
              </tr>
              <tr v-if="!detail.rows.length">
                <td :colspan="detail.columns.length" class="dd-table-empty">暂无记录</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>
  </ElDrawer>

  <AttachmentPreviewDialog v-model="zoomOpen" :name="row?.deliveryPhoto?.name || '交付凭证照片'" :load="zoomLoader" />
</template>

<style scoped>
:global(.delivery-detail-drawer .el-drawer__header) {
  margin-bottom: 0;
  padding: 14px 20px;
  border-bottom: 1px solid #E2E8F0;
  background: #FFFFFF;
}
:global(.delivery-detail-drawer .el-drawer__body) {
  padding: 16px 20px 22px;
  background: #FFFFFF;
  color: #344054;
}

.dd-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
}
.dd-header-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.dd-header-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 8px;
  background: #EDF7F3;
  color: #087F5B;
  flex-shrink: 0;
}
.dd-header-titles {
  min-width: 0;
}
.dd-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.dd-title-row h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  color: #182230;
  font-variant-numeric: tabular-nums;
}
.dd-header-titles p {
  margin: 2px 0 0;
  font-size: 12px;
  color: #667085;
}
.dd-status-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: 5px;
  font-size: 12px;
  font-weight: 600;
}
.dd-status-pill.is-completed { background: #DCFCE7; color: #16A34A; }
.dd-status-pill.is-in_progress { background: #EFF6FF; color: #2563EB; }
.dd-status-pill.is-warning { background: #FFF4E8; color: #EA7600; }
.dd-status-pill.is-danger { background: #FEE2E2; color: #DC2626; }
.dd-route-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: 5px;
  background: #EDF7F3;
  color: #087F5B;
  font-size: 12px;
  font-weight: 600;
}
.dd-close-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #667085;
  cursor: pointer;
}
.dd-close-btn:hover {
  background: #F2F4F7;
  color: #182230;
}

.dd-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

/* 一、核心概览 */
.dd-overview {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  border: 1px solid #DCECE5;
  border-radius: 8px;
  background: #F3F9F6;
  overflow: hidden;
}
.dd-overview-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  min-width: 0;
}
.dd-overview-item + .dd-overview-item::before {
  content: '';
  position: absolute;
  left: 0;
  top: 22%;
  bottom: 22%;
  width: 1px;
  background: #DCECE5;
}
.dd-overview-icon {
  display: inline-flex;
  color: #087F5B;
  flex-shrink: 0;
}
.dd-overview-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1;
}
.dd-overview-label {
  font-size: 12px;
  color: #667085;
}
.dd-overview-value {
  font-size: 14px;
  font-weight: 700;
  color: #182230;
  overflow-wrap: anywhere;
}
.dd-overview-links {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
  font-size: 14px;
  font-weight: 600;
}
.is-mono {
  font-variant-numeric: tabular-nums;
}

/* 模块标题 */
.dd-section-head {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-bottom: 8px;
}
.dd-section-accent {
  width: 3px;
  height: 15px;
  border-radius: 2px;
  background: #087F5B;
  flex-shrink: 0;
}
.dd-section-icon {
  display: inline-flex;
  color: #087F5B;
}
.dd-section-head h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 700;
  color: #182230;
}
.dd-photo-head-actions {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 10px;
}

/* 二、基本信息网格 */
.dd-kv-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 1px;
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  background: #E2E8F0;
  overflow: hidden;
}
.dd-kv-cell {
  display: flex;
  align-items: stretch;
  background: #FFFFFF;
  min-width: 0;
}
.dd-kv-label {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
  min-width: 88px;
  padding: 9px 12px;
  background: #F8FAFC;
  border-right: 1px solid #E2E8F0;
  color: #475467;
  font-size: 12.5px;
  font-weight: 500;
}
.dd-kv-value {
  display: flex;
  align-items: center;
  flex: 1;
  min-width: 0;
  padding: 9px 12px;
  color: #182230;
  font-size: 13px;
  overflow-wrap: anywhere;
}

/* 三、交付凭证照片直出卡片 */
.dd-photo-card {
  border: 1px solid #E2E8F0;
  border-radius: 8px;
  background: #FFFFFF;
  overflow: hidden;
}
.dd-photo-stage {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 180px;
  padding: 14px;
  background: #F8FAFC;
}
.dd-photo-img {
  display: block;
  max-width: 100%;
  max-height: 360px;
  width: auto;
  height: auto;
  object-fit: contain;
  border-radius: 6px;
  border: 1px solid #E2E8F0;
  background: #FFFFFF;
  cursor: zoom-in;
}
.dd-photo-placeholder {
  font-size: 13px;
  color: #667085;
}
.dd-photo-placeholder.is-error {
  color: #DC2626;
}
.dd-photo-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 14px;
  border-top: 1px solid #E2E8F0;
  background: #FFFFFF;
}
.dd-photo-name {
  font-size: 12.5px;
  font-weight: 500;
  color: #344054;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dd-photo-size {
  font-size: 12px;
  color: #667085;
  flex-shrink: 0;
}
.dd-photo-error {
  margin: 0;
  padding: 6px 14px 10px;
  font-size: 12px;
  color: #DC2626;
}
.dd-photo-empty {
  padding: 12px 14px;
  border: 1px dashed #E2E8F0;
  border-radius: 8px;
  background: #F8FAFC;
  color: #667085;
  font-size: 13px;
}

/* 四、明细表格 */
.dd-table-wrap {
  overflow-x: auto;
  border: 1px solid #E2E8F0;
  border-radius: 8px;
}
.dd-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.dd-table thead th {
  padding: 9px 12px;
  background: #E8F3EE;
  border-bottom: 1px solid #D5E8DF;
  color: #076B4D;
  font-size: 13px;
  font-weight: 600;
  text-align: left;
  white-space: nowrap;
}
.dd-table tbody td {
  padding: 9px 12px;
  border-bottom: 1px solid #EEF2F6;
  color: #344054;
  overflow-wrap: anywhere;
}
.dd-table tbody tr:last-child td {
  border-bottom: 0;
}
.dd-table tbody tr:hover td {
  background: #F4FAF7;
}
.dd-table .is-right {
  text-align: right;
  white-space: nowrap;
}
.dd-table-empty {
  text-align: center;
  color: #667085;
  padding: 14px 12px !important;
}

@media (max-width: 760px) {
  .dd-overview {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .dd-overview-item + .dd-overview-item::before {
    display: none;
  }
  .dd-overview-item {
    border-top: 1px solid #DCECE5;
  }
  .dd-overview-item:nth-child(1),
  .dd-overview-item:nth-child(2) {
    border-top: 0;
  }
  .dd-overview-item:nth-child(even) {
    border-left: 1px solid #DCECE5;
  }
}
</style>
