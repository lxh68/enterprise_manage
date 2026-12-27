<script setup lang="ts">
import { onMounted, provide, ref } from 'vue'
import { ElButton, ElMessageBox } from 'element-plus'
import 'element-plus/es/components/message-box/style/css'
import InquiryDialog from './InquiryDialog.vue'
import InquiryRequestSections from './InquiryRequestSections.vue'
import InquiryPhotos from './InquiryPhotos.vue'
import InquiryPhotoTile from './InquiryPhotoTile.vue'
import ReferencePicker from './ReferencePicker.vue'
import { call } from '../api'
import { createCustomerLookup, customerLookupKey } from '../customerLookup'
import { blankRequirement, type Attachment, type CustomerReference, type Inquiry, type FileContent,
  type ProductAttachment, type ProductReference, type ProductUpload, type Requirement } from '../quotation'

const props = defineProps<{
  busy: boolean; transport: string[]; serverError: string; loadSaved: (file: Attachment, inquiryId: string) => Promise<string>
}>()
const emit = defineEmits<{
  save: [cargo: Requirement, submit: boolean, removed: string[], productFiles: ProductUpload[]]
  preview: [attachment: Attachment]
  previewLocal: [file: File]
}>()
const visible = ref(false)
const cargo = ref(blankRequirement())
const editing = ref<Pick<Inquiry, 'number' | 'status'>>()
const inquiryId = ref('')
const previous = ref<Attachment[]>([])
const productFiles = ref<Record<string, ProductUpload>>({})
const savedProducts = ref<Record<string, ProductAttachment>>({})
const loadingProducts = ref(new Set<string>())
const removed = ref<string[]>([])
const error = ref('')
const picker = ref<InstanceType<typeof ReferencePicker>>()
let original = ''
let prompting = false
let generation = 0

const customerLookup = createCustomerLookup()
provide(customerLookupKey, customerLookup)
onMounted(() => {
  // Start loading once the quotation page has confirmed sales access.
  void customerLookup.load('').catch(() => {
    // Opening the dropdown can retry and show the lookup error.
  })
})

function fillCustomer(result: CustomerReference) {
  cargo.value.customer = result.label
  cargo.value.customer_id = result.id
  cargo.value.address = result.address
  cargo.value.destination = result.destination
  cargo.value.recipient = result.recipient || ''
  cargo.value.phone = result.phone || ''
}

function manualCustomer(name: string) {
  if (cargo.value.customer_id) {
    Object.assign(cargo.value, { customer_id: '', address: '', destination: '', recipient: '', phone: '' })
  }
  cargo.value.customer = name
}

async function addModel(result: ProductReference) {
  if (cargo.value.items.length >= 100) return
  cargo.value.items.push({ name: result.label, model: result.model, quantity: 1 })
  const model = result.model.toLowerCase()
  if (!result.has_pdf || savedProducts.value[model] || productFiles.value[model] || loadingProducts.value.has(model)) return
  const request = generation
  loadingProducts.value.add(model)
  try {
    const image = await call<FileContent>('product.pdf_image', { model: result.model })
    if (request !== generation) return
    const bytes = new Uint8Array(Uint8Array.from(atob(image.content), char => char.charCodeAt(0)))
    productFiles.value[model] = { model: result.model, file: new File([bytes], image.filename, { type: image.mime }),
      source: 'data:' + image.mime + ';base64,' + image.content }
  } catch (cause) {
    if (request === generation) error.value = `${result.model} 的 PDF 图片读取失败：${cause instanceof Error ? cause.message : String(cause)}`
  } finally {
    if (request === generation) loadingProducts.value.delete(model)
  }
}

function open(inquiry?: Inquiry) {
  ++generation
  cargo.value = inquiry ? { ...blankRequirement(), ...JSON.parse(JSON.stringify(inquiry.requirement)) } : blankRequirement()
  editing.value = inquiry && { number: inquiry.number, status: inquiry.status }
  inquiryId.value = inquiry?.id || ''
  previous.value = inquiry?.files.slice() || []
  productFiles.value = Object.create(null)
  savedProducts.value = Object.assign(Object.create(null), Object.fromEntries((inquiry?.product_images || []).map(file => [file.model, file])))
  loadingProducts.value = new Set()
  removed.value = []
  error.value = ''
  original = JSON.stringify(cargo.value)
  visible.value = true
}

function drop(attachment: Attachment) {
  previous.value = previous.value.filter(file => file.id !== attachment.id)
  removed.value.push(attachment.id)
}

function save(submit: boolean) {
  if (props.busy || loadingProducts.value.size) return
  error.value = ''
  if (submit && (!cargo.value.customer.trim() || !cargo.value.destination.trim() || !cargo.value.address.trim()
      || !cargo.value.boxes || !Number(cargo.value.volume)
      || !Number(cargo.value.weight) || !cargo.value.items.length
      || cargo.value.items.some(item => !(item.name.trim() || item.model.trim()) || !item.quantity))) {
    error.value = '请填写客户、地址、目的地、有效包装数据及至少一条完整产品明细'
    return
  }
  const models = new Set(cargo.value.items.map(item => item.model.trim().toLowerCase()))
  emit('save', cargo.value, submit, removed.value.slice(),
    Object.values(productFiles.value).filter(item => models.has(item.model.toLowerCase())))
}

async function requestClose(done: () => void = () => { visible.value = false }) {
  if (props.busy || prompting) return
  if (JSON.stringify(cargo.value) === original && !removed.value.length) {
    done()
    return
  }
  prompting = true
  try {
    await ElMessageBox.confirm('询价申请还有未保存的修改，确定关闭吗？', '关闭询价申请', {
      confirmButtonText: '放弃修改', cancelButtonText: '继续编辑',
      closeOnClickModal: false, customClass: 'procurement-workbench-theme',
    })
    done()
  } catch {
    // Keep the form open when the user continues editing.
  } finally {
    prompting = false
  }
}

defineExpose({ open, close: () => { visible.value = false },
  savedProduct: (photo: ProductAttachment, id: string) => {
    inquiryId.value = id
    savedProducts.value[photo.model] = photo
    delete productFiles.value[photo.model]
  },
  removedFile: (id: string) => {
    removed.value = removed.value.filter(key => key !== id)
  } })
</script>

<template>
  <InquiryDialog v-model="visible" class="inquiry-editor-dialog" :title="editing ? '编辑询价申请' : '报价询价申请'"
    :description="editing ? undefined : '填写客户、运输、包装及产品信息，提交询价申请。'"
    :number="editing?.number" :status="editing?.status" :busy="busy" :before-close="requestClose" destroy-on-close>
    <div class="inquiry-editor">
      <p v-if="error || serverError" class="form-error" role="alert">{{ error || serverError }}</p>
      <InquiryRequestSections :cargo="cargo" :busy="busy" :transport="transport"
        @select-customer="fillCustomer" @manual-customer="manualCustomer" @lookup-product="picker?.open()">
        <template #product-image="{ item }">
          <ul v-if="productFiles[item.model.trim().toLowerCase()] || savedProducts[item.model.trim().toLowerCase()]" class="product-row-photos">
            <InquiryPhotoTile v-if="productFiles[item.model.trim().toLowerCase()]" name="产品 PDF 图片"
              :load="async () => productFiles[item.model.trim().toLowerCase()].source"
              @preview="emit('previewLocal', productFiles[item.model.trim().toLowerCase()].file)" />
            <InquiryPhotoTile v-else :key="savedProducts[item.model.trim().toLowerCase()].id" name="产品 PDF 图片"
              :load="() => loadSaved(savedProducts[item.model.trim().toLowerCase()], inquiryId)"
              @preview="emit('preview', savedProducts[item.model.trim().toLowerCase()])" />
          </ul>
          <small v-else-if="loadingProducts.has(item.model.trim().toLowerCase())">读取 PDF…</small>
        </template>
        <template v-if="previous.length" #legacy-photos>
          <InquiryPhotos :saved="previous" :busy="busy" @remove="drop" @preview="emit('preview', $event)" />
        </template>
      </InquiryRequestSections>
    </div>
    <template #footer>
      <ElButton :disabled="busy" @click="requestClose()">取消</ElButton>
      <ElButton :loading="busy" :disabled="!!loadingProducts.size" @click="save(false)">保存草稿</ElButton>
      <ElButton type="primary" :loading="busy" :disabled="!!loadingProducts.size" @click="save(true)">提交询价</ElButton>
    </template>
  </InquiryDialog>
  <ReferencePicker ref="picker" @product="addModel" />
</template>
