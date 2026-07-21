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
            />
            <div v-if="!visibleCheckResults.length" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
              当前筛选条件下没有检查项。
            </div>
          </div>
        </div>

        <CoverageTable :coverage="report.coverage" :summary="summary" />
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { animate, stagger } from 'motion'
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
