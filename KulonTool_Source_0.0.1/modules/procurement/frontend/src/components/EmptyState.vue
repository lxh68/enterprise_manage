<script setup lang="ts">
withDefaults(defineProps<{ title?: string; description?: string }>(), {
  title: '暂无数据',
  description: '此功能正在开发中',
})
</script>

<template>
  <div class="empty">
    <slot name="icon" />
    <div class="empty-title">{{ title }}</div>
    <p v-if="description">{{ description }}</p>
    <slot name="action" />
  </div>
</template>
