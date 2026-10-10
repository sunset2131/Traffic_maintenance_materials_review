<template>
  <AppCard body-class="p-0">
    <template #header>
      <div class="min-w-0">
        <h2 class="label">系统登记簿</h2>
        <p class="mt-0.5 text-xs text-[color:var(--color-muted)]">共 {{ systems.length }} 个系统，按最近审核排序</p>
      </div>
    </template>
    <template #actions>
      <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-[color:var(--color-hair-strong)]">
        <button
          v-for="option in filters"
          :key="option.value"
          type="button"
          class="h-8 px-3 text-xs font-semibold transition-colors"
          :class="filter === option.value ? 'bg-[color:var(--color-ink)] text-white' : 'bg-white text-[color:var(--color-muted)] hover:bg-[#f4f5f7]'"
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
          <tr class="border-b border-[color:var(--color-hair)] text-xs font-semibold text-[color:var(--color-muted)]">
            <th class="px-5 py-2.5 font-semibold">系统</th>
            <th class="px-4 py-2.5 font-semibold">域</th>
            <th class="px-4 py-2.5 font-semibold">轮次</th>
            <th class="px-4 py-2.5 font-semibold">最近状态</th>
            <th class="px-4 py-2.5 font-semibold">平均分</th>
            <th class="px-4 py-2.5 font-semibold">最近审核</th>
            <th class="w-24 px-4 py-2.5" />
          </tr>
        </thead>
        <tbody class="divide-hair">
          <tr
            v-for="system in filtered"
            :key="system.id"
            class="row-hover h-[68px] cursor-pointer"
            @click="$emit('open-system', system)"
          >
            <td class="px-5 py-2 align-middle">
              <div class="flex h-10 items-center gap-2.5">
                <IconChip :icon="system.latest_status === 'passed' ? CircleCheck : TriangleAlert" :tone="system.latest_status === 'passed' ? 'ok' : 'bad'" size="sm" />
                <div class="flex h-10 min-w-0 flex-col justify-center">
                  <p class="truncate text-sm font-semibold leading-5 text-[color:var(--color-ink)]">{{ system.display_name || system.system_name }}</p>
                  <p v-if="system.system_alias" class="truncate text-xs leading-4 text-[color:var(--color-faint)]">登记名 {{ system.system_name }}</p>
                </div>
              </div>
            </td>
            <td class="px-4 py-3"><span class="badge bg-[#f1f3f6] text-[color:var(--color-muted)]">{{ system.domain || '—' }}</span></td>
            <td class="num px-4 py-3 text-[color:var(--color-ink-soft)]">{{ system.run_count || 0 }}</td>
            <td class="px-4 py-3"><StatusBadge :status="system.latest_status" /></td>
            <td class="num px-4 py-3 font-semibold text-[color:var(--color-ink)]">{{ formatScore(system.latest_score) }}</td>
            <td class="px-4 py-3 text-[color:var(--color-muted)]">{{ formatDate(system.latest_review_at) }}</td>
            <td class="px-4 py-3 text-right">
              <button type="button" class="btn h-8 px-2.5 text-xs" @click.stop="$emit('open-system', system)">查看</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </AppCard>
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