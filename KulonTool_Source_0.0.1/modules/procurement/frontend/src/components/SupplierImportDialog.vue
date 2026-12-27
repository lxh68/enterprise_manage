<script setup lang="ts">
import { ref } from 'vue'
import { ElAlert, ElButton, ElDialog } from 'element-plus'
import { procurementApi, type SupplierFields } from '../api'

interface ImportRow { row: number; id: string; supplier: SupplierFields }
interface ImportFile { name: string; rows: ImportRow[] }
const visible = defineModel<boolean>({ required: true })
const emit = defineEmits<{ refresh: []; done: [message: string] }>()
const file = ref<ImportFile>()
const busy = ref(false)
const issue = ref('')
const status = ref('')

async function selectFile(action: 'open' | 'template') {
  if (busy.value) return
  busy.value = true
  issue.value = status.value = ''
  try {
    if (!window.tkwry) throw new Error('请在 KULON Tool 桌面工作台打开供应商管理')
    if (action === 'open') file.value = undefined
    const reply = await window.tkwry.invoke('procurement_supplier_file', { payload: action }) as
      { ok: boolean; result: ImportFile | boolean | null; message?: string }
    if (!reply?.ok) throw new Error(reply?.message || '文件操作失败')
    if (action === 'open' && reply.result && typeof reply.result === 'object') file.value = reply.result
    if (action === 'template' && reply.result) status.value = '模板已保存'
  } catch (reason) {
    issue.value = reason instanceof Error ? reason.message : '文件操作失败'
  } finally {
    busy.value = false
  }
}

async function submit() {
  if (busy.value || !file.value) return
  busy.value = true
  issue.value = ''
  status.value = '正在核对已有供应商…'
  let created = 0
  let skipped = 0
  let current: ImportRow | undefined
  try {
    const names = new Set<string>()
    let offset = 0
    while (true) {
      const page = await procurementApi.suppliers.list('', offset, 100)
      for (const item of page.items) names.add(item.name.trim().toLowerCase())
      offset += page.items.length
      if (offset >= page.total) break
      if (!page.items.length) throw new Error('供应商列表发生变化，请重试')
    }
    for (const row of file.value.rows) {
      current = row
      const key = row.supplier.name.toLowerCase()
      if (names.has(key)) {
        skipped++
      } else {
        await procurementApi.suppliers.create(row.id, row.supplier)
        names.add(key)
        created++
      }
      status.value = `已处理 ${created + skipped} / ${file.value.rows.length} 条`
    }
    emit('done', `导入完成，新增 ${created} 家，跳过同名记录 ${skipped} 条。`)
    visible.value = false
  } catch (reason) {
    const message = reason instanceof Error ? reason.message : '导入失败'
    status.value = `本次已确认新增 ${created} 家，跳过 ${skipped} 条。`
    issue.value = current ? `第 ${current.row} 行（${current.supplier.name}）：${message}。可重试导入。` : message
  } finally {
    if (current) emit('refresh')
    busy.value = false
  }
}
</script>

<template>
  <ElDialog v-model="visible" title="一键导入供应商" width="min(560px, calc(100% - 32px))"
    :show-close="!busy" :close-on-click-modal="false" :close-on-press-escape="!busy">
    <p>支持 Excel（.xlsx，读取第一张工作表）和 CSV，每次最多 1000 条、5 MB。</p>
    <p>第一行填写表头：供应商名称（必填）、税号、地址、联系人、电话。已有或表内同名记录会跳过。</p>
    <ElButton :disabled="busy" @click="selectFile('open')">{{ file ? '重新选择文件' : '选择文件' }}</ElButton>
    <ElButton link type="primary" :disabled="busy" @click="selectFile('template')">保存 Excel 模板</ElButton>
    <p v-if="file">{{ file.name }} · 已校验 {{ file.rows.length }} 条</p>
    <p v-if="status" role="status">{{ status }}</p>
    <ElAlert v-if="issue" :title="issue" type="error" :closable="false" />
    <template #footer>
      <ElButton :disabled="busy" @click="visible = false">关闭</ElButton>
      <ElButton type="primary" :disabled="!file || busy" @click="submit">确认导入</ElButton>
    </template>
  </ElDialog>
</template>
