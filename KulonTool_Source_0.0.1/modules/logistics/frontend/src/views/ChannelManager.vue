<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElAlert, ElButton, ElDialog, ElInput, ElTable, ElTableColumn, ElTag } from 'element-plus'
import PaginationBar from '../../../../procurement/frontend/src/components/PaginationBar.vue'
import { call } from '../api'
import { formatTime, type Channel, type ChannelFields, type Page } from '../quotation'

defineProps<{ buy: boolean }>()
const rows = ref<Channel[]>([])
const total = ref(0)
const page = ref(1)
const query = ref('')
const busy = ref(false)
const error = ref('')
const dialogError = ref('')
const visible = ref(false)
const current = ref<Channel>()
const form = ref<ChannelFields>(empty())
const pageSize = 30
let generation = 0
const labels = {
  provider: '物流服务商', name: '渠道名称', transport: '支持的运输方式', contact: '联系人',
  phone: '联系方式', coverage: '服务范围', notes: '备注',
} as const

function empty(): ChannelFields {
  return { provider: '', name: '', transport: '', contact: '', phone: '', coverage: '', notes: '' }
}

async function load(newPage = page.value) {
  const request = ++generation
  busy.value = true
  error.value = ''
  try {
    const result = await call<Page<Channel>>('channel.list', {
      query: query.value.trim(), offset: (newPage - 1) * pageSize, limit: pageSize,
    })
    if (request === generation) {
      rows.value = result.items
      total.value = result.total
      page.value = newPage
    }
  } catch (cause) {
    if (request === generation) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (request === generation) busy.value = false
  }
}

function open(channel?: Channel) {
  current.value = channel
  form.value = channel ? Object.fromEntries(Object.keys(labels)
    .map(key => [key, channel[key as keyof ChannelFields]])) as unknown as ChannelFields : empty()
  dialogError.value = ''
  visible.value = true
}

async function save(row?: Channel) {
  const existing = row || current.value
  const details = row ? Object.fromEntries(Object.keys(labels).map(key => [key, row[key as keyof ChannelFields]])) : form.value
  busy.value = true
  error.value = ''
  dialogError.value = ''
  try {
    await call<Channel>('channel.save', {
      channel: details, enabled: row ? !row.enabled : (existing?.enabled ?? true),
      ...(existing ? { id: existing.id, revision: existing.revision } : {}),
    })
    if (!row) visible.value = false
    await load()
  } catch (cause) {
    const message = cause instanceof Error ? cause.message : String(cause)
    if (row) error.value = message
    else dialogError.value = message
  } finally {
    busy.value = false
  }
}
onMounted(() => void load())
</script>

<template>
  <div class="section-toolbar">
    <ElInput v-model="query" aria-label="搜索渠道" placeholder="按物流服务商或渠道名称搜索" clearable @keyup.enter="load(1)" />
    <ElButton :loading="busy" @click="load(1)">搜索</ElButton>
    <ElButton v-if="buy" type="primary" :disabled="busy" @click="open()">新增物流渠道</ElButton>
  </div>
  <ElAlert v-if="error" :title="error" type="error" :closable="false" />
  <ElTable :data="rows" stripe empty-text="暂无物流渠道" row-key="id">
    <ElTableColumn prop="provider" label="物流服务商" min-width="125" />
    <ElTableColumn prop="name" label="渠道" min-width="110" />
    <ElTableColumn prop="transport" label="运输方式" min-width="110" />
    <ElTableColumn label="联系人及联系方式" min-width="155">
      <template #default="{ row }">{{ [row.contact, row.phone].filter(Boolean).join(' / ') || '—' }}</template>
    </ElTableColumn>
    <ElTableColumn prop="coverage" label="服务范围" min-width="120" show-overflow-tooltip />
    <ElTableColumn label="更新" min-width="125"><template #default="{ row }">{{ formatTime(row.updated_at) }}</template></ElTableColumn>
    <ElTableColumn label="状态" width="76">
      <template #default="{ row }"><ElTag :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? '启用' : '停用' }}</ElTag></template>
    </ElTableColumn>
    <ElTableColumn label="操作" :width="buy ? 116 : 68">
      <template #default="{ row }">
        <ElButton link type="primary" @click="open(row as Channel)">{{ buy ? '编辑' : '详情' }}</ElButton>
        <ElButton v-if="buy" link :disabled="busy" :type="row.enabled ? 'danger' : 'success'" @click="save(row as Channel)">
          {{ row.enabled ? '停用' : '启用' }}
        </ElButton>
      </template>
    </ElTableColumn>
  </ElTable>
  <PaginationBar :page="page" :total="total" :page-size="pageSize" @update:page="load" />

  <ElDialog v-model="visible" :title="!current ? '新增物流渠道' : buy ? '编辑物流渠道' : '物流渠道详情'"
    width="min(610px, 95vw)" :close-on-click-modal="false" append-to-body>
    <ElAlert v-if="dialogError" type="error" :title="dialogError" :closable="false" />
    <div class="field-grid">
      <label v-for="(label, key) in labels" :key="key" :class="{ wide: key === 'coverage' || key === 'notes' }">
        {{ label }}<ElInput v-model="form[key]" :readonly="!buy" :type="key === 'notes' ? 'textarea' : 'text'" />
      </label>
    </div>
    <template #footer>
      <ElButton @click="visible = false">{{ buy ? '取消' : '关闭' }}</ElButton>
      <ElButton v-if="buy" type="primary" :loading="busy" @click="save()">保存</ElButton>
    </template>
  </ElDialog>
</template>
