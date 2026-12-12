// 平台统一挂在 /smc/ 下，接口统一走同源 /smc_api。
// 生产由反向代理把 /smc_api 转到内部 /api，开发由 Vite 代理完成同样的转换。
export const BASE_URL = '/smc/'
export const BASE_PATH = BASE_URL.replace(/\/+$/, '')
export const API_BASE = '/smc_api'

export function withBase(path = '') {
  const value = String(path || '')
  if (!value || value === '/') return `${BASE_PATH}/`
  if (value === BASE_PATH || value.startsWith(`${BASE_PATH}/`)) return value
  if (value.startsWith('/')) return `${BASE_PATH}${value}`
  return `${BASE_PATH}/${value}`
}

export function stripBase(pathname = '') {
  const value = String(pathname || '')
  if (value === BASE_PATH) return '/'
  if (value.startsWith(`${BASE_PATH}/`)) return value.slice(BASE_PATH.length)
  return value
}

export function isSettingsPath(pathname = '') {
  const path = stripBase(pathname)
  return path === '/settings' || path === '/settings/'
}
