// GOC platform-auth API contract used by the frontend.
//
// Rules covered:
// - Every request goes to the same-origin /smc_api base, never the old /api.
// - POST /auth/goc carries the token only in the JSON body {snc_token}.
// - GET /auth/session bypasses caches; POST /auth/logout has no body.
// - Local password login/password-change helpers are gone.
// - Only a business 401 triggers session revalidation (403 and /auth/* do not).
//
// No backend is required: axios gets a fake in-memory adapter.
// Run: node --test frontend/tests/goc-auth-api.test.mjs

import assert from 'node:assert/strict'
import axios from 'axios'

const requests = []
let nextStatus = 200
let nextData = { state: 'anonymous' }

axios.defaults.adapter = async (config) => {
  requests.push({
    method: String(config.method || 'get').toLowerCase(),
    url: String(config.url || ''),
    baseURL: String(config.baseURL || ''),
    data: config.data,
    headers: config.headers || {},
    timeout: config.timeout,
    params: config.params,
  })
  const response = {
    data: nextData,
    status: nextStatus,
    statusText: nextStatus === 200 ? 'OK' : 'Error',
    headers: {},
    config,
  }
  // A custom adapter owns the HTTP settle step: reject non-2xx like the real adapter does.
  if (nextStatus < 200 || nextStatus >= 300) {
    throw new axios.AxiosError(
      `Request failed with status code ${nextStatus}`,
      'ERR_BAD_REQUEST',
      config,
      null,
      response,
    )
  }
  return response
}

const api = await import('../src/api/index.js')

assert.equal('loginAdmin' in api, false, 'local password login must be removed')
assert.equal('changeAdminPassword' in api, false, 'local password change must be removed')

// --- token exchange ----------------------------------------------------------------------
requests.length = 0
nextStatus = 200
nextData = { state: 'authenticated', username: 'zhangsan', display_name: '张三', user_id: 'u-1' }
const exchanged = await api.exchangeGocToken('secret-token')
assert.deepEqual(exchanged, nextData, 'exchange must return the session body')
assert.equal(requests.length, 1, 'exchange must issue one request')
const exchange = requests[0]
assert.equal(exchange.baseURL, '/smc_api', 'API base must be /smc_api')
assert.equal(exchange.url, '/auth/goc', 'exchange must target /auth/goc')
assert.equal(exchange.method, 'post', 'exchange must be POST')
assert.equal(exchange.params, undefined, 'token must never be sent as a query parameter')
assert.deepEqual(JSON.parse(exchange.data), { snc_token: 'secret-token' }, 'token must be sent only as snc_token in the body')
assert.equal(exchange.headers['X-Handover-Request'], '1', 'write requests keep the existing same-origin marker')

// The ambiguous/empty entry path deliberately exchanges an empty string so the backend revokes
// the previous platform session before rejecting the token.
requests.length = 0
nextStatus = 400
nextData = { detail: { code: 'AUTH_INVALID_INPUT', message: '登录参数无效。' } }
await assert.rejects(() => api.exchangeGocToken(''), /400/)
assert.deepEqual(JSON.parse(requests[0].data), { snc_token: '' }, 'empty entry must still reach /auth/goc as an empty snc_token')

// --- session read ------------------------------------------------------------------------
requests.length = 0
nextStatus = 200
nextData = { state: 'anonymous' }
const controller = new AbortController()
await api.fetchAuthSession(controller.signal)
assert.equal(requests.length, 1, 'session read must issue one request')
assert.equal(requests[0].url, '/auth/session', 'session must be read from /auth/session')
assert.equal(requests[0].method, 'get', 'session must be GET')
assert.equal(requests[0].timeout, 15000, 'session read must not hang forever')
assert.equal(requests[0].headers['Cache-Control'], 'no-cache', 'session read must bypass caches')
assert.equal(requests[0].headers.Pragma, 'no-cache', 'session read must bypass caches')
assert.equal(requests[0].params, undefined, 'session read must not scatter identity data in the query')

// --- logout ------------------------------------------------------------------------------
requests.length = 0
nextStatus = 200
nextData = { state: 'anonymous' }
const logout = await api.logoutPlatformSession(controller.signal)
assert.deepEqual(logout, { state: 'anonymous' }, 'logout must return the anonymous session')
assert.equal('logoutAdmin' in api, false, 'the old admin-logout name must be gone')
assert.equal(requests[0].url, '/auth/logout', 'logout must target /auth/logout')
assert.equal(requests[0].method, 'post', 'logout must be POST')
assert.equal(requests[0].data, undefined, 'logout must not send a body')

// --- business auth failure observation ---------------------------------------------------
let failures = 0
const eject = api.observeBusinessAuthFailure(() => { failures += 1 })

requests.length = 0
nextStatus = 401
nextData = { detail: { code: 'AUTH_REQUIRED', message: '请先登录。' } }
await assert.rejects(() => api.fetchSettings(), /401/)
assert.equal(failures, 1, 'a business 401 must ask the gate to revalidate')

requests.length = 0
nextStatus = 403
nextData = { detail: { code: 'AUTH_ORIGIN_FORBIDDEN', message: '来源不匹配。' } }
await assert.rejects(() => api.fetchSettings(), /403/)
assert.equal(failures, 1, 'a business 403 must not be treated as an expired session')

requests.length = 0
nextStatus = 401
nextData = { detail: { code: 'GOC_TOKEN_INVALID', message: 'invalid' } }
await assert.rejects(() => api.fetchAuthSession(), /401/)
assert.equal(failures, 1, 'auth endpoint failures are handled by the gate, not the business hook')
eject()

console.log('goc auth api: /smc_api paths, token body and failure hooks passed')
