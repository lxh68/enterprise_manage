<script setup lang="ts">
import { ref, watch } from 'vue'
import { procurementApi, type PageId } from '../api'
import EmptyState from '../components/EmptyState.vue'
import ListShell from '../components/ListShell.vue'
import FilterBar from '../components/FilterBar.vue'
import PaginationBar from '../components/PaginationBar.vue'
import StatusTag from '../components/StatusTag.vue'

const props = defineProps<{ page: PageId; title: string }>()
const loading = ref(false), error = ref(''), total = ref(0)
async function load() {
  loading.value = true; error.value = ''
  try { total.value = (await procurementApi.list(props.page)).total }
  catch (reason) { error.value = reason instanceof Error ? reason.message : '加载失败' }
  finally { loading.value = false }
}
watch(() => props.page, load, { immediate: true })
</script>

<template>
  <div class="page-header"><div><h1>{{ title }}</h1><p>采购与订单管理</p></div><StatusTag label="开发中" /></div>
  <FilterBar />
  <ListShell>
    <div v-if="loading" class="notice">正在加载…</div>
    <div v-else-if="error" class="notice error" role="alert">{{ error }} <button @click="load">重试</button></div>
    <EmptyState v-else />
  </ListShell>
  <PaginationBar :total="total" />
</template>
