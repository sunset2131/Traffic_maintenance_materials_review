<template>
  <Teleport to="body">
    <Transition name="drawer">
      <div
        v-if="open"
        class="fixed inset-0 z-[75] flex justify-end bg-slate-900/25 backdrop-blur-xs"
        @click.self="close"
        @keydown.esc.stop="close"
      >
        <section
          ref="sheet"
          class="drawer-sheet flex h-full w-full max-w-[1160px] flex-col bg-white shadow-2xl"
          role="dialog"
          aria-modal="true"
          :aria-label="`${item?.item_name || '检查项'}源文件`"
          tabindex="-1"
          @keydown.esc.stop="close"
        >
          <header class="flex items-start justify-between gap-4 border-b border-slate-200/70 bg-slate-50/60 px-5 py-4">
            <div class="min-w-0">
              <p class="text-xs font-semibold text-blue-600">源文件证据追溯</p>
              <h2 class="mt-1 break-words text-lg font-bold text-slate-900">{{ item?.item_name || '未命名检查项' }}</h2>
              <p class="mt-1 text-xs text-slate-500 leading-normal">{{ item?.reason || '暂无审核说明。' }}</p>
              <!-- 轮次用系统全局轮号；记录主键只在提示里标作记录 ID，不冒充轮次。 -->
              <p v-if="runId" class="mt-1 text-[0.7rem] text-slate-400" :title="`记录 ID #${runId}`">检查项所属轮次 {{ itemRoundText }}</p>
            </div>
            <button type="button" class="btn btn-soft h-8.5 w-8.5 shrink-0 p-0 text-slate-400 hover:text-slate-600" aria-label="关闭" @click="close"><X :size="18" /></button>
          </header>

          <div class="grid min-h-0 flex-1 grid-cols-1 overflow-y-auto lg:grid-cols-[minmax(320px,0.95fr)_minmax(0,1.35fr)] lg:overflow-hidden">
            <div class="border-slate-200/70 p-5 lg:min-h-0 lg:overflow-y-auto lg:border-r">
              <h3 class="text-xs font-semibold text-slate-400 uppercase tracking-wider">证据与原句提取</h3>
              <div v-if="loading" class="mt-4 space-y-2">
                <div v-for="n in 3" :key="n" class="loading-pulse h-16 rounded-[var(--radius-ctl)]" />
              </div>
              <p v-else-if="error" role="alert" class="mt-3 rounded-[var(--radius-ctl)] bg-rose-50/80 p-3 text-sm text-rose-700">{{ error }}</p>
              <p v-else-if="!rows.length" class="mt-3 text-sm text-slate-400">该检查项没有保存字段与原文。</p>
              <div v-else class="mt-3 flex flex-col gap-3">
                <article v-for="row in rows" :key="row.id" class="rounded-xl border border-slate-200/80 bg-white p-3.5 shadow-2xs">
                  <div class="flex items-start justify-between gap-2">
                    <h4 class="break-words text-sm font-semibold text-slate-900">{{ row.field_name }}</h4>
                    <span class="shrink-0 text-xs font-medium text-slate-400" :title="row.status || ''">{{ evidenceStatusText(row.status) }}</span>
                  </div>
                  <p v-if="row.value" class="mt-1.5 break-words text-xs leading-5 text-slate-700">
                    <strong class="font-semibold text-slate-900">字段值：</strong>{{ row.value }}
                  </p>
                  <p class="mt-1 break-words text-xs leading-5 text-slate-500">
                    <strong class="font-semibold text-slate-700">来源：</strong>{{ row.source_file_name || '未记录来源文件' }}
                  </p>
                  <p v-if="row.evidence" class="mt-1 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[0.7rem] leading-5 text-slate-400">
                    <span
                      class="rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-500"
                      :title="row.evidence_run_id ? `记录 ID #${row.evidence_run_id}` : ''"
                    >
                      证据来源轮次 {{ sourceRoundText(row) }}
                    </span>
                    <span v-if="row.evidence_run_id">{{ sameAsItemRun(row.evidence_run_id) ? '本轮' : '历史轮次' }}</span>
                    <!-- 旧接口只回主键时明确标成记录 ID，不能当成轮次。 -->
                    <span v-if="!sourceRunNo(row) && row.evidence_run_id">来源记录 ID #{{ row.evidence_run_id }}</span>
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
                    v-if="row.markdown_status === 'available'"
                    type="button"
                    class="btn btn-soft mt-2.5 mr-2 h-7.5 px-3 text-xs text-blue-700"
                    :aria-label="`阅读正文：${row.field_name}`"
                    :aria-pressed="!comparing && readingRow?.id === row.id"
                    @click="openReading(row)"
                  >阅读正文</button>
                  <button
                    v-if="canCompare && row.markdown_status === 'available'"
                    type="button" class="btn btn-soft mt-2.5 mr-2 h-7.5 px-3 text-xs text-blue-700"
                    :aria-label="`对比材料：${row.field_name}`" :aria-pressed="comparing && readingRow?.id === row.id"
                    @click="openReading(row, true)"
                  >对比材料</button>
                  <button
                    v-if="row.status === 'ready'"
                    type="button"
                    class="btn btn-soft mt-2.5 h-7.5 px-3 text-xs"
                    :aria-label="`在源文件中定位：${row.field_name}`"
                    :aria-busy="previewLoading && activeRow?.id === row.id ? 'true' : 'false'"
                    @click="loadPreview(row)"
                  >
                    {{ previewLoading && activeRow?.id === row.id ? '加载中…' : '在源文件中定位' }}
                  </button>
                  <p v-if="row.markdown_status === 'sensitive_source'" class="mt-2 text-xs text-slate-500">账号与口令清单不提供正文下载</p>
                  <p v-else-if="row.markdown_status === 'source_ambiguous'" class="mt-2 text-xs text-slate-500">来源轮次无法唯一核实，正文不可用</p>
                </article>
              </div>
            </div>

            <div ref="previewPane" class="flex h-[68vh] min-h-[360px] flex-col bg-slate-100/70 lg:h-auto lg:min-h-0" :aria-busy="previewLoading ? 'true' : 'false'">
              <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/70 bg-white/80 px-4 py-2.5 backdrop-blur-xs">
                <p class="min-w-0 break-words text-xs font-semibold text-slate-700">{{ previewTitle || '源文件版式预览' }}</p>
                <div v-if="matches.length > 1" class="flex items-center gap-1.5">
                  <button type="button" class="btn btn-soft h-7 px-2 text-xs" aria-label="上一处证据" :disabled="activeMatch <= 0" @click="activeMatch -= 1">上一处</button>
                  <span class="num text-xs text-slate-500 px-1">第 {{ matches[activeMatch]?.page || 1 }} 页 · {{ activeMatch + 1 }}/{{ matches.length }}</span>
                  <button type="button" class="btn btn-soft h-7 px-2 text-xs" aria-label="下一处证据" :disabled="activeMatch >= matches.length - 1" @click="activeMatch += 1">下一处</button>
                </div>
              </div>

              <MaterialComparison
                v-if="readingRow && open && comparing"
                :key="JSON.stringify([runId, itemId(), readingRow.id])"
                :run-id="runId" :item-id="itemId()" :row="readingRow"
              />
              <MarkdownReader
                v-else-if="readingRow && open"
                :key="JSON.stringify([runId, itemId(), readingRow.id])"
                :run-id="runId"
                :item-id="itemId()"
                :row="readingRow"
                @preview="loadPreview(readingRow)"
              />
              <div v-else-if="previewFailure" class="min-h-0 flex-1 overflow-y-auto p-4 sm:p-6" role="alert">
                <div class="mx-auto w-full max-w-xl rounded-[var(--radius-ctl)] border border-rose-200/70 bg-rose-50/80 p-4">
                  <p class="text-sm font-semibold text-rose-800">无法预览该证据</p>
                  <p class="mt-1.5 break-words text-xs leading-5 text-rose-700">{{ previewFailure.message }}</p>
                  <p v-if="previewFailure.hint" class="mt-1.5 break-words text-xs leading-5 text-rose-600">{{ previewFailure.hint }}</p>
                  <p v-if="previewFailure.code || previewFailure.requestId" class="mt-2 flex flex-wrap gap-x-3 gap-y-1 font-mono text-[0.65rem] text-rose-400">
                    <span v-if="previewFailure.code">错误码 {{ previewFailure.code }}</span>
                    <span
                      v-if="previewFailure.requestId && !previewFailure.message.includes(previewFailure.requestId)"
                      class="break-all"
                    >文档服务请求标识 {{ previewFailure.requestId }}</span>
                  </p>
                  <button
                    v-if="previewFailure.retryable && activeRow"
                    type="button"
                    class="btn btn-soft mt-3 h-8 px-3 text-xs"
                    @click="retryPreview"
                  >
                    重试当前证据
                  </button>
                </div>
              </div>
              <div v-else class="flex min-h-0 flex-1 flex-col">
                <p v-if="previewNote" class="shrink-0 border-b border-amber-200/70 bg-amber-50/80 px-4 py-2 text-xs leading-5 text-amber-800" role="status">{{ previewNote }}</p>
                <iframe v-if="previewUrl" class="min-h-0 flex-1 bg-white" :src="frameUrl" title="带证据高亮的源文件预览" />
                <div v-else class="flex min-h-64 flex-1 items-center justify-center p-6 text-center text-sm text-slate-400" role="status">
                  {{ previewLoading ? '正在生成带高亮的源文件预览…' : '选择左侧具备版式的证据，即可在此交互预览与高亮定位。' }}
                </div>
              </div>
            </div>
          </div>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { fetchEvidencePreview, fetchItemEvidence } from '../../api'
import { evidenceStatusText, readBlobErrorInfo, readError } from '../../lib/format'

const MarkdownReader = defineAsyncComponent(() => import('./EvidenceMarkdown.vue'))
const MaterialComparison = defineAsyncComponent(() => import('./MaterialComparison.vue'))
const canCompare = ref(false)
const comparing = ref(false)
const readingRow = ref(null)

const props = defineProps({
  open: { type: Boolean, default: false },
  runId: { type: [Number, String], default: null },
  item: { type: Object, default: null },
})

const emit = defineEmits(['close'])
const sheet = ref(null)
const previewPane = ref(null)
const rows = ref([])
const loading = ref(false)
const error = ref('')
const previewUrl = ref('')
const previewLoading = ref(false)
const previewNote = ref('')
const previewFailure = ref(null)
const matches = ref([])
const activeMatch = ref(0)
const activeRow = ref(null)
const copiedId = ref(null)
// 顶层 run_no 与列表一起赋值、一起清空；缺失时显示「未记录」，不要把主键当成轮次。
const itemRunNo = ref(null)

// 列表与预览各用一条序号：预览请求不能作废列表，列表刷新也不能冒充当前证据。
let rowsSeq = 0
let previewSeq = 0
let rowsController = null
let previewController = null
let restoreFocusTo = null

// 200 但未高亮：PDF 可以打开，只是原句未精确命中或没有文本层。
const PREVIEW_NOTES = {
  evidence_not_found: '源文件已打开；保存的证据原句未在文件中精确命中，因此未添加高亮。',
  scanned_pdf_unsupported: '源文件已打开；PDF 没有可搜索文本层，因此未添加高亮。',
}

const PREVIEW_FAILURE_HINTS = {
  privacy_redacted: { hint: '该版本的服务未开放原文。', retryable: false },
  archive_missing: { hint: '该轮次的原始材料压缩包已不存在，历史原文无法在此预览。', retryable: false },
  source_missing: { hint: '压缩包内找不到保存的原件，可能已被替换或删除。', retryable: false },
  source_ambiguous: { hint: '压缩包内有多份同名文件且无法用原句唯一确定，已停止定位以免展示错误来源。', retryable: false },
  unsupported_format: { hint: '该格式只保留文本证据，可查看左侧的原文摘录。', retryable: false },
  conversion_failed: { hint: '请根据上方原因检查来源文件。已保存的原文摘录仍可查看。', retryable: false },
  processing_timeout: { hint: '请调整来源文件或请管理员检查处理时限，再发起预览。', retryable: false },
  service_unavailable: { hint: '文档服务暂时不可用，恢复后可重试当前证据。', retryable: true },
  service_configuration_error: { hint: '文档服务地址或 Token 配置异常，请联系管理员检查配置。', retryable: false },
  service_response_invalid: { hint: '文档服务返回了无效响应，请联系管理员核对服务版本与请求标识。', retryable: false },
  preview_worker_failed: { hint: '预览工作进程异常结束，请联系管理员排查后重试。', retryable: false },
  evidence_missing: { hint: '该检查项没有已保存的证据，可查看左侧字段与原文摘录。', retryable: false },
  run_missing: { hint: '该审核轮次不存在或已被删除，请刷新报告。', retryable: false },
  item_missing: { hint: '该检查项不存在或不属于该轮次，请刷新报告。', retryable: false },
}

const itemId = () => props.item?.review_item_id ?? null

function sameAsItemRun(value) {
  return Number(value) === Number(props.runId)
}

// 轮次编号只接受正整数；字符串数字可以兼容，主键与域内轮次都不会走到这里。
function positiveRunNo(value) {
  if (typeof value !== 'number' && typeof value !== 'string') return null
  const number = Number(value)
  return Number.isInteger(number) && number > 0 ? number : null
}

function sourceRunNo(row) {
  return positiveRunNo(row?.evidence_run_no)
}

const itemRoundText = computed(() => {
  const runNo = positiveRunNo(itemRunNo.value)
  if (runNo) return `第 ${runNo} 轮`
  return loading.value ? '读取中…' : '未记录'
})

function sourceRoundText(row) {
  const runNo = sourceRunNo(row)
  return runNo ? `第 ${runNo} 轮` : '未记录'
}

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

const previewTitle = computed(() => {
  const row = activeRow.value
  if (!row) return ''
  const source = row.source_file_name || '未记录来源文件'
  const runNo = sourceRunNo(row)
  const run = runNo ? ` · 来源轮次 第 ${runNo} 轮` : ' · 来源轮次未记录'
  // 只有旧接口缺轮次、但记录了来源主键时才追加记录 ID，且保持「记录 ID」的措辞。
  const record = !runNo && row.evidence_run_id ? ` · 记录 ID #${row.evidence_run_id}` : ''
  return `${source}${run}${record}`
})

function close() {
  emit('close')
}

// 窄屏上证据列表和预览是上下排列的：点「定位」后把预览滚到可见处，
// 否则结果可能出现在列表下方很远的位置。已经能看到预览时不打断用户。
function revealPreviewOnNarrowScreen() {
  if (typeof window === 'undefined' || !window.matchMedia?.('(max-width: 1023px)').matches) return
  const pane = previewPane.value
  if (!pane) return
  const rect = pane.getBoundingClientRect()
  if (rect.top >= 0 && rect.top < window.innerHeight * 0.5) return
  pane.scrollIntoView({ block: 'start' })
}

function rememberFocus() {
  const active = typeof document !== 'undefined' ? document.activeElement : null
  if (!(active instanceof HTMLElement)) return
  if (active.tagName === 'BODY' || sheet.value?.contains(active)) return
  restoreFocusTo = active
}

function restoreFocus() {
  const target = restoreFocusTo
  restoreFocusTo = null
  if (!(target instanceof HTMLElement) || !target.isConnected) return
  try {
    target.focus({ preventScroll: true })
  } catch {
    // 触发按钮已不在页面上时无需强行恢复焦点。
  }
}

function isCurrentTarget(runId, targetItemId) {
  return String(props.runId) === String(runId) && targetItemId === itemId()
}

function releasePreviewUrl() {
  if (previewUrl.value) {
    URL.revokeObjectURL(previewUrl.value)
    previewUrl.value = ''
  }
  matches.value = []
  activeMatch.value = 0
}

// 只保留当前证据的状态：切换行/检查项/轮次、关闭和卸载都走同一个清理入口。
function resetPreview() {
  readingRow.value = null
  comparing.value = false
  previewSeq += 1
  previewController?.abort()
  previewController = null
  releasePreviewUrl()
  activeRow.value = null
  previewLoading.value = false
  previewNote.value = ''
  previewFailure.value = null
}

function resetRows() {
  rowsSeq += 1
  rowsController?.abort()
  rowsController = null
  rows.value = []
  canCompare.value = false
  itemRunNo.value = null
  error.value = ''
  loading.value = false
}

function isCurrentPreview(seq, controller, runId, targetItemId, evidenceId) {
  return seq === previewSeq
    && !controller.signal.aborted
    && props.open
    && isCurrentTarget(runId, targetItemId)
    && activeRow.value?.id === evidenceId
}

async function loadRows() {
  const targetRunId = props.runId
  const targetItemId = itemId()
  if (!targetItemId || targetRunId === null || targetRunId === undefined) return
  const seq = ++rowsSeq
  rowsController?.abort()
  const controller = new AbortController()
  rowsController = controller
  rows.value = []
  canCompare.value = false
  itemRunNo.value = null
  error.value = ''
  loading.value = true
  try {
    const result = await fetchItemEvidence(targetRunId, targetItemId, controller.signal)
    if (seq !== rowsSeq || controller.signal.aborted || !isCurrentTarget(targetRunId, targetItemId)) return
    // 归属核验通过后轮次和列表一起赋值：迟到或已取消的响应不会单独刷新轮次。
    canCompare.value = result?.can_compare === true
    itemRunNo.value = positiveRunNo(result?.run_no)
    rows.value = Array.isArray(result?.evidences) ? result.evidences : []
  } catch (err) {
    if (seq !== rowsSeq || controller.signal.aborted) return
    error.value = readError(err, '读取检查项证据失败。')
  } finally {
    if (seq === rowsSeq) loading.value = false
  }
}

async function describePreviewFailure(err) {
  const info = await readBlobErrorInfo(err, '无法生成源文件预览。')
  const serviceRequestId = err?.response?.data?.detail?.request_id
  const meta = PREVIEW_FAILURE_HINTS[info.code] || null
  let message = info.message
  let hint = meta?.hint || ''
  let retryable = Boolean(meta?.retryable)
  if (!info.status) {
    message = '网络异常或请求超时，未能取得源文件预览。'
    hint = '请检查网络后重试当前证据。'
    retryable = true
  } else if (info.status === 429) {
    hint = '平台当前繁忙，请按提示等待后重试当前证据。'
    retryable = true
  } else if (!meta && info.status === 503) {
    hint = '文档服务暂时不可用，恢复后可重试当前证据。'
    retryable = true
  } else if (!meta && info.status >= 500) {
    hint = '服务响应异常，请联系管理员核对服务版本与请求标识。'
    retryable = false
  } else if (!meta && (info.status === 401 || info.status === 403)) {
    hint = '登录状态已失效，请重新登录后再试。'
    retryable = false
  } else if (!meta && info.status === 404) {
    hint = '该轮次、检查项或证据已不存在，请刷新报告后重试。'
    retryable = false
  } else if (!meta) {
    hint = '请稍后重试；持续失败请联系管理员核对报告与材料。'
    retryable = false
  }
  return {
    message,
    hint,
    code: info.code || '',
    requestId: typeof serviceRequestId === 'string' && /^[a-f0-9]{32}$/.test(serviceRequestId) ? serviceRequestId : '',
    retryable,
  }
}

function openReading(row, compare = false) {
  if (!props.open || !row?.id || (readingRow.value?.id === row.id && comparing.value === compare)) return
  resetPreview()
  activeRow.value = row
  comparing.value = compare
  readingRow.value = row
  revealPreviewOnNarrowScreen()
}

async function loadPreview(row) {
  readingRow.value = null
  comparing.value = false
  if (!props.open || !row?.id) return
  // 同一行加载中重复点击不再发请求；按钮保持可用，键盘焦点也就不会丢到 body。
  if (previewLoading.value && activeRow.value?.id === row.id) return
  const targetRunId = props.runId
  const targetItemId = itemId()
  if (!targetItemId) return
  previewController?.abort()
  const seq = ++previewSeq
  const controller = new AbortController()
  previewController = controller
  // 旧 PDF 和匹配点先释放，慢响应回来时不会和上一份证据混在一起。
  releasePreviewUrl()
  activeRow.value = row
  previewLoading.value = true
  previewNote.value = ''
  previewFailure.value = null
  revealPreviewOnNarrowScreen()
  try {
    const result = await fetchEvidencePreview(targetRunId, targetItemId, row.id, controller.signal)
    if (!isCurrentPreview(seq, controller, targetRunId, targetItemId, row.id)) return
    if (result.blob?.type?.split(';')[0].toLowerCase() !== 'application/pdf' || !result.blob.size) {
      previewFailure.value = {
        code: 'service_response_invalid',
        message: '预览接口未返回有效的 PDF 文件。',
        ...PREVIEW_FAILURE_HINTS.service_response_invalid,
      }
      return
    }
    previewUrl.value = URL.createObjectURL(result.blob)
    matches.value = Array.isArray(result.matches) ? result.matches : []
    activeMatch.value = 0
    previewNote.value = PREVIEW_NOTES[result.status] || ''
  } catch (err) {
    if (!isCurrentPreview(seq, controller, targetRunId, targetItemId, row.id)) return
    const failure = await describePreviewFailure(err)
    // 解码 Blob 正文是异步的；期间用户可能已经切走，必须再判定一次。
    if (!isCurrentPreview(seq, controller, targetRunId, targetItemId, row.id)) return
    previewFailure.value = failure
  } finally {
    if (seq === previewSeq) previewLoading.value = false
  }
}

function retryPreview() {
  const row = activeRow.value
  if (row) void loadPreview(row)
}

watch(
  () => [props.open, props.runId, props.item?.review_item_id],
  async ([open]) => {
    resetRows()
    resetPreview()
    if (!open) {
      restoreFocus()
      return
    }
    rememberFocus()
    if (itemId() && props.runId !== null && props.runId !== undefined) void loadRows()
    await nextTick()
    if (!props.open) return
    sheet.value?.focus()
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  resetRows()
  resetPreview()
  restoreFocus()
})
</script>
