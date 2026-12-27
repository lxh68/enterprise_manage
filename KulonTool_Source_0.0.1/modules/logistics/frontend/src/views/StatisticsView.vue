<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { call } from '../api'
import { deliveryStatusLabel, methods } from '../shipmentTypes'

const statuses = ['待齐货', '待交接', '已提货', '运输中', '部分收货', '已完成', '运输异常']
const counts = ref<Record<string, Record<string, number>>>()
const pending = ref(0)
const busy = ref(false)
const error = ref('')
async function refresh() {
  busy.value = true
  error.value = ''
  try {
    const result = await call<{counts: Record<string, Record<string, number>>; pending:number}>('statistics.delivery')
    counts.value = result.counts
    pending.value = result.pending
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    busy.value = false
  }
}
onMounted(refresh)
</script>
<template>
  <section class="statistics">
    <header><h2>按发货方式统计交付情况</h2><button :disabled="busy" @click="refresh">刷新</button></header>
    <p>按已安排发货的销售订单计数，每单按当前交付状态统计一次。</p>
    <p v-if="error" role="alert">{{ error }}</p><p v-if="busy" role="status">正在读取…</p>
    <p v-if="pending">另有 {{ pending }} 单历史发货方式待确认，单独计数。</p>
    <table v-if="counts"><thead><tr><th>发货方式</th><th>订单数</th><th v-for="s in statuses" :key="s">{{ deliveryStatusLabel(s) }}</th></tr></thead>
      <tbody><tr v-for="(label, key) in methods" :key="key"><th>{{ label }}</th>
        <td>{{ Object.values(counts[key] ?? {}).reduce((a, b) => a + b, 0) }}</td>
        <td v-for="s in statuses" :key="s">{{ counts[key]?.[s] ?? 0 }}</td>
      </tr></tbody>
    </table>
  </section>
</template>
<style scoped>
.statistics {padding: 16px; color: #172435; overflow-x: auto}
header {display: flex; align-items: center; justify-content: space-between}
h2 {margin: 0} p {color: #536963} [role=alert] {color: #a12b22}
table {width: 100%; border-collapse: collapse; background: white}
th, td {padding: 10px; border-bottom: 1px solid #dae4de; text-align: right}
th:first-child {text-align: left} thead {background: #eaf4f0}
</style>
