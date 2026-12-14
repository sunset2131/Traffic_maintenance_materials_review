import axios from 'axios'
import { API_BASE } from '../lib/basePath.js'
import { normalizeUploadSessionTag } from '../lib/uploadSession.js'

const api = axios.create({
  baseURL: API_BASE,
  timeout: 30000,
})

api.interceptors.request.use((config) => {
  if (['post', 'put', 'patch', 'delete'].includes(config.method?.toLowerCase())) {
    config.headers['X-Handover-Request'] = '1'
  }
  return config
})

api.interceptors.response.use(response => response, async (error) => {
  const config = error.config
  if (config?.method?.toLowerCase() !== 'get' || config.skipHeavyRetry || config.heavyRetried || error.response?.status !== 429) throw error
  let data = error.response.data
  if (typeof Blob !== 'undefined' && data instanceof Blob && data.size <= 16384) {
    try { data = JSON.parse(await data.text()) } catch { throw error }
  }
  if (data?.detail?.code !== 'HEAVY_REQUEST_BUSY') throw error
  config.heavyRetried = true
  const delay = Math.min(30, Math.max(1, Number(error.response.headers['retry-after']) || 5)) * 1000
  await new Promise((resolve, reject) => {
    const signal = config.signal
    let timer
    const cancel = () => {
      clearTimeout(timer)
      signal?.removeEventListener('abort', cancel)
      reject(new axios.CanceledError('请求已取消'))
    }
    if (signal?.aborted) return cancel()
    timer = setTimeout(() => { signal?.removeEventListener('abort', cancel); resolve() }, delay)
    signal?.addEventListener('abort', cancel, { once: true })
  })
  return api.request(config)
})

// 只有业务接口返回 401 才说明平台会话失效；403 可能是同源/权限校验，不能据此反复恢复会话。
// /auth/* 自身的失败由登录门禁处理，避免互相触发刷新。
// AIOS_* 是适配器或上游鉴权的脱敏错误码，不属于平台登录凭证，不能据此刷新或清空登录。
export function observeBusinessAuthFailure(onFailure) {
  const interceptor = api.interceptors.response.use(undefined, (error) => {
    const path = error.config?.url || ''
    const code = error.response?.data?.detail?.code
    const upstreamAios = typeof code === 'string' && code.startsWith('AIOS_')
    if (!path.startsWith('/auth/') && error.response?.status === 401 && !upstreamAios) onFailure()
    throw error
  })
  return () => api.interceptors.response.eject(interceptor)
}

// 上传恢复记录归本次登录所有：后端在登录成功和会话查询的响应头返回
// X-Upload-Session-Tag（随机 32 位小写十六进制，不参与认证）。
// 它只从响应头读取，不写进会话 JSON、登录请求或本地日志；平台 UI 会把它
// 作为下面上传接口的可选前置条件（X-Expected-Upload-Session）带在同源请求头里。
const UPLOAD_SESSION_TAG_HEADER = 'x-upload-session-tag'
const EXPECTED_UPLOAD_SESSION_HEADER = 'X-Expected-Upload-Session'

function headerValue(headers, name) {
  if (!headers) return ''
  if (typeof headers.get === 'function') {
    const value = headers.get(name)
    return typeof value === 'string' ? value : ''
  }
  for (const [key, value] of Object.entries(headers)) {
    if (String(key).toLowerCase() !== name) continue
    // 数组/对象等异常头值按缺失处理，绝不拼成字符串。
    return typeof value === 'string' ? value : ''
  }
  return ''
}

// 传入 axios 响应（或任意 headers 对象）得到可核对的会话标记；缺失或格式不符一律返回空串。
export function readUploadSessionTag(source) {
  return normalizeUploadSessionTag(headerValue(source?.headers ?? source, UPLOAD_SESSION_TAG_HEADER))
}

function authSessionRequest(signal) {
  return api.get('/auth/session', {
    signal,
    timeout: 15000,
    headers: { 'Cache-Control': 'no-cache', Pragma: 'no-cache' },
  })
}

export function fetchAuthSession(signal) {
  return authSessionRequest(signal).then((response) => response.data)
}

// 会话查询同时交出响应头里的上传标记，供登录门禁与上传恢复核对记录归属。
export async function fetchAuthSessionWithTag(signal) {
  const response = await authSessionRequest(signal)
  return { session: response.data, uploadSessionTag: readUploadSessionTag(response) }
}

// 仅把 GOC 菜单带回来的 snc_token 交给后端换取平台会话。
// token 只放在请求体里，不拼网址、不写本地存储、不打印。
export function exchangeGocToken(sncToken, signal) {
  return api.post('/auth/goc', { snc_token: sncToken }, { signal, timeout: 30000 }).then((response) => response.data)
}

// 换登成功时后端同时给出新会话的上传标记；换登失败（含 409）时错误响应不带标记。
export async function exchangeGocTokenWithTag(sncToken, signal) {
  const response = await api.post('/auth/goc', { snc_token: sncToken }, { signal, timeout: 30000 })
  return { session: response.data, uploadSessionTag: readUploadSessionTag(response) }
}

// 退出只请求 /auth/logout，不附带 token 或用户信息；调用方只有在拿到明确的
// anonymous 会话（或 401）时才认为退出成功，403 等失败一律提示重试。
export function logoutPlatformSession(signal) {
  return api.post('/auth/logout', undefined, { signal, timeout: 15000 }).then((response) => response.data)
}

export function fetchSettings(signal) {
  return api.get('/settings', { signal }).then((response) => response.data)
}

export function saveSettingsGroup(group, payload, signal) {
  return api.patch(`/settings/groups/${encodeURIComponent(group)}`, payload, { signal }).then((response) => response.data)
}

export function reloadSettingsEnv(signal) {
  return api.post('/settings/reload-env', undefined, { signal }).then((response) => response.data)
}

export function testSettingsGroup(group, payload, signal) {
  return api.post(`/settings/groups/${encodeURIComponent(group)}/test`, payload, { signal }).then((response) => response.data)
}

export function fetchSettingsHistory(params, signal) {
  return api.get('/settings/history', { params, signal }).then((response) => response.data)
}

// 上传会话请求的可选前置条件：调用方传入本工作台创建上传时的合法标签，
// 由这里统一放进同源上传请求头。标签为空或格式不符时不发送，兼容旧后端与
// 代理未透传标签的环境；它绝不参与认证，也不进 URL、请求体或其它接口。
function withUploadSessionPrecondition(uploadSessionTag, config = {}) {
  const tag = normalizeUploadSessionTag(uploadSessionTag)
  if (!tag) return config
  return { ...config, headers: { ...(config.headers || {}), [EXPECTED_UPLOAD_SESSION_HEADER]: tag } }
}

// 材料投递走上传会话：先创建会话，再上传 ZIP。校验后服务端返回已入队任务或待确认清单。
// 内容请求不是 multipart，也不要把整个文件读进 JSON；进度只能取 Axios/XHR 的上传回调。
export function createReviewUpload(payload, { uploadSessionTag = '', signal } = {}) {
  return api.post(
    '/review-uploads',
    payload,
    withUploadSessionPrecondition(uploadSessionTag, { signal }),
  ).then((response) => response.data)
}

// 浏览器自行管理 Content-Length，这里不手动设置；signal 用于取消上传。
export function uploadReviewContent(uploadId, file, { onProgress, signal, uploadSessionTag = '' } = {}) {
  return api.put(`/review-uploads/${encodeURIComponent(uploadId)}/content`, file, withUploadSessionPrecondition(uploadSessionTag, {
    timeout: 1800000,
    headers: { 'Content-Type': 'application/zip' },
    signal,
    onUploadProgress: (event) => {
      if (typeof onProgress !== 'function') return
      onProgress({ loaded: event.loaded || 0, total: event.total || file.size || 0 })
    },
  })).then((response) => response.data)
}

// signal 用于身份切换/卸载时中止仍在途的恢复查询，避免旧会话的请求继续落地。
// uploadSessionTag 是记录/attempt 创建时冻结的标签；后端带头但不匹配时返回 409。
export function fetchReviewUpload(uploadId, signal, uploadSessionTag = '') {
  return api.get(
    `/review-uploads/${encodeURIComponent(uploadId)}`,
    withUploadSessionPrecondition(uploadSessionTag, { timeout: 15000, signal }),
  ).then((response) => response.data)
}

export function cancelReviewUpload(uploadId, signal, uploadSessionTag = '') {
  return api.delete(
    `/review-uploads/${encodeURIComponent(uploadId)}`,
    withUploadSessionPrecondition(uploadSessionTag, { timeout: 15000, signal }),
  ).then((response) => response.data)
}

// 待确认上传的「继续预审」：POST 无请求体；202 返回与普通入队相同的任务响应，幂等重试返回同一任务。
export function confirmReviewUpload(uploadId, signal, uploadSessionTag = '') {
  return api.post(
    `/review-uploads/${encodeURIComponent(uploadId)}/confirm`,
    undefined,
    withUploadSessionPrecondition(uploadSessionTag, { timeout: 15000, signal }),
  ).then((response) => response.data)
}

// 提取、监控这一族接口的范围参数：带 run_id 表示看该历史轮次，此时不再传单域，
// 否则用 review_domain 决定范围（all 表示各域最新快照合并）。
// 两者同时给且域与轮次不符会 404，所以这里互斥地构造，调用方不必自己判断。
export function scopeParams({ reviewDomain, runId } = {}) {
  const params = {}
  if (runId) params.run_id = runId
  else if (reviewDomain) params.review_domain = reviewDomain
  return params
}

// 人工确认通过只针对一个具体材料域，不接受 all；每次只给该域追加一轮。
export function forcePassSystem(systemId, reviewDomain) {
  return api.post(`/systems/${systemId}/force-pass`, null, {
    params: { review_domain: reviewDomain },
  }).then((response) => response.data)
}

export function fetchSystems(signal) {
  return api.get('/systems', { signal }).then((response) => response.data)
}

// params 支持 review_domain（all 或单域），省略等价于 all；响应另带 latest_by_domain。
export function fetchSystemRuns(systemId, params = {}, signal) {
  return api.get(`/systems/${systemId}/runs`, { params, signal }).then((response) => response.data)
}

// 各域最新轮次的汇总与检查项分页；两者默认都是 review_domain=all。
export function fetchSystemReviewSummary(systemId, params = {}, signal) {
  return api.get(`/systems/${systemId}/review-summary`, { params, signal }).then((response) => response.data)
}

export function fetchSystemReviewItems(systemId, params = {}, signal) {
  return api.get(`/systems/${systemId}/review-items`, { params, signal }).then((response) => response.data)
}

export function fetchReviewTask(taskId) {
  return api.get(`/review-tasks/${taskId}`, { timeout: 15000 }).then((response) => response.data)
}

export function fetchSystemNameConflicts(systemName, signal) {
  return api.get('/systems/name-conflicts', { params: { system_name: systemName }, signal, timeout: 15000 }).then((response) => response.data)
}

export function fetchActiveReviewTasks() {
  return api.get('/review-tasks', { params: { active: true } }).then((response) => response.data)
}

export function fetchRecentReviewTasks(limit = 20) {
  return api.get('/review-tasks', { params: { recent: true, limit } }).then((response) => response.data)
}

export function saveSystemAlias(systemId, alias) {
  return api.put(`/systems/${systemId}/alias`, { alias }).then((response) => response.data)
}

export function fetchSystemContacts(systemId, signal) {
  return api.get(`/systems/${systemId}/contacts`, { signal }).then((response) => response.data)
}

export function saveSystemContacts(systemId, contacts) {
  return api.put(`/systems/${systemId}/contacts`, {
    contacts,
  }).then((response) => response.data)
}

// params 传 { view: 'compact' } 时只返回 { run, report }（report 内检查项带 review_item_id），
// 默认响应仍带 items 明细；页面按需选用，不改变后端默认语义。
export function fetchReviewRun(runId, params = {}, signal) {
  return api.get(`/review-runs/${runId}`, { params, signal }).then((response) => response.data)
}

export function fetchItemEvidence(runId, itemId, signal) {
  return api.get(`/review-runs/${runId}/items/${itemId}/evidence`, { signal }).then((response) => response.data)
}

// 全部材料只列本检查项目录内的文件（含未引用、不可预览附件），按完整相对路径区分同名文件。
// 清单失败（archive_missing / source_ambiguous 等）由调用方展示 detail 并保留重试入口。
export function fetchItemMaterials(runId, itemId, signal) {
  return api.get(`/review-runs/${runId}/items/${itemId}/materials`, { signal }).then((response) => response.data)
}

// 材料 ID 由服务端签发并以 mat_ 开头；审核证据沿用原 evidence 子路径。
// 客户端不提交文件路径，只把这个受服务端校验的 ID 放回 URL。
export function sourceApiSegment(sourceId) {
  return String(sourceId || '').startsWith('mat_') ? 'materials' : 'evidence'
}

function sourceApiPath(runId, itemId, sourceId) {
  return `/review-runs/${runId}/items/${itemId}/${sourceApiSegment(sourceId)}/${encodeURIComponent(sourceId)}`
}

// 预览接口是二进制响应，错误正文同样是 Blob；先安全解码 JSON detail，
// 页面才能读到 detail.code / detail.message（readBlobErrorInfo 也会兜底处理未解码的 Blob）。
const PREVIEW_ERROR_BLOB_LIMIT = 65536

async function decodeBlobErrorDetail(error) {
  const response = error?.response
  const data = response?.data
  if (typeof Blob === 'undefined' || !(data instanceof Blob) || data.size > PREVIEW_ERROR_BLOB_LIMIT) return
  try {
    const parsed = JSON.parse(await data.text())
    if (parsed && typeof parsed === 'object') response.data = parsed
  } catch {
    // 非 JSON 错误正文保持原样，由调用方的兜底文案处理。
  }
}

export function fetchSourceComparison(runId, itemId, sourceId, signal) {
  return api.get(`${sourceApiPath(runId, itemId, sourceId)}/comparison`, {
    signal, timeout: 300000, skipHeavyRetry: true,
  }).then(response => response.data)
}

export function fetchSourceMarkdown(runId, itemId, sourceId, signal) {
  return api.get(`${sourceApiPath(runId, itemId, sourceId)}/markdown`, {
    signal, timeout: 300000, skipHeavyRetry: true,
  }).then(response => response.data)
}

export function fetchSourcePreview(runId, itemId, sourceId, signal) {
  return api.get(`${sourceApiPath(runId, itemId, sourceId)}/preview.pdf`, {
    signal,
    responseType: 'blob',
    timeout: 300000,
  }).then((response) => ({
    blob: response.data,
    status: response.headers?.['x-evidence-preview-status'] || 'ready',
    matches: (response.headers?.['x-evidence-matches'] || '')
      .split(',')
      .map((entry) => entry.split(':').map(Number))
      .filter((entry) => entry.length === 3 && Number.isInteger(entry[0]) && entry[0] > 0 && entry.every(Number.isFinite))
      .map(([page, x, y]) => ({ page, x, y })),
  })).catch(async (error) => {
    await decodeBlobErrorDetail(error)
    throw error
  })
}

// 保留旧导出名，现有调用方及外部脚本无需跟着改；路径仍由材料 ID 前缀决定。
export const fetchEvidenceComparison = fetchSourceComparison
export const fetchEvidenceMarkdown = fetchSourceMarkdown
export const fetchEvidencePreview = fetchSourcePreview

// 交维进度里程碑：全局时间线、系统时间线与说明重试。
// params 支持 view=feed、limit、cursor（续页）、review_domain、q 以及 processing_status /
// status / summary_status 三类过滤；轮询用重复的 event_id 查询当前事件（上限 30）。
// event_id 是重复的同名参数，必须 indexes: null（axios 默认会序列化成 event_id[]=）。
const MILESTONE_PARAMS = { indexes: null }

export function fetchMilestones(params = {}, signal) {
  return api.get('/milestones', { params, signal, paramsSerializer: MILESTONE_PARAMS }).then((response) => response.data)
}

export function fetchSystemMilestones(systemId, params = {}, signal) {
  return api.get(`/systems/${systemId}/milestones`, { params, signal, paramsSerializer: MILESTONE_PARAMS }).then((response) => response.data)
}

// feed 列表只给基础事件；展开时按 event_id 取单个完整事件（检查项明细）。
export function fetchMilestoneEvent(eventId, params = {}, signal) {
  return api.get(`/milestones/events/${encodeURIComponent(eventId)}`, { params, signal }).then((response) => response.data)
}

export function retryMilestoneSummary(runId) {
  return api.post(`/review-runs/${runId}/milestone-summary/retry`).then((response) => response.data)
}

// 可复用负责人列表 (Address Book Contacts)
export function fetchAddressBookContacts(params = {}) {
  return api.get('/address-book/contacts', { params }).then((response) => response.data)
}

export function fetchAddressBookContact(contactId) {
  return api.get(`/address-book/contacts/${contactId}`).then((response) => response.data)
}

export function createAddressBookContact(payload) {
  const data = {
    name: payload.name || '',
    email: payload.email || '',
    phone: payload.phone || '',
    enabled: payload.enabled !== false,
  }
  return api.post('/address-book/contacts', data).then((response) => response.data)
}

export function updateAddressBookContact(contactId, payload) {
  const data = {
    name: payload.name || '',
    email: payload.email || '',
    phone: payload.phone || '',
    enabled: payload.enabled !== false,
  }
  return api.put(`/address-book/contacts/${contactId}`, data).then((response) => response.data)
}

export function deleteAddressBookContact(contactId) {
  return api.delete(`/address-book/contacts/${contactId}`).then((response) => response.data)
}

// 标准清单信息提取。不带 run_id 也不带域会落到「全局最近单轮」的兼容分支，
// 新详情页必须显式给出范围（all 或单域），见 scopeParams。
export function fetchExtractionMetadata(systemId, params = {}, signal) {
  return api.get(`/systems/${systemId}/extractions/metadata`, { params, signal }).then((response) => response.data)
}

export function fetchExtractionRows(systemId, params, signal) {
  return api.get(`/systems/${systemId}/extractions/rows`, { params, signal }).then((response) => response.data)
}

export function fetchTopologyImage(systemId, runId, imageId, signal) {
  return api.get(`/systems/${systemId}/runs/${runId}/extractions/topology/${encodeURIComponent(imageId)}`, {
    responseType: 'blob', signal,
  }).then((response) => response.data)
}

export function fetchAssetSummary(systemId, params = {}, signal) {
  return api.get(`/systems/${systemId}/extractions/assets-summary`, { params, signal }).then((response) => response.data)
}

// 监控命令参考：按审核轮次已提取的标准清单生成双 Shell 命令参考。
export function fetchSystemMonitorCommands(systemId, params = {}, signal) {
  return api.get(`/systems/${systemId}/monitor-commands`, { params, signal }).then((response) => response.data)
}

// 监控命令参考 Excel：供人工阅读复核，不是监控平台导入文件。
export function downloadMonitorCommandsXlsx(systemId, params = {}) {
  return api.get(`/systems/${systemId}/monitor-commands.xlsx`, {
    params,
    responseType: 'blob',
    timeout: 300000,
  }).then((response) => ({
    blob: response.data,
    filename: parseDownloadFilename(
      response.headers?.['content-disposition'],
      `system-${systemId}-monitor-commands.xlsx`,
    ),
  }))
}

// 材料提取信息 Excel：概览加各来源工作簿/Sheet，保留原字段与原值。
export function downloadSystemExtractionsXlsx(systemId, params = {}) {
  return api.get(`/systems/${systemId}/extractions.xlsx`, {
    params,
    responseType: 'blob',
    timeout: 300000,
  }).then((response) => ({
    blob: response.data,
    filename: parseDownloadFilename(
      response.headers?.['content-disposition'],
      `system-${systemId}-extractions.xlsx`,
    ),
  }))
}

export function retryAssetSummary(systemId, runId) {
  return api.post(`/systems/${systemId}/runs/${runId}/extractions/assets-summary/retry`).then((response) => response.data)
}

// ---- 正式资产台账修改历史（docs/asset-ledger-integration.md §5.4） ----
// FastAPI 的 list 查询参数要求重复同名参数（source_type=api&source_type=direct）。
// Axios 默认会序列化成 source_type[]=api，后端只会当作未知参数忽略，因此这里单独指定
// indexes: null；不要改全局拦截器，其他接口仍按各自约定序列化。
export function fetchAssetLedgerHistory(systemId, params = {}, signal) {
  return api.get('/asset-ledger/history', {
    params: { system_id: systemId, ...params },
    paramsSerializer: { indexes: null },
    signal,
  }).then((response) => response.data)
}

// 清单目录按材料域区分；B/M/S 共用一套，S-OS 一套。调用方按域缓存即可。
export function fetchAssetLedgerTableCatalog(domain, signal) {
  return api.get('/asset-ledger/table-catalog', { params: { domain }, signal }).then((response) => response.data)
}

export function downloadReviewRunPdf(runId) {
  return downloadReviewRunFile(runId, 'pdf')
}

export function downloadReviewRunXlsx(runId) {
  return downloadReviewRunFile(runId, 'xlsx')
}

// 纳管材料模板：列表只返回服务端实际存在的模板文件。
export function fetchMaterialTemplates() {
  return api.get('/material-templates').then((response) => response.data)
}

export function downloadMaterialTemplate(templateId) {
  return api.get(`/material-templates/${templateId}/download`, {
    responseType: 'blob',
    timeout: 300000,
  }).then((response) => ({
    blob: response.data,
    filename: parseDownloadFilename(
      response.headers?.['content-disposition'],
      `${templateId}.zip`,
    ),
  }))
}

function downloadReviewRunFile(runId, extension) {
  return api.get(`/review-runs/${runId}/report.${extension}`, {
    responseType: 'blob',
    timeout: 300000,
  }).then((response) => ({
    blob: response.data,
    filename: parseDownloadFilename(
      response.headers?.['content-disposition'],
      `review-run-${runId}-report.${extension}`,
    ),
  }))
}

function parseDownloadFilename(contentDisposition, fallback) {
  if (!contentDisposition) return fallback

  const encodedMatch = contentDisposition.match(/filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i)
  if (encodedMatch) {
    const encoded = encodedMatch[1].trim().replace(/^"|"$/g, '')
    try {
      return decodeURIComponent(encoded)
    } catch (_error) {
      // Continue to the ASCII filename when the UTF-8 value is malformed.
    }
  }

  const plainMatch = contentDisposition.match(/filename\s*=\s*(?:"([^"]+)"|([^;]+))/i)
  return (plainMatch?.[1] || plainMatch?.[2] || fallback).trim()
}
