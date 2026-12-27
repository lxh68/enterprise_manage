<script setup lang="ts">
import { ElDialog, ElDrawer, ElTag } from 'element-plus'
import { statuses, statusTypes, type Status } from '../quotation'
import 'element-plus/es/components/drawer/style/css'
import './inquiry-dialog.css'

defineProps<{
  title: string; number?: string; status?: Status; busy?: boolean; maxWidth?: number; description?: string
  destroyOnClose?: boolean; closeOnBackdrop?: boolean; beforeClose?: (done: () => void) => void
  drawer?: boolean; icon?: string
}>()

const open = defineModel<boolean>({ default: false })
</script>

<template>
  <component :is="drawer ? ElDrawer : ElDialog" :size="drawer ? 'min(1040px, 94vw)' : undefined" v-model="open" :title="title" align-center append-to-body
    :width="'min(' + (maxWidth ?? 1060) + 'px, 94vw)'"
    class="inquiry-dialog procurement-workbench-theme"
    :close-on-click-modal="!!closeOnBackdrop && !busy" :show-close="!busy"
    :close-on-press-escape="!busy" :before-close="beforeClose" :destroy-on-close="destroyOnClose">
    <template #header="{ titleId, titleClass }">
      <div class="inquiry-dialog-heading">
        <span v-if="icon" class="inquiry-heading-icon"><i :class="['logistics-icon', 'icon-' + icon]" aria-hidden="true"></i></span>
        <div class="inquiry-dialog-label">
          <h2 :id="titleId" :class="titleClass">{{ title }}</h2>
          <p v-if="description" class="inquiry-dialog-description">{{ description }}</p>
          <div v-if="number || status || $slots.subtitle" class="inquiry-dialog-meta">
            <span v-if="number" class="inquiry-number">{{ number }}</span>
            <ElTag v-if="status" :type="statusTypes[status]" size="small"
              :class="['quotation-status', 'quotation-tone--' + status]">{{ statuses[status] }}</ElTag>
            <slot name="subtitle" />
          </div>
        </div>
        <slot name="header-action" />
      </div>
    </template>
    <div class="inquiry-dialog-content"><slot /></div>
    <template v-if="$slots.footer" #footer><div class="inquiry-dialog-actions"><slot name="footer" /></div></template>
  </component>
</template>
