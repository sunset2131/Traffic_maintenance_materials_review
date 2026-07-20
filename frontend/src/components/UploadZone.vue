<template>
  <section class="work-panel p-4 sm:p-5">
    <div class="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
      <div>
        <h2 class="section-title">上传交维材料 ZIP</h2>
        <p class="muted mt-1">{{ modeHint }}</p>
      </div>
      <div class="inline-flex overflow-hidden border border-slate-200 bg-white">
        <button
          v-for="option in modeOptions"
          :key="option.value"
          type="button"
          :class="[
            'motion-control h-9 px-3 text-xs font-semibold transition',
            mode === option.value
              ? 'bg-teal-600 text-white'
              : 'bg-white text-slate-600 hover:bg-slate-50',
          ]"
          :disabled="loading || option.disabled"
          @click="selectMode(option.value)"
        >
          {{ option.label }}
        </button>
      </div>
    </div>

    <div
      class="motion-dropzone mt-4 flex min-h-40 flex-col items-center justify-center border border-dashed px-4 py-6 text-center transition"
      :class="dropActive
        ? 'motion-dropzone-active border-teal-400 bg-teal-50'
        : 'border-slate-300 bg-slate-50 hover:border-teal-300'"
      @dragenter.prevent="dropActive = true"
      @dragover.prevent="dropActive = true"
      @dragleave.prevent="dropActive = false"
      @drop.prevent="handleDrop"
    >
      <div class="motion-dropzone-icon flex h-11 w-11 items-center justify-center rounded bg-white text-lg font-semibold text-teal-700 shadow-sm">
        ↑
      </div>
      <p class="mt-3 text-sm font-semibold text-slate-950">
        {{ selectedFile ? selectedFile.name : '拖拽 ZIP 到这里，或选择文件' }}
      </p>
      <p class="mt-1 max-w-xl text-xs leading-5 text-slate-500">{{ actionHint }}</p>

      <div class="mt-4 flex flex-wrap justify-center gap-2">
        <button
          type="button"
          class="motion-control h-9 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100"
          @click="fileInput?.click()"
        >
          选择文件
        </button>
        <button
          type="button"
          class="motion-control h-9 bg-teal-600 px-4 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:bg-slate-300"
          :disabled="!selectedFile || loading || submitDisabled"
          @click="submit"
        >
          {{ loading ? '处理中...' : submitText }}
        </button>
      </div>

      <input ref="fileInput" class="hidden" type="file" accept=".zip" @change="handlePick" />
    </div>

    <p v-if="localError || errorMessage" class="motion-feedback mt-3 text-sm text-red-600">
      {{ localError || errorMessage }}
    </p>
  </section>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({
  loading: {
    type: Boolean,
    default: false,
  },
  errorMessage: {
    type: String,
    default: '',
  },
  selectedSystem: {
    type: Object,
    default: null,
  },
  allowedModes: {
    type: Array,
    default: () => ['new', 'recheck', 'full'],
  },
})

const emit = defineEmits(['submit-file'])

const selectedFile = ref(null)
const fileInput = ref(null)
const dropActive = ref(false)
const localError = ref('')
const mode = ref('new')

const canRecheck = computed(() => props.selectedSystem?.latest_status === 'failed')
const hasSystem = computed(() => Boolean(props.selectedSystem?.id))

const allModeOptions = computed(() => [
  { label: '上传新系统材料', value: 'new', disabled: false },
  { label: '复审未通过项', value: 'recheck', disabled: !canRecheck.value },
  { label: '重新完整审核', value: 'full', disabled: !hasSystem.value },
])

const modeOptions = computed(() => allModeOptions.value.filter((option) => props.allowedModes.includes(option.value)))

const modeHint = computed(() => {
  if (mode.value === 'recheck') return '只复审当前系统最新记录中的未通过项。'
  if (mode.value === 'full') return '对当前系统重新执行一次完整审核，并保存为新历史。'
  return '上传新系统材料，执行完整审核并保存历史。'
})

const actionHint = computed(() => {
  if (mode.value === 'recheck' && !canRecheck.value) return '当前系统无需复审或尚未选择系统。'
  if (mode.value !== 'new' && !hasSystem.value) return '请先在左侧选择一个系统。'
  return '审核完成后会刷新系统列表、历史记录和报告详情。'
})

const submitText = computed(() => {
  if (mode.value === 'recheck') return '开始复审'
  if (mode.value === 'full') return '重新完整审核'
  return '完整审核'
})

const submitDisabled = computed(() => {
  if (mode.value === 'recheck') return !canRecheck.value
  if (mode.value === 'full') return !hasSystem.value
  return false
})

watch(
  () => props.selectedSystem?.id,
  () => {
    syncMode()
  },
)

watch(canRecheck, (value) => {
  if (!value && mode.value === 'recheck') syncMode()
})

watch(
  () => props.allowedModes,
  () => syncMode(),
  { immediate: true },
)

function selectMode(value) {
  const option = modeOptions.value.find((item) => item.value === value)
  if (!option || option.disabled) return
  mode.value = value
}

function syncMode() {
  const current = modeOptions.value.find((item) => item.value === mode.value)
  if (current && !current.disabled) return
  const next = modeOptions.value.find((item) => !item.disabled) || modeOptions.value[0]
  if (next) mode.value = next.value
}

function acceptFile(file) {
  localError.value = ''
  if (!file) return
  if (!file.name.toLowerCase().endsWith('.zip')) {
    localError.value = '仅支持 .zip 格式的压缩包。'
    selectedFile.value = null
    return
  }
  selectedFile.value = file
}

function handlePick(event) {
  acceptFile(event.target.files?.[0])
}

function handleDrop(event) {
  dropActive.value = false
  acceptFile(event.dataTransfer.files?.[0])
}

function submit() {
  if (!selectedFile.value || submitDisabled.value) return
  emit('submit-file', { file: selectedFile.value, mode: mode.value })
}
</script>
