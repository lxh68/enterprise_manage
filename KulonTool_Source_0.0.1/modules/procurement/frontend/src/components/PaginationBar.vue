<script setup lang="ts">
import { ElPagination } from 'element-plus'
import 'element-plus/es/components/pagination/style/css'

defineProps<{ total: number; matches?: number; pageSize?: number; unit?: string }>()
const page = defineModel<number>('page', { default: 1 })
</script>

<template>
  <footer v-if="pageSize" class="review-pagination">
    <span v-if="matches !== undefined">显示 {{ matches }} / {{ total }} {{ unit || '条' }}</span>
    <span v-else>共 {{ total }} {{ unit || '条' }}</span>
    <ElPagination v-if="(matches ?? total) > pageSize" v-model:current-page="page"
      :page-size="pageSize" :total="matches ?? total" :pager-count="5" size="small" layout="prev, pager, next" />
  </footer>
  <div v-else class="pagination">共 {{ total }} 条</div>
</template>

<style scoped>
.review-pagination {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 12px;
  border-top: 1px solid #dce5ea;
  color: #62737e;
  font-size: 12px;
}
</style>
