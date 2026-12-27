<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElTag } from 'element-plus'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/tag/style/css'
import WorkflowReviewView from './WorkflowReviewView.vue'
import { useReviewSession } from '../reviewSession'

const review = useReviewSession()
const views = [
  { id: 'supplier-lists', label: '订单清单' },
  { id: 'payments', label: '付款' },
] as const

const selected = ref<typeof views[number]['id']>('supplier-lists')
const visible = computed(() => views.filter(view => view.id === 'supplier-lists' || review.orderViews.includes(view.id)))
const active = computed(() => visible.value.find(view => view.id === selected.value) ?? views[0])
watch(visible, options => {
  if (!options.some(view => view.id === selected.value)) selected.value = 'supplier-lists'
})
</script>

<template>
  <section class="procurement-screen purchase-orders">
    <header>
      <div>
        <p>采购管理</p>
        <h1>采购订单</h1>
      </div>
      <ElTag v-if="!review.persistent" type="info" effect="plain">操作演练</ElTag>
    </header>
    <div class="purchase-tabs" role="group" aria-label="采购订单查看方式">
      <ElButton v-for="view in visible" :key="view.id"
        :type="active.id === view.id ? 'primary' : 'default'"
        :aria-pressed="active.id === view.id"
        @click="selected = view.id">{{ view.label }}</ElButton>
    </div>
    <WorkflowReviewView :key="active.id" :page="active.id" :title="active.label" embedded />
  </section>
</template>

<style scoped>
.purchase-orders {
  --el-color-primary: #116e67;
  --el-color-primary-light-3: #438b86;
  --el-color-primary-dark-2: #0d524d;
}
.purchase-orders header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.purchase-orders header p { margin: 0; font-weight: 700; font-size: 12px; color: #116e67; }
.purchase-orders h1 { margin: 2px 0 4px; font-size: 26px; color: #182b35; }
.purchase-tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.purchase-tabs :deep(.el-button + .el-button) { margin-left: 0; }
</style>
