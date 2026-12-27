<script setup lang="ts">
defineProps<{ title: string; icon: string; count?: string; actionsBelow?: boolean }>()
</script>

<template>
  <section class="inquiry-group">
    <header class="inquiry-group-header">
      <h3><i :class="['logistics-icon', 'icon-' + icon]" aria-hidden="true"></i>{{ title }}
        <span v-if="count" class="inquiry-group-count">{{ count }}</span>
      </h3>
      <div v-if="$slots.actions && !actionsBelow" class="inquiry-group-actions"><slot name="actions" /></div>
    </header>
    <div class="inquiry-group-body">
      <div v-if="$slots.actions && actionsBelow" class="inquiry-group-tools"><slot name="actions" /></div>
      <slot />
    </div>
  </section>
</template>
