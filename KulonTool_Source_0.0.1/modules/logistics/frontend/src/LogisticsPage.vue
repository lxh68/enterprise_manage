<script setup lang="ts">
import { ElCard } from 'element-plus'
import 'element-plus/es/components/card/style/css'
import EmptyState from '../../../procurement/frontend/src/components/EmptyState.vue'

defineProps<{ title: string; description: string }>()
</script>

<template>
  <ElCard shadow="never" class="logistics-page">
    <template #header>
      <header class="page-header">
        <div><h1>{{ title }}</h1><p>{{ description }}</p></div>
      </header>
    </template>
    <div class="empty-content"><EmptyState /></div>
  </ElCard>
</template>

<style scoped>
.logistics-page { --el-card-border-color: #dce5ea; --el-card-border-radius: 10px; }
.page-header { padding: 0; }
.empty-content { display: grid; place-items: center; min-height: min(140px, 34vh); }
</style>
