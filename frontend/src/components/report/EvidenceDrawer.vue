<template>
  <Teleport to="body">
    <Transition name="drawer">
      <div
        v-if="open"
        class="fixed inset-0 z-[75] flex justify-end bg-[#171a1f]/40"
        @click.self="close"
        @keydown.esc="close"
      >
        <section
          ref="sheet"
          class="drawer-sheet flex h-full w-full max-w-[1160px] flex-col bg-[color:var(--color-card)] shadow-2xl"
          role="dialog"
          aria-modal="true"
          :aria-label="`${item?.item_name || '检查项'}源文件`"
          tabindex="-1"
          @keydown.esc="close"
        >
          <header class="flex items-start justify-between gap-4 border-b border-[color:var(--color-hair)] px-5 py-4">
            <div class="min-w-0">
              <p class="text-xs font-semibold text-[color:var(--color-muted)]">源文件</p>
              <h2 class="mt-1 break-words text-lg font-semibold text-[color:var(--color-ink)]">{{ item?.item_name || '未命名检查项' }}</h2>
              <p class="mt-1 text-sm text-[color:var(--color-muted)]">{{ item?.reason || '暂无审核说明。' }}</p>
            </div>
            <button type="button" class="btn btn-soft h-9 w-9 shrink-0 p-0" aria-label="关闭" @click="close"><X :size="18" /></button>
          </header>

          <div class="grid min-h-0 flex-1 lg:grid-cols-[minmax(320px,0.9fr)_minmax(0,1.4fr)]">
            <div class="min-h-0 overflow-y-auto border-[color:var(--color-hair)] p-5 lg:border-r">
              <h3 class="text-xs font-semibold text-[color:var(--color-muted)]">证据与原文</h3>
              <div v-if="loading" class="mt-4 space-y-2">
                <div v-for="n in 3" :key="n" class="loading-pulse h-16 rounded-[var(--radius-ctl)] bg-[#f1f3f6]" />
              </div>
              <p v-else-if="error" class="mt-3 rounded-[var(--radius-ctl)] bg-[color:var(--color-bad-soft)] p-3 text-sm text-[color:var(--color-bad)]">{{ error }}</p>
              <p v-else-if="!rows.length" class="mt-3 text-sm text-[color:var(--color-muted)]">该检查项没有保存字段与原文。</p>
              <div v-else class="mt-3 flex flex-col gap-3">
                <article v-for="row in rows" :key="row.id" class="rounded-[var(--radius-ctl)] border border-[color:var(--color-hair)] p-3">
                  <div class="flex items-start justify-between gap-2">
                    <h4 class="break-words text-sm font-semibold text-[color:var(--color-ink)]">{{ row.field_name }}</h4>
                    <span class="shrink-0 text-xs text-[color:var(--color-muted)]">{{ evidenceStatusText(row.status) }}</span>
                  </div>
                  <p v-if="row.value" class="mt-1.5 break-words text-xs leading-5 text-[color:var(--color-ink-soft)]">
                    <strong class="font-semibold">字段值：</strong>{{ row.value }}
                  </p>
                  <p class="mt-1 break-words text-xs leading-5 text-[color:var(--color-muted)]">
                    <strong class="font-semibold text-[color:var(--color-ink-soft)]">来源：</strong>{{ row.source_file_name || '未记录来源文件' }}
                  </p>
                  <div class="mt-2 rounded-[var(--radius-ctl)] border-l-2 border-[color:var(--color-primary)] bg-[#f8f9fb] px-3 py-2">
                    <p class="text-[0.62rem] font-semibold text-[color:var(--color-faint)]">原内容</p>
                    <blockquote class="mt-1 whitespace-pre-wrap break-words text-xs leading-5 text-[color:var(--color-ink-soft)]">{{ row.evidence }}</blockquote>
                  </div>
                  <button
                    v-if="row.status === 'ready'"
                    type="button"
                    class="btn btn-soft mt-2 h-8 px-3 text-xs"
                    :disabled="previewLoading"
                    @click="loadPreview(row)"
                  >
                    {{ activeId === row.id && previewLoading ? '加载中…' : '查看源文件' }}
                  </button>
                </article>
              </div>
              <p v-if="previewError" class="mt-3 rounded-[var(--radius-ctl)] bg-[color:var(--color-warn-soft)] p-3 text-sm leading-5 text-[color:var(--color-warn)]">{{ previewError }}</p>
            </div>

            <div class="flex min-h-0 flex-col bg-[#eef0f3]">
              <div class="flex flex-wrap items-center justify-between gap-2 border-b border-[color:var(--color-hair)] bg-white px-3 py-2">
                <p class="min-w-0 break-words text-xs font-semibold text-[color:var(--color-ink-soft)]">{{ activeSource || '源文件预览' }}</p>
                <div v-if="matches.length > 1" class="flex items-center gap-2">
                  <button type="button" class="btn btn-soft h-7 px-2 text-xs" :disabled="activeMatch <= 0" @click="activeMatch -= 1">上一处</button>
                  <span class="num text-xs text-[color:var(--color-muted)]">{{ activeMatch + 1 }}/{{ matches.length }}</span>
                  <button type="button" class="btn btn-soft h-7 px-2 text-xs" :disabled="activeMatch >= matches.length - 1" @click="activeMatch += 1">下一处</button>
                </div>
              </div>
              <iframe v-if="previewUrl" class="min-h-0 flex-1 bg-white" :src="frameUrl" title="带证据高亮的源文件预览" />
              <div v-else class="flex min-h-64 flex-1 items-center justify-center p-6 text-center text-sm text-[color:var(--color-muted)]">
                {{ previewLoading ? '正在生成带高亮的源文件预览…' : '选择左侧可预览的证据后查看源文件。' }}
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
let version = 0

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
  () => [props.open, props.item],
  async ([open]) => {
    if (!open) return
    const current = ++version
    rows.value = []
    error.value = ''
    previewError.value = ''
    clearPreview()
    loading.value = true
    await nextTick()
    sheet.value?.focus()
    if (!props.item?.review_item_id) {
      loading.value = false
      return
    }
    try {
      const result = await fetchItemEvidence(props.runId, props.item.review_item_id)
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
  const current = ++version
  activeId.value = row.id
  activeSource.value = row.source_file_name || ''
  previewError.value = ''
  previewLoading.value = true
  clearPreview()
  try {
    const result = await fetchEvidencePreview(props.runId, props.item.review_item_id, row.id)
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

onBeforeUnmount(clearPreview)
</script>