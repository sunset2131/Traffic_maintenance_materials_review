<template>
  <div>
    <p v-if="error" class="flex items-center justify-between gap-3 border-b border-[color:var(--color-hair)] bg-[color:var(--color-bad-soft)] px-5 py-2 text-sm text-[color:var(--color-bad)]">
      {{ error }}
      <button type="button" class="btn h-7 shrink-0 px-2 text-xs" @click="$emit('refresh')">重试</button>
    </p>

    <SkeletonList v-if="loading" :rows="4" height="3.25rem" />

    <div v-else-if="activeTasks.length" class="divide-hair">
      <div v-for="task in activeRows" :key="task.id" class="row">
        <LoaderCircle :size="16" class="shrink-0 text-[color:var(--color-primary)]" :class="task.status === 'running' && 'animate-spin'" />
        <div class="min-w-0 flex-1">
          <p class="truncate text-sm font-medium text-[color:var(--color-ink)]" :title="taskTargetText(task)">{{ taskTargetText(task) }}</p>
          <p class="truncate text-xs text-[color:var(--color-ink-soft)]" :title="task.source_file_name">{{ task.source_file_name }}</p>
          <p class="text-xs text-[color:var(--color-muted)]">
            {{ taskTypeText(task.task_type) }}<template v-if="taskDomainText(task)"> · {{ taskDomainText(task) }}</template> · {{ formatDate(task.created_at) }}
            <span v-if="task.progress?.phaseLabel" class="text-[color:var(--color-primary)]">· {{ task.progress.phaseLabel }}</span>
          </p>
          <p v-if="task.progress?.counts || task.progress?.currentFile" class="mt-0.5 truncate text-xs text-[color:var(--color-muted)]">
            <template v-if="task.progress.counts">{{ task.progress.counts }}</template>
            <template v-if="task.progress.counts && task.progress.currentFile"> · </template>
            <template v-if="task.progress.currentFile">{{ task.progress.currentFile }}</template>
          </p>
          <p
            v-if="task.progress?.heartbeatAgo"
            class="mt-0.5 text-xs"
            :class="task.progress.heartbeatStale ? 'text-amber-600' : 'text-[color:var(--color-faint)]'"
            :title="task.progress.heartbeatStale ? '工作进程心跳超过 90 秒未刷新，可能已停滞' : '工作进程仍在刷新心跳，不代表剩余耗时'"
          >
            心跳 {{ task.progress.heartbeatAgo }}{{ task.progress.heartbeatStale ? '（可能已停滞）' : '' }}
          </p>
        </div>
        <StatusBadge :value="task.status === 'running' ? 'running' : 'queued'" />
      </div>
    </div>

    <div v-if="!loading && terminal.length" class="divide-hair" :class="activeTasks.length && 'border-t border-[color:var(--color-hair)]'">
      <div v-for="task in terminal" :key="task.id" class="row">
        <CircleCheck v-if="task.status === 'succeeded'" :size="16" class="shrink-0 text-[color:var(--color-ok)]" />
        <CircleX v-else :size="16" class="shrink-0 text-[color:var(--color-bad)]" />

        <div class="min-w-0 flex-1">
          <p class="truncate text-sm text-[color:var(--color-ink-soft)]" :title="taskTargetText(task)">{{ taskTargetText(task) }}</p>
          <p class="truncate text-xs text-[color:var(--color-faint)]" :title="task.source_file_name">{{ task.source_file_name }}</p>
          <p class="text-xs text-[color:var(--color-muted)]">{{ taskTypeText(task.task_type) }}{{ task.run_no ? ` · 第 ${task.run_no} 轮` : '' }}</p>
          <p v-if="task.status === 'failed'" class="mt-0.5 break-words text-xs text-[color:var(--color-bad)]">{{ task.error_message || '审核失败。' }}</p>
        </div>

        <div v-if="task.status === 'succeeded'" class="flex shrink-0 items-center gap-4">
          <span class="hidden flex-col items-end sm:flex">
            <span class="text-[0.62rem] text-[color:var(--color-faint)]">成绩</span>
            <span class="num text-sm font-semibold text-[color:var(--color-ink)]">{{ formatScore(task.average_score) }}</span>
          </span>
          <span class="flex flex-col items-end">
            <span class="text-[0.62rem] text-[color:var(--color-faint)]">时间</span>
            <span class="num text-xs text-[color:var(--color-muted)]">{{ formatDate(task.finished_at || task.created_at) }}</span>
          </span>
        </div>
        <span v-else class="num shrink-0 text-xs text-[color:var(--color-muted)]">{{ formatDate(task.finished_at || task.created_at) }}</span>

        <button v-if="task.status === 'succeeded' && task.review_run_id" type="button" class="btn h-7 shrink-0 px-2 text-xs" @click="$emit('view-report', task)">查看</button>
      </div>
    </div>

    <p v-if="!loading && !activeTasks.length && !terminal.length && !error" class="px-5 py-8 text-center text-sm text-[color:var(--color-muted)]">
      暂无审核任务。
    </p>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { CircleCheck, CircleX, LoaderCircle } from 'lucide-vue-next'
import StatusBadge from '../ui/StatusBadge.vue'
import SkeletonList from '../ui/SkeletonList.vue'
import { formatDate, formatScore, taskDomainText, taskProgress, taskTargetText, taskTypeText } from '../../lib/format'

const props = defineProps({
  activeTasks: { type: Array, default: () => [] },
  recentTasks: { type: Array, default: () => [] },
  error: { type: String, default: '' },
  loading: { type: Boolean, default: false },
})

defineEmits(['view-report', 'refresh'])

const terminal = computed(() =>
  props.recentTasks.filter((task) => task.status === 'succeeded' || task.status === 'failed'),
)

// 进度模型只算一次，避免模板里重复构造 Date。
const activeRows = computed(() =>
  props.activeTasks.map((task) => ({ ...task, progress: taskProgress(task) })),
)
</script>
