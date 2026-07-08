<template>
  <main class="min-h-screen">
    <div class="mx-auto flex w-full max-w-[1440px] flex-col gap-5 px-4 py-5 lg:px-6">
      <header class="motion-enter flex flex-col gap-4 border-b border-slate-200 pb-5 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <p class="text-xs font-semibold uppercase tracking-[0.22em] text-teal-700">AI handover review</p>
          <h1 class="mt-2 text-2xl font-semibold text-slate-950 sm:text-3xl">交维材料 AI 审核工作台</h1>
          <p class="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
            按系统保存审核历史，支持复审未通过项、查看报告详情和原始 JSON。
          </p>
        </div>
        <button
          type="button"
          class="h-9 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:text-slate-400"
          :disabled="systemsLoading"
          @click="loadSystems"
        >
          {{ systemsLoading ? '刷新中...' : '刷新系统' }}
        </button>
      </header>

      <div class="grid gap-5 lg:grid-cols-[300px_minmax(0,1fr)]">
        <aside class="motion-enter work-panel h-fit p-4">
          <button
            type="button"
            :class="[
              'mb-4 w-full border px-3 py-3 text-left transition',
              activeView === 'upload'
                ? 'border-teal-300 bg-teal-50 text-teal-950'
                : 'border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50',
            ]"
            @click="openUploadPage"
          >
            <span class="block text-sm font-semibold">上传新系统材料</span>
            <span class="mt-1 block text-xs text-slate-500">新系统完整审核</span>
          </button>

          <div class="flex items-center justify-between">
            <h2 class="section-title">系统列表</h2>
            <span class="text-xs font-medium text-slate-400">{{ systems.length }} 个系统</span>
          </div>

          <div v-if="systemsLoading" class="mt-4 border border-slate-200 bg-slate-50 px-3 py-8 text-center text-sm text-slate-500">
            正在加载系统...
          </div>
          <div v-else-if="!systems.length" class="mt-4 border border-slate-200 bg-slate-50 px-3 py-8 text-center text-sm text-slate-500">
            暂无历史系统。
          </div>
          <nav v-else class="mt-4 flex max-h-[680px] flex-col gap-2 overflow-auto pr-1">
            <button
              v-for="system in systems"
              :key="system.id"
              type="button"
              :class="[
                'border px-3 py-3 text-left transition',
                selectedSystemId === system.id
                  && activeView === 'system'
                  ? 'border-teal-300 bg-teal-50 text-teal-950'
                  : 'border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50',
              ]"
              @click="selectSystem(system.id)"
            >
              <div class="flex items-start justify-between gap-2">
                <div class="min-w-0">
                  <p class="truncate text-sm font-semibold">{{ system.system_name || '未知系统' }}</p>
                  <p class="mt-1 text-xs text-slate-500">{{ system.domain || '-' }} · {{ system.run_count || 0 }} 次审核</p>
                </div>
                <span :class="['status-pill shrink-0', statusClass(system.latest_status)]">
                  {{ statusText(system.latest_status) }}
                </span>
              </div>
              <div class="mt-3 flex items-center justify-between text-xs text-slate-500">
                <span>均分 {{ formatScore(system.latest_score) }}</span>
                <span>{{ formatDate(system.latest_review_at) }}</span>
              </div>
            </button>
          </nav>
        </aside>

        <section class="flex min-w-0 flex-col gap-5">
          <section v-if="activeView === 'upload'" class="flex flex-col gap-5">
            <section class="work-panel p-4 sm:p-5">
              <div class="flex flex-col gap-3 border-b border-slate-200 pb-4 xl:flex-row xl:items-center xl:justify-between">
                <div>
                  <h2 class="section-title">上传新系统材料</h2>
                  <p class="muted mt-1">{{ uploadPageHint }}</p>
                </div>
                <span class="status-pill bg-slate-100 text-slate-600">新系统入口</span>
              </div>
              <div class="mt-4 grid gap-3 sm:grid-cols-2">
                <div class="metric-tile">
                  <p class="text-xs font-medium text-slate-500">处理范围</p>
                  <p class="mt-2 text-lg font-semibold text-slate-950">完整审核</p>
                  <p class="mt-1 text-xs text-slate-500">自动识别系统名称和 BM/S 域</p>
                </div>
                <div class="metric-tile">
                  <p class="text-xs font-medium text-slate-500">保存方式</p>
                  <p class="mt-2 text-lg font-semibold text-slate-950">新增或归档</p>
                  <p class="mt-1 text-xs text-slate-500">按识别出的系统维度保存历史</p>
                </div>
              </div>
            </section>

            <UploadZone
              :loading="loading"
              :error-message="errorMessage"
              :selected-system="null"
              :allowed-modes="['new']"
              @submit-file="handleUpload"
            />
          </section>

          <template v-else>
          <UploadZone
            :loading="loading"
            :error-message="errorMessage"
            :selected-system="selectedSystem"
            :allowed-modes="['recheck', 'full']"
            @submit-file="handleUpload"
          />

          <section class="work-panel p-4 sm:p-5">
            <div class="flex flex-col gap-4 border-b border-slate-200 pb-4 xl:flex-row xl:items-center xl:justify-between">
              <div>
                <h2 class="section-title">系统概览</h2>
                <p class="muted mt-1">{{ selectedSystem ? selectedSystem.system_name : '选择左侧系统后查看概览和审核历史。' }}</p>
              </div>
              <span v-if="selectedSystem" :class="['status-pill', statusClass(selectedSystem.latest_status)]">
                {{ resultMessage(selectedSystem.latest_status) }}
              </span>
            </div>

            <div v-if="selectedSystem" class="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <div v-for="metric in overviewMetrics" :key="metric.label" class="metric-tile">
                <p class="text-xs font-medium text-slate-500">{{ metric.label }}</p>
                <p class="mt-2 text-xl font-semibold text-slate-950">{{ metric.value }}</p>
                <p class="mt-1 text-xs text-slate-500">{{ metric.hint }}</p>
              </div>
            </div>
            <div v-else class="mt-4 border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
              上传新系统材料或从左侧选择已有系统。
            </div>
          </section>

          <section class="work-panel p-4 sm:p-5">
            <div class="mb-3 flex items-center justify-between">
              <h2 class="section-title">审核历史</h2>
              <span class="text-xs text-slate-500">{{ runs.length }} 条记录</span>
            </div>
            <div v-if="runsLoading" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
              正在加载历史...
            </div>
            <div v-else-if="!runs.length" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
              暂无审核历史。
            </div>
            <div v-else class="flex flex-col gap-2">
              <button
                v-for="run in runs"
                :key="run.id"
                type="button"
                :class="[
                  'border px-3 py-2.5 text-left transition',
                  selectedRunId === run.id
                    ? 'border-teal-300 bg-teal-50'
                    : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50',
                ]"
                @click="selectRun(run.id)"
              >
                <div class="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
                  <span class="font-semibold text-slate-950">第 {{ run.run_no }} 次</span>
                  <span class="status-pill bg-slate-100 text-slate-600">{{ reviewTypeText(run.review_type) }}</span>
                  <span :class="['status-pill', statusClass(run.status)]">{{ statusText(run.status) }}</span>
                  <span class="text-slate-500">均分 {{ formatScore(run.average_score) }}</span>
                  <span class="text-slate-500">失败 {{ run.failed ?? 0 }} 项</span>
                  <span class="text-slate-500">{{ formatDate(run.created_at) }}</span>
                </div>
              </button>
            </div>
          </section>

          <section class="work-panel overflow-hidden">
            <div class="flex flex-col gap-3 border-b border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between sm:p-5">
              <div>
                <h2 class="section-title">报告详情</h2>
                <p class="muted mt-1">{{ selectedRunId ? `当前记录 #${selectedRunId}` : '点击历史记录后查看报告。' }}</p>
              </div>
              <div class="inline-flex overflow-hidden border border-slate-200 bg-white">
                <button
                  v-for="tab in detailTabs"
                  :key="tab.value"
                  type="button"
                  :class="[
                    'h-9 px-3 text-xs font-semibold transition',
                    detailTab === tab.value ? 'bg-teal-600 text-white' : 'bg-white text-slate-600 hover:bg-slate-50',
                  ]"
                  @click="selectDetailTab(tab.value)"
                >
                  {{ tab.label }}
                </button>
              </div>
            </div>

            <ReviewResult
              v-if="detailTab === 'report'"
              :result="currentReport"
              :loading="detailLoading || loading"
              :file-name="currentFileName"
              embedded
            />

            <div v-else class="p-4 sm:p-5">
              <div v-if="rawLoading" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
                正在加载原始 JSON...
              </div>
              <div v-else-if="!rawPayload" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
                暂无原始 JSON。
              </div>
              <div v-else class="flex flex-col gap-3">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <select
                    v-model="jsonMode"
                    class="h-9 border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-600 outline-none"
                  >
                    <option value="raw">raw_report</option>
                    <option value="merged">merged_report</option>
                  </select>
                  <div class="flex flex-wrap gap-2">
                    <button
                      type="button"
                      class="h-9 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100"
                      @click="copyJson"
                    >
                      复制 JSON
                    </button>
                    <button
                      type="button"
                      class="h-9 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100"
                      @click="downloadJson"
                    >
                      下载 JSON
                    </button>
                  </div>
                </div>
                <pre class="max-h-[680px] overflow-auto border border-slate-200 bg-slate-950 p-4 text-xs leading-5 text-slate-100">{{ formattedJson }}</pre>
              </div>
            </div>
          </section>
          </template>
        </section>
      </div>
    </div>
  </main>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { animate, stagger } from 'motion'
import UploadZone from './components/UploadZone.vue'
import ReviewResult from './components/ReviewResult.vue'
import {
  fetchReviewRun,
  fetchReviewRunRaw,
  fetchSystemRuns,
  fetchSystems,
  recheckSystem,
  reviewExistingSystemFull,
  uploadFullReview,
} from './api'

const systems = ref([])
const runs = ref([])
const selectedSystemId = ref(null)
const selectedRunId = ref(null)
const activeView = ref('upload')
const currentReport = ref(null)
const rawPayload = ref(null)
const rawPayloadRunId = ref(null)
const currentFileName = ref('')
const errorMessage = ref('')
const loading = ref(false)
const systemsLoading = ref(false)
const runsLoading = ref(false)
const detailLoading = ref(false)
const rawLoading = ref(false)
const detailTab = ref('report')
const jsonMode = ref('raw')

const detailTabs = [
  { label: '报告视图', value: 'report' },
  { label: '原始 JSON', value: 'json' },
]

const selectedSystem = computed(() => systems.value.find((item) => item.id === selectedSystemId.value) || null)

const selectedRun = computed(() => runs.value.find((item) => item.id === selectedRunId.value) || null)

const uploadPageHint = computed(() => {
  return '上传一个新的交维材料 ZIP，系统会自动识别系统名称和域类型，并保存为完整审核历史。'
})

const overviewMetrics = computed(() => {
  const summary = currentReport.value?.summary || {}
  return [
    {
      label: '审核次数',
      value: selectedSystem.value?.run_count ?? runs.value.length,
      hint: '完整审核和复审合计',
    },
    {
      label: '平均分',
      value: formatScore(selectedSystem.value?.latest_score),
      hint: selectedRun.value ? `当前第 ${selectedRun.value.run_no} 次` : '最新记录',
    },
    {
      label: '通过 / 未通过',
      value: `${summary.passed ?? selectedRun.value?.passed ?? 0}/${summary.failed ?? selectedRun.value?.failed ?? 0}`,
      hint: '当前报告统计',
    },
    {
      label: '最近审核',
      value: formatDate(selectedSystem.value?.latest_review_at),
      hint: selectedSystem.value?.domain || '-',
    },
  ]
})

const formattedJson = computed(() => {
  if (!rawPayload.value) return ''
  const data = jsonMode.value === 'raw' ? rawPayload.value.raw_report : rawPayload.value.merged_report
  return JSON.stringify(data || {}, null, 2)
})

async function loadSystems(selectLatest = false) {
  systemsLoading.value = true
  errorMessage.value = ''
  try {
    const data = await fetchSystems()
    systems.value = data.items || []
    if (selectLatest || !selectedSystemId.value || !systems.value.some((item) => item.id === selectedSystemId.value)) {
      selectedSystemId.value = systems.value[0]?.id || null
    }
    if (selectedSystemId.value) {
      await loadRuns(selectedSystemId.value, true)
    } else {
      runs.value = []
      selectedRunId.value = null
      currentReport.value = null
      rawPayload.value = null
      rawPayloadRunId.value = null
    }
  } catch (error) {
    errorMessage.value = readError(error, '系统列表加载失败。')
  } finally {
    systemsLoading.value = false
  }
}

async function selectSystem(systemId) {
  activeView.value = 'system'
  if (selectedSystemId.value === systemId) return
  selectedSystemId.value = systemId
  await loadRuns(systemId, true)
}

function openUploadPage() {
  activeView.value = 'upload'
}

async function loadRuns(systemId, selectFirst = false) {
  runsLoading.value = true
  errorMessage.value = ''
  try {
    const data = await fetchSystemRuns(systemId)
    runs.value = data.runs || []
    selectedRunId.value = selectFirst ? runs.value[0]?.id || null : selectedRunId.value
    if (selectedRunId.value) await loadRunDetail(selectedRunId.value)
  } catch (error) {
    errorMessage.value = readError(error, '审核历史加载失败。')
  } finally {
    runsLoading.value = false
  }
}

async function selectRun(runId) {
  if (selectedRunId.value === runId) return
  selectedRunId.value = runId
  await loadRunDetail(runId)
}

async function selectDetailTab(tab) {
  if (detailTab.value === tab) return
  detailTab.value = tab
  if (tab === 'json') await loadRawJson()
}

async function loadRunDetail(runId) {
  detailLoading.value = true
  rawPayload.value = null
  rawPayloadRunId.value = null
  errorMessage.value = ''
  try {
    const data = await fetchReviewRun(runId)
    currentReport.value = data.report
    if (detailTab.value === 'json') await loadRawJson(runId)
  } catch (error) {
    errorMessage.value = readError(error, '报告详情加载失败。')
  } finally {
    detailLoading.value = false
  }
}

async function loadRawJson(runId = selectedRunId.value) {
  if (!runId) return
  if (rawPayload.value && rawPayloadRunId.value === runId) return
  rawLoading.value = true
  errorMessage.value = ''
  try {
    const payload = await fetchReviewRunRaw(runId)
    if (selectedRunId.value === runId) {
      rawPayload.value = payload
      rawPayloadRunId.value = runId
    }
  } catch (error) {
    rawPayloadRunId.value = null
    errorMessage.value = readError(error, '原始 JSON 加载失败。')
  } finally {
    rawLoading.value = false
  }
}

async function handleUpload({ file, mode }) {
  loading.value = true
  errorMessage.value = ''
  currentFileName.value = file.name

  try {
    let result
    if (mode === 'recheck') {
      result = await recheckSystem(selectedSystemId.value, file)
    } else if (mode === 'full') {
      result = await reviewExistingSystemFull(selectedSystemId.value, file)
    } else {
      result = await uploadFullReview(file)
    }

    if (result.status === 'passed' && result.message && !result.run) {
      errorMessage.value = result.message
    }

    await loadSystems(true)
    const nextSystemId = result.system?.id || selectedSystemId.value
    if (nextSystemId) {
      selectedSystemId.value = nextSystemId
      await loadRuns(nextSystemId, true)
    }
    if (result.run?.id) {
      activeView.value = 'system'
      selectedRunId.value = result.run.id
      currentReport.value = result.report
      rawPayload.value = null
      rawPayloadRunId.value = null
    }
  } catch (error) {
    errorMessage.value = readError(error, '上传或审核失败，请稍后重试。')
  } finally {
    loading.value = false
  }
}

async function copyJson() {
  if (!formattedJson.value) return
  try {
    await navigator.clipboard.writeText(formattedJson.value)
  } catch (_error) {
    errorMessage.value = '复制失败，请手动选择文本复制。'
  }
}

function downloadJson() {
  if (!formattedJson.value || !selectedRunId.value) return
  const mode = jsonMode.value === 'raw' ? 'raw' : 'merged'
  const blob = new Blob([formattedJson.value], { type: 'application/json;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `review-run-${selectedRunId.value}-${mode}.json`
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

function statusText(status) {
  if (status === 'passed') return '通过'
  if (status === 'failed') return '未通过'
  if (status === 'reviewing') return '审核中'
  return '未知'
}

function statusClass(status) {
  if (status === 'passed') return 'bg-emerald-50 text-emerald-700'
  if (status === 'failed') return 'bg-red-50 text-red-700'
  if (status === 'reviewing') return 'bg-sky-50 text-sky-700'
  return 'bg-slate-100 text-slate-600'
}

function resultMessage(status) {
  if (status === 'passed') return '交维材料审核通过'
  if (status === 'failed') return '交维材料审核未通过，请复审'
  return '等待审核'
}

function reviewTypeText(type) {
  if (type === 'recheck') return '复审'
  return '完整审核'
}

function formatScore(value) {
  if (value === undefined || value === null || Number.isNaN(Number(value))) return '-'
  return Number(value).toFixed(1)
}

function formatDate(value) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '-'
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function readError(error, fallback) {
  const detail = error?.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.detail || error.message || fallback
}

onMounted(async () => {
  animate('.motion-enter', { opacity: [0, 1], y: [10, 0] }, { duration: 0.45, delay: stagger(0.08) })
  await loadSystems(true)
})
</script>
