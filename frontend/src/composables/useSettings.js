import { computed, onScopeDispose, ref, watch } from 'vue'
import { fetchSettings, fetchSettingsHistory, reloadSettingsEnv, saveSettingsGroup, testSettingsGroup } from '../api/index.js'

export const SETTINGS_GROUPS = {
  review_ai: '审核 AI',
  asset_qa: '资产问答 AI',
  mail: '邮件通道',
  notifications: '通知策略',
  document_tools: '文档工具',
  review: '审核与任务',
  deployment: '部署参数',
}

const LIVE = 'live'
const FILE = 'file'
const STANDBY = 'standby'
export const SETTINGS_HISTORY_LIMIT = 20

const THINKING_TYPE_OPTIONS = [
  { value: 'enabled', label: '启用思考（enabled · 默认）' },
  { value: 'disabled', label: '关闭思考（disabled）' },
  { value: 'auto', label: '自动判断（auto）' },
]

const ASSET_QA_THINKING_TYPE_OPTIONS = [
  ...THINKING_TYPE_OPTIONS,
  { value: '', label: '留空（使用服务端默认）' },
]

const REASONING_EFFORT_OPTIONS = [
  { value: 'low', label: '低强度（low · 推荐/省时）' },
  { value: 'medium', label: '中强度（medium）' },
  { value: 'high', label: '高强度（high）' },
  { value: 'max', label: '最高强度（max）' },
]

const ASSET_QA_REASONING_EFFORT_OPTIONS = [
  ...REASONING_EFFORT_OPTIONS,
  { value: '', label: '留空（使用服务端默认）' },
]

export const SETTINGS_FIELD_SELECTS = {
  AI_THINKING_TYPE: {
    allowCustom: true,
    customPlaceholder: '输入自定义思考模式（如 enabled / disabled）',
    options: THINKING_TYPE_OPTIONS,
  },
  AI_REASONING_EFFORT: {
    allowCustom: true,
    customPlaceholder: '输入自定义推理强度（如 low / high / max）',
    options: REASONING_EFFORT_OPTIONS,
  },
  AI_MAX_RETRIES: {
    allowCustom: true,
    customPlaceholder: '输入正整数',
    options: [
      { value: '1', label: '1 次（不重试）' },
      { value: '2', label: '2 次' },
      { value: '3', label: '3 次（默认）' },
      { value: '4', label: '4 次' },
      { value: '5', label: '5 次' },
    ],
  },
  ASSET_QA_AI_THINKING_TYPE: {
    allowCustom: true,
    customPlaceholder: '输入自定义思考模式，留空则由服务端决定',
    options: ASSET_QA_THINKING_TYPE_OPTIONS,
  },
  ASSET_QA_AI_REASONING_EFFORT: {
    allowCustom: true,
    customPlaceholder: '输入自定义推理强度，留空则由服务端决定',
    options: ASSET_QA_REASONING_EFFORT_OPTIONS,
  },
  ASSET_QA_MAX_MODEL_CALLS: {
    allowCustom: false,
    options: [
      { value: '1', label: '1 次' },
      { value: '2', label: '2 次' },
      { value: '3', label: '3 次（默认）' },
      { value: '4', label: '4 次' },
      { value: '5', label: '5 次' },
      { value: '6', label: '6 次（上限）' },
    ],
  },
  SMTP_PORT: {
    allowCustom: true,
    customPlaceholder: '输入自定义端口（1 - 65535）',
    options: [
      { value: '465', label: '465（SMTPS / 隐式 SSL 推荐）' },
      { value: '587', label: '587（SMTP / STARTTLS）' },
      { value: '25', label: '25（标准 SMTP 端口）' },
    ],
  },
  ANTIWORD_MAP: {
    allowCustom: true,
    customPlaceholder: '输入 Antiword 映射文件名（如 UTF-8.txt）',
    options: [
      { value: 'UTF-8.txt', label: 'UTF-8.txt（默认）' },
      { value: '8859-1.txt', label: '8859-1.txt' },
      { value: '8859-2.txt', label: '8859-2.txt' },
      { value: 'cp1252.txt', label: 'cp1252.txt' },
    ],
  },
  ZIP_FILENAME_ENCODING: {
    allowCustom: true,
    customPlaceholder: '输入 Python 支持的编码名（如 gbk / utf-8）',
    options: [
      { value: 'gbk', label: 'gbk（Windows 中文默认）' },
      { value: 'gb18030', label: 'gb18030（中文扩展字符集）' },
      { value: 'utf-8', label: 'utf-8（跨平台标准编码）' },
      { value: 'cp437', label: 'cp437（传统英文 ZIP）' },
      { value: 'big5', label: 'big5（繁体中文）' },
    ],
  },
  REVIEW_ITEM_CONCURRENCY: {
    allowCustom: false,
    options: [
      { value: '1', label: '1（串行执行）' },
      { value: '2', label: '2 并发' },
      { value: '3', label: '3 并发（默认）' },
      { value: '4', label: '4 并发' },
      { value: '5', label: '5 并发' },
      { value: '6', label: '6 并发' },
      { value: '7', label: '7 并发' },
      { value: '8', label: '8 并发（上限）' },
    ],
  },
  MATERIAL_CLASSIFICATION_CONCURRENCY: {
    allowCustom: false,
    options: [
      { value: '1', label: '1（串行）' },
      { value: '2', label: '2 并发' },
      { value: '3', label: '3 并发' },
      { value: '4', label: '4 并发（默认）' },
      { value: '5', label: '5 并发' },
      { value: '6', label: '6 并发' },
      { value: '7', label: '7 并发' },
      { value: '8', label: '8 并发（上限）' },
    ],
  },
  BACKEND_HOST: {
    allowCustom: true,
    customPlaceholder: '输入自定义监听 IP 或主机名',
    options: [
      { value: '127.0.0.1', label: '127.0.0.1（仅本机访问 · 推荐）' },
      { value: '0.0.0.0', label: '0.0.0.0（监听全部网卡）' },
      { value: 'localhost', label: 'localhost（本机回环）' },
    ],
  },
  FRONTEND_HOST: {
    allowCustom: true,
    customPlaceholder: '输入自定义监听 IP 或主机名',
    options: [
      { value: '127.0.0.1', label: '127.0.0.1（仅本机访问）' },
      { value: '0.0.0.0', label: '0.0.0.0（监听全部网卡 · 局域网推荐）' },
      { value: 'localhost', label: 'localhost（本机回环）' },
    ],
  },
  HANDOVER_DEFAULT_TEMPLATE_VERSION: {
    allowCustom: true,
    customPlaceholder: '输入模板版本号（如 v1）',
    options: [
      { value: 'v1', label: 'v1（默认模板）' },
    ],
  },
}

export function settingsFieldSelectConfig(field) {
  if (!field) return null
  if (Array.isArray(field.options) && field.options.length) {
    return {
      allowCustom: Boolean(field.allow_custom),
      customPlaceholder: field.custom_placeholder || '',
      options: field.options.map((opt) => (
        typeof opt === 'object' && opt !== null
          ? { value: String(opt.value ?? ''), label: String(opt.label ?? opt.value ?? '') }
          : { value: String(opt), label: String(opt) }
      )),
    }
  }
  return Object.hasOwn(SETTINGS_FIELD_SELECTS, field.key) ? SETTINGS_FIELD_SELECTS[field.key] : null
}
const SOURCE_LABELS = {
  env: '文件配置',
  file: '文件配置',
  dotenv: '文件配置',
  env_file: '文件配置',
  default: '默认值',
  process: '部署环境',
  process_env: '部署环境',
  deployment_env: '部署环境',
  override: '页面设置',
  db_override: '页面设置',
  database: '页面设置',
  runtime_override: '页面设置',
  db: '页面设置',
  page: '页面设置',
  runtime: '页面设置',
  ui: '页面设置',
  web: '页面设置',
}

export function settingsSourceLabel(source) {
  return Object.hasOwn(SOURCE_LABELS, source) ? SOURCE_LABELS[source] : source || '—'
}

export function settingsGroupKey(key) {
  return Object.hasOwn(SETTINGS_GROUPS, key) ? key : 'review_ai'
}

export function settingsSection(field) {
  if (field.apply_action !== LIVE) return FILE
  return settingsSourceLabel(field.source) === '部署环境' ? STANDBY : LIVE
}

export function settingsFieldType(field) {
  if (field.secret) return 'secret'
  if (['boolean', 'bool'].includes(field.type)) return 'checkbox'
  if (['integer', 'int', 'float', 'number'].includes(field.type)) return 'number'
  if (['array', 'list', 'string_list'].includes(field.type) || Array.isArray(field.next_value ?? field.value)) return 'list'
  return 'text'
}

export function settingsPending(field) {
  return settingsSection(field) === FILE && (field.pending === true || field.next_secret_configured != null || field.next_value != null
    || ['pending', 'pending_restart', 'pending_rebuild', 'pending_restart_and_rebuild', 'restart_required', 'rebuild_required'].includes(field.status))
}

export function settingsFieldValue(field) {
  if (field.secret) return ''
  const section = settingsSection(field)
  const value = (section === STANDBY ? field.file_value : section === FILE ? field.next_value : null) ?? field.value
  const type = settingsFieldType(field)
  if (type === 'checkbox') return value === true || value === 'true' || value === 1
  if (type === 'list' && Array.isArray(value)) return value.join('\n')
  return value == null ? '' : String(value)
}

function fieldChange(field, draft) {
  if (!draft) return null
  if (draft.action === 'restore_file') return draft

  const { value } = draft
  const current = settingsFieldValue(field)
  if (field.secret && !value.trim()) return null
  if (value === current) return null

  const type = settingsFieldType(field)
  if (type === 'number') {
    const number = Number(value)
    const integer = ['integer', 'int'].includes(field.type)
    if (!value.trim() || !Number.isFinite(number) || (integer && !Number.isSafeInteger(number))) {
      return { error: integer ? '请输入有效的整数。' : '请输入有效的数字。' }
    }
    if (typeof field.minimum === 'number' && number < field.minimum) return { error: `最小值为 ${field.minimum}。` }
    if (typeof field.maximum === 'number' && number > field.maximum) return { error: `最大值为 ${field.maximum}。` }
    if (current !== '' && Number(current) === number) return null
    return { action: 'set', value: number }
  }
  if (type === 'list') {
    const items = value.split(/\r?\n/).map((item) => item.trim()).filter(Boolean)
    if (items.join('\n') === current) return null
    return { action: 'set', value: items }
  }
  if (type === 'text' && /[\r\n\0]/.test(value)) return { error: '请输入有效的单行文本。' }
  return draft
}

function settingsError(error, fallback) {
  const detail = error.response?.data?.detail
  const message = typeof detail === 'string' ? detail : detail?.message
  const fields = Object.create(null)
  if (Array.isArray(detail?.fields)) {
    for (const field of detail.fields) {
      const key = typeof field === 'string' ? field : field?.key ?? field?.field
      if (key) fields[key] = field?.message || field?.msg || message || fallback
    }
  } else if (detail?.fields && typeof detail.fields === 'object') {
    for (const [key, field] of Object.entries(detail.fields)) {
      fields[key] = typeof field === 'string' ? field : field?.message || field?.msg || message || fallback
    }
  }
  return { message: message || fallback, fields, code: detail?.code, conflict: error.response?.status === 409 }
}

export function useSettings(groupKey) {
  const settings = ref(null)
  const group = computed(() => settings.value?.groups.find((item) => item.key === groupKey.value))
  const drafts = ref({})
  const edits = computed(() => (group.value?.fields ?? []).flatMap((field) => {
    const change = fieldChange(field, drafts.value[field.key])
    return change ? [{ field, change }] : []
  }))
  const dirty = computed(() => edits.value.length > 0)
  const testableDirty = computed(() => edits.value.some(({ field }) => settingsSection(field) === LIVE))
  const busy = ref('')
  const loadError = ref('')
  const saveError = ref(null)
  const saveNotice = ref(null)
  const reloadError = ref(null)
  const reloadStatus = computed(() => settings.value?.reload)
  const testOutcome = ref(null)
  const testError = ref(null)
  const history = ref(null)
  const historyLoading = ref(false)
  const historyError = ref('')
  let request
  let historyRequest

  function setDraft(key, change) {
    if (change === undefined) delete drafts.value[key]
    else drafts.value[key] = change
    if (saveError.value?.fields) delete saveError.value.fields[key]
    if (testError.value?.fields) delete testError.value.fields[key]
    saveNotice.value = null
    if (testOutcome.value?.mode === 'draft') testOutcome.value = null
  }

  function discard() {
    drafts.value = {}
    saveError.value = null
    saveNotice.value = null
    testError.value = null
    if (testOutcome.value?.mode === 'draft') testOutcome.value = null
  }

  watch(groupKey, () => {
    discard()
    testOutcome.value = null
  }, { flush: 'sync' })

  async function perform(action, run, onError) {
    if (busy.value) return
    const controller = new AbortController()
    request = controller
    busy.value = action
    try {
      return await run(controller.signal)
    } catch (error) {
      if (!controller.signal.aborted) onError(error)
    } finally {
      if (request === controller) {
        request = undefined
        busy.value = ''
      }
    }
  }

  async function load() {
    return perform('load', async (signal) => {
      loadError.value = ''
      const replacingConflict = saveError.value?.conflict
      const data = await fetchSettings(signal)
      if (signal.aborted) return
      settings.value = data
      reloadError.value = null
      saveError.value = null
      testError.value = null
      testOutcome.value = null
      if (replacingConflict) saveNotice.value = { message: '已载入最新设置。请核对保留的草稿后再保存。' }
    }, (error) => { loadError.value = settingsError(error, '无法读取设置，请重试。').message })
  }

  function changesFor(section) {
    const selected = edits.value.filter(({ field }) => !section || settingsSection(field) === section)
    const fields = Object.fromEntries(selected.filter(({ change }) => change.error).map(({ field, change }) => [field.key, change.error]))
    if (Object.keys(fields).length) return { error: { message: '请修正标记的设置项。', fields } }
    return { changes: Object.fromEntries(selected.map(({ field, change }) => [field.key, change])) }
  }

  async function save(section) {
    if (![LIVE, FILE, STANDBY].includes(section) || busy.value || !group.value || saveError.value?.conflict) return
    const { changes, error } = changesFor(section)
    if (error) {
      saveError.value = error
      return
    }
    if (!Object.keys(changes).length) return

    const { key, version, effective_version, file_version } = group.value
    return perform('save', async (signal) => {
      saveError.value = null
      saveNotice.value = null
      const data = await saveSettingsGroup(key, { group_version: version, effective_version, file_version, changes }, signal)
      if (signal.aborted) return
      for (const field of group.value.fields) {
        if (settingsSection(field) === section) delete drafts.value[field.key]
      }
      settings.value = data
      testOutcome.value = null
      testError.value = null
      saveNotice.value = { section }
    }, (error) => { saveError.value = settingsError(error, '保存失败，草稿已保留。') })
  }

  async function reload() {
    if (dirty.value) return
    return perform('reload', async (signal) => {
      reloadError.value = null
      const data = await reloadSettingsEnv(signal)
      if (signal.aborted) return
      settings.value = data
      saveError.value = null
      saveNotice.value = null
      testOutcome.value = null
      testError.value = null
    }, (error) => { reloadError.value = settingsError(error, '重载失败，请检查 .env 后重试。') })
  }

  async function test(mode, recipient) {
    if (busy.value || !group.value) return
    testOutcome.value = null
    testError.value = null
    const { changes, error } = mode === 'draft' ? changesFor(LIVE) : { changes: {} }
    if (error) {
      testError.value = error
      return
    }
    if (mode === 'draft' && !Object.keys(changes).length) return

    const payload = { mode, changes }
    if (recipient) payload.recipient = recipient
    const key = group.value.key
    return perform('test', async (signal) => {
      const data = await testSettingsGroup(key, payload, signal)
      if (!signal.aborted) testOutcome.value = { ...data, mode, sentMail: Boolean(recipient) }
    }, (error) => { testError.value = settingsError(error, '测试请求失败，请检查服务状态后重试。') })
  }

  async function loadHistory({ group: filter, offset = 0 } = {}) {
    historyRequest?.abort()
    const controller = new AbortController()
    historyRequest = controller
    historyLoading.value = true
    historyError.value = ''
    history.value = null
    try {
      const data = await fetchSettingsHistory({ group: filter || undefined, offset, limit: SETTINGS_HISTORY_LIMIT }, controller.signal)
      if (!controller.signal.aborted) history.value = data
    } catch (error) {
      if (!controller.signal.aborted) historyError.value = settingsError(error, '无法读取修改历史，请重试。').message
    } finally {
      if (historyRequest === controller) {
        historyRequest = undefined
        historyLoading.value = false
      }
    }
  }

  onScopeDispose(() => {
    request?.abort()
    historyRequest?.abort()
  })

  return {
    settings, group, drafts, edits, dirty, testableDirty, busy, loadError, saveError, saveNotice,
    reloadError, reloadStatus, testOutcome, testError, history, historyLoading, historyError,
    setDraft, discard, load, save, reload, test, loadHistory,
  }
}
