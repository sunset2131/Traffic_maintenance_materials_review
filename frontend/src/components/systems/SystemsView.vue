<template>
  <div class="flex flex-col gap-5">
    <div>
      <h1 class="text-xl font-bold tracking-tight text-[color:var(--color-ink)]">系统登记簿</h1>
      <p class="mt-1 text-sm text-[color:var(--color-muted)]">所有已审核系统及其最新结论。</p>
    </div>

    <AppCard body-class="p-0">
      <template #header>
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <h2 class="label text-slate-800">在管系统列表</h2>
            <span class="rounded-full border border-blue-200/60 bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-600">
              {{ hasFilters ? `匹配 ${filtered.length} / 共 ${systems.length} 个` : `共 ${systems.length} 个` }}
            </span>
          </div>
          <p class="mt-0.5 text-xs text-[color:var(--color-muted)]">{{ sortSummaryText }}</p>
        </div>
      </template>

      <template #actions>
        <!-- 卡片内即时搜索 -->
        <div class="relative w-44 sm:w-52">
          <Search class="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
          <input
            v-model="localQuery"
            type="text"
            class="field h-9 w-full pl-8 pr-7 text-xs"
            placeholder="搜索系统名 / 域…"
            aria-label="筛选系统名称"
          />
          <button
            v-if="localQuery"
            type="button"
            class="absolute top-1/2 right-2 -translate-y-1/2 text-slate-400 hover:text-slate-700"
            aria-label="清除搜索词"
            @click="localQuery = ''"
          >
            <X class="h-3.5 w-3.5" />
          </button>
        </div>

        <button
          type="button"
          class="btn h-9 shrink-0 px-2.5 text-xs"
          :disabled="!canReset"
          aria-label="重置筛选"
          title="重置全部筛选与排序"
          @click="resetFilters"
        >
          <RotateCcw :size="13" />
        </button>

        <div
          v-for="group in filterGroups"
          :key="group.key"
          class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs"
          role="group"
          :aria-label="`筛选${group.label}`"
        >
          <button
            v-for="option in group.options"
            :key="option.value"
            type="button"
            class="h-7.5 rounded-[8px] px-2.5 text-xs font-medium transition-colors"
            :class="group.value === option.value ? 'bg-blue-600 font-semibold text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100/80'"
            :aria-pressed="group.value === option.value"
            @click="applyFilter(group.key, option.value)"
          >
            {{ option.label }}
          </button>
        </div>
      </template>

      <div v-if="loading" class="space-y-2 p-4">
        <div v-for="n in 6" :key="n" class="loading-pulse h-14 rounded-[var(--radius-ctl)] bg-[#f1f3f6]" />
      </div>

      <div v-else-if="!filtered.length" class="p-5">
        <EmptyState
          :icon="Layers"
          :title="systems.length ? '没有匹配的系统' : '还没有系统'"
          :hint="systems.length ? '调整材料域、分数档位、状态或搜索关键词后重试。' : '投递第一份交维材料 ZIP 建立台账。'"
        >
          <div class="flex flex-wrap justify-center gap-2">
            <button v-if="canReset" type="button" class="btn" @click="resetFilters">重置筛选</button>
            <button type="button" class="btn btn-primary" @click="$emit('upload')">投递材料</button>
          </div>
        </EmptyState>
      </div>

      <div v-else>
        <!-- 窄屏用卡片展示关键字段，避免宽表格需要横向拖动才能看到状态和分数 -->
        <div class="divide-y divide-slate-100 sm:hidden">
          <article v-for="system in filtered" :key="`mobile-${system.id}`" class="px-4 py-3.5">
            <button type="button" class="flex w-full items-start gap-3 text-left" @click="$emit('open-system', system)">
              <IconChip :icon="overallStatus(system) === 'passed' ? CircleCheck : TriangleAlert" :tone="overallStatus(system) === 'passed' ? 'ok' : 'bad'" size="sm" class="mt-0.5" />
              <div class="min-w-0 flex-1">
                <div class="flex items-start justify-between gap-2">
                  <p class="min-w-0 break-words text-sm font-semibold text-slate-900">{{ system.display_name || system.system_name }}</p>
                  <StatusBadge :status="overallStatus(system)" />
                </div>
                <div class="mt-1.5 flex flex-wrap gap-1.5">
                  <span
                    v-for="domain in displayedBusinessDomains(system)"
                    :key="`mobile-domain-${domain}`"
                    class="badge border border-slate-200/70 bg-slate-100/80 text-slate-600"
                  >{{ domain }} 域</span>
                  <span
                    v-for="type in displayedSystemTypes(system)"
                    :key="`mobile-type-${type}`"
                    class="badge border"
                    :class="type === 'OS纳管' ? 'border-purple-200/60 bg-purple-50/80 text-purple-700' : 'border-blue-200/60 bg-blue-50/80 text-blue-700'"
                  >{{ type }}</span>
                </div>
                <p class="mt-1.5 text-xs text-slate-500">
                  <span class="num font-semibold text-slate-800">{{ formatScore(overallScore(system)) }} 分</span>
                  <span> · {{ system.run_count || 0 }} 轮</span>
                  <span v-if="domainCount(system) > 1"> · {{ domainCount(system) }} 个材料域</span>
                </p>
                <p class="mt-0.5 text-xs text-slate-400">最近审核 {{ formatDate(system.latest_review_at) }}</p>
              </div>
            </button>
            <div class="mt-2.5 flex flex-wrap justify-end gap-2">
              <button
                type="button"
                class="btn h-8 px-2.5 text-xs"
                @click.stop="$emit('quick-view', system, filtered)"
              >
                <Eye class="h-3.5 w-3.5 text-slate-500" />
                <span>快览</span>
              </button>
              <button
                v-if="overallStatus(system) === 'failed'"
                type="button"
                class="btn h-8 border-rose-200/80 bg-rose-50/70 px-2.5 text-xs font-semibold text-rose-600 hover:bg-rose-100/80"
                @click.stop="$emit('open-rectification', system)"
              >
                去整改
              </button>
              <button type="button" class="btn h-8 px-2.5 text-xs" @click.stop="$emit('open-system', system)">
                查看报告
              </button>
            </div>
          </article>
        </div>

        <div class="hidden overflow-x-auto sm:block">
          <table class="w-full min-w-[900px] border-collapse text-left text-sm">
          <thead>
            <tr class="border-b border-slate-200/70 bg-slate-50/50 text-xs font-semibold text-slate-500">
              <th class="px-5 py-3 font-semibold">系统名称</th>
              <th class="px-4 py-3 font-semibold">业务域</th>
              <th class="px-4 py-3 font-semibold">类型</th>
              <th class="px-4 py-3 font-semibold">
                <button type="button" class="inline-flex items-center gap-1 hover:text-slate-900" @click="toggleSort('runs')">
                  <span>审核轮次</span>
                  <component :is="sortIcon('runs')" class="h-3.5 w-3.5" :class="sortBy === 'runs' ? 'text-blue-600' : 'text-slate-300'" />
                </button>
              </th>
              <th class="px-4 py-3 font-semibold">整体状态</th>
              <th class="px-4 py-3 font-semibold">
                <button type="button" class="inline-flex items-center gap-1 hover:text-slate-900" @click="toggleSort('score')">
                  <span>整体均分</span>
                  <component :is="sortIcon('score')" class="h-3.5 w-3.5" :class="sortBy === 'score' ? 'text-blue-600' : 'text-slate-300'" />
                </button>
              </th>
              <th class="px-4 py-3 font-semibold">
                <button type="button" class="inline-flex items-center gap-1 hover:text-slate-900" @click="toggleSort('latest')">
                  <span>最近审核时间</span>
                  <component :is="sortIcon('latest')" class="h-3.5 w-3.5" :class="sortBy === 'latest' ? 'text-blue-600' : 'text-slate-300'" />
                </button>
              </th>
              <th class="px-4 py-3 text-right font-semibold">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100/90">
            <tr
              v-for="system in filtered"
              :key="system.id"
              class="row-hover h-[68px] cursor-pointer transition-colors"
              @click="$emit('open-system', system)"
            >
              <td class="px-5 py-2 align-middle">
                <div class="flex h-10 items-center gap-3">
                  <IconChip :icon="overallStatus(system) === 'passed' ? CircleCheck : TriangleAlert" :tone="overallStatus(system) === 'passed' ? 'ok' : 'bad'" size="sm" />
                  <div class="flex h-10 min-w-0 flex-col justify-center">
                    <p class="truncate text-sm font-semibold leading-5 text-slate-900">{{ system.display_name || system.system_name }}</p>
                  </div>
                </div>
              </td>
              <td class="px-4 py-3">
                <div class="flex flex-wrap gap-1.5">
                  <span
                    v-for="domain in displayedBusinessDomains(system)"
                    :key="domain"
                    class="badge border border-slate-200/70 bg-slate-100/80 text-slate-600"
                  >{{ domain }} 域</span>
                  <span v-if="!displayedBusinessDomains(system).length" class="text-slate-400">—</span>
                </div>
              </td>
              <td class="px-4 py-3">
                <div class="flex flex-wrap gap-1.5">
                  <span
                    v-for="type in displayedSystemTypes(system)"
                    :key="type"
                    class="badge border"
                    :class="type === 'OS纳管' ? 'border-purple-200/60 bg-purple-50/80 text-purple-700' : 'border-blue-200/60 bg-blue-50/80 text-blue-700'"
                  >{{ type }}</span>
                  <span v-if="!displayedSystemTypes(system).length" class="text-slate-400">—</span>
                </div>
              </td>
              <td class="num px-4 py-3 text-slate-600">
                {{ system.run_count || 0 }} 轮<span v-if="domainCount(system) > 1" class="text-xs text-slate-400"> · {{ domainCount(system) }} 域</span>
              </td>
              <td class="px-4 py-3"><StatusBadge :status="overallStatus(system)" fixed /></td>
              <td class="num px-4 py-3 font-bold text-slate-900">
                {{ formatScore(overallScore(system)) }} <span class="text-xs font-normal text-slate-400">分</span>
              </td>
              <td class="px-4 py-3 text-xs text-slate-500">{{ formatDate(system.latest_review_at) }}</td>
              <td class="whitespace-nowrap px-4 py-3 text-right">
                <div class="inline-flex items-center justify-end gap-1.5">
                  <button
                    type="button"
                    class="btn h-8 px-2.5 text-xs"
                    title="右侧快览该系统检查摘要"
                    @click.stop="$emit('quick-view', system, filtered)"
                  >
                    <Eye class="h-3.5 w-3.5 text-slate-500" />
                    <span>快览</span>
                  </button>
                  <button
                    v-if="overallStatus(system) === 'failed'"
                    type="button"
                    class="btn h-8 border-rose-200/80 bg-rose-50/70 px-2.5 text-xs font-semibold text-rose-600 hover:bg-rose-100/80"
                    @click.stop="$emit('open-rectification', system)"
                  >
                    去整改
                  </button>
                  <button type="button" class="btn h-8 px-2.5 text-xs" @click.stop="$emit('open-system', system)">
                    查看报告
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
        </div>
      </div>
    </AppCard>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import {
  ArrowDown, ArrowUp, ArrowUpDown, CircleCheck, Eye, Layers,
  RotateCcw, Search, TriangleAlert, X,
} from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import IconChip from '../ui/IconChip.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import EmptyState from '../ui/EmptyState.vue'
import {
  ensureArray, formatDate, formatScore, hasBusinessDomain, hasSystemType,
  overallScore, overallStatus, reviewDomainLabel, reviewDomainOf,
} from '../../lib/format'

const props = defineProps({
  systems: { type: Array, default: () => [] },
  query: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  initialPreset: { type: Object, default: null },
})

defineEmits(['open-system', 'quick-view', 'open-rectification', 'upload'])

const filter = ref('all')
const domainFilter = ref('all')
const typeFilter = ref('all')
const reviewDomainFilter = ref('all')
const scoreBandFilter = ref('all')
const localQuery = ref('')
const sortBy = ref('latest')
const sortDir = ref('desc')

const SCORE_BAND_LABELS = {
  high: '≥ 90 分（优秀）',
  mid: '80–89 分（达标）',
  low: '< 80 分（待整改）',
}

function resetFilters() {
  filter.value = 'all'
  domainFilter.value = 'all'
  typeFilter.value = 'all'
  reviewDomainFilter.value = 'all'
  scoreBandFilter.value = 'all'
  localQuery.value = ''
  sortBy.value = 'latest'
  sortDir.value = 'desc'
}

watch(
  () => props.initialPreset?.token,
  (token) => {
    if (!token) return
    resetFilters()
    const preset = props.initialPreset || {}
    if (preset.status) filter.value = preset.status
    if (preset.domain) domainFilter.value = preset.domain
    if (preset.type) typeFilter.value = preset.type
    if (preset.reviewDomain) reviewDomainFilter.value = preset.reviewDomain
    if (preset.scoreBand) scoreBandFilter.value = preset.scoreBand
    if (preset.sortBy) sortBy.value = preset.sortBy
    if (preset.sortDir) sortDir.value = preset.sortDir
  },
  { immediate: true },
)

const effectiveQuery = computed(() => (localQuery.value || props.query || '').trim().toLowerCase())

const hasFilters = computed(() => (
  filter.value !== 'all'
  || domainFilter.value !== 'all'
  || typeFilter.value !== 'all'
  || reviewDomainFilter.value !== 'all'
  || scoreBandFilter.value !== 'all'
  || Boolean(effectiveQuery.value)
))

const canReset = computed(() => (
  hasFilters.value
  || sortBy.value !== 'latest'
  || sortDir.value !== 'desc'
))

const sortSummaryText = computed(() => {
  const map = {
    latest: sortDir.value === 'asc' ? '按最近审核时间正序排列' : '按最近审核时间倒序排列',
    score: sortDir.value === 'asc' ? '按整体均分从低到高排列（低分优先）' : '按整体均分从高到低排列',
    runs: sortDir.value === 'asc' ? '按审核轮次从少到多排列' : '按审核轮次从多到少排列',
  }
  return map[sortBy.value] || '按最近审核时间倒序排列'
})

function toggleSort(column) {
  if (sortBy.value !== column) {
    sortBy.value = column
    sortDir.value = column === 'score' ? 'asc' : 'desc'
    return
  }
  if (sortDir.value === 'desc') {
    sortDir.value = 'asc'
  } else if (column === 'latest') {
    sortDir.value = 'desc'
  } else {
    sortBy.value = 'latest'
    sortDir.value = 'desc'
  }
}

function sortIcon(column) {
  if (sortBy.value !== column) return ArrowUpDown
  return sortDir.value === 'asc' ? ArrowUp : ArrowDown
}

// 三组筛选，顺序与表格列一致：业务域 → 类型 → 状态。
const domainOptions = [
  { label: '全部', value: 'all' },
  { label: 'B', value: 'B' },
  { label: 'M', value: 'M' },
  { label: 'S', value: 'S' },
]

const typeOptions = [
  { label: '全部', value: 'all' },
  { label: '应用系统', value: '应用系统' },
  { label: 'OS纳管', value: 'OS纳管' },
]

const statusOptions = [
  { label: '全部', value: 'all' },
  { label: '通过', value: 'passed' },
  { label: '未通过', value: 'failed' },
]

const filterGroups = computed(() => [
  { key: 'domain', label: '业务域', options: domainOptions, value: domainFilter.value },
  { key: 'type', label: '类型', options: typeOptions, value: typeFilter.value },
  { key: 'status', label: '状态', options: statusOptions, value: filter.value },
])

const filterRefs = { domain: domainFilter, type: typeFilter, status: filter }

function applyFilter(key, value) {
  filterRefs[key].value = value
}

function domainCount(system) {
  return ensureArray(system.review_domains).length
}

function systemReviewDomains(system) {
  const domains = ensureArray(system.review_domains).map(reviewDomainOf).filter(Boolean)
  if (domains.length) return domains
  const fallback = reviewDomainOf(system.review_domain || system.domain)
  return fallback && fallback !== 'all' ? [fallback] : []
}

function displayedBusinessDomains(system) {
  const domains = ensureArray(system.business_domains)
  if (domains.length) return [...new Set(domains.map((domain) => String(domain).trim().toUpperCase()).filter(Boolean))]
  if (system.domain_label) {
    return [...new Set(String(system.domain_label).split('/').map((domain) => domain.trim().toUpperCase()).filter(Boolean))]
  }
  const domain = String(system.domain || '').trim().toUpperCase()
  return domain && domain !== 'ALL' ? [domain === 'BM' ? 'B' : domain] : []
}

function displayedSystemTypes(system) {
  const types = ensureArray(system.system_types)
  if (types.length) return [...new Set(types.map((type) => String(type).trim()).filter(Boolean))]
  if (system.system_type_label) {
    return [...new Set(String(system.system_type_label).split('/').map((type) => type.trim()).filter(Boolean))]
  }
  return system.system_type ? [system.system_type] : []
}

function matchesScoreBand(system, band) {
  if (band === 'all') return true
  const score = Number(overallScore(system))
  if (!Number.isFinite(score)) return false
  if (band === 'high') return score >= 90
  if (band === 'mid') return score >= 80 && score < 90
  if (band === 'low') return score < 80
  return true
}

const filtered = computed(() => {
  const keyword = effectiveQuery.value
  const list = props.systems.filter((system) => {
    if (domainFilter.value !== 'all' && !hasBusinessDomain(system, domainFilter.value)) return false
    if (typeFilter.value !== 'all' && !hasSystemType(system, typeFilter.value)) return false
    if (reviewDomainFilter.value !== 'all' && !systemReviewDomains(system).includes(reviewDomainFilter.value)) return false
    if (filter.value === 'passed' && overallStatus(system) !== 'passed') return false
    if (filter.value === 'failed' && overallStatus(system) !== 'failed') return false
    if (!matchesScoreBand(system, scoreBandFilter.value)) return false
    if (!keyword) return true
    const haystack = [
      system.display_name, system.system_name, system.domain_label,
      ...ensureArray(system.review_domains), system.review_domain,
    ].filter(Boolean).join(' ').toLowerCase()
    return haystack.includes(keyword)
  })

  const dir = sortDir.value === 'asc' ? 1 : -1
  return [...list].sort((a, b) => {
    if (sortBy.value === 'score') {
      const sa = Number(overallScore(a))
      const sb = Number(overallScore(b))
      const va = Number.isFinite(sa) ? sa : -Infinity
      const vb = Number.isFinite(sb) ? sb : -Infinity
      return (va - vb) * dir
    }
    if (sortBy.value === 'runs') {
      return ((Number(a.run_count) || 0) - (Number(b.run_count) || 0)) * dir
    }
    const ta = a.latest_review_at ? new Date(a.latest_review_at).getTime() : 0
    const tb = b.latest_review_at ? new Date(b.latest_review_at).getTime() : 0
    return (ta - tb) * dir
  })
})
</script>
