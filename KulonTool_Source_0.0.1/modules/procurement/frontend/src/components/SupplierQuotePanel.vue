<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElFormItem, ElInput, ElInputNumber, ElOption, ElSelect } from 'element-plus'
import { procurementApi, type SupplierQuote } from '../api'

const props = defineProps<{
  products: { code: string; model: string; due: string }[]
  supplierId: string
  currency: string
}>()
const emit = defineEmits<{ apply: [code: string, quote: SupplierQuote] }>()
const expanded = ref(false)
const editing = ref(false)
const code = ref('')
const quotes = ref<SupplierQuote[]>([])
const loading = ref(false)
const saving = ref(false)
const issue = ref('')
const refresh = ref(0)
const available = ref<number>()
const unitPrice = ref<number>()
const currency = ref('CNY')
const arrival = ref('')
const selected = computed(() => quotes.value.find(row => row.supplier_id === props.supplierId))
const due = computed(() => props.products.find(row => row.code === code.value)?.due)
const timeFormat = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'short', timeStyle: 'short' })

watch(() => props.products, products => {
  if (!products.some(product => product.code === code.value)) code.value = products[0]?.code ?? ''
}, { immediate: true })

watch([expanded, code, refresh], async ([open, product], _, onCleanup) => {
  if (!open || !product) return
  let current = true
  onCleanup(() => { current = false; loading.value = false })
  editing.value = false
  loading.value = true
  issue.value = ''
  quotes.value = []
  try {
    const result = await procurementApi.quotes(product)
    if (current) quotes.value = result.items
  } catch (reason) {
    if (current) issue.value = reason instanceof Error ? reason.message : '无法读取供应商报价'
  } finally {
    if (current) loading.value = false
  }
})
watch(() => props.supplierId, () => { editing.value = false })

function edit() {
  available.value = selected.value?.available ?? undefined
  unitPrice.value = selected.value?.unit_price ?? undefined
  currency.value = selected.value?.currency ?? props.currency
  arrival.value = selected.value?.arrival_date ?? ''
  issue.value = ''
  editing.value = true
}

async function save() {
  if (saving.value) return
  saving.value = true
  issue.value = ''
  try {
    await procurementApi.saveQuote(code.value, {
      supplier_id: props.supplierId, available: available.value ?? null, unit_price: unitPrice.value ?? null,
      currency: currency.value, arrival_date: arrival.value,
    })
    refresh.value += 1
  } catch (reason) {
    issue.value = reason instanceof Error ? reason.message : '报价保存失败'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <details v-if="products.length" class="supplier-quotes" @toggle="expanded = ($event.target as HTMLDetailsElement).open">
    <summary>比较供应商报价与交期</summary>
    <div v-if="expanded" class="quotes-body">
      <div class="quotes-tools">
        <ElSelect v-model="code" :disabled="saving" aria-label="选择比较商品">
          <ElOption v-for="product in products" :key="product.code" :value="product.code" :label="product.model + ' · ' + product.code" />
        </ElSelect>
        <ElButton :disabled="!supplierId || loading || saving" @click="edit">维护当前供应商报价</ElButton>
      </div>
      <p v-if="issue" role="alert" class="error">{{ issue }}</p>
      <p v-if="loading">正在读取报价…</p>
      <p v-else-if="!quotes.length">该商品暂无已确认的供应商报价。</p>
      <table v-else class="quotes-table" aria-label="供应商报价对比">
        <thead><tr><th>供应商</th><th>可供数量</th><th>报价</th><th>承诺到货</th><th>确认时间</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="quote in quotes" :key="quote.supplier_id">
            <td>{{ quote.supplier }}</td><td>{{ quote.available ?? '—' }}</td>
            <td>{{ quote.unit_price == null ? '—' : quote.currency + ' ' + quote.unit_price.toFixed(2) }}</td>
            <td>{{ quote.arrival_date || '—' }} <span v-if="due && quote.arrival_date > due" class="late-quote">晚于需求交期</span></td>
            <td>{{ timeFormat.format(new Date(quote.updated_at)) }}</td>
            <td><ElButton link type="primary" @click="emit('apply', code, quote)">采用报价</ElButton></td>
          </tr>
        </tbody>
      </table>
      <div v-if="editing" class="quotes-edit">
        <ElFormItem label="可供数量"><ElInputNumber v-model="available" :disabled="saving" :min="0" :precision="0" /></ElFormItem>
        <ElFormItem label="报价"><ElInputNumber v-model="unitPrice" :disabled="saving" :min="0.01" :precision="2" /></ElFormItem>
        <ElFormItem label="币种"><ElSelect v-model="currency" :disabled="saving"><ElOption value="CNY" /><ElOption value="USD" /></ElSelect></ElFormItem>
        <ElFormItem label="承诺到货"><ElInput v-model="arrival" :disabled="saving" type="date" /></ElFormItem>
        <ElButton :disabled="saving" @click="editing = false">取消</ElButton>
        <ElButton type="primary" :loading="saving" @click="save">保存报价</ElButton>
      </div>
    </div>
  </details>
</template>

<style scoped>
.supplier-quotes { border: 1px solid #dce5ea; border-radius: 8px; padding: 8px 12px; margin: 10px 0; }
.supplier-quotes summary { cursor: pointer; color: #116e67; font-weight: 600; }
.quotes-body { margin-top: 8px; }
.quotes-tools, .quotes-edit { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.quotes-tools > .el-select { width: min(240px, 100%); }
.quotes-edit .el-form-item { margin-bottom: 0; flex: 1 1 130px; }
.quotes-edit { align-items: end; margin-top: 10px; }
.quotes-table { border-collapse: collapse; margin-top: 8px; width: 100%; font-size: 12px; }
.quotes-table th, .quotes-table td { border-bottom: 1px solid #dce5ea; text-align: left; padding: 4px 6px; }
.quotes-table th { background: #f1f5f7; }
.late-quote { color: #9b4b19; }
</style>
