<script setup lang="ts">
import { computed, inject, ref } from 'vue'
import { ElButton, ElOption, ElSelect } from 'element-plus'
import { createCustomerLookup, customerLookupKey } from '../customerLookup'
import type { CustomerReference } from '../quotation'

const props = defineProps<{ name: string; customerId: string; disabled?: boolean }>()
const emit = defineEmits<{ selected: [customer: CustomerReference]; manual: [name: string] }>()
const lookup = inject(customerLookupKey, createCustomerLookup, true)
const page = ref(lookup.cached(''))
const options = computed(() => page.value?.items ?? [])
const loading = ref(false)
const loadingMore = ref(false)
const error = ref('')
const moreError = ref(false)
let activeQuery = ''
let generation = 0
const value = computed(() => props.customerId ? 'crm:' + props.customerId : props.name)
const visibleOptions = computed(() => {
  if (!props.customerId || options.value.some(item => item.id === props.customerId)) return options.value
  return [{ id: props.customerId, label: props.name, address: '', destination: '', recipient: '', phone: '' }, ...options.value]
})

async function search(query = '') {
  const request = ++generation
  const keyword = query.trim()
  activeQuery = keyword
  error.value = ''
  moreError.value = false
  loadingMore.value = false
  const results = lookup.cached(keyword)
  if (results) {
    page.value = results
    loading.value = false
    return
  }

  page.value = undefined
  loading.value = true
  try {
    const results = await lookup.load(keyword)
    if (request === generation) page.value = results
  } catch {
    if (request === generation) {
      error.value = '孚盟客户列表暂不可用，可输入客户名称后按 Enter 手动填写。'
    }
  } finally {
    if (request === generation) loading.value = false
  }
}

async function loadMore() {
  const current = page.value
  if (!current || current.next_offset === null || loading.value || loadingMore.value) return
  const request = generation
  loadingMore.value = true
  moreError.value = false
  try {
    const results = await lookup.requestPage(activeQuery, current)
    if (request === generation) page.value = results
  } catch {
    if (request === generation) moreError.value = true
  } finally {
    if (request === generation) loadingMore.value = false
  }
}

function onVisibilityChange(open: boolean) {
  if (open) void search()
}

function choose(next: string) {
  const customer = options.value.find(item => 'crm:' + item.id === next)
  if (customer) emit('selected', customer)
  else if (next !== value.value) emit('manual', next)
}
</script>

<template>
  <ElSelect :model-value="value" aria-label="客户名称" placeholder="搜索孚盟客户名称或编号"
    filterable remote allow-create default-first-option clearable value-on-clear="" :loading="loading" :disabled="disabled"
    :remote-method="search" @visible-change="onVisibilityChange"
    @end-reached="direction => { if (direction === 'bottom' && !moreError) void loadMore() }"
    @update:model-value="choose">
    <template #prefix><i class="logistics-icon icon-customer" aria-hidden="true"></i></template>
    <ElOption v-for="customer in visibleOptions" :key="customer.id" :value="'crm:' + customer.id" :label="customer.label">
      <span>{{ customer.label }}</span><small v-if="customer.destination" class="inquiry-customer-option">{{ customer.destination }}</small>
    </ElOption>
    <template v-if="page && page.next_offset !== null" #footer>
      <ElButton link type="primary" :loading="loadingMore" @mousedown.prevent @click.stop="loadMore">
        {{ moreError ? '加载失败，点击重试' : '加载更多客户' }}
      </ElButton>
    </template>
  </ElSelect>
  <small v-if="error" class="inquiry-empty-note" role="status">{{ error }}</small>
</template>
