<template>
  <div class="card p-4">
    <div class="mb-3 flex items-center justify-between gap-2">
      <h2 class="label">审核历史</h2>
      <span class="text-xs text-[color:var(--color-muted)]">{{ ordered.length }} 轮</span>
    </div>

    <div v-if="!ordered.length" class="text-sm text-[color:var(--color-muted)]">暂无审核历史。</div>

    <div v-else class="flex items-stretch gap-2 overflow-x-auto pb-1">
      <button
        v-for="round in ordered"
        :key="round.id"
        type="button"
        class="flex min-w-[168px] shrink-0 flex-col rounded-[var(--radius-ctl)] border px-3 py-2.5 text-left transition-all"
        :class="round.id === activeId
          ? 'border-blue-500/70 bg-blue-50/90 ring-1 ring-blue-500/30 shadow-xs'
          : 'border-slate-200/80 bg-white/70 hover:bg-white hover:border-slate-300 hover:shadow-2xs'"
        @click="$emit('select', round.id)"
      >
        <span class="flex items-center justify-between gap-2">
          <span class="num text-sm font-bold text-slate-900">第 {{ round.run_no }} 轮</span>
          <StatusBadge :status="round.status" />
        </span>
        <span class="mt-1 text-xs text-slate-500">{{ reviewTypeText(round.review_type) }}</span>
        <span class="mt-1 flex items-baseline gap-1">
          <span class="num text-base font-semibold text-slate-900">{{ formatScore(round.average_score) }}</span>
          <span class="text-[0.65rem] text-slate-400">平均分</span>
        </span>
        <span class="mt-0.5 truncate text-[0.68rem] text-slate-400">{{ formatDate(round.created_at) }}</span>
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import StatusBadge from '../ui/StatusBadge.vue'
import { formatDate, formatScore, reviewTypeText } from '../../lib/format'

const props = defineProps({
  rounds: { type: Array, default: () => [] },
  activeId: { type: [Number, String], default: null },
  loading: { type: Boolean, default: false },
})

defineEmits(['select'])

const ordered = computed(() => [...props.rounds].sort((a, b) => (b.run_no || 0) - (a.run_no || 0)))
</script>