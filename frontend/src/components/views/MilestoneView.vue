<template>
  <div class="flex flex-col gap-4">
    <p v-if="error" class="card px-5 py-3 text-sm text-[color:var(--color-bad)]">{{ error }}</p>

    <div v-if="loading && !items.length" class="card space-y-3 p-5">
      <div v-for="n in 3" :key="n" class="loading-pulse h-16 rounded-[var(--radius-ctl)] bg-[#f1f3f6]" />
    </div>

    <!-- 当前进度 -->
    <AppCard v-else-if="current" title="当前进度" :subtitle="current.system?.name || systemName || ''">
      <div class="flex flex-wrap items-center gap-2">
        <StatusBadge v-if="current.processing_status && current.processing_status !== 'succeeded'" :value="current.processing_status" />
        <StatusBadge v-if="current.review_status" :value="current.review_status" />
        <span v-if="current.summary_status && current.summary_status !== 'ready'" class="badge" :class="toneClass(summaryMeta(current.summary_status).tone)">{{ summaryMeta(current.summary_status).text }}</span>
        <span v-if="current.run_no" class="badge bg-[#f1f3f6] text-[color:var(--color-muted)]">第 {{ current.run_no }} 轮</span>
        <span class="text-xs text-[color:var(--color-faint)]">{{ formatFullDate(current.event_at) }}</span>
      </div>

      <p v-if="current.summary_text" class="mt-3 whitespace-pre-wrap text-sm leading-6 text-[color:var(--color-ink-soft)]">{{ current.summary_text }}</p>
      <p v-else-if="current.error" class="mt-3 text-sm leading-6 text-[color:var(--color-bad)]">{{ current.error.message }}</p>
      <p v-else-if="current.summary_status && current.summary_status !== 'ready'" class="mt-3 text-sm leading-6 text-[color:var(--color-muted)]">AI 进度说明生成中，稍后自动刷新。</p>

      <div v-if="current.failed_items?.length" class="mt-4">
        <h4 class="text-xs font-semibold text-[color:var(--color-muted)]">未通过项（{{ current.failed_items.length }}）</h4>
        <div class="mt-2 flex flex-wrap gap-2">
          <span v-for="item in current.failed_items" :key="item.item_name" class="rounded-full bg-[color:var(--color-bad-soft)] px-2.5 py-1 text-xs font-medium text-[color:var(--color-bad)]">{{ item.item_name }}</span>
        </div>
      </div>
      <div v-if="current.passed_items?.length" class="mt-3">
        <h4 class="text-xs font-semibold text-[color:var(--color-muted)]">已通过项（{{ current.passed_items.length }}）</h4>
        <div class="mt-2 flex flex-wrap gap-2">
          <span v-for="item in current.passed_items" :key="item.item_name" class="rounded-full bg-[color:var(--color-ok-soft)] px-2.5 py-1 text-xs font-medium text-[color:var(--color-ok)]">{{ item.item_name }}</span>
        </div>
      </div>

      <div v-if="current.summary_status === 'failed'" class="mt-4">
        <button type="button" class="btn h-8 px-3 text-xs" :disabled="retrying === current.review_run_id" @click="retry(current)">
          <RotateCw :size="13" /> {{ retrying === current.review_run_id ? '重试中…' : '重试生成说明' }}
        </button>
      </div>
    </AppCard>

    <!-- 时间线 -->
    <AppCard v-if="items.length" body-class="p-0">
      <template #header>
        <div class="min-w-0">
          <h2 class="label">时间线</h2>
          <p class="mt-0.5 text-xs text-[color:var(--color-muted)]">提交、审核与进度说明事件</p>
        </div>
      </template>

      <ol class="divide-hair">
        <li v-for="event in items" :key="event.event_id" class="flex gap-4 px-5 py-4">
          <span class="chip mt-0.5 h-9 w-9 shrink-0" :class="toneClass(eventTone(event))">
            <component :is="eventIcon(event)" :size="16" />
          </span>

          <div class="min-w-0 flex-1">
            <div class="flex flex-wrap items-center gap-2">
              <p class="min-w-0 truncate text-sm font-semibold text-[color:var(--color-ink)]">{{ event.source_file_name || '未命名材料' }}</p>
              <span v-if="event.run_no" class="badge bg-[#f1f3f6] text-[color:var(--color-muted)]">第 {{ event.run_no }} 轮</span>
              <StatusBadge v-if="event.processing_status && event.processing_status !== 'succeeded'" :value="event.processing_status" />
              <StatusBadge v-if="event.review_status" :value="event.review_status" />
              <span v-if="event.summary_status && event.summary_status !== 'ready'" class="badge" :class="toneClass(summaryMeta(event.summary_status).tone)">{{ summaryMeta(event.summary_status).text }}</span>
            </div>

            <p class="mt-1 text-xs text-[color:var(--color-muted)]">{{ formatFullDate(event.event_at) }}</p>

            <p v-if="event.summary_text" class="mt-2 whitespace-pre-wrap text-sm leading-6 text-[color:var(--color-ink-soft)]">{{ event.summary_text }}</p>
            <p v-else-if="event.error" class="mt-2 text-sm leading-6 text-[color:var(--color-bad)]">{{ event.error.message }}</p>

            <div v-if="event.failed_items?.length" class="mt-2 flex flex-wrap gap-1.5">
              <span v-for="item in event.failed_items" :key="item.item_name" class="rounded-full bg-[color:var(--color-bad-soft)] px-2 py-0.5 text-[0.7rem] font-medium text-[color:var(--color-bad)]">{{ item.item_name }}</span>
            </div>
          </div>

          <div class="flex shrink-0 flex-col items-end gap-1.5">
            <button v-if="event.review_run_id" type="button" class="btn h-7 px-2 text-xs" @click="$emit('open-run', event)">查看报告</button>
            <button v-if="event.summary_status === 'failed'" type="button" class="btn btn-ghost h-7 px-2 text-xs" :disabled="retrying === event.review_run_id" @click="retry(event)">
              <RotateCw :size="12" /> 重试说明
            </button>
          </div>
        </li>
      </ol>
    </AppCard>

    <p v-if="!loading && !current && !items.length" class="card p-10 text-center text-sm text-[color:var(--color-muted)]">该系统还没有交维进度记录。</p>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { CircleCheck, CircleX, Clock3, FileText, LoaderCircle, RotateCw } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import { fetchSystemMilestones, retryMilestoneSummary } from '../../api'
import { formatFullDate, readError, summaryMeta, toneClass } from '../../lib/format'

const props = defineProps({
  systemId: { type: Number, default: null },
  systemName: { type: String, default: '' },
})

const emit = defineEmits(['open-run'])

const items = ref([])
const current = ref(null)
const loading = ref(false)
const error = ref('')
const retrying = ref(null)

let pollTimer = null
let pollCount = 0
const MAX_POLLS = 24

const hasPendingSummary = computed(() =>
  items.value.some((event) => event.summary_status === 'pending' || event.summary_status === 'generating')
  || current.value?.summary_status === 'pending' || current.value?.summary_status === 'generating',
)

async function load(resetPoll = true) {
  if (resetPoll) pollCount = 0
  if (!props.systemId) {
    items.value = []
    current.value = null
    return
  }
  loading.value = true
  error.value = ''
  try {
    const data = await fetchSystemMilestones(props.systemId, { limit: 50 })
    items.value = data.items || []
    current.value = data.current || null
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
  () => props.systemId,
  () => { load() },
  { immediate: true },
)

onBeforeUnmount(() => clearTimeout(pollTimer))
</script>
