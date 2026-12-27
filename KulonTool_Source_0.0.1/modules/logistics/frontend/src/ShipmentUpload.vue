<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElButton, ElUpload, type UploadUserFile } from 'element-plus'
import 'element-plus/es/components/upload/style/css'

const files = defineModel<UploadUserFile[]>({required:true})
const props = defineProps<{photos?:boolean; disabled:boolean}>()
const emit = defineEmits<{preview:[url:string]; error:[message:string]}>()
const thumbnails = ref(new Map<File,string>())

// The native WebView permits data images; avoid retaining buffers when a file is removed.
watch(() => files.value.map(file=>file.raw), (current,_,onCleanup)=>{
  const readers:FileReader[]=[]
  const keep=new Map<File,string>()
  for(const file of current){
    if(!file || !/\.(png|jpe?g)$/i.test(file.name) || file.size>5*1024*1024) continue
    const existing=thumbnails.value.get(file)
    if(existing){keep.set(file,existing);continue}
    const reader=new FileReader()
    readers.push(reader)
    reader.onload=()=>{thumbnails.value.set(file,String(reader.result))}
    reader.readAsDataURL(file)
  }
  thumbnails.value=keep
  onCleanup(()=>readers.forEach(reader=>{if(reader.readyState===FileReader.LOADING)reader.abort()}))
},{immediate:true})
function remove(file:UploadUserFile){
  if(!props.disabled) files.value=files.value.filter(item=>item.uid!==file.uid)
}
</script>
<template>
  <ElUpload v-model:file-list="files" class="shipment-upload" :auto-upload="false" action="#" multiple :limit="5" :disabled="disabled"
    :accept="photos?'.jpg,.jpeg,.png':'.pdf,.jpg,.jpeg,.png'" @exceed="emit('error','每类最多上传 5 个文件')">
    <ElButton class="upload-trigger"><span class="logistics-icon icon-upload" aria-hidden="true"></span>{{photos?'上传照片':'上传单据'}}</ElButton>
    <template #file="{file}">
      <div class="file-row">
        <button v-if="file.raw && thumbnails.has(file.raw)" type="button" class="file-preview" :aria-label="'预览 '+file.name" :title="'预览 '+file.name" @click="emit('preview',thumbnails.get(file.raw)!)">
          <img :src="thumbnails.get(file.raw)" alt=""/><span>{{file.name}}</span>
        </button>
        <span v-else class="file-name" :title="file.name"><span class="logistics-icon" :class="photos?'icon-image':'icon-document'" aria-hidden="true"></span><span>{{file.name}}</span></span>
        <button type="button" class="remove" :disabled="disabled" :aria-label="'移除 '+file.name" title="移除" @click="remove(file)"><span class="logistics-icon icon-delete" aria-hidden="true"></span></button>
      </div>
    </template>
  </ElUpload>
</template>
<style scoped>
.upload-trigger.el-button { height:35px; border-radius:6px; color:var(--ink); border-color:var(--el-border-color); background:#fff; }
.upload-trigger.el-button:hover:not(.is-disabled) { color:var(--brand); border-color:var(--brand); background:var(--brand-soft); }
.upload-trigger .logistics-icon { margin-right:5px; font-size:15px; }
.shipment-upload :deep(.el-upload-list__item) { margin:4px 0 0; border-radius:5px; background:#f6f9f8; }
.file-row,.file-preview,.file-name { display:flex; align-items:center; gap:6px; min-width:0; }
.file-row { width:100%; padding:3px 4px 3px 6px; font-size:12px; }
.file-name,.file-preview { flex:1; color:var(--ink); }
.file-name > span:last-child,.file-preview span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.file-name .logistics-icon { color:var(--muted); }
.file-preview,.remove { font:inherit; padding:1px; border:0; background:none; cursor:pointer; text-align:left; }
.file-preview { color:var(--brand); }
.file-preview img { flex:none; width:28px; height:28px; object-fit:cover; border-radius:4px; border:1px solid #dbe5e1; }
.remove { flex:none; display:inline-grid; place-items:center; width:24px; height:24px; border-radius:4px; color:var(--muted); }
.remove:hover:not(:disabled) { color:#b13d26; background:#fdeee9; }
.remove:disabled { cursor:default; opacity:.5; }
</style>
