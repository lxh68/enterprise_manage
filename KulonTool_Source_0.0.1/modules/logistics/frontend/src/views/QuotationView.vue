<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElAlert, ElButton, ElInput, ElOption, ElSelect, ElTable, ElTableColumn,
  ElTabs, ElTabPane, ElTag } from 'element-plus'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/input-number/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/tabs/style/css'
import 'element-plus/es/components/tag/style/css'
import EmptyState from '../../../../procurement/frontend/src/components/EmptyState.vue'
import PaginationBar from '../../../../procurement/frontend/src/components/PaginationBar.vue'
import ChannelManager from './ChannelManager.vue'
import InquiryDetail from './InquiryDetail.vue'
import InquiryEditor from './InquiryEditor.vue'
import InquiryDialog from './InquiryDialog.vue'
import { call as rpc } from '../api'
import { amount, buyerAction, encodeImage, formatTime, roundNames, statuses, statusTypes,
  type Attachment, type AuditItem, type Capability, type FileContent, type Inquiry, type InquiryPage,
  type ProductUpload, type Requirement, type Status, type Summary } from '../quotation'
import './quotation.css'

const sessionCapability = ref<Capability>()
const ownWorkspace = ref(false)
const caps = computed(() => {
  const current = sessionCapability.value
  return ownWorkspace.value && current ? { ...current, buy: false, internal: false, sales: true } : current
})
function call<T>(action: string, body: object = {}) {
  return rpc<T>(action, ownWorkspace.value ? { ...body, workspace: 'own' } : body)
}
const tab = ref('active')
const rows = ref<Summary[]>([])
const total = ref(0)
const stats = ref<Partial<Record<Status, number>>>({})
const page = ref(1)
const pageSize = 30
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const hasAppliedFilters = ref(false)
const filters = ref({ round: '', status: '', owner: '', number: '', customer: '', destination: '', start_date: '', end_date: '' })
const activeStates: Status[] = ['draft', 'submitted', 'in_progress', 'pending_customer']
const historyStates: Status[] = ['feedback', 'completed', 'cancelled']
const topStates = [
  { status: 'submitted', icon: 'tag' },
  { status: 'in_progress', icon: 'inquiry' },
  { status: 'pending_customer', icon: 'confirm' },
  { status: 'completed', icon: 'complete' },
] as const
const visibleStates = computed(() => tab.value === 'history' ? historyStates :
  activeStates.filter(state => state !== 'draft' || caps.value?.sales))
const canCreateFromEmpty = computed(() => caps.value?.sales && tab.value === 'active')
const emptyDescription = computed(() => {
  if (hasAppliedFilters.value) return canCreateFromEmpty.value ? '请调整筛选条件，或新建询价。' : '请调整筛选条件后重试。'
  if (tab.value === 'history') return '已反馈、已完成或已取消的询价会显示在这里。'
  return canCreateFromEmpty.value ? '新建询价后，即可在此查看处理进度。' : '业务员提交的询价会显示在这里。'
})
const showDetail = ref(false)
const detailLoading = ref(false)
const detailError = ref('')
const detail = ref<Inquiry>()
const log = ref<AuditItem[]>([])
const nextLog = ref<number | null>(null)
const detailPanel = ref<InstanceType<typeof InquiryDetail>>()
const editor = ref<InstanceType<typeof InquiryEditor>>()
const editorId = ref<string>()
const editorError = ref('')
const showPreview = ref(false)
const previewTitle = ref('')
const previewError = ref('')
const previewSrc = ref('')
const showCancel = ref(false)
let listRevision = 0
let detailRevision = 0
let previewRevision = 0

function message(cause: unknown) { return cause instanceof Error ? cause.message : String(cause) }

async function initialize() {
  try {
    sessionCapability.value = await rpc<Capability>('capabilities')
    await load()
  } catch (cause) {
    error.value = message(cause)
  }
}
onMounted(() => void initialize())

async function load(newPage = 1) {
  if (tab.value === 'channels') return
  const revision = ++listRevision
  loading.value = true
  error.value = ''
  try {
    const query = Object.fromEntries(Object.entries(filters.value)
      .filter(([, value]) => value.trim()).map(([key, value]) => [key, key === 'round' ? Number(value) : value.trim()]))
    const result = await call<InquiryPage>('inquiry.list', {
      ...query, history: tab.value === 'history', limit: pageSize, offset: (newPage - 1) * pageSize,
    })
    if (revision !== listRevision) return
    if (newPage > 1 && !result.items.length) {
      await load(Math.max(1, Math.ceil(result.total / pageSize)))
      return
    }
    rows.value = result.items
    hasAppliedFilters.value = Object.keys(query).length > 0
    total.value = result.total
    stats.value = result.stats
    page.value = newPage
  } catch (cause) {
    if (revision === listRevision) error.value = message(cause)
  } finally {
    if (revision === listRevision) loading.value = false
  }
}
function setTab() {
  filters.value.status = ''
  void load()
}
function filterStatus(status: Status) {
  tab.value = historyStates.includes(status) ? 'history' : 'active'
  filters.value.status = status
  void load()
}

async function openDetail(id: string) {
  const request = ++detailRevision
  detail.value = undefined
  showDetail.value = true
  detailLoading.value = true
  detailError.value = ''
  log.value = []
  nextLog.value = null
  try {
    const [result, audit] = await Promise.all([
      call<Inquiry>('inquiry.get', { id }),
      call<{ items: AuditItem[]; next: number | null }>('inquiry.history', { id }),
    ])
    if (request === detailRevision) {
      detail.value = result
      log.value = audit.items
      nextLog.value = audit.next
    }
  } catch (cause) {
    if (request === detailRevision) detailError.value = message(cause)
  } finally {
    if (request === detailRevision) detailLoading.value = false
  }
}

async function openListAction(row: Summary) {
  await openDetail(row.id)
  if (caps.value?.buy && row.status === 'submitted' && showDetail.value &&
      detail.value?.id === row.id && detail.value.status === 'submitted') await mutate('inquiry.start')
}

async function loadHistory(id: string, before?: number) {
  try {
    const audit = await call<{ items: AuditItem[]; next: number | null }>('inquiry.history', { id, ...(before ? { before } : {}) })
    if (detail.value?.id !== id) return
    log.value = before ? [...log.value, ...audit.items] : audit.items
    nextLog.value = audit.next
  } catch (cause) {
    detailError.value = message(cause)
  }
}
function moreHistory() {
  if (detail.value && nextLog.value) void loadHistory(detail.value.id, nextLog.value)
}

function openEditor(edit = false) {
  editorError.value = ''
  editorId.value = edit ? detail.value?.id : undefined
  editor.value?.open(edit ? detail.value : undefined)
}

async function saveDraft(cargo: Requirement, submit: boolean, removed: string[], productFiles: ProductUpload[]) {
  if (busy.value) return
  busy.value = true
  editorError.value = ''
  try {
    let current = editorId.value && detail.value?.id === editorId.value ? detail.value : undefined
    const directSubmit = submit && !current && !productFiles.length
    current = current
      ? await call<Inquiry>('draft.save', { id: current.id, revision: current.revision, requirement: cargo })
      : await call<Inquiry>('inquiry.create', { requirement: cargo, submit: directSubmit })
    detail.value = current
    editorId.value = current.id
    for (const file_id of removed) {
      current = await call<Inquiry>('product_image.remove', { id: current.id, revision: current.revision, file_id })
      detail.value = current
      editor.value?.removedFile(file_id)
    }
    for (const product of productFiles) {
      const upload = await encodeImage(product.file)
      current = await call<Inquiry>('product_image.add', { id: current.id, revision: current.revision,
        model: product.model, file: upload })
      detail.value = current
      const photo = current.product_images?.find(item => item.model === product.model.toLowerCase())
      if (photo) editor.value?.savedProduct(photo, current.id)
    }
    if (submit && !directSubmit) current = await call<Inquiry>('inquiry.submit', { id: current.id, revision: current.revision })
    detail.value = current
    editor.value?.close()
    void load(page.value)
    await openDetail(current.id)
  } catch (cause) {
    editorError.value = message(cause)
    void load(page.value)
  } finally {
    busy.value = false
  }
}

function openAction(action: string, params?: object) {
  if (action === 'inquiry.cancel') showCancel.value = true
  else void mutate(action, params)
}

async function mutate(action: string, params: object = {}) {
  if (!detail.value || busy.value) return
  const row = detail.value
  busy.value = true
  detailError.value = ''
  try {
    const request = ++detailRevision
    const finalOffer = action === 'saveFinalOffer'
    let current = await call<Inquiry>(finalOffer ? 'quote.save' : action, { id: row.id,
      ...(action !== 'customer.confirm' ? { revision: row.revision } : {}), ...params })
    if (finalOffer) {
      const saved = current.quotes?.find(quote => !row.quotes?.some(prior => prior.id === quote.id))
      if (request === detailRevision) detail.value = current
      if (!saved || saved.comparison_issue) throw new Error(saved?.comparison_issue || '无法识别刚保存的询价结果，请重新打开询价核对')
      current = await call<Inquiry>('quote.select', { id: row.id, revision: current.revision, quote_id: saved.id })
    }
    if (action === 'inquiry.cancel') showCancel.value = false
    if (request === detailRevision) {
      detail.value = current
      if (action === 'quote.publish') {
        tab.value = historyStates.includes(current.status) ? 'history' : 'active'
        if (filters.value.status !== current.status) filters.value.status = ''
      }
      if (action === 'customer.confirm') detailPanel.value?.resetConfirmation()
      await loadHistory(current.id)
    }
    void load(action === 'quote.publish' ? 1 : page.value)
  } catch (cause) {
    if (action === 'saveFinalOffer' && detail.value?.id === row.id) {
      await loadHistory(row.id)
      detailPanel.value?.quoteError(message(cause))
    }
    else detailError.value = message(cause)
  } finally {
    busy.value = false
  }
}

function startPreview(title: string) {
  previewTitle.value = title
  previewError.value = ''
  previewSrc.value = ''
  showPreview.value = true
  return ++previewRevision
}

async function loadSaved(file: Attachment, id = detail.value?.id) {
  if (!id) throw new Error('当前询价附件不可用')
  const result = await call<FileContent>('attachment.get', { id, file_id: file.id })
  return 'data:' + result.mime + ';base64,' + result.content
}

async function preview(file: Attachment) {
  if (!detail.value?.id) return
  const request = startPreview(file.filename)
  try {
    const source = await loadSaved(file)
    if (request === previewRevision) previewSrc.value = source
  } catch (cause) {
    if (request === previewRevision) previewError.value = message(cause)
  }
}

async function previewLocal(file: File) {
  const request = startPreview(file.name)
  try {
    const result = await encodeImage(file)
    const mime = /\.png$/i.test(file.name) ? 'image/png' : 'image/jpeg'
    if (request === previewRevision) previewSrc.value = 'data:' + mime + ';base64,' + result.content
  } catch (cause) {
    if (request === previewRevision) previewError.value = message(cause)
  }
}

function resetFilters() {
  for (const key of Object.keys(filters.value) as (keyof typeof filters.value)[]) filters.value[key] = ''
  void load()
}

function switchWorkspace() {
  if (busy.value) return
  ownWorkspace.value = !ownWorkspace.value
  tab.value = 'active'
  rows.value = []
  stats.value = {}
  total.value = 0
  detail.value = undefined
  showDetail.value = false
  detailRevision++
  resetFilters()
}
</script>

<template>
  <section class="quotation-workbench procurement-workbench-theme">
    <header class="quotation-heading">
      <h1><i class="logistics-icon icon-truck" aria-hidden="true"></i><span>物流比价管理</span></h1>
      <div>
        <ElButton v-if="caps?.dual_workspace" :disabled="busy || showDetail" @click="switchWorkspace">
          {{ ownWorkspace ? '返回物流工作台' : '我的询价' }}
        </ElButton>
        <ElButton v-if="caps?.sales" type="primary" class="quotation-new" :disabled="busy" @click="openEditor()">
          <i class="logistics-icon icon-add" aria-hidden="true"></i>新建询价
        </ElButton>
      </div>
    </header>
    <div v-if="!caps" class="quotation-initial">
      <template v-if="error">
        <ElAlert :title="error" type="error" :closable="false" />
        <ElButton @click="initialize">重试</ElButton>
      </template>
      <p v-else class="quotation-loading" role="status"><span class="quotation-spinner" aria-hidden="true"></span>正在读取询价…</p>
    </div>
    <template v-if="caps">
      <div class="quotation-stats" aria-label="询价统计">
        <button v-for="{ status, icon } in topStates" :key="status" type="button"
          class="quotation-stat" :class="'quotation-tone--' + status"
          :aria-pressed="filters.status === status" @click="filterStatus(status)">
          <span class="stat-icon"><i :class="['logistics-icon', 'icon-' + icon]" aria-hidden="true"></i></span>
          <span class="stat-copy"><span>{{ statuses[status] }}</span><strong>{{ stats[status] ?? '—' }}</strong></span>
        </button>
      </div>
      <div class="quotation-panel">
        <ElTabs v-model="tab" class="quotation-tabs" @tab-change="setTab">
          <ElTabPane name="active">
            <template #label><span class="quotation-tab-label"><i class="logistics-icon icon-task" aria-hidden="true"></i>询价任务</span></template>
          </ElTabPane>
          <ElTabPane name="history">
            <template #label><span class="quotation-tab-label"><i class="logistics-icon icon-history" aria-hidden="true"></i>历史询价</span></template>
          </ElTabPane>
          <ElTabPane v-if="caps.internal" name="channels">
            <template #label><span class="quotation-tab-label"><i class="logistics-icon icon-truck" aria-hidden="true"></i>物流渠道</span></template>
          </ElTabPane>
        </ElTabs>
        <div v-if="tab === 'channels'" class="quotation-channels"><ChannelManager :buy="caps.buy" /></div>
        <template v-else>
          <form class="quotation-filters" aria-label="询价筛选" @submit.prevent="load()">
            <div class="quotation-filter-fields">
              <label>询价编号<ElInput v-model="filters.number" placeholder="输入询价编号" aria-label="询价编号" clearable /></label>
              <label>客户名称<ElInput v-model="filters.customer" placeholder="输入客户名称" aria-label="客户名称" clearable /></label>
              <label>目的国家或地区<ElInput v-model="filters.destination" placeholder="输入国家或地区" aria-label="目的国家或地区" clearable /></label>
              <div class="quotation-filter-field">
                <label for="quotation-filter-type">询价类型</label>
                <ElSelect id="quotation-filter-type" v-model="filters.round" placeholder="全部类型" aria-label="询价类型" clearable>
                  <ElOption v-for="(label, value) in roundNames" :key="value" :label="label" :value="String(value)" />
                </ElSelect>
              </div>
              <div class="quotation-filter-field">
                <label for="quotation-filter-status">当前状态</label>
                <ElSelect id="quotation-filter-status" v-model="filters.status" placeholder="全部状态" aria-label="当前状态" clearable>
                  <ElOption v-for="value in visibleStates" :key="value" :label="statuses[value]" :value="value" />
                </ElSelect>
              </div>
            </div>
            <div class="quotation-filter-tools">
              <fieldset class="date-filter">
                <legend>提交日期范围</legend>
                <div class="date-fields">
                  <label class="date-control">
                    <input v-model="filters.start_date" aria-label="开始日期" type="date" class="native-field" />
                    <i class="logistics-icon icon-calendar" aria-hidden="true"></i>
                  </label>
                  <span aria-hidden="true">至</span>
                  <label class="date-control">
                    <input v-model="filters.end_date" aria-label="结束日期" type="date" class="native-field" />
                    <i class="logistics-icon icon-calendar" aria-hidden="true"></i>
                  </label>
                </div>
              </fieldset>
              <label v-if="caps.internal" class="filter-owner">业务员账号
                <ElInput v-model="filters.owner" placeholder="输入业务员账号" aria-label="业务员账号" clearable />
              </label>
              <div class="filter-actions">
                <ElButton type="primary" native-type="submit" :loading="loading">
                  <i v-if="!loading" class="logistics-icon icon-search" aria-hidden="true"></i>查询
                </ElButton>
                <ElButton :disabled="loading" @click="resetFilters">
                  <i class="logistics-icon icon-reset" aria-hidden="true"></i>重置
                </ElButton>
              </div>
            </div>
          </form>
          <div class="quotation-table-region" :aria-busy="loading">
            <ElTable :data="loading || error ? [] : rows" height="100%" row-key="id" class="quotation-table">
              <ElTableColumn label="询价编号 / 类型" min-width="156">
                <template #default="{ row }">
                  <ElButton link type="primary" class="number-link" :title="row.number" @click="openDetail(row.id)">{{ row.number }}</ElButton>
                  <small class="cell-secondary">{{ roundNames[(row as Summary).round] }}</small>
                </template>
              </ElTableColumn>
              <ElTableColumn label="客户 / 目的地" min-width="135">
                <template #default="{ row }">
                  <span class="cell-primary" :title="row.customer">{{ row.customer || '—' }}</span>
                  <small class="cell-secondary" :title="row.destination">{{ row.destination || '—' }}</small>
                </template>
              </ElTableColumn>
              <ElTableColumn v-if="caps.internal" label="箱数 / 总重量" min-width="115">
                <template #default="{ row }">
                  <span class="cell-primary">{{ row.boxes }} 箱</span>
                  <small class="cell-secondary">{{ row.weight }} {{ row.weight_unit }}</small>
                </template>
              </ElTableColumn>
              <ElTableColumn label="指定运输方式" min-width="116" show-overflow-tooltip>
                <template #default="{ row }">{{ row.transport || '未指定' }}</template>
              </ElTableColumn>
              <ElTableColumn v-if="caps.sales" label="有效客户运费" min-width="130" align="right" show-overflow-tooltip>
                <template #default="{ row }">
                  <strong class="quotation-amount" :class="{ 'quotation-amount-empty': row.customer_price == null }">{{ amount(row.customer_price, row.currency) }}</strong>
                </template>
              </ElTableColumn>
              <ElTableColumn :label="caps.sales ? '提交时间' : '业务员 / 提交时间'" min-width="147">
                <template #default="{ row }">
                  <span v-if="caps.internal" class="cell-primary" :title="row.owner">{{ row.owner }}</span>
                  <span :class="caps.sales ? 'cell-primary' : 'cell-secondary'" :title="formatTime(row.submitted_at)">{{ formatTime(row.submitted_at) }}</span>
                </template>
              </ElTableColumn>
              <ElTableColumn :label="caps.sales ? '询价进度' : '处理状态'" min-width="117">
                <template #default="{ row }">
                  <ElTag :type="statusTypes[(row as Summary).status]" size="small" effect="light"
                    :class="['quotation-status', 'quotation-tone--' + row.status]">{{ statuses[(row as Summary).status] }}</ElTag>
                  <small v-if="row.baseline_pending" class="cell-secondary warning-text">报价基准待核实</small>
                </template>
              </ElTableColumn>
              <ElTableColumn label="操作" :width="caps.buy ? 96 : 73" align="right" fixed="right">
                <template #default="{ row }"><ElButton link type="primary" @click="openListAction(row as Summary)">{{ caps.buy ? buyerAction(row.status) : '详情' }}</ElButton></template>
              </ElTableColumn>
              <template #empty>
                <p v-if="loading" class="quotation-loading" role="status"><span class="quotation-spinner" aria-hidden="true"></span>正在读取询价…</p>
                <div v-else-if="error" class="quotation-error" role="alert">
                  <EmptyState title="询价加载失败" :description="error">
                    <template #action><ElButton @click="load(page)">重试</ElButton></template>
                  </EmptyState>
                </div>
                <EmptyState v-else class="quotation-empty" title="暂无符合条件的询价" :description="emptyDescription">
                  <template #icon><span class="empty-icon"><i class="logistics-icon icon-empty" aria-hidden="true"></i></span></template>
                  <template v-if="canCreateFromEmpty" #action>
                    <ElButton :disabled="busy" @click="openEditor()"><i class="logistics-icon icon-add" aria-hidden="true"></i>新建询价</ElButton>
                  </template>
                </EmptyState>
              </template>
            </ElTable>
          </div>
          <PaginationBar :page="page" :total="error ? 0 : total" :page-size="pageSize" @update:page="load" />
        </template>
      </div>
      <InquiryDetail v-model="showDetail" ref="detailPanel" :inquiry="detail" :capabilities="caps" :log="log"
        :next="nextLog" :loading="detailLoading" :busy="busy" :error="detailError" :load-saved="loadSaved" @action="openAction" @history="moreHistory"
        @edit="openEditor(true)" @preview="preview" />
      <InquiryEditor v-if="caps.sales" ref="editor" :busy="busy" :transport="caps.inquiry_transport_methods" :server-error="editorError" :load-saved="loadSaved"
        @save="saveDraft" @preview="preview" @preview-local="previewLocal" />
    </template>
    <InquiryDialog v-model="showPreview" :title="previewTitle" :max-width="800" icon="image" class="inquiry-preview-dialog" close-on-backdrop
      @closed="previewRevision++; previewSrc = ''">
      <ElAlert v-if="previewError" type="error" :title="previewError" :closable="false" />
      <img v-else-if="previewSrc" :src="previewSrc" :alt="previewTitle" class="quotation-image" />
      <p v-else role="status">正在读取图片…</p>
    </InquiryDialog>
    <InquiryDialog v-model="showCancel" title="取消询价" :max-width="410" icon="document" :busy="busy">
      <p>取消后可在历史询价中查看记录。</p>
      <ElAlert v-if="detailError" type="error" :title="detailError" :closable="false" />
      <template #footer>
        <ElButton :disabled="busy" @click="showCancel = false">返回</ElButton>
        <ElButton type="danger" :loading="busy" @click="mutate('inquiry.cancel')">确认取消</ElButton>
      </template>
    </InquiryDialog>
  </section>
</template>
