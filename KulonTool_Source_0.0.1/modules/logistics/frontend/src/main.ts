import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { router } from './router'
import '../../../procurement/frontend/src/style.css'

async function start() {
  const page = new URLSearchParams(location.search).get('page') || ''
  if (!router.hasRoute(page)) throw new Error('物流页面未注册')
  await router.replace({ name: page })
  createApp(App).use(createPinia()).use(router).mount('#app')
}
start().catch(() => {
  const root = document.getElementById('app')
  if (root) root.textContent = '物流页面加载失败，请刷新工作台。'
})
