import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 120000,  // 审核可能较耗时，给 2 分钟超时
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
  })
}
