import { defineStore } from 'pinia'
import { ref, shallowRef } from 'vue'
import type { Demand } from './demandReview'

/** 全局「销售单全流程」抽屉：任何页面点击销售单号都调用 open。 */
export const useSalesTrace = defineStore('procurement-sales-trace', () => {
  const visible = ref(false)
  const orderNo = ref('')
  const hint = shallowRef<Demand | null>(null)
  const opened = ref(0)
  function open(number: string, order?: Demand) {
    if (!number) return
    orderNo.value = number
    hint.value = order?.orderNo === number ? order : null
    opened.value += 1
    visible.value = true
  }
  return { visible, orderNo, hint, opened, open }
})
