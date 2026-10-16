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
            <span class="rounded-full bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-600 border border-blue-200/60">
              {{ hasFilters ? `匹配 ${filtered.length} / 共 ${systems.length} 个` : `共 ${systems.length} 个` }}
            </span>
          </div>
          <p class="mt-0.5 text-xs text-[color:var(--color-muted)]">按最近审核时间倒序排列</p>
        </div>
      </template>
      <template #actions>
        <button type="button" class="btn h-8 shrink-0 px-2.5 text-xs" :disabled="!canReset" aria-label="重置筛选" title="重置筛选" @click="resetFilters">
          <RotateCcw :size="13" />
        </button>
        <div v-for="group in filterGroups" :key="group.key" class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs" role="group" :aria-label="`筛选${group.label}`">
          <button
            v-for="option in group.options"
            :key="option.value"
            type="button"
            class="h-7.5 rounded-[8px] px-2.5 text-xs font-medium transition-colors"
            :class="group.value === option.value ? 'bg-blue-600 text-white font-semibold shadow-xs' : 'text-slate-600 hover:bg-slate-100/80'"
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
      <EmptyState :icon="Layers" :title="systems.length ? '没有匹配的系统' : '还没有系统'" :hint="systems.length ? '调整业务域、类型、状态或搜索关键词后重试。' : '投递第一份交维材料 ZIP 建立台账。'">
        <button type="button" class="btn btn-primary" @click="$emit('upload')">投递材料</button>
      </EmptyState>
    </div>

    <div v-else class="overflow-x-auto">
      <table class="w-full min-w-[820px] border-collapse text-left text-sm">
        <thead>
          <tr class="border-b border-slate-200/70 bg-slate-50/50 text-xs font-semibold text-slate-500">
            <th class="px-5 py-3 font-semibold">系统名称</th>
            <th class="px-4 py-3 font-semibold">业务域</th>
            <th class="px-4 py-3 font-semibold">类型</th>
            <th class="px-4 py-3 font-semibold">审核轮次</th>
            <th class="px-4 py-3 font-semibold">整体状态</th>
            <th class="px-4 py-3 font-semibold">整体均分</th>
            <th class="px-4 py-3 font-semibold">最近审核时间</th>
            <th class="w-24 px-4 py-3" />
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
            <td class="num px-4 py-3 text-slate-600">{{ system.run_count || 0 }} 轮<span v-if="domainCount(system) > 1" class="text-xs text-slate-400"> · {{ domainCount(system) }} 域</span></td>
            <td class="px-4 py-3"><StatusBadge :status="overallStatus(system)" fixed /></td>
            <td class="num px-4 py-3 font-bold text-slate-900">{{ formatScore(overallScore(system)) }} <span class="text-xs font-normal text-slate-400">分</span></td>
            <td class="px-4 py-3 text-xs text-slate-500">{{ formatDate(system.latest_review_at) }}</td>
            <td class="px-4 py-3 text-right">
              <button type="button" class="btn h-8 px-3 text-xs" @click.stop="$emit('open-system', system)">查看报告</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    </AppCard>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { CircleCheck, Layers, RotateCcw, TriangleAlert } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import IconChip from '../ui/IconChip.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import EmptyState from '../ui/EmptyState.vue'
import {
  ensureArray, formatDate, formatScore, hasBusinessDomain, hasSystemType,
  overallScore, overallStatus, systemTypeLabel,
} from '../../lib/format'

const props = defineProps({
  systems: { type: Array, default: () => [] },
  query: { type: String, default: '' },
  loading: { type: Boolean, default: false },
})

defineEmits(['open-system', 'upload'])

const filter = ref('all')
const domainFilter = ref('all')
const typeFilter = ref('all')
// 计数徽章看的是「包括搜索关键词在内的任何一个条件」，重置按钮只管下面这三组分段。
const hasFilters = computed(() => filter.value !== 'all' || domainFilter.value !== 'all' || typeFilter.value !== 'all' || Boolean(props.query.trim()))
const canReset = computed(() => filter.value !== 'all' || domainFilter.value !== 'all' || typeFilter.value !== 'all')

function resetFilters() {
  filter.value = 'all'
  domainFilter.value = 'all'
  typeFilter.value = 'all'
}

// 三组筛选，顺序与表格列一致：业务域 → 类型 → 状态。
const domainOptions = [
  { label: '全部', value: 'all' },
  // 分组已有「业务域」标签，分段里不再重复「 域」后缀，省下的宽度留给三组筛选并排。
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

// 三组筛选的结构完全一致，用一份配置渲染，避免三处样式与交互各自漂移。
const filterGroups = computed(() => [
  { key: 'domain', label: '业务域', options: domainOptions, value: domainFilter.value },
  { key: 'type', label: '类型', options: typeOptions, value: typeFilter.value },
  { key: 'status', label: '状态', options: statusOptions, value: filter.value },
])

const filterRefs = { domain: domainFilter, type: typeFilter, status: filter }

function applyFilter(key, value) {
  filterRefs[key].value = value
}

// 轮次列的域数来自 review_domains 集合；后端未给集合字段时不显示，不按单值字段硬算。
function domainCount(system) {
  return ensureArray(system.review_domains).length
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

const filtered = computed(() => {
  const keyword = props.query.trim().toLowerCase()
  return props.systems.filter((system) => {
    // 多域系统的域/类型都是集合，筛选按成员判断，不能拿展示文字比较。
    if (domainFilter.value !== 'all' && !hasBusinessDomain(system, domainFilter.value)) return false
    if (typeFilter.value !== 'all' && !hasSystemType(system, typeFilter.value)) return false
    if (filter.value === 'passed' && overallStatus(system) !== 'passed') return false
    if (filter.value === 'failed' && overallStatus(system) !== 'failed') return false
    if (!keyword) return true
    const haystack = [
      system.display_name, system.system_name, system.domain_label,
      ...ensureArray(system.review_domains), system.review_domain,
    ].filter(Boolean).join(' ').toLowerCase()
    return haystack.includes(keyword)
  })
})
</script>
