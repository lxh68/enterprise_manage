<script setup lang="ts">
import { ref } from 'vue'
import { ElAlert, ElButton, ElInput } from 'element-plus'
import InquiryDialog from './InquiryDialog.vue'
import { call } from '../api'
import type { ProductReference } from '../quotation'

const emit = defineEmits<{ product: [result: ProductReference] }>()
const visible = ref(false)
const query = ref('')
const error = ref('')
const loading = ref(false)
const results = ref<ProductReference[]>([])
const searched = ref(false)
let generation = 0

function open() {
  ++generation
  query.value = ''
  results.value = []
  error.value = ''
  loading.value = false
  searched.value = false
  visible.value = true
}
async function search() {
  if (!query.value.trim() || loading.value) return
  const request = ++generation
  loading.value = true
  error.value = ''
  results.value = []
  searched.value = false
  try {
    const options = await call<ProductReference[]>('product.lookup', { query: query.value.trim() })
    if (request === generation) {
      searched.value = true
      results.value = options
    }
  } catch (cause) {
    if (request === generation) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (request === generation) loading.value = false
  }
}
function choose(result: ProductReference) {
  emit('product', result)
  visible.value = false
}
defineExpose({ open })
</script>

<template>
  <InquiryDialog v-model="visible" title="查找线上产品型号"
    :max-width="600" icon="search" close-on-backdrop>
    <form class="reference-search" @submit.prevent="search">
      <ElInput v-model="query" aria-label="搜索关键字" placeholder="产品型号" maxlength="120" />
      <ElButton type="primary" native-type="submit" :disabled="!query.trim()" :loading="loading">搜索</ElButton>
    </form>
    <ElAlert v-if="error" type="warning" :title="error" :closable="false" />
    <ul v-if="results.length" class="record-list reference-results">
      <li v-for="result in results" :key="result.model">
        <ElButton link type="primary" @click="choose(result)">{{ result.label }}</ElButton>
        <span>{{ result.brand }} · {{ result.has_pdf ? '有产品 PDF' : '暂无产品 PDF' }}</span>
      </li>
    </ul>
    <p v-else-if="searched" class="muted">未找到匹配资料，可在询价中手动填写。</p>
  </InquiryDialog>
</template>
