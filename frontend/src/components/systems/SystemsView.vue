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
              共 {{ systems.length }} 个
            </span>
          </div>
          <p class="mt-0.5 text-xs text-[color:var(--color-muted)]">按最近审核时间倒序排列</p>
        </div>
      </template>
    <template #actions>
      <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs">
        <button
          v-for="option in filters"
          :key="option.value"
          type="button"
          class="h-7.5 px-3 text-xs font-medium transition-colors rounded-[8px]"
          :class="filter === option.value ? 'bg-blue-600 text-white font-semibold shadow-xs' : 'text-slate-600 hover:bg-slate-100/80'"
          @click="filter = option.value"
        >
          {{ option.label }}
        </button>
      </div>
    </template>

    <div v-if="loading" class="space-y-2 p-4">
      <div v-for="n in 6" :key="n" class="loading-pulse h-14 rounded-[var(--radius-ctl)] bg-[#f1f3f6]" />
    </div>

    <div v-else-if="!filtered.length" class="p-5">
      <EmptyState :icon="Layers" :title="systems.length ? '没有匹配的系统' : '还没有系统'" :hint="systems.length ? '换个关键词试试。' : '投递第一份交维材料 ZIP 建立台账。'">
        <button type="button" class="btn btn-primary" @click="$emit('upload')">投递材料</button>
      </EmptyState>
    </div>

    <div v-else class="overflow-x-auto">
      <table class="w-full min-w-[820px] border-collapse text-left text-sm">
        <thead>
          <tr class="border-b border-slate-200/70 bg-slate-50/50 text-xs font-semibold text-slate-500">
            <th class="px-5 py-3 font-semibold">系统名称</th>
            <th class="px-4 py-3 font-semibold">业务域</th>
            <th class="px-4 py-3 font-semibold">审核轮次</th>
            <th class="px-4 py-3 font-semibold">最新状态</th>
            <th class="px-4 py-3 font-semibold">最新均分</th>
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
                <IconChip :icon="system.latest_status === 'passed' ? CircleCheck : TriangleAlert" :tone="system.latest_status === 'passed' ? 'ok' : 'bad'" size="sm" />
                <div class="flex h-10 min-w-0 flex-col justify-center">
                  <p class="truncate text-sm font-semibold leading-5 text-slate-900">{{ system.display_name || system.system_name }}</p>
                  <p v-if="system.system_alias" class="truncate text-xs leading-4 text-slate-400">登记名 {{ system.system_name }}</p>
                </div>
              </div>
            </td>
            <td class="px-4 py-3"><span class="badge border border-slate-200/60 bg-slate-100/80 text-slate-600">{{ system.domain || '—' }}</span></td>
            <td class="num px-4 py-3 text-slate-600">{{ system.run_count || 0 }} 轮</td>
            <td class="px-4 py-3"><StatusBadge :status="system.latest_status" fixed /></td>
            <td class="num px-4 py-3 font-bold text-slate-900">{{ formatScore(system.latest_score) }} <span class="text-xs font-normal text-slate-400">分</span></td>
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
import { CircleCheck, Layers, TriangleAlert } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import IconChip from '../ui/IconChip.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import EmptyState from '../ui/EmptyState.vue'
import { formatDate, formatScore } from '../../lib/format'

const props = defineProps({
  systems: { type: Array, default: () => [] },
  query: { type: String, default: '' },
  loading: { type: Boolean, default: false },
})

defineEmits(['open-system', 'upload'])

const filter = ref('all')
const filters = [
  { label: '全部', value: 'all' },
  { label: '通过', value: 'passed' },
  { label: '未通过', value: 'failed' },
]

const filtered = computed(() => {
  const keyword = props.query.trim().toLowerCase()
  return props.systems.filter((system) => {
    if (filter.value === 'passed' && system.latest_status !== 'passed') return false
    if (filter.value === 'failed' && system.latest_status !== 'failed') return false
    if (!keyword) return true
    const haystack = [system.display_name, system.system_name, system.domain].filter(Boolean).join(' ').toLowerCase()
    return haystack.includes(keyword)
  })
})
</script>