<template>
  <section v-if="activeTasks.length || terminalTasks.length || error" class="border-y border-slate-200 bg-white px-4 py-3 sm:px-5">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h2 class="text-sm font-semibold text-slate-900">审核任务</h2>
        <p class="mt-1 text-xs text-slate-500">{{ activeTasks.length ? `${activeTasks.length} 个任务正在处理` : '最近任务' }}</p>
      </div>
      <button v-if="error" type="button" class="motion-control flex h-8 items-center gap-1.5 border border-slate-300 bg-white px-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50" @click="$emit('refresh')">
        <RefreshCw :size="14" />
        重试
      </button>
    </div>

    <p v-if="error" class="mt-3 text-sm text-red-700">{{ error }}</p>

    <div v-if="activeTasks.length" class="mt-3 grid gap-2 md:grid-cols-2 xl:grid-cols-3">
      <article v-for="task in activeTasks" :key="task.id" class="border border-slate-200 bg-slate-50 px-3 py-2.5">
        <div class="flex items-start justify-between gap-3">
          <div class="min-w-0">
            <p class="truncate text-sm font-semibold text-slate-800" :title="task.source_file_name">{{ task.source_file_name }}</p>
            <p class="mt-1 text-xs text-slate-500">{{ taskTypeText(task.task_type) }} · 任务 #{{ task.id }}</p>
          </div>
          <span :class="['status-pill shrink-0', task.status === 'running' ? 'bg-sky-50 text-sky-700' : 'bg-amber-50 text-amber-700']">
            <LoaderCircle v-if="task.status === 'running'" :size="13" class="mr-1 inline animate-spin" />
            <Clock3 v-else :size="13" class="mr-1 inline" />
            {{ task.status === 'running' ? '审核中' : '排队中' }}
          </span>
        </div>
      </article>
    </div>

    <details v-if="terminalTasks.length" class="mt-3">
      <summary class="cursor-pointer text-xs font-semibold text-slate-600">最近完成 {{ terminalTasks.length }} 条</summary>
      <div class="mt-2 max-h-[220px] divide-y divide-slate-100 overflow-y-auto border border-slate-200">
        <div v-for="task in terminalTasks" :key="task.id" class="flex flex-col gap-2 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between">
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <CircleCheck v-if="task.status === 'succeeded'" :size="15" class="text-emerald-600" />
              <CircleX v-else :size="15" class="text-red-600" />
              <p class="truncate text-sm font-medium text-slate-800" :title="task.source_file_name">{{ task.source_file_name }}</p>
              <span class="text-xs text-slate-400">#{{ task.id }}</span>
            </div>
            <p v-if="task.status === 'failed'" class="mt-1 break-words text-xs text-red-700">{{ task.error_message || '审核失败，请重新提交。' }}</p>
          </div>
          <div class="flex shrink-0 gap-2">
            <button v-if="task.status === 'succeeded' && task.review_run_id" type="button" class="motion-control h-8 bg-teal-600 px-3 text-xs font-semibold text-white hover:bg-teal-700" @click="$emit('view-report', task)">
              查看报告
            </button>
            <button v-else-if="task.status === 'failed'" type="button" class="motion-control h-8 border border-slate-300 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50" @click="$emit('resubmit', task)">
              重新提交
            </button>
          </div>
        </div>
      </div>
    </details>

    <p class="sr-only" aria-live="polite">{{ announcement }}</p>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { CircleCheck, CircleX, Clock3, LoaderCircle, RefreshCw } from 'lucide-vue-next'

const props = defineProps({
  activeTasks: { type: Array, default: () => [] },
  recentTasks: { type: Array, default: () => [] },
  error: { type: String, default: '' },
  announcement: { type: String, default: '' },
})

defineEmits(['view-report', 'resubmit', 'refresh'])

const terminalTasks = computed(() => props.recentTasks
  .filter((task) => task.status === 'succeeded' || task.status === 'failed')
  .slice(0, 20))

function taskTypeText(value) {
  if (value === 'new_full') return '新系统完整审核'
  if (value === 'existing_full') return '重新完整审核'
  return '复审未通过项'
}
</script>
