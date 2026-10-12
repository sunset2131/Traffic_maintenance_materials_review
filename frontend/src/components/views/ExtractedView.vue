<template>
  <div class="flex flex-col gap-4">
    <!-- 顶部工作簿状态与 AI 概述卡片 -->
    <div v-if="loading && !extractions" class="space-y-3">
      <div class="loading-pulse h-28 rounded-xl bg-white" />
      <div class="loading-pulse h-64 rounded-xl bg-white" />
    </div>

    <div v-else-if="error" class="card border border-rose-200 bg-rose-50/80 p-5 text-sm text-rose-700">
      <div class="flex items-center justify-between">
        <div class="flex items-center gap-2">
          <AlertCircle :size="18" />
          <span>{{ error }}</span>
        </div>
        <button type="button" class="btn h-7.5 px-3 text-xs bg-white text-rose-700 border border-rose-200" @click="loadData">
          重试
        </button>
      </div>
    </div>

    <!-- 无数据状态 -->
    <div v-else-if="!hasAnyWorkbookData" class="card p-12 text-center">
      <div class="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
        <FileSpreadsheet :size="24" />
      </div>
      <p class="mt-3 text-sm font-semibold text-slate-700">暂无标准清单提取数据</p>
      <p class="mx-auto mt-1 max-w-md text-xs text-slate-400">
        本功能自动提取 BM/S 模板中的《接口清单》及《系统资产表》Sheet 数据。当前轮次尚未检测到匹配的标准 Excel 文件。
      </p>
    </div>

    <template v-else>
      <!-- AI 资产系统概述卡片（如果存在系统概述或生成中） -->
      <AppCard v-if="assetSummary" body-class="p-4 sm:p-5">
        <div class="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
          <div class="flex items-center gap-2.5">
            <div class="flex h-7.5 w-7.5 items-center justify-center rounded-lg bg-blue-50 text-blue-600 border border-blue-200/50">
              <Sparkles :size="15" />
            </div>
            <div>
              <div class="flex items-center gap-2">
                <h3 class="text-sm sm:text-base font-semibold text-slate-800">系统资产概述</h3>
                <span
                  class="rounded-full px-2 py-0.5 text-xs font-medium border"
                  :class="summaryStatusBadgeClass(assetSummary.status)"
                >
                  {{ summaryStatusText(assetSummary.status) }}
                </span>
                <span v-if="assetSummarySourceRound" class="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-500">
                  来自第 {{ assetSummarySourceRound }} 轮
                </span>
                <span v-if="assetSummary.input_truncated" class="rounded bg-amber-50 px-2 py-0.5 text-xs text-amber-600 border border-amber-200/60" title="清单内容较长，已按上限截断输入">
                  输入已截断
                </span>
              </div>
            </div>
          </div>

          <div v-if="assetSummary.status === 'failed'" class="flex items-center gap-2">
            <button
              type="button"
              class="btn h-7.5 px-3 text-xs text-rose-700 border border-rose-200 bg-rose-50/80 hover:bg-rose-100"
              :disabled="retryingSummary"
              @click="handleRetrySummary"
            >
              <RotateCw :size="12" :class="retryingSummary && 'animate-spin'" />
              {{ retryingSummary ? '排队中…' : '重试生成概述' }}
            </button>
          </div>
        </div>

        <div class="pt-3">
          <p v-if="assetSummary.text" class="text-sm leading-6 text-slate-700 whitespace-pre-wrap">
            {{ assetSummary.text }}
          </p>
          <div v-else-if="assetSummary.status === 'pending' || assetSummary.status === 'generating'" class="flex items-center gap-2 py-2 text-xs text-slate-400">
            <RotateCw :size="13" class="animate-spin text-blue-500" />
            <span>AI 正在分析资产清单并生成系统概述，稍后自动刷新…</span>
          </div>
          <p v-else-if="assetSummary.status === 'failed'" class="text-xs text-rose-600">
            {{ assetSummary.error?.message || '系统概述生成失败，请稍后点击重试。' }}
          </p>
          <p v-else class="text-xs text-slate-400">暂无概述内容。</p>
        </div>
      </AppCard>

      <!-- 工作簿与 Sheet 数据台账主体 -->
      <AppCard body-class="p-0">
        <template #header>
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2.5">
              <h2 class="text-base font-bold text-slate-800">材料提取信息台账</h2>
              <span class="rounded-full bg-blue-50 px-2.5 py-0.5 text-xs font-semibold text-blue-600 border border-blue-200/60">
                共 {{ displaySheets.length }} 个工作表
              </span>
              <span v-if="currentRunNo" class="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600 border border-slate-200/60">
                第 {{ currentRunNo }} 轮
              </span>
            </div>
          </div>
        </template>

        <template #actions>
          <div class="flex flex-wrap items-center gap-2.5">
            <!-- 工作簿分类过滤 -->
            <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs">
              <button
                v-for="cat in categoryOptions"
                :key="cat.value"
                type="button"
                class="h-8 px-3 text-xs sm:text-[0.8125rem] font-medium transition-colors rounded-[8px]"
                :class="selectedCategory === cat.value ? 'bg-blue-600 text-white font-semibold shadow-xs' : 'text-slate-600 hover:bg-slate-100/80'"
                @click="selectedCategory = cat.value"
              >
                {{ cat.label }}
              </button>
            </div>

            <!-- 搜索框 -->
            <div class="relative w-52 sm:w-64">
              <Search :size="15" class="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
              <input
                v-model="searchQuery"
                type="search"
                placeholder="搜索当前表格内容..."
                class="h-8.5 w-full rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white pl-9 pr-2.5 text-xs sm:text-[0.8125rem] outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15"
              >
            </div>
          </div>
        </template>

        <!-- 工作簿来源元信息栏 -->
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 border-t border-slate-100 bg-slate-50/40 px-5 py-3 text-xs sm:text-[0.8125rem]">
          <!-- 接口清单元信息 -->
          <div v-if="workbooks.interfaces" class="flex flex-col gap-1 border-b sm:border-b-0 sm:border-r border-slate-200/60 pb-2 sm:pb-0 sm:pr-4">
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-1.5 min-w-0">
                <span class="font-semibold text-slate-700">接口清单:</span>
                <span class="truncate text-slate-500" :title="workbooks.interfaces.source_file">{{ workbooks.interfaces.source_file || '未提交' }}</span>
              </div>
              <div class="flex items-center gap-1.5 shrink-0">
                <span class="rounded px-2 py-0.5 text-xs font-medium border" :class="workbookStatusClass(workbooks.interfaces.status)">
                  {{ workbookStatusText(workbooks.interfaces.status) }}
                </span>
                <span v-if="workbooks.interfaces.changes?.status === 'changed'" class="rounded bg-amber-50 px-1.5 py-0.5 text-xs text-amber-700 border border-amber-200" :title="formatChangesTooltip(workbooks.interfaces.changes)">
                  有变更
                </span>
                <span v-else-if="workbooks.interfaces.changes?.status === 'baseline'" class="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-500">
                  首轮基准
                </span>
              </div>
            </div>
            <p v-if="workbooks.interfaces.error?.message" class="text-xs text-rose-600">
              {{ workbooks.interfaces.error.message }}
            </p>
          </div>

          <!-- 系统资产表元信息 -->
          <div v-if="workbooks.assets" class="flex flex-col gap-1">
            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-1.5 min-w-0">
                <span class="font-semibold text-slate-700">系统资产表:</span>
                <span class="truncate text-slate-500" :title="workbooks.assets.source_file">{{ workbooks.assets.source_file || '未提交' }}</span>
              </div>
              <div class="flex items-center gap-1.5 shrink-0">
                <span class="rounded px-2 py-0.5 text-xs font-medium border" :class="workbookStatusClass(workbooks.assets.status)">
                  {{ workbookStatusText(workbooks.assets.status) }}
                </span>
                <span v-if="workbooks.assets.changes?.status === 'changed'" class="rounded bg-amber-50 px-1.5 py-0.5 text-xs text-amber-700 border border-amber-200" :title="formatChangesTooltip(workbooks.assets.changes)">
                  有变更
                </span>
                <span v-else-if="workbooks.assets.changes?.status === 'baseline'" class="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-500">
                  首轮基准
                </span>
              </div>
            </div>
            <p v-if="workbooks.assets.error?.message" class="text-xs text-rose-600">
              {{ workbooks.assets.error.message }}
            </p>
          </div>
        </div>

        <!-- Sheet 页签选择栏（自适应换行排列） -->
        <div class="flex flex-wrap items-center gap-2 border-t border-slate-100 bg-slate-50/70 p-3.5">
          <button
            v-for="(item, idx) in displaySheets"
            :key="item.sourceType + '-' + item.name"
            type="button"
            class="flex items-center gap-2 rounded-[var(--radius-ctl)] px-3.5 py-2 text-xs sm:text-[0.8125rem] font-medium transition-all"
            :class="activeIdx === idx
              ? 'bg-blue-600 text-white font-semibold shadow-xs'
              : 'bg-white/90 text-slate-600 border border-slate-200/80 hover:bg-white hover:text-slate-900 shadow-2xs'"
            @click="activeIdx = idx"
          >
            <FileSpreadsheet :size="15" :class="activeIdx === idx ? 'text-white' : 'text-blue-500'" />
            <span class="text-xs sm:text-sm font-medium">{{ item.name }}</span>
            <span
              class="rounded-full px-2 py-0.5 text-[0.72rem]"
              :class="activeIdx === idx ? 'bg-white/20 text-white' : 'bg-slate-100 text-slate-500'"
            >
              {{ item.rows.length }}
            </span>
            <span
              v-if="item.isChanged"
              class="h-1.5 w-1.5 rounded-full"
              :class="activeIdx === idx ? 'bg-amber-300' : 'bg-amber-500'"
              title="本轮相较历史有变更"
            />
          </button>

          <span v-if="displaySheets.length === 0" class="py-2 text-xs sm:text-sm text-slate-400">
            当前分类下无可用工作表
          </span>
        </div>

        <!-- 当前选中 Sheet 基础信息栏 -->
        <div
          v-if="currentSheet"
          class="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 bg-white px-5 py-3 text-xs sm:text-[0.8125rem] text-slate-500"
        >
          <div class="flex flex-wrap items-center gap-2.5">
            <span class="rounded bg-slate-100 px-2.5 py-0.5 font-medium text-slate-700 border border-slate-200/60">
              来源：{{ currentSheet.sourceTitle }}
            </span>
            <span class="text-sm font-bold text-slate-800">{{ currentSheet.name }}</span>
            <span>· 共 <strong class="font-semibold text-slate-700">{{ currentSheet.rows.length }}</strong> 条记录，<strong class="font-semibold text-slate-700">{{ currentSheet.headers.length }}</strong> 个字段列</span>
            <span v-if="currentSheet.sourceRound" class="text-slate-400">
              （数据继承自第 {{ currentSheet.sourceRound }} 轮）
            </span>
          </div>

          <div v-if="searchQuery" class="text-xs sm:text-[0.8125rem] text-slate-500">
            筛选出 <strong class="text-blue-600 font-semibold">{{ filteredRows.length }}</strong> 条符合条件
          </div>
        </div>

        <!-- 表格内容 -->
        <div v-if="currentSheet" class="max-h-[660px] overflow-auto">
          <table class="w-full border-collapse text-left text-xs sm:text-sm">
            <thead>
              <tr class="sticky top-0 z-10 border-b border-slate-200/80 bg-slate-50/95 font-semibold text-slate-700 backdrop-blur-xs">
                <th class="w-16 px-4 py-3 text-center font-mono text-xs text-slate-400">行号</th>
                <th
                  v-for="(header, hIdx) in currentSheet.headers"
                  :key="hIdx + '-' + header"
                  class="px-4 py-3 font-semibold whitespace-nowrap text-xs sm:text-sm"
                >
                  {{ header }}
                </th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              <tr
                v-for="(row, rIdx) in filteredRows"
                :key="rIdx"
                class="row-hover transition-colors"
              >
                <td class="px-4 py-3 text-center font-mono text-xs text-slate-400">
                  {{ row.row_number || (rIdx + 1) }}
                </td>
                <td
                  v-for="(header, cIdx) in currentSheet.headers"
                  :key="cIdx + '-' + header"
                  class="px-4 py-3 text-slate-800 leading-normal"
                  :class="isCodeLike(header) ? 'font-mono text-xs sm:text-[0.8125rem]' : ''"
                >
                  <template v-if="isFormula(row.values[cIdx])">
                    <span class="rounded bg-amber-50 px-2 py-0.5 font-mono text-xs text-amber-700 border border-amber-200">
                      {{ row.values[cIdx].formula }}
                    </span>
                  </template>
                  <div
                    v-else-if="hasCellValue(row.values[cIdx])"
                    class="max-w-[480px] whitespace-pre-wrap break-words"
                  >
                    {{ renderCell(row.values[cIdx]) }}
                  </div>
                  <span v-else class="text-slate-300">—</span>
                </td>
              </tr>
            </tbody>
          </table>

          <!-- 无记录或无搜索匹配 -->
          <div v-if="filteredRows.length === 0" class="py-12 text-center">
            <p class="text-sm sm:text-base font-semibold text-slate-600">未找到匹配记录</p>
            <p class="mt-1 text-xs sm:text-sm text-slate-400">
              {{ searchQuery ? '请尝试清除或更改搜索关键字' : '当前工作表暂无数据行' }}
            </p>
          </div>
        </div>
      </AppCard>
    </template>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { AlertCircle, FileSpreadsheet, RotateCw, Search, Sparkles } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import { fetchSystemExtractions, retryAssetSummary } from '../../api'
import { readError } from '../../lib/format'

const props = defineProps({
  systemId: { type: [Number, String], default: null },
  runId: { type: [Number, String], default: null },
  rounds: { type: Array, default: () => [] },
})

const loading = ref(false)
const error = ref('')
const extractions = ref(null)
const retryingSummary = ref(false)
const selectedCategory = ref('all') // 'all' | 'interfaces' | 'assets'
const activeIdx = ref(0)
const searchQuery = ref('')

let pollTimer = null
let pollCount = 0
const MAX_POLLS = 24

const categoryOptions = [
  { label: '全部表格', value: 'all' },
  { label: '接口清单', value: 'interfaces' },
  { label: '系统资产表', value: 'assets' },
]

const workbooks = computed(() => extractions.value?.workbooks || {})
const currentRunNo = computed(() => extractions.value?.run_no || null)

// 轮次查找映射 (id -> run_no)
const runNoMap = computed(() => {
  const map = {}
  props.rounds.forEach((r) => {
    if (r.id) map[r.id] = r.run_no
  })
  return map
})

const hasAnyWorkbookData = computed(() => {
  const wb = workbooks.value
  const validStatus = (s) => ['ready', 'inherited', 'stale', 'failed', 'ambiguous'].includes(s)
  return Boolean(
    (wb.interfaces?.sheets && wb.interfaces.sheets.length > 0) ||
    (wb.assets?.sheets && wb.assets.sheets.length > 0) ||
    wb.assets?.summary?.text ||
    validStatus(wb.interfaces?.status) ||
    validStatus(wb.assets?.status),
  )
})

const assetSummary = computed(() => workbooks.value.assets?.summary || null)

const assetSummarySourceRound = computed(() => {
  const sId = assetSummary.value?.source_run_id
  if (!sId) return null
  return runNoMap.value[sId] || null
})

// 将 interfaces 和 assets 中的 sheets 组合，并过滤掉“填写说明”
const allSheets = computed(() => {
  const list = []
  const ifaces = workbooks.value.interfaces
  if (ifaces?.sheets) {
    const changedSet = new Set([...(ifaces.changes?.changed || []), ...(ifaces.changes?.added || [])])
    ifaces.sheets.forEach((s) => {
      if (!s.name.includes('填写说明')) {
        list.push({
          ...s,
          sourceType: 'interfaces',
          sourceTitle: '接口清单',
          sourceRound: ifaces.source_run_id ? runNoMap.value[ifaces.source_run_id] : null,
          isChanged: changedSet.has(s.name),
        })
      }
    })
  }

  const assets = workbooks.value.assets
  if (assets?.sheets) {
    const changedSet = new Set([...(assets.changes?.changed || []), ...(assets.changes?.added || [])])
    assets.sheets.forEach((s) => {
      if (!s.name.includes('填写说明')) {
        list.push({
          ...s,
          sourceType: 'assets',
          sourceTitle: '系统资产表',
          sourceRound: assets.source_run_id ? runNoMap.value[assets.source_run_id] : null,
          isChanged: changedSet.has(s.name),
        })
      }
    })
  }

  return list
})

const displaySheets = computed(() => {
  if (selectedCategory.value === 'all') return allSheets.value
  return allSheets.value.filter((s) => s.sourceType === selectedCategory.value)
})

watch(selectedCategory, () => {
  activeIdx.value = 0
})

const currentSheet = computed(() => displaySheets.value[activeIdx.value] || null)

const filteredRows = computed(() => {
  if (!currentSheet.value) return []
  const rows = currentSheet.value.rows || []
  const q = searchQuery.value.trim().toLowerCase()
  if (!q) return rows

  return rows.filter((row) => {
    const values = row.values || []
    return values.some((val) => {
      if (val === null || val === undefined) return false
      if (typeof val === 'object' && val.formula) {
        return val.formula.toLowerCase().includes(q)
      }
      return String(val).toLowerCase().includes(q)
    })
  })
})

function isCodeLike(header) {
  return /IP|URL|地址|端口|UUID|MDCN|ID|CPU|内存|磁盘|版本|编号|序号/i.test(header)
}

function hasCellValue(val) {
  return val !== null && val !== undefined && val !== ''
}

function isFormula(val) {
  return typeof val === 'object' && val !== null && Boolean(val.formula)
}

function renderCell(val) {
  if (typeof val === 'boolean') return val ? '是' : '否'
  return String(val)
}

function formatChangesTooltip(changes) {
  if (!changes || changes.status !== 'changed') return ''
  const parts = []
  if (changes.added?.length) parts.push(`新增工作表: ${changes.added.join('、')}`)
  if (changes.changed?.length) parts.push(`变更工作表: ${changes.changed.join('、')}`)
  if (changes.removed?.length) parts.push(`移除工作表: ${changes.removed.join('、')}`)
  return parts.join('\n')
}

function workbookStatusText(status) {
  const map = {
    ready: '本轮解析',
    inherited: '沿用历史',
    stale: '解析异常(沿用旧值)',
    missing: '未提交',
    failed: '解析失败',
    ambiguous: '路径冲突',
  }
  return map[status] || status || '未知'
}

function workbookStatusClass(status) {
  if (status === 'ready') return 'bg-emerald-50 text-emerald-700 border-emerald-200'
  if (status === 'inherited') return 'bg-blue-50 text-blue-700 border-blue-200'
  if (status === 'stale') return 'bg-amber-50 text-amber-700 border-amber-200'
  if (status === 'failed' || status === 'ambiguous') return 'bg-rose-50 text-rose-700 border-rose-200'
  return 'bg-slate-100 text-slate-600 border-slate-200'
}

function summaryStatusText(status) {
  const map = {
    ready: '已生成',
    pending: '排队中',
    generating: '生成中',
    failed: '生成失败',
  }
  return map[status] || status || '未就绪'
}

function summaryStatusBadgeClass(status) {
  if (status === 'ready') return 'bg-emerald-50 text-emerald-700 border-emerald-200/60'
  if (status === 'pending' || status === 'generating') return 'bg-blue-50 text-blue-700 border-blue-200/60'
  if (status === 'failed') return 'bg-rose-50 text-rose-700 border-rose-200/60'
  return 'bg-slate-100 text-slate-600 border-slate-200/60'
}

async function loadData(resetPoll = true) {
  if (!props.systemId) return
  if (resetPoll) {
    pollCount = 0
    loading.value = true
  }
  error.value = ''
  try {
    const res = await fetchSystemExtractions(props.systemId, props.runId)
    extractions.value = res
    schedulePoll()
  } catch (err) {
    error.value = readError(err, '读取标准清单提取数据失败。')
  } finally {
    if (resetPoll) {
      loading.value = false
    }
  }
}

function schedulePoll() {
  clearTimeout(pollTimer)
  const status = assetSummary.value?.status
  if ((status === 'pending' || status === 'generating') && pollCount < MAX_POLLS) {
    pollCount += 1
    pollTimer = setTimeout(() => {
      loadData(false)
    }, 4000)
  }
}

async function handleRetrySummary() {
  const targetRunId = props.runId || extractions.value?.review_run_id
  if (!props.systemId || !targetRunId || retryingSummary.value) return
  retryingSummary.value = true
  try {
    await retryAssetSummary(props.systemId, targetRunId)
    await loadData(false)
  } catch (err) {
    error.value = readError(err, '重试生成概述失败。')
  } finally {
    retryingSummary.value = false
  }
}

watch(
  () => [props.systemId, props.runId],
  () => {
    activeIdx.value = 0
    searchQuery.value = ''
    loadData()
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  clearTimeout(pollTimer)
})
</script>
