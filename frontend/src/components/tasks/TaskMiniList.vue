<template>
  <div>
    <p v-if="error" class="flex items-center justify-between gap-3 border-b border-[color:var(--color-hair)] bg-[color:var(--color-bad-soft)] px-5 py-2 text-sm text-[color:var(--color-bad)]">
      {{ error }}
      <button type="button" class="btn h-7 shrink-0 px-2 text-xs" @click="$emit('refresh')">重试</button>
    </p>

    <div v-if="activeTasks.length" class="divide-hair">
      <div v-for="task in activeTasks" :key="task.id" class="row">
        <LoaderCircle :size="16" class="shrink-0 text-[color:var(--color-primary)]" :class="task.status === 'running' && 'animate-spin'" />
        <div class="min-w-0 flex-1">
          <p class="truncate text-sm font-medium text-[color:var(--color-ink)]" :title="task.source_file_name">{{ task.source_file_name }}</p>
          <p class="text-xs text-[color:var(--color-muted)]">{{ taskTypeText(task.task_type) }} · #{{ task.id }}</p>
        </div>
        <StatusBadge :value="task.status === 'running' ? 'running' : 'queued'" />
      </div>
    </div>

    <div v-if="terminal.length" class="divide-hair" :class="activeTasks.length && 'border-t border-[color:var(--color-hair)]'">
      <div v-for="task in terminal" :key="task.id" class="row">
        <CircleCheck v-if="task.status === 'succeeded'" :size="16" class="shrink-0 text-[color:var(--color-ok)]" />
        <CircleX v-else :size="16" class="shrink-0 text-[color:var(--color-bad)]" />
        <div class="min-w-0 flex-1">
          <p class="truncate text-sm text-[color:var(--color-ink-soft)]" :title="task.source_file_name">
            {{ task.source_file_name }} <span class="text-[color:var(--color-faint)]">#{{ task.id }}</span>
          </p>
          <p v-if="task.status === 'failed'" class="break-words text-xs text-[color:var(--color-bad)]">{{ task.error_message || '审核失败。' }}</p>
        </div>
        <button v-if="task.status === 'succeeded' && task.review_run_id" type="button" class="btn h-7 shrink-0 px-2 text-xs" @click="$emit('view-report', task)">查看</button>
      </div>
    </div>

    <p v-if="!activeTasks.length && !terminal.length && !error" class="px-5 py-8 text-center text-sm text-[color:var(--color-muted)]">
      暂无审核任务。
    </p>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { CircleCheck, CircleX, LoaderCircle } from 'lucide-vue-next'
import StatusBadge from '../ui/StatusBadge.vue'
import { taskTypeText } from '../../lib/format'

const props = defineProps({
  activeTasks: { type: Array, default: () => [] },
  recentTasks: { type: Array, default: () => [] },
  error: { type: String, default: '' },
})

defineEmits(['view-report', 'refresh'])

const terminal = computed(() =>
  props.recentTasks.filter((task) => task.status === 'succeeded' || task.status === 'failed').slice(0, 6),
)
</script>