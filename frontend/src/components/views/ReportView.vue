<template>
  <div class="flex flex-col gap-4">
    <div class="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <div class="card card-hover p-4.5">
        <p class="text-xs font-semibold uppercase tracking-wider text-slate-400">系统 / 域</p>
        <p class="mt-1.5 truncate text-base font-bold text-slate-900">{{ systemTitle }}</p>
        <!-- 材料域只增不换：这里只标该轮自己的域与类型，没有「切换」这回事 -->
        <p class="mt-0.5 text-xs text-slate-500">{{ materialDomainLabel(run || report || system) }}</p>
      </div>
      <div class="card card-hover p-4.5">
        <p class="text-xs font-semibold uppercase tracking-wider text-slate-400">检查项结论</p>
        <p class="num mt-1.5 text-2xl font-bold text-slate-900">{{ summary.passed ?? 0 }} <span class="text-base font-normal text-slate-400">/ {{ summary.total ?? checks.length }} 通过</span></p>
        <div class="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs font-medium">
          <span v-if="summary.failed" class="text-rose-500 font-semibold">未通过 {{ summary.failed }} 项</span>
          <span v-else class="text-emerald-600 font-semibold">全部检查项均已通过</span>
          <span v-if="warningCount" class="rounded bg-amber-50 px-1.5 py-0.2 text-[0.7rem] text-amber-700 border border-amber-200/60 font-normal">
            含 {{ warningCount }} 项预警
          </span>
        </div>
      </div>
      <div class="card card-hover p-4.5">
        <p class="text-xs font-semibold uppercase tracking-wider text-slate-400">本轮平均分</p>
        <p class="num mt-1.5 text-2xl font-bold text-slate-900">{{ formatScore(summary.average_score) }} <span class="text-sm font-normal text-slate-400">分</span></p>
        <p class="mt-0.5 text-xs text-slate-500">合格阈值 {{ summary.threshold ?? 80 }} 分</p>
      </div>
      <div class="card card-hover p-4.5">
        <p class="text-xs font-semibold uppercase tracking-wider text-slate-400">材料覆盖率</p>
        <p class="num mt-1.5 text-2xl font-bold text-slate-900">{{ formatPercent(summary.coverage_rate) }}</p>
        <p class="mt-0.5 text-xs text-slate-500">已具备 {{ summary.coverage_found ?? 0 }} / {{ summary.coverage_total ?? 0 }} 项材料</p>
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
          <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs">
            <button
              v-for="option in filters"
              :key="option.value"
              type="button"
              class="h-7.5 px-3 text-xs font-medium transition-[background-color,color] rounded-[8px]"
              :class="filter === option.value ? 'bg-blue-600 text-white font-semibold shadow-xs' : 'text-slate-600 hover:bg-slate-100/80'"
              @click="filter = option.value"
            >
              {{ option.label }}
            </button>
          </div>
          <span class="relative">
            <select v-model="sort" class="h-8.5 appearance-none rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white pr-7 pl-2.5 text-xs font-medium text-slate-600 shadow-2xs outline-none transition-[border-color,box-shadow] focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15">
              <option value="default">默认顺序</option>
              <option value="asc">评分从低到高</option>
              <option value="desc">评分从高到低</option>
            </select>
            <ChevronDown :size="13" class="pointer-events-none absolute top-1/2 right-2 -translate-y-1/2 text-slate-400" />
          </span>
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
        <AppCard v-if="trend.length >= 2" title="轮次均分" :subtitle="trendSubtitle">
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
import { ChevronDown } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import Sparkline from '../ui/Sparkline.vue'
import CheckItem from '../report/CheckItem.vue'
import { formatDate, formatPercent, formatScore, materialDomainLabel, reviewDomainLabel } from '../../lib/format'

const props = defineProps({
  report: { type: Object, default: null },
  run: { type: Object, default: null },
  runId: { type: [Number, String], default: null },
  rounds: { type: Array, default: () => [] },
  system: { type: Object, default: null },
})

defineEmits(['open-item', 'open-fields'])

// 系统名称优先用当前名称（可能是用户改过的别名），报告里的 system_name 只是该轮当时的历史值。
const systemTitle = computed(() => props.system?.display_name
  || props.system?.system_name
  || props.report?.system_name
  || '—')

// 历史轮次按当时的类别展示（run/report 自带当时的 domain 与 system_type），
// 不跟随系统当前材料域；多域并存后每轮只代表自己那一域。
const filters = [
  { label: '全部', value: 'all' },
  { label: '通过', value: 'pass' },
  { label: '未通过', value: 'fail' },
  { label: '预警项', value: 'warning' },
]
const filter = ref('all')
const sort = ref('default')

const checks = computed(() => props.report?.check_results || [])
const summary = computed(() => props.report?.summary || {})
const warningCount = computed(() => summary.value.warning_count ?? checks.value.filter((item) => item.review_status === 'warning' || item.score_level === 'warning').length)
const visible = computed(() => {
  const list = checks.value.filter((item) => {
    const status = item.review_status || ((item.pass ?? item.passed) ? 'passed' : 'failed')
    if (filter.value === 'pass') return (item.pass ?? item.passed) === true
    if (filter.value === 'fail') return status === 'failed'
    if (filter.value === 'warning') return status === 'warning' || item.score_level === 'warning'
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

const trendSubtitle = computed(() => {
  const domain = props.run?.review_domain || props.run?.domain
  return domain ? `${reviewDomainLabel(domain)} 各轮均分` : '近几轮趋势'
})

// 均分趋势只看同一材料域的轮次：多域并存后 run_no 是全局编号，混在一起会画成一条假的趋势线。
const trend = computed(() => {
  const domain = props.run?.review_domain || props.run?.domain || ''
  return [...props.rounds]
    .filter((candidate) => !domain || (candidate.review_domain || candidate.domain) === domain)
    .filter((candidate) => Number.isFinite(Number(candidate.average_score)))
    .sort((a, b) => (a.domain_run_no || a.run_no) - (b.domain_run_no || b.run_no))
    .map((candidate) => ({
      label: `第 ${candidate.domain_run_no ?? candidate.run_no} 轮`,
      date: formatDate(candidate.created_at),
      value: Number(candidate.average_score),
      display: `分数 ${formatScore(candidate.average_score)}`,
    }))
})

function toScore(value) {
  const score = Number(value)
  return Number.isNaN(score) ? -1 : score
}
</script>
