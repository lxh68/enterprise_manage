<script setup lang="ts">
import { ElConfigProvider } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import ShippingWorkbench from '../ShippingWorkbench.vue'
</script>
<template>
  <ElConfigProvider :locale="zhCn"><ShippingWorkbench /></ElConfigProvider>
</template>
