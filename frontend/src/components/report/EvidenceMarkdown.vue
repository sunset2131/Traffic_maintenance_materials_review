<template>
  <section class="flex min-h-0 min-w-0 flex-1 flex-col bg-white" aria-label="材料正文" :aria-busy="loading">
    <div class="flex flex-wrap items-center gap-2 border-b border-slate-200 px-4 py-2">
      <button v-if="row.status === 'ready'" type="button" class="btn btn-soft h-8 px-2 text-xs" @click="emit('preview')">
        <FileText :size="14" />原生格式展示
      </button>
      <template v-if="documentData">
        <button v-if="outline.length" type="button" class="btn btn-soft h-8 px-2 text-xs"
          :aria-expanded="outlineOpen" @click="outlineOpen = !outlineOpen"><List :size="14" />目录</button>
        <button type="button" class="btn btn-soft ml-auto h-8 px-2 text-xs text-blue-700" @click="download">
          <Download :size="14" />下载 Markdown
        </button>
        <div class="flex w-full min-w-0 items-center gap-1 text-xs">
          <input v-model="query" class="min-w-0 flex-1 rounded-md border border-slate-200 px-2 py-1.5"
            type="search" maxlength="128" placeholder="在正文中查找" aria-label="在正文中查找"
            @keydown.enter.prevent="move($event.shiftKey ? -1 : 1)" />
          <span v-if="query" class="px-1 tabular-nums text-slate-500" aria-live="polite">
            {{ hits.length ? cursor + 1 : 0 }}/{{ hits.length }}{{ hits.length === 500 ? '+' : '' }}
          </span>
          <button class="btn btn-soft h-7 px-1.5" type="button" :disabled="!hits.length" aria-label="上一个搜索结果" @click="move(-1)"><ChevronUp :size="14" /></button>
          <button class="btn btn-soft h-7 px-1.5" type="button" :disabled="!hits.length" aria-label="下一个搜索结果" @click="move(1)"><ChevronDown :size="14" /></button>
        </div>
      </template>
    </div>
    <ReadingLoading v-if="loading" :label="phase === 'layout' ? '正在排版正文…' : '正在读取正文…'" />
    <div v-else-if="failure" role="alert" class="m-4 rounded-lg bg-amber-50 p-4 text-sm text-amber-950">
      <p>{{ failure }}</p>
      <button v-if="retryable" type="button" class="btn btn-soft mt-3 text-xs" :disabled="delay > 0" @click="load">
        {{ delay ? delay + ' 秒后可重试' : '重试读取' }}
      </button>
    </div>
    <template v-else-if="documentData">
      <nav v-if="outlineOpen" aria-label="正文目录" class="max-h-40 shrink-0 overflow-auto border-b border-slate-200 bg-slate-50 p-2">
        <button v-for="heading in outline" :key="heading.index" type="button"
          class="block w-full truncate rounded px-2 py-1.5 text-left text-xs text-blue-700 hover:bg-blue-50"
          :style="{ paddingLeft: heading.level * 10 + 'px' }" @click="jump(heading.index)">
          {{ documentData.lines[heading.index] }}
        </button>
      </nav>
      <div ref="pane" tabindex="0" class="reader min-h-0 flex-1 overflow-auto px-4 py-4 sm:px-6">
        <p class="mb-4 rounded-lg bg-slate-50 px-3 py-2 text-xs leading-5 text-slate-500">
          正文已重新排版，图表、签章及原句请核对原件。{{ hasWarnings ? '部分内容可能未能提取。' : '' }}
        </p>
        <template v-for="(block, i) in documentData.blocks" :key="i">
          <div v-if="block.type === 'table'" class="my-4 max-w-full overflow-x-auto">
            <table>
              <thead><tr><th v-for="index in block.header" :key="index"><Line :index="index" /></th></tr></thead>
              <tbody>
                <tr v-for="(rowCells, r) in block.rows" :key="r">
                  <td v-for="index in rowCells" :key="index"><Line :index="index" /></td>
                </tr>
              </tbody>
            </table>
          </div>
          <component :is="'h' + block.level" v-else-if="block.type === 'heading'" :data-heading="block.index"
            class="mb-2 mt-5 font-semibold text-slate-900" :class="block.level <= 2 ? 'text-lg' : 'text-base'">
            <Line :index="block.index" />
          </component>
          <p v-else :style="{ paddingLeft: Math.min(block.depth || 0, 8) * 12 + 'px' }" class="mb-2 text-sm leading-7 text-slate-700">
            <span v-if="block.marker" class="mr-2 text-blue-600">{{ block.marker }}</span><Line :index="block.index" />
          </p>
        </template>
      </div>
    </template>
  </section>
</template>

<script setup>
import { computed, h, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { ChevronUp, ChevronDown, Download, FileText, List } from 'lucide-vue-next'
import { fetchSourceMarkdown } from '../../api'
import { readErrorInfo, saveBlob } from '../../lib/format'
import { downloadName, searchReading } from '../../lib/evidenceMarkdown'
import ReadingLoading from './ReadingLoading.vue'

const props = defineProps({ runId: [Number, String], itemId: [Number, String], row: Object })
const emit = defineEmits(['preview'])
const pane = ref(null)
const loading = ref(true)
const phase = ref('request')
const failure = ref('')
const retryable = ref(false)
const delay = ref(0)
const controller = new AbortController()
const documentData = shallowRef(null)
const hasWarnings = ref(false)
const query = ref('')
const cursor = ref(0)
const outlineOpen = ref(false)
const outline = computed(() => documentData.value?.blocks.filter(block => block.type === 'heading') || [])
const hits = computed(() => searchReading(documentData.value?.lines || [], query.value))
const selected = computed(() => hits.value[cursor.value])
let raw = ''
let filename = ''
let worker
let timeout
let timer

function Line({ index }) {
  const text = documentData.value.lines[index]
  const hit = selected.value
  if (hit?.index !== index) return text
  const end = hit.start + query.value.length
  return [text.slice(0, hit.start), h('mark', text.slice(hit.start, end)), text.slice(end)]
}

function move(step) {
  if (hits.value.length) cursor.value = (cursor.value + step + hits.value.length) % hits.value.length
}
watch(query, () => { cursor.value = 0 })
watch(selected, async () => {
  await nextTick()
  pane.value?.querySelector('mark')?.scrollIntoView({ block: 'center', inline: 'nearest' })
})
async function jump(index) {
  outlineOpen.value = false
  await nextTick()
  pane.value?.querySelector('[data-heading="' + index + '"]')?.scrollIntoView({ block: 'start' })
}

function resetReading() {
  documentData.value = null
  hasWarnings.value = false
  query.value = ''
  cursor.value = 0
  outlineOpen.value = false
  raw = ''
  filename = ''
}

function finish(message = '') {
  clearTimeout(timeout)
  worker?.terminate()
  worker = null
  failure.value = message
  if (message) resetReading()
  loading.value = false
  phase.value = 'request'
}

async function load() {
  if (delay.value || controller.signal.aborted) return
  loading.value = true
  phase.value = 'request'
  failure.value = ''
  retryable.value = false
  resetReading()
  const { runId, itemId, row } = props
  try {
    const data = await fetchSourceMarkdown(runId, itemId, row.id, controller.signal)
    if (controller.signal.aborted) return
    if (String(data?.run_id) !== String(runId) || String(data?.item_id) !== String(itemId)
        || data?.evidence_id !== row.id || !data.evidence_run_id || data.evidence_run_id !== row.evidence_run_id
        || typeof data.markdown !== 'string' || !data.markdown.trim()) {
      finish('无法核对正文与证据来源，请刷新报告。')
      return
    }
    raw = data.markdown
    filename = downloadName(data.file_name)
    hasWarnings.value = Boolean(data.warnings?.length)
    worker = new Worker(new URL('../../lib/evidenceMarkdown.worker.js', import.meta.url), { type: 'module' })
    worker.onmessage = ({ data: result }) => {
      if (controller.signal.aborted) return
      if (!result.error) documentData.value = result
      finish(result.error)
    }
    worker.onerror = () => finish('正文排版失败，请查看源文件。')
    phase.value = 'layout'
    timeout = setTimeout(() => finish('正文排版超时，请查看源文件。'), 8000)
    worker.postMessage(raw)
  } catch (error) {
    if (controller.signal.aborted) return
    const info = readErrorInfo(error, '读取正文失败')
    retryable.value = info.status === 429 || (info.status === 503 && info.code !== 'service_configuration_error')
      || info.status === 504 || error.code === 'ERR_NETWORK' || error.code === 'ECONNABORTED'
    if (retryable.value && info.retryAfter) {
      delay.value = Math.ceil(info.retryAfter)
      timer = setInterval(() => { if (--delay.value <= 0) clearInterval(timer) }, 1000)
    }
    const message = info.code ? info.message : '暂时无法读取正文，请稍后再试。'
    finish([message, info.code, info.requestId, error.response?.data?.detail?.request_id].filter(Boolean).join(' · '))
  }
}

function download() {
  if (raw && documentData.value) saveBlob(new Blob([raw], { type: 'text/markdown;charset=utf-8' }), filename)
}
onMounted(load)
onBeforeUnmount(() => {
  controller.abort()
  clearTimeout(timeout)
  clearInterval(timer)
  worker?.terminate()
  raw = ''
  documentData.value = null
})
</script>

<style scoped>
.reader { overflow-wrap: anywhere; white-space: pre-wrap; }
.reader table { border-collapse: collapse; font-size: 13px; text-align: left; white-space: normal; }
.reader th, .reader td { min-width: 5rem; max-width: 24rem; padding: 7px 10px; border: 1px solid #dbe3ed; vertical-align: top; }
.reader th { background: #f1f5f9; color: #334155; }
.reader tr:nth-child(even) { background: #f8fafc; }
</style>
