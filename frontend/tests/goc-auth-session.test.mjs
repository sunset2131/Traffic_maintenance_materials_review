// GOC session normalization and user-facing error mapping.
//
// Rules covered:
// - Only authenticated/anonymous sessions are trusted; malformed identities fail closed.
// - display_name falls back to username, user_id is normalized without becoming a boolean.
// - Identity keys change when either user_id or username changes (App remount trigger).
// - GOC_TOKEN_INVALID / 400 / 429 / 5xx / network failures map to explicit re-entry messages.
// - Logout failures (403 origin checks included) never read as a completed logout; only a
//   clear 401 does.
// - An entry token that could not be removed from the address bar has its own blocked message.
//
// Run: node --test frontend/tests/goc-auth-session.test.mjs

import assert from 'node:assert/strict'
import {
  BLOCKED_ENTRY_MESSAGE,
  ENTRY_CLEANUP_FAILED_MESSAGE,
  GOC_ENTRY_HINT,
  IDENTITY_CONFLICT_MESSAGE,
  authErrorInfo,
  authErrorMessage,
  isCanceledRequest,
  normalizeSession,
} from '../src/auth/authSession.js'

const error = (status, detail, extra = {}) => ({ response: { status, data: { detail } }, ...extra })

// --- session normalization ---------------------------------------------------------------
assert.deepEqual(
  normalizeSession({ state: 'authenticated', username: 'zhangsan', display_name: '张三', user_id: 42 }),
  {
    state: 'authenticated',
    username: 'zhangsan',
    displayName: '张三',
    userId: '42',
    identityKey: '42\u0000zhangsan',
  },
  'authenticated identity must be normalized from the server response',
)
assert.equal(
  normalizeSession({ state: 'authenticated', username: 'lisi', user_id: null }).displayName,
  'lisi',
  'display_name must fall back to username',
)
assert.equal(
  normalizeSession({ state: 'authenticated', username: 'lisi', display_name: '  ', user_id: ' u-1 ' }).userId,
  'u-1',
  'string user_id must be trimmed',
)
assert.deepEqual(normalizeSession({ state: 'anonymous' }), {
  state: 'anonymous', username: '', displayName: '', userId: null, identityKey: '',
}, 'anonymous session must clear identity')
assert.notEqual(
  normalizeSession({ state: 'authenticated', username: 'a', user_id: '1' }).identityKey,
  normalizeSession({ state: 'authenticated', username: 'a', user_id: '2' }).identityKey,
  'changing user_id must change the identity key',
)
assert.notEqual(
  normalizeSession({ state: 'authenticated', username: 'a', user_id: '1' }).identityKey,
  normalizeSession({ state: 'authenticated', username: 'b', user_id: '1' }).identityKey,
  'changing username must change the identity key',
)
assert.throws(() => normalizeSession(null), /Invalid session response/, 'null session must fail closed')
assert.throws(() => normalizeSession({ state: 'checking' }), /Invalid session state/, 'unknown state must fail closed')
assert.throws(() => normalizeSession({ state: 'authenticated', username: ' ' }), /Invalid session username/, 'missing username must fail closed')
assert.throws(
  () => normalizeSession({ state: 'authenticated', username: 'a', user_id: { id: 1 } }),
  /Invalid session user id/,
  'non-scalar user id must fail closed',
)
assert.throws(
  () => normalizeSession({ state: 'authenticated', username: 'a', user_id: Number.NaN }),
  /Invalid session user id/,
  'non-finite user id must fail closed',
)

// --- error mapping -----------------------------------------------------------------------
const invalid = authErrorInfo(error(401, { code: 'GOC_TOKEN_INVALID', message: 'raw upstream detail' }))
assert.equal(invalid.status, 401, 'status must be preserved for callers')
assert.equal(invalid.code, 'GOC_TOKEN_INVALID', 'code must be preserved for callers')
assert(invalid.message.includes(GOC_ENTRY_HINT), 'invalid token must point back to the GOC menu')
assert(authErrorMessage(error(401, { code: 'GOC_TOKEN_INVALID' })).includes('GOC 菜单'), '401 must mention GOC menu')

assert(authErrorMessage(error(400, { code: 'INVALID_REQUEST' })).includes('校验'), '400 must explain invalid input')
assert(authErrorMessage(error(400, { code: 'AUTH_INVALID_INPUT' })).includes('校验'), 'gateway input code must explain invalid input')
assert(authErrorMessage(error(413, { code: 'AUTH_INVALID_INPUT' })).includes('校验'), '413 must explain invalid input')
assert(authErrorMessage(error(415, { code: 'AUTH_INVALID_INPUT' })).includes('校验'), '415 must explain invalid input')
assert(authErrorMessage(error(422, {})).includes('校验'), '422 must explain invalid input')
assert(authErrorMessage(error(429, { code: 'RATE_LIMITED' })).includes('频繁'), '429 must explain rate limiting')
for (const status of [500, 502, 503, 504]) {
  assert(
    authErrorMessage(error(status, { code: 'GOC_UNAVAILABLE' })).includes('暂不可用'),
    `${status} must be presented as a temporary login-service failure`,
  )
}
assert(authErrorMessage({}).includes('无法连接'), 'network failure must explain connectivity')
assert(
  authErrorMessage({ message: 'Invalid session response' }).includes('会话信息无效'),
  'malformed session payloads must be reported as invalid rather than as a network failure',
)
assert(authErrorMessage({ code: 'ECONNABORTED' }).includes('超时'), 'timeout must be explicit')
assert(
  authErrorMessage(error(418, { message: '服务端补充说明' })) === '服务端补充说明',
  'a safe server message may be used as the fallback',
)
assert(
  authErrorMessage(error(418, { message: 'x'.repeat(200) })).includes(GOC_ENTRY_HINT),
  'over-long server messages must not be rendered',
)
assert(authErrorMessage(error(500, {}), { action: 'logout' }).includes('退出'), 'logout failure has its own message')

// --- logout failures never claim success ------------------------------------------------
// A 403 on logout is usually a failed origin/same-site check: the server session may still
// exist, so the user must be told to retry instead of believing they signed out.
const logout403 = authErrorMessage(error(403, {}), { action: 'logout' })
assert(logout403.includes('拒绝'), 'a 403 logout must not look like a successful logout')
assert(logout403.includes('重试'), 'a 403 logout must invite a retry')
assert.equal(/退出成功|已退出|已退出本平台/.test(logout403), false, 'a 403 logout must not claim the user is signed out')
assert(
  authErrorMessage(error(401, {}), { action: 'logout' }).includes('已退出'),
  'only an explicit 401 may be presented as a completed logout',
)
for (const [status, detail] of [[429, {}], [500, {}], [503, { code: 'GOC_UNAVAILABLE' }], [null, {}]]) {
  const failure = status === null
    ? authErrorMessage({ code: 'ECONNABORTED' }, { action: 'logout' })
    : authErrorMessage(error(status, detail), { action: 'logout' })
  assert(failure.includes('重试'), `logout failure ${status ?? 'network'} must ask for a retry`)
}

assert.equal(BLOCKED_ENTRY_MESSAGE.includes(GOC_ENTRY_HINT), true, 'blocked-entry message must point to the GOC menu')
assert.equal(BLOCKED_ENTRY_MESSAGE.includes('重复或空'), true, 'blocked-entry message must explain the cause')
assert.equal(
  ENTRY_CLEANUP_FAILED_MESSAGE.includes('关闭本页'),
  true,
  'an uncleaned entry token must tell the user to close the page',
)
assert.equal(
  ENTRY_CLEANUP_FAILED_MESSAGE.includes('清除'),
  true,
  'the cleanup-failure message must say the address bar could not be cleaned',
)

// --- cancellation ------------------------------------------------------------------------
assert.equal(isCanceledRequest({ code: 'ERR_CANCELED' }), true, 'axios cancellation must be recognized')
assert.equal(isCanceledRequest({ name: 'CanceledError' }), true, 'CanceledError must be recognized')
assert.equal(isCanceledRequest({ name: 'AbortError' }), true, 'AbortError must be recognized')
assert.equal(isCanceledRequest(error(401, {})), false, 'real failures must not be treated as cancellation')

// --- identity conflict (409) ---------------------------------------------------------------
// Re-entering with the same token would fail again, and the API must never route a conflict
// through a generic retry message; the user is asked to verify the account on site.
const conflict = authErrorInfo(error(409, { code: 'GOC_IDENTITY_CONFLICT', message: 'raw upstream detail' }))
assert.equal(conflict.status, 409, 'a conflict keeps its HTTP status for the gate')
assert.equal(conflict.code, 'GOC_IDENTITY_CONFLICT', 'a conflict keeps its code for the gate')
assert.equal(conflict.message, IDENTITY_CONFLICT_MESSAGE, 'a conflict uses the dedicated message')
assert(IDENTITY_CONFLICT_MESSAGE.includes('核实'), 'the conflict message points at on-site verification')
assert.equal(/频繁|超时|网络/.test(IDENTITY_CONFLICT_MESSAGE), false, 'a conflict is not dressed up as a transient failure')
assert.equal(
  authErrorMessage(error(409, {})),
  IDENTITY_CONFLICT_MESSAGE,
  'a bare 409 is still treated as an identity conflict rather than a retryable error',
)

console.log('goc auth session: identity normalization, 409 mapping and error handling passed')
