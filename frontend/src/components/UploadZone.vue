<template>
  <section class="work-panel p-4 sm:p-5">
    <div class="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
      <div>
        <h2 class="section-title">上传交维材料 ZIP</h2>
        <p class="muted mt-1">调用开发测试管道 `/api/test/pipeline`，生成当前阶段的评分报告。</p>
      </div>
      <div class="flex flex-wrap gap-2">
        <span class="status-pill bg-slate-100 text-slate-600">ZIP</span>
        <span class="status-pill bg-slate-100 text-slate-600">BM/S</span>
        <span class="status-pill bg-slate-100 text-slate-600">AI 评分</span>
      </div>
    </div>

    <div
      class="mt-4 flex min-h-44 flex-col items-center justify-center border border-dashed px-4 py-6 text-center transition"
      :class="dropActive ? 'border-teal-400 bg-teal-50' : 'border-slate-300 bg-slate-50 hover:border-teal-300'"
      @dragenter.prevent="dropActive = true"
      @dragover.prevent="dropActive = true"
      @dragleave.prevent="dropActive = false"
      @drop.prevent="handleDrop"
    >
      <div class="flex h-11 w-11 items-center justify-center rounded bg-white text-lg font-semibold text-teal-700 shadow-sm">
        ↑
      </div>
      <p class="mt-3 text-sm font-semibold text-slate-950">
        {{ selectedFile ? selectedFile.name : '拖拽 ZIP 到这里，或选择文件' }}
      </p>
      <p class="mt-1 max-w-xl text-xs leading-5 text-slate-500">
        当前不接数据库，结果只保留在本次页面状态中；后续可以把这里扩展为任务列表和历史记录入口。
      </p>

      <div class="mt-4 flex flex-wrap justify-center gap-2">
        <button
          type="button"
          class="h-9 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100"
          @click="fileInput?.click()"
        >
          选择文件
        </button>
        <button
          type="button"
          class="h-9 bg-teal-600 px-4 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:bg-slate-300"
          :disabled="!selectedFile || loading"
          @click="submit"
        >
          {{ loading ? '审核中...' : '开始预审' }}
        </button>
      </div>

      <input ref="fileInput" class="hidden" type="file" accept=".zip" @change="handlePick" />
    </div>

    <p v-if="localError || errorMessage" class="mt-3 text-sm text-red-600">
      {{ localError || errorMessage }}
    </p>
  </section>
</template>

<script setup>
import { ref } from 'vue'

defineProps({
  loading: {
    type: Boolean,
    default: false,
  },
  errorMessage: {
    type: String,
    default: '',
  },
})

const emit = defineEmits(['submit-file'])

const selectedFile = ref(null)
const fileInput = ref(null)
const dropActive = ref(false)
const localError = ref('')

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
  if (!selectedFile.value) return
  emit('submit-file', selectedFile.value)
}
</script>
