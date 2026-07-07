<template>
  <aside class="border border-slate-200 bg-white p-4 shadow-sm">
    <div class="flex items-center justify-between">
      <h3 class="section-title">材料覆盖</h3>
      <span class="text-xs text-slate-500">{{ foundCount }}/{{ totalCount }}</span>
    </div>

    <div class="mt-3 h-2 overflow-hidden rounded-full bg-slate-100">
      <div class="h-full rounded-full bg-emerald-500" :style="{ width: `${coveragePercent}%` }"></div>
    </div>

    <div class="mt-4 max-h-[520px] space-y-2 overflow-auto pr-1">
      <div
        v-for="entry in coverageEntries"
        :key="entry.name"
        class="flex min-h-10 items-center justify-between border border-slate-200 px-3 py-2 text-sm"
      >
        <span class="min-w-0 pr-3 text-slate-700">{{ entry.name }}</span>
        <span :class="['shrink-0 text-xs font-semibold', entry.found ? 'text-emerald-700' : 'text-red-600']">
          {{ entry.found ? '已覆盖' : '缺失' }}
        </span>
      </div>
    </div>

    <p v-if="!coverageEntries.length" class="mt-4 text-sm text-slate-500">暂无覆盖率数据。</p>
  </aside>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  coverage: {
    type: Object,
    default: () => ({}),
  },
  summary: {
    type: Object,
    default: () => ({}),
  },
})

const coverageEntries = computed(() => Object.entries(props.coverage || {}).map(([name, found]) => ({ name, found: Boolean(found) })))
const totalCount = computed(() => props.summary.coverage_total ?? coverageEntries.value.length)
const foundCount = computed(() => props.summary.coverage_found ?? coverageEntries.value.filter((entry) => entry.found).length)
const coveragePercent = computed(() => {
  if (!totalCount.value) return 0
  return Math.round((foundCount.value / totalCount.value) * 100)
})
</script>
