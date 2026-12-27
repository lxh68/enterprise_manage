<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import { RouterView, useRoute } from 'vue-router'
import { ElAlert, ElButton, ElContainer, ElHeader, ElMain, ElSkeleton } from 'element-plus'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/container/style/css'
import 'element-plus/es/components/header/style/css'
import 'element-plus/es/components/main/style/css'
import 'element-plus/es/components/skeleton/style/css'
import { useLogistics } from './store'
const store = useLogistics()
const route = useRoute()
function reload() { void store.load(route.name) }
onMounted(() => {
  window.addEventListener('logistics-view-shown', reload)
  reload()
})
onUnmounted(() => window.removeEventListener('logistics-view-shown', reload))
</script>

<template>
  <ElContainer direction="vertical" class="logistics" :class="{ 'quotation-layout': route.name === 'quotation', 'dispatch-layout': route.name === 'shipment' }">
    <ElHeader v-if="route.name !== 'shipment' || !store.info" class="module-bar">
      <strong>物流管理</strong>
      <span v-if="store.info">当前账号：{{ store.info.actor }}</span>
    </ElHeader>
    <ElMain class="workspace">
      <div v-if="store.loading" role="status" class="loading">
        <p>正在验证物流页面访问权限…</p>
        <ElSkeleton :rows="2" animated />
      </div>
      <div v-else-if="store.error" class="failure">
        <ElAlert type="error" :title="store.error" :closable="false" />
        <ElButton type="primary" plain @click="reload">重试</ElButton>
      </div>
      <RouterView v-else-if="store.info" />
    </ElMain>
  </ElContainer>
</template>

<style scoped>
.logistics { min-width: 0; }
.module-bar { gap: 12px; height: auto; min-height: 52px; flex-wrap: wrap; overflow-wrap: anywhere; }
.workspace { min-width: 0; padding: 16px; }
.quotation-layout { height: 100dvh; }
.quotation-layout .workspace { display: flex; flex-direction: column; min-height: 0; overflow: hidden; }
@media (max-height: 600px), (max-width: 550px) {
  .quotation-layout .workspace { overflow-y: auto; }
}
.dispatch-layout { height: 100dvh; }
.dispatch-layout .workspace { padding: 0; min-height: 0; }
.loading { color: #62756a; }
.failure { display: grid; gap: 12px; justify-items: start; }
</style>
