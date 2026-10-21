import { computed, onBeforeUnmount, ref } from 'vue'
import { cancelAssetQuestion, createAssetConversation, deleteAssetConversation, fetchAssetConversation, fetchAssetConversations, fetchAssetQuestion, submitAssetQuestion } from '../api'
import { readErrorInfo } from '../lib/format'

const STORAGE_KEY = 'asset-qa-session'
const ACTIVE = new Set(['queued', 'retrieving', 'generating'])

export function useAssetQa() {
  const conversations = ref([])
  const conversationTotal = ref(0)
  const listLoading = ref(false)
  const listError = ref('')
  const deleting = ref(false)
  const session = ref(null)
  const messages = ref([])
  const submitting = ref(false)
  const historyLoading = ref(false)
  const formError = ref('')
  const disabledCode = ref('')
  const historyTotal = ref(0)
  const canReadHistory = ref(true)
  const activeMessage = computed(() => messages.value.find((message) => ACTIVE.has(message.status)))
  const busy = computed(() => Boolean(activeMessage.value))
  let epoch = 0
  let timer = null
  let pollVersion = 0
  let backgroundTimer = null
  let lastListRefresh = 0
  let disposed = false
  let pendingSubmission = null
  let listVersion = 0
  let historyRequest = null

  function persist() {
    try { sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ selected: session.value?.conversation_id || null })) } catch {}
  }

  function stopPolling() { clearTimeout(timer); timer = null; pollVersion += 1 }
  function resource(data) { return { ...data, key: data.question_id, active: ACTIVE.has(data.status), errorText: '' } }
  function report(error) {
    const info = readErrorInfo(error, '请求失败，请稍后重试。')
    if (['ASSET_QA_DISABLED', 'ASSET_QA_POSTGRESQL_REQUIRED', 'ASSET_QA_NOT_READY'].includes(info.code)) disabledCode.value = info.code
    return info.retryAfter ? `${info.message}（请等待 ${info.retryAfter} 秒）` : info.message
  }

  function clearCurrent() {
    epoch += 1
    stopPolling()
    session.value = null
    messages.value = []
    historyTotal.value = 0
    historyLoading.value = false
    historyRequest = null
    formError.value = ''
    pendingSubmission = null
    canReadHistory.value = true
    persist()
  }

  async function refreshConversations(older = false) {
    if (listLoading.value || disposed) return
    const generation = listVersion
    listLoading.value = true
    try {
      const target = Math.max(20, conversations.value.length + (older ? 20 : 0))
      const entries = []
      let total = 0
      do {
        const data = await fetchAssetConversations({ offset: entries.length, limit: Math.min(100, target - entries.length) })
        if (disposed || generation !== listVersion) return
        entries.push(...data.items)
        total = data.total
        if (!data.items.length) break
      } while (entries.length < target && entries.length < total)
      conversations.value = [...new Map(entries.map((entry) => [entry.conversation_id, entry])).values()]
      conversationTotal.value = total
      listError.value = ''
      lastListRefresh = Date.now()
      const current = entries.find((entry) => entry.conversation_id === session.value?.conversation_id)
      if (current) Object.assign(session.value, current)
    } catch (error) { if (!disposed) listError.value = report(error) }
    finally { listLoading.value = false }
  }

  async function removedByOthers() {
    clearCurrent()
    formError.value = '该共享对话已被删除，请选择其他对话或新建对话。'
    conversations.value = []
    await refreshConversations()
  }

  function schedule(message, delay = 1000) {
    stopPolling()
    if (disposed || !message || !ACTIVE.has(message.status)) return
    const generation = epoch
    const version = pollVersion
    timer = setTimeout(async () => {
      try {
        const data = await fetchAssetQuestion(message.question_id, '')
        if (generation !== epoch || version !== pollVersion || disposed) return
        const current = messages.value.find((entry) => entry.question_id === message.question_id)
        if (!current) return
        Object.assign(current, resource(data))
        if (current.active) schedule(current, data.poll_after_ms)
        else { await refreshConversations(); await syncCurrent() }
      } catch (error) {
        if (generation !== epoch || version !== pollVersion || disposed) return
        const info = readErrorInfo(error, '')
        if (info.status === 404) { await removedByOthers(); return }
        const current = messages.value.find((entry) => entry.question_id === message.question_id)
        if (!current) return
        current.errorText = report(error)
        schedule(current, Math.max(3000, (info.retryAfter || 0) * 1000))
      }
    }, Math.max(800, Number(delay) || 1000))
  }

  async function mergeQuestions(data, generation) {
    const entries = []
    for (let offset = 0; offset < data.questions.length; offset += 2) {
      if (generation !== epoch || disposed) return
      const batch = await Promise.all(data.questions.slice(offset, offset + 2).map(async (meta) => {
        const existing = messages.value.find((message) => message.question_id === meta.question_id)
        if (existing && !existing.historyRetry && existing.status === meta.status && existing.finished_at === meta.finished_at && !ACTIVE.has(meta.status)) return existing
        try { return resource(await fetchAssetQuestion(meta.question_id, '')) }
        catch (error) {
          if (readErrorInfo(error, '').status === 404) throw error
          return { ...resource(meta), active: ACTIVE.has(meta.status), errorText: report(error), historyRetry: true }
        }
      }))
      entries.push(...batch)
    }
    if (generation !== epoch || disposed) return
    const byId = new Map(messages.value.map((message) => [message.question_id, message]))
    for (const entry of entries) {
      const existing = byId.get(entry.question_id)
      if (existing && !ACTIVE.has(existing.status) && ACTIVE.has(entry.status)) continue
      byId.set(entry.question_id, entry)
    }
    messages.value = [...byId.values()].sort((first, second) => first.created_at.localeCompare(second.created_at) || first.question_id.localeCompare(second.question_id))
    historyTotal.value = data.total
    Object.assign(session.value, { title: data.title, updated_at: data.updated_at })
    canReadHistory.value = true
    schedule(activeMessage.value)
  }

  async function loadHistory(older = false, quiet = false) {
    if (!session.value || historyRequest) return
    const generation = epoch
    const current = session.value
    const request = {}
    historyRequest = request
    if (!quiet) historyLoading.value = true
    try {
      const target = older ? messages.value.length + 20 : 20
      let offset = 0
      do {
        const data = await fetchAssetConversation(current.conversation_id, '', { offset, limit: Math.min(100, target - offset), metadata_only: true })
        if (generation !== epoch || disposed) return
        await mergeQuestions(data, generation)
        offset += data.questions.length
        if (!older || !data.questions.length || offset >= data.total) break
      } while (offset < target)
    } catch (error) {
      if (generation === epoch && !disposed) {
        if (readErrorInfo(error, '').status === 404) { await removedByOthers(); return }
        canReadHistory.value = false
        formError.value = report(error)
      }
    } finally {
      if (historyRequest === request) historyRequest = null
      if (generation === epoch) historyLoading.value = false
    }
  }

  async function syncCurrent() {
    if (!session.value || historyRequest || submitting.value || disposed) return
    await loadHistory(false, true)
  }

  async function selectConversation(entry) {
    if (submitting.value || deleting.value) return
    clearCurrent()
    session.value = { ...entry }
    canReadHistory.value = false
    persist()
    await loadHistory()
  }

  function resetConversation() {
    if (submitting.value || deleting.value) return
    clearCurrent()
  }

  async function removeConversation(entry) {
    if (deleting.value || submitting.value) return false
    deleting.value = true
    formError.value = ''
    try {
      await deleteAssetConversation(entry.conversation_id)
      listVersion += 1
      conversations.value = conversations.value.filter((item) => item.conversation_id !== entry.conversation_id)
      conversationTotal.value = Math.max(0, conversationTotal.value - 1)
      if (session.value?.conversation_id === entry.conversation_id) clearCurrent()
      return true
    } catch (error) {
      formError.value = report(error)
      if (session.value?.conversation_id === entry.conversation_id) await syncCurrent()
      return false
    } finally { deleting.value = false }
  }

  async function sendPayload(payload, label) {
    if (busy.value || submitting.value || deleting.value || historyLoading.value || !canReadHistory.value) return null
    const generation = epoch
    submitting.value = true
    formError.value = ''
    try {
      if (!session.value) {
        const data = await createAssetConversation({})
        if (generation !== epoch || disposed) return null
        session.value = data
        persist()
      }
      const current = session.value
      const content = JSON.stringify({ ...payload, client_request_id: undefined })
      if (pendingSubmission && pendingSubmission.content !== content) {
        formError.value = '上一次提交的状态尚未确认，请先原样重试，或新建对话。'
        return null
      }
      if (!pendingSubmission) pendingSubmission = { payload, content }
      const data = await submitAssetQuestion(current.conversation_id, '', pendingSubmission.payload)
      if (generation !== epoch || disposed) return null
      pendingSubmission = null
      const existing = messages.value.find((message) => message.question_id === data.question_id)
      if (existing) Object.assign(existing, resource(data))
      else { messages.value.push(resource({ ...data, question: label })); historyTotal.value += 1 }
      const message = messages.value.find((item) => item.question_id === data.question_id)
      schedule(message, data.poll_after_ms)
      await loadHistory()
      await refreshConversations()
      return message
    } catch (error) {
      if (generation !== epoch || disposed) return null
      formError.value = report(error)
      const status = error?.response?.status
      if (status >= 400 && status < 500) pendingSubmission = null
      if (status === 404) { await removedByOthers(); return null }
      if (error?.response?.data?.detail?.question_id) await loadHistory()
      return null
    } finally { submitting.value = false }
  }

  function requestId() { return globalThis.crypto?.randomUUID?.() || `request-${Date.now()}-${Math.random().toString(16).slice(2)}` }
  function ask(text) {
    if (!text.trim()) return Promise.resolve(null)
    return sendPayload({ client_request_id: requestId(), question: text.trim() }, text.trim())
  }
  function confirmCandidate(message, candidate) {
    return sendPayload({ client_request_id: requestId(), reply_to_question_id: message.question_id, candidate_id: candidate.id }, `确认对象：${candidate.name || candidate.system_name}`)
  }

  async function cancel(message) {
    const generation = epoch
    try {
      const data = await cancelAssetQuestion(message.question_id, '')
      if (generation !== epoch || disposed) return
      const current = messages.value.find((entry) => entry.question_id === message.question_id)
      if (current) Object.assign(current, resource({ ...data, question: current.question, result: current.result }))
      stopPolling()
      await refreshConversations()
    } catch (error) { if (generation === epoch) formError.value = report(error) }
  }

  async function refreshVisible() {
    if (disposed || globalThis.document?.hidden) return
    if (Date.now() - lastListRefresh >= 15000) await refreshConversations()
    if (!busy.value) await syncCurrent()
  }
  function onFocus() { lastListRefresh = 0; refreshVisible() }

  async function restore() {
    const generation = epoch
    let selected
    try {
      const stored = JSON.parse(sessionStorage.getItem(STORAGE_KEY) || 'null')
      selected = stored?.selected || stored?.session?.conversation_id
    } catch {}
    await refreshConversations()
    if (!disposed && generation === epoch) {
      if (selected) await selectConversation(conversations.value.find((entry) => entry.conversation_id === selected) || { conversation_id: selected })
      else if (conversations.value.length && !session.value) await selectConversation(conversations.value[0])
    }
    if (!disposed && !backgroundTimer) {
      backgroundTimer = setInterval(refreshVisible, 5000)
      globalThis.window?.addEventListener('focus', onFocus)
      globalThis.document?.addEventListener('visibilitychange', onFocus)
    }
  }

  onBeforeUnmount(() => {
    disposed = true
    epoch += 1
    stopPolling()
    clearInterval(backgroundTimer)
    globalThis.window?.removeEventListener('focus', onFocus)
    globalThis.document?.removeEventListener('visibilitychange', onFocus)
  })
  return { conversations, conversationTotal, listLoading, listError, deleting, refreshConversations, removeConversation, session, messages, submitting, historyLoading, historyTotal, canReadHistory, activeMessage, busy, formError, disabledCode, ask, cancel, confirmCandidate, resetConversation, selectConversation, loadHistory, restore }
}
