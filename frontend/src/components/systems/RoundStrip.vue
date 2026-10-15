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
        class="flex min-w-[168px] shrink-0 flex-col rounded-[var(--radius-ctl)] px-3 py-2.5 text-left transition-[background-color,color]"
        :class="round.id === activeId
          ? 'bg-blue-50/90 shadow-[inset_0_0_0_1.5px_rgba(59,130,246,0.55)]'
          : 'bg-white/70 shadow-[inset_0_0_0_1px_rgba(226,232,240,0.85)] hover:bg-white hover:shadow-[inset_0_0_0_1px_rgba(203,213,225,0.95)]'"
        @click="$emit('select', round.id)"
      >
        <span class="flex items-center justify-between gap-2">
          <span class="num text-sm font-bold text-slate-900">第 {{ round.run_no }} 轮</span>
          <StatusBadge :status="round.status" />
        </span>
        <span class="mt-1 flex items-center gap-1.5 text-xs text-slate-500">
          <span class="truncate">{{ reviewTypeText(round.review_type) }} · {{ domainTypeCompact(round) }}</span>
          <span
            v-if="(round.review_domain_changed || round.domain_changed) && (round.previous_review_domain || round.previous_domain)"
            class="shrink-0 rounded border border-amber-200/60 bg-amber-50 px-1 text-[0.62rem] font-medium text-amber-700"
            :title="`本轮为审核类别切换：${reviewDomainLabel(round.previous_review_domain || round.previous_domain)} → ${reviewDomainLabel(round.review_domain || round.domain)}`"
          >切换</span>
        </span>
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
import { domainTypeCompact, formatDate, formatScore, reviewDomainLabel, reviewTypeText } from '../../lib/format'

const props = defineProps({
  rounds: { type: Array, default: () => [] },
  activeId: { type: [Number, String], default: null },
  loading: { type: Boolean, default: false },
})

defineEmits(['select'])

const ordered = computed(() => [...props.rounds].sort((a, b) => (b.run_no || 0) - (a.run_no || 0)))
</script>
