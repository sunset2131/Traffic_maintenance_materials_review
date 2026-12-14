// 会话与鉴权错误的归一化。页面只信任后端会话接口返回的身份，
// 不从网址、URL 参数或本地存储里读取用户名/显示名。

export const GOC_ENTRY_HINT = '请从 GOC 菜单重新进入本平台。'
// 上传请求被 409 UPLOAD_SESSION_CHANGED 拒绝时，复用登录门禁已有的会话监听立刻重查会话；
// 这里只发同标签页事件，不重试上传、不携带标签或用户信息。
export const AUTH_SESSION_REFRESH_EVENT = 'smc-auth-session-refresh'

export function requestAuthSessionRefresh() {
  if (typeof window === 'undefined') return false
  try {
    window.dispatchEvent(new Event(AUTH_SESSION_REFRESH_EVENT))
    return true
  } catch (_error) {
    return false
  }
}

// 换登时同名账号已绑定另一个 GOC 身份：不自动重试，也不展示对方资料，只请现场核实。
export const IDENTITY_CONFLICT_MESSAGE = '登录身份与平台已有账号不一致，本次登录未完成。请联系现场管理员核实账号后，再从 GOC 菜单重新进入本平台。'
export const BLOCKED_ENTRY_MESSAGE = `检测到重复或空的登录凭证，已清除并结束当前平台会话。${GOC_ENTRY_HINT}`
// 地址栏清理失败时凭证仍可能留在网址里，不能再拿它换登，也不能假装已经清理干净。
export const ENTRY_CLEANUP_FAILED_MESSAGE = `浏览器未能清除地址栏中的登录凭证，已停止本次登录并结束当前平台会话。请关闭本页后从 GOC 菜单重新进入本平台。`

function cleanText(value) {
  return typeof value === 'string' ? value.trim() : ''
}

function safeServerMessage(value) {
  const message = cleanText(value)
  if (!message) return ''
  // 服务端文案只作为兜底展示；过长或疑似回显的正文不直接塞给用户。
  if (message.length > 160) return ''
  return message
}

function detailOf(error) {
  const detail = error?.response?.data?.detail
  return detail && typeof detail === 'object' && !Array.isArray(detail) ? detail : null
}

export function isCanceledRequest(error) {
  return error?.code === 'ERR_CANCELED'
    || error?.name === 'CanceledError'
    || error?.name === 'AbortError'
}

export function normalizeSession(payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('Invalid session response')
  }
  if (payload.state === 'anonymous') {
    return {
      state: 'anonymous',
      username: '',
      displayName: '',
      userId: null,
      identityKey: '',
    }
  }
  if (payload.state !== 'authenticated') throw new Error('Invalid session state')

  const username = cleanText(payload.username)
  if (!username) throw new Error('Invalid session username')
  const displayName = cleanText(payload.display_name) || username
  const rawUserId = payload.user_id
  if (rawUserId !== null && rawUserId !== undefined && rawUserId !== ''
    && typeof rawUserId !== 'string' && typeof rawUserId !== 'number') {
    throw new Error('Invalid session user id')
  }
  if (typeof rawUserId === 'number' && !Number.isFinite(rawUserId)) {
    throw new Error('Invalid session user id')
  }
  const userId = rawUserId === null || rawUserId === undefined || rawUserId === ''
    ? null
    : String(rawUserId).trim() || null
  return {
    state: 'authenticated',
    username,
    displayName,
    userId,
    identityKey: `${userId ?? ''}\u0000${username}`,
  }
}

export function authErrorInfo(error, { action = 'session' } = {}) {
  const status = error?.response?.status ?? null
  const detail = detailOf(error)
  const code = typeof detail?.code === 'string' ? detail.code : null
  const serverMessage = safeServerMessage(detail?.message)
  const base = { status, code }

  if (action === 'logout') {
    if (status === 401) {
      return { ...base, message: '登录已失效，已退出本平台。' }
    }
    if (status === 403) {
      // 403 通常是来源/同源校验未通过，服务端会话可能仍然有效，不能对用户说已经退出。
      return { ...base, message: '退出未完成：请求被当前入口拒绝，请稍后重试，或从 GOC 菜单重新进入后再试。' }
    }
    if (status === 429) {
      return { ...base, message: '退出请求过于频繁，请稍后重试。' }
    }
    if (status !== null && status >= 500) {
      return { ...base, message: '退出服务暂不可用，请稍后重试。' }
    }
    if (!error?.response) {
      return { ...base, message: '无法连接服务器，退出未完成，请检查网络后重试。' }
    }
    return { ...base, message: '退出失败，请稍后重试。' }
  }

  if (code === 'GOC_IDENTITY_CONFLICT' || status === 409) {
    // 冲突不是网络故障，重试同一个 token 只会重复失败；这里也不回显任何上游账号信息。
    return { ...base, message: IDENTITY_CONFLICT_MESSAGE }
  }
  if (code === 'GOC_TOKEN_INVALID' || code === 'CLIENT_UNAUTHORIZED' || status === 401) {
    return {
      ...base,
      message: `登录凭证已失效或来源不明，${GOC_ENTRY_HINT}`,
    }
  }
  if (status === 400 || status === 413 || status === 415 || status === 422
    || code === 'AUTH_INVALID_INPUT' || code === 'INVALID_REQUEST') {
    return { ...base, message: `登录请求未通过校验，${GOC_ENTRY_HINT}` }
  }
  if (status === 429) {
    return { ...base, message: `登录请求过于频繁，请稍后再从 GOC 菜单重试。` }
  }
  if (status !== null && status >= 500) {
    return {
      ...base,
      message: `GOC 登录服务暂不可用，请稍后重试，或${GOC_ENTRY_HINT}`,
    }
  }
  if (!error?.response) {
    if (/^Invalid session/.test(String(error?.message || ''))) {
      return { ...base, message: `登录服务返回的会话信息无效，${GOC_ENTRY_HINT}` }
    }
    if (['ECONNABORTED', 'ETIMEDOUT'].includes(error?.code)) {
      return { ...base, message: `登录服务响应超时，${GOC_ENTRY_HINT}` }
    }
    return { ...base, message: `无法连接登录服务，请检查网络后${GOC_ENTRY_HINT}` }
  }
  return {
    ...base,
    message: serverMessage || `登录未完成，${GOC_ENTRY_HINT}`,
  }
}

export function authErrorMessage(error, options) {
  return authErrorInfo(error, options).message
}
