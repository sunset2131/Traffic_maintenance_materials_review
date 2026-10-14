<template>
  <AppModal
    :model-value="modelValue"
    width="xl"
    :title="title"
    :subtitle="subtitle"
    @update:model-value="closeModal"
  >
    <div class="flex flex-col gap-4">
      <div
        class="flex min-h-36 flex-col items-center justify-center rounded-[var(--radius-card)] border-2 border-dashed px-4 py-6 text-center transition-[background-color,box-shadow]"
        :class="dragActive
          ? 'border-blue-500 bg-blue-50/60 shadow-sm'
          : 'border-slate-200/90 bg-slate-50/50 hover:bg-white hover:border-slate-300'"
        @dragenter.prevent="dragActive = true"
        @dragover.prevent="dragActive = true"
        @dragleave.prevent="dragActive = false"
        @drop.prevent="onDrop"
      >
        <span class="chip h-12 w-12 border border-blue-500/20 bg-blue-500/10 text-blue-600 shadow-xs">
          <UploadCloud :size="24" />
        </span>
        <p class="mt-3 text-sm font-semibold text-slate-800">{{ file ? file.name : '拖入 ZIP，或点击选择文件' }}</p>
        <p class="mt-1 text-xs text-slate-400">仅支持 .zip 压缩包（内含 Word/Excel/PDF 架构、接口与运维材料）</p>
        <div class="mt-3.5 flex flex-wrap justify-center gap-2">
          <button type="button" class="btn h-8.5 px-3.5" :disabled="loading" @click="input?.click()">
            {{ file ? '更换文件' : '选择文件' }}
          </button>
        </div>
        <input ref="input" type="file" accept=".zip" class="hidden" @change="onPick">
      </div>

      <div v-if="mode === 'new'" class="px-1 flex items-center justify-between">
        <span class="text-xs text-slate-500">负责人将接收审核结论及整改通知，可从列表选择或存入常用联系人</span>
      </div>

      <ContactsView
        v-if="mode === 'new'"
        ref="contactsRef"
        title="首批负责人"
        :items="contacts"
        :loading="loading"
      />

      <p v-if="localError || errorMessage" class="rounded-[var(--radius-ctl)] border border-rose-200 bg-rose-50/80 px-3 py-2 text-sm text-rose-700">
        {{ localError || errorMessage }}
      </p>

      <!-- 上传进度：文件名、阶段说明、已上传/总大小与百分比；100% 只代表文件已发送，仍在等待校验入队。 -->
      <div v-if="loading && uploadFileName" class="rounded-[var(--radius-ctl)] border border-blue-200 bg-blue-50/70 px-3.5 py-3">
        <div class="flex items-center justify-between gap-3 text-xs font-semibold text-blue-900">
          <span class="min-w-0 truncate" :title="uploadFileName">{{ uploadFileName }}</span>
          <span class="num shrink-0">{{ progress }}%</span>
        </div>
        <div class="mt-2 h-2 overflow-hidden rounded-full bg-blue-100">
          <div class="h-full rounded-full bg-blue-600 transition-[width]" :style="{ width: `${progress}%` }" />
        </div>
        <p class="mt-1.5 flex items-center justify-between gap-3 text-xs text-blue-800/80">
          <span class="min-w-0 truncate">{{ uploadStatus || '正在上传材料…' }}</span>
          <span class="shrink-0 num">{{ formatBytes(uploadedBytes) }} / {{ formatBytes(uploadFileSize) }}</span>
        </p>
      </div>
    </div>

    <template #footer>
      <button v-if="recoveryRequired && !loading" type="button" class="btn" :disabled="preparing" @click="emit('cancel-previous')">取消上次上传</button>
      <button v-if="loading" type="button" class="btn" @click="emit('cancel-upload')">取消上传</button>
      <button type="button" class="btn" @click="closeModal">{{ loading ? '后台上传' : '取消' }}</button>
      <button type="button" class="btn btn-primary" :disabled="!file || loading || preparing" @click="submit">
        {{ preparing ? '正在检查上次上传…' : loading ? '上传中…' : submitLabel }}
      </button>
    </template>
  </AppModal>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { UploadCloud } from 'lucide-vue-next'
import AppModal from '../ui/AppModal.vue'
import ContactsView from '../views/ContactsView.vue'
import { formatBytes as formatSize } from '../../lib/format'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  mode: { type: String, default: 'new' }, // new | full | recheck
  loading: { type: Boolean, default: false },
  preparing: { type: Boolean, default: false },
  recoveryRequired: { type: Boolean, default: false },
  errorMessage: { type: String, default: '' },
  progress: { type: Number, default: 0 },
  uploadedBytes: { type: Number, default: 0 },
  uploadStatus: { type: String, default: '' },
  uploadFileName: { type: String, default: '' },
  uploadFileSize: { type: Number, default: 0 },
  system: { type: Object, default: null },
})

const emit = defineEmits(['update:modelValue', 'submit-file', 'cancel-upload', 'cancel-previous'])

const input = ref(null)
const file = ref(null)
const localError = ref('')
const dragActive = ref(false)
const contactsRef = ref(null)
const contacts = ref([])

const title = computed(() => ({
  new: '投递新系统材料',
  full: '重新完整审核',
  recheck: '提交整改材料复审',
}[props.mode] || '投递材料'))

const subtitle = computed(() => {
  if (props.mode === 'new') return '系统会自动识别名称与域，建立新台账并执行完整审核。'
  const name = props.system?.display_name || props.system?.system_name || '当前系统'
  if (props.mode === 'recheck') return `${name}：只复审上一轮未通过项，已通过项沿用上一轮结果。`
  return `${name}：重跑一次完整审核，结果另存为新轮次。`
})

const submitLabel = computed(() => ({
  new: '开始完整审核', full: '重新完整审核', recheck: '开始复审',
}[props.mode] || '提交'))

watch(
  () => props.modelValue,
  (open) => {
    if (open && !props.loading) {
      file.value = null
      localError.value = ''
      dragActive.value = false
      contacts.value = props.mode === 'new' ? [blankContact()] : []
    }
  },
)

function blankContact() {
  return { name: '', email: '', role: '', phone: '', enabled: true }
}

function accept(value) {
  if (props.loading) return
  localError.value = ''
  if (!value) return
  if (!value.name.toLowerCase().endsWith('.zip')) {
    localError.value = '仅支持 .zip 格式的压缩包。'
    file.value = null
    return
  }
  if (value.size <= 0) {
    localError.value = '文件为空，请重新选择。'
    file.value = null
    return
  }
  file.value = value
}

function onPick(event) {
  accept(event.target.files?.[0])
}

function onDrop(event) {
  dragActive.value = false
  accept(event.dataTransfer.files?.[0])
}

function submit() {
  if (!file.value || props.loading || props.preparing) return
  let contactPayload = []
  if (props.mode === 'new') {
    const result = contactsRef.value?.validate()
    if (result && !result.ok) {
      localError.value = result.message
      return
    }
    contactPayload = result?.contacts || []
  }
  emit('submit-file', { file: file.value, mode: props.mode, contacts: contactPayload })
}

function closeModal() {
  emit('update:modelValue', false)
}

function formatBytes(value) {
  return Number(value) > 0 ? formatSize(value) : '0 B'
}
</script>
