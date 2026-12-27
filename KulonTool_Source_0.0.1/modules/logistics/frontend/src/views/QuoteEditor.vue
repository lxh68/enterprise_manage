<script setup lang="ts">
import { ref } from 'vue'
import { ElAlert, ElButton, ElCheckbox, ElInput, ElOption, ElSelect } from 'element-plus'
import InquiryDialog from './InquiryDialog.vue'
import { call } from '../api'
import { parseQqQuote } from '../qqQuote'
import { encodeImage, localDateTime, type Capability, type Channel, type Page, type Quote, type QuoteFields, type Upload } from '../quotation'

const props = defineProps<{ capabilities: Capability; busy: boolean; inquiryNumber: string; requestedTransport: string }>()
const emit = defineEmits<{ save: [value: QuoteFields, prior: string | undefined, files: Upload[]] }>()
const visible = ref(false)
const options = ref<Channel[]>([])
const form = ref<QuoteFields>(fresh())
const prior = ref<Quote>()
const files = ref<File[]>([])
const error = ref('')
const loading = ref(false)
const replyMode = ref(false)
const parsedReply = ref(false)
let queryRevision = 0

function fresh(): QuoteFields {
  return { channel_id: '', transport: '', base: '', extras: '0', currency: 'CNY', fee_scope: '', transit: '',
    valid_until: '', quoted_at: localDateTime(), service: '', notes: '', source_reply: '', cost_pending: false }
}

async function lookup(query = '') {
  const request = ++queryRevision
  loading.value = true
  try {
    const result = await call<Page<Channel>>('channel.list', { enabled_only: true, query, limit: 50 })
    if (request === queryRevision) options.value = result.items
  } catch (cause) {
    if (request === queryRevision) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (request === queryRevision) loading.value = false
  }
}

function open(row?: Quote, fromReply = false) {
  prior.value = row
  const blank = fresh()
  form.value = row ? {
    ...Object.fromEntries(Object.keys(blank).map(key => [key, row[key as keyof QuoteFields]])),
    quoted_at: localDateTime(row.quoted_at),
  } as QuoteFields : blank
  files.value = []
  error.value = ''
  replyMode.value = fromReply || !!row?.source_reply
  parsedReply.value = false
  if (fromReply) form.value.currency = ''
  visible.value = true
  void lookup()
}

function replyMatchesInquiry() {
  return [...(form.value.source_reply || '').matchAll(/\bLQ-\d{8}-\d+\b/gi)]
    .every(match => match[0].toUpperCase() === props.inquiryNumber)
}

function applyReply() {
  error.value = ''
  const raw = form.value.source_reply?.trim()
  if (!raw) {
    error.value = '请粘贴当前询价的供应商回复。'
    return
  }
  if (!replyMatchesInquiry()) {
    error.value = '回复包含其他询价编号，请只保留本单的供应商回复。'
    return
  }
  Object.assign(form.value, parseQqQuote(raw, props.capabilities.currencies))
  parsedReply.value = true
}

function pick(event: Event) {
  const input = event.target as HTMLInputElement
  const incoming = Array.from(input.files || [])
  error.value = incoming.length > 2 || incoming.reduce((bytes, file) => bytes + file.size, 0) > 6 * 1024 * 1024
    ? '每次最多上传 2 张报价凭证，合计不能超过 6 MB' : ''
  files.value = error.value ? [] : incoming
  if (error.value) input.value = ''
}

async function save() {
  error.value = ''
  if (!replyMatchesInquiry()) {
    error.value = '回复包含其他询价编号，请核对报价归属。'
    return
  }
  if (replyMode.value && !prior.value && !form.value.source_reply?.trim()) {
    error.value = '请粘贴供应商的报价原文。'
    return
  }
  loading.value = true
  try {
    const uploads = await Promise.all(files.value.map(encodeImage))
    const quoted = form.value.quoted_at
    emit('save', { ...form.value, extras: form.value.extras || '0', quoted_at: quoted ? quoted + ':00+08:00' : '' },
      prior.value?.id, uploads)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    loading.value = false
  }
}
defineExpose({ open, openReply: () => open(undefined, true),
  close: () => { visible.value = false }, showError: (message: string) => { error.value = message } })
</script>

<template>
  <InquiryDialog v-model="visible" :title="prior ? '修订渠道报价' : replyMode ? '粘贴 QQ 回复生成报价' : '登记渠道报价'"
    :max-width="740" icon="tag" :busy="busy">
    <div class="form-scroll">
      <ElAlert v-if="error" :title="error" type="error" :closable="false" />
      <div class="field-grid">
        <div v-if="replyMode" class="wide">
          <label>QQ 报价原文（仅内部可见）
            <ElInput v-model="form.source_reply" type="textarea" :rows="3" maxlength="4000" aria-label="QQ 报价原文"
              placeholder="粘贴当前询价的物流公司回复" />
          </label>
          <ElButton plain type="primary" :disabled="busy" @click="applyReply">识别并预填</ElButton>
          <small v-if="parsedReply" role="status">请核对供应商、币种、到货时间及实际运输方式，再保存报价。</small>
        </div>
        <label>物流渠道
          <ElSelect v-model="form.channel_id" filterable remote :remote-method="lookup" :loading="loading" :disabled="!!prior"
            :placeholder="prior ? prior.channel.provider + ' / ' + prior.channel.name : '搜索已启用的物流渠道'">
            <ElOption v-for="channel in options" :key="channel.id" :value="channel.id" :label="channel.provider + ' / ' + channel.name" />
          </ElSelect>
        </label>
        <label>实际运输方式
          <ElSelect v-model="form.transport" filterable allow-create default-first-option placeholder="选择或填写运输方式">
            <ElOption v-for="method in [...new Set([...capabilities.inquiry_transport_methods, ...capabilities.transport_methods])]"
              :key="method" :label="method" :value="method" />
          </ElSelect>
          <small v-if="requestedTransport">询价指定 {{ requestedTransport }}</small>
        </label>
        <label>币种
          <ElSelect v-model="form.currency" filterable>
            <ElOption v-for="currency in capabilities.currencies" :key="currency" :value="currency" />
          </ElSelect>
        </label>
        <label>基础运费<ElInput v-model="form.base" inputmode="decimal" /></label>
        <label>附加费用<ElInput v-model="form.extras" inputmode="decimal" placeholder="已计入基础运费的项目填 0" /></label>
        <label>预计到货时间<ElInput v-model="form.transit" maxlength="160" placeholder="如 5–7 个工作日或 12 月 8 日送达" /></label>
        <label>报价时间（北京时间）<input v-model="form.quoted_at" type="datetime-local" class="native-field" /></label>
        <label>报价有效至（可选）<input v-model="form.valid_until" type="date" class="native-field" /></label>
        <label class="wide">费用口径<ElInput v-model="form.fee_scope" maxlength="350" placeholder="明确报价包含与排除的项目" /></label>
        <ElCheckbox v-model="form.cost_pending" class="wide">费用待确认，暂不参与比价与选价</ElCheckbox>
        <label class="wide">物流信息及对客服务说明<ElInput v-model="form.service" type="textarea" maxlength="500" placeholder="可向业务员反馈的运输条件" /></label>
        <label class="wide">内部备注<ElInput v-model="form.notes" type="textarea" maxlength="1000" /></label>
        <label class="wide">报价凭证
          <input type="file" accept=".png,.jpg,.jpeg" multiple @change="pick" />
          <small v-if="prior?.files.length">会保留已有凭证，可补充最多两张图片。</small>
        </label>
      </div>
    </div>
    <template #footer>
      <ElButton :disabled="busy" @click="visible = false">取消</ElButton>
      <ElButton type="primary" :loading="busy || loading" @click="save">保存报价</ElButton>
    </template>
  </InquiryDialog>
</template>
