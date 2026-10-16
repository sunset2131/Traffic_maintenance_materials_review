import { computed, onBeforeUnmount, ref } from 'vue'
import {
  fetchReviewRun,
  fetchSystemContacts,
  fetchSystemRuns,
  fetchSystems,
  saveSystemAlias,
  saveSystemContacts,
} from '../api'
import { readError } from '../lib/format'

// 轮次条是历史导航，始终展示全系统所有域的历史（显式传 all，不走「全局最近单轮」的兼容分支）。
const RUNS_PARAMS = { review_domain: 'all' }

// 系统 / 轮次 / 报告 / 负责人 的唯一数据源。
export function useSystems() {
  const systems = ref([])
  const runs = ref([])
  const latestByDomain = ref({})
  const report = ref(null)
  const systemId = ref(null)
  const runId = ref(null)

  const systemsLoading = ref(false)
  const runsLoading = ref(false)
  const reportLoading = ref(false)

  const systemsError = ref('')
  const reportError = ref('')

  let reportRequest = 0
  let runsRequest = 0
  let systemsRequest = 0
  let systemsController = null
  let reportController = null
  let runsController = null

  const selectedSystem = computed(() => systems.value.find((item) => item.id === systemId.value) || null)
  const selectedRun = computed(() => runs.value.find((item) => item.id === runId.value) || null)

  async function loadSystems({ selectLatest = false } = {}) {
    const request = ++systemsRequest
    systemsController?.abort()
    const controller = new AbortController()
    systemsController = controller
    systemsLoading.value = true
    systemsError.value = ''
    try {
      const data = await fetchSystems(controller.signal)
      if (request !== systemsRequest || controller.signal.aborted) return
      systems.value = data.items || []
      const stillExists = systems.value.some((item) => item.id === systemId.value)
      if (selectLatest || !systemId.value || !stillExists) {
        clearSelection()
        systemId.value = systems.value[0]?.id || null
      }
      if (systemId.value) {
        await loadRuns(systemId.value)
      } else {
        clearSelection()
      }
    } catch (error) {
      if (request !== systemsRequest || controller.signal.aborted) return
      systemsError.value = readError(error, '系统列表加载失败。')
    } finally {
      if (request === systemsRequest) systemsLoading.value = false
    }
  }

  async function selectSystem(id) {
    if (systemId.value === id) return
    clearSelection()
    systemId.value = id
    await loadRuns(id)
  }

  async function loadRuns(id) {
    const request = ++runsRequest
    runsController?.abort()
    const controller = new AbortController()
    runsController = controller
    runsLoading.value = true
    systemsError.value = ''
    try {
      const data = await fetchSystemRuns(id, RUNS_PARAMS, controller.signal)
      if (request !== runsRequest || systemId.value !== id) return
      const index = systems.value.findIndex((item) => item.id === id)
      if (index >= 0 && data.system) systems.value[index] = { ...systems.value[index], ...data.system }
      runs.value = data.runs || []
      latestByDomain.value = data.latest_by_domain || {}
      if (!runs.value.some((run) => run.id === runId.value)) {
        runId.value = runs.value[0]?.id || null
      }
      if (runId.value) {
        await loadReport(runId.value)
      } else {
        report.value = null
      }
    } catch (error) {
      if (request !== runsRequest) return
      systemsError.value = readError(error, '审核历史加载失败。')
    } finally {
      if (request === runsRequest) runsLoading.value = false
    }
  }

  async function selectRun(id) {
    if (runId.value === id) return
    runId.value = id
    await loadReport(id)
  }

  // 同一系统内切换轮次：保留上一份报告直到新数据到达，避免闪成骨架屏。
  async function loadReport(id, { keepPrevious = false } = {}) {
    const request = ++reportRequest
    reportController?.abort()
    const controller = new AbortController()
    reportController = controller
    reportLoading.value = true
    reportError.value = ''
    if (!keepPrevious) report.value = null
    try {
      const data = await fetchReviewRun(id, controller.signal)
      if (request !== reportRequest || runId.value !== id) return null
      report.value = data.report || null
      return data
    } catch (error) {
      if (request !== reportRequest) return null
      report.value = null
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

  async function loadContacts(id, signal) {
    const data = await fetchSystemContacts(id, signal)
    return data.items || []
  }

  async function saveContacts(id, contacts) {
    const data = await saveSystemContacts(id, contacts)
    return data.items || []
  }

  // 审核任务完成后静默对齐系统列表与历史。
  async function applySystemsRefresh(affectedSystemId = null) {
    const request = ++systemsRequest
    systemsController?.abort()
    const controller = new AbortController()
    systemsController = controller
    let data
    try {
      data = await fetchSystems(controller.signal)
    } catch (error) {
      if (request !== systemsRequest || controller.signal.aborted) return
      throw error
    } finally {
      if (request === systemsRequest) systemsLoading.value = false
    }
    if (request !== systemsRequest || controller.signal.aborted) return
    systems.value = data.items || []
    const selectedId = systemId.value
    if (!selectedId || affectedSystemId !== selectedId) return
    const runsSequence = ++runsRequest
    runsController?.abort()
    const historyController = new AbortController()
    runsController = historyController
    runsLoading.value = true
    try {
      const history = await fetchSystemRuns(selectedId, RUNS_PARAMS, historyController.signal)
      if (runsSequence !== runsRequest || systemId.value !== selectedId) return
      const index = systems.value.findIndex((item) => item.id === selectedId)
      if (index >= 0 && history.system) systems.value[index] = { ...systems.value[index], ...history.system }
      runs.value = history.runs || []
      latestByDomain.value = history.latest_by_domain || {}
      if (!runId.value || !runs.value.some((run) => run.id === runId.value)) {
        runId.value = runs.value[0]?.id || null
        if (runId.value) await loadReport(runId.value)
        else report.value = null
      }
    } catch (error) {
      if (runsSequence === runsRequest && !historyController.signal.aborted) throw error
    } finally {
      if (runsSequence === runsRequest) runsLoading.value = false
    }
  }

  function clearSelection() {
    runsRequest += 1
    reportRequest += 1
    runsController?.abort()
    reportController?.abort()
    runsLoading.value = false
    reportLoading.value = false
    runs.value = []
    latestByDomain.value = {}
    runId.value = null
    report.value = null
  }

  onBeforeUnmount(() => {
    systemsRequest += 1
    systemsController?.abort()
    clearSelection()
  })

  return {
    systems, runs, latestByDomain, report, systemId, runId,
    systemsLoading, runsLoading, reportLoading,
    systemsError, reportError, selectedSystem, selectedRun,
    loadSystems, selectSystem, selectRun, loadRuns, loadReport,
    saveAlias, loadContacts, saveContacts, applySystemsRefresh, clearSelection,
  }
}
