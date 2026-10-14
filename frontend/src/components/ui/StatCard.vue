<template>
  <section class="group card card-hover relative flex flex-col overflow-hidden p-5">
    <!-- 浅柔光晕点缀，增强毛玻璃质感 -->
    <div
      class="pointer-events-none absolute -top-8 -right-8 h-24 w-24 rounded-full opacity-35 blur-xl transition-opacity group-hover:opacity-60"
      :class="ambientGlow"
    />

    <div class="relative z-10 flex items-start justify-between gap-3">
      <div class="flex items-center gap-3">
        <IconChip :icon="icon" :tone="tone" size="md" />
        <div class="min-w-0">
          <p class="text-xs font-semibold uppercase tracking-wider text-slate-500">{{ title }}</p>
          <p v-if="caption" class="truncate text-[0.72rem] text-slate-400">{{ caption }}</p>
        </div>
      </div>
      <span v-if="badge" :class="['badge', toneClass(badgeTone)]">{{ badge }}</span>
    </div>

    <div class="relative z-10 mt-4 flex items-baseline justify-between gap-3">
      <p class="num text-3xl font-bold tracking-tight text-slate-900">
        {{ value }}<span v-if="unit" class="ml-1 text-sm font-normal text-slate-400">{{ unit }}</span>
      </p>
      <span v-if="trendText" class="text-xs font-semibold" :class="trendUp ? 'text-emerald-600' : 'text-rose-600'">
        {{ trendText }}
      </span>
    </div>

    <p v-if="hint" class="relative z-10 mt-2 text-xs text-slate-500">{{ hint }}</p>

    <div v-if="points.length >= 2" class="relative z-10 mt-3.5 h-10">
      <Sparkline :points="points" :color="sparkColor" />
    </div>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import IconChip from './IconChip.vue'
import Sparkline from './Sparkline.vue'
import { toneClass } from '../../lib/format'

const props = defineProps({
  title: { type: String, required: true },
  caption: { type: String, default: '' },
  value: { type: [String, Number], default: '—' },
  unit: { type: String, default: '' },
  hint: { type: String, default: '' },
  icon: { type: [Object, Function], default: null },
  tone: { type: String, default: 'primary' },
  badge: { type: String, default: '' },
  badgeTone: { type: String, default: 'neutral' },
  trendText: { type: String, default: '' },
  trendUp: { type: Boolean, default: true },
  // [{ label, value, display }]
  points: { type: Array, default: () => [] },
})

const sparkColors = {
  primary: 'var(--color-primary)',
  ok: 'var(--color-ok)',
  warn: 'var(--color-warn)',
  bad: 'var(--color-bad)',
  info: 'var(--color-info)',
  violet: 'var(--color-violet)',
}
const sparkColor = computed(() => sparkColors[props.tone] || 'var(--color-primary)')

const ambientGlow = computed(() => {
  const map = {
    primary: 'bg-blue-300/30',
    ok: 'bg-emerald-300/30',
    warn: 'bg-amber-300/30',
    bad: 'bg-rose-300/30',
    violet: 'bg-purple-300/30',
    info: 'bg-sky-300/30',
  }
  return map[props.tone] || 'bg-slate-200/30'
})
</script>