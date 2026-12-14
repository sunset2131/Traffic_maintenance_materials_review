import { computed, onScopeDispose, ref, watch } from 'vue'
import { fetchSettings, fetchSettingsHistory, reloadSettingsEnv, saveSettingsGroup, testSettingsGroup } from '../api/index.js'

export const SETTINGS_GROUPS = {
  review_ai: 'AIOS',
  mail: '邮件通道',
  notifications: '通知策略',
  document_tools: '通用文档解析服务',
  review: '审核与任务',
  deployment: '部署参数',
}

// 通用文档解析服务的地址与凭证必须成对校验；探针只接受这两个字段的草稿。
export const DOCUMENT_SERVICE_PROBE = 'document_service'
export const DOCUMENT_SERVICE_FIELDS = Object.freeze(['DOCUMENT_SERVICE_URL', 'DOCUMENT_SERVICE_TOKEN'])
const DOCUMENT_SERVICE_FIELD_SET = new Set(DOCUMENT_SERVICE_FIELDS)
const LOCKED_STATUSES = new Set(['locked', 'process_override'])
const PROCESS_SOURCES = new Set(['process', 'process_env', 'deployment_env'])

export function isDocumentServiceField(field) {
  return DOCUMENT_SERVICE_FIELD_SET.has(typeof field === 'string' ? field : field?.key)
}

// 部署环境提供的地址或 Token 由部署维护，不能从页面改写。
// 兼容后端后续显式给出的 locked 标志和既有的 process 来源。
export function documentServiceFieldLocked(field) {
  if (!isDocumentServiceField(field)) return false
  if (field.locked === true) return true
  if (field.locked === false) return false
  return LOCKED_STATUSES.has(field.status) || PROCESS_SOURCES.has(field.source)
}

// 已保存的网页 Token 可沿用到同一目标的协议切换：已配置、来源为页面设置且未被部署锁定。
export function documentServiceTokenReusable(field) {
  return Boolean(
    isDocumentServiceField(field)
    && field.key === 'DOCUMENT_SERVICE_TOKEN'
    && field.secret_configured === true
    && settingsSourceLabel(field.source) === '页面设置'
    && !documentServiceFieldLocked(field)
  )
}

// 地址按后端的规范化口径比较：协议、主机（小写、去末尾点）、实际端口、去掉一个末尾斜杠的路径。
// 含凭证、查询、片段、空白或反斜杠的地址不做等价判断，避免把不同目标当成同一服务。
function documentServiceUrlParts(raw) {
  const text = String(raw ?? '').trim()
  if (!text || /[\s\\?#@%]/.test(text)) return null
  let url
  try {
    url = new URL(text)
  } catch {
    return null
  }
  const scheme = url.protocol === 'https:' ? 'https' : url.protocol === 'http:' ? 'http' : ''
  if (!scheme || url.username || url.password || url.search || url.hash) return null
  const host = url.hostname.toLowerCase().replace(/\.$/, '')
  if (!host) return null
  return {
    scheme,
    host,
    port: url.port || (scheme === 'https' ? '443' : '80'),
    path: url.pathname.replace(/\/$/, ''),
  }
}

// 'same'：规范化后本就是同一地址；'scheme'：仅 HTTP↔HTTPS 切换且主机、实际端口、路径不变；
// 'other'：主机、实际端口或路径确实变化（或地址无法比较）。
export function documentServiceAddressChange(currentUrl, nextUrl) {
  const current = documentServiceUrlParts(currentUrl)
  const next = documentServiceUrlParts(nextUrl)
  if (!current || !next) return 'other'
  if (current.host !== next.host || current.port !== next.port || current.path !== next.path) return 'other'
  return current.scheme === next.scheme ? 'same' : 'scheme'
}

const LIVE = 'live'
const FILE = 'file'
const STANDBY = 'standby'
export const SETTINGS_HISTORY_LIMIT = 20

export const SETTINGS_FIELD_SELECTS = {
  SMTP_PORT: {
    allowCustom: true,
    customPlaceholder: '输入自定义端口（1 - 65535）',
    options: [
      { value: '465', label: '465（SMTPS / 隐式 SSL 推荐）' },
      { value: '587', label: '587（SMTP / STARTTLS）' },
      { value: '25', label: '25（标准 SMTP 端口）' },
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

export const SETTINGS_FIELD_STATUS_LABELS = Object.freeze({
  deprecated: '已废弃',
  unmounted: '功能未启用',
  not_mounted: '功能未启用',
  inactive: '未启用',
  unavailable: '当前不可用',
  invalid: '配置无效',
  process_override: '部署环境控制',
})

export function settingsFieldStatusLabel(field) {
  return Object.hasOwn(SETTINGS_FIELD_STATUS_LABELS, field?.status)
    ? SETTINGS_FIELD_STATUS_LABELS[field.status]
    : ''
}

// 后端在 GET /settings 与保存响应顶层声明的部署形态；缺失或无法识别时按旧接口处理。
export const SETTINGS_DEPLOYMENT_MODES = Object.freeze({
  compose: { label: 'Compose 编排', short: 'Compose' },
  container: { label: '独立容器', short: '独立容器' },
  native: { label: '原生环境', short: '原生环境' },
})

// 容器托管的只读字段按维护位置分组：容器环境变量、独立前端容器、后端镜像构建记录。
export const SETTINGS_MANAGED_BY = Object.freeze({
  environment: '容器环境变量',
  frontend: '独立前端容器',
  build: '镜像构建参数',
})

export const SETTINGS_MANAGED_SECTION = 'managed'

export function settingsDeploymentMode(settings) {
  const mode = settings?.deployment_mode
  return typeof mode === 'string' && Object.hasOwn(SETTINGS_DEPLOYMENT_MODES, mode) ? mode : ''
}

// 只读字段由容器或镜像维护，页面不能写入；后端只在 deployment 分组标记这些字段。
export function settingsFieldReadOnly(field) {
  return field?.read_only === true
}

export function settingsFieldManagedBy(field) {
  if (!settingsFieldReadOnly(field)) return ''
  return Object.hasOwn(SETTINGS_MANAGED_BY, field?.managed_by) ? field.managed_by : ''
}

export function settingsManagedByLabel(managedBy) {
  return Object.hasOwn(SETTINGS_MANAGED_BY, managedBy) ? SETTINGS_MANAGED_BY[managedBy] : '部署托管'
}

export function settingsGroupKey(key) {
  return Object.hasOwn(SETTINGS_GROUPS, key) ? key : 'review_ai'
}

// AIOS 状态由后端 GET /settings 顶层下发：配置/交接开关，以及最近一次主动试调。
// 页面只读取这组脱敏状态，打开或轮询页面都不会触发推理。
export const AIOS_PROBE_STATUSES = Object.freeze({
  untested: { label: '未测', tone: 'muted' },
  ok: { label: '成功', tone: 'ok' },
  failed: { label: '失败', tone: 'error' },
  timeout: { label: '超时', tone: 'warn' },
})

function aiosCheckedAt(value) {
  if (typeof value !== 'string' || !value.trim()) return null
  const text = value.trim()
  // 合同要求 ISO UTC（Z 或 +00:00）；其他时区或坏值不当作试调时间展示。
  if (!/(?:Z|[+-]00:00)$/i.test(text) || Number.isNaN(Date.parse(text))) return null
  return text
}

function aiosProbeState(value) {
  const probe = value && typeof value === 'object' && !Array.isArray(value) ? value : {}
  const status = Object.hasOwn(AIOS_PROBE_STATUSES, probe.status) ? probe.status : 'untested'
  return {
    status,
    message: typeof probe.message === 'string' ? probe.message : '',
    checked_at: aiosCheckedAt(probe.checked_at),
  }
}

export function settingsAios(settings) {
  const raw = settings?.aios
  const aios = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}
  return {
    configured: aios.configured === true,
    handover_enabled: aios.handover_enabled === true,
    last_probe: aiosProbeState(aios.last_probe),
  }
}

export function settingsAiosProbe(settings) {
  return settingsAios(settings).last_probe
}

export function aiosProbeStatusInfo(status) {
  return Object.hasOwn(AIOS_PROBE_STATUSES, status) ? AIOS_PROBE_STATUSES[status] : AIOS_PROBE_STATUSES.untested
}

export function settingsSection(field) {
  // 容器托管的只读字段既不写入 .env，也不保留备用值，独立于编辑区展示。
  if (settingsFieldReadOnly(field)) return SETTINGS_MANAGED_SECTION
  // 文档服务的部署锁定字段仍归入即时配置区，并以只读方式展示；
  // 不能沿用通用流程把它们当作可写入 .env 的备用值。
  if (documentServiceFieldLocked(field)) return LIVE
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
  // 只读字段没有可保存的待生效值，不能计入待生效、保存或 .env 重载提示。
  if (settingsFieldReadOnly(field)) return false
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

// 地址与 Token 的配对提示。仅当已保存的网页 Token 可继续复用时，纯协议切换才不必重填；
// 其余换址仍提示重填或成对恢复。地址规范化后本就相同则既不提示也不说明。
export function documentServicePairingHint({ urlField, tokenField, urlDraft, tokenDraft } = {}) {
  const none = { warning: '', note: '' }
  if (!urlField || !tokenField) return none
  const currentUrl = String(settingsFieldValue(urlField) ?? '')
  const nextUrl = urlDraft?.action === 'set' ? String(urlDraft.value ?? '').trim() : currentUrl
  const change = nextUrl === currentUrl ? 'same' : documentServiceAddressChange(currentUrl, nextUrl)
  if (change !== 'same' && !tokenDraft) {
    if (change === 'scheme' && documentServiceTokenReusable(tokenField)) {
      const plain = /^http:/i.test(nextUrl)
      return { warning: '', note: plain ? '继续使用已保存的访问 Token。HTTP 为明文传输。' : '继续使用已保存的访问 Token。' }
    }
    return { warning: '更换服务地址时请重新填写访问 Token，或恢复匹配的文件配置。', note: '' }
  }
  if (change !== 'same' && tokenDraft?.action === 'restore_file') {
    return { warning: '更换服务地址时请填写新的访问 Token，不能沿用文件中的不同凭证。', note: '' }
  }
  if (urlDraft?.action === 'restore_file' && tokenDraft?.action === 'set') {
    return { warning: '恢复服务地址会同时恢复部署 Token，不能同时填写新 Token。', note: '' }
  }
  if (urlDraft?.action === 'restore_file' && tokenDraft?.action !== 'restore_file'
    && settingsSourceLabel(tokenField.source) === '页面设置') {
    return { warning: '恢复服务地址时请同时恢复访问 Token，避免凭证与地址错配。', note: '' }
  }
  if (tokenDraft?.action === 'set' && !nextUrl) {
    return { warning: '请先填写服务接口地址。', note: '' }
  }
  return none
}

function fieldChange(field, draft) {
  if (!draft || documentServiceFieldLocked(field) || settingsFieldReadOnly(field)) return null
  if (draft.action === 'restore_file') return draft

  const { value } = draft
  const current = settingsFieldValue(field)
  if (field.secret && !String(value ?? '').trim()) return null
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
  // AIOS 分组只保留后端下发的空字段列表：旧模型字段、直连参数和交接连接器都不再可编辑。
  // 即使旧版后端仍返回这些字段，页面也不会生成草稿或提交。
  const group = computed(() => {
    const item = settings.value?.groups.find((entry) => entry.key === groupKey.value)
    if (!item || groupKey.value !== 'review_ai') return item
    return { ...item, fields: [] }
  })
  const aios = computed(() => settingsAios(settings.value))
  const aiosProbe = computed(() => aios.value.last_probe)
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
  const documentServiceEdits = computed(() => edits.value.filter(({ field }) => isDocumentServiceField(field)))
  const documentServiceDirty = computed(() => documentServiceEdits.value.length > 0)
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
    // 服务地址、Token 或其恢复动作一旦变化，旧的服务连接结果不再可信。
    if (isDocumentServiceField(key)) {
      testOutcome.value = null
      if (testError.value?.probe === DOCUMENT_SERVICE_PROBE) testError.value = null
    } else if (testOutcome.value?.mode === 'draft') {
      testOutcome.value = null
    }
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

  function changesFor(section, keys) {
    const allowed = Array.isArray(keys) ? new Set(keys) : null
    const selected = edits.value.filter(({ field }) => (
      (!section || settingsSection(field) === section) && (!allowed || allowed.has(field.key))
    ))
    const fields = Object.fromEntries(selected.filter(({ change }) => change.error).map(({ field, change }) => [field.key, change.error]))
    if (Object.keys(fields).length) return { error: { message: '请修正标记的设置项。', fields } }
    return { changes: Object.fromEntries(selected.map(({ field, change }) => [field.key, change])) }
  }

  // keys 用于局部保存（如文档服务地址与 Token）：只提交并清理这些字段的草稿，
  // 同一分组里其他字段的草稿继续保留，仍可由整组保存提交。
  async function save(section, keys) {
    if (![LIVE, FILE, STANDBY].includes(section) || busy.value || !group.value || saveError.value?.conflict) return
    const scope = Array.isArray(keys) ? new Set(keys) : null
    const { changes, error } = changesFor(section, scope ? [...scope] : undefined)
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
      if (scope) {
        for (const fieldKey of Object.keys(changes)) delete drafts.value[fieldKey]
      } else {
        for (const field of group.value.fields) {
          if (settingsSection(field) === section) delete drafts.value[field.key]
        }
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

  async function test(mode, recipient, options = {}) {
    if (busy.value || !group.value) return
    const key = group.value.key
    const isAiosGroup = key === 'review_ai'
    // AIOS 只允许固定的已保存试调；旧草稿地址/密钥/模型已退出，不能作为试调输入。
    if (isAiosGroup && mode !== 'saved') return
    const effectiveMode = isAiosGroup ? 'saved' : mode
    const probe = isAiosGroup ? '' : options.probe || ''
    const keys = Array.isArray(options.fields)
      ? options.fields
      : probe === DOCUMENT_SERVICE_PROBE ? DOCUMENT_SERVICE_FIELDS : null
    testOutcome.value = null
    testError.value = null
    const { changes, error } = effectiveMode === 'draft' ? changesFor(LIVE, keys) : { changes: {} }
    if (error) {
      testError.value = { ...error, probe }
      return
    }
    if (effectiveMode === 'draft' && !Object.keys(changes).length) return

    // 已保存试调不带 changes；AIOS 的请求体必须只是 {mode:'saved'}，否则后端会拒绝。
    // 其他分组沿用原有 {mode, changes} 形状，只对 review_ai 收窄。
    const payload = effectiveMode === 'draft'
      ? { mode: effectiveMode, changes }
      : isAiosGroup ? { mode: effectiveMode } : { mode: effectiveMode, changes }
    if (probe) payload.probe = probe
    // 文档服务的草稿探针和保存使用同一组版本字段，由后端在同一快照上校验。
    if (effectiveMode === 'draft' && probe === DOCUMENT_SERVICE_PROBE) {
      const { version, effective_version, file_version } = group.value
      Object.assign(payload, { group_version: version, effective_version, file_version })
    }
    if (recipient && !isAiosGroup) payload.recipient = recipient
    return perform('test', async (signal) => {
      const data = await testSettingsGroup(key, payload, signal)
      if (signal.aborted) return
      testOutcome.value = { ...data, mode: effectiveMode, sentMail: !isAiosGroup && Boolean(recipient), probe }
      if (!isAiosGroup) return
      // 试调响应只有 {status,message}；最近一次试调状态和时间以刷新后的 GET 为准。
      try {
        const latest = await fetchSettings(signal)
        if (!signal.aborted) settings.value = latest
      } catch (_error) {
        // 试调本身已有结果，刷新失败不影响本次提示；下次加载会再次读取最新状态。
      }
    }, (error) => {
      testError.value = { ...settingsError(error, '测试请求失败，请检查服务状态后重试。'), probe }
    })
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
    settings, group, aios, aiosProbe, drafts, edits, dirty, testableDirty, documentServiceEdits, documentServiceDirty,
    busy, loadError, saveError, saveNotice, reloadError, reloadStatus, testOutcome, testError,
    history, historyLoading, historyError, setDraft, discard, load, save, reload, test, loadHistory,
  }
}
