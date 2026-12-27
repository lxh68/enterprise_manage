<script setup lang="ts">
import { ref, shallowRef, watch } from 'vue'
import { ElButton, ElDialog, ElSelect, ElOption } from 'element-plus'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/option/style/css'
import type { AttachmentPreview } from '../api'

const props = defineProps<{ name: string; load?: (index: number) => Promise<AttachmentPreview> }>()
const visible = defineModel<boolean>({ required: true })
const result = shallowRef<AttachmentPreview>()
const loading = ref(false)
const error = ref('')
let generation = 0
watch([visible, () => props.load], ([open]) => {
  generation += 1
  result.value = undefined
  loading.value = false
  error.value = ''
  if (open) void fetchPreview(1)
}, { flush: 'sync' })

async function fetchPreview(index: number) {
  const loader = props.load
  if (!loader) return
  const task = ++generation
  loading.value = true
  error.value = ''
  try {
    const data = await loader(index)
    if (task === generation) result.value = data
  } catch (reason) {
    if (task === generation) error.value = reason instanceof Error ? reason.message : '无法预览附件'
  } finally {
    if (task === generation) loading.value = false
  }
}
function columnName(index: number) {
  return String.fromCharCode(65 + index)
}
</script>

<template>
  <ElDialog v-model="visible" title="附件预览" width="min(1160px, calc(100% - 36px))" top="5vh" append-to-body destroy-on-close>
    <div class="preview-tools">
      <strong :title="name">{{ name }}</strong>
      <ElSelect v-if="result?.kind === 'sheet'" :model-value="result.page" :disabled="loading"
        aria-label="工作表" @change="fetchPreview">
        <ElOption v-for="(sheet, index) in result.sheets" :key="index" :label="sheet" :value="index + 1" />
      </ElSelect>
      <template v-if="result?.kind === 'pdf'">
        <ElButton :disabled="loading || result.page === 1" @click="fetchPreview(result.page - 1)">上一页</ElButton>
        <span>{{ result.page }} / {{ result.pages }}</span>
        <ElButton :disabled="loading || result.page >= result.pages" @click="fetchPreview(result.page + 1)">下一页</ElButton>
      </template>
    </div>
    <p v-if="loading" class="preview-message" role="status">正在加载预览…</p>
    <p v-if="error" class="preview-message problem" role="alert">{{ error }}</p>
    <template v-if="result">
      <p v-if="result.kind === 'word'" class="preview-note">预览显示正文和表格，请以原文件排版为准。{{ result.limited ? '部分内容已截断。' : '' }}</p>
      <p v-if="result.kind === 'sheet'" class="preview-note">预览范围：每个工作表最多显示前 100 行、24 列；完整排版请查看原文件。</p>
      <div v-if="result.kind !== 'unsupported'" class="preview-content">
        <img v-if="result.kind === 'pdf' || result.kind === 'image'" :src="'data:image/jpeg;base64,' + result.image" :alt="name">
        <template v-else-if="result.kind === 'sheet'">
          <p v-if="!result.rows.length" class="preview-message">当前工作表没有可显示的内容。</p>
          <table v-else class="preview-sheet" aria-label="工作表内容">
            <thead><tr><th scope="col">行号</th><th v-for="(_, i) in result.rows[0]" :key="i" scope="col">{{ columnName(i) }}</th></tr></thead>
            <tbody><tr v-for="(row, i) in result.rows" :key="i"><th scope="row">{{ i + 1 }}</th><td v-for="(cell, j) in row" :key="j">{{ cell }}</td></tr></tbody>
          </table>
        </template>
        <div v-else-if="result.kind === 'word'" class="preview-word">
          <template v-for="(block, i) in result.blocks" :key="i">
            <p v-if="'text' in block">{{ block.text }}</p>
            <table v-else><tbody><tr v-for="(row, j) in block.rows" :key="j"><td v-for="(cell, k) in row" :key="k">{{ cell }}</td></tr></tbody></table>
          </template>
        </div>
      </div>
      <p v-else class="preview-message">旧版 .doc 和 .xls 暂不支持在线预览，请打开原文件查看。</p>
    </template>
  </ElDialog>
</template>

<style scoped>
.preview-tools { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 12px; }
.preview-tools strong { flex: 1 1 220px; min-width: 0; overflow-wrap: anywhere; color: #253d49; }
.preview-tools .el-select { width: 210px; }
.preview-tools :deep(.el-button + .el-button) { margin-left: 0; }
.preview-content { max-height: 72vh; min-height: 140px; overflow: auto; background: #f3f6f7; border: 1px solid #dce5ea; border-radius: 6px; }
.preview-content img { display: block; max-width: 100%; margin: 0 auto; }
.preview-message { padding: 8px; color: #60737e; }
.preview-note { margin: 0 0 8px; color: #60737e; }
.problem { color: #a63631; }
.preview-sheet { min-width: 100%; width: max-content; border-collapse: separate; border-spacing: 0; background: #fff; }
.preview-sheet th, .preview-sheet td, .preview-word td { padding: 6px 9px; border-right: 1px solid #dce5ea; border-bottom: 1px solid #dce5ea; }
.preview-sheet td { min-width: 68px; max-width: 360px; white-space: pre-wrap; overflow-wrap: anywhere; }
.preview-sheet th { background: #eef3f5; text-align: center; font-weight: 500; }
.preview-sheet thead th { position: sticky; top: 0; }
.preview-word { max-width: 820px; margin: 0 auto; padding: 16px 24px; background: white; white-space: pre-wrap; overflow-wrap: anywhere; }
.preview-word table { border-collapse: collapse; }
</style>
