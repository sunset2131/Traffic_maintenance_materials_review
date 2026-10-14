import { computed, ref } from 'vue'
import {
  fetchReviewRun,
  fetchSystemContacts,
  fetchSystemRuns,
  fetchSystems,
  saveSystemAlias,
  saveSystemContacts,
} from '../api'
import { readError } from '../lib/format'

// 系统 / 轮次 / 报告 / 负责人 的唯一数据源。
export function useSystems() {
  const systems = ref([])
  const runs = ref([])
  const report = ref(null)
  const systemId = ref(null)
  const runId = ref(null)

  const systemsLoading = ref(false)
  const runsLoading = ref(false)
  const reportLoading = ref(false)

  const systemsError = ref('')
  const reportError = ref('')

  let reportRequest = 0

  const selectedSystem = computed(() => systems.value.find((item) => item.id === systemId.value) || null)
  const selectedRun = computed(() => runs.value.find((item) => item.id === runId.value) || null)

  async function loadSystems({ selectLatest = false } = {}) {
    systemsLoading.value = true
    systemsError.value = ''
    try {
      const data = await fetchSystems()
      systems.value = data.items || []
      const stillExists = systems.value.some((item) => item.id === systemId.value)
      if (selectLatest || !systemId.value || !stillExists) {
        systemId.value = systems.value[0]?.id || null
      }
      if (systemId.value) {
        await loadRuns(systemId.value, true)
      } else {
        clearSelection()
      }
    } catch (error) {
      systemsError.value = readError(error, '系统列表加载失败。')
    } finally {
      systemsLoading.value = false
    }
  }

  async function selectSystem(id) {
    if (systemId.value === id) return
    systemId.value = id
    await loadRuns(id, true)
  }

  async function loadRuns(id, selectFirst = false) {
    runsLoading.value = true
    systemsError.value = ''
    try {
      const data = await fetchSystemRuns(id)
      runs.value = data.runs || []
      runId.value = selectFirst ? runs.value[0]?.id || null : runId.value
      if (runId.value) {
        await loadReport(runId.value)
      } else {
        report.value = null
      }
    } catch (error) {
      systemsError.value = readError(error, '审核历史加载失败。')
    } finally {
      runsLoading.value = false
    }
  }

  async function selectRun(id) {
    if (runId.value === id) return
    runId.value = id
    await loadReport(id, { keepPrevious: true })
  }

  // 同一系统内切换轮次：保留上一份报告直到新数据到达，避免闪成骨架屏。
  async function loadReport(id, { keepPrevious = false } = {}) {
    const request = ++reportRequest
    reportLoading.value = true
    reportError.value = ''
    if (!keepPrevious) report.value = null
    try {
      const data = await fetchReviewRun(id)
      if (request !== reportRequest || runId.value !== id) return null
      report.value = data.report || null
      return data
    } catch (error) {
      if (request !== reportRequest) return null
      reportError.value = readError(error, '报告详情加载失败。')
      return null
    } finally {
      if (request === reportRequest) reportLoading.value = false
    }
  }

  async function saveAlias(id, alias) {
    const updated = await saveSystemAlias(id, alias)
    const index = systems.value.findIndex((item) => item.id === updated.id)
    if (index >= 0) systems.value[index] = { ...systems.value[index], ...updated }
    return updated
  }

  async function loadContacts(id) {
    const data = await fetchSystemContacts(id)
    return data.items || []
  }

  async function saveContacts(id, contacts) {
    const data = await saveSystemContacts(id, contacts)
    return data.items || []
  }

  // 审核任务完成后静默对齐系统列表与历史。
  async function applySystemsRefresh(affectedSystemId = null) {
    const data = await fetchSystems()
    systems.value = data.items || []
    if (!systemId.value || affectedSystemId !== systemId.value) return
    const history = await fetchSystemRuns(systemId.value)
    runs.value = history.runs || []
    if (runId.value && !runs.value.some((run) => run.id === runId.value)) {
      runId.value = runs.value[0]?.id || null
      if (runId.value) await loadReport(runId.value)
    }
  }

  function clearSelection() {
    runs.value = []
    runId.value = null
    report.value = null
  }

  return {
    systems, runs, report, systemId, runId,
    systemsLoading, runsLoading, reportLoading,
    systemsError, reportError, selectedSystem, selectedRun,
    loadSystems, selectSystem, selectRun, loadRuns, loadReport,
    saveAlias, loadContacts, saveContacts, applySystemsRefresh, clearSelection,
  }
}