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
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="inline-flex rounded-lg border border-slate-200/80 bg-slate-50 p-0.5" role="tablist" aria-label="材料列表">
                  <button
                    id="source-tab-evidence"
                    type="button"
                    role="tab"
                    class="rounded-md px-3 py-1.5 text-xs font-semibold transition-colors"
                    :class="listMode === 'evidence' ? 'bg-white text-blue-700 shadow-2xs' : 'text-slate-500 hover:text-slate-700'"
                    :aria-selected="listMode === 'evidence' ? 'true' : 'false'"
                    aria-controls="source-panel-evidence"
                    @click="switchList('evidence')"
                  >审核证据</button>
                  <button
                    id="source-tab-materials"
                    type="button"
                    role="tab"
                    class="rounded-md px-3 py-1.5 text-xs font-semibold transition-colors"
                    :class="listMode === 'materials' ? 'bg-white text-blue-700 shadow-2xs' : 'text-slate-500 hover:text-slate-700'"
                    :aria-selected="listMode === 'materials' ? 'true' : 'false'"
                    aria-controls="source-panel-materials"
                    @click="switchList('materials')"
                  >全部材料</button>
                </div>
              </div>

              <p v-if="autoNote" class="mt-3 rounded-lg border border-amber-200/70 bg-amber-50/80 px-3 py-2 text-xs leading-5 text-amber-800" role="status">{{ autoNote }}</p>

              <section
                v-show="listMode === 'evidence'"
                id="source-panel-evidence"
                role="tabpanel"
                aria-labelledby="source-tab-evidence"
                class="mt-4"
              >
                <div class="flex items-center justify-between gap-2">
                  <h3 class="text-xs font-semibold text-slate-400 uppercase tracking-wider">证据与原句提取</h3>
                  <span v-if="evidenceLoaded && rows.length" class="text-[0.68rem] text-slate-400">{{ rows.length }} 条</span>
                </div>
                <div v-if="evidenceLoading" class="mt-4 space-y-2" role="status" aria-live="polite">
                  <p class="text-xs text-slate-400">正在读取审核证据…</p>
                  <div v-for="n in 3" :key="n" class="loading-pulse h-16 rounded-[var(--radius-ctl)]" />
                </div>
                <div v-else-if="evidenceError" class="mt-3 rounded-[var(--radius-ctl)] bg-rose-50/80 p-3 text-sm text-rose-700" role="alert">
                  <p>{{ evidenceError }}</p>
                  <button type="button" class="btn btn-soft mt-2.5 h-7.5 px-3 text-xs" @click="retryEvidence">重试读取证据</button>
                </div>
                <p v-else-if="!rows.length" class="mt-3 text-sm text-slate-400">该检查项没有保存字段与原文。</p>
                <div v-else class="mt-3 flex flex-col gap-3">
                  <article
                    v-for="row in rows"
                    :key="`evidence-${row.id}`"
                    :class="{ 'source-active': activeKind === 'evidence' && activeRow?.id === row.id }"
                    class="rounded-xl border border-slate-200/80 bg-white p-3.5 shadow-2xs"
                    :data-source-id="row.id"
                  >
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
                    <div class="mt-2.5 rounded-lg bg-slate-50/80 px-3 py-2">
                      <div class="flex items-center justify-between">
                        <p class="text-[0.62rem] font-semibold text-slate-400">原文摘录</p>
                        <button
                          v-if="row.evidence"
                          type="button"
                          class="text-[0.65rem] text-blue-600 hover:text-blue-800"
                          @click="copyText(row.evidence, `evidence-${row.id}`)"
                        >
                          {{ copiedId === `evidence-${row.id}` ? '已复制' : '复制原文' }}
                        </button>
                      </div>
                      <blockquote class="mt-1 whitespace-pre-wrap break-words text-xs leading-5 text-slate-700">{{ row.evidence }}</blockquote>
                    </div>
                    <div class="mt-2.5 flex flex-wrap items-center gap-2">
                      <button
                        v-if="nativeAvailable(row)"
                        type="button"
                        class="btn btn-soft h-7.5 px-3 text-xs"
                        :aria-label="`原生格式展示：${row.field_name}`"
                        :aria-pressed="viewMode === 'native' && activeRow?.id === row.id"
                        :aria-busy="previewLoading && viewMode === 'native' && activeRow?.id === row.id ? 'true' : 'false'"
                        @click="selectNative(row, 'evidence')"
                      >
                        {{ previewLoading && viewMode === 'native' && activeRow?.id === row.id ? '加载中…' : '原生格式展示' }}
                      </button>
                      <button
                        v-if="markdownAvailable(row)"
                        type="button"
                        class="btn btn-soft h-7.5 px-3 text-xs text-blue-700"
                        :aria-label="`md 格式展示：${row.field_name}`"
                        :aria-pressed="viewMode === 'markdown' && activeRow?.id === row.id"
                        @click="openReading(row, 'evidence')"
                      >md 格式展示</button>
                      <button
                        v-if="rowCanCompare(row, 'evidence')"
                        type="button"
                        class="btn btn-soft h-7.5 px-3 text-xs text-blue-700"
                        :aria-label="`对比材料：${row.field_name}`"
                        :aria-pressed="viewMode === 'comparison' && activeRow?.id === row.id"
                        @click="openReading(row, 'evidence', true)"
                      >对比材料</button>
                    </div>
                    <p v-if="row.markdown_status === 'sensitive_source'" class="mt-2 text-xs text-slate-500">账号与口令清单不提供正文下载</p>
                    <p v-else-if="row.markdown_status === 'source_ambiguous'" class="mt-2 text-xs text-slate-500">来源轮次无法唯一核实，正文不可用</p>
                  </article>
                </div>
              </section>

              <section
                v-show="listMode === 'materials'"
                id="source-panel-materials"
                role="tabpanel"
                aria-labelledby="source-tab-materials"
                class="mt-4"
              >
                <div class="flex items-center justify-between gap-2">
                  <h3 class="text-xs font-semibold text-slate-400 uppercase tracking-wider">本检查项全部材料</h3>
                  <span v-if="materialsLoaded && materials.length" class="text-[0.68rem] text-slate-400">{{ materials.length }} 份</span>
                </div>
                <p class="mt-1 text-[0.68rem] leading-4 text-slate-400">含未引用及不可预览附件，按完整相对路径区分同名文件。</p>
                <div v-if="materialsLoading" class="mt-3 space-y-2" role="status" aria-live="polite">
                  <p class="text-xs text-slate-400">正在读取全部材料…</p>
                  <div v-for="n in 4" :key="n" class="loading-pulse h-20 rounded-[var(--radius-ctl)]" />
                </div>
                <div v-else-if="materialsError" class="mt-3 rounded-[var(--radius-ctl)] bg-rose-50/80 p-3 text-sm text-rose-700" role="alert">
                  <p>{{ materialsError }}</p>
                  <button type="button" class="btn btn-soft mt-2.5 h-7.5 px-3 text-xs" @click="retryMaterials">重试读取材料</button>
                </div>
                <p v-else-if="!materials.length" class="mt-3 text-sm text-slate-400">本检查项目录下没有可用材料。</p>
                <div v-else class="mt-3 flex flex-col gap-3">
                  <article
                    v-for="row in materials"
                    :key="`material-${row.id}`"
                    :class="{ 'source-active': activeKind === 'material' && activeRow?.id === row.id }"
                    class="rounded-xl border border-slate-200/80 bg-white p-3.5 shadow-2xs"
                    :data-source-id="row.id"
                  >
                    <div class="flex items-start justify-between gap-2">
                      <div class="min-w-0">
                        <h4 class="break-words text-sm font-semibold text-slate-900">{{ row.file_name || '未命名材料' }}</h4>
                        <p class="mt-0.5 break-all font-mono text-[0.65rem] leading-4 text-slate-400" :title="row.path">{{ row.path }}</p>
                      </div>
                      <span class="shrink-0 text-xs font-medium text-slate-400" :title="row.status || ''">{{ materialStatusText(row.status) }}</span>
                    </div>
                    <p class="mt-1.5 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[0.7rem] leading-5 text-slate-400">
                      <span class="rounded px-1.5 py-0.5 font-medium" :class="referencedTone(row)">{{ referencedText(row) }}</span>
                      <span v-if="row.inherited" class="rounded bg-blue-50 px-1.5 py-0.5 font-medium text-blue-700">{{ inheritedText(row) }}</span>
                      <span class="rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-500" :title="row.evidence_run_id ? `记录 ID #${row.evidence_run_id}` : ''">
                        来源轮次 {{ sourceRoundText(row) }}
                      </span>
                      <span v-if="parseStatusText(row.parse_status)" class="rounded px-1.5 py-0.5 font-medium"
                        :class="row.parse_status === 'unknown' ? 'text-slate-500' : 'bg-amber-50 text-amber-700'">{{ parseStatusText(row.parse_status) }}</span>
                    </p>
                    <p v-for="note in materialNotes(row)" :key="note" class="mt-1.5 text-xs leading-5 text-slate-500">{{ note }}</p>
                    <div class="mt-2.5 flex flex-wrap items-center gap-2">
                      <button
                        v-if="nativeAvailable(row)"
                        type="button"
                        class="btn btn-soft h-7.5 px-3 text-xs"
                        :aria-label="`原生格式展示：${row.path || row.file_name}`"
                        :aria-pressed="viewMode === 'native' && activeRow?.id === row.id"
                        :aria-busy="previewLoading && viewMode === 'native' && activeRow?.id === row.id ? 'true' : 'false'"
                        @click="selectNative(row, 'material')"
                      >
                        {{ previewLoading && viewMode === 'native' && activeRow?.id === row.id ? '加载中…' : '原生格式展示' }}
                      </button>
                      <button
                        v-if="markdownAvailable(row)"
                        type="button"
                        class="btn btn-soft h-7.5 px-3 text-xs text-blue-700"
                        :aria-label="`md 格式展示：${row.path || row.file_name}`"
                        :aria-pressed="viewMode === 'markdown' && activeRow?.id === row.id"
                        @click="openReading(row, 'material')"
                      >md 格式展示</button>
                      <button
                        v-if="rowCanCompare(row, 'material')"
                        type="button"
                        class="btn btn-soft h-7.5 px-3 text-xs text-blue-700"
                        :aria-label="`对比材料：${row.path || row.file_name}`"
                        :aria-pressed="viewMode === 'comparison' && activeRow?.id === row.id"
                        @click="openReading(row, 'material', true)"
                      >对比材料</button>
                    </div>
                  </article>
                </div>
              </section>
            </div>

            <div ref="previewPane" class="flex h-[68vh] min-h-[360px] flex-col bg-slate-100/70 lg:h-auto lg:min-h-0" :aria-busy="previewLoading ? 'true' : 'false'">
              <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/70 bg-white/80 px-4 py-2.5 backdrop-blur-xs">
                <p class="min-w-0 break-words text-xs font-semibold text-slate-700">{{ previewTitle || '源文件预览' }}</p>
                <div v-if="matches.length > 1" class="flex items-center gap-1.5">
                  <button type="button" class="btn btn-soft h-7 px-2 text-xs" aria-label="上一处证据" :disabled="activeMatch <= 0" @click="activeMatch -= 1">上一处</button>
                  <span class="num text-xs text-slate-500 px-1">第 {{ matches[activeMatch]?.page || 1 }} 页 · {{ activeMatch + 1 }}/{{ matches.length }}</span>
                  <button type="button" class="btn btn-soft h-7 px-2 text-xs" aria-label="下一处证据" :disabled="activeMatch >= matches.length - 1" @click="activeMatch += 1">下一处</button>
                </div>
              </div>

              <MaterialComparison
                v-if="readingRow && open && viewMode === 'comparison'"
                :key="JSON.stringify([runId, itemId(), activeKind, readingRow.id])"
                :run-id="runId" :item-id="itemId()" :row="readingRow"
              />
              <MarkdownReader
                v-else-if="readingRow && open"
                :key="JSON.stringify([runId, itemId(), activeKind, readingRow.id])"
                :run-id="runId"
                :item-id="itemId()"
                :row="readingRow"
                @preview="selectNative(readingRow, activeKind)"
              />
              <div v-else-if="previewFailure" class="min-h-0 flex-1 overflow-y-auto p-4 sm:p-6" role="alert">
                <div class="mx-auto w-full max-w-xl rounded-[var(--radius-ctl)] border border-rose-200/70 bg-rose-50/80 p-4">
                  <p class="text-sm font-semibold text-rose-800">{{ previewFailure.title }}</p>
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
                    {{ retryLabel }}
                  </button>
                </div>
              </div>
              <div v-else class="flex min-h-0 flex-1 flex-col">
                <p v-if="previewNote" class="shrink-0 border-b border-amber-200/70 bg-amber-50/80 px-4 py-2 text-xs leading-5 text-amber-800" role="status">{{ previewNote }}</p>
                <iframe v-if="previewUrl" class="min-h-0 flex-1 bg-white" :src="frameUrl" title="带证据高亮的源文件预览" />
                <div v-else class="flex min-h-64 flex-1 items-center justify-center p-6 text-center text-sm text-slate-400" role="status" aria-live="polite">
                  <div v-if="previewLoading" class="flex flex-col items-center gap-3">
                    <LoaderCircle class="text-blue-600 motion-safe:animate-spin" :size="22" aria-hidden="true" />
                    <span>正在生成原生格式预览…</span>
                  </div>
                  <span v-else>{{ emptyPreviewHint }}</span>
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
import { LoaderCircle, X } from 'lucide-vue-next'
import { fetchItemEvidence, fetchItemMaterials, fetchSourcePreview } from '../../api'
import { evidenceStatusText, readBlobErrorInfo, readError } from '../../lib/format'
import MarkdownReader from './MarkdownReaderHost.vue'

const MaterialComparison = defineAsyncComponent(() => import('./MaterialComparison.vue'))

const props = defineProps({
  open: { type: Boolean, default: false },
  runId: { type: [Number, String], default: null },
  item: { type: Object, default: null },
})

const emit = defineEmits(['close'])
const sheet = ref(null)
const previewPane = ref(null)
const rows = ref([])
const materials = ref([])
const listMode = ref('evidence')
const evidenceLoading = ref(false)
const evidenceLoaded = ref(false)
const evidenceError = ref('')
const materialsLoading = ref(false)
const materialsLoaded = ref(false)
const materialsError = ref('')
const autoNote = ref('')
const previewUrl = ref('')
const previewLoading = ref(false)
const previewNote = ref('')
const previewFailure = ref(null)
const matches = ref([])
const activeMatch = ref(0)
const activeRow = ref(null)
const activeKind = ref('evidence')
const viewMode = ref('')
const readingRow = ref(null)
const copiedId = ref(null)
// 顶层 run_no 与列表一起赋值、一起清空；缺失时显示「未记录」，不要把主键当成轮次。
const itemRunNo = ref(null)
const canCompare = ref(false)

// 列表、预览和自动选择各用一条序号：列表刷新不作废预览，用户操作能作废尚未完成的自动选择。
let evidenceSeq = 0
let materialsSeq = 0
let previewSeq = 0
let interactionSeq = 0
let evidenceController = null
let materialsController = null
let materialsTask = null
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
  sensitive_source: { hint: '敏感材料不开放新增预览与导出。', retryable: false },
  document_limit_exceeded: { hint: '材料超出文档处理限制，无法在此预览。', retryable: false },
  conversion_failed: { hint: '请根据上方原因检查来源文件。已保存的原文摘录仍可查看。', retryable: false },
  processing_timeout: { hint: '请调整来源文件或请管理员检查处理时限，再发起预览。', retryable: false },
  service_unavailable: { hint: '文档服务暂时不可用，恢复后可重试当前材料。', retryable: true },
  service_configuration_error: { hint: '文档服务地址或 Token 配置异常，请联系管理员检查配置。', retryable: false },
  service_response_invalid: { hint: '文档服务返回了无效响应，请联系管理员核对服务版本与请求标识。', retryable: false },
  preview_worker_failed: { hint: '预览工作进程异常结束，请联系管理员排查后重试。', retryable: false },
  evidence_missing: { hint: '该检查项没有已保存的证据，可查看左侧字段与原文摘录。', retryable: false },
  material_missing: { hint: '该材料已不在当前清单中，请刷新报告后重试。', retryable: false },
  run_missing: { hint: '该审核轮次不存在或已被删除，请刷新报告。', retryable: false },
  item_missing: { hint: '该检查项不存在或不属于该轮次，请刷新报告。', retryable: false },
}

const MATERIAL_STATUS = {
  ready: '原生可预览',
  unsupported_format: '不支持原生预览',
  sensitive_source: '敏感材料',
  document_limit_exceeded: '超出文档限制',
  source_missing: '来源缺失',
}

const PARSE_STATUS = {
  unknown: '没有可核实的解析记录',
  error: '解析失败',
  warning: '解析告警',
}

const itemId = () => props.item?.review_item_id ?? null

function positiveRunNo(value) {
  if (typeof value !== 'number' && typeof value !== 'string') return null
  const number = Number(value)
  return Number.isInteger(number) && number > 0 ? number : null
}

function sourceRunNo(row) {
  return positiveRunNo(row?.evidence_run_no)
}

function sameAsItemRun(value) {
  return Number(value) === Number(props.runId)
}

const itemRoundText = computed(() => {
  const runNo = positiveRunNo(itemRunNo.value)
  if (runNo) return `第 ${runNo} 轮`
  return evidenceLoading.value || materialsLoading.value ? '读取中…' : '未记录'
})

function sourceRoundText(row) {
  const runNo = sourceRunNo(row)
  return runNo ? `第 ${runNo} 轮` : '未记录'
}

function inheritedText(row) {
  const runNo = sourceRunNo(row)
  return runNo ? `沿用第 ${runNo} 轮` : '沿用历史轮次（未记录）'
}

function nativeAvailable(row) {
  return row?.status === 'ready'
}

function markdownAvailable(row) {
  // 敏感材料即使后端误标 available 也不开放新增正文读取。
  return row?.status !== 'sensitive_source' && row?.markdown_status === 'available'
}

function rowCanCompare(row, kind) {
  if (!markdownAvailable(row)) return false
  return kind === 'material' ? row?.can_compare === true : canCompare.value
}

function materialStatusText(status) {
  return MATERIAL_STATUS[status] || status || '状态未知'
}

function parseStatusText(status) {
  return PARSE_STATUS[status] || ''
}

function referencedText(row) {
  if (row?.referenced === true) return '已引用'
  if (row?.referenced === false) return '未引用'
  return '引用状态无法确认'
}

function referencedTone(row) {
  if (row?.referenced === true) return 'bg-emerald-50 text-emerald-700'
  if (row?.referenced === false) return 'bg-slate-100 text-slate-500'
  return 'bg-amber-50 text-amber-700'
}

function materialNotes(row) {
  const notes = []
  const push = (value) => { if (value && !notes.includes(value)) notes.push(value) }
  if (row?.status === 'sensitive_source' || row?.markdown_status === 'sensitive_source') return ['账号或口令文件不提供预览和下载。']
  if (row?.status === 'document_limit_exceeded') push('材料超出文档处理限制。')
  if (row?.status === 'source_missing' || row?.markdown_status === 'source_missing') push('压缩包内找不到该材料。')
  if (row?.parse_status === 'unsupported') return ['该格式暂不支持预览和正文阅读。']
  if (row?.markdown_status === 'disabled') push('正文导出当前未开启。')
  if (row?.markdown_status === 'source_ambiguous') push('来源轮次无法唯一核实，正文不可用。')
  if (row?.markdown_status === 'evidence_missing') push('没有可导出的原句，正文不可用。')
  if (row?.parse_status === 'error') push('该来源轮次有解析失败记录，正文可能不可用。')
  if (row?.parse_status === 'warning') push('该来源轮次解析有告警，正文可能不完整。')
  const explainedMarkdown = new Set(['available', 'unsupported_format', 'sensitive_source', 'disabled', 'source_ambiguous', 'source_missing', 'evidence_missing'])
  if (row?.markdown_status && !explainedMarkdown.has(row.markdown_status)) push('md 格式暂不可用。')
  return notes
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

function previewFileName(row) {
  if (!row) return ''
  return activeKind.value === 'material' ? (row.path || row.file_name || '未命名材料') : (row.source_file_name || '未记录来源文件')
}

const previewTitle = computed(() => {
  const row = activeRow.value
  if (!row) return ''
  const runNo = sourceRunNo(row)
  const run = runNo ? ` · 来源轮次 第 ${runNo} 轮` : ' · 来源轮次未记录'
  // 只有旧接口缺轮次、但记录了来源主键时才追加记录 ID，且保持「记录 ID」的措辞。
  const record = !runNo && row.evidence_run_id ? ` · 记录 ID #${row.evidence_run_id}` : ''
  return `${previewFileName(row)}${run}${record}`
})

const previewFailureTitle = computed(() => activeKind.value === 'material' ? '无法预览该材料' : '无法预览该证据')
const retryLabel = computed(() => activeKind.value === 'material' ? '重试当前材料' : '重试当前证据')
const emptyPreviewHint = computed(() => {
  if (listMode.value === 'materials') return '选择左侧材料，即可在此展示原生格式或 md 格式。'
  return '选择左侧具备原生格式的证据，即可在此交互预览与高亮定位。'
})

function close() {
  emit('close')
}

// 窄屏上列表和预览是上下排列的：手动点击后把预览滚到可见处。
// 自动选择、打开抽屉和切换页签都不滚动，避免窄屏用户还没看清列表就被带走。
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

function isCurrentOpen(token) {
  return token === interactionSeq && props.open && itemId() && props.runId !== null && props.runId !== undefined
}

// 用户操作一旦发生，之前挂起的自动选择链就整体失效。
function beginUserAction() {
  interactionSeq += 1
  autoNote.value = ''
  return interactionSeq
}

function releasePreviewUrl() {
  if (previewUrl.value) {
    URL.revokeObjectURL(previewUrl.value)
    previewUrl.value = ''
  }
  matches.value = []
  activeMatch.value = 0
}

// 只保留当前来源的状态：切换来源/检查项/轮次、切页签、关闭和卸载都走同一个清理入口。
function resetPreview() {
  readingRow.value = null
  viewMode.value = ''
  previewSeq += 1
  previewController?.abort()
  previewController = null
  releasePreviewUrl()
  activeRow.value = null
  activeKind.value = 'evidence'
  previewLoading.value = false
  previewNote.value = ''
  previewFailure.value = null
}

function resetEvidence() {
  evidenceSeq += 1
  evidenceController?.abort()
  evidenceController = null
  rows.value = []
  canCompare.value = false
  evidenceError.value = ''
  evidenceLoading.value = false
  evidenceLoaded.value = false
  if (listMode.value === 'evidence') itemRunNo.value = null
}

function resetMaterials() {
  materialsSeq += 1
  materialsController?.abort()
  materialsController = null
  materialsTask = null
  materials.value = []
  materialsError.value = ''
  materialsLoading.value = false
  materialsLoaded.value = false
  if (listMode.value === 'materials') itemRunNo.value = null
}

function resetAll() {
  resetEvidence()
  resetMaterials()
  resetPreview()
  listMode.value = 'evidence'
  autoNote.value = ''
  itemRunNo.value = null
  copiedId.value = null
}

function isCurrentPreview(seq, controller, runId, targetItemId, sourceId, kind, mode) {
  return seq === previewSeq
    && !controller.signal.aborted
    && props.open
    && isCurrentTarget(runId, targetItemId)
    && activeRow.value?.id === sourceId
    && activeKind.value === kind
    && viewMode.value === mode
}

async function loadEvidence(token = interactionSeq) {
  const targetRunId = props.runId
  const targetItemId = itemId()
  if (!targetItemId || targetRunId === null || targetRunId === undefined) return
  if (evidenceLoading.value) return
  const seq = ++evidenceSeq
  evidenceController?.abort()
  const controller = new AbortController()
  evidenceController = controller
  rows.value = []
  canCompare.value = false
  evidenceError.value = ''
  evidenceLoaded.value = false
  if (listMode.value === 'evidence') itemRunNo.value = null
  evidenceLoading.value = true
  try {
    const result = await fetchItemEvidence(targetRunId, targetItemId, controller.signal)
    if (seq !== evidenceSeq || controller.signal.aborted || !isCurrentTarget(targetRunId, targetItemId) || !props.open) return
    // 归属核验通过后轮次和列表一起赋值：迟到或已取消的响应不会单独刷新轮次。
    canCompare.value = result?.can_compare === true
    // 材料清单可能先返回并已补上轮次；旧接口缺少 run_no 时不要把它清空。
    itemRunNo.value = positiveRunNo(result?.run_no) ?? itemRunNo.value
    rows.value = Array.isArray(result?.evidences) ? result.evidences : []
    evidenceLoaded.value = true
    void autoSelectFirstNative(token)
  } catch (err) {
    if (seq !== evidenceSeq || controller.signal.aborted) return
    evidenceError.value = readError(err, '读取检查项证据失败。')
  } finally {
    if (seq === evidenceSeq) evidenceLoading.value = false
  }
}

function loadMaterials(token = interactionSeq) {
  if (materialsTask) return materialsTask
  const targetRunId = props.runId
  const targetItemId = itemId()
  if (!targetItemId || targetRunId === null || targetRunId === undefined) return Promise.resolve(null)
  const seq = ++materialsSeq
  materialsController?.abort()
  const controller = new AbortController()
  materialsController = controller
  materials.value = []
  materialsError.value = ''
  materialsLoaded.value = false
  if (listMode.value === 'materials') itemRunNo.value = null
  materialsLoading.value = true
  const task = (async () => {
    try {
      const result = await fetchItemMaterials(targetRunId, targetItemId, controller.signal)
      if (seq !== materialsSeq || controller.signal.aborted || !isCurrentTarget(targetRunId, targetItemId) || !props.open) return null
      itemRunNo.value = positiveRunNo(result?.run_no) ?? itemRunNo.value
      materials.value = Array.isArray(result?.materials) ? result.materials : []
      materialsLoaded.value = true
      return result
    } catch (err) {
      if (seq !== materialsSeq || controller.signal.aborted) return null
      materialsError.value = readError(err, '读取本检查项全部材料失败。')
      return null
    } finally {
      if (seq === materialsSeq) materialsLoading.value = false
    }
  })()
  materialsTask = task
  // 在赋值之后再清理，避免同步异常时把已经结束的 Promise 永久留在缓存里。
  task.then(() => { if (materialsTask === task) materialsTask = null })
  return task
}

// 每次打开抽屉只自动选择一次：先证据，证据没有原生候选才查全部材料。
// 不回退到 Markdown；自动预览失败也只留给用户手动重试。
async function autoSelectFirstNative(token) {
  if (!isCurrentOpen(token)) return
  const evidence = rows.value.find(nativeAvailable)
  if (evidence) {
    await loadPreview(evidence, 'evidence', { auto: true, token })
    return
  }
  if (!materialsLoaded.value && !materialsLoading.value) {
    autoNote.value = '审核证据没有可原生预览的材料，正在检查本检查项全部材料…'
  }
  const result = await loadMaterials(token)
  if (!isCurrentOpen(token)) return
  if (!result) {
    if (materialsError.value) autoNote.value = '全部材料清单读取失败，可在「全部材料」中重试。'
    return
  }
  const material = materials.value.find(nativeAvailable)
  if (!material) {
    if (!rows.value.some(markdownAvailable) && materials.value.length) listMode.value = 'materials'
    autoNote.value = rows.value.some(markdownAvailable) || materials.value.some(markdownAvailable)
      ? '没有可原生预览的材料，可手动选择 md 格式展示。'
      : '本检查项暂无可预览的材料。'
    return
  }
  autoNote.value = ''
  listMode.value = 'materials'
  await loadPreview(material, 'material', { auto: true, token })
}

function switchList(next) {
  if (next === listMode.value || (next !== 'evidence' && next !== 'materials')) return
  beginUserAction()
  resetPreview()
  listMode.value = next
  if (next === 'materials') {
    if (!materialsLoaded.value && !materialsLoading.value) void loadMaterials()
  } else if (!evidenceLoaded.value && !evidenceLoading.value) {
    void loadEvidence()
  }
}

function retryEvidence() {
  beginUserAction()
  resetPreview()
  void loadEvidence()
}

function retryMaterials() {
  beginUserAction()
  resetPreview()
  if (materialsTask) return
  void loadMaterials()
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
    hint = '请检查网络后重试当前材料。'
    retryable = true
  } else if (info.status === 429) {
    hint = '平台当前繁忙，请按提示等待后重试当前材料。'
    retryable = true
  } else if (!meta && info.status === 503) {
    hint = '文档服务暂时不可用，恢复后可重试当前材料。'
    retryable = true
  } else if (!meta && info.status >= 500) {
    hint = '服务响应异常，请联系管理员核对服务版本与请求标识。'
    retryable = false
  } else if (!meta && (info.status === 401 || info.status === 403)) {
    hint = '登录状态已失效，请重新登录后再试。'
    retryable = false
  } else if (!meta && info.status === 404) {
    hint = '该轮次、检查项或材料已不存在，请刷新报告后重试。'
    retryable = false
  } else if (!meta) {
    hint = '请稍后重试；持续失败请联系管理员核对报告与材料。'
    retryable = false
  }
  return {
    title: previewFailureTitle.value,
    message,
    hint,
    code: info.code || '',
    requestId: typeof serviceRequestId === 'string' && /^[a-f0-9]{32}$/.test(serviceRequestId) ? serviceRequestId : '',
    retryable,
  }
}

function openReading(row, kind, compare = false) {
  const mode = compare ? 'comparison' : 'markdown'
  if (!props.open || !row?.id || (readingRow.value?.id === row.id && activeKind.value === kind && viewMode.value === mode)) return
  beginUserAction()
  resetPreview()
  activeRow.value = row
  activeKind.value = kind
  viewMode.value = mode
  readingRow.value = row
  revealPreviewOnNarrowScreen()
}

function selectNative(row, kind) {
  if (!props.open || !row?.id || !nativeAvailable(row)) return
  beginUserAction()
  void loadPreview(row, kind, { auto: false, token: interactionSeq, reveal: true })
}

async function loadPreview(row, kind, { auto = false, token = interactionSeq, reveal = !auto } = {}) {
  if (!props.open || !row?.id || !nativeAvailable(row) || !itemId()) return
  if (auto && !isCurrentOpen(token)) return
  // 在窄屏上，点击已自动打开的材料只需滚到预览区。
  if ((previewLoading.value || previewUrl.value) && activeRow.value?.id === row.id && activeKind.value === kind && viewMode.value === 'native') {
    if (reveal) revealPreviewOnNarrowScreen()
    return
  }
  resetPreview()
  const targetRunId = props.runId
  const targetItemId = itemId()
  const seq = ++previewSeq
  previewController?.abort()
  const controller = new AbortController()
  previewController = controller
  activeRow.value = row
  activeKind.value = kind
  viewMode.value = 'native'
  previewLoading.value = true
  previewFailure.value = null
  if (reveal) revealPreviewOnNarrowScreen()
  try {
    const result = await fetchSourcePreview(targetRunId, targetItemId, row.id, controller.signal)
    if (!isCurrentPreview(seq, controller, targetRunId, targetItemId, row.id, kind, 'native')) return
    if (result.blob?.type?.split(';')[0].toLowerCase() !== 'application/pdf' || !result.blob.size) {
      previewFailure.value = {
        title: previewFailureTitle.value,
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
    if (!isCurrentPreview(seq, controller, targetRunId, targetItemId, row.id, kind, 'native')) return
    const failure = await describePreviewFailure(err)
    // 解码 Blob 正文是异步的；期间用户可能已经切走，必须再判定一次。
    if (!isCurrentPreview(seq, controller, targetRunId, targetItemId, row.id, kind, 'native')) return
    previewFailure.value = failure
  } finally {
    if (seq === previewSeq) previewLoading.value = false
  }
}

function retryPreview() {
  const row = activeRow.value
  if (row) void loadPreview(row, activeKind.value, { auto: false, token: interactionSeq, reveal: true })
}

watch(
  () => [props.open, props.runId, props.item?.review_item_id],
  async ([open]) => {
    beginUserAction()
    resetAll()
    if (!open) {
      restoreFocus()
      return
    }
    rememberFocus()
    if (itemId() && props.runId !== null && props.runId !== undefined) void loadEvidence(interactionSeq)
    await nextTick()
    if (!props.open) return
    sheet.value?.focus()
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  interactionSeq += 1
  resetAll()
  restoreFocus()
})
</script>

<style scoped>
.source-active button[aria-pressed="true"] {
  background: var(--color-blue-600);
  color: white;
}
</style>
