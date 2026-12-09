<template>
  <Teleport to="body">
    <Transition name="drawer">
      <div
        v-if="open"
        class="fixed inset-0 z-[75] flex justify-end bg-slate-900/25 backdrop-blur-xs"
        @click.self="close"
        @keydown.esc="close"
      >
        <section
          ref="sheet"
          class="drawer-sheet flex h-full w-full max-w-[1160px] flex-col bg-white shadow-2xl"
          role="dialog"
          aria-modal="true"
          :aria-label="`${item?.item_name || '检查项'}源文件`"
          tabindex="-1"
          @keydown.esc="close"
        >
          <header class="flex items-start justify-between gap-4 border-b border-slate-200/70 bg-slate-50/60 px-5 py-4">
            <div class="min-w-0">
              <p class="text-xs font-semibold text-blue-600">源文件证据追溯</p>
              <h2 class="mt-1 break-words text-lg font-bold text-slate-900">{{ item?.item_name || '未命名检查项' }}</h2>
              <p class="mt-1 text-xs text-slate-500 leading-normal">{{ item?.reason || '暂无审核说明。' }}</p>
            </div>
            <button type="button" class="btn btn-soft h-8.5 w-8.5 shrink-0 p-0 text-slate-400 hover:text-slate-600" aria-label="关闭" @click="close"><X :size="18" /></button>
          </header>

          <div class="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[minmax(320px,0.95fr)_minmax(0,1.35fr)]">
            <div class="min-h-0 overflow-y-auto border-slate-200/70 p-5 lg:border-r">
              <h3 class="text-xs font-semibold text-slate-400 uppercase tracking-wider">证据与原句提取</h3>
              <div v-if="loading" class="mt-4 space-y-2">
                <div v-for="n in 3" :key="n" class="loading-pulse h-16 rounded-[var(--radius-ctl)]" />
              </div>
              <p v-else-if="error" class="mt-3 rounded-[var(--radius-ctl)] bg-rose-50/80 p-3 text-sm text-rose-700">{{ error }}</p>
              <p v-else-if="!rows.length" class="mt-3 text-sm text-slate-400">该检查项没有保存字段与原文。</p>
              <div v-else class="mt-3 flex flex-col gap-3">
                <article v-for="row in rows" :key="row.id" class="rounded-xl border border-slate-200/80 bg-white p-3.5 shadow-2xs">
                  <div class="flex items-start justify-between gap-2">
                    <h4 class="break-words text-sm font-semibold text-slate-900">{{ row.field_name }}</h4>
                    <span class="shrink-0 text-xs font-medium text-slate-400">{{ evidenceStatusText(row.status) }}</span>
                  </div>
                  <p v-if="row.value" class="mt-1.5 break-words text-xs leading-5 text-slate-700">
                    <strong class="font-semibold text-slate-900">字段值：</strong>{{ row.value }}
                  </p>
                  <p class="mt-1 break-words text-xs leading-5 text-slate-500">
                    <strong class="font-semibold text-slate-700">来源：</strong>{{ row.source_file_name || '未记录来源文件' }}
                  </p>
                  <div class="mt-2.5 rounded-lg border-l-2 border-blue-500 bg-slate-50/80 px-3 py-2">
                    <div class="flex items-center justify-between">
                      <p class="text-[0.62rem] font-semibold text-slate-400">原文摘录</p>
                      <button
                        v-if="row.evidence"
                        type="button"
                        class="text-[0.65rem] text-blue-600 hover:text-blue-800"
                        @click="copyText(row.evidence, row.id)"
                      >
                        {{ copiedId === row.id ? '已复制' : '复制原文' }}
                      </button>
                    </div>
                    <blockquote class="mt-1 whitespace-pre-wrap break-words text-xs leading-5 text-slate-700">{{ row.evidence }}</blockquote>
                  </div>
                  <button
                    v-if="row.status === 'ready'"
                    type="button"
                    class="btn btn-soft mt-2.5 h-7.5 px-3 text-xs"
                    :disabled="previewLoading"
                    @click="loadPreview(row)"
                  >
                    {{ activeId === row.id && previewLoading ? '加载中…' : '在源文件中定位' }}
                  </button>
                </article>
              </div>
              <p v-if="previewError" class="mt-3 rounded-[var(--radius-ctl)] bg-amber-50/80 p-3 text-xs leading-5 text-amber-800 border border-amber-200/60">{{ previewError }}</p>
            </div>

            <div class="flex min-h-0 flex-col bg-slate-100/70">
              <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/70 bg-white/80 px-4 py-2.5 backdrop-blur-xs">
                <p class="min-w-0 break-words text-xs font-semibold text-slate-700">{{ activeSource || '源文件版式预览' }}</p>
                <div v-if="matches.length > 1" class="flex items-center gap-1.5">
                  <button type="button" class="btn btn-soft h-7 px-2 text-xs" :disabled="activeMatch <= 0" @click="activeMatch -= 1">上一处</button>
                  <span class="num text-xs text-slate-500 px-1">{{ activeMatch + 1 }}/{{ matches.length }}</span>
                  <button type="button" class="btn btn-soft h-7 px-2 text-xs" :disabled="activeMatch >= matches.length - 1" @click="activeMatch += 1">下一处</button>
                </div>
              </div>
              <iframe v-if="previewUrl" class="min-h-0 flex-1 bg-white" :src="frameUrl" title="带证据高亮的源文件预览" />
              <div v-else class="flex min-h-64 flex-1 items-center justify-center p-6 text-center text-sm text-slate-400">
                {{ previewLoading ? '正在生成带高亮的源文件预览…' : '选择左侧具备版式的证据，即可在此交互预览与高亮定位。' }}
              </div>
            </div>
          </div>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { fetchEvidencePreview, fetchItemEvidence } from '../../api'
import { evidenceStatusText, readError } from '../../lib/format'

const props = defineProps({
  open: { type: Boolean, default: false },
  runId: { type: [Number, String], default: null },
  item: { type: Object, default: null },
})

const emit = defineEmits(['close'])
const sheet = ref(null)
const rows = ref([])
const loading = ref(true)
const error = ref('')
const previewUrl = ref('')
const previewLoading = ref(false)
const previewError = ref('')
const matches = ref([])
const activeMatch = ref(0)
const activeId = ref(null)
const activeSource = ref('')
const copiedId = ref(null)
let version = 0
let evidenceController = null
let previewController = null

function copyText(text, id) {
  if (!text) return
  navigator.clipboard.writeText(text).then(() => {
    copiedId.value = id
    setTimeout(() => { copiedId.value = null }, 2000)
  })
}

const frameUrl = computed(() => {
  if (!previewUrl.value) return ''
  const match = matches.value[activeMatch.value]
  return match
    ? `${previewUrl.value}#page=${match.page}&zoom=125,${match.x},${match.y}`
    : `${previewUrl.value}#page=1&view=FitH`
})

function close() {
  emit('close')
}

watch(
  () => [props.open, props.item, props.runId],
  async ([open]) => {
    const current = ++version
    evidenceController?.abort()
    previewController?.abort()
    clearPreview()
    previewLoading.value = false
    loading.value = false
    if (!open) return
    const controller = new AbortController()
    evidenceController = controller
    rows.value = []
    error.value = ''
    previewError.value = ''
    loading.value = true
    await nextTick()
    if (current !== version || controller.signal.aborted) return
    sheet.value?.focus()
    if (!props.item?.review_item_id) {
      loading.value = false
      return
    }
    try {
      const result = await fetchItemEvidence(props.runId, props.item.review_item_id, controller.signal)
      if (current === version) rows.value = result.evidences || []
    } catch (err) {
      if (current === version) error.value = readError(err, '读取检查项证据失败。')
    } finally {
      if (current === version) loading.value = false
    }
  },
  { immediate: true },
)

async function loadPreview(row) {
  previewController?.abort()
  const controller = new AbortController()
  previewController = controller
  const current = ++version
  clearPreview()
  activeId.value = row.id
  activeSource.value = row.source_file_name || ''
  previewError.value = ''
  previewLoading.value = true
  try {
    const result = await fetchEvidencePreview(props.runId, props.item.review_item_id, row.id, controller.signal)
    if (current !== version) return
    previewUrl.value = URL.createObjectURL(result.blob)
    matches.value = result.matches || []
    activeMatch.value = 0
    if (result.status === 'evidence_not_found') {
      previewError.value = '源文件已打开；保存的证据原句未在文件中精确命中，因此未添加高亮。'
    } else if (result.status === 'scanned_pdf_unsupported') {
      previewError.value = '源文件已打开；PDF 没有可搜索文本层，因此未添加高亮。'
    }
  } catch (err) {
    if (current === version) previewError.value = readError(err, '无法生成源文件预览。')
  } finally {
    if (current === version) previewLoading.value = false
  }
}

function clearPreview() {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
  matches.value = []
  activeMatch.value = 0
  activeId.value = null
}

onBeforeUnmount(() => {
  version += 1
  evidenceController?.abort()
  previewController?.abort()
  clearPreview()
})
</script>
