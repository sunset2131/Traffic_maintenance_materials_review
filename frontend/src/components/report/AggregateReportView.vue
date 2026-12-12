<template>
  <div class="flex min-w-0 flex-col gap-4">
    <!-- 整体成绩：由后端按各域最新一轮汇总，均分与覆盖率按各轮检查项数加权 -->
    <div class="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <div class="card card-hover p-4.5">
        <p class="text-xs font-semibold uppercase tracking-wider text-slate-400">整体状态</p>
        <div class="mt-1.5 flex flex-wrap items-center gap-2">
          <p class="text-lg font-bold text-slate-900">{{ overallText }}</p>
          <StatusBadge v-if="summary?.status" :status="summary.status" />
        </div>
        <p class="mt-0.5 text-xs text-slate-500">{{ scopeSummary }}</p>
      </div>
      <div class="card card-hover p-4.5">
        <p class="text-xs font-semibold uppercase tracking-wider text-slate-400">整体均分</p>
        <p class="num mt-1.5 text-2xl font-bold text-slate-900">
          {{ formatScore(summary?.average_score) }} <span class="text-sm font-normal text-slate-400">分</span>
        </p>
        <p class="mt-0.5 text-xs text-slate-500">按各域检查项数加权</p>
      </div>
      <div class="card card-hover p-4.5">
        <p class="text-xs font-semibold uppercase tracking-wider text-slate-400">检查项结论</p>
        <p class="num mt-1.5 text-2xl font-bold text-slate-900">
          {{ summary?.passed ?? 0 }} <span class="text-base font-normal text-slate-400">/ {{ summary?.total ?? 0 }} 通过</span>
        </p>
        <div class="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs font-medium">
          <span v-if="summary?.failed" class="font-semibold text-rose-500">未通过 {{ summary.failed }} 项</span>
          <span v-else-if="summary" class="font-semibold text-emerald-600">全部检查项均已通过</span>
          <span v-else class="text-slate-400">暂无数据</span>
          <span v-if="summary?.warning_count" class="rounded border border-amber-200/60 bg-amber-50 px-1.5 py-0.2 text-[0.7rem] font-normal text-amber-700">
            含 {{ summary.warning_count }} 项预警
          </span>
        </div>
      </div>
      <div class="card card-hover p-4.5">
        <p class="text-xs font-semibold uppercase tracking-wider text-slate-400">材料覆盖率</p>
        <p class="num mt-1.5 text-2xl font-bold text-slate-900">{{ formatPercent(summary?.coverage_rate) }}</p>
        <p class="mt-0.5 text-xs text-slate-500">各域最新一轮加权平均</p>
      </div>
    </div>

    <!-- 列表自带内边距，卡片体不要再留一圈空白，否则首尾两行上方会多出一段空隙 -->
    <AppCard title="各域最新轮次" body-class="p-0">
      <template #actions>
        <button type="button" class="btn h-8 px-2.5 text-xs" :disabled="loading" @click="$emit('refresh')">
          <RefreshCw :size="14" :class="loading && 'animate-spin'" />
          刷新
        </button>
      </template>

      <div v-if="error" class="px-5 py-4 text-sm text-[color:var(--color-bad)]">{{ error }}</div>
      <div v-else-if="loading && !domains.length" class="space-y-2 px-5 py-4">
        <div v-for="n in 2" :key="n" class="loading-pulse h-14 rounded-[var(--radius-ctl)] bg-[#f1f3f6]" />
      </div>
      <p v-else-if="!domains.length" class="px-5 py-6 text-sm text-[color:var(--color-muted)]">该系统还没有审核轮次。</p>

      <ul v-else class="divide-hair">
        <li v-for="run in domains" :key="run.id">
          <button
            type="button"
            class="row-hover flex w-full flex-wrap items-center gap-x-3 gap-y-2 px-5 py-2.5 text-left"
            @click="$emit('open-run', run.id)"
          >
            <span class="badge shrink-0 bg-[#f1f3f6] text-[color:var(--color-muted)]">{{ materialDomainLabel(run) }}</span>
            <span class="num text-sm font-semibold text-slate-900">第 {{ run.run_no }} 轮</span>
            <span class="text-xs text-slate-400">域内第 {{ run.domain_run_no ?? run.run_no }} 轮</span>
            <StatusBadge :status="run.status" />
            <span v-if="run.warning_count" class="rounded border border-amber-200/60 bg-amber-50 px-1.5 py-0.2 text-[0.7rem] text-amber-700">
              含 {{ run.warning_count }} 项预警
            </span>

            <span class="ml-auto flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-slate-500">
              <span>均分 <span class="num font-semibold text-slate-800">{{ formatScore(run.average_score) }}</span></span>
              <span>覆盖 <span class="num font-semibold text-slate-800">{{ formatPercent(run.coverage_rate) }}</span></span>
              <span>通过 <span class="num font-semibold text-slate-800">{{ run.passed ?? 0 }}/{{ run.total ?? 0 }}</span></span>
              <span class="text-slate-400">{{ reviewTypeText(run.review_type) }} · {{ formatDate(run.created_at) }}</span>
              <ChevronRight :size="15" class="text-slate-300" />
            </span>
          </button>
        </li>
      </ul>
    </AppCard>

    <!-- 检查项明细占主栏、轮次均分在右栏；没有趋势数据时右栏不占位，窄屏下自动上下堆叠 -->
    <div class="grid min-w-0 grid-cols-1 gap-4" :class="layoutClass">
      <AppCard body-class="p-0">
      <template #header>
        <div class="min-w-0">
          <h2 class="label">检查项评分</h2>
          <p class="mt-0.5 text-xs text-[color:var(--color-muted)]">
            各域最新轮次 · 共 {{ itemsTotal }} 项{{ itemsStatus ? `（已按${statusFilterLabel}筛选）` : '' }}
          </p>
        </div>
      </template>
        <template #actions>
          <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs">
            <button
              v-for="option in filters"
              :key="option.value"
              type="button"
              class="h-7.5 rounded-[8px] px-3 text-xs font-medium transition-[background-color,color]"
              :class="itemsStatus === option.value
                ? 'bg-blue-600 font-semibold text-white shadow-xs'
                : 'text-slate-600 hover:bg-slate-100/80'"
              @click="$emit('change-status', option.value)"
            >
              {{ option.label }}
            </button>
          </div>
        </template>

        <div v-if="itemsError" class="px-5 py-8 text-sm text-[color:var(--color-bad)]">{{ itemsError }}</div>
        <div v-else-if="itemsLoading && !items.length" class="space-y-2 p-5">
          <div v-for="n in 3" :key="n" class="loading-pulse h-14 rounded-[var(--radius-ctl)] bg-[#f1f3f6]" />
        </div>
        <p v-else-if="!items.length" class="px-5 py-12 text-center text-sm text-[color:var(--color-muted)]">
          {{ itemsStatus ? '当前筛选下没有检查项。' : '该系统还没有检查项记录。' }}
        </p>

        <ul v-else class="divide-hair" :class="itemsLoading && 'opacity-60 transition-opacity'">
          <li v-for="(item, index) in items" :key="item.id ?? `${item.run_id}-${index}`">
            <CheckItem
              :item="item"
              :index="index"
              @open="$emit('open-item', item)"
              @open-fields="$emit('open-fields', item)"
            >
              <template #round>
                <!-- 合并范围下每一项都可能来自不同域，逐项标注来源轮次 -->
                <div class="flex flex-wrap items-center gap-2 px-3.5 pt-3 text-xs text-[color:var(--color-muted)] sm:px-5">
                  <span class="badge bg-[#f1f3f6] text-[color:var(--color-muted)]">{{ materialDomainLabel(item) }}</span>
                  <span class="num">第 {{ item.run_no }} 轮 · 域内第 {{ item.domain_run_no ?? item.run_no }} 轮</span>
                </div>
              </template>
            </CheckItem>
          </li>
        </ul>

        <div v-if="itemsTotal > itemsLimit" class="flex flex-wrap items-center justify-between gap-3 border-t border-[color:var(--color-hair)] px-5 py-3 text-xs text-[color:var(--color-muted)]">
          <span>第 {{ pageIndex }} / {{ pageCount }} 页 · 共 {{ itemsTotal }} 项</span>
          <div class="flex items-center gap-2">
            <button type="button" class="btn h-8 px-2.5 text-xs" :disabled="itemsLoading || pageIndex <= 1" @click="$emit('change-page', pageIndex - 2)">
              上一页
            </button>
            <button type="button" class="btn h-8 px-2.5 text-xs" :disabled="itemsLoading || pageIndex >= pageCount" @click="$emit('change-page', pageIndex)">
              下一页
            </button>
          </div>
        </div>
      </AppCard>

      <!-- 每个材料域一条均分曲线：run_no 是全局编号，按域分开画才不会得出假的趋势 -->
      <div v-if="trendSeries.length" class="flex flex-col gap-4">
        <AppCard v-for="series in trendSeries" :key="series.domain" title="轮次均分" :subtitle="series.label">
          <div class="h-16">
            <Sparkline v-if="series.points.length >= 2" :points="series.points" color="var(--color-primary)" :min="0" :max="100" />
            <p v-else class="flex h-full items-center justify-center text-xs text-[color:var(--color-muted)]">该域只有 1 轮，暂无趋势可比</p>
          </div>
          <div class="mt-2 flex justify-between text-[0.68rem] text-[color:var(--color-faint)]">
            <span>{{ series.points[0]?.label }}</span>
            <span>最新 {{ series.points[series.points.length - 1]?.display }}</span>
          </div>
        </AppCard>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { ChevronRight, RefreshCw } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import Sparkline from '../ui/Sparkline.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import CheckItem from './CheckItem.vue'
import { formatDate, formatPercent, formatScore, materialDomainLabel, reviewDomainLabel, reviewTypeText } from '../../lib/format'

const props = defineProps({
  scope: { type: String, default: 'all' },
  summary: { type: Object, default: null },
  items: { type: Array, default: () => [] },
  itemsTotal: { type: Number, default: 0 },
  itemsLimit: { type: Number, default: 100 },
  itemsStatus: { type: String, default: '' },
  itemsLoading: { type: Boolean, default: false },
  itemsError: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
  pageIndex: { type: Number, default: 1 },
  pageCount: { type: Number, default: 1 },
  rounds: { type: Array, default: () => [] },
})

defineEmits(['open-item', 'open-fields', 'open-run', 'change-status', 'change-page', 'refresh'])

const filters = [
  { label: '全部', value: '' },
  { label: '通过', value: 'passed' },
  { label: '预警', value: 'warning' },
  { label: '未通过', value: 'failed' },
]

const aggregate = computed(() => props.scope === 'all')
const scopeLabel = computed(() => reviewDomainLabel(props.scope))
const domains = computed(() => props.summary?.domains || [])
const statusFilterLabel = computed(() => filters.find((option) => option.value === props.itemsStatus)?.label || '')

const overallText = computed(() => {
  if (!props.summary?.status) return '暂无结论'
  return props.summary.status === 'passed' ? '全部域通过' : '存在未通过'
})

const scopeSummary = computed(() => {
  const count = domains.value.length
  if (!count) return `${scopeLabel.value} · 暂无轮次`
  return aggregate.value
    ? `${scopeLabel.value} · 覆盖 ${count} 个材料域`
    : `${scopeLabel.value} · 该域最新一轮`
})

// 均分曲线作为右栏（18rem 够放一张 sparkline），没有可画的曲线时检查项明细直接铺满整行。
const layoutClass = computed(() => (trendSeries.value.length ? 'xl:grid-cols-[minmax(0,1fr)_18rem]' : ''))

// 每个材料域一条均分曲线：run_no 是全局编号，把不同域的分数连成一条线会得出假的趋势。
const trendSeries = computed(() => {
  const groups = new Map()
  props.rounds.forEach((run) => {
    const domain = run.review_domain || run.domain || ''
    if (props.scope !== 'all' && domain !== props.scope) return
    if (!Number.isFinite(Number(run.average_score))) return
    if (!groups.has(domain)) groups.set(domain, [])
    groups.get(domain).push(run)
  })
  return [...groups.entries()]
    .map(([domain, runs]) => ({
      domain,
      label: reviewDomainLabel(domain),
      points: [...runs]
        .sort((a, b) => (a.domain_run_no || a.run_no) - (b.domain_run_no || b.run_no))
        .map((run) => ({
          label: `第 ${run.domain_run_no ?? run.run_no} 轮`,
          date: formatDate(run.created_at),
          value: Number(run.average_score),
          display: `分数 ${formatScore(run.average_score)}`,
        })),
    }))
    .sort((a, b) => a.domain.localeCompare(b.domain))
})
</script>
