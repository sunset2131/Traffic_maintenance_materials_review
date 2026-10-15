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
    <div v-else-if="!hasAnyWorkbookData" class="rounded-[var(--radius-card)] border border-dashed border-slate-200/90 bg-white/50 p-12 text-center">
      <div class="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
        <FileSpreadsheet :size="24" />
      </div>
      <p class="mt-3 text-sm font-semibold text-slate-700">暂无标准清单提取数据</p>
      <p class="mx-auto mt-1 max-w-md text-xs text-slate-400">
        本功能自动提取 B/M/S 应用系统模板中的《接口清单》《系统资产表》（均可另含可选的《容器K8S资产表》），以及 S 域 OS 纳管模板中的《交维设备清单》《主机账号清单》。当前轮次尚未检测到匹配的标准 Excel 文件。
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
            <!-- 提取快照 Excel：概览加各来源工作簿/Sheet，保留原字段与原值 -->
            <button
              type="button"
              class="btn h-8 px-3 text-xs text-slate-700"
              :disabled="downloadingXlsx || !hasAnyWorkbookData"
              @click="downloadXlsx"
            >
              <Download :size="13" :class="downloadingXlsx && 'animate-pulse'" />
              {{ downloadingXlsx ? '导出中…' : '下载提取表' }}
            </button>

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

        <!-- 下载失败提示：错误正文是 JSON blob，需单独解析 -->
        <p v-if="downloadError" class="border-t border-slate-100 bg-rose-50/80 px-5 py-2 text-xs text-rose-700">
          {{ downloadError }}
        </p>

        <!-- 工作簿来源元信息栏 -->
        <div
          class="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-slate-100 bg-slate-50/40 px-5 py-2.5 text-xs"
        >
          <span class="font-medium text-slate-400">数据来源</span>
          <div
            v-for="item in metaWorkbooks"
            :key="item.key"
            class="flex flex-wrap items-center gap-1.5"
          >
            <span class="font-semibold text-slate-700">{{ item.label }}</span>
            <span class="rounded px-1.5 py-0.5 text-[0.7rem] font-medium border" :class="workbookStatusClass(item.data.status)">
              {{ workbookStatusText(item.data.status) }}
            </span>
            <span class="max-w-64 truncate text-slate-400" :title="item.data.source_file">{{ item.data.source_file || '未提交' }}</span>
            <span v-if="item.data.changes?.status === 'changed'" class="rounded bg-amber-50 px-1.5 py-0.5 text-[0.7rem] text-amber-700 border border-amber-200" :title="formatChangesTooltip(item.data.changes)">
              有变更
            </span>
            <span v-else-if="item.data.changes?.status === 'baseline'" class="text-[0.7rem] text-slate-400" title="本轮为该工作簿的首轮基准数据">
              首轮基准
            </span>
            <span v-if="item.data.error?.message" class="text-rose-600">
              （{{ item.data.error.message }}）
            </span>
          </div>
        </div>

        <!-- Sheet 页签选择栏：工作表较多时换行铺开，不横向滚动，避免页签被挤出屏幕 -->
        <div class="flex flex-wrap items-center gap-2 border-t border-slate-100 bg-slate-50/70 px-4 py-2.5">
          <button
            v-for="(item, idx) in displaySheets"
            :key="item.sourceType + '-' + item.name"
            type="button"
            class="flex min-w-0 max-w-full items-center gap-1.5 rounded-[var(--radius-ctl)] px-3 py-1.5 text-xs sm:text-[0.8125rem] font-medium transition-[background-color,color]"
            :class="activeIdx === idx
              ? 'bg-blue-600 text-white font-semibold shadow-xs'
              : 'bg-white/90 text-slate-600 shadow-[inset_0_0_0_1px_rgba(226,232,240,0.85)] hover:bg-white hover:text-slate-900'"
            @click="activeIdx = idx"
          >
            <FileSpreadsheet :size="14" class="shrink-0" :class="activeIdx === idx ? 'text-white' : 'text-blue-500'" />
            <span class="truncate text-xs sm:text-[0.8125rem] font-medium" :title="item.name">{{ item.name }}</span>
            <span
              class="shrink-0 rounded-full px-1.5 py-0.5 text-[0.68rem] leading-none"
              :class="activeIdx === idx ? 'bg-white/20 text-white' : 'bg-slate-100 text-slate-500'"
            >
              {{ item.row_count }}
            </span>
            <span
              v-if="item.isChanged"
              class="h-1.5 w-1.5 shrink-0 rounded-full"
              :class="activeIdx === idx ? 'bg-amber-300' : 'bg-amber-500'"
              title="本轮相较历史有变更"
            />
          </button>

          <span v-if="displaySheets.length === 0" class="py-1.5 text-xs sm:text-sm text-slate-400">
            当前分类下无可用工作表
          </span>
        </div>

        <!-- 当前选中 Sheet 基础信息栏 -->
        <div
          v-if="currentSheet"
          class="flex flex-wrap items-center justify-between gap-3 border-t border-b border-slate-100 bg-white px-5 py-3 text-xs sm:text-[0.8125rem] text-slate-500"
        >
          <div class="flex flex-wrap items-center gap-2.5">
            <span class="text-sm sm:text-[0.9375rem] font-bold text-slate-800">{{ currentSheet.name }}</span>
            <span class="rounded bg-blue-50/80 px-2 py-0.5 text-xs font-medium text-blue-700 border border-blue-200/60">
              {{ currentSheet.sourceTitle }}
            </span>
            <span>共 <strong class="font-semibold text-slate-700">{{ currentSheet.row_count }}</strong> 条记录 · <strong class="font-semibold text-slate-700">{{ currentSheet.headers.length }}</strong> 个字段列</span>
            <span
              v-if="currentSheet.sourceType === 'accounts'"
              class="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-500 border border-slate-200/60"
              title="密码、口令、登录密码列在服务端提取前已剔除，不进入提取快照"
            >
              密码列已屏蔽
            </span>
            <span v-if="currentSheet.sourceRound" class="text-slate-400">
              （继承自第 {{ currentSheet.sourceRound }} 轮）
            </span>
          </div>

          <div v-if="searchQuery" class="text-xs sm:text-[0.8125rem] text-slate-500">
            筛选出 <strong class="text-blue-600 font-semibold">{{ totalRows }}</strong> 条符合条件
          </div>
        </div>

        <!-- 表格内容：首列名称/标识与行号突出，长表头支持折行展示主标题与括号说明 -->
        <div v-if="currentSheet" class="max-h-[680px] overflow-auto">
          <table class="w-full border-separate border-spacing-0 text-left text-xs sm:text-[0.8125rem]">
            <thead>
              <tr class="sticky top-0 z-20 font-semibold text-slate-700">
                <th class="sticky left-0 z-30 w-14 border-b border-r border-slate-200/80 bg-slate-100 px-3 py-2.5 text-center font-mono text-xs text-slate-500">
                  #
                </th>
                <th
                  v-for="(header, hIdx) in currentSheet.headers"
                  :key="hIdx + '-' + header"
                  class="border-b border-r border-slate-200/70 bg-slate-100 px-3.5 py-2.5 align-top last:border-r-0"
                  :class="isKeyColumn(header, hIdx) ? 'bg-blue-50 text-slate-900 min-w-[128px]' : 'min-w-[88px]'"
                >
                  <div class="font-semibold leading-snug text-slate-800 whitespace-nowrap">
                    {{ splitHeader(header).title }}
                  </div>
                  <div
                    v-if="splitHeader(header).sub"
                    class="mt-0.5 text-[0.68rem] font-normal leading-tight text-slate-400 whitespace-normal max-w-[180px]"
                  >
                    {{ splitHeader(header).sub }}
                  </div>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(row, rIdx) in filteredRows"
                :key="rIdx"
                class="group transition-colors hover:bg-blue-50/40"
                :class="rIdx % 2 === 1 ? 'bg-slate-50/45' : 'bg-white'"
              >
                <td
                  class="sticky left-0 z-10 border-b border-r border-slate-100 px-3 py-2.5 text-center font-mono text-xs text-slate-400 group-hover:bg-blue-50"
                  :class="rIdx % 2 === 1 ? 'bg-slate-50' : 'bg-white'"
                >
                  {{ row.row_number || (rIdx + 1) }}
                </td>
                <td
                  v-for="(header, cIdx) in currentSheet.headers"
                  :key="cIdx + '-' + header"
                  class="border-b border-r border-slate-100/90 px-3.5 py-2.5 align-top leading-relaxed last:border-r-0"
                  :class="cellClass(header, cIdx)"
                >
                  <template v-if="isFormula(row.values[cIdx])">
                    <span class="rounded bg-amber-50 px-2 py-0.5 font-mono text-xs text-amber-700 border border-amber-200">
                      {{ row.values[cIdx].formula }}
                    </span>
                  </template>
                  <template v-else-if="hasCellValue(row.values[cIdx])">
                    <span
                      v-if="isAddressColumn(header)"
                      class="inline-block rounded bg-slate-100/90 px-2 py-0.5 font-mono text-xs font-medium text-slate-800 border border-slate-200/70 break-all"
                    >
                      {{ renderCell(row.values[cIdx]) }}
                    </span>
                    <div
                      v-else
                      class="max-w-[380px] whitespace-pre-wrap break-words"
                    >
                      {{ renderCell(row.values[cIdx]) }}
                    </div>
                  </template>
                  <span v-else class="text-slate-300 select-none">—</span>
                </td>
              </tr>
            </tbody>
          </table>

          <!-- 无记录或无搜索匹配 -->
          <div v-if="rowLoading" class="py-6 text-center text-sm text-slate-400">正在读取记录…</div>
          <div v-else-if="rowError" class="py-6 text-center text-sm text-rose-600">{{ rowError }} <button type="button" class="ml-2 text-blue-600" @click="loadRows">重试</button></div>
          <div v-else-if="filteredRows.length === 0" class="py-12 text-center">
            <p class="text-sm sm:text-base font-semibold text-slate-600">未找到匹配记录</p>
            <p class="mt-1 text-xs sm:text-sm text-slate-400">
              {{ searchQuery ? '请尝试清除或更改搜索关键字' : '当前工作表暂无数据行' }}
            </p>
          </div>
        </div>
        <div v-if="currentSheet" class="flex items-center justify-end gap-3 border-t border-slate-100 px-5 py-3 text-xs text-slate-500">
          <span>第 {{ page + 1 }} / {{ Math.max(1, Math.ceil(totalRows / PAGE_SIZE)) }} 页 · 每页 {{ PAGE_SIZE }} 条</span>
          <button type="button" class="rounded border px-2 py-1 disabled:opacity-40" :disabled="rowLoading || page === 0" @click="page -= 1">上一页</button>
          <button type="button" class="rounded border px-2 py-1 disabled:opacity-40" :disabled="rowLoading || (page + 1) * PAGE_SIZE >= totalRows" @click="page += 1">下一页</button>
        </div>
      </AppCard>
    </template>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { AlertCircle, Download, FileSpreadsheet, RotateCw, Search, Sparkles } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import { downloadSystemExtractionsXlsx, fetchExtractionMetadata, fetchExtractionRows, fetchAssetSummary, retryAssetSummary } from '../../api'
import { readBlobError, readError, saveBlob } from '../../lib/format'

const props = defineProps({
  systemId: { type: [Number, String], default: null },
  runId: { type: [Number, String], default: null },
  rounds: { type: Array, default: () => [] },
})

const loading = ref(false)
const error = ref('')
const extractions = ref(null)
const retryingSummary = ref(false)
const downloadingXlsx = ref(false)
const downloadError = ref('')
const selectedCategory = ref('all') // 'all' 或 WORKBOOK_LABELS 中的工作簿类型
const activeIdx = ref(0)
const searchQuery = ref('')
const page = ref(0)
const PAGE_SIZE = 100
const pageRows = ref([])
const totalRows = ref(0)
const rowLoading = ref(false)
const rowError = ref('')
let dataController = null
let rowsController = null
let searchTimer = null

let pollTimer = null
let pollCount = 0
const MAX_POLLS = 24

// 后端按审核类别返回工作簿：BM/S 为接口清单与系统资产表（两域都可另含可选的容器 K8S），OS 为交维设备清单与主机账号清单。
const WORKBOOK_LABELS = {
  interfaces: '接口清单',
  assets: '系统资产表',
  k8s: '容器 K8S 资产表',
  devices: '交维设备清单',
  accounts: '主机账号清单',
}

const workbooks = computed(() => extractions.value?.workbooks || {})

// 只列出后端实际返回的工作簿；不属于当前域、或未提交的工作簿整个键都不存在。
const categoryOptions = computed(() => [
  { label: '全部表格', value: 'all' },
  ...Object.entries(WORKBOOK_LABELS)
    .filter(([kind]) => workbooks.value[kind])
    .map(([kind, label]) => ({ label, value: kind })),
])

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
  const kinds = Object.keys(WORKBOOK_LABELS)
  const validStatus = (s) => ['ready', 'inherited', 'stale', 'failed', 'ambiguous'].includes(s)
  return Boolean(
    kinds.some((kind) => wb[kind]?.sheets?.length) ||
    wb.assets?.summary?.text ||
    kinds.some((kind) => validStatus(wb[kind]?.status)),
  )
})

// 元信息栏逐项展示各工作簿来源与状态。
const metaWorkbooks = computed(() => Object.entries(WORKBOOK_LABELS)
  .filter(([kind]) => workbooks.value[kind])
  .map(([kind, label]) => ({ key: kind, label, data: workbooks.value[kind] })))

const assetSummary = computed(() => workbooks.value.assets?.summary || null)

const assetSummarySourceRound = computed(() => {
  const sId = assetSummary.value?.source_run_id
  if (!sId) return null
  return runNoMap.value[sId] || null
})

// 将各工作簿的 sheets 组合成台账；填写说明不属于台账内容，统一过滤。
const allSheets = computed(() => {
  const list = []
  Object.entries(WORKBOOK_LABELS).forEach(([kind, label]) => {
    const workbook = workbooks.value[kind]
    if (!workbook?.sheets) return
    const changedSet = new Set([...(workbook.changes?.changed || []), ...(workbook.changes?.added || [])])
    workbook.sheets.forEach((sheet) => {
      if (sheet.name.includes('填写说明')) return
      list.push({
        ...sheet,
        sourceType: kind,
        sourceTitle: label,
        sourceRound: workbook.source_run_id ? runNoMap.value[workbook.source_run_id] : null,
        isChanged: changedSet.has(sheet.name),
      })
    })
  })
  return list
})

const displaySheets = computed(() => {
  if (selectedCategory.value === 'all') return allSheets.value
  return allSheets.value.filter((s) => s.sourceType === selectedCategory.value)
})

watch(selectedCategory, () => {
  activeIdx.value = 0
})

// 换轮次后某些工作簿可能不再返回，回落到全部表格，避免停在空分类。
watch(categoryOptions, (options) => {
  if (!options.some((option) => option.value === selectedCategory.value)) {
    selectedCategory.value = 'all'
  }
})

const currentSheet = computed(() => displaySheets.value[activeIdx.value] || null)

const filteredRows = computed(() => pageRows.value)

async function loadRows() {
  rowsController?.abort()
  const controller = new AbortController()
  rowsController = controller
  pageRows.value = []
  rowError.value = ''
  const sheet = currentSheet.value
  const runId = extractions.value?.review_run_id
  if (!sheet || !runId) {
    totalRows.value = 0
    rowLoading.value = false
    return
  }
  rowLoading.value = true
  try {
    const result = await fetchExtractionRows(props.systemId, {
      run_id: runId, workbook_type: sheet.sourceType, sheet_name: sheet.name,
      offset: page.value * PAGE_SIZE, limit: PAGE_SIZE, q: searchQuery.value.trim(),
    }, controller.signal)
    if (controller.signal.aborted) return
    pageRows.value = result.rows
    totalRows.value = result.total
  } catch (err) {
    if (!controller.signal.aborted) rowError.value = readError(err, '读取工作表失败。')
  } finally {
    if (rowsController === controller) rowLoading.value = false
  }
}

watch(currentSheet, () => { clearTimeout(searchTimer); page.value = 0; loadRows() })
watch(page, loadRows)
watch(searchQuery, () => {
  rowsController?.abort()
  rowLoading.value = true
  pageRows.value = []
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => { page.value = 0; loadRows() }, 300)
})

// 将包含换行或括号说明的长表头拆分为主标题与副标题，避免列宽被长说明撑开。
function splitHeader(raw) {
  const text = String(raw || '').trim()
  if (!text) return { title: '—', sub: '' }
  const lines = text.split(/\r?\n/).map((s) => s.trim()).filter(Boolean)
  if (lines.length > 1) {
    return { title: lines[0], sub: lines.slice(1).join(' ') }
  }
  const match = text.match(/^(.+?)\s*([（(][^）)]+[）)])$/)
  if (match && match[1].length >= 2) {
    return { title: match[1].trim(), sub: match[2].trim() }
  }
  return { title: text, sub: '' }
}

// 关键实体列（主机名、各类名称、模块名、用户名、网段）加粗突出，作为扫读锚点。
// 序号只是行序不承载信息，明确排除；其余工作表首列通常也是该表的实体标识，作为兜底。
function isKeyColumn(header, idx) {
  const h = String(header || '')
  if (/^(序号|编号)$/.test(h.trim())) return false
  if (/主机名|名称|模块名|用户名|帐号名|IP网段/.test(h)) return true
  return idx === 0
}

// IP、VIP、URL、网段等地址列以浅底胶囊等宽样式突出。
function isAddressColumn(header) {
  const h = String(header || '')
  return /\bIP\b|IPV4|VIP|URL|网段|映射地址/i.test(h)
}

function isCodeLike(header) {
  return /IP|URL|地址|端口|UUID|MDCN|ID|CPU|内存|磁盘|版本|编号|序号|目录|路径|命令|vg|lv/i.test(header)
}

function cellClass(header, idx) {
  const classes = []
  if (isKeyColumn(header, idx)) {
    classes.push('font-semibold text-slate-900')
  } else {
    classes.push('text-slate-700')
  }
  if (isCodeLike(header) && !isAddressColumn(header)) {
    classes.push('font-mono text-xs')
  }
  return classes.join(' ')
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
  dataController?.abort()
  clearTimeout(pollTimer)
  const controller = new AbortController()
  dataController = controller
  if (resetPoll) {
    pollCount = 0
    loading.value = true
  }
  error.value = ''
  try {
    clearTimeout(searchTimer)
    const res = await fetchExtractionMetadata(props.systemId, props.runId, controller.signal)
    if (controller.signal.aborted) return
    extractions.value = res
    schedulePoll()
  } catch (err) {
    if (!controller.signal.aborted) error.value = readError(err, '读取标准清单提取数据失败。')
  } finally {
    if (resetPoll && dataController === controller) {
      loading.value = false
    }
  }
}

async function pollSummary() {
  const systemId = props.systemId
  const runId = extractions.value?.review_run_id
  const controller = dataController
  if (!runId || !controller || controller.signal.aborted) return
  try {
    const result = await fetchAssetSummary(systemId, runId, controller.signal)
    if (controller.signal.aborted || dataController !== controller) return
    if (extractions.value?.workbooks.assets) extractions.value.workbooks.assets.summary = result.summary
    rowError.value = ''
  } catch (err) {
    if (!controller.signal.aborted) rowError.value = readError(err, '读取概述状态失败。')
  }
  if (!controller.signal.aborted) schedulePoll()
}

function schedulePoll() {
  clearTimeout(pollTimer)
  const status = assetSummary.value?.status
  if ((status === 'pending' || status === 'generating') && pollCount < MAX_POLLS) {
    pollCount += 1
    pollTimer = setTimeout(() => {
      pollSummary()
    }, 4000)
  }
}

async function downloadXlsx() {
  if (!props.systemId || downloadingXlsx.value) return
  downloadingXlsx.value = true
  downloadError.value = ''
  try {
    const { blob, filename } = await downloadSystemExtractionsXlsx(props.systemId, extractions.value?.review_run_id || props.runId)
    saveBlob(blob, filename)
  } catch (err) {
    // 下载失败只提示本行，避免整页被错误卡片替换掉。
    downloadError.value = await readBlobError(err, '提取信息表下载失败。')
  } finally {
    downloadingXlsx.value = false
  }
}

async function handleRetrySummary() {
  const targetRunId = props.runId || extractions.value?.review_run_id
  if (!props.systemId || !targetRunId || retryingSummary.value) return
  retryingSummary.value = true
  try {
    await retryAssetSummary(props.systemId, targetRunId)
    if (extractions.value?.workbooks.assets) extractions.value.workbooks.assets.summary.status = 'pending'
    pollCount = 0
    await pollSummary()
  } catch (err) {
    error.value = readError(err, '重试生成概述失败。')
  } finally {
    retryingSummary.value = false
  }
}

watch(
  () => [props.systemId, props.runId],
  () => {
    rowsController?.abort()
    extractions.value = null
    activeIdx.value = 0
    searchQuery.value = ''
    downloadError.value = ''
    loadData()
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  clearTimeout(pollTimer)
  clearTimeout(searchTimer)
  dataController?.abort()
  rowsController?.abort()
})
</script>
