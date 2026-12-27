<script setup lang="ts">
defineProps<{ files: { name: string; size: number }[] }>()
const typeOf = (name: string) => name.slice(name.lastIndexOf('.') + 1).toUpperCase()
const sizeOf = (size: number) => size >= 1048576 ? (size / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(size / 1024)) + ' KB'
</script>

<template>
  <ul class="attachment-list">
    <li v-for="(file, index) in files" :key="index">
      <span class="type" aria-hidden="true">{{ typeOf(file.name) }}</span>
      <div class="file-info">
        <strong :title="file.name">{{ file.name }}</strong>
        <small>{{ sizeOf(file.size) }}</small>
      </div>
      <div class="actions"><slot :file="file" :index="index" /></div>
    </li>
  </ul>
</template>

<style scoped>
.attachment-list { display: grid; gap: 6px; list-style: none; padding: 0; margin: 8px 0 0; }
.attachment-list li { display: grid; align-items: center; grid-template-columns: auto minmax(0, 1fr) auto; gap: 10px; padding: 8px 10px; border: 1px solid #dce5ea; border-radius: 6px; background: #fff; }
.type { min-width: 40px; padding: 6px 3px; text-align: center; border-radius: 5px; color: #116e67; background: #e9f6f2; font-size: 11px; font-weight: 700; }
.file-info { display: grid; gap: 2px; min-width: 0; }
.file-info strong { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; color: #253d49; font-size: 13px; }
.file-info small { color: #60737e; }
.actions { display: flex; align-items: center; gap: 12px; }
.actions :deep(.el-button + .el-button) { margin-left: 0; }
</style>
