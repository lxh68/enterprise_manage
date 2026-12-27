<script setup lang="ts">
import { onMounted, onUnmounted, watch } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import { pages } from './router'
import { useModuleStore } from './store'
import { useReviewSession } from './reviewSession'
import SalesOrderTrace from './components/SalesOrderTrace.vue'

const store = useModuleStore()
const previewPages = pages.filter(page => !['summary', 'payments', 'receipts', 'orders'].includes(page.id))
const browserPreview = !window.tkwry && new URLSearchParams(location.search).get('preview') === '1'
const review = useReviewSession()
const route = useRoute()
let poll: number | undefined
let viewVisible = true
function refreshWorkflow() {
  if (viewVisible && route.path !== '/suppliers' && store.info) void review.refresh()
}
function viewShown() {
  viewVisible = true
  refreshWorkflow()
}
function viewHidden() {
  viewVisible = false
}
function visibilityChanged() {
  if (document.visibilityState === 'visible') refreshWorkflow()
}
watch([() => store.info, () => route.path], refreshWorkflow)
onMounted(() => {
  if (browserPreview) return
  window.addEventListener('procurement-view-shown', viewShown)
  window.addEventListener('procurement-view-hidden', viewHidden)
  window.addEventListener('focus', refreshWorkflow)
  document.addEventListener('visibilitychange', visibilityChanged)
  poll = window.setInterval(refreshWorkflow, 5000)
  void store.load()
})
onUnmounted(() => {
  window.clearInterval(poll)
  window.removeEventListener('procurement-view-shown', viewShown)
  window.removeEventListener('procurement-view-hidden', viewHidden)
  window.removeEventListener('focus', refreshWorkflow)
  document.removeEventListener('visibilitychange', visibilityChanged)
})
</script>

<template>
  <div class="shell">
    <main class="main">
      <div v-if="store.loading" class="notice">正在验证登录状态…</div>
      <div v-else-if="store.error" class="notice error" role="alert">{{ store.error }} <button @click="store.load">重试</button></div>
      <nav v-if="browserPreview" class="module-preview-nav" aria-label="采购菜单评审">
        <RouterLink v-for="page in previewPages" :key="page.id" :to="'/' + page.id">{{ page.title }}</RouterLink>
      </nav>
      <div v-if="review.issue" class="notice error" role="alert">{{ review.issue }}</div>
      <RouterView v-if="route.path !== '/suppliers' || store.info || browserPreview" />
      <SalesOrderTrace v-if="route.path !== '/suppliers' && (store.info || browserPreview)" />
    </main>
  </div>
</template>


<style scoped>
.module-preview-nav {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  padding: 8px 24px;
  background: #fff;
  border-bottom: 1px solid #dce5ea;
}
.module-preview-nav a { color: #405760; text-decoration: none; padding: 6px 2px; }
.module-preview-nav a.router-link-active { color: #116e67; border-bottom: 2px solid #116e67; font-weight: 700; }
</style>
