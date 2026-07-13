import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  // AI 审核耗时取决于材料数量和模型响应速度，不在浏览器端中断请求。
  timeout: 0,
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
