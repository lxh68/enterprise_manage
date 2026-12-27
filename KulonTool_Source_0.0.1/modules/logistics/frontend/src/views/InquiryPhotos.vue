<script setup lang="ts">
import { ElButton } from 'element-plus'
import type { Attachment } from '../quotation'

defineProps<{ saved: Attachment[]; readOnly?: boolean; busy?: boolean }>()
const emit = defineEmits<{ preview: [file: Attachment]; remove: [file: Attachment] }>()
</script>

<template>
  <div class="inquiry-legacy-photos">
    <span>历史图片附件</span>
    <div v-for="file in saved" :key="file.id">
      <ElButton link type="primary" :disabled="busy" @click="emit('preview', file)">{{ file.filename }}</ElButton>
      <ElButton v-if="!readOnly" link type="danger" :disabled="busy"
        :aria-label="'移除 ' + file.filename" @click="emit('remove', file)">移除</ElButton>
    </div>
  </div>
</template>