import { computed, onBeforeUnmount, ref } from 'vue'
import { fetchSystemReviewItems, fetchSystemReviewSummary } from '../api'
import { readError, reviewDomainLabel } from '../lib/format'

// 项目里服务端分页统一用 100 条一页（与标准清单提取一致）；后端上限是 200。
export const REVIEW_ITEM_PAGE_SIZE = 100

// 详情页「各域最新轮次汇总」的数据源：查看范围（review_domain）+ 汇总 + 检查项分页。
// 历史单轮快照仍由 useSystems 负责（runs / report / runId），两者职责不重叠：
// 聚合视图看的是各域最新一轮，单轮快照看的是用户点中的那一轮。
export function useSystemReview() {
  const scope = ref('all')
  const summary = ref(null)
  const items = ref([])
  const itemsTotal = ref(0)
  const itemsOffset = ref(0)
  const itemsLimit = ref(REVIEW_ITEM_PAGE_SIZE)
  const itemsStatus = ref('')

  const summaryLoading = ref(false)
  const itemsLoading = ref(false)
  const summaryError = ref('')
  const itemsError = ref('')

  let summaryRequest = 0
  let itemsRequest = 0
  let summaryController = null
  let itemsController = null

  const scopeLabel = computed(() => reviewDomainLabel(scope.value))
  const domains = computed(() => summary.value?.domains || [])
  const pageIndex = computed(() => Math.floor(itemsOffset.value / itemsLimit.value) + 1)
  const pageCount = computed(() => Math.max(1, Math.ceil(itemsTotal.value / itemsLimit.value)))

  async function loadSummary(systemId) {
    if (!systemId) {
      summary.value = null
      return null
    }
    const request = ++summaryRequest
    summaryController?.abort()
    const controller = new AbortController()
    summaryController = controller
    summaryLoading.value = true
    summaryError.value = ''
    const requestedScope = scope.value
    try {
      const data = await fetchSystemReviewSummary(systemId, { review_domain: requestedScope }, controller.signal)
      if (request !== summaryRequest || scope.value !== requestedScope) return null
      summary.value = data
      return data
    } catch (error) {
      if (request !== summaryRequest || controller.signal.aborted) return null
      summaryError.value = readError(error, '整体汇总加载失败。')
      return null
    } finally {
      if (request === summaryRequest) summaryLoading.value = false
    }
  }

  // items 只包含各域最新轮次的检查项；total 是按状态过滤后的条数。
  async function loadItems(systemId) {
    if (!systemId) {
      items.value = []
      itemsTotal.value = 0
      return null
    }
    const request = ++itemsRequest
    itemsController?.abort()
    const controller = new AbortController()
    itemsController = controller
    itemsLoading.value = true
    itemsError.value = ''
    const requestedScope = scope.value
    const requestedStatus = itemsStatus.value
    const offset = itemsOffset.value
    const params = { review_domain: requestedScope, offset, limit: itemsLimit.value }
    if (requestedStatus) params.status = requestedStatus
    try {
      const data = await fetchSystemReviewItems(systemId, params, controller.signal)
      if (request !== itemsRequest || scope.value !== requestedScope || itemsStatus.value !== requestedStatus) return null
      items.value = data.items || []
      itemsTotal.value = Number(data.total || 0)
      itemsOffset.value = Number(data.offset ?? offset)
      itemsLimit.value = Number(data.limit || itemsLimit.value)
      return data
    } catch (error) {
      if (request !== itemsRequest || controller.signal.aborted) return null
      itemsError.value = readError(error, '检查项加载失败。')
      return null
    } finally {
      if (request === itemsRequest) itemsLoading.value = false
    }
  }

  // 换范围要同时刷新汇总与检查项，并且回到第一页。
  async function setScope(systemId, value) {
    if (scope.value === value) return
    scope.value = value
    itemsOffset.value = 0
    await Promise.all([loadSummary(systemId), loadItems(systemId)])
  }

  async function setItemStatus(systemId, value) {
    if (itemsStatus.value === value) return
    itemsStatus.value = value
    itemsOffset.value = 0
    await loadItems(systemId)
  }

  async function goToPage(systemId, index) {
    const target = Math.min(Math.max(index, 0), pageCount.value - 1)
    itemsOffset.value = target * itemsLimit.value
    await loadItems(systemId)
  }

  // 只对齐范围取值、不发请求：单域系统的范围是锁定的，但那个系统并没有汇总要拉。
  function syncScope(value) {
    if (value && scope.value !== value) scope.value = value
  }

  async function reload(systemId) {
    itemsOffset.value = 0
    await Promise.all([loadSummary(systemId), loadItems(systemId)])
  }

  function clear() {
    summaryRequest += 1
    itemsRequest += 1
    summaryController?.abort()
    itemsController?.abort()
    summaryLoading.value = false
    itemsLoading.value = false
    // 换系统时范围回到「全部域」：新系统未必有上一个系统选中的材料域。
    scope.value = 'all'
    summary.value = null
    items.value = []
    itemsTotal.value = 0
    itemsOffset.value = 0
    itemsStatus.value = ''
  }

  onBeforeUnmount(clear)

  return {
    scope, scopeLabel, summary, domains,
    items, itemsTotal, itemsOffset, itemsLimit, itemsStatus,
    itemsLoading, itemsError, summaryLoading, summaryError,
    pageIndex, pageCount,
    loadSummary, loadItems, setScope, syncScope, setItemStatus, goToPage, reload, clear,
  }
}
