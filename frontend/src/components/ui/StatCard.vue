<template>
  <section class="card flex flex-col p-5">
    <div class="flex items-start justify-between gap-3">
      <div class="flex items-center gap-2.5">
        <IconChip :icon="icon" :tone="tone" size="md" />
        <div class="min-w-0">
          <p class="text-sm font-semibold text-[color:var(--color-ink)]">{{ title }}</p>
          <p v-if="caption" class="truncate text-xs text-[color:var(--color-muted)]">{{ caption }}</p>
        </div>
      </div>
      <span v-if="badge" :class="['badge', toneClass(badgeTone)]">{{ badge }}</span>
    </div>

    <div class="mt-4 flex items-end justify-between gap-3">
      <p class="num text-3xl font-semibold leading-none text-[color:var(--color-ink)]">
        {{ value }}<span v-if="unit" class="ml-1 text-base font-medium text-[color:var(--color-muted)]">{{ unit }}</span>
      </p>
      <span v-if="trendText" class="text-xs font-semibold" :class="trendUp ? 'text-[color:var(--color-ok)]' : 'text-[color:var(--color-bad)]'">
        {{ trendText }}
      </span>
    </div>

    <p v-if="hint" class="mt-2 text-xs text-[color:var(--color-muted)]">{{ hint }}</p>

    <div v-if="points.length >= 2" class="mt-4 h-10">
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
</script>