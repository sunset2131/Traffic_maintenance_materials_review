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
// 单轮报告只要渲染所需的 run + report；默认响应里的 items 明细留给需要的地方。
// 报告体积约占首屏大头，聚合视图不再顺手预取它。
const REPORT_PARAMS = { view: 'compact' }

// 系统 / 轮次 / 报告 / 负责人 的唯一数据源。
//
// 列表和详情分开取：GET /systems 已经带 review_domains、latest_runs_by_domain 等字段，
// 概览、设置、登记簿只需要列表。只有真正进入系统详情（或从时间线/任务打开指定轮次）时
// 才拉历史与报告，避免默认系统在全局页面被预取。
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

  // 已经取到历史/报告的系统与轮次：重复进入同一详情不重发请求，未进入详情也不预取。
  const detailSystemId = ref(null)
  const reportRunId = ref(null)

  let reportRequest = 0
  let runsRequest = 0
  let systemsRequest = 0
  let systemsController = null
  let reportController = null
  let runsController = null

  const selectedSystem = computed(() => systems.value.find((item) => item.id === systemId.value) || null)
  const selectedRun = computed(() => runs.value.find((item) => item.id === runId.value) || null)

  // 只刷新登记簿列表；不自动选中默认系统，也不碰历史、报告。
  // withDetail=true 用于详情页的手动刷新：保留当前系统，只补一次历史。
  async function loadSystems({ withDetail = false } = {}) {
    const request = ++systemsRequest
    systemsController?.abort()
    const controller = new AbortController()
    systemsController = controller
    systemsLoading.value = true
    systemsError.value = ''
    try {
      const data = await fetchSystems(controller.signal)
      if (request !== systemsRequest || controller.signal.aborted) return
      replaceSystems(data.items || [])
      if (withDetail && systemId.value) {
        await loadRuns(systemId.value)
      } else if (!systemId.value) {
        clearSelection()
      }
    } catch (error) {
      if (request !== systemsRequest || controller.signal.aborted) return
      systemsError.value = readError(error, '系统列表加载失败。')
    } finally {
      if (request === systemsRequest) systemsLoading.value = false
    }
  }

  // 仅切换当前系统（上传基准、恢复上传等只需要列表里的系统对象），不拉历史/报告。
  function selectSystemOnly(id) {
    if (systemId.value === id) return
    clearSelection()
    systemId.value = id
  }

  // 进入某个系统的详情：取历史；报告由页面按需（单轮视图）再取。
  async function selectSystem(id) {
    if (systemId.value === id && detailSystemId.value === id) return
    if (systemId.value !== id) {
      clearSelection()
      systemId.value = id
    }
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
      detailSystemId.value = id
      const index = systems.value.findIndex((item) => item.id === id)
      if (index >= 0 && data.system) systems.value[index] = { ...systems.value[index], ...data.system }
      runs.value = data.runs || []
      latestByDomain.value = data.latest_by_domain || {}
      if (!runs.value.some((run) => run.id === runId.value)) {
        runId.value = runs.value[0]?.id || null
      }
      if (!runId.value || reportRunId.value !== runId.value) {
        report.value = null
        reportRunId.value = null
      }
    } catch (error) {
      if (request !== runsRequest) return
      systemsError.value = readError(error, '审核历史加载失败。')
    } finally {
      if (request === runsRequest) runsLoading.value = false
    }
  }

  async function selectRun(id) {
    if (runId.value === id && reportRunId.value === id) return
    runId.value = id
    await loadReport(id)
  }

  // 同一系统内切换轮次：保留上一份报告直到新数据到达，避免闪成骨架屏。
  async function loadReport(id, { keepPrevious = false } = {}) {
    if (!id) return null
    const request = ++reportRequest
    reportController?.abort()
    const controller = new AbortController()
    reportController = controller
    reportLoading.value = true
    reportError.value = ''
    if (!keepPrevious) report.value = null
    try {
      const data = await fetchReviewRun(id, REPORT_PARAMS, controller.signal)
      if (request !== reportRequest || runId.value !== id) return null
      report.value = data.report || null
      reportRunId.value = id
      // 精简响应同时带回该轮信息：轮次条里缺的字段（previous_domain 等）用它补齐。
      if (data.run?.id) {
        const index = runs.value.findIndex((run) => run.id === data.run.id)
        if (index >= 0) runs.value[index] = { ...runs.value[index], ...data.run }
      }
      return data
    } catch (error) {
      if (request !== reportRequest) return null
      report.value = null
      reportRunId.value = null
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

  // 审核任务完成后静默对齐系统列表；只有正在看详情（历史已取过且仍在详情页）的系统才顺带刷新历史。
  async function applySystemsRefresh(affectedSystemId = null, { withDetail = false } = {}) {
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
    replaceSystems(data.items || [])
    const selectedId = systemId.value
    if (!selectedId) return
    if (affectedSystemId && affectedSystemId !== selectedId) return
    if (withDetail) await loadRuns(selectedId)
    else if (affectedSystemId) detailSystemId.value = null
  }

  function replaceSystems(items) {
    const previous = selectedSystem.value
    systems.value = items
    const current = selectedSystem.value
    if (!current && systemId.value) {
      clearSelection()
      systemId.value = null
    } else if (previous && current && (current.latest_run_id !== previous.latest_run_id
      || JSON.stringify(current.latest_runs_by_domain) !== JSON.stringify(previous.latest_runs_by_domain))) {
      detailSystemId.value = null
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
    reportRunId.value = null
    detailSystemId.value = null
    reportError.value = ''
  }

  onBeforeUnmount(() => {
    systemsRequest += 1
    systemsController?.abort()
    clearSelection()
  })

  return {
    systems, runs, latestByDomain, report, systemId, runId,
    detailSystemId, reportRunId,
    systemsLoading, runsLoading, reportLoading,
    systemsError, reportError, selectedSystem, selectedRun,
    loadSystems, selectSystem, selectSystemOnly, selectRun, loadRuns, loadReport,
    saveAlias, loadContacts, saveContacts, applySystemsRefresh, clearSelection,
  }
}
