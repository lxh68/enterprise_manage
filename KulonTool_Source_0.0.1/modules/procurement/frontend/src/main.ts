import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { router } from './router'
import './style.css'

const page = new URLSearchParams(location.search).get('page') || 'demands'
router.replace(`/${page}`).then(() => createApp(App).use(createPinia()).use(router).mount('#app'))
