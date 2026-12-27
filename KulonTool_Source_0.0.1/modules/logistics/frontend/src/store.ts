import { defineStore } from 'pinia'
import { ref } from 'vue'
import { getModuleInfo, type ModuleInfo } from './api'

export const useLogistics = defineStore('logistics', () => {
  const info = ref<ModuleInfo>()
  const loading = ref(false)
  const error = ref('')
  let revision = 0

  async function load(page: unknown) {
    const request = ++revision
    loading.value = true
    info.value = undefined
    error.value = ''
    try {
      const result = await getModuleInfo()
      if (result.page !== page) throw new Error('当前物流页面与授权页面不一致')
      if (request === revision) info.value = result
    } catch (cause) {
      if (request === revision) error.value = cause instanceof Error ? cause.message : '物流页面加载失败'
    } finally {
      if (request === revision) loading.value = false
    }
  }
  return { info, loading, error, load }
})
