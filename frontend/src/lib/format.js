// 展示层文案与格式化集中在此，避免同一映射散落在多个组件。

const REVIEW_TYPES = { full: '完整审核', recheck: '复审', force_pass: '人工确认通过' }
const TASK_TYPES = { new_full: '新系统完整审核', existing_full: '重新完整审核', recheck: '复审未通过项' }

// 审核域：不同域的检查项、模板目录与清单路径完全不同，投递时必须显式选择。
// hint 给出各域独有的清单路径，用户对照材料即可判断该选哪个域（选错会被判定为材料类型不匹配）。
export const DOMAIN_OPTIONS = [
  { value: 'BM', label: 'BM 域', hint: '含 8.资产配置管理/8.1 系统资产表.xlsx（BM 模板独有路径）。' },
  { value: 'S', label: 'S 域', hint: '含 5.资产配置管理/5.1 系统资产表.xlsx 或 2.系统故障处理服务/2.4 与其他系统的接口列表.xlsx（S 模板独有路径）。' },
  { value: 'OS', label: 'OS 域', hint: '含 1.交维设备清单/1.1 交维设备清单.xlsx 或 11.后台账号/11.1 主机账号清单.xlsx（OS 模板独有路径）。' },
]

const STATUSES = {
  passed: { text: '通过', tone: 'ok' },
  warning: { text: '预警', tone: 'warn' },
  failed: { text: '未通过', tone: 'bad' },
  reviewing: { text: '审核中', tone: 'info' },
  succeeded: { text: '已完成', tone: 'ok' },
  running: { text: '审核中', tone: 'info' },
  queued: { text: '排队中', tone: 'warn' },
}

const LEVELS = {
  excellent: { text: '优秀', tone: 'ok' },
  pass: { text: '通过', tone: 'info' },
  warning: { text: '预警', tone: 'warn' },
  fail: { text: '失败', tone: 'bad' },
}

const PRIORITIES = {
  high: { text: '高优先级', tone: 'bad' },
  medium: { text: '中优先级', tone: 'warn' },
  low: { text: '低优先级', tone: 'info' },
}

// 里程碑时间线：任务处理状态，与审核结论（passed/failed）互相独立。
const PROCESSING = {
  queued: { text: '排队中', tone: 'warn' },
  running: { text: '审核中', tone: 'info' },
  succeeded: { text: '已提交', tone: 'ok' },
  failed: { text: '处理失败', tone: 'bad' },
}

// 里程碑时间线：AI 进度说明的生成生命周期。
const SUMMARY = {
  pending: { text: '说明待生成', tone: 'neutral' },
  generating: { text: '说明生成中', tone: 'info' },
  ready: { text: '说明已就绪', tone: 'ok' },
  failed: { text: '说明生成失败', tone: 'bad' },
}

const EVIDENCE_STATUS = {
  ready: '可预览',
  evidence_missing: '无已存证据',
  source_missing: '来源缺失',
  source_ambiguous: '同名来源不唯一',
  archive_missing: '历史材料不可用',
  unsupported_format: '仅文本证据',
  scanned_pdf_unsupported: '扫描件不可定位',
  conversion_failed: '转换失败',
  evidence_not_found: '原句未命中',
  privacy_redacted: '脱敏环境不可预览',
}

const DIMENSIONS = {
  completeness: '完整性',
  compliance: '合规性',
  evidence_quality: '证据可信度',
  defect_risk: '历史缺陷风险',
}

const METHODS = {
  ip: 'IP 枚举',
  url: 'URL 主机',
  explicit_label: '明确字段',
  table_column: '主机名列',
  ip_context: 'IP 上下文',
  ai: 'AI 提取',
}

// tone -> 文字/背景类名
export const TONES = {
  ok: 'text-emerald-600 bg-emerald-50/80 border border-emerald-200/60',
  bad: 'text-rose-500 bg-rose-50/60 border border-rose-200/50',
  warn: 'text-amber-600 bg-amber-50/80 border border-amber-200/60',
  info: 'text-sky-600 bg-sky-50/80 border border-sky-200/60',
  primary: 'text-blue-600 bg-blue-50/80 border border-blue-200/60',
  violet: 'text-purple-600 bg-purple-50/80 border border-purple-200/60',
  neutral: 'text-slate-500 bg-slate-50/90 border border-slate-200/60',
}

export function toneClass(tone) {
  return TONES[tone] || TONES.neutral
}

export function reviewTypeText(type) {
  return REVIEW_TYPES[type] || '完整审核'
}

export function taskTypeText(value) {
  return TASK_TYPES[value] || '审核任务'
}

// 任务上冻结的目标域只是提交时的意图：只有报告保存成功，系统当前域才会改变。
export function taskDomainText(task) {
  if (!task?.requested_domain) return ''
  if (task.domain_changed && task.previous_domain) {
    return `目标 ${task.previous_domain} → ${task.requested_domain} 域切换`
  }
  return `${task.requested_domain} 域`
}

export function statusMeta(status) {
  return STATUSES[status] || { text: status || '未知', tone: 'neutral' }
}

export function levelMeta(level) {
  return LEVELS[level] || { text: level || '未评级', tone: 'neutral' }
}

export function priorityMeta(priority) {
  return PRIORITIES[priority] || { text: '未分级', tone: 'neutral' }
}

export function processingMeta(status) {
  return PROCESSING[status] || { text: status || '未知', tone: 'neutral' }
}

export function summaryMeta(status) {
  return SUMMARY[status] || { text: status || '未知', tone: 'neutral' }
}

export function evidenceStatusText(status) {
  return EVIDENCE_STATUS[status] || '不可预览'
}

export function dimensionText(value) {
  return DIMENSIONS[value] || value || '评分维度'
}

export function extractionMethodText(value) {
  return METHODS[value] || value || '规则扫描'
}

export function confidenceText(value) {
  return { high: '高', medium: '中', low: '低' }[value] || '中'
}

export function locationText(key) {
  return {
    sheet: '工作表', page: '页', row: '行', column: '列', line: '行',
    paragraph: '段落', table: '表格', section: '节', part: '位置',
  }[key] || key
}

export function attributeText(value) {
  return {
    system: '系统', os: '操作系统', environment: '环境', name: '名称',
    purpose: '用途', provider: '提供方', consumer: '调用方', role: '角色',
  }[value] || value || '属性'
}

export function formatScore(value, digits = 1) {
  if (value === undefined || value === null || Number.isNaN(Number(value))) return '—'
  return Number(value).toFixed(digits)
}

export function formatPercent(value) {
  if (value === undefined || value === null || Number.isNaN(Number(value))) return '—'
  return `${Math.round(Number(value) * 100)}%`
}

export function formatDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

export function formatFullDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  })
}

export function formatBytes(value) {
  const size = Number(value)
  if (!Number.isFinite(size) || size <= 0) return '—'
  if (size >= 1024 * 1024) return `${(size / 1048576).toFixed(1)} MB`
  if (size >= 1024) return `${(size / 1024).toFixed(0)} KB`
  return `${size} B`
}

export function ensureArray(value) {
  if (Array.isArray(value)) return value
  if (value === undefined || value === null) return []
  return [value]
}

// 相对时间：仅用于“多久之前”的提示，不承诺剩余耗时。
export function formatAgo(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const seconds = Math.max(0, Math.round((Date.now() - date.getTime()) / 1000))
  if (seconds < 60) return `${seconds} 秒前`
  if (seconds < 3600) return `${Math.round(seconds / 60)} 分钟前`
  return `${Math.round(seconds / 3600)} 小时前`
}

// 心跳约每 30 秒刷新，超过 90 秒未刷新视为可能停滞，仅作提示。
const HEARTBEAT_STALE_SECONDS = 90

// 任务进度：只按后端给的阶段与计数展示，不折算成整轮百分比。
// 阶段不是终态判断依据，调用方仍应以 task.status 为准。
export function taskProgress(task) {
  if (!task || task.status === 'succeeded' || task.status === 'failed') return null
  const counts = []
  if (Number(task.total_files) > 0) counts.push(`${task.completed_files ?? 0}/${task.total_files} 个文件`)
  if (Number(task.total_items) > 0) counts.push(`${task.completed_items ?? 0}/${task.total_items} 个检查项`)
  const heartbeatAt = task.heartbeat_at ? new Date(task.heartbeat_at) : null
  const heartbeatAge = heartbeatAt && !Number.isNaN(heartbeatAt.getTime())
    ? Math.round((Date.now() - heartbeatAt.getTime()) / 1000)
    : null
  return {
    phaseLabel: task.phase_label || '',
    counts: counts.join(' · '),
    currentFile: task.current_file || '',
    heartbeatAgo: formatAgo(task.heartbeat_at),
    heartbeatStale: task.status === 'running' && heartbeatAge !== null && heartbeatAge > HEARTBEAT_STALE_SECONDS,
  }
}

export function dedupeTextList(values) {
  const seen = new Set()
  const result = []
  ensureArray(values).forEach((value) => {
    const text = String(value || '').trim()
    if (!text || seen.has(text)) return
    seen.add(text)
    result.push(text)
  })
  return result
}

// 后端 429 会带 Retry-After、5xx 会带 X-Request-ID，两者都要能取到。
// AxiosHeaders 的 get 不区分大小写，普通对象回落到小写键名。
function headerValue(response, name) {
  const headers = response?.headers
  if (!headers) return null
  if (typeof headers.get === 'function') return headers.get(name) ?? null
  return headers[name] ?? headers[name.toLowerCase()] ?? null
}

// 统一的错误信息读取：除文案外还带出状态码、错误码、重试等待和请求标识。
export function readErrorInfo(error, fallback) {
  const response = error?.response
  const detail = response?.data?.detail
  const timeoutMessage = ['ECONNABORTED', 'ETIMEDOUT'].includes(error?.code)
    ? '请求超时，请重试查询。提交或上传超时后请先查询状态，避免重复提交。'
    : null
  const message = typeof detail === 'string'
    ? detail
    : detail?.message || timeoutMessage || error?.message || fallback
  const retryAfter = Number(headerValue(response, 'retry-after'))
  return {
    message,
    code: typeof detail === 'object' ? detail?.code || null : null,
    status: response?.status ?? null,
    retryAfter: Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null,
    requestId: headerValue(response, 'x-request-id'),
  }
}

// 429 附上等待秒数，避免用户立刻重复提交；5xx 附请求标识便于后端排查。
function decorateError(message, info) {
  let text = message
  if (info.retryAfter) text += `（请等待 ${info.retryAfter} 秒后重试）`
  if (info.requestId && info.status >= 500) text += ` 请求标识 ${info.requestId}`
  return text
}

// 展示层统一入口：直接用返回值渲染即可，调用方无需关心 header 解析。
export function readError(error, fallback) {
  const info = readErrorInfo(error, fallback)
  return decorateError(info.message, info)
}

// 用服务端返回的 blob 与文件名触发一次浏览器下载，用完立即释放对象 URL。
export function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

export async function readBlobError(error, fallback) {
  const data = error?.response?.data
  if (data instanceof Blob) {
    const info = readErrorInfo(error, fallback)
    try {
      const parsed = JSON.parse(await data.text())
      const detail = parsed?.detail
      const message = typeof detail === 'string' ? detail : detail?.message || fallback
      return decorateError(message, info)
    } catch (_error) {
      return decorateError(fallback, info)
    }
  }
  return readError(error, fallback)
}
