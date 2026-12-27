<script setup lang="ts">
import type { Demand } from '../demandReview'
import { useSalesTrace } from '../traceStore'

defineProps<{ orderNo: string; order?: Demand }>()
const trace = useSalesTrace()
</script>

<template>
  <button type="button" class="sales-link" :title="'查看销售单 ' + orderNo + ' 的采购进度'"
    @click.stop="trace.open(orderNo, order)">{{ orderNo }}</button>
</template>

<style scoped>
.sales-link {
  padding: 0;
  border: 0;
  background: none;
  color: #116e67;
  font: inherit;
  font-weight: 650;
  text-align: left;
  cursor: pointer;
  text-decoration: underline dotted;
  text-underline-offset: 3px;
  overflow-wrap: anywhere;
}
.sales-link:hover, .sales-link:focus-visible { text-decoration: underline; color: #0d524d; }
</style>
