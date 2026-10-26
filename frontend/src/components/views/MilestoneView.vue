<template>
  <div class="flex flex-col gap-5">
    <p v-if="error" class="card border border-rose-200 bg-rose-50/80 px-5 py-3 text-sm text-rose-700">{{ error }}</p>

    <div v-if="loading && !items.length" class="card space-y-3 p-5">
      <div v-for="n in 3" :key="n" class="loading-pulse h-16 rounded-[var(--radius-ctl)]" />
    </div>

    <!-- 当前最新进度概览（单系统模式）：一个系统可并存多个材料域，逐域一段展示；
         域用文字标签标识，不直接显示后端分段文本里的【域】前缀 -->
    <AppCard v-else-if="!isGlobal && currentCards.length" title="当前最新进度" :subtitle="systemName || currentCards[0].event.system?.name || ''">
      <!-- 只有一个进度段时查看报告放在卡片右上角；多域并存时改成每段各自带一个（见下） -->
      <template v-if="!splitByDomain" #actions>
        <button v-if="currentCards[0].event.review_run_id" type="button" class="btn h-8 px-3 text-xs" @click="$emit('open-run', currentCards[0].event)">
          查看报告
        </button>
        <button v-if="currentCards[0].event.summary_status === 'failed'" type="button" class="btn h-8 px-3 text-xs" :disabled="retrying === currentCards[0].event.review_run_id" @click="retry(currentCards[0].event)">
          <RotateCw :size="13" :class="retrying === currentCards[0].event.review_run_id && 'animate-spin'" /> {{ retrying === currentCards[0].event.review_run_id ? '重试中…' : '重试生成说明' }}
        </button>
      </template>

      <div class="space-y-4">
        <section v-for="(card, index) in currentCards" :key="card.key" :class="index ? 'border-t border-slate-100 pt-4' : ''">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div class="flex flex-wrap items-center gap-2">
              <span v-if="splitByDomain" class="rounded-md border border-slate-200/80 bg-slate-100/90 px-2 py-0.5 text-xs font-semibold text-slate-700">{{ card.title }}</span>
              <StatusBadge v-if="card.event.processing_status && card.event.processing_status !== 'succeeded'" :value="card.event.processing_status" />
              <StatusBadge v-if="card.event.review_status" :value="card.event.review_status" />
              <span v-if="card.event.summary_status && card.event.summary_status !== 'ready'" class="badge" :class="toneClass(summaryMeta(card.event.summary_status).tone)">{{ summaryMeta(card.event.summary_status).text }}</span>
              <span v-if="card.event.run_no" class="badge bg-slate-100 text-slate-600 border border-slate-200/60">第 {{ card.event.run_no }} 轮</span>
              <span class="text-xs text-slate-400">{{ formatFullDate(card.event.event_at) }}</span>
            </div>

            <div v-if="splitByDomain" class="flex shrink-0 flex-wrap items-center gap-2">
              <button v-if="card.event.review_run_id" type="button" class="btn h-8 px-3 text-xs" @click="$emit('open-run', card.event)">
                查看报告
              </button>
              <button v-if="card.event.summary_status === 'failed'" type="button" class="btn h-8 px-3 text-xs" :disabled="retrying === card.event.review_run_id" @click="retry(card.event)">
                <RotateCw :size="13" :class="retrying === card.event.review_run_id && 'animate-spin'" /> {{ retrying === card.event.review_run_id ? '重试中…' : '重试生成说明' }}
              </button>
            </div>
          </div>

          <div v-if="card.segments.length" class="mt-2 space-y-1.5">
            <p v-for="(segment, segIndex) in card.segments" :key="segIndex" class="whitespace-pre-line text-sm leading-6 text-slate-700">{{ segment }}</p>
          </div>
          <p v-else-if="card.event.error" class="mt-2 text-sm leading-6 text-rose-600">{{ card.event.error.message }}</p>
          <p v-else-if="card.event.summary_status && card.event.summary_status !== 'ready'" class="mt-2 text-sm leading-6 text-slate-400">进度说明生成中，稍后自动刷新。</p>

          <div v-if="card.event.failed_items?.length" class="mt-3">
            <h4 class="text-xs font-semibold text-slate-500">未通过项（{{ card.event.failed_items.length }}）</h4>
            <div class="mt-2 flex flex-wrap gap-2">
              <span v-for="(item, itemIndex) in card.event.failed_items" :key="`failed-${itemIndex}`" class="rounded-full border border-rose-200 bg-rose-50/80 px-2.5 py-1 text-xs font-medium text-rose-700">{{ item.item_name }}</span>
            </div>
          </div>
          <div v-if="card.event.passed_items?.length" class="mt-3">
            <h4 class="text-xs font-semibold text-slate-500">已通过项（{{ card.event.passed_items.length }}）</h4>
            <div class="mt-2 flex flex-wrap gap-2">
              <span v-for="(item, itemIndex) in card.event.passed_items" :key="`passed-${itemIndex}`" class="rounded-full border border-emerald-200 bg-emerald-50/80 px-2.5 py-1 text-xs font-medium text-emerald-700">{{ item.item_name }}</span>
            </div>
          </div>
        </section>
      </div>
    </AppCard>

    <!-- 交维进度时间线 -->
    <AppCard v-if="items.length || isGlobal" body-class="p-6">
      <template #header>
        <div class="min-w-0">
          <h2 class="label text-slate-800">{{ isGlobal ? '全量事件时间线' : '系统纳管时间线' }}</h2>
          <p class="mt-0.5 text-xs text-slate-500">
            共 {{ total || items.length }} 条事件记录（材料提交、审核判定与 AI 说明）<template v-if="truncated">，已展示最近 {{ items.length }} 条</template>
          </p>
        </div>
      </template>

      <template v-if="isGlobal" #actions>
        <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs">
          <button
            v-for="opt in statusFilters"
            :key="opt.value"
            type="button"
            class="h-7.5 px-3 text-xs font-medium transition-[background-color,color] rounded-[8px]"
            :class="selectedStatus === opt.value ? 'bg-blue-600 text-white shadow-xs font-semibold' : 'text-slate-600 hover:bg-slate-100/70'"
            @click="changeFilter(opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>
      </template>

      <div v-if="!items.length && !loading" class="rounded-[var(--radius-card)] border border-dashed border-slate-200/90 bg-white/50 p-10 text-center">
        <div class="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
          <Milestone :size="24" />
        </div>
        <p class="mt-3 text-sm font-semibold text-slate-700">暂无交维进度事件</p>
        <p class="mt-1 text-xs text-slate-400">提交材料开始审核后，将在此聚合展示时间线。</p>
      </div>

      <!-- 垂直时间线布局 -->
      <ol v-else-if="items.length" class="relative ml-4 space-y-7 border-l-2 border-slate-200/70 pl-6">
        <li v-for="event in items" :key="event.event_id" class="relative group">
          <!-- 时间线节点图标 -->
          <span
            class="absolute -left-[37px] top-0 flex h-7.5 w-7.5 items-center justify-center rounded-full border-2 border-white shadow-xs transition-transform group-hover:scale-110"
            :class="toneClass(eventTone(event))"
          >
            <component :is="eventIcon(event)" :size="14" />
          </span>

          <div class="rounded-xl border border-slate-100 bg-white/70 p-4 shadow-2xs transition-colors hover:bg-white hover:shadow-xs">
            <div class="flex flex-wrap items-start justify-between gap-3">
              <div class="min-w-0 flex-1">
                <div class="flex flex-wrap items-center gap-2">
                  <span v-if="event.system" class="rounded-md border border-slate-200/80 bg-slate-100/90 px-2 py-0.5 text-xs font-semibold text-slate-700">
                    {{ event.system.name || event.system.system_name }}
                  </span>
                  <p class="min-w-0 truncate text-sm font-semibold text-slate-900">{{ event.source_file_name || '材料提交' }}</p>
                  <!-- 多域系统的时间线要能一眼看出这条事件属于哪个材料域 -->
                  <span v-if="multiDomain && event.review_domain" class="rounded-md border border-slate-200/80 bg-slate-100/90 px-2 py-0.5 text-xs font-semibold text-slate-700">{{ reviewDomainLabel(event.review_domain) }}</span>
                  <span v-if="event.run_no" class="badge bg-slate-100 text-slate-600 border border-slate-200/60">第 {{ event.run_no }} 轮</span>
                  <StatusBadge v-if="event.processing_status && event.processing_status !== 'succeeded'" :value="event.processing_status" />
                  <StatusBadge v-if="event.review_status" :value="event.review_status" />
                  <span v-if="event.summary_status && event.summary_status !== 'ready'" class="badge" :class="toneClass(summaryMeta(event.summary_status).tone)">{{ summaryMeta(event.summary_status).text }}</span>
                </div>
                <p class="mt-1 text-xs text-slate-400">{{ formatFullDate(event.event_at) }}</p>
              </div>

              <div class="flex shrink-0 items-center gap-2">
                <button v-if="event.review_run_id" type="button" class="btn h-7.5 px-3 text-xs" @click="$emit('open-run', event)">
                  查看报告
                </button>
                <button v-if="event.summary_status === 'failed'" type="button" class="btn btn-ghost h-7.5 px-2.5 text-xs text-rose-600 hover:text-rose-700" :disabled="retrying === event.review_run_id" @click="retry(event)">
                  <RotateCw :size="12" :class="retrying === event.review_run_id && 'animate-spin'" /> 重试说明
                </button>
              </div>
            </div>

            <!-- 进度说明逐段渲染并保留段内换行；事件说明本身不带域标记 -->
            <div v-if="splitSummary(event.summary_text).length" class="mt-2.5 space-y-1.5">
              <p v-for="(segment, index) in splitSummary(event.summary_text)" :key="index" class="whitespace-pre-line text-sm leading-6 text-slate-600">{{ segment }}</p>
            </div>
            <p v-else-if="event.error" class="mt-2 text-sm leading-6 text-rose-600">{{ event.error.message }}</p>

            <!-- 检查项标签：未通过与已通过都列出来；全量时间线事件太多，只给系统视图展开 -->
            <div v-if="event.failed_items?.length" class="mt-3 flex flex-wrap items-center gap-1.5">
              <span class="text-[0.68rem] text-slate-400">未通过:</span>
              <span v-for="item in event.failed_items" :key="item.item_name" class="rounded-full border border-rose-200 bg-rose-50/80 px-2 py-0.5 text-[0.7rem] font-medium text-rose-700">
                {{ item.item_name }}
              </span>
            </div>
            <div v-if="!isGlobal && event.passed_items?.length" class="mt-2 flex flex-wrap items-center gap-1.5">
              <span class="text-[0.68rem] text-slate-400">已通过:</span>
              <span v-for="item in event.passed_items" :key="item.item_name" class="rounded-full border border-emerald-200 bg-emerald-50/80 px-2 py-0.5 text-[0.7rem] font-medium text-emerald-700">
                {{ item.item_name }}
              </span>
            </div>

          </div>
        </li>
      </ol>
    </AppCard>

    <div v-if="!loading && !isGlobal && !currentCards.length && !items.length" class="rounded-[var(--radius-card)] border border-dashed border-slate-200/90 bg-white/50 p-12 text-center">
      <div class="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
        <Milestone :size="24" />
      </div>
      <p class="mt-3 text-sm font-semibold text-slate-700">暂无交维进度事件</p>
      <p class="mt-1 text-xs text-slate-400">该系统尚未生成交维进度事件。</p>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { CircleCheck, CircleX, Clock3, FileText, LoaderCircle, Milestone, RotateCw } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import { fetchMilestones, fetchSystemMilestones, retryMilestoneSummary } from '../../api'
import { formatFullDate, readError, reviewDomainLabel, reviewDomainOf, summaryMeta, toneClass } from '../../lib/format'

const props = defineProps({
  systemId: { type: Number, default: null },
  systemName: { type: String, default: '' },
  isGlobal: { type: Boolean, default: false },
  // 系统级视图的查看范围：all 表示各域最新事件，单域只看该域。
  reviewDomain: { type: String, default: 'all' },
  // 终端任务完成后由父组件递增，强制重新取数（system/域可能都没变）。
  refreshKey: { type: Number, default: 0 },
})

const emit = defineEmits(['open-run'])

const items = ref([])
const total = ref(0)
const current = ref(null)
const currentByDomain = ref(null)
const summaryText = ref('')
const loading = ref(false)
const error = ref('')
const retrying = ref(null)
const selectedStatus = ref('all')

const statusFilters = [
  { label: '全部事件', value: 'all' },
  { label: '已通过', value: 'passed' },
  { label: '未通过', value: 'failed' },
]

let pollTimer = null
let loadController = null
let pollCount = 0
const MAX_POLLS = 24
const PAGE_SIZE = 100
const MAX_PAGES = 10

// 后端 summary_text 为分段文本；按空行切段，逐段渲染并保留段内换行。
function splitSummary(text) {
  return String(text || '')
    .split(/\n\s*\n/)
    .map((segment) => segment.trim())
    .filter(Boolean)
}

// 系统级 summary_text 每段以【域】起始。这里把域标记解析出来，由页面用 reviewDomainLabel
// 的文字标签（「B 域」「OS纳管」）标识所属域，而不是直接把【B】塞在正文里。
function parseDomainSegments(text) {
  return splitSummary(text)
    .map((segment) => {
      const matched = segment.match(/^【([^】]+)】\s*([\s\S]*)$/)
      if (!matched) return { domain: '', text: segment }
      return { domain: matched[1].trim(), text: matched[2].trim() }
    })
    .filter((segment) => segment.text)
}

// 该域这一段进度说明：优先取响应级分段文本中属于本域的那段，其次回落到事件自身的说明。
function segmentsFor(domain, event) {
  const marked = parseDomainSegments(summaryText.value).filter((segment) => segment.domain)
  if (domain && marked.length) {
    const own = marked.filter((segment) => reviewDomainOf(segment.domain) === reviewDomainOf(domain))
    if (own.length) return own.map((segment) => segment.text)
  }
  const own = parseDomainSegments(event?.summary_text).map((segment) => segment.text)
  if (own.length) return own
  return event?.error?.message ? [event.error.message] : []
}

// 系统级视图的当前进度：优先各域最新事件（current_by_domain），旧响应回落到单个 current。
const currentCards = computed(() => {
  const byDomain = currentByDomain.value
  if (byDomain && Object.keys(byDomain).length) {
    return Object.entries(byDomain).map(([domain, event]) => ({
      key: `domain:${domain}`,
      domain,
      title: reviewDomainLabel(domain),
      event,
      segments: segmentsFor(domain, event),
    }))
  }
  if (current.value) {
    return [{ key: 'current', domain: '', title: '', event: current.value, segments: segmentsFor('', current.value) }]
  }
  return []
})

// 只有一个材料域时不必再标一次域，保持与单域系统一致的简洁呈现。
const splitByDomain = computed(() => currentCards.value.length > 1)

// 事件记录超过翻页上限时如实说明只展示了最近多少条。
const truncated = computed(() => total.value > items.value.length)

// 时间线上并存多个材料域时，逐条事件标出所属域。
const multiDomain = computed(() => new Set(items.value.map((event) => event.review_domain).filter(Boolean)).size > 1)

const hasPendingSummary = computed(() =>
  items.value.some((event) => event.summary_status === 'pending' || event.summary_status === 'generating')
  || currentCards.value.some((card) => card.event?.summary_status === 'pending' || card.event?.summary_status === 'generating'),
)

function changeFilter(val) {
  selectedStatus.value = val
  load()
}

// 后端每页上限 100；最多翻 10 页，避免极端历史把这一次查询拖得太久。
function pageParams(offset) {
  const params = { limit: PAGE_SIZE, offset, review_domain: props.reviewDomain || 'all' }
  if (selectedStatus.value === 'passed') params.status = 'passed'
  if (selectedStatus.value === 'failed') params.status = 'failed'
  return params
}

function requestPage(offset, signal) {
  if (props.isGlobal || !props.systemId) return fetchMilestones(pageParams(offset), signal)
  return fetchSystemMilestones(props.systemId, pageParams(offset), signal)
}

// 轮询只取最新一页：同 event_id 的记录用新数据替换，新出现的事件补在最前面，顺序保持时间倒序。
function mergeLatest(list, incoming) {
  const known = new Map(list.map((event) => [event.event_id, event]))
  const ids = new Set(incoming.map((event) => event.event_id))
  return [...incoming.map((event) => known.get(event.event_id) || event), ...list.filter((event) => !ids.has(event.event_id))]
}

async function load(resetPoll = true) {
  clearTimeout(pollTimer)
  loadController?.abort()
  const controller = new AbortController()
  loadController = controller
  if (resetPoll) pollCount = 0
  loading.value = true
  error.value = ''
  try {
    // 事件记录要放全：首屏把整段历史翻完（逐页累积，翻到哪页断了也保留已取到的记录）；
    // 轮询只刷新最新一页，用于跟进正在生成的进度说明。
    const maxPages = resetPoll ? MAX_PAGES : 1
    const collected = []
    let latest = null
    for (let page = 0; page < maxPages; page += 1) {
      const data = await requestPage(page * PAGE_SIZE, controller.signal)
      if (controller.signal.aborted) return
      latest = data
      const pageItems = data.items || []
      collected.push(...pageItems)
      total.value = Number(data.total) || collected.length
      items.value = resetPoll ? [...collected] : mergeLatest(items.value, collected)
      if (!pageItems.length || collected.length >= total.value) break
    }
    if (!latest) return
    if (props.isGlobal || !props.systemId) {
      current.value = null
      currentByDomain.value = null
      summaryText.value = ''
    } else {
      current.value = latest.current || null
      currentByDomain.value = latest.current_by_domain || null
      summaryText.value = latest.summary_text || ''
    }
    schedulePoll()
  } catch (err) {
    if (!controller.signal.aborted) error.value = readError(err, '里程碑加载失败。')
  } finally {
    if (loadController === controller) loading.value = false
  }
}

function schedulePoll() {
  clearTimeout(pollTimer)
  if (hasPendingSummary.value && pollCount < MAX_POLLS) {
    pollCount += 1
    pollTimer = setTimeout(() => { load(false) }, 5000)
  }
}

async function retry(event) {
  if (!event?.review_run_id || retrying.value) return
  retrying.value = event.review_run_id
  error.value = ''
  try {
    await retryMilestoneSummary(event.review_run_id)
    await load()
  } catch (err) {
    error.value = readError(err, '重试进度说明失败。')
  } finally {
    retrying.value = null
  }
}

function eventTone(event) {
  if (event.processing_status === 'failed' || event.review_status === 'failed') return 'bad'
  if (event.processing_status === 'queued') return 'warn'
  if (event.processing_status === 'running') return 'info'
  if (event.review_status === 'passed') return 'ok'
  return 'primary'
}

function eventIcon(event) {
  if (event.processing_status === 'failed') return CircleX
  if (event.processing_status === 'queued') return Clock3
  if (event.processing_status === 'running') return LoaderCircle
  if (event.review_status === 'passed') return CircleCheck
  if (event.review_status === 'failed') return CircleX
  return FileText
}

watch(
  () => [props.systemId, props.isGlobal, props.reviewDomain, props.refreshKey],
  () => { load() },
  { immediate: true },
)

onBeforeUnmount(() => {
  clearTimeout(pollTimer)
  loadController?.abort()
})
</script>
