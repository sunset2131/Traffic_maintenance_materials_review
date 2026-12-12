// GOC 入口凭证只在内存中短暂停留：
// - 页面脚本执行后、任何业务请求发出前，从网址里取走 snc-token / snc_token；
// - 立即用 history.replaceState 清除凭证参数与 isAddShsncToken，保留其余 query 和 hash；
// - 地址栏清理失败时绝不把真实 token 交给后续流程：按“受阻 + 空串撤旧”处理，
//   并提示用户关闭本页重新进入，避免凭证继续留在地址栏或内存里被使用；
// - token 不写入 localStorage / sessionStorage / Cookie / window.name，也不打印。
const TOKEN_PARAM_NAMES = ['snc-token', 'snc_token']
const AUTH_PARAM_NAMES = new Set([...TOKEN_PARAM_NAMES, 'isAddShsncToken'].map((name) => name.toLowerCase()))

let pendingEntry = null

function safeDecode(value) {
  try {
    return decodeURIComponent(String(value).replace(/\+/g, ' '))
  } catch {
    return String(value)
  }
}

function rawSearch(search) {
  return String(search || '').replace(/^\?/, '')
}

function authParamName(value) {
  return safeDecode(value).toLowerCase()
}

export function hasAuthParams(search = '') {
  const raw = rawSearch(search)
  if (!raw) return false
  return raw.split('&').some((pair) => AUTH_PARAM_NAMES.has(authParamName(pair.split('=')[0])))
}

export function stripAuthParams(search = '') {
  const raw = rawSearch(search)
  if (!raw) return ''
  const kept = raw
    .split('&')
    .filter((pair) => pair && !AUTH_PARAM_NAMES.has(authParamName(pair.split('=')[0])))
  return kept.length ? `?${kept.join('&')}` : ''
}

export function parseEntryToken(search = '') {
  const dashed = []
  const underscored = []
  for (const [key, value] of new URLSearchParams(search).entries()) {
    const name = key.toLowerCase()
    if (name === 'snc-token') dashed.push(value)
    else if (name === 'snc_token') underscored.push(value)
  }
  const present = dashed.length + underscored.length > 0
  // 同名重复或两个别名同时出现都视为来源不明，不能猜一个继续登录。
  const ambiguous = dashed.length > 1 || underscored.length > 1 || (dashed.length > 0 && underscored.length > 0)
  const raw = dashed[0] ?? underscored[0] ?? ''
  const empty = present && !ambiguous && !raw.trim()
  return {
    present,
    ambiguous,
    empty,
    token: !present || ambiguous || empty ? '' : raw,
  }
}

// 只做地址栏清理。返回 false 表示凭证参数可能仍留在地址栏：浏览器可能缺少
// history API、replaceState 抛错（频率/来源/长度限制）或调用后没有生效。
function clearAuthParams(loc, history, target) {
  const hist = history || (typeof window !== 'undefined' ? window.history : null)
  try {
    if (!hist || typeof hist.replaceState !== 'function') return false
    hist.replaceState(hist.state, '', target)
  } catch {
    return false
  }
  return !hasAuthParams(loc.search || '')
}

function readEntry({ location, history } = {}) {
  const loc = location || (typeof window !== 'undefined' ? window.location : null)
  if (!loc) return null
  const search = loc.search || ''
  if (!hasAuthParams(search)) return null

  const parsed = parseEntryToken(search)
  const target = `${loc.pathname || '/'}${stripAuthParams(search)}${loc.hash || ''}`
  if (!clearAuthParams(loc, history, target) && parsed.present) {
    // 清理失败：真实 token 既不返回也不缓存，调用方只能用空串结束旧会话并停在受阻态。
    return { present: true, ambiguous: false, empty: true, cleanupFailed: true, token: '' }
  }
  return { ...parsed, cleanupFailed: false }
}

export function captureEntryToken(options) {
  const entry = readEntry(options)
  pendingEntry = entry
  return entry
}

// 取走且只取走一次，避免恢复流程和重试流程各自重复换登。
export function takeEntryToken() {
  const entry = pendingEntry
  pendingEntry = null
  return entry
}

// BFCache 返回、同页跳转时重新检查网址。扫描结果直接交给调用方使用，
// 不留在模块状态里等待下一次读取，避免未消费的 token 长期驻留内存。
export function rescanEntryToken() {
  pendingEntry = null
  return readEntry()
}

// 内部使用：入口页不允许把带凭证的地址通过 Referer 泄漏出去。
function ensureNoReferrer() {
  if (typeof document === 'undefined') return
  let meta = document.querySelector('meta[name="referrer"]')
  if (!meta) {
    meta = document.createElement('meta')
    meta.setAttribute('name', 'referrer')
    document.head?.prepend(meta)
  }
  meta.setAttribute('content', 'no-referrer')
}

if (typeof window !== 'undefined') {
  captureEntryToken()
  if (typeof document !== 'undefined') ensureNoReferrer()
}
