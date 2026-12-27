<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { ElButton } from 'element-plus'

const props = defineProps<{ name: string; load: () => Promise<string>; removable?: boolean; busy?: boolean }>()
const emit = defineEmits<{ preview: []; remove: [] }>()
const tile = ref<HTMLElement>()
const thumbnail = ref('')
const failure = ref('')
const state = ref<'waiting' | 'loading' | 'ready' | 'failed'>('waiting')
let watcher: IntersectionObserver | undefined
let mounted = true

async function loadThumbnail() {
  watcher?.disconnect()
  state.value = 'loading'
  try {
    const image = new Image()
    image.src = await props.load()
    if (!mounted) return
    await image.decode()
    if (!mounted) return
    const scale = Math.min(1, 320 / Math.max(image.width, image.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(image.width * scale))
    canvas.height = Math.max(1, Math.round(image.height * scale))
    const context = canvas.getContext('2d')
    if (!context) throw new Error('无法生成缩略图')
    context.drawImage(image, 0, 0, canvas.width, canvas.height)
    thumbnail.value = canvas.toDataURL('image/png')
    state.value = 'ready'
  } catch (cause) {
    if (mounted) {
      failure.value = cause instanceof Error ? cause.message : String(cause)
      state.value = 'failed'
    }
  }
}

onMounted(() => {
  if (!tile.value || typeof IntersectionObserver === 'undefined') {
    void loadThumbnail()
    return
  }
  watcher = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting)) void loadThumbnail()
  })
  watcher.observe(tile.value)
})

onBeforeUnmount(() => {
  mounted = false
  watcher?.disconnect()
})
</script>

<template>
  <li ref="tile" class="inquiry-photo">
    <button type="button" class="inquiry-photo-preview" :aria-label="'预览 ' + name" :title="'预览 ' + name"
      :disabled="busy" @click="emit('preview')">
      <img v-if="thumbnail" :src="thumbnail" alt="" />
      <span v-else class="inquiry-photo-placeholder">
        <i class="logistics-icon icon-image" aria-hidden="true"></i>
        <small v-if="state === 'loading'">正在加载</small>
        <small v-else-if="state === 'failed'" :title="failure">缩略图不可用</small>
      </span>
      <span class="inquiry-photo-eye"><i class="logistics-icon icon-eye" aria-hidden="true"></i></span>
    </button>
    <div class="inquiry-photo-caption">
      <span :title="name">{{ name }}</span>
      <ElButton v-if="removable" link type="danger" :aria-label="'移除 ' + name" :title="'移除 ' + name"
        :disabled="busy" @click="emit('remove')"><i class="logistics-icon icon-delete" aria-hidden="true"></i></ElButton>
    </div>
  </li>
</template>
