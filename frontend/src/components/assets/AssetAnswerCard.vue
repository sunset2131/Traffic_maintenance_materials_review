<template>
  <div class="min-w-0 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
    <div class="flex flex-wrap items-center gap-2">
      <span class="badge" :class="toneClass(statusMeta.tone)">{{ statusMeta.text }}</span>
      <span v-if="message.error_code && !['failed', 'expired'].includes(message.status)" class="text-xs text-rose-600">{{ assetErrorText(message.error_code) }}</span>
      <span class="ml-auto text-xs text-slate-400">{{ formatDate(message.created_at) }}</span>
    </div>

    <!-- 处理中只展示后端给的阶段，不编造百分比 -->
    <div v-if="isActive" class="mt-3 flex flex-wrap items-center gap-2 text-sm text-slate-600">
      <LoaderCircle :size="16" class="animate-spin text-blue-500" />
      <span>{{ activeHint }}</span>
      <button type="button" class="btn btn-ghost ml-auto h-7 px-2 text-xs text-rose-600 hover:text-rose-700" @click="$emit('cancel', message)">
        取消
      </button>
    </div>
    <div v-else-if="message.status === 'failed'" class="mt-3 rounded-[var(--radius-ctl)] border border-rose-200/70 bg-rose-50/60 px-3 py-2 text-sm text-rose-700">
      <p>{{ assetErrorText(message.error_code) }}</p>
      <button v-if="message.question" type="button" class="btn btn-soft mt-2 h-7 px-2 text-xs" @click="$emit('retry', message)">用原问题重新提问</button>
    </div>
    <div v-else-if="message.status === 'expired'" class="mt-3 rounded-[var(--radius-ctl)] border border-slate-200/70 bg-slate-50 px-3 py-2 text-sm text-slate-600">
      <p>这次问答的结果已过期，服务端不再保留，请重新提问。</p>
      <button v-if="message.question" type="button" class="btn btn-soft mt-2 h-7 px-2 text-xs" @click="$emit('retry', message)">用原问题重新提问</button>
    </div>
    <div v-else-if="message.status === 'cancelled'" class="mt-3 text-sm text-slate-500">已取消本次问答。</div>
    <p v-if="message.errorText" class="mt-2 text-xs text-amber-600">{{ message.errorText }}</p>

    <AssetProcessingTrace :progress="message.progress" :active="isActive" />

    <div v-if="result" class="mt-3 space-y-4">
      <div>
        <AssetAnswerText v-if="result.answer" :text="result.answer" :active="isActive" :status="message.status" :animate="wasActive" />
        <p v-else-if="message.status === 'succeeded'" class="text-sm text-slate-500">当前可用台账中未检索到明确记录。</p>
      </div>

      <div v-if="scopeChips.length" class="flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
        <span class="font-medium text-slate-400">查询范围</span>
        <span v-for="chip in scopeChips" :key="chip" class="rounded-full border border-slate-200/70 bg-slate-50 px-2 py-0.5">{{ chip }}</span>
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

      <div v-if="missingFields.length" class="flex flex-wrap items-center gap-1.5 text-xs">
        <span class="font-medium text-slate-400">未提供的字段</span>
        <span v-for="entry in missingFields" :key="entry.field" class="rounded-full border border-slate-200/70 bg-slate-50 px-2 py-0.5 text-slate-600">
          {{ entry.field }}<span v-if="entry.reason" class="text-slate-400">（{{ entry.reason }}）</span>
        </span>
      </div>

      <div v-if="conflicts.length" class="rounded-[var(--radius-ctl)] border border-amber-200/70 bg-white px-3 py-2">
        <p class="text-xs font-semibold text-amber-700">不同域登记有差异，未自动选择其中一个</p>
        <ul class="mt-1.5 space-y-2">
          <li v-for="(conflict, index) in conflicts" :key="index" class="text-xs leading-5 text-slate-600">
            <span class="font-semibold text-slate-700">{{ conflict.name || '—' }} · {{ conflict.field }}</span>
            <span v-for="(record, recordIndex) in conflict.records || []" :key="recordIndex" class="ml-2 inline-block rounded bg-slate-50 px-1.5 py-0.5">
              {{ reviewDomainLabel(record.review_domain) }}：{{ cellText(record.value) }}
            </span>
          </li>
        </ul>
      </div>

      <section v-for="(table, index) in tables" :key="table.id" class="overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/70">
        <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/70 bg-slate-50/50 px-3 py-2">
          <p class="text-xs font-semibold text-slate-600">{{ tableTitle(table, index) }}</p>
          <p class="text-[0.68rem] text-slate-400">已显示 {{ rowsOf(table).length }} / {{ table.total ?? rowsOf(table).length }} 条</p>
        </div>
        <div class="overflow-x-auto">
          <table class="w-full border-separate border-spacing-0 text-left text-xs">
            <thead>
              <tr>
                <th
                  v-for="column in table.columns || []"
                  :key="column.key"
                  class="whitespace-nowrap border-b border-r border-slate-200/70 bg-slate-50/50 px-3 py-2 font-semibold text-slate-500 last:border-r-0"
                >
                  {{ column.label }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, rowIndex) in rowsOf(table)" :key="rowIndex" class="hover:bg-blue-50/30" :class="rowIndex % 2 === 1 ? 'bg-slate-50/40' : ''">
                <td
                  v-for="column in table.columns || []"
                  :key="column.key"
                  class="border-b border-r border-slate-100 px-3 py-2 align-top text-slate-700 last:border-r-0"
                >
                  <span v-if="isCommandColumn(column.label)" class="flex items-start gap-1.5">
                    <code class="block max-w-[420px] whitespace-pre-wrap break-words font-mono text-[0.72rem]">{{ cellText(row[column.key]) }}</code>
                    <button type="button" class="shrink-0 text-slate-400 transition-colors hover:text-slate-600" title="复制原文（不会执行）" @click="copy(row[column.key], `t-${table.id}-${rowIndex}-${column.key}`)">
                      <Copy :size="12" />
                    </button>
                    <span v-if="copiedKey === `t-${table.id}-${rowIndex}-${column.key}`" class="shrink-0 text-[0.68rem] text-emerald-600">已复制</span>
                  </span>
                  <span v-else class="block max-w-[380px] whitespace-pre-wrap break-words">{{ cellText(row[column.key]) }}</span>
                </td>
              </tr>
              <tr v-if="!rowsOf(table).length">
                <td :colspan="(table.columns || []).length || 1" class="px-3 py-6 text-center text-slate-400">无记录</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="hasMoreRows(table) || tableError[table.id]" class="border-t border-slate-200/70 px-3 py-2 text-center">
          <button type="button" class="btn btn-ghost h-7 px-2 text-xs" :disabled="tableLoading[table.id]" @click="loadMoreRows(table)">
            {{ tableLoading[table.id] ? '加载中…' : '加载更多' }}
          </button>
          <p v-if="tableError[table.id]" class="mt-1 text-xs text-rose-600">{{ tableError[table.id] }}</p>
        </div>
      </section>

      <section v-if="candidates.length">
        <div class="flex flex-wrap items-center gap-2">
          <h4 class="text-xs font-semibold text-slate-500">
            {{ needsClarification ? '请确认要查询的对象' : '匹配到多个对象（仅提示，不自动选择）' }}
          </h4>
          <span class="text-[0.68rem] text-slate-400">共 {{ candidates.length }} 个</span>
        </div>
        <div class="mt-2 flex flex-wrap gap-2">
          <button
            v-for="candidate in candidates"
            :key="candidate.id"
            type="button"
            class="rounded-full border px-3 py-1 text-xs transition-colors"
            :class="needsClarification
              ? 'border-blue-200 bg-blue-50/70 text-blue-700 hover:bg-blue-100/70'
              : 'border-slate-200 bg-slate-50 text-slate-600'"
            :disabled="!needsClarification"
            :title="needsClarification ? '确认后按该对象继续查询' : '继续追问时会自动定位，无需手动选择'"
            @click="needsClarification && $emit('confirm', message, candidate)"
          >
            {{ candidateLabel(candidate) }}
          </button>
        </div>
        <div v-if="needsClarification && candidateHasMore" class="mt-2">
          <button type="button" class="btn btn-ghost h-7 px-2 text-xs" :disabled="candidateLoading" @click="loadMoreCandidates">
            {{ candidateLoading ? '加载中…' : '加载更多候选' }}
          </button>
        </div>
        <p v-if="candidateError" class="mt-1 text-xs text-rose-600">{{ candidateError }}</p>
      </section>

      <section v-if="allSources.length">
        <div class="flex flex-wrap items-center gap-2">
          <h4 class="text-xs font-semibold text-slate-500">引用来源（{{ allSources.length }}）</h4>
          <span v-if="hiddenSourceCount > 0 && !sourcesExpanded" class="text-[0.68rem] text-slate-400">默认展示前 {{ SOURCE_PREVIEW }} 条</span>
        </div>
        <ul v-if="visibleLinkedSources.length" class="mt-2 overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/70">
          <li v-for="source in visibleLinkedSources" :key="source.id" class="border-b border-slate-100 last:border-0">
            <button type="button" class="row row-hover flex w-full items-start gap-2 text-left" @click="openSource(source)">
              <FileText :size="13" class="mt-0.5 shrink-0 text-slate-400" />
              <span class="min-w-0 flex-1">
                <span class="block text-xs font-medium text-slate-700">{{ sourceTitle(source) }}</span>
                <span class="mt-0.5 block truncate text-[0.68rem] text-slate-400">{{ sourceSummary(source) }}</span>
              </span>
              <ChevronRight :size="13" class="mt-0.5 shrink-0 text-slate-300" />
            </button>
          </li>
        </ul>
        <div v-if="visiblePlainSources.length" class="mt-2 flex flex-wrap gap-1.5">
          <span v-for="(source, index) in visiblePlainSources" :key="index" class="rounded-full border border-slate-200/70 bg-slate-50 px-2 py-0.5 text-xs text-slate-600">
            {{ reviewDomainLabel(source.review_domain) }} · 轮次 #{{ source.review_run_id }}
          </span>
        </div>
        <button
          v-if="allSources.length > SOURCE_PREVIEW"
          type="button"
          class="btn btn-ghost mt-1.5 h-7 px-2 text-xs text-blue-600"
          :aria-expanded="sourcesExpanded"
          @click="sourcesExpanded = !sourcesExpanded"
        >
          {{ sourcesExpanded ? '收起' : `展开全部 ${allSources.length} 条` }}
        </button>
      </section>

      <section v-if="supplements.length">
        <h4 class="text-xs font-semibold text-slate-500">手册补充（台账字段为空时才查手册）</h4>
        <ul class="mt-2 overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/70 divide-hair">
          <li v-for="(item, index) in supplements" :key="index" class="flex flex-wrap items-start gap-2 px-3 py-2 text-xs">
            <span class="font-medium text-slate-700">{{ item.field }}</span>
            <span class="min-w-0 flex-1 whitespace-pre-wrap break-words text-slate-600">{{ item.value }}</span>
            <span class="shrink-0 rounded-full border px-2 py-0.5" :class="item.applicability === 'host' ? 'border-emerald-200/70 bg-emerald-50 text-emerald-700' : 'border-amber-200/70 bg-amber-50 text-amber-700'">
              {{ item.applicability === 'host' ? '适用于该主机' : '系统级说明，未确认适用于该主机' }}
            </span>
          </li>
        </ul>
      </section>

      <section v-if="progressRows.length">
        <h4 class="text-xs font-semibold text-slate-500">交维进度（按域）</h4>
        <div class="mt-2 grid gap-2 sm:grid-cols-2">
          <div v-for="entry in progressRows" :key="`${entry.system_id || ''}-${entry.review_domain}-${entry.review_run_id}`" class="rounded-[var(--radius-ctl)] border border-slate-200/70 px-3 py-2">
            <div class="flex flex-wrap items-center gap-2 text-xs">
              <span v-if="entry.system_name" class="font-semibold text-slate-700">{{ entry.system_name }}</span>
              <span class="font-semibold text-slate-700">{{ reviewDomainLabel(entry.review_domain) }}</span>
              <span class="badge" :class="toneClass(entry.status === 'passed' ? 'ok' : 'bad')">{{ entry.status === 'passed' ? '已通过' : '未通过' }}</span>
              <span class="text-slate-400">通过 {{ entry.passed ?? 0 }} / {{ entry.total ?? 0 }}</span>
            </div>
            <ul v-if="entry.failed_items?.length" class="mt-1.5 space-y-1 text-xs leading-5 text-slate-600">
              <li v-for="(item, itemIndex) in entry.failed_items" :key="`${item.name}-${itemIndex}`">
                <span class="font-medium text-rose-600">{{ item.name }}</span>
                <span v-if="item.reason" class="text-slate-500">：{{ item.reason }}</span>
              </li>
            </ul>
            <p v-if="entry.warnings?.length" class="mt-1 text-[0.68rem] text-amber-600">另有 {{ entry.warnings.length }} 项预警，不计为未通过。</p>
          </div>
        </div>
      </section>
    </div>

    <AppModal :model-value="Boolean(sourceOpen)" width="md" title="引用详情" subtitle="仅展示材料登记或已脱敏证据片段，不提供服务器文件路径。" @update:model-value="sourceOpen = false">
      <div v-if="sourceLoading" class="py-8 text-center text-sm text-slate-400">正在读取引用…</div>
      <p v-else-if="sourceError" class="py-6 text-sm text-rose-600">{{ sourceError }}</p>
      <div v-else-if="sourceDetail" class="space-y-3 text-sm">
        <dl class="grid grid-cols-[6rem_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-xs">
          <template v-for="entry in sourceDetailEntries" :key="entry.label">
            <dt class="text-slate-400">{{ entry.label }}</dt>
            <dd class="min-w-0 whitespace-pre-wrap break-words text-slate-700">{{ entry.value }}</dd>
          </template>
        </dl>
        <div v-if="sourceDetail.quote" class="rounded-[var(--radius-ctl)] border border-slate-200/70 bg-slate-50/60 px-3 py-2 text-xs leading-5 text-slate-600">
          {{ sourceDetail.quote }}
        </div>
      </div>
    </AppModal>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ChevronRight, Copy, FileText, LoaderCircle } from 'lucide-vue-next'
import AppModal from '../ui/AppModal.vue'
import AssetProcessingTrace from './AssetProcessingTrace.vue'
import AssetAnswerText from './AssetAnswerText.vue'
import { fetchAssetCandidates, fetchAssetSource, fetchAssetTableRows } from '../../api'
import {
  assetErrorText,
  assetIndexStatusText,
  assetIndexTone,
  assetQuestionStatusMeta,
  formatDate,
  reviewDomainLabel,
  toneClass,
} from '../../lib/format'

const props = defineProps({
  message: { type: Object, required: true },
  token: { type: String, default: '' },
  systems: { type: Array, default: () => [] },
})

defineEmits(['confirm', 'cancel', 'retry'])

const ACTIVE_STATUSES = new Set(['queued', 'retrieving', 'generating'])
const tableRows = ref({})
const tableLoading = ref({})
const tableError = ref({})
const candidateExtra = ref(null)
const candidateTotal = ref(0)
const candidateLoading = ref(false)
const candidateError = ref('')
const sourceOpen = ref(false)
const sourceLoading = ref(false)
const sourceError = ref('')
const sourceDetail = ref(null)
const copiedKey = ref('')

const result = computed(() => props.message.result || null)
const isActive = computed(() => ACTIVE_STATUSES.has(props.message.status))
const wasActive = ref(isActive.value)
watch(isActive, (active) => { if (active) wasActive.value = true })
const needsClarification = computed(() => props.message.status === 'needs_clarification')
const statusMeta = computed(() => assetQuestionStatusMeta(props.message.status))
const activeHint = computed(() => ({
  queued: '已排队，等待执行槽…',
  retrieving: '正在检索材料登记…',
  generating: '正在整理回答…',
}[props.message.status] || '正在处理…'))

const systemNameMap = computed(() => {
  const map = new Map()
  props.systems.forEach((system) => map.set(system.id, system.display_name || system.system_name))
  return map
})

const tables = computed(() => (Array.isArray(result.value?.tables) ? result.value.tables : []))
// 进度结果不带 scope，只有 system_id；没有范围信息时不硬写「全部系统」。
const scopeChips = computed(() => {
  const scope = result.value?.scope || null
  const systemId = scope?.system_id || result.value?.system_id || null
  if (!scope && !systemId) return []
  const chips = []
  const systemName = systemId ? systemNameMap.value.get(systemId) : ''
  chips.push(systemId ? (systemName ? `系统：${systemName}` : `系统 #${systemId}`) : '全部系统')
  if (scope?.review_domain) chips.push(`材料域：${reviewDomainLabel(scope.review_domain)}`)
  if (Array.isArray(scope?.run_ids) && scope.run_ids.length) chips.push(`历史轮次：${scope.run_ids.map((id) => `#${id}`).join('、')}`)
  ;(scope?.source_runs || []).forEach((entry) => {
    chips.push(`来源：${reviewDomainLabel(entry.review_domain)} · 轮次 #${entry.review_run_id}`)
  })
  return chips
})
const indexStates = computed(() => (Array.isArray(result.value?.index_state) ? result.value.index_state : []))
const missingFields = computed(() => (Array.isArray(result.value?.missing_fields) ? result.value.missing_fields : []))
const conflicts = computed(() => (Array.isArray(result.value?.conflicts) ? result.value.conflicts : []))
const supplements = computed(() => (Array.isArray(result.value?.supplements) ? result.value.supplements : []))
const progressRows = computed(() => (Array.isArray(result.value?.progress) ? result.value.progress : []))
const allSources = computed(() => (Array.isArray(result.value?.sources) ? result.value.sources : []))
const linkedSources = computed(() => allSources.value.filter((source) => source.id))
const plainSources = computed(() => allSources.value.filter((source) => !source.id))
// 引用来源默认只展示 5 条，其余点「展开全部」再看；计数仍按全量显示。
const SOURCE_PREVIEW = 5
const sourcesExpanded = ref(false)
const visibleLinkedSources = computed(() => (
  sourcesExpanded.value ? linkedSources.value : linkedSources.value.slice(0, SOURCE_PREVIEW)
))
const visiblePlainSources = computed(() => {
  if (sourcesExpanded.value) return plainSources.value
  const room = Math.max(0, SOURCE_PREVIEW - visibleLinkedSources.value.length)
  return plainSources.value.slice(0, room)
})
const hiddenSourceCount = computed(() => (
  allSources.value.length - visibleLinkedSources.value.length - visiblePlainSources.value.length
))
const baseCandidates = computed(() => (Array.isArray(result.value?.ambiguities) ? result.value.ambiguities : []))
const candidates = computed(() => candidateExtra.value ?? baseCandidates.value)
const candidateHasMore = computed(() => candidateTotal.value > candidates.value.length || baseCandidates.value.length >= 20)
const sourceDetailEntries = computed(() => {
  const source = sourceDetail.value
  if (!source) return []
  const entries = []
  if (source.system_name) entries.push({ label: '系统', value: source.system_name })
  if (source.review_domain) entries.push({ label: '材料域', value: reviewDomainLabel(source.review_domain) })
  if (source.review_run_id) entries.push({ label: '轮次', value: `#${source.review_run_id}` })
  if (source.source_file) entries.push({ label: '来源文件', value: source.source_file })
  if (source.section) entries.push({ label: '章节', value: source.section })
  if (source.sheet) entries.push({ label: '工作表', value: source.sheet })
  if (source.row_number) entries.push({ label: '行号', value: String(source.row_number) })
  if (source.location) entries.push({ label: '位置', value: formatLocation(source.location) })
  if (source.values && typeof source.values === 'object') {
    Object.entries(source.values).forEach(([key, value]) => entries.push({ label: key, value: cellText(value) }))
  }
  return entries
})

watch(() => props.message.question_id, () => {
  tableRows.value = {}
  tableLoading.value = {}
  tableError.value = {}
  candidateExtra.value = null
  candidateTotal.value = 0
  candidateError.value = ''
})

function cellText(value) {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'object') {
    try { return JSON.stringify(value) } catch (_error) { return '—' }
  }
  return String(value)
}

function isCommandColumn(label) {
  return /命令/.test(String(label || ''))
}

function tableTitle(table, index) {
  if (table?.title) return table.title
  if (table?.id === 'assets') return '检索结果'
  if (String(table?.id || '').startsWith('owners-')) return '系统级负责人'
  return `结果表 ${index + 1}`
}

function rowsOf(table) {
  return [...(table?.rows || []), ...(tableRows.value[table?.id] || [])]
}

function hasMoreRows(table) {
  if (!table) return false
  if (table.has_more) return rowsOf(table).length < (table.total ?? Infinity)
  return table.total != null && rowsOf(table).length < table.total
}

async function loadMoreRows(table) {
  if (!props.message.question_id || !props.token || !table?.id) return
  tableLoading.value = { ...tableLoading.value, [table.id]: true }
  tableError.value = { ...tableError.value, [table.id]: '' }
  try {
    const data = await fetchAssetTableRows(props.message.question_id, table.id, props.token, {
      offset: rowsOf(table).length,
      limit: 50,
    })
    tableRows.value = {
      ...tableRows.value,
      [table.id]: [...(tableRows.value[table.id] || []), ...(data.rows || [])],
    }
  } catch (err) {
    const info = err?.response?.data?.detail
    tableError.value = {
      ...tableError.value,
      [table.id]: (typeof info === 'string' ? info : info?.message) || '加载更多失败，请重试。',
    }
  } finally {
    tableLoading.value = { ...tableLoading.value, [table.id]: false }
  }
}

async function loadMoreCandidates() {
  if (!props.message.question_id || !props.token) return
  candidateLoading.value = true
  candidateError.value = ''
  try {
    const data = await fetchAssetCandidates(props.message.question_id, props.token, {
      offset: candidates.value.length,
      limit: 20,
    })
    const current = [...candidates.value]
    const seen = new Set(current.map((candidate) => candidate.id))
    ;(data.items || []).forEach((item) => { if (!seen.has(item.id)) current.push(item) })
    candidateExtra.value = current
    candidateTotal.value = data.total ?? current.length
  } catch (err) {
    const info = err?.response?.data?.detail
    candidateError.value = (typeof info === 'string' ? info : info?.message) || '加载候选失败。'
  } finally {
    candidateLoading.value = false
  }
}

function candidateLabel(candidate) {
  const parts = [candidate.name || candidate.system_name || candidate.id]
  if (candidate.name && candidate.system_name) parts.push(candidate.system_name)
  if (candidate.review_domain) parts.push(reviewDomainLabel(candidate.review_domain))
  return parts.join(' · ')
}

function sourceTitle(source) {
  const name = source.system_name || systemNameMap.value.get(source.system_id) || '材料来源'
  return `${name} · ${reviewDomainLabel(source.review_domain)}`
}

function sourceSummary(source) {
  const parts = []
  if (source.source_file) parts.push(source.source_file)
  if (source.sheet) parts.push(source.sheet)
  if (source.row_number) parts.push(`第 ${source.row_number} 行`)
  if (source.location) parts.push(formatLocation(source.location))
  if (source.quote) parts.push('证据片段')
  return parts.join(' · ') || `轮次 #${source.review_run_id}`
}

function formatLocation(location) {
  if (location === null || location === undefined) return ''
  if (typeof location === 'string') return location
  if (typeof location !== 'object') return String(location)
  return Object.entries(location)
    .map(([key, value]) => `${knownLocationKey(key)}${value === null || value === undefined ? '' : ` ${value}`}`)
    .join(' · ')
}

function knownLocationKey(key) {
  return { sheet: '工作表', row: '行', page: '页', column: '列', paragraph: '段落', section: '节', line: '行' }[key] || key
}

async function openSource(source) {
  if (!source?.id || !props.message.question_id || !props.token) return
  sourceOpen.value = true
  sourceLoading.value = true
  sourceError.value = ''
  sourceDetail.value = null
  try {
    sourceDetail.value = await fetchAssetSource(props.message.question_id, source.id, props.token)
  } catch (err) {
    const info = err?.response?.data?.detail
    sourceError.value = (typeof info === 'string' ? info : info?.message) || '读取引用失败，可能已过期。'
  } finally {
    sourceLoading.value = false
  }
}

async function copy(value, key) {
  const text = value === null || value === undefined ? '' : String(value)
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    copiedKey.value = key
    setTimeout(() => { if (copiedKey.value === key) copiedKey.value = '' }, 1600)
  } catch (_error) {
    copiedKey.value = ''
  }
}
</script>
