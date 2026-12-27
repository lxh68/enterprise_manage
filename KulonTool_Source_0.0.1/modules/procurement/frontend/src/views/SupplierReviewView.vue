<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElAlert, ElButton, ElDialog, ElForm, ElFormItem, ElInput, ElTable, ElTableColumn } from 'element-plus'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/form/style/css'
import 'element-plus/es/components/form-item/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/table-column/style/css'
import { procurementApi, type SupplierFields, type SupplierRecord } from '../api'
import PaginationBar from '../components/PaginationBar.vue'
import SupplierImportDialog from '../components/SupplierImportDialog.vue'

const query = ref('')
const listPage = ref(1)
const pageSize = 8
const rows = ref<SupplierRecord[]>([])
const total = ref(0)
const loading = ref(false)
const listError = ref('')
const refresh = ref(0)
const show = ref(false)
const importOpen = ref(false)
const saving = ref(false)
const issue = ref('')
const feedback = ref('')
const empty = (): SupplierFields => ({ name: '', tax_id: '', address: '', contact: '', phone: '' })
const draft = ref(empty())
const supplierId = ref('')
const version = ref<number>()

const emptyText = computed(() => {
  if (loading.value) return '正在加载供应商…'
  if (listError.value) return '供应商列表加载失败'
  return query.value.trim() ? '没有匹配的供应商' : '暂无供应商，请先新增供应商资料。'
})

function search(value: string) {
  query.value = value
  listPage.value = 1
}

watch([query, listPage, refresh], ([keyword, page], previous, onCleanup) => {
  loading.value = true
  listError.value = ''
  let current = true
  const timer = window.setTimeout(async () => {
    try {
      const result = await procurementApi.suppliers.list(keyword.trim(), (page - 1) * pageSize, pageSize)
      if (!current) return
      total.value = result.total
      const lastPage = Math.max(1, Math.ceil(total.value / pageSize))
      if (page > lastPage) {
        listPage.value = lastPage
        return
      }
      rows.value = result.items
    } catch (reason) {
      if (!current) return
      listError.value = reason instanceof Error ? reason.message : '无法读取供应商列表'
    } finally {
      if (current) loading.value = false
    }
  }, previous[0] !== undefined && previous[0] !== keyword ? 250 : 0)
  onCleanup(() => {
    current = false
    window.clearTimeout(timer)
  })
}, { immediate: true })

function edit(id?: string) {
  const row = rows.value.find(item => item.id === id)
  if (id && !row) return
  supplierId.value = row?.id ?? crypto.randomUUID()
  version.value = row?.version
  if (row) {
    const { name, tax_id, address, contact, phone } = row
    draft.value = { name, tax_id, address, contact, phone }
  } else {
    draft.value = empty()
  }
  issue.value = ''
  feedback.value = ''
  show.value = true
}

async function save() {
  if (saving.value) return
  issue.value = ''
  if (!draft.value.name.trim()) {
    issue.value = '请填写供应商名称'
    return
  }
  saving.value = true
  try {
    const editing = version.value !== undefined
    const supplier = { ...draft.value }
    const saved = version.value === undefined
      ? await procurementApi.suppliers.create(supplierId.value, supplier)
      : await procurementApi.suppliers.update(supplierId.value, version.value, supplier)
    feedback.value = (editing ? '已保存供应商：' : '已新增供应商：') + saved.name
    show.value = false
    refresh.value += 1
  } catch (reason) {
    issue.value = reason instanceof Error ? reason.message : '保存失败'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <section class="procurement-screen supplier-review">
    <header>
      <h1>供应商管理</h1>
      <div>
        <ElButton :disabled="loading || !!listError" @click="importOpen = true">一键导入</ElButton>
        <ElButton type="primary" :disabled="loading || !!listError" @click="edit()">新增供应商</ElButton>
      </div>
    </header>
    <p v-if="feedback" class="supplier-feedback" role="status">{{ feedback }}</p>
    <section class="procurement-list-card" aria-label="供应商列表" :aria-busy="loading">
      <div class="supplier-search">
        <ElInput :model-value="query" clearable maxlength="120" aria-label="搜索供应商"
          placeholder="搜索名称、税号、地址、联系人或电话" @update:model-value="search" />
        <ElButton @click="refresh += 1">刷新</ElButton>
      </div>
      <ElAlert v-if="listError" :title="listError" type="error" :closable="false" />
      <ElTable :data="rows" row-key="id" stripe size="small" :empty-text="emptyText">
        <ElTableColumn prop="name" label="名称" min-width="130" />
        <ElTableColumn prop="tax_id" label="税号" min-width="130">
          <template #default="{ row }">{{ row.tax_id || '—' }}</template>
        </ElTableColumn>
        <ElTableColumn prop="address" label="地址" min-width="150">
          <template #default="{ row }">{{ row.address || '—' }}</template>
        </ElTableColumn>
        <ElTableColumn prop="contact" label="联系人" min-width="72">
          <template #default="{ row }">{{ row.contact || '—' }}</template>
        </ElTableColumn>
        <ElTableColumn prop="phone" label="电话" min-width="104">
          <template #default="{ row }">{{ row.phone || '—' }}</template>
        </ElTableColumn>
        <ElTableColumn label="操作" width="72" fixed="right">
          <template #default="{ row }"><ElButton link type="primary" :disabled="loading || !!listError" @click="edit(row.id)">编辑</ElButton></template>
        </ElTableColumn>
      </ElTable>
      <PaginationBar v-model:page="listPage" :total="total" :page-size="pageSize" unit="家" />
    </section>

    <SupplierImportDialog v-if="importOpen" v-model="importOpen" @refresh="refresh++" @done="feedback = $event" />
    <ElDialog v-model="show" :title="version === undefined ? '新增供应商' : '编辑供应商'" width="min(720px, calc(100% - 32px))"
      top="5vh" :show-close="!saving" :close-on-click-modal="false" :close-on-press-escape="!saving">
      <ElForm label-position="top" :disabled="saving" @submit.prevent="save">
        <ElAlert v-if="issue" type="error" :title="issue" :closable="false" />
        <div class="supplier-form-row">
          <ElFormItem label="名称" required><ElInput v-model="draft.name" maxlength="120" /></ElFormItem>
          <ElFormItem label="税号"><ElInput v-model="draft.tax_id" maxlength="64" /></ElFormItem>
          <ElFormItem label="地址" class="supplier-address"><ElInput v-model="draft.address" maxlength="255" /></ElFormItem>
          <ElFormItem label="联系人"><ElInput v-model="draft.contact" maxlength="60" /></ElFormItem>
          <ElFormItem label="电话"><ElInput v-model="draft.phone" maxlength="64" /></ElFormItem>
        </div>
      </ElForm>
      <template #footer>
        <ElButton :disabled="saving" @click="show = false">取消</ElButton>
        <ElButton type="primary" :loading="saving" @click="save">保存</ElButton>
      </template>
    </ElDialog>
  </section>
</template>

<style scoped>
.supplier-review { color: #182b35; --el-color-primary: #116e67; }
.supplier-review header { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
.supplier-review h1 { margin: 2px 0 4px; font-size: 26px; line-height: 1.15; }
.supplier-feedback { margin: 0 0 8px; color: #116e67; }
.supplier-search { display: flex; gap: 8px; width: min(460px, 100%); padding: 10px 12px; }
.supplier-form-row { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 16px; }
.supplier-address { grid-column: 1 / -1; }
</style>
