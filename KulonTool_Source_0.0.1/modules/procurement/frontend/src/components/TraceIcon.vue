<script setup lang="ts">
export type TraceIconName =
  | 'customer'
  | 'money'
  | 'product'
  | 'cart'
  | 'order'
  | 'purchase'
  | 'payment'
  | 'warehouse'
  | 'delivery'
  | 'package'
  | 'document'
  | 'records'
  | 'shopping'
  | 'truck'
  | 'outbound'
  | 'pdf'
  | 'chevron'
  | 'check'
  | 'alert'
  | 'close'
  | 'supplier'
  | 'location'
  | 'search'
  | 'trash'
  | 'plus'
  | 'paperclip'
  | 'calendar'
  | 'upload'
  | 'coins'
  | 'clipboard'
  | 'workflow'
  | 'empty-record'

withDefaults(defineProps<{
  name: TraceIconName
  size?: number
}>(), {
  size: 18,
})
</script>

<template>
  <svg
    class="trace-icon"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.8"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <!-- 客户 (customer / user) -->
    <template v-if="name === 'customer'">
      <circle cx="9.5" cy="7.5" r="3.5" />
      <path d="M3.5 19.5c0-3.1 2.7-5.5 6-5.5s6 2.4 6 5.5" />
      <path d="M16 5.2a3.2 3.2 0 0 1 0 6.1" />
      <path d="M18 14.5c2 .5 3.5 2.1 3.5 4.5" />
    </template>

    <!-- 订单金额 (money) -->
    <template v-else-if="name === 'money'">
      <path d="M9.5 4h5l1.5 3.2c2.8 1.8 4.2 4.6 4.2 7.8a5 5 0 0 1-5 5H8.8a5 5 0 0 1-5-5c0-3.2 1.4-6 4.2-7.8L9.5 4Z" />
      <path d="M9.2 7.2h5.6" />
      <path d="M12 10.5v6.5" />
      <path d="M14.2 12c0-.9-1-1.5-2.2-1.5s-2.2.6-2.2 1.5 1 1.3 2.2 1.6 2.2.7 2.2 1.6-1 1.5-2.2 1.5-2.2-.6-2.2-1.5" />
    </template>

    <!-- 商品行数 / 关联记录 (product / layers) -->
    <template v-else-if="name === 'product' || name === 'records'">
      <polygon points="12 3 3 7.8 12 12.6 21 7.8 12 3" />
      <polyline points="3 12.4 12 17.2 21 12.4" />
      <polyline points="3 17 12 21.8 21 17" />
    </template>

    <!-- 待采购 / 采购单 (cart / shopping) -->
    <template v-else-if="name === 'cart' || name === 'shopping'">
      <circle cx="9" cy="19.5" r="1.5" />
      <circle cx="17.5" cy="19.5" r="1.5" />
      <path d="M3 4.5h2.4l2.2 10.2a1.6 1.6 0 0 0 1.6 1.3h8.4a1.6 1.6 0 0 0 1.5-1.1L21 7.5H6.2" />
    </template>

    <!-- 销售需求 (order) -->
    <template v-else-if="name === 'order'">
      <rect x="4.5" y="3.5" width="15" height="17" rx="2" />
      <path d="M8.5 8.5h7" />
      <path d="M8.5 12.5h7" />
      <path d="M8.5 16.5h4.5" />
    </template>

    <!-- 采购齐套 (purchase) -->
    <template v-else-if="name === 'purchase'">
      <path d="M6 7.5h12l-1 12a2 2 0 0 1-2 1.8H9a2 2 0 0 1-2-1.8L6 7.5Z" />
      <path d="M9 7.5V5.8a3 3 0 0 1 6 0v1.7" />
      <path d="m9.5 13.5 1.8 1.8 3.4-3.5" />
    </template>

    <!-- 付款 (payment) -->
    <template v-else-if="name === 'payment'">
      <rect x="3" y="5.5" width="18" height="13" rx="2" />
      <path d="M3 10h18" />
      <path d="M7 14.8h3.5" />
    </template>

    <!-- 入库齐套 (warehouse) -->
    <template v-else-if="name === 'warehouse'">
      <path d="M3 10.2 12 4l9 6.2V20H3v-9.8Z" />
      <path d="M8 20v-6h8v6" />
      <path d="M8 17h8" />
    </template>

    <!-- 交付完成 (delivery) -->
    <template v-else-if="name === 'delivery'">
      <circle cx="12" cy="12" r="8.8" />
      <path d="m8.4 12.2 2.5 2.5 4.9-5.1" />
    </template>

    <!-- 商品履约 (package / cube) -->
    <template v-else-if="name === 'package'">
      <path d="M12 2.8 3.8 7.3v9.4L12 21.2l8.2-4.5V7.3L12 2.8Z" />
      <path d="M3.8 7.3 12 11.8l8.2-4.5" />
      <path d="M12 11.8v9.4" />
      <path d="m7.9 5.1 8.2 4.5" />
    </template>

    <!-- 订单信息 (document) -->
    <template v-else-if="name === 'document'">
      <path d="M14 3.5H6.8A1.8 1.8 0 0 0 5 5.3v13.4a1.8 1.8 0 0 0 1.8 1.8h10.4a1.8 1.8 0 0 0 1.8-1.8V8.5L14 3.5Z" />
      <path d="M14 3.5v5h5" />
      <path d="M8.5 12h7" />
      <path d="M8.5 15.8h5" />
    </template>

    <!-- 到货批次 (truck) -->
    <template v-else-if="name === 'truck'">
      <rect x="2.5" y="6" width="11.5" height="9.5" rx="1.2" />
      <path d="M14 9h4.2l2.8 3.2v3.3H14V9Z" />
      <circle cx="7" cy="17.5" r="2" />
      <circle cx="17.5" cy="17.5" r="2" />
    </template>

    <!-- 出库记录 (outbound) -->
    <template v-else-if="name === 'outbound'">
      <path d="M12 3.2 4.2 7.5v9L12 20.8l7.8-4.3v-9L12 3.2Z" />
      <path d="M4.2 7.5 12 11.8l7.8-4.3" />
      <path d="M12 11.8v9" />
    </template>

    <!-- 查看 PI (pdf) -->
    <template v-else-if="name === 'pdf'">
      <path d="M14 3.2H6.8A1.8 1.8 0 0 0 5 5v14a1.8 1.8 0 0 0 1.8 1.8h10.4A1.8 1.8 0 0 0 19 19V8.2L14 3.2Z" />
      <path d="M14 3.2v5h5" />
      <path d="M8.5 13h7" />
      <path d="M8.5 16.5h4.5" />
    </template>

    <!-- 展开收起 (chevron) -->
    <template v-else-if="name === 'chevron'">
      <path d="m6 9 6 6 6-6" />
    </template>

    <!-- 已完成对勾 (check) -->
    <template v-else-if="name === 'check'">
      <path d="m5.5 12.5 4.2 4.2 8.8-9.2" stroke-width="2.3" />
    </template>

    <!-- 异常感叹号 (alert) -->
    <template v-else-if="name === 'alert'">
      <path d="M12 7.5v5.5" stroke-width="2.2" />
      <circle cx="12" cy="16.5" r="1" fill="currentColor" stroke="none" />
    </template>

    <!-- 关闭 (close) -->
    <template v-else-if="name === 'close'">
      <path d="M6 6l12 12M18 6 6 18" />
    </template>

    <!-- 基础信息 / 供应商门店 (supplier) -->
    <template v-else-if="name === 'supplier'">
      <path d="M4 9.5 5.4 4h13.2L20 9.5" />
      <path d="M4 9.5a2.7 2.7 0 0 0 5.3 0 2.7 2.7 0 0 0 5.4 0 2.7 2.7 0 0 0 5.3 0" />
      <path d="M5.5 12v8h13v-8" />
      <path d="M10 20v-4.8h4V20" />
    </template>

    <!-- 地址定位 (location) -->
    <template v-else-if="name === 'location'">
      <path d="M12 21s-6.5-5.8-6.5-11A6.5 6.5 0 0 1 18.5 10c0 5.2-6.5 11-6.5 11Z" />
      <circle cx="12" cy="10" r="2.3" />
    </template>

    <!-- 搜索 (search) -->
    <template v-else-if="name === 'search'">
      <circle cx="11" cy="11" r="6.5" />
      <path d="m16 16 4.2 4.2" />
    </template>

    <!-- 删除 / 垃圾桶 (trash) -->
    <template v-else-if="name === 'trash'">
      <path d="M4.5 6.5h15" />
      <path d="M9.5 6.5V4.8a1.3 1.3 0 0 1 1.3-1.3h2.4a1.3 1.3 0 0 1 1.3 1.3v1.7" />
      <path d="M6.5 6.5 7.3 19a1.6 1.6 0 0 0 1.6 1.5h6.2a1.6 1.6 0 0 0 1.6-1.5l.8-12.5" />
      <path d="M10 10.5v5.5M14 10.5v5.5" />
    </template>

    <!-- 添加 / 加号 (plus) -->
    <template v-else-if="name === 'plus'">
      <path d="M12 5.5v13M5.5 12h13" />
    </template>

    <!-- 其他信息 / 回形针附件 (paperclip) -->
    <template v-else-if="name === 'paperclip'">
      <path d="m20.4 11.2-8.2 8.2a5.5 5.5 0 0 1-7.8-7.8l8.5-8.5a3.7 3.7 0 0 1 5.2 5.2l-8.4 8.4a1.8 1.8 0 0 1-2.6-2.6l7.7-7.7" />
    </template>

    <!-- 日历 (calendar) -->
    <template v-else-if="name === 'calendar'">
      <rect x="3.5" y="5" width="17" height="15.5" rx="2" />
      <path d="M8 3.2v3.2M16 3.2v3.2M3.5 9.5h17" />
    </template>

    <!-- 上传附件 (upload) -->
    <template v-else-if="name === 'upload'">
      <path d="M7.5 18.5H6.2a4.2 4.2 0 0 1-.4-8.4A5.8 5.8 0 0 1 17 8.4a4.6 4.6 0 0 1 1 9.1h-1.5" />
      <path d="M12 12v8.5" />
      <path d="m8.8 15 3.2-3.2 3.2 3.2" />
    </template>

    <!-- 底部合计 / 硬币叠层 (coins) -->
    <template v-else-if="name === 'coins'">
      <ellipse cx="12" cy="6.5" rx="7.2" ry="3" />
      <path d="M4.8 6.5v5.2c0 1.7 3.2 3 7.2 3s7.2-1.3 7.2-3V6.5" />
      <path d="M4.8 11.8v5.2c0 1.7 3.2 3 7.2 3s7.2-1.3 7.2-3v-5.2" />
    </template>

    <!-- 当前状态 / 审批清单 (clipboard) -->
    <template v-else-if="name === 'clipboard'">
      <rect x="5" y="4.5" width="14" height="16" rx="2" />
      <path d="M9 4.5V3.5a1.5 1.5 0 0 1 1.5-1.5h3A1.5 1.5 0 0 1 15 3.5v1" />
      <path d="m9 13 2 2 4-4.2" />
    </template>

    <!-- 付款流程 (workflow) -->
    <template v-else-if="name === 'workflow'">
      <circle cx="12" cy="5.5" r="2.2" />
      <circle cx="5.5" cy="18" r="2.2" />
      <circle cx="18.5" cy="18" r="2.2" />
      <path d="M10.8 7.5 6.8 15.8" />
      <path d="M13.2 7.5 17.2 15.8" />
      <path d="M7.7 18h8.6" />
    </template>

    <!-- 空状态记录 (empty-record) -->
    <template v-else-if="name === 'empty-record'">
      <rect x="4" y="4.5" width="16" height="15" rx="2" />
      <path d="M8 9.5h8" />
      <path d="M8 13h5" />
      <path d="M8 16.2h3.5" />
    </template>
  </svg>
</template>

<style scoped>
.trace-icon {
  display: inline-block;
  vertical-align: middle;
  flex-shrink: 0;
}
</style>
