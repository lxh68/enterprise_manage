<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElInput, ElOption, ElSelect, ElTable, ElTableColumn, ElTag } from 'element-plus'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/option/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/table-column/style/css'
import 'element-plus/es/components/tag/style/css'
import type { Demand } from '../demandReview'
import { allocated } from '../workflowReview'
import { useReviewSession } from '../reviewSession'
import ReviewActionDialog from '../components/ReviewActionDialog.vue'
import SalesOrderLink from '../components/SalesOrderLink.vue'
import PaginationBar from '../components/PaginationBar.vue'
import { procurementApi, type SalesOrderSummary } from '../api'
import { useModuleStore } from '../store'

const review = useReviewSession()
const moduleStore = useModuleStore()
const live = computed(() => moduleStore.info?.live_sales_orders === true)
const missingSource = computed(() => review.persistent && !live.value)
const createOpen = ref(false)
const feedback = ref('')

const query = ref('')
const appliedQuery = ref('')
const page = ref(1)
const filters = [{ id: 'pending', label: '待采购' }, { id: 'complete', label: '采购单已建齐' }, { id: 'all', label: '全部' }] as const
const filter = ref<typeof filters[number]['id']>('all')
function setFilter(value: typeof filter.value) {
  filter.value = value
  page.value = 1
}
const pageSize = 5
const refresh = ref(0)

// 孚盟实时：先分页取销售单摘要，再逐张读取商品明细
const remoteRows = ref<SalesOrderSummary[]>([])
const incompleteOrders = ref(new Set<string>())
const remoteOrders = ref<Demand[]>([])
const defaultOrders = ref<Demand[]>([])
const listLoading = ref(false)
const detailLoading = ref(false)
const listError = ref('')
const detailError = ref('')

// 演练样例：本地订单按单号、客户、型号过滤
const localMatches = computed(() => {
  const search = appliedQuery.value.toLocaleLowerCase()
  return review.orders.filter(order => !search || [order.orderNo, order.customer, order.salesperson,
    ...order.lines.flatMap(line => [line.model, line.name, line.code])].some(value => value?.toLocaleLowerCase().includes(search)))
})
const sourceOrders = computed(() => {
  const orders = new Map(localMatches.value.map(order => [order.orderNo, order]))
  if (live.value) for (const order of remoteOrders.value) orders.set(order.orderNo, order)
  return [...orders.values()]
})
const purchaseSources = computed(() => live.value ? [...new Map(
  [...defaultOrders.value, ...remoteOrders.value].map(order => [order.orderNo, order]),
).values()] : review.orders)
const hasPendingDemand = computed(() => purchaseSources.value.some(order => order.lines.some(line =>
  line.quantity - allocated(review.state.lists, line.id, order.orderNo) >= 1)))

const statusTypes: Record<string, 'success' | 'warning' | 'primary' | 'info'> = {
  已归档: 'success', 待出库: 'warning', 部分出库: 'primary', 履行中: 'primary', 待采购: 'warning', 采购单已建齐: 'success',
}

const orderGroups = computed(() => sourceOrders.value.map(order => {
  const lines = order.lines.filter(line => line.quantity > 0).map(line => {
    const bought = allocated(review.state.lists, line.id, order.orderNo)
    return { key: JSON.stringify([order.orderNo, line.id]), order, line, bought, remaining: Math.max(0, line.quantity - bought) }
  })
  const complete = lines.length > 0 && !incompleteOrders.value.has(order.orderNo) && lines.every(line => line.remaining === 0)
  return { order, lines, complete }
}).sort((a, b) => (a.order.deliveryDate || '9999').localeCompare(b.order.deliveryDate || '9999')))
const matchingGroups = computed(() => orderGroups.value.filter(group => filter.value === 'complete' ? group.complete
  : filter.value === 'all' ? group.lines.length > 0 : group.lines.some(line => line.remaining > 0)))
const totalOrders = computed(() => matchingGroups.value.length)
watch(totalOrders, total => {
  if (!listLoading.value && !detailLoading.value) page.value = Math.min(page.value, Math.max(1, Math.ceil(total / pageSize)))
})
const pageGroups = computed(() => matchingGroups.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const orderStatus = computed(() => new Map(pageGroups.value.map(({ order, complete, lines }) =>
  [order.orderNo, complete ? '采购单已建齐' : lines.some(row => row.bought > 0) ? '部分采购' : '待采购'])))
const rows = computed(() => pageGroups.value.flatMap(({ lines }) =>
  filter.value === 'pending' ? lines.filter(line => line.remaining > 0) : lines))
const groupSpan = computed(() => rows.value.map((row, index) => {
  if (index > 0 && rows.value[index - 1]!.order.orderNo === row.order.orderNo) return 0
  let span = 1
  while (rows.value[index + span]?.order.orderNo === row.order.orderNo) span += 1
  return span
}))

function spanMethod({ rowIndex, columnIndex }: { rowIndex: number; columnIndex: number }) {
  if (columnIndex !== 0 && columnIndex !== 1) return { rowspan: 1, colspan: 1 }
  const span = groupSpan.value[rowIndex] ?? 1
  return { rowspan: span, colspan: span ? 1 : 0 }
}

function created(message: string) {
  feedback.value = message
}

function search() {
  appliedQuery.value = query.value.trim()
  page.value = 1
  refresh.value += 1
}

watch([live, refresh], async ([enabled], _, onCleanup) => {
  let active = true
  onCleanup(() => { active = false })
  remoteRows.value = []
  remoteOrders.value = []
  listLoading.value = enabled
  if (!enabled) return
  listError.value = ''
  try {
    const summaries: SalesOrderSummary[] = []
    let offset = 0
    do {
      const result = await procurementApi.salesOrders(appliedQuery.value, offset, 50)
      if (!active) return
      summaries.push(...result.items)
      offset += result.items.length
      if (!result.items.length || offset >= result.total) break
    } while (active)
    remoteRows.value = summaries
  } catch (reason) {
    if (!active) return
    remoteRows.value = []
    listError.value = reason instanceof Error ? reason.message : '无法读取孚盟订单列表'
  } finally {
    if (active) listLoading.value = false
  }
}, { immediate: true })

watch(remoteRows, async (summaries, _, onCleanup) => {
  let active = true
  onCleanup(() => { active = false; detailLoading.value = false })
  detailLoading.value = summaries.length > 0
  detailError.value = ''
  const loaded: Demand[] = []
  const incomplete = new Set<string>()
  for (const summary of summaries) {
    try {
      const order = await procurementApi.salesOrder(summary.orderNo)
      if (!active) return
      if (order) {
        if (order.lines.some(line => line.quantity == null)) {
          incomplete.add(order.orderNo)
          detailError.value = '部分商品缺少需求数量，相关销售单暂不标记为采购单已建齐。'
        }
        const lines = order.lines.flatMap(line => line.quantity == null ? [] : [{ ...line, quantity: line.quantity }])
        loaded.push({ ...order, status: '待采购', lines })
      } else {
        detailError.value = '部分销售订单明细读取失败，可以重新查询。'
      }
    } catch {
      if (active) detailError.value = '部分销售订单明细读取失败，可以重新查询。'
    }
  }
  if (!active) return
  incompleteOrders.value = incomplete
  remoteOrders.value = loaded
  if (!appliedQuery.value && !listLoading.value && !listError.value) defaultOrders.value = loaded
  detailLoading.value = false
})

const loading = computed(() => listLoading.value || detailLoading.value)
const quantity = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 6 })
const unitPrice = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 8 })
function salesUnitPrice(price: number | null, order: Demand) {
  if (price == null || !Number.isFinite(price)) return '—'
  return [order.currency, unitPrice.format(price)].filter(Boolean).join(' ')
}
function salesUnitPriceCny(price: number | null, order: Demand) {
  const rate = order.cnyRate
  if (price == null || !Number.isFinite(price) || !order.currency || order.currency === 'CNY'
    || rate == null || !Number.isFinite(rate) || rate <= 0) return ''
  return '约 ¥' + unitPrice.format(price * rate)
}
const date = (value: string) => value || '—'
const emptyText = computed(() => {
  if (loading.value) return '正在读取采购需求…'
  if (listError.value) return listError.value
  if (detailError.value && !sourceOrders.value.length) return "暂时无法显示采购需求"
  if (live.value && !remoteRows.value.length) return appliedQuery.value ? '未找到销售订单' : '输入完整销售单号开始查询'
  return filter.value === 'complete' ? '没有采购单已建齐的销售单' : filter.value === 'pending' ? '没有待采购商品' : '暂无采购需求'
})
</script>

<template>
  <section class="procurement-screen procurement-workbench-theme demand">
    <header class="demand-heading">
      <div>
        <p class="demand-eyebrow">采购管理</p>
        <h1>采购需求</h1>
        <p class="demand-caption">点击销售单号查看订单信息、PI、已建采购量和关联采购单。</p>
      </div>
      <div v-if="!missingSource" class="demand-heading-actions">
        <ElTag type="info" effect="plain">{{ live ? '孚盟订单 · 只读' : review.imported ? '孚盟订单 · 本地评审' : '评审样例' }}</ElTag>
        <ElButton v-if="!review.persistent || moduleStore.info?.can_purchase" type="primary"
          :disabled="loading || !review.ready || !hasPendingDemand" @click="createOpen = true">创建采购单</ElButton>
      </div>
    </header>

    <div v-if="missingSource && !localMatches.length" class="demand-message" role="status">服务端尚未启用孚盟销售订单查询。</div>
    <section v-else class="procurement-list-card demand-pending" aria-label="采购需求列表">
      <div class="demand-pending-tools">
        <form class="demand-live-search" @submit.prevent="search">
          <ElInput v-model="query" clearable maxlength="128" aria-label="销售单号"
            :placeholder="live ? '输入完整销售单号' : '销售单号、客户或型号'" @clear="search" />
          <ElSelect class="demand-status-filter" :model-value="filter" aria-label="采购状态" @change="setFilter">
            <ElOption v-for="option in filters" :key="option.id" :value="option.id" :label="option.label" />
          </ElSelect>
          <ElButton native-type="submit" :loading="loading">查询</ElButton>
        </form>
      </div>
      <p v-if="feedback" class="demand-pending-message demand-feedback" role="status">{{ feedback }}</p>
      <p v-if="detailError" class="demand-pending-message" role="alert">{{ detailError }}</p>
      <ElTable :data="rows" row-key="key" size="small" border :span-method="spanMethod" :empty-text="emptyText">
        <ElTableColumn label="销售单号" min-width="170">
          <template #default="{ row }">
            <div class="demand-group">
              <div>
                <SalesOrderLink :order-no="row.order.orderNo" :order="row.order" />
                <small>交期 {{ date(row.order.deliveryDate) }}
                  <ElTag v-if="orderStatus.get(row.order.orderNo)" :type="statusTypes[orderStatus.get(row.order.orderNo)!] ?? 'info'" size="small" effect="plain">{{ orderStatus.get(row.order.orderNo) }}</ElTag>
                </small>
              </div>
            </div>
          </template>
        </ElTableColumn>
        <ElTableColumn label="客户" min-width="140">
          <template #default="{ row }">{{ row.order.customer || '—' }}<small class="demand-pending-product">{{ row.order.salesperson || '' }}</small></template>
        </ElTableColumn>
        <ElTableColumn label="产品 / 型号" min-width="170">
          <template #default="{ row }"><strong>{{ row.line.model }}</strong><small class="demand-pending-product">{{ row.line.name }} · {{ row.line.code }}</small></template>
        </ElTableColumn>
        <ElTableColumn label="需求数量" min-width="86" align="right"><template #default="{ row }">{{ quantity.format(row.line.quantity) }} {{ row.line.unit }}</template></ElTableColumn>
        <ElTableColumn label="销售单价" min-width="115" align="right">
          <template #default="{ row }">
            {{ salesUnitPrice(row.line.price, row.order) }}
            <small v-if="salesUnitPriceCny(row.line.price, row.order)" class="demand-pending-product">
              {{ salesUnitPriceCny(row.line.price, row.order) }}
            </small>
          </template>
        </ElTableColumn>
        <ElTableColumn label="已建采购量" min-width="72" align="right"><template #default="{ row }">{{ quantity.format(row.bought) }}</template></ElTableColumn>
        <ElTableColumn label="待采购" min-width="72" align="right"><template #default="{ row }"><strong>{{ quantity.format(row.remaining) }}</strong></template></ElTableColumn>
        <ElTableColumn label="要求交期" min-width="98"><template #default="{ row }">{{ date(row.line.deliveryDate || row.order.deliveryDate) }}</template></ElTableColumn>
      </ElTable>
      <PaginationBar v-model:page="page" :total="totalOrders" :page-size="pageSize" unit="张销售单" />
    </section>

    <ReviewActionDialog v-model="createOpen" mode="create" :source-orders="purchaseSources" @done="created" />
  </section>
</template>

<style scoped src="./demands.css"></style>
<style scoped>
.demand-group { display: flex; align-items: flex-start; gap: 8px; }
.demand-group small { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; margin-top: 2px; color: var(--demand-muted, #62737e); }
.demand-feedback { color: #116e67; font-weight: 600; }
.demand-pending-tools .demand-live-search { width: min(520px, 100%); }
.demand-status-filter { flex: 0 0 138px; }
</style>
