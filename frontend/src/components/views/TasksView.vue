<template>
  <div class="flex flex-col gap-4">
    <AppCard title="进行中" :subtitle="`${activeTasks.length} 个任务`" body-class="p-0">
      <SkeletonList v-if="loading" :rows="2" height="3.5rem" />
      <div v-else-if="!activeTasks.length" class="p-5">
        <EmptyState :icon="ListChecks" title="没有进行中的任务" hint="提交材料后会在这里看到排队与审核进度。" />
      </div>
      <ul v-else class="divide-hair">
        <li v-for="task in activeRows" :key="task.id" class="flex flex-col gap-3 px-5 py-4">
          <div class="flex items-start gap-3">
            <IconChip :icon="LoaderCircle" tone="primary" size="sm" spin class="radar-running mt-0.5" />
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-2">
                <p class="truncate text-sm font-semibold text-slate-900" :title="taskTargetText(task)">{{ taskTargetText(task) }}</p>
                <p class="truncate text-xs text-slate-500" :title="task.source_file_name">{{ task.source_file_name }}</p>
                <span v-if="task.progress?.phaseLabel" class="badge border border-blue-200/60 bg-blue-50 text-blue-600">{{ task.progress.phaseLabel }}</span>
              </div>
              <p class="mt-0.5 text-xs text-slate-500">
                {{ taskTypeText(task.task_type) }} · 任务 #{{ task.id }}<template v-if="taskDomainText(task)"> · {{ taskDomainText(task) }}</template>
              </p>
              <div class="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
                <span v-if="task.progress?.counts" class="font-medium text-slate-600">{{ task.progress.counts }}</span>
                <span
                  v-if="task.progress?.heartbeatAgo"
                  :class="task.progress.heartbeatStale ? 'font-medium text-amber-600' : 'text-slate-400'"
                  :title="task.progress.heartbeatStale ? '工作进程心跳超过 90 秒未刷新，可能已停滞' : '工作进程仍在刷新心跳，不代表剩余耗时'"
                >
                  心跳 {{ task.progress.heartbeatAgo }}{{ task.progress.heartbeatStale ? '（可能已停滞）' : '' }}
                </span>
              </div>
              <p v-if="task.progress?.currentFile" class="mt-0.5 truncate text-xs text-slate-400" :title="task.progress.currentFile">
                正在处理：{{ task.progress.currentFile }}
              </p>
            </div>
            <StatusBadge :value="task.status" />
          </div>

          <!-- 真实后端阶段步进条（不虚构整轮百分比） -->
          <ol class="grid grid-cols-4 gap-2 pl-10">
            <li
              v-for="(stage, idx) in PHASE_STAGES"
              :key="stage.key"
              class="flex flex-col gap-1.5"
            >
              <div class="flex items-center gap-1.5 text-[0.7rem]">
                <span
                  class="flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[0.62rem] font-bold"
                  :class="idx < task.stageIndex
                    ? 'bg-emerald-500 text-white'
                    : idx === task.stageIndex
                      ? 'bg-blue-600 text-white ring-2 ring-blue-100'
                      : 'bg-slate-200 text-slate-500'"
                >
                  <Check v-if="idx < task.stageIndex" class="h-2.5 w-2.5" />
                  <span v-else>{{ idx + 1 }}</span>
                </span>
                <span
                  class="truncate font-medium"
                  :class="idx < task.stageIndex
                    ? 'text-emerald-700'
                    : idx === task.stageIndex
                      ? 'font-semibold text-blue-700'
                      : 'text-slate-400'"
                >
                  {{ stage.label }}
                </span>
              </div>
              <div
                class="h-1 rounded-full transition-colors"
                :class="idx < task.stageIndex
                  ? 'bg-emerald-500'
                  : idx === task.stageIndex
                    ? 'bg-blue-500'
                    : 'bg-slate-100'"
              />
            </li>
          </ol>
        </li>
      </ul>
    </AppCard>

    <AppCard title="最近完成" :subtitle="terminalSubtitle" body-class="p-0">
      <template #actions>
        <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs" role="group" aria-label="按完成结果筛选">
          <button
            v-for="tab in terminalTabs"
            :key="tab.value"
            type="button"
            class="h-7.5 rounded-[8px] px-2.5 text-xs font-medium transition-colors"
            :class="terminalFilter === tab.value ? 'bg-blue-600 font-semibold text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100/80'"
            @click="terminalFilter = tab.value"
          >
            {{ tab.label }} <span class="num opacity-80">({{ tab.count }})</span>
          </button>
        </div>
      </template>

      <p v-if="error" class="border-b border-[color:var(--color-hair)] bg-[color:var(--color-bad-soft)] px-5 py-2 text-sm text-[color:var(--color-bad)]">{{ error }}</p>
      <SkeletonList v-if="loading" :rows="4" height="3.5rem" />
      <div v-else-if="!filteredTerminal.length" class="p-5">
        <EmptyState
          :icon="History"
          :title="terminal.length ? '当前筛选下无历史任务' : '暂无历史任务'"
          :hint="terminal.length ? '切换上方状态筛选查看其余记录。' : '审核完成后这里会保留结果。'"
        />
      </div>
      <ul v-else class="divide-hair">
        <li v-for="task in filteredTerminal" :key="task.id" class="row items-start">
          <IconChip :icon="task.status === 'succeeded' ? CircleCheck : CircleX" :tone="task.status === 'succeeded' ? 'ok' : 'bad'" size="sm" class="mt-0.5" />
          <div class="min-w-0 flex-1">
            <p class="truncate text-sm font-medium text-[color:var(--color-ink-soft)]" :title="taskTargetText(task)">
              {{ taskTargetText(task) }} <span class="text-[color:var(--color-faint)]">#{{ task.id }}</span>
            </p>
            <p class="truncate text-xs text-[color:var(--color-faint)]" :title="task.source_file_name">{{ task.source_file_name }}</p>
            <p class="text-xs text-[color:var(--color-muted)]">
              {{ taskTypeText(task.task_type) }} · {{ formatDate(task.finished_at || task.created_at) }}<template v-if="taskDomainText(task)"> · {{ taskDomainText(task) }}</template>
            </p>
            <div v-if="task.status === 'failed'" class="mt-1.5 rounded-lg border border-rose-200/70 bg-rose-50/60 px-3 py-2">
              <p
                class="break-words text-xs leading-5 text-rose-700"
                :class="!expandedErrors.has(task.id) && isLongError(task.error_message) ? 'line-clamp-2' : 'whitespace-pre-wrap'"
              >
                {{ task.error_message || '审核失败。' }}
              </p>
              <div class="mt-1.5 flex flex-wrap items-center gap-3 text-[0.72rem]">
                <button
                  v-if="isLongError(task.error_message)"
                  type="button"
                  class="font-medium text-rose-600 hover:underline"
                  @click="toggleErrorExpand(task.id)"
                >
                  {{ expandedErrors.has(task.id) ? '收起错误详情' : '展开完整错误' }}
                </button>
                <button
                  type="button"
                  class="inline-flex items-center gap-1 font-medium text-slate-600 hover:text-slate-900"
                  @click="copyError(task)"
                >
                  <Check v-if="copiedTaskId === task.id" class="h-3 w-3 text-emerald-600" />
                  <Copy v-else class="h-3 w-3" />
                  <span>{{ copiedTaskId === task.id ? '已复制错误' : '复制错误' }}</span>
                </button>
              </div>
            </div>
          </div>
          <button v-if="task.status === 'succeeded' && task.review_run_id" type="button" class="btn h-8 shrink-0 px-2.5 text-xs" @click="$emit('view-report', task)">查看报告</button>
          <button v-else-if="task.status === 'failed'" type="button" class="btn h-8 shrink-0 px-2.5 text-xs" @click="$emit('resubmit', task)">重新提交</button>
        </li>
      </ul>
    </AppCard>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, reactive, ref } from 'vue'
import { Check, CircleCheck, CircleX, Copy, History, ListChecks, LoaderCircle } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import IconChip from '../ui/IconChip.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import EmptyState from '../ui/EmptyState.vue'
import SkeletonList from '../ui/SkeletonList.vue'
import { formatDate, taskDomainText, taskProgress, taskTargetText, taskTypeText } from '../../lib/format'

const props = defineProps({
  activeTasks: { type: Array, default: () => [] },
  recentTasks: { type: Array, default: () => [] },
  error: { type: String, default: '' },
  loading: { type: Boolean, default: false },
})

defineEmits(['view-report', 'resubmit'])

const PHASE_STAGES = [
  { key: 'unpack', label: '读取解包' },
  { key: 'parse', label: '解析分类' },
  { key: 'review', label: 'AI 核查' },
  { key: 'persist', label: '落库归档' },
]

const PHASE_TO_STAGE = {
  queued: 0,
  reading_archive: 0,
  extracting: 0,
  detecting_domain: 0,
  parsing: 1,
  classifying: 1,
  reviewing: 2,
  extracting_workbooks: 3,
  persisting: 3,
  cleanup: 3,
}

function stageIndexOf(task) {
  const key = String(task?.phase || '').trim().toLowerCase()
  if (key in PHASE_TO_STAGE) return PHASE_TO_STAGE[key]
  return task?.status === 'running' ? 1 : 0
}

const terminalFilter = ref('all')
const expandedErrors = reactive(new Set())
const copiedTaskId = ref(null)
let copyTimer = null

const terminal = computed(() =>
  props.recentTasks.filter((task) => task.status === 'succeeded' || task.status === 'failed'),
)

const succeededCount = computed(() => terminal.value.filter((task) => task.status === 'succeeded').length)
const failedCount = computed(() => terminal.value.filter((task) => task.status === 'failed').length)

const terminalTabs = computed(() => [
  { value: 'all', label: '全部', count: terminal.value.length },
  { value: 'succeeded', label: '成功', count: succeededCount.value },
  { value: 'failed', label: '失败', count: failedCount.value },
])

const filteredTerminal = computed(() => {
  if (terminalFilter.value === 'all') return terminal.value
  return terminal.value.filter((task) => task.status === terminalFilter.value)
})

const terminalSubtitle = computed(() => {
  if (terminalFilter.value === 'all') return `${terminal.value.length} 条`
  return `${filteredTerminal.value.length} / ${terminal.value.length} 条`
})

// 进度模型只算一次，避免模板里重复构造 Date。
const activeRows = computed(() =>
  props.activeTasks.map((task) => ({
    ...task,
    progress: taskProgress(task),
    stageIndex: stageIndexOf(task),
  })),
)

function isLongError(message) {
  const text = String(message || '')
  return text.length > 110 || text.includes('\n')
}

function toggleErrorExpand(taskId) {
  if (expandedErrors.has(taskId)) expandedErrors.delete(taskId)
  else expandedErrors.add(taskId)
}

async function copyError(task) {
  const text = String(task?.error_message || '审核失败。')
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
    } else {
      const textarea = document.createElement('textarea')
      textarea.value = text
      textarea.style.position = 'fixed'
      textarea.style.opacity = '0'
      document.body.appendChild(textarea)
      textarea.select()
      document.execCommand('copy')
      textarea.remove()
    }
    copiedTaskId.value = task.id
    clearTimeout(copyTimer)
    copyTimer = setTimeout(() => { copiedTaskId.value = null }, 2000)
  } catch {
    // 忽略剪贴板权限拒绝
  }
}

onBeforeUnmount(() => clearTimeout(copyTimer))
</script>
