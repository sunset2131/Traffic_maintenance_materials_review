// 展示层文案与格式化集中在此，避免同一映射散落在多个组件。

const REVIEW_TYPES = { full: '完整审核', recheck: '复审', force_pass: '人工确认通过' }
const TASK_TYPES = { new_full: '新系统完整审核', existing_full: '重新完整审核', recheck: '复审未通过项' }

// 资产检索的类型筛选：owner 是资产表里的系统级运维层级登记，不是主机专属负责人。
export const ASSET_KIND_OPTIONS = [
  { value: '', label: '全部类型' },
  { value: 'host', label: '主机' },
  { value: 'middleware', label: '中间件' },
  { value: 'database', label: '数据库' },
  { value: 'disk', label: '磁盘' },
  { value: 'interface', label: '接口' },
  { value: 'container', label: '容器' },
  { value: 'asset', label: '资产' },
  { value: 'owner', label: '负责人（系统级）' },
]

export function assetKindLabel(value) {
  return ASSET_KIND_OPTIONS.find((option) => option.value === value)?.label || value || '—'
}

// 问答状态：生成中没有百分比，只能展示后端给的阶段。
const ASSET_QUESTION_STATUS = {
  queued: { text: '排队中', tone: 'warn' },
  retrieving: { text: '检索材料登记', tone: 'info' },
  generating: { text: '整理回答', tone: 'info' },
  succeeded: { text: '已完成', tone: 'ok' },
  needs_clarification: { text: '需要确认', tone: 'warn' },
  failed: { text: '问答失败', tone: 'bad' },
  cancelled: { text: '已取消', tone: 'neutral' },
  expired: { text: '已过期', tone: 'neutral' },
}

export function assetQuestionStatusMeta(status) {
  return ASSET_QUESTION_STATUS[status] || { text: status || '未知', tone: 'neutral' }
}

// 台账/文档索引状态：pending 不能显示成「最新可用」。
const ASSET_INDEX_STATUS = { ready: '已就绪', partial: '部分可用', pending: '索引中', failed: '失败' }

export function assetIndexStatusText(status) {
  return ASSET_INDEX_STATUS[status] || status || '未知'
}

// 索引状态配色：失败红、部分可用黄、待索引蓝、就绪绿。
export function assetIndexTone(entry) {
  if (entry?.assets_status === 'failed' || entry?.documents_status === 'failed') return 'bad'
  if (entry?.assets_status === 'partial' || entry?.documents_status === 'partial') return 'warn'
  if (entry?.assets_status === 'pending' || entry?.documents_status === 'pending') return 'info'
  return 'ok'
}

// 后端提示码的中文说明；有 message 时优先用 message。
const ASSET_WARNINGS = {
  ASSET_TOOL_INVALID: '部分查询参数无法执行，已保留有效结果。',
  QUERY_BUDGET_EXHAUSTED: '已返回完成的查询结果；达到查询预算，未继续扩展。',
  ASSET_PLAN_UNAVAILABLE: 'AI问题理解暂不可用，当前按明确的台账问题查询。',
  ASSET_PRESENTATION_UNAVAILABLE: 'AI摘要暂不可用，已保留台账表格和来源。',
  HOST_BINDING_LIMIT: '主机名关联候选过多，仅返回直接 IP 登记，请限定系统或域。',
  AMBIGUOUS_HOSTNAME: '同一系统内主机名对应多个地址，本次未做关联。',
  ASSET_COVERAGE_INCOMPLETE: '部分台账未就绪、缺失或解析失败，不能据此确认材料中没有该信息。',
  DOCUMENT_INDEX_NOT_READY: '文档索引尚未就绪，暂不能补查手册。',
  DOCUMENT_COVERAGE_INCOMPLETE: '文档索引不完整，手册补查可能遗漏。',
  DOCUMENT_AI_UNAVAILABLE: '手册补查暂不可用，已保留台账结果。',
  RESULT_LIMIT: '结果超过单次问答上限，请缩小范围或使用资产检索分页。',
  MATERIAL_UPDATED: '材料轮次已更新，本次按新的有效台账重新查询。',
  SYSTEM_LEVEL_OWNERS: '另附资产表系统级运维负责人，不等同于已明确绑定该主机的主管。',
  SOURCE_EXPIRED: '部分来源已删除，引用与补查结果可能不完整。',
}

export function assetWarningText(warning) {
  if (!warning) return ''
  return warning.message || ASSET_WARNINGS[warning.code] || warning.code || '未知提示'
}

// 后台失败以 200 + status=failed 返回，错误码在这里翻译成人话。
const ASSET_ERRORS = {
  ASSET_QA_UNAVAILABLE: '本次查询暂不可用，请稍后重试。',
  ASSET_QA_TIMEOUT: '问答处理超时，请缩小查询范围后重试。',
  ASSET_QA_QUEUE_TIMEOUT: '排队超时未开始处理，请稍后重试。',
  ASSET_QA_INTERRUPTED: '问答被中断，请重新提问。',
  ASSET_QUESTION_EMPTY: '请输入需要查询的问题。',
  UNSUPPORTED_ASSET_QUESTION: '请明确需要查询的系统、IP、中间件、主机或交维进度。',
  ASSET_INTENT_UNGROUNDED: '无法从问题中确认该 IP，请明确输入目标地址。',
  ASSET_QA_AI_UNAVAILABLE: '问答模型不可用，台账与进度查询也可能受限。',
  ASSET_QA_DISABLED: '资产检索功能未启用。',
  ASSET_QA_POSTGRESQL_REQUIRED: '资产检索需要 PostgreSQL，当前后端仍使用 SQLite。',
  ASSET_QA_NOT_READY: '资产检索服务尚未就绪，请稍后再试。',
  ASSET_CONVERSATION_EXPIRED: '会话已过期，请重新提问。',
  ASSET_RESULT_EXPIRED: '结果已过期，旧引用不可再用，请重新提问。',
  ASSET_SOURCE_EXPIRED: '引用的来源已删除，请重新查询。',
  ASSET_CANDIDATE_EXPIRED: '材料已更新，旧候选已失效，请重新提问。',
}

export function assetErrorText(code) {
  return ASSET_ERRORS[code] || code || '问答失败，请稍后重试。'
}

// 投递时的四选一：B/M/S 是应用系统，S-OS 是 S 域下的 OS 纳管。
// 「名称」是选项标题，「归属」给出业务域与类型，「hint」给该类别独有的清单路径，
// 用户对照材料即可判断该选哪个（选错会被判定为材料类型不匹配）。
export const DOMAIN_OPTIONS = [
  { value: 'B', label: 'B 域', affiliation: '应用系统 · BM 模板', hint: '材料含 8.资产配置管理/8.1 系统资产表.xlsx。' },
  { value: 'M', label: 'M 域', affiliation: '应用系统 · BM 模板', hint: '与 B 域共用同一套 BM 模板，材料结构相同，按实际业务域选择。' },
  { value: 'S', label: 'S 域', affiliation: '应用系统 · S 模板', hint: '材料含 5.资产配置管理/5.1 系统资产表.xlsx 或 2.系统故障处理服务/2.4 与其他系统的接口列表.xlsx。' },
  { value: 'S-OS', label: 'S 域 · OS纳管', affiliation: 'OS 纳管 · OS 模板', hint: '材料含 1.交维设备清单/1.1 交维设备清单.xlsx 或 11.后台账号/11.1 主机账号清单.xlsx。' },
]

// 详情页的查看范围：all 表示各域最新快照合并，其余为单个材料域。
export const DOMAIN_SCOPE_OPTIONS = [
  { value: 'all', label: '全部域' },
  ...['B', 'M', 'S', 'S-OS'].map((value) => ({ value, label: reviewDomainLabel(value) })),
]

export function reviewDomainOf(value) {
  const normalized = String(value || '').trim().toUpperCase()
  if (normalized === 'ALL') return 'all'
  return ({ BM: 'B', OS: 'S-OS' })[normalized] || normalized
}

// 审核域的文字：B/M/S 用业务域即可，S-OS 统一叫「OS纳管」（与查看范围、来源域标注同一套说法）。
// all 是查看范围而非类别。
export function reviewDomainLabel(value) {
  const domain = reviewDomainOf(value)
  if (!domain) return '—'
  if (domain === 'all') return '全部域'
  return ({ B: 'B 域', M: 'M 域', S: 'S 域', 'S-OS': 'OS纳管' })[domain] || `${domain} 域`
}

// 投递材料时要在四张类别卡片里对照材料目录选一张，这里用卡片自己的全称
// （「S 域 · OS纳管」），比 reviewDomainLabel 多一个业务域前缀。
export function domainCategoryLabel(value) {
  const domain = reviewDomainOf(value)
  return DOMAIN_OPTIONS.find((option) => option.value === domain)?.label || reviewDomainLabel(domain)
}

function systemTypeName(reviewDomain) {
  return reviewDomain === 'S-OS' ? 'OS纳管' : '应用系统'
}

// 同一系统可并存多个材料域。展示优先用后端拼好的 domain_label / system_type_label，
// 其次按集合字段拼，最后回落到单值字段（历史轮次、任务等只有单域的对象）。
function businessDomainsOf(target) {
  const list = ensureArray(target?.business_domains).map(reviewDomainOf).filter(Boolean)
  if (list.length) return [...new Set(list)].sort()
  const single = reviewDomainOf(target?.domain || target?.requested_domain)
  return single && single !== 'all' ? [single] : []
}

function systemTypesOf(target) {
  const list = ensureArray(target?.system_types).filter(Boolean)
  if (list.length) return [...new Set(list)].sort()
  if (target?.system_type) return [target.system_type]
  const review = reviewDomainOf(target?.review_domain || target?.domain || target?.requested_domain)
  return review && review !== 'all' ? [systemTypeName(review)] : []
}

// 「B 域」「B/S 域」这样的业务域文字。
export function domainLabel(target) {
  if (target?.domain_label) return `${target.domain_label} 域`
  const domains = businessDomainsOf(target)
  return domains.length ? `${domains.join('/')} 域` : '—'
}

// 「应用系统」「应用系统/OS纳管」这样的类型文字。
export function systemTypeLabel(target) {
  if (target?.system_type_label) return target.system_type_label
  const types = systemTypesOf(target)
  return types.length ? types.join('/') : '—'
}

// 筛选判断用集合成员，不要拿展示文字比较（多域系统的类型可能是「应用系统/OS纳管」）。
export function hasBusinessDomain(system, domain) {
  return businessDomainsOf(system).includes(reviewDomainOf(domain))
}

export function hasSystemType(system, type) {
  return systemTypesOf(system).includes(type)
}

// 单个轮次 / 检查项 / 报告这类「只属于一个材料域」的对象：给出该域的完整类别名。
// S 域与 S 域·OS纳管业务域相同，只有带上类型才分得清；B/M/S 则不含多余的类型后缀。
export function materialDomainLabel(target) {
  const domain = target?.review_domain || target?.domain
  return domain ? reviewDomainLabel(domain) : '—'
}

// 整体成绩与状态：后端按各域最新轮次汇总后回填 overall_*；未回填时退回最近单轮字段。
// 均分与覆盖率按各轮检查项数加权，整体状态要求每个域都通过。
export function overallStatus(system) {
  return system?.overall_status ?? system?.latest_status ?? null
}

export function overallScore(system) {
  return system?.overall_score ?? system?.latest_score ?? null
}

export function overallCoverage(system) {
  return system?.overall_coverage_rate ?? null
}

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
  processing_timeout: '文件处理超时',
  service_unavailable: '文档服务暂不可用',
  service_configuration_error: '文档服务配置异常',
  service_response_invalid: '文档服务响应异常',
  preview_worker_failed: '预览进程失败',
}

const DIMENSIONS = {
  completeness: '完整性',
  compliance: '合规性',
  evidence_quality: '证据可信度',
  defect_risk: '历史缺陷风险',
  optional_missing_fields: '普通项缺失',
  workbook_required_cap: '必填项缺失调整',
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

export function taskTargetText(task) {
  if (task?.task_type === 'new_full') return '新系统纳管文件审核'
  return task?.system_display_name || task?.system_name || task?.requested_system_name || '已登记系统审核'
}

// 任务上的域是提交时的目标材料域。正常投递用「新增 / 更新」表达意图；
// 显式切换才显示源域与目标域，并根据 domain_switch_applied 标注是否已生效。
export function taskDomainText(task) {
  const requested = task?.requested_review_domain || task?.requested_domain
  if (!requested) return ''
  const label = reviewDomainLabel(requested)
  const action = task?.material_domain_action
  if (action === 'add_domain') return `新增 ${label}`
  if (action === 'update_domain') return `更新 ${label}`
  if (action === 'switch_domain') {
    const source = task?.source_review_domain ? reviewDomainLabel(task.source_review_domain) : '原域'
    const text = `切换 ${source} → ${label}`
    if (task?.status === 'succeeded' && task?.domain_switch_applied) return `${text}（已生效）`
    if (task?.status === 'failed') return `${text}（未生效）`
    return text
  }
  return label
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

// 审计历史的时间展示：固定北京时间并显示到秒，不受浏览器本地时区影响。
// 不要复用 formatFullDate（它按浏览器本地时区、只到分钟），避免筛选自然日与显示日期错位。
const AUDIT_TIME_FORMAT = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit',
  hourCycle: 'h23',
})

export function formatAuditTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  const parts = Object.fromEntries(AUDIT_TIME_FORMAT.formatToParts(date).map((part) => [part.type, part.value]))
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second}`
}

const LEDGER_SOURCE_LABELS = { import: '材料导入', api: '接口写入', direct: '数据库直连' }

export function ledgerSourceLabel(value) {
  return LEDGER_SOURCE_LABELS[value] || value || '未知来源'
}

// operation 是 {source_type}_{动作}；展示只取动作部分，来源另用徽章标识。
const LEDGER_ACTION_LABELS = { insert: '新增', update: '修改', inactivate: '失效', delete: '删除' }

export function ledgerActionText(operation) {
  const kind = String(operation || '').split('_').pop()
  return LEDGER_ACTION_LABELS[kind] || operation || '—'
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
  // FastAPI 表单/查询校验返回 detail 数组，不能只按对象读 message；否则用户只看到兜底文案。
  let message = ''
  if (typeof detail === 'string') message = detail
  else if (Array.isArray(detail)) {
    message = detail
      .map((item) => item?.msg || item?.message || (typeof item === 'string' ? item : ''))
      .filter(Boolean)
      .join('；')
  }
  if (!message) message = detail?.message || timeoutMessage || error?.message || fallback
  const retryAfter = Number(headerValue(response, 'retry-after'))
  // 证据预览等接口会在 detail 里带安全请求标识，5xx 排查要和响应头同等对待。
  const detailRequestId = typeof detail === 'object' && !Array.isArray(detail) ? detail?.request_id : null
  return {
    message,
    code: typeof detail === 'object' ? detail?.code || null : null,
    status: response?.status ?? null,
    retryAfter: Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null,
    requestId: headerValue(response, 'x-request-id') || (typeof detailRequestId === 'string' ? detailRequestId : null),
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

// blob 响应的错误正文也是 Blob。先解码 JSON detail，再交给统一入口，
// 这样预览类接口既能拿到稳定错误码，又不会把 JSON 正文当成二进制丢掉。
// 解码失败时沿用 fallback，避免把「Request failed with status code 409」这类文案暴露给用户。
async function readBlobDetailInfo(error, fallback) {
  const data = error?.response?.data
  if (typeof Blob !== 'undefined' && data instanceof Blob) {
    const info = readErrorInfo(error, fallback)
    // 过大的正文多半是代理返回的 HTML 或二进制文件，不做 JSON 解析，直接给兜底文案。
    if (data.size > 65536) return { ...info, message: decorateError(fallback, info) }
    try {
      const parsed = JSON.parse(await data.text())
      const detail = parsed?.detail
      const objectDetail = typeof detail === 'object' && detail && !Array.isArray(detail)
      const message = typeof detail === 'string' ? detail : detail?.message || fallback
      const detailRequestId = objectDetail && typeof detail.request_id === 'string' ? detail.request_id : null
      return {
        ...info,
        message: decorateError(message, info),
        code: objectDetail ? detail.code || null : null,
        requestId: info.requestId || detailRequestId,
      }
    } catch (_error) {
      return { ...info, message: decorateError(fallback, info) }
    }
  }
  return null
}

// 与 readError 相同，只是额外处理 Blob 错误正文；调用方可按 code / status 分支。
export async function readBlobErrorInfo(error, fallback) {
  const info = await readBlobDetailInfo(error, fallback)
  if (info) return info
  const plain = readErrorInfo(error, fallback)
  return { ...plain, message: decorateError(plain.message, plain) }
}

export async function readBlobError(error, fallback) {
  return (await readBlobErrorInfo(error, fallback)).message
}
