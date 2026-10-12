<template>
  <div class="flex flex-col gap-5">
    <!-- 顶部状态筛选（全局时间线模式下展示） -->
    <div v-if="isGlobal" class="card flex flex-wrap items-center justify-between gap-3 p-4">
      <div>
        <h2 class="label text-slate-800">交维总进度</h2>
        <p class="mt-0.5 text-xs text-slate-500">追踪所有在管系统材料投递、自动审核及 AI 进度洞察时间线</p>
      </div>
      <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white/80 p-0.5 shadow-2xs">
        <button
          v-for="opt in statusFilters"
          :key="opt.value"
          type="button"
          class="h-7 px-3 text-xs font-medium transition-colors rounded-[8px]"
          :class="selectedStatus === opt.value ? 'bg-blue-600 text-white shadow-xs font-semibold' : 'text-slate-600 hover:bg-slate-100/70'"
          @click="changeFilter(opt.value)"
        >
          {{ opt.label }}
        </button>
      </div>
    </div>

    <p v-if="error" class="card border border-rose-200 bg-rose-50/80 px-5 py-3 text-sm text-rose-700">{{ error }}</p>

    <div v-if="loading && !items.length" class="card space-y-3 p-5">
      <div v-for="n in 3" :key="n" class="loading-pulse h-16 rounded-[var(--radius-ctl)]" />
    </div>

    <!-- 当前最新进度概览卡片（单系统模式） -->
    <AppCard v-else-if="current && !isGlobal" title="当前最新进度" :subtitle="current.system?.name || systemName || ''">
      <div class="flex flex-wrap items-center gap-2">
        <StatusBadge v-if="current.processing_status && current.processing_status !== 'succeeded'" :value="current.processing_status" />
        <StatusBadge v-if="current.review_status" :value="current.review_status" />
        <span v-if="current.summary_status && current.summary_status !== 'ready'" class="badge" :class="toneClass(summaryMeta(current.summary_status).tone)">{{ summaryMeta(current.summary_status).text }}</span>
        <span v-if="current.run_no" class="badge bg-slate-100 text-slate-600 border border-slate-200/60">第 {{ current.run_no }} 轮</span>
        <span class="text-xs text-slate-400">{{ formatFullDate(current.event_at) }}</span>
      </div>

      <p v-if="current.summary_text" class="mt-3 whitespace-pre-wrap text-sm leading-6 text-slate-700">{{ current.summary_text }}</p>
      <p v-else-if="current.error" class="mt-3 text-sm leading-6 text-rose-600">{{ current.error.message }}</p>
      <p v-else-if="current.summary_status && current.summary_status !== 'ready'" class="mt-3 text-sm leading-6 text-slate-400">进度说明生成中，稍后自动刷新。</p>

      <div v-if="current.failed_items?.length" class="mt-4">
        <h4 class="text-xs font-semibold text-slate-500">未通过项（{{ current.failed_items.length }}）</h4>
        <div class="mt-2 flex flex-wrap gap-2">
          <span v-for="item in current.failed_items" :key="item.item_name" class="rounded-full border border-rose-200 bg-rose-50/80 px-2.5 py-1 text-xs font-medium text-rose-700">{{ item.item_name }}</span>
        </div>
      </div>
      <div v-if="current.needs_review_items?.length" class="mt-3">
        <h4 class="text-xs font-semibold text-slate-500">待人工复核项（{{ current.needs_review_items.length }}）</h4>
        <div class="mt-2 flex flex-wrap gap-2">
          <span v-for="item in current.needs_review_items" :key="item.item_name" class="rounded-full border border-amber-200 bg-amber-50/80 px-2.5 py-1 text-xs font-medium text-amber-700">{{ item.item_name }}</span>
        </div>
      </div>
      <div v-if="current.passed_items?.length" class="mt-3">
        <h4 class="text-xs font-semibold text-slate-500">已通过项（{{ current.passed_items.length }}）</h4>
        <div class="mt-2 flex flex-wrap gap-2">
          <span v-for="item in current.passed_items" :key="item.item_name" class="rounded-full border border-emerald-200 bg-emerald-50/80 px-2.5 py-1 text-xs font-medium text-emerald-700">{{ item.item_name }}</span>
        </div>
      </div>

      <div v-if="current.summary_status === 'failed'" class="mt-4">
        <button type="button" class="btn h-8 px-3 text-xs" :disabled="retrying === current.review_run_id" @click="retry(current)">
          <RotateCw :size="13" :class="retrying === current.review_run_id && 'animate-spin'" /> {{ retrying === current.review_run_id ? '重试中…' : '重试生成说明' }}
        </button>
      </div>
    </AppCard>

    <!-- 交维进度时间线 -->
    <AppCard v-if="items.length" body-class="p-6">
      <template #header>
        <div class="min-w-0">
          <h2 class="label text-slate-800">{{ isGlobal ? '全量事件时间线' : '系统纳管时间线' }}</h2>
          <p class="mt-0.5 text-xs text-slate-500">共 {{ items.length }} 条事件记录（材料提交、审核判定与 AI 说明）</p>
        </div>
      </template>

      <!-- 垂直时间线布局 -->
      <ol class="relative ml-4 space-y-7 border-l-2 border-slate-200/70 pl-6">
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

            <!-- 进度说明直接输出（字体大小与检查项说明一致） -->
            <p v-if="event.summary_text" class="mt-2.5 whitespace-pre-wrap text-sm leading-6 text-slate-600">{{ event.summary_text }}</p>
            <p v-else-if="event.error" class="mt-2 text-sm leading-6 text-rose-600">{{ event.error.message }}</p>

            <!-- 未通过项标签 -->
            <div v-if="event.failed_items?.length" class="mt-3 flex flex-wrap items-center gap-1.5">
              <span class="text-[0.68rem] text-slate-400">未通过:</span>
              <span v-for="item in event.failed_items" :key="item.item_name" class="rounded-full border border-rose-200 bg-rose-50/80 px-2 py-0.5 text-[0.7rem] font-medium text-rose-700">
                {{ item.item_name }}
              </span>
            </div>

            <!-- 待复核项标签 -->
            <div v-if="event.needs_review_items?.length" class="mt-2 flex flex-wrap items-center gap-1.5">
              <span class="text-[0.68rem] text-amber-500 font-medium">待复核:</span>
              <span v-for="item in event.needs_review_items" :key="item.item_name" class="rounded-full border border-amber-200 bg-amber-50/80 px-2 py-0.5 text-[0.7rem] font-medium text-amber-700">
                {{ item.item_name }}
              </span>
            </div>
          </div>
        </li>
      </ol>
    </AppCard>

    <div v-if="!loading && !current && !items.length" class="card p-12 text-center">
      <div class="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
        <Milestone :size="24" />
      </div>
      <p class="mt-3 text-sm font-semibold text-slate-700">暂无交维进度事件</p>
      <p class="mt-1 text-xs text-slate-400">{{ isGlobal ? '提交材料开始审核后，将在此聚合展示时间线。' : '该系统尚未生成交维进度事件。' }}</p>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { CircleCheck, CircleX, Clock3, FileText, LoaderCircle, Milestone, RotateCw } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import { fetchMilestones, fetchSystemMilestones, retryMilestoneSummary } from '../../api'
import { formatFullDate, readError, summaryMeta, toneClass } from '../../lib/format'

const props = defineProps({
  systemId: { type: Number, default: null },
  systemName: { type: String, default: '' },
  isGlobal: { type: Boolean, default: false },
})

const emit = defineEmits(['open-run'])

const items = ref([])
const current = ref(null)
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
let pollCount = 0
const MAX_POLLS = 24

const hasPendingSummary = computed(() =>
  items.value.some((event) => event.summary_status === 'pending' || event.summary_status === 'generating')
  || current.value?.summary_status === 'pending' || current.value?.summary_status === 'generating',
)

function changeFilter(val) {
  selectedStatus.value = val
  load()
}

async function load(resetPoll = true) {
  if (resetPoll) pollCount = 0
  loading.value = true
  error.value = ''
  try {
    if (props.isGlobal || !props.systemId) {
      const params = { limit: 50 }
      if (selectedStatus.value === 'passed') params.status = 'passed'
      if (selectedStatus.value === 'failed') params.status = 'failed'
      const data = await fetchMilestones(params)
      items.value = data.items || []
      current.value = null
    } else {
      const data = await fetchSystemMilestones(props.systemId, { limit: 50 })
      items.value = data.items || []
      current.value = data.current || null
    }
    schedulePoll()
  } catch (err) {
    error.value = readError(err, '里程碑加载失败。')
  } finally {
    loading.value = false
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
  () => [props.systemId, props.isGlobal],
  () => { load() },
  { immediate: true },
)

onBeforeUnmount(() => clearTimeout(pollTimer))
</script>
