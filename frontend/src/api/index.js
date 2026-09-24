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

export function fetchRunNotifications(runId) {
  return api.get(`/review-runs/${runId}/notifications`).then((response) => response.data)
}

export function downloadReviewRunPdf(runId) {
  return downloadReviewRunFile(runId, 'pdf')
}

export function downloadReviewRunXlsx(runId) {
  return downloadReviewRunFile(runId, 'xlsx')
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

export const fetchHandoverProfile = (runId) => api.get(`/review-runs/${runId}/system-information-profile`).then(r => r.data)
export const generateHandoverProfile = (runId, retry = false) => api.post(`/review-runs/${runId}/system-information-profile/generate`, { retry_failed_or_partial: retry }).then(r => r.data)
export const fetchHandoverTemplates = () => api.get('/handover-email/templates').then(r => r.data)
export const createHandoverDraft = (runId, payload) => api.post(`/review-runs/${runId}/handover-email/drafts`, payload).then(r => r.data)
export const fetchHandoverDraft = (draftId) => api.get(`/handover-email-drafts/${draftId}`).then(r => r.data)
export const saveHandoverDraft = (draftId, payload) => api.put(`/handover-email-drafts/${draftId}`, payload).then(r => r.data)
export const saveHandoverRecipients = (draftId, payload) => api.put(`/handover-email-drafts/${draftId}/recipients`, payload).then(r => r.data)
export const previewRecipientImport = (draftId, revision, file) => {
  const data = new FormData()
  data.append('expected_revision', revision)
  data.append('file', file)
  return api.post(`/handover-email-drafts/${draftId}/recipients/import-preview`, data).then(r => r.data)
}
export const applyRecipientImport = (draftId, payload) => api.post(`/handover-email-drafts/${draftId}/recipients/import-apply`, payload).then(r => r.data)
export const downloadRecipientTemplate = () => api.get('/handover-email/recipient-import-template.xlsx', { responseType: 'blob' }).then(r => r.data)
export const uploadHandoverAttachment = (draftId, revision, file) => {
  const data = new FormData()
  data.append('expected_revision', revision)
  data.append('file', file)
  return api.post(`/handover-email-drafts/${draftId}/attachments/upload`, data).then(r => r.data)
}
export const attachReviewPdf = (draftId, revision) => api.post(`/handover-email-drafts/${draftId}/attachments/review-pdf`, { expected_revision: revision }).then(r => r.data)
export const deleteHandoverAttachment = (draftId, attachmentId, revision) => api.delete(`/handover-email-drafts/${draftId}/attachments/${attachmentId}`, { params: { expected_revision: revision } }).then(r => r.data)
export const importInlineImage = (draftId, payload) => api.post(`/handover-email-drafts/${draftId}/inline-images/import`, payload).then(r => r.data)
export const sendHandoverTest = (draftId, payload) => api.post(`/handover-email-drafts/${draftId}/deliveries/test`, payload).then(r => r.data)
export const sendHandoverFormal = (draftId, payload) => api.post(`/handover-email-drafts/${draftId}/deliveries/formal`, payload).then(r => r.data)
export const fetchHandoverDeliveries = (draftId) => api.get(`/handover-email-drafts/${draftId}/deliveries`).then(r => r.data)
export const fetchSystemHandoverDeliveries = (systemId, params = {}) => api.get(`/systems/${systemId}/handover-email-deliveries`, { params }).then(r => r.data)
export const fetchHandoverDelivery = (deliveryId) => api.get(`/handover-email-deliveries/${deliveryId}`).then(r => r.data)
export const resolveHandoverPending = (deliveryId, payload) => api.post(`/handover-email-deliveries/${deliveryId}/resolve-pending`, payload).then(r => r.data)
