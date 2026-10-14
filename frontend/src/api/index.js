import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  // AI 审核耗时取决于材料数量和模型响应速度，不在浏览器端中断请求。
  timeout: 0,
})

api.interceptors.request.use((config) => {
  if (['post', 'put', 'patch', 'delete'].includes(config.method?.toLowerCase())) {
    config.headers['X-Handover-Request'] = '1'
  }
  return config
})

/**
 * 上传 ZIP 文件并获取审核报告
 * @param {File} file - ZIP 文件对象
 * @returns {Promise<Object>} 审核报告 JSON
 */
export function uploadZip(file) {
  const formData = new FormData()
  formData.append('file', file)
  return api.post('/review', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }).then((response) => response.data)
}

export function uploadFullReview(file, contacts = []) {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('contacts_json', JSON.stringify(contacts))
  return api.post('/review/full', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }).then((response) => response.data)
}

export function reviewExistingSystemFull(systemId, file) {
  const formData = new FormData()
  formData.append('file', file)
  return api.post(`/systems/${systemId}/review/full`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }).then((response) => response.data)
}

export function recheckSystem(systemId, file) {
  const formData = new FormData()
  formData.append('file', file)
  return api.post(`/systems/${systemId}/recheck`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }).then((response) => response.data)
}

export function forcePassSystem(systemId) {
  return api.post(`/systems/${systemId}/force-pass`).then((response) => response.data)
}

export function fetchSystems() {
  return api.get('/systems').then((response) => response.data)
}

export function fetchSystemRuns(systemId) {
  return api.get(`/systems/${systemId}/runs`).then((response) => response.data)
}

export function fetchReviewTask(taskId) {
  return api.get(`/review-tasks/${taskId}`).then((response) => response.data)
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

export function fetchSystemContacts(systemId) {
  return api.get(`/systems/${systemId}/contacts`).then((response) => response.data)
}

export function saveSystemContacts(systemId, contacts) {
  return api.put(`/systems/${systemId}/contacts`, {
    contacts,
  }).then((response) => response.data)
}

export function fetchReviewRun(runId) {
  return api.get(`/review-runs/${runId}`).then((response) => response.data)
}

export function fetchItemEvidence(runId, itemId) {
  return api.get(`/review-runs/${runId}/items/${itemId}/evidence`).then((response) => response.data)
}

export function fetchEvidencePreview(runId, itemId, evidenceId) {
  return api.get(`/review-runs/${runId}/items/${itemId}/evidence/${encodeURIComponent(evidenceId)}/preview.pdf`, {
    responseType: 'blob',
  }).then((response) => ({
    blob: response.data,
    status: response.headers?.['x-evidence-preview-status'] || 'ready',
    matches: (response.headers?.['x-evidence-matches'] || '')
      .split(',')
      .map((entry) => entry.split(':').map(Number))
      .filter((entry) => entry.length === 3 && Number.isInteger(entry[0]) && entry[0] > 0 && entry.every(Number.isFinite))
      .map(([page, x, y]) => ({ page, x, y })),
  }))
}

export function fetchReviewRunRaw(runId) {
  return api.get(`/review-runs/${runId}/raw`).then((response) => response.data)
}

// 交维进度里程碑：全局时间线、系统时间线与说明重试。
// params 支持 limit、offset 以及 processing_status / status / summary_status 三类过滤。
export function fetchMilestones(params = {}) {
  return api.get('/milestones', { params }).then((response) => response.data)
}

export function fetchSystemMilestones(systemId, params = {}) {
  return api.get(`/systems/${systemId}/milestones`, { params }).then((response) => response.data)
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
    role: payload.role || '',
    phone: payload.phone || '',
    enabled: payload.enabled !== false,
  }
  return api.post('/address-book/contacts', data).then((response) => response.data)
}

export function updateAddressBookContact(contactId, payload) {
  const data = {
    name: payload.name || '',
    email: payload.email || '',
    role: payload.role || '',
    phone: payload.phone || '',
    enabled: payload.enabled !== false,
  }
  return api.put(`/address-book/contacts/${contactId}`, data).then((response) => response.data)
}

export function deleteAddressBookContact(contactId) {
  return api.delete(`/address-book/contacts/${contactId}`).then((response) => response.data)
}

// 标准清单信息提取
export function fetchSystemExtractions(systemId, runId = null) {
  const params = {}
  if (runId) params.run_id = runId
  return api.get(`/systems/${systemId}/extractions`, { params }).then((response) => response.data)
}

// 监控命令参考：按审核轮次已提取的标准清单生成双 Shell 命令参考。
export function fetchSystemMonitorCommands(systemId, runId = null) {
  const params = {}
  if (runId) params.run_id = runId
  return api.get(`/systems/${systemId}/monitor-commands`, { params }).then((response) => response.data)
}

// 监控命令参考 Excel：供人工阅读复核，不是监控平台导入文件。
export function downloadMonitorCommandsXlsx(systemId, runId = null) {
  const params = {}
  if (runId) params.run_id = runId
  return api.get(`/systems/${systemId}/monitor-commands.xlsx`, {
    params,
    responseType: 'blob',
  }).then((response) => ({
    blob: response.data,
    filename: parseDownloadFilename(
      response.headers?.['content-disposition'],
      `system-${systemId}-monitor-commands.xlsx`,
    ),
  }))
}

// 材料提取信息 Excel：概览加各来源工作簿/Sheet，保留原字段与原值。
export function downloadSystemExtractionsXlsx(systemId, runId = null) {
  const params = {}
  if (runId) params.run_id = runId
  return api.get(`/systems/${systemId}/extractions.xlsx`, {
    params,
    responseType: 'blob',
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

export async function uploadPipelineZip(file) {
  const formData = new FormData()
  formData.append('file', file)
  const response = await api.post('/test/pipeline', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return response.data
}
