<template>
  <div class="flex flex-col gap-4">
    <div class="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <div class="card p-4">
        <p class="text-xs text-[color:var(--color-muted)]">系统 / 域</p>
        <p class="mt-1.5 truncate text-sm font-semibold text-[color:var(--color-ink)]">{{ report?.system_name || '—' }}</p>
        <p class="mt-0.5 text-xs text-[color:var(--color-faint)]">{{ report?.domain || '—' }} 域</p>
      </div>
      <div class="card p-4">
        <p class="text-xs text-[color:var(--color-muted)]">通过情况</p>
        <p class="num mt-1.5 text-2xl font-semibold text-[color:var(--color-ink)]">{{ summary.passed ?? 0 }}/{{ summary.total ?? checks.length }}</p>
        <p class="mt-0.5 text-xs text-[color:var(--color-bad)]">未通过 {{ summary.failed ?? 0 }} 项</p>
      </div>
      <div class="card p-4">
        <p class="text-xs text-[color:var(--color-muted)]">平均分</p>
        <p class="num mt-1.5 text-2xl font-semibold text-[color:var(--color-ink)]">{{ formatScore(summary.average_score) }}</p>
        <p class="mt-0.5 text-xs text-[color:var(--color-faint)]">阈值 {{ summary.threshold ?? 80 }} 分</p>
      </div>
      <div class="card p-4">
        <p class="text-xs text-[color:var(--color-muted)]">材料覆盖</p>
        <p class="num mt-1.5 text-2xl font-semibold text-[color:var(--color-ink)]">{{ formatPercent(summary.coverage_rate) }}</p>
        <p class="mt-0.5 text-xs text-[color:var(--color-faint)]">{{ summary.coverage_found ?? 0 }}/{{ summary.coverage_total ?? 0 }} 项材料</p>
      </div>
    </div>

    <div class="grid gap-4 2xl:grid-cols-[minmax(0,1fr)_320px]">
      <AppCard body-class="p-0">
        <template #header>
          <div class="min-w-0">
            <h2 class="label">检查项评分</h2>
            <p class="mt-0.5 text-xs text-[color:var(--color-muted)]">{{ visible.length }}/{{ checks.length }} 项</p>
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
          <select v-model="sort" class="h-8 rounded-[var(--radius-ctl)] border border-[color:var(--color-hair-strong)] bg-white px-2 text-xs font-semibold text-[color:var(--color-muted)]">
            <option value="default">默认顺序</option>
            <option value="asc">评分从低到高</option>
            <option value="desc">评分从高到低</option>
          </select>
        </template>

        <div v-if="!visible.length" class="px-5 py-12 text-center text-sm text-[color:var(--color-muted)]">当前筛选下没有检查项。</div>
        <ul v-else class="divide-hair">
          <li v-for="(item, index) in visible" :key="`${item.item_name}-${index}`">
            <CheckItem
              :item="item"
              :index="index"
              @open="$emit('open-item', $event)"
              @open-fields="$emit('open-fields', $event)"
            />
          </li>
        </ul>
      </AppCard>

      <div class="flex flex-col gap-4">
        <AppCard v-if="trend.length >= 2" title="轮次均分" subtitle="近几轮趋势">
          <div class="h-16">
            <Sparkline :points="trend" color="var(--color-primary)" :min="0" :max="100" />
          </div>
          <div class="mt-2 flex justify-between text-[0.68rem] text-[color:var(--color-faint)]">
            <span>{{ trend[0]?.label }}</span>
            <span>最新 {{ trend[trend.length - 1]?.display }}</span>
          </div>
        </AppCard>

        <AppCard title="材料覆盖" :subtitle="`${coverage.found}/${coverage.total} 项具备`">
          <div class="h-2 overflow-hidden rounded-full bg-[#eef0f3]">
            <div class="bar-in h-full rounded-full bg-[color:var(--color-primary)]" :style="{ width: coverage.percent + '%' }" />
          </div>
          <ul class="mt-3 max-h-[360px] space-y-1 overflow-auto pr-1">
            <li v-for="entry in coverage.entries" :key="entry.name" class="flex items-center justify-between gap-2 border-b border-[color:var(--color-hair)] py-1.5 text-sm last:border-0">
              <span class="min-w-0 truncate text-[color:var(--color-ink-soft)]">{{ entry.name }}</span>
              <span class="shrink-0 text-xs font-semibold" :class="entry.found ? 'text-[color:var(--color-ok)]' : 'text-[color:var(--color-bad)]'">
                {{ entry.found ? '已覆盖' : '缺失' }}
              </span>
            </li>
          </ul>
          <p v-if="!coverage.entries.length" class="mt-3 text-sm text-[color:var(--color-muted)]">暂无覆盖率数据。</p>
        </AppCard>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import AppCard from '../ui/AppCard.vue'
import Sparkline from '../ui/Sparkline.vue'
import CheckItem from '../report/CheckItem.vue'
import { formatDate, formatPercent, formatScore } from '../../lib/format'

const props = defineProps({
  report: { type: Object, default: null },
  runId: { type: [Number, String], default: null },
  rounds: { type: Array, default: () => [] },
})

defineEmits(['open-item', 'open-fields'])

const filters = [
  { label: '全部', value: 'all' },
  { label: '通过', value: 'pass' },
  { label: '未通过', value: 'fail' },
]
const filter = ref('all')
const sort = ref('default')

const checks = computed(() => props.report?.check_results || [])
const summary = computed(() => props.report?.summary || {})

const visible = computed(() => {
  const list = checks.value.filter((item) => {
    const pass = item.pass ?? item.passed
    if (filter.value === 'pass') return pass === true
    if (filter.value === 'fail') return pass !== true
    return true
  })
  const scored = list.map((item, index) => ({ item, index }))
  if (sort.value === 'asc') scored.sort((a, b) => toScore(a.item.score) - toScore(b.item.score))
  else if (sort.value === 'desc') scored.sort((a, b) => toScore(b.item.score) - toScore(a.item.score))
  return scored.map(({ item }) => item)
})

const coverage = computed(() => {
  const map = props.report?.coverage || {}
  const entries = Object.entries(map).map(([name, found]) => ({ name, found: Boolean(found) }))
  const s = summary.value
  const total = s.coverage_total ?? entries.length
  const found = s.coverage_found ?? entries.filter((entry) => entry.found).length
  return { entries, total, found, percent: total ? Math.round((found / total) * 100) : 0 }
})

const trend = computed(() =>
  [...props.rounds]
    .filter((run) => Number.isFinite(Number(run.average_score)))
    .sort((a, b) => a.run_no - b.run_no)
    .map((run) => ({
      label: `第 ${run.run_no} 轮`,
      date: formatDate(run.created_at),
      value: Number(run.average_score),
      display: `分数 ${formatScore(run.average_score)}`,
    })),
)

function toScore(value) {
  const score = Number(value)
  return Number.isNaN(score) ? -1 : score
}
</script>