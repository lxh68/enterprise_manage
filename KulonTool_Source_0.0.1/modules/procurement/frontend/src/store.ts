import { defineStore } from 'pinia'
import { ref } from 'vue'
import { procurementApi, type ModuleInfo } from './api'

export const useModuleStore = defineStore('procurement', () => {
  const info = ref<ModuleInfo | null>(null)
  const loading = ref(false)
  const error = ref('')
  async function load() {
    loading.value = true; error.value = ''
    try { info.value = await procurementApi.info() }
    catch (reason) { error.value = reason instanceof Error ? reason.message : '加载失败' }
    finally { loading.value = false }
  }
  return { info, loading, error, load }
})
