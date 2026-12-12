<template>
  <div class="flex flex-col gap-4">
    <div v-if="disabledCode" class="card border border-amber-200/80 bg-amber-50/70 px-5 py-4">
      <p class="text-sm font-semibold text-amber-800">资产检索当前不可用</p>
      <p class="mt-1 text-sm text-amber-700">{{ assetErrorText(disabledCode) }}</p>
    </div>

    <!-- 查询条件：IP/名称精确匹配，不调用 AI -->
    <section class="card p-4">
      <div class="flex flex-wrap items-end gap-3">
        <label class="flex min-w-[220px] flex-1 flex-col gap-1 text-xs font-medium text-slate-500">
          检索内容
          <input
            v-model="query"
            type="search"
            maxlength="255"
            class="h-9 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-2.5 text-sm text-slate-800 shadow-2xs outline-none placeholder:text-slate-400 focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15"
            placeholder="IP、登记名称或系统名称（留空则按类型浏览）"
            @keydown.enter.prevent="search(true)"
          >
        </label>
        <label class="flex min-w-[170px] flex-col gap-1 text-xs font-medium text-slate-500">
          系统
          <select v-model="systemId" class="h-9 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-2.5 text-sm text-slate-700 shadow-2xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15">
            <option value="">全部系统</option>
            <option v-for="system in systems" :key="system.id" :value="String(system.id)">
              {{ system.display_name || system.system_name }}
            </option>
          </select>
        </label>
        <label class="flex min-w-[120px] flex-col gap-1 text-xs font-medium text-slate-500">
          材料域
          <select v-model="reviewDomain" class="h-9 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-2.5 text-sm text-slate-700 shadow-2xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15">
            <option v-for="option in DOMAIN_SCOPE_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>
        <label class="flex min-w-[130px] flex-col gap-1 text-xs font-medium text-slate-500">
          类型
          <select v-model="kind" class="h-9 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-2.5 text-sm text-slate-700 shadow-2xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15">
            <option v-for="option in ASSET_KIND_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>
        <button type="button" class="btn btn-primary h-9 px-4 text-sm" :disabled="loading || Boolean(disabledCode)" @click="search(true)">
          <Search :size="14" /> {{ loading ? '检索中…' : '检索' }}
        </button>
      </div>

      <div v-if="systemId" class="mt-3 border-t border-slate-100 pt-3">
        <div class="flex flex-wrap items-center gap-2">
          <p class="text-xs font-semibold text-slate-500">历史轮次（可选）</p>
          <span class="text-[0.68rem] text-slate-400">只看某一轮登记需同时指定系统；不选则看各域最新已保存轮次</span>
        </div>
        <div v-if="runOptions.length" class="mt-2 flex flex-wrap gap-1.5">
          <button
            v-for="run in runOptions"
            :key="run.id"
            type="button"
            class="rounded-full border px-2.5 py-1 text-xs transition-colors"
            :class="runId === run.id
              ? 'border-blue-300 bg-blue-50 text-blue-700 font-medium'
              : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'"
            @click="runId = runId === run.id ? null : run.id"
          >
            {{ reviewDomainLabel(run.review_domain || run.domain) }} · 第 {{ run.domain_run_no ?? run.run_no }} 轮
          </button>
        </div>
        <p v-else-if="!runsLoading" class="mt-1.5 text-xs text-slate-400">
          {{ systemId ? '该系统暂无审核轮次。' : '选择具体系统后可指定历史轮次。' }}
        </p>
      </div>
    </section>

    <p v-if="error" class="card border border-rose-200 bg-rose-50/80 px-5 py-3 text-sm text-rose-700">{{ error }}</p>

    <template v-if="data">
      <div class="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span>共 <strong class="num font-semibold text-slate-700">{{ data.total ?? 0 }}</strong> 条登记</span>
        <span v-if="rows.length" class="text-slate-300">·</span>
        <span v-if="rows.length">第 {{ pageStart + 1 }}—{{ pageStart + rows.length }} 条</span>
      </div>

      <div v-if="data.truncated" class="rounded-[var(--radius-ctl)] border border-amber-200/70 bg-amber-50/60 px-3 py-2 text-xs text-amber-800">
        结果超过 10000 条上限，仅返回前 10000 条，请限定系统或材料域。
      </div>
      <div v-if="data.warnings?.length" class="rounded-[var(--radius-ctl)] border border-amber-200/70 bg-amber-50/50 px-3 py-2">
        <ul class="space-y-1 text-xs leading-5 text-amber-800">
          <li v-for="(warning, index) in data.warnings" :key="index">· {{ warningText(warning) }}</li>
        </ul>
      </div>
      <div v-if="indexStates.length" class="flex flex-wrap items-center gap-1.5 text-xs">
        <span class="font-medium text-slate-400">索引状态</span>
        <span
          v-for="entry in indexStates"
          :key="`${entry.index_id || entry.review_run_id}-${entry.review_domain}`"
          class="rounded-full border px-2 py-0.5"
          :class="toneClass(assetIndexTone(entry))"
          :title="entry.error_code || ''"
        >
          {{ reviewDomainLabel(entry.review_domain) }} · 台账{{ assetIndexStatusText(entry.assets_status) }} · 文档{{ assetIndexStatusText(entry.documents_status) }}
        </span>
      </div>

      <div v-if="!rows.length && !loading" class="card px-5 py-10 text-center text-sm text-slate-500">
        当前可用台账中未检索到明确记录。未就绪或解析失败的索引不代表材料里没有，请结合索引状态判断。
      </div>

      <ul v-else class="space-y-3">
        <li v-for="item in rows" :key="item.id" class="card p-4">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div class="min-w-0">
              <p class="break-words text-sm font-semibold text-slate-800">{{ item.name || '—' }}</p>
              <p class="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                <span class="rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-600 border border-slate-200/70">{{ assetKindLabel(item.kind) }}</span>
                <span>{{ item.system_name || `系统 #${item.system_id}` }}</span>
                <span class="text-slate-300">·</span>
                <span>{{ reviewDomainLabel(item.review_domain) }}</span>
                <span class="text-slate-300">·</span>
                <span>来源记录 ID #{{ item.review_run_id }}</span>
              </p>
            </div>
          </div>

          <dl v-if="valueEntries(item).length" class="mt-3 grid grid-cols-1 gap-x-4 gap-y-1.5 text-xs sm:grid-cols-2 xl:grid-cols-3">
            <div v-for="entry in valueEntries(item)" :key="entry.key" class="flex min-w-0 items-start gap-1.5">
              <dt class="shrink-0 text-slate-400">{{ entry.key }}</dt>
              <dd class="min-w-0 flex-1 break-words text-slate-700">{{ entry.value }}</dd>
              <button v-if="entry.command" type="button" class="shrink-0 text-slate-300 hover:text-slate-500" title="复制原文（不会执行）" @click="copy(entry.raw)">
                <Copy :size="11" />
              </button>
            </div>
          </dl>

          <p class="mt-2 text-[0.68rem] text-slate-400">
            来源：{{ sourceText(item) }}
          </p>
        </li>
      </ul>

      <div v-if="data.total > PAGE_SIZE" class="flex items-center justify-end gap-2 text-xs text-slate-500">
        <button type="button" class="rounded border border-slate-200 px-2 py-1 disabled:opacity-40" :disabled="loading || pageStart === 0" @click="search(false, -1)">上一页</button>
        <button type="button" class="rounded border border-slate-200 px-2 py-1 disabled:opacity-40" :disabled="loading || pageStart + PAGE_SIZE >= data.total" @click="search(false, 1)">下一页</button>
      </div>
    </template>

    <div v-else-if="!loading && !error && !disabledCode" class="card px-5 py-10 text-center text-sm text-slate-400">
      输入 IP 或名称开始检索，也可以留空，按类型浏览已登记的资产。
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Copy, Search } from 'lucide-vue-next'
import { fetchAssetSearch, fetchSystemRuns } from '../../api'
import {
  ASSET_KIND_OPTIONS,
  DOMAIN_SCOPE_OPTIONS,
  assetErrorText,
  assetIndexStatusText,
  assetIndexTone,
  assetKindLabel,
  assetWarningText,
  readErrorInfo,
  reviewDomainLabel,
  toneClass,
} from '../../lib/format'

defineProps({
  systems: { type: Array, default: () => [] },
})

const PAGE_SIZE = 50
const query = ref('')
const systemId = ref('')
const reviewDomain = ref('all')
const kind = ref('')
const runId = ref(null)
let pendingSearch
const loading = ref(false)
const error = ref('')
const disabledCode = ref('')
const data = ref(null)
const runs = ref([])
const runsLoading = ref(false)

const rows = computed(() => (Array.isArray(data.value?.items) ? data.value.items : []))
const pageStart = computed(() => Number(data.value?.offset) || 0)
const indexStates = computed(() => (Array.isArray(data.value?.index_state) ? data.value.index_state : []))
const runOptions = computed(() => {
  if (!systemId.value) return []
  if (!reviewDomain.value || reviewDomain.value === 'all') return runs.value
  return runs.value.filter((run) => (run.review_domain || run.domain) === reviewDomain.value)
})

function clearSearch() {
  pendingSearch?.abort()
  pendingSearch = null
  loading.value = false
  data.value = null
  error.value = ''
}

watch([query, systemId, reviewDomain, kind, runId], clearSearch)
onBeforeUnmount(clearSearch)

watch(systemId, (_, __, onCleanup) => {
  runId.value = null
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  loadRuns(controller.signal)
})
watch(reviewDomain, () => {
  if (runId.value && !runOptions.value.some((run) => run.id === runId.value)) runId.value = null
})

async function loadRuns(signal) {
  runsLoading.value = false
  runs.value = []
  if (!systemId.value) return
  runsLoading.value = true
  try {
    const result = await fetchSystemRuns(Number(systemId.value), { review_domain: 'all' }, signal)
    if (!signal.aborted) runs.value = result.runs || []
  } catch (_err) {
    if (!signal.aborted) runs.value = []
  } finally {
    if (!signal.aborted) runsLoading.value = false
  }
}

async function search(reset, pageStep = 0) {
  if (loading.value) return
  const controller = new AbortController()
  pendingSearch = controller
  const params = {
    query: query.value.trim(),
    review_domain: reviewDomain.value,
    offset: reset ? 0 : Math.max(0, pageStart.value + pageStep * PAGE_SIZE),
    limit: PAGE_SIZE,
  }
  if (systemId.value) params.system_id = Number(systemId.value)
  if (kind.value) params.kind = kind.value
  if (systemId.value && runId.value) params.run_id = runId.value
  loading.value = true
  error.value = ''
  try {
    const result = await fetchAssetSearch(params, controller.signal)
    if (!controller.signal.aborted) data.value = result
  } catch (err) {
    if (controller.signal.aborted) return
    const info = readErrorInfo(err, '检索失败，请稍后重试。')
    if (['ASSET_QA_DISABLED', 'ASSET_QA_POSTGRESQL_REQUIRED', 'ASSET_QA_NOT_READY'].includes(info.code)) {
      disabledCode.value = info.code
      data.value = null
    } else {
      error.value = info.retryAfter ? `${info.message}（请等待 ${info.retryAfter} 秒后重试）` : info.message
    }
  } finally {
    if (pendingSearch === controller) {
      pendingSearch = null
      loading.value = false
    }
  }
}

function valueEntries(item) {
  const values = item?.values
  if (!values || typeof values !== 'object' || Array.isArray(values)) return []
  return Object.entries(values).map(([key, value]) => ({
    key,
    raw: value,
    value: cellText(value),
    command: /命令/.test(key),
  }))
}

function cellText(value) {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'object') {
    try { return JSON.stringify(value) } catch (_error) { return '—' }
  }
  return String(value)
}

function sourceText(item) {
  const source = item?.source || {}
  const parts = []
  if (source.source_file) parts.push(source.source_file)
  if (source.section) parts.push(source.section)
  if (source.sheet) parts.push(source.sheet)
  if (source.row_number) parts.push(`第 ${source.row_number} 行`)
  if (source.extraction_status && source.extraction_status !== 'ready') parts.push(`解析状态 ${source.extraction_status}`)
  return parts.join(' · ') || '—'
}

function warningText(warning) {
  const text = assetWarningText(warning)
  if (warning?.host) return `${text}（主机 ${warning.host}）`
  return text
}

async function copy(value) {
  const text = value === null || value === undefined ? '' : String(value)
  if (!text) return
  try { await navigator.clipboard.writeText(text) } catch (_error) {
    // 复制失败不影响展示；命令只复制，绝不执行。
  }
}
</script>
