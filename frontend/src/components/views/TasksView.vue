<template>
  <div class="flex flex-col gap-4">
    <AppCard title="进行中" :subtitle="`${activeTasks.length} 个任务`" body-class="p-0">
      <SkeletonList v-if="loading" :rows="2" height="3.5rem" />
      <div v-else-if="!activeTasks.length" class="p-5">
        <EmptyState :icon="ListChecks" title="没有进行中的任务" hint="提交材料后会在这里看到排队与审核进度。" />
      </div>
      <ul v-else class="divide-hair">
        <li v-for="task in activeRows" :key="task.id" class="row">
          <IconChip :icon="LoaderCircle" tone="primary" size="sm" class="radar-running animate-spin" />
          <div class="min-w-0 flex-1">
            <div class="flex flex-wrap items-center gap-2">
              <p class="truncate text-sm font-semibold text-slate-900" :title="taskTargetText(task)">{{ taskTargetText(task) }}</p>
              <p class="truncate text-xs text-slate-500" :title="task.source_file_name">{{ task.source_file_name }}</p>
              <span v-if="task.progress?.phaseLabel" class="badge border border-blue-200/60 bg-blue-50 text-blue-600">{{ task.progress.phaseLabel }}</span>
            </div>
            <p class="text-xs text-slate-500">
              {{ taskTypeText(task.task_type) }} · 任务 #{{ task.id }}<template v-if="taskDomainText(task)"> · {{ taskDomainText(task) }}</template>
            </p>
            <p v-if="task.progress?.counts" class="mt-0.5 text-xs text-slate-500">{{ task.progress.counts }}</p>
            <p v-if="task.progress?.currentFile" class="mt-0.5 truncate text-xs text-slate-400" :title="task.progress.currentFile">
              正在处理：{{ task.progress.currentFile }}
            </p>
            <p
              v-if="task.progress?.heartbeatAgo"
              class="mt-0.5 text-xs"
              :class="task.progress.heartbeatStale ? 'text-amber-600' : 'text-slate-400'"
              :title="task.progress.heartbeatStale ? '工作进程心跳超过 90 秒未刷新，可能已停滞' : '工作进程仍在刷新心跳，不代表剩余耗时'"
            >
              心跳 {{ task.progress.heartbeatAgo }}{{ task.progress.heartbeatStale ? '（可能已停滞）' : '' }}
            </p>
          </div>
          <StatusBadge :value="task.status" />
        </li>
      </ul>
    </AppCard>

    <AppCard title="最近完成" :subtitle="`${terminal.length} 条`" body-class="p-0">
      <p v-if="error" class="border-b border-[color:var(--color-hair)] bg-[color:var(--color-bad-soft)] px-5 py-2 text-sm text-[color:var(--color-bad)]">{{ error }}</p>
      <SkeletonList v-if="loading" :rows="4" height="3.5rem" />
      <div v-else-if="!terminal.length" class="p-5">
        <EmptyState :icon="History" title="暂无历史任务" hint="审核完成后这里会保留结果。" />
      </div>
      <ul v-else class="divide-hair">
        <li v-for="task in terminal" :key="task.id" class="row">
          <IconChip :icon="task.status === 'succeeded' ? CircleCheck : CircleX" :tone="task.status === 'succeeded' ? 'ok' : 'bad'" size="sm" />
          <div class="min-w-0 flex-1">
            <p class="truncate text-sm text-[color:var(--color-ink-soft)]" :title="taskTargetText(task)">
              {{ taskTargetText(task) }} <span class="text-[color:var(--color-faint)]">#{{ task.id }}</span>
            </p>
            <p class="truncate text-xs text-[color:var(--color-faint)]" :title="task.source_file_name">{{ task.source_file_name }}</p>
            <p class="text-xs text-[color:var(--color-muted)]">
              {{ taskTypeText(task.task_type) }} · {{ formatDate(task.finished_at || task.created_at) }}<template v-if="taskDomainText(task)"> · {{ taskDomainText(task) }}</template>
            </p>
            <p v-if="task.status === 'failed'" class="mt-0.5 break-words text-xs text-[color:var(--color-bad)]">{{ task.error_message || '审核失败。' }}</p>
          </div>
          <button v-if="task.status === 'succeeded' && task.review_run_id" type="button" class="btn h-8 shrink-0 px-2.5 text-xs" @click="$emit('view-report', task)">查看报告</button>
          <button v-else-if="task.status === 'failed'" type="button" class="btn h-8 shrink-0 px-2.5 text-xs" @click="$emit('resubmit', task)">重新提交</button>
        </li>
      </ul>
    </AppCard>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { CircleCheck, CircleX, History, ListChecks, LoaderCircle } from 'lucide-vue-next'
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

const terminal = computed(() =>
  props.recentTasks.filter((task) => task.status === 'succeeded' || task.status === 'failed'),
)

// 进度模型只算一次，避免模板里重复构造 Date。
const activeRows = computed(() =>
  props.activeTasks.map((task) => ({ ...task, progress: taskProgress(task) })),
)
</script>
