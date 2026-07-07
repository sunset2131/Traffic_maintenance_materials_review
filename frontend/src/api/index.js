import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 180000,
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

export async function uploadPipelineZip(file) {
  const formData = new FormData()
  formData.append('file', file)
  const response = await api.post('/test/pipeline', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return response.data
}
