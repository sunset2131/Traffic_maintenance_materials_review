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

export function fetchSystems() {
  return api.get('/systems').then((response) => response.data)
}

export function fetchSystemRuns(systemId) {
  return api.get(`/systems/${systemId}/runs`).then((response) => response.data)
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

export function fetchReviewRunRaw(runId) {
  return api.get(`/review-runs/${runId}/raw`).then((response) => response.data)
}

export function fetchRunNotifications(runId) {
  return api.get(`/review-runs/${runId}/notifications`).then((response) => response.data)
}

export function downloadReviewRunPdf(runId) {
  return api.get(`/review-runs/${runId}/report.pdf`, {
    responseType: 'blob',
  }).then((response) => response.data)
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
export const regenerateHandoverDraft = (draftId, payload) => api.post(`/handover-email-drafts/${draftId}/regenerate`, payload).then(r => r.data)
export const copyHandoverDraft = (draftId, payload) => api.post(`/handover-email-drafts/${draftId}/copy`, payload).then(r => r.data)
export const abandonHandoverDraft = (draftId, payload) => api.post(`/handover-email-drafts/${draftId}/abandon`, payload).then(r => r.data)
export const sendHandoverTest = (draftId, payload) => api.post(`/handover-email-drafts/${draftId}/deliveries/test`, payload).then(r => r.data)
export const sendHandoverFormal = (draftId, payload) => api.post(`/handover-email-drafts/${draftId}/deliveries/formal`, payload).then(r => r.data)
export const fetchHandoverDeliveries = (draftId) => api.get(`/handover-email-drafts/${draftId}/deliveries`).then(r => r.data)
export const fetchHandoverDelivery = (deliveryId) => api.get(`/handover-email-deliveries/${deliveryId}`).then(r => r.data)
export const retryHandoverDelivery = (deliveryId, payload) => api.post(`/handover-email-deliveries/${deliveryId}/retry`, payload).then(r => r.data)
export const resendHandoverRevised = (deliveryId, payload) => api.post(`/handover-email-deliveries/${deliveryId}/resend-revised`, payload).then(r => r.data)
export const resolveHandoverPending = (deliveryId, payload) => api.post(`/handover-email-deliveries/${deliveryId}/resolve-pending`, payload).then(r => r.data)
