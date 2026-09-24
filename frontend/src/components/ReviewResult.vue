<template>
  <section :class="[embedded ? 'min-h-[420px] p-4 sm:p-5' : 'work-panel min-h-[420px] p-4 sm:p-5']">
    <div v-if="!embedded" class="flex flex-col gap-3 border-b border-slate-200 pb-4 xl:flex-row xl:items-center xl:justify-between">
      <div>
        <h2 class="section-title">审核结果</h2>
        <p class="muted mt-1">
          {{ fileName ? `当前文件：${fileName}` : '上传后展示 summary、单项评分、扣分原因和整改建议。' }}
        </p>
      </div>
      <span v-if="pipelineText" class="status-pill bg-slate-100 text-slate-600">{{ pipelineText }}</span>
    </div>

    <div v-if="loading" class="flex min-h-80 flex-col items-center justify-center text-center">
      <div class="h-10 w-10 animate-spin rounded-full border-2 border-slate-200 border-t-teal-600"></div>
      <p class="mt-4 text-sm font-semibold text-slate-900">正在解析材料并调用 AI 审核</p>
      <p class="muted mt-1">完整审核可能需要数分钟，请勿关闭页面或重复提交。</p>
    </div>

    <div v-else-if="!report" class="flex min-h-80 flex-col items-center justify-center text-center">
      <div class="flex h-12 w-12 items-center justify-center rounded bg-slate-100 text-lg font-semibold text-slate-500">0</div>
      <p class="mt-4 text-sm font-semibold text-slate-900">暂无报告</p>
      <p class="muted mt-1">选择 ZIP 后开始预审，结果会在这里形成第一阶段工作台视图。</p>
    </div>

    <div v-else class="result-panel mt-5 flex flex-col gap-5">
      <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div v-for="metric in summaryMetrics" :key="metric.label" class="metric-tile">
          <p class="text-xs font-medium text-slate-500">{{ metric.label }}</p>
          <p class="mt-2 text-2xl font-semibold text-slate-950">{{ metric.value }}</p>
          <p class="mt-1 text-xs text-slate-500">{{ metric.hint }}</p>
        </div>
      </div>

      <div class="grid gap-5 2xl:grid-cols-[minmax(0,1fr)_320px]">
        <div class="min-w-0">
          <div class="mb-3 flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
            <div class="flex items-center gap-2">
              <h3 class="section-title">检查项评分</h3>
              <span class="text-xs text-slate-500">{{ visibleCheckResults.length }}/{{ checkResults.length }} 项</span>
            </div>
            <div class="flex flex-wrap gap-2">
              <div class="inline-flex overflow-hidden border border-slate-200 bg-white">
                <button
                  v-for="option in filterOptions"
                  :key="option.value"
                  type="button"
                  :class="[
                    'h-8 px-3 text-xs font-semibold transition',
                    resultFilter === option.value
                      ? 'bg-teal-600 text-white'
                      : 'bg-white text-slate-600 hover:bg-slate-50'
                  ]"
                  @click="resultFilter = option.value"
                >
                  {{ option.label }}
                </button>
              </div>
              <select
                v-model="scoreSort"
                class="h-8 border border-slate-200 bg-white px-2 text-xs font-semibold text-slate-600 outline-none transition hover:bg-slate-50"
              >
                <option value="default">默认顺序</option>
                <option value="score-desc">评分从高到低</option>
                <option value="score-asc">评分从低到高</option>
              </select>
            </div>
          </div>
          <div class="flex flex-col gap-3">
            <CheckItemCard
              v-for="(item, index) in visibleCheckResults"
              :key="`${item.item_name}-${index}`"
              :item="item"
              :index="index"
              @open-item="openItemDetail"
            />
            <div v-if="!visibleCheckResults.length" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
              当前筛选条件下没有检查项。
            </div>
          </div>
        </div>

        <CoverageTable :coverage="report.coverage" :summary="summary" />
      </div>
    </div>

    <div v-if="selectedItem" class="fixed inset-0 z-[70] flex items-center justify-center bg-slate-950/55 p-2 sm:p-5" @click.self="closeItemDetail" @keydown.esc="closeItemDetail">
      <section ref="dialogRef" class="flex h-[min(92vh,900px)] w-full max-w-[1500px] flex-col overflow-hidden border border-slate-300 bg-white shadow-2xl" role="dialog" aria-modal="true" tabindex="-1" :aria-label="`${selectedItem.item_name || '检查项'}详情`" @keydown.esc="closeItemDetail">
        <header class="flex shrink-0 items-center justify-between gap-4 border-b border-slate-200 px-4 py-3 sm:px-6">
          <div class="min-w-0">
            <p class="text-xs font-semibold text-slate-500">检查项详情</p>
            <h2 class="mt-1 break-words text-lg font-semibold text-slate-950">{{ selectedItem.item_name || '未命名检查项' }}</h2>
          </div>
          <button type="button" class="h-9 w-9 shrink-0 border border-slate-300 text-lg text-slate-600 hover:bg-slate-100" aria-label="关闭详情" title="关闭详情" @click="closeItemDetail">×</button>
        </header>

        <div class="grid min-h-0 flex-1 lg:grid-cols-[minmax(320px,0.8fr)_minmax(0,1.5fr)]">
          <div class="min-h-0 overflow-y-auto border-b border-slate-200 p-4 sm:p-5 lg:border-b-0 lg:border-r">
            <div class="flex flex-wrap items-center gap-2 text-sm">
              <span class="status-pill" :class="itemPassed(selectedItem) ? 'bg-emerald-50 text-emerald-700' : 'bg-red-50 text-red-700'">{{ itemPassed(selectedItem) ? '通过' : '不通过' }}</span>
              <span class="text-slate-500">评分 {{ selectedItem.score ?? '-' }}</span>
            </div>
            <p class="mt-3 whitespace-pre-wrap break-words text-sm leading-6 text-slate-700">{{ selectedItem.reason || '暂无审核说明。' }}</p>
            <div v-if="selectedItem.missing_fields?.length" class="mt-4">
              <h3 class="text-xs font-semibold text-slate-700">缺失字段</h3>
              <div class="mt-2 flex flex-wrap gap-2"><span v-for="field in selectedItem.missing_fields" :key="field" class="border border-red-200 bg-red-50 px-2 py-1 text-xs text-red-700">{{ field }}</span></div>
            </div>
            <div v-if="selectedItem.suggestions?.length" class="mt-4">
              <h3 class="text-xs font-semibold text-slate-700">整改建议</h3>
              <ol class="mt-2 list-inside list-decimal space-y-1 text-xs leading-5 text-slate-600"><li v-for="(suggestion, index) in selectedItem.suggestions" :key="index">{{ suggestion }}</li></ol>
            </div>

            <h3 class="mt-6 border-b border-slate-200 pb-2 text-sm font-semibold text-slate-900">字段与证据</h3>
            <div v-if="evidenceLoading" class="py-6 text-center text-sm text-slate-500">正在读取证据…</div>
            <p v-else-if="evidenceError" class="mt-3 border border-red-200 bg-red-50 p-3 text-sm text-red-700">{{ evidenceError }}</p>
            <div v-else-if="!evidenceRows.length" class="mt-3 border border-slate-200 bg-slate-50 p-3 text-sm text-slate-500">该检查项没有保存字段证据。</div>
            <div v-else class="mt-3 flex flex-col gap-3">
              <article v-for="evidence in evidenceRows" :key="evidence.id" class="border border-slate-200 p-3">
                <div class="flex items-start justify-between gap-2">
                  <h4 class="break-words text-sm font-semibold text-slate-900">{{ evidence.field_name }}</h4>
                  <span class="shrink-0 text-xs text-slate-500">{{ evidenceStatusText(evidence.status) }}</span>
                </div>
                <p v-if="evidence.value" class="mt-2 break-words text-xs leading-5 text-slate-600"><strong class="text-slate-700">值：</strong>{{ evidence.value }}</p>
                <p class="mt-2 break-words text-xs leading-5 text-slate-600"><strong class="text-slate-700">来源：</strong>{{ evidence.source_file_name || '未记录来源文件' }}</p>
                <blockquote class="mt-2 whitespace-pre-wrap break-words border-l-2 border-teal-500 bg-slate-50 px-3 py-2 text-xs leading-5 text-slate-700">{{ evidence.evidence }}</blockquote>
                <button v-if="evidence.status === 'ready'" type="button" class="mt-3 h-8 border border-teal-700 px-3 text-xs font-semibold text-teal-800 hover:bg-teal-50 disabled:opacity-50" :disabled="previewLoading" @click="loadPreview(evidence)">
                  {{ selectedEvidence?.id === evidence.id && previewLoading ? '加载中…' : '查看源文件' }}
                </button>
              </article>
            </div>
            <p v-if="previewError" class="mt-3 border border-amber-200 bg-amber-50 p-3 text-sm leading-5 text-amber-900">{{ previewError }}</p>
          </div>

          <div class="flex min-h-0 flex-col bg-slate-100">
            <div class="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-3 py-2">
              <p class="min-w-0 break-words text-xs font-semibold text-slate-700">{{ selectedEvidence?.source_file_name || '源文件预览' }}</p>
              <div v-if="matches.length > 1" class="flex items-center gap-2">
                <button type="button" class="h-8 border border-slate-300 px-2 text-xs disabled:opacity-40" :disabled="activeMatchPage <= 0" aria-label="上一个命中页" title="上一个命中页" @click="moveMatchPage(-1)">上一处</button>
                <span class="text-xs text-slate-600">{{ activeMatchPage + 1 }}/{{ matches.length }}</span>
                <button type="button" class="h-8 border border-slate-300 px-2 text-xs disabled:opacity-40" :disabled="activeMatchPage >= matches.length - 1" aria-label="下一个命中位置" title="下一个命中位置" @click="moveMatchPage(1)">下一处</button>
              </div>
            </div>
            <iframe v-if="previewUrl" class="min-h-0 flex-1 bg-white" :src="previewFrameUrl" title="带证据高亮的源文件 PDF 预览" />
            <div v-else class="flex min-h-64 flex-1 items-center justify-center p-6 text-center text-sm text-slate-500">
              {{ previewLoading ? '正在生成带高亮的文件预览…' : '选择左侧可预览的证据后查看源文件。' }}
            </div>
          </div>
        </div>
      </section>
    </div>
  </section>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { animate, stagger } from 'motion'
import { fetchItemEvidence, fetchEvidencePreview } from '../api'
import CheckItemCard from './CheckItemCard.vue'
import CoverageTable from './CoverageTable.vue'

const props = defineProps({
  result: {
    type: Object,
    default: null,
  },
  loading: {
    type: Boolean,
    default: false,
  },
  fileName: {
    type: String,
    default: '',
  },
  embedded: {
    type: Boolean,
    default: false,
  },
  runId: {
    type: [Number, String],
    default: null,
  },
})

const report = computed(() => props.result?.steps?.['5_pipeline']?.report || props.result)
const summary = computed(() => report.value?.summary || {})
const checkResults = computed(() => report.value?.check_results || [])
const pipelineText = computed(() => {
  const value = props.result?.summary
  return typeof value === 'string' ? value : ''
})
const resultFilter = ref('all')
const scoreSort = ref('default')
const selectedItem = ref(null)
const dialogRef = ref(null)
let openerElement = null
let requestVersion = 0
const evidenceRows = ref([])
const evidenceLoading = ref(false)
const evidenceError = ref('')
const selectedEvidence = ref(null)
const previewLoading = ref(false)
const previewError = ref('')
const previewUrl = ref('')
const matches = ref([])
const activeMatchPage = ref(0)
const previewFrameUrl = computed(() => {
  if (!previewUrl.value) return ''
  const match = matches.value[activeMatchPage.value]
  return match
    ? `${previewUrl.value}#page=${match.page}&zoom=125,${match.x},${match.y}`
    : `${previewUrl.value}#page=1&view=FitH`
})

const filterOptions = [
  { label: '全部', value: 'all' },
  { label: '通过', value: 'pass' },
  { label: '不通过', value: 'fail' },
]

const visibleCheckResults = computed(() => {
  const filtered = checkResults.value.filter((item) => {
    if (resultFilter.value === 'pass') return itemPass(item) === true
    if (resultFilter.value === 'fail') return itemPass(item) !== true
    return true
  })

  const withIndex = filtered.map((item, index) => ({ item, index }))
  if (scoreSort.value === 'score-desc') {
    withIndex.sort((a, b) => toScore(b.item.score) - toScore(a.item.score))
  } else if (scoreSort.value === 'score-asc') {
    withIndex.sort((a, b) => toScore(a.item.score) - toScore(b.item.score))
  }

  return withIndex.map(({ item }) => item)
})

const summaryMetrics = computed(() => [
  {
    label: '系统 / 域',
    value: `${report.value?.system_name || '未知系统'} · ${report.value?.domain || '-'}`,
    hint: '来自域识别与目录解析',
  },
  {
    label: '通过情况',
    value: `${summary.value.passed ?? 0}/${summary.value.total ?? checkResults.value.length}`,
    hint: `失败 ${summary.value.failed ?? 0} 项`,
  },
  {
    label: '平均分',
    value: formatScore(summary.value.average_score),
    hint: `阈值 ${summary.value.threshold ?? 80} 分`,
  },
  {
    label: '材料覆盖率',
    value: formatPercent(summary.value.coverage_rate),
    hint: `${summary.value.coverage_found ?? 0}/${summary.value.coverage_total ?? 0} 项材料`,
  },
])

function formatScore(value) {
  if (value === undefined || value === null || Number.isNaN(Number(value))) return '-'
  return Number(value).toFixed(1)
}

function toScore(value) {
  const score = Number(value)
  return Number.isNaN(score) ? -1 : score
}

function formatPercent(value) {
  if (value === undefined || value === null || Number.isNaN(Number(value))) return '-'
  return `${Math.round(Number(value) * 100)}%`
}

function itemPass(item) {
  return item.pass ?? item.passed
}

function itemPassed(item) {
  return itemPass(item) === true
}

async function openItemDetail(item, opener) {
  const version = ++requestVersion
  openerElement = opener
  selectedItem.value = item
  evidenceRows.value = []
  evidenceError.value = ''
  selectedEvidence.value = null
  previewError.value = ''
  clearPreview()
  evidenceLoading.value = true
  await nextTick()
  dialogRef.value?.focus()
  try {
    const result = await fetchItemEvidence(props.runId, item.review_item_id)
    if (version === requestVersion) evidenceRows.value = result.evidences || []
  } catch (error) {
    if (version === requestVersion) evidenceError.value = await apiErrorMessage(error, '读取检查项证据失败。')
  } finally {
    if (version === requestVersion) evidenceLoading.value = false
  }
}

async function loadPreview(evidence) {
  const version = ++requestVersion
  selectedEvidence.value = evidence
  previewError.value = ''
  previewLoading.value = true
  clearPreview()
  try {
    const result = await fetchEvidencePreview(props.runId, selectedItem.value.review_item_id, evidence.id)
    if (version === requestVersion) {
      previewUrl.value = URL.createObjectURL(result.blob)
      matches.value = result.matches || []
      activeMatchPage.value = 0
      if (result.status === 'evidence_not_found') {
        previewError.value = '源文件已打开；保存的证据原句未在文件中精确命中，因此未添加高亮。'
      } else if (result.status === 'scanned_pdf_unsupported') {
        previewError.value = '源文件已打开；PDF 没有可搜索的文本层，因此未添加高亮。'
      }
    }
  } catch (error) {
    if (version === requestVersion) previewError.value = await apiErrorMessage(error, '无法生成源文件预览。')
  } finally {
    if (version === requestVersion) previewLoading.value = false
  }
}

function moveMatchPage(offset) {
  activeMatchPage.value = Math.max(0, Math.min(matches.value.length - 1, activeMatchPage.value + offset))
}

function clearPreview() {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
  matches.value = []
  activeMatchPage.value = 0
}

function closeItemDetail() {
  ++requestVersion
  selectedItem.value = null
  clearPreview()
  openerElement?.focus()
  openerElement = null
}

async function apiErrorMessage(error, fallback) {
  const data = error?.response?.data
  if (data instanceof Blob) {
    try {
      const parsed = JSON.parse(await data.text())
      return parsed.detail?.message || parsed.detail || fallback
    } catch (_error) {
      return fallback
    }
  }
  const detail = data?.detail
  return detail?.message || (typeof detail === 'string' ? detail : fallback)
}

function evidenceStatusText(status) {
  const labels = {
    ready: '可预览',
    evidence_missing: '无已存证据',
    source_missing: '来源缺失',
    source_ambiguous: '同名来源不唯一',
    archive_missing: '历史材料不可用',
    unsupported_format: '仅文本证据',
    scanned_pdf_unsupported: '扫描件不可定位',
    conversion_failed: '转换失败',
    evidence_not_found: '原句未命中',
    privacy_redacted: '脱敏环境不可预览',
  }
  return labels[status] || '不可预览'
}

watch(() => props.runId, closeItemDetail)
onBeforeUnmount(clearPreview)

watch(
  () => props.result,
  async (value) => {
    if (!value) return
    await nextTick()
    try {
      animate('.result-panel', { opacity: [0, 1], y: [8, 0] }, { duration: 0.35 })
      animate('.check-card', { opacity: [0, 1], y: [8, 0] }, { duration: 0.32, delay: stagger(0.04) })
    } catch (error) {
      console.warn('Result animation skipped:', error)
    }
  },
)
</script>
