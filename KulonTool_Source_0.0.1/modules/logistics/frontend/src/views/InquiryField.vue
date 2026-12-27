<script setup lang="ts">
defineProps<{ label: string; readOnly?: boolean; value?: string; required?: boolean; icon?: string }>()
</script>

<template>
  <div v-if="readOnly" class="inquiry-field">
    <span class="inquiry-field-label"><i v-if="icon" :class="['logistics-icon', 'icon-' + icon]" aria-hidden="true"></i>{{ label }}</span>
    <span class="inquiry-field-value">{{ value || '—' }}</span>
  </div>
  <label v-else class="inquiry-field">
    <span class="inquiry-field-label"><i v-if="icon" :class="['logistics-icon', 'icon-' + icon]" aria-hidden="true"></i>{{ label }}<span
      v-if="required" class="inquiry-required" aria-hidden="true">*</span></span>
    <slot />
  </label>
</template>
