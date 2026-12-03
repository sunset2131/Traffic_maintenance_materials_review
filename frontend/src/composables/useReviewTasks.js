import { onUnmounted, ref } from 'vue'
import { fetchActiveReviewTasks, fetchRecentReviewTasks, fetchReviewTask } from '../api'
import { readError, readErrorInfo } from '../lib/format'

// 指南要求 2–5 秒轮询；后端 429 会带 Retry-After，届时按该值退避。
const POLL_INTERVAL_MS = 3000
const MAX_BACKOFF_MS = 60000

function backoffFrom(error) {
  const retryAfter = readErrorInfo(error).retryAfter
  return retryAfter ? Math.min(retryAfter * 1000, MAX_BACKOFF_MS) : POLL_INTERVAL_MS
}

export function useReviewTasks({ onTaskTerminal } = {}) {
  const activeTasks = ref([])
  const recentTasks = ref([])
  const tasksError = ref('')
  const tasksLoading = ref(false)
  const latestAnnouncement = ref('')

  let timerId = null
  let requestSequence = 0
  let activeRequest = null
  let started = false
  // 下一次轮询的延迟；默认按常规间隔，遇 429 时按 Retry-After 退避一次。
  let nextDelayMs = POLL_INTERVAL_MS

  async function start() {
    if (started) return
    started = true
    window.addEventListener('focus', handleFocus)
    // 首次进入站点时拉取任务列表，期间展示骨架屏而非“暂无任务”空态。
    tasksLoading.value = true
    try {
      await Promise.all([refreshRecent(), refreshActive(false)])
    } finally {
      tasksLoading.value = false
    }
  }

  function stop() {
    started = false
    requestSequence += 1
    clearTimer()
    window.removeEventListener('focus', handleFocus)
  }

  async function registerTask(task) {
    if (!task?.id) return
    requestSequence += 1
    activeTasks.value = upsertById(activeTasks.value, task)
    recentTasks.value = upsertById(recentTasks.value, task).slice(0, 20)
    schedulePoll()
  }

  async function refreshActive(detectTerminals = true) {
    if (activeRequest) return activeRequest
    const sequence = ++requestSequence
    const previousIds = new Set(activeTasks.value.map((task) => task.id))
    activeRequest = fetchActiveReviewTasks()
      .then(async (payload) => {
        if (sequence !== requestSequence) return
        const nextTasks = payload.items || []
        const nextIds = new Set(nextTasks.map((task) => task.id))
        activeTasks.value = nextTasks
        tasksError.value = ''
        nextDelayMs = POLL_INTERVAL_MS

        if (detectTerminals) {
          const completedIds = [...previousIds].filter((id) => !nextIds.has(id))
          for (const taskId of completedIds) {
            await resolveTerminalTask(taskId, sequence)
          }
        }
      })
      .catch((error) => {
        nextDelayMs = backoffFrom(error)
        if (sequence === requestSequence) {
          tasksError.value = readError(error, '审核任务状态刷新失败。')
        }
      })
      .finally(() => {
        activeRequest = null
        schedulePoll()
      })
    return activeRequest
  }

  async function refreshRecent() {
    try {
      const payload = await fetchRecentReviewTasks(20)
      recentTasks.value = payload.items || []
    } catch (error) {
      tasksError.value = readError(error, '最近审核任务加载失败。')
    }
  }

  async function resolveTerminalTask(taskId, sequence) {
    try {
      const payload = await fetchReviewTask(taskId)
      if (sequence !== requestSequence || !payload.task) return
      const task = payload.task
      recentTasks.value = upsertById(recentTasks.value, task).slice(0, 20)
      latestAnnouncement.value = task.status === 'succeeded'
        ? `${task.source_file_name} 审核已完成。`
        : `${task.source_file_name} 审核失败。`
      await onTaskTerminal?.(task)
    } catch (error) {
      tasksError.value = readError(error, '审核任务结果加载失败。')
    }
  }

  function schedulePoll() {
    clearTimer()
    if (!started || !activeTasks.value.length) return
    timerId = window.setTimeout(() => refreshActive(true), nextDelayMs)
  }

  function clearTimer() {
    if (timerId !== null) {
      window.clearTimeout(timerId)
      timerId = null
    }
  }

  function handleFocus() {
    refreshActive(true)
    refreshRecent()
  }

  onUnmounted(stop)

  return {
    activeTasks,
    recentTasks,
    tasksError,
    tasksLoading,
    latestAnnouncement,
    start,
    stop,
    registerTask,
    refreshActive,
    refreshRecent,
  }
}

function upsertById(items, task) {
  const next = items.filter((item) => item.id !== task.id)
  return [task, ...next]
}
