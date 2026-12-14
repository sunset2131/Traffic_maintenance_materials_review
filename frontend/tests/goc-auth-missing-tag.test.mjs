// The login gate must not mount the workbench for an authenticated session whose
// X-Upload-Session-Tag is missing or invalid.
//
// Why: App.vue freezes the tag it receives at mount and uses it as the optional
// X-Expected-Upload-Session precondition for every /review-uploads request. If the proxy
// strips the header, a workbench mounted with an empty tag would send unprotected uploads,
// and because the gate's previous tag is then empty, restoring the header would not remount
// it. So the gate stays closed until a valid tag is observed again.
//
// Rules covered:
// - Authenticated + valid tag: mount; a page refresh (first observation, previous tag empty)
//   keeps a same-session upload record instead of clearing it.
// - Authenticated + missing/invalid tag: no workbench mount, local upload record cleared,
//   explicit "retry or check the proxy" message, state is neither authenticated nor anonymous
//   (this is not a logout).
// - Recovery is a plain session re-check: no new GOC token, no re-exchange loop, no server
//   logout/revocation, no cross-tab "login" broadcast. Repeated checks are idempotent.
// - Restoring the tag remounts a fresh workbench with a usable tag (even though the gate's
//   previous tag was empty), and uploads are protected again.
// - Switching accounts without a tag never restores the previous identity.
// - Anonymous sessions and the 409 GOC_IDENTITY_CONFLICT path are unchanged.
// - Source binding: the decisions above are executed from the real AuthGate.vue script.
//
// Run: node --test frontend/tests/goc-auth-missing-tag.test.mjs

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import axios from 'axios'
import { IDENTITY_CONFLICT_MESSAGE, authErrorInfo, normalizeSession } from '../src/auth/authSession.js'

const TAG_A = 'a'.repeat(32)
const TAG_B = '0123456789abcdef0123456789abcdef'
const STORAGE_KEY = 'handover.pendingUpload.v2'
const EXPECTED_HEADER = 'x-expected-upload-session'
const MISSING_TAG_MESSAGE = '登录服务未返回有效的上传会话标记，请重试或联系管理员检查代理配置。'

class MemoryStorage {
  constructor() { this.map = new Map() }
  get length() { return this.map.size }
  key(index) { return [...this.map.keys()][index] ?? null }
  getItem(key) { return this.map.has(key) ? this.map.get(key) : null }
  setItem(key, value) { this.map.set(key, String(value)) }
  removeItem(key) { this.map.delete(key) }
  clear() { this.map.clear() }
}

const storage = new MemoryStorage()
globalThis.window = { sessionStorage: storage }

const upload = await import('../src/lib/uploadSession.js')
const {
  normalizeUploadSessionTag, rememberUploadSession, readUploadSession,
  forgetUploadSession, shouldResetUploadSession,
} = upload

const source = readFileSync(new URL('../src/components/auth/AuthGate.vue', import.meta.url), 'utf8')

function sliceBetween(text, startMarker, endMarker) {
  const start = text.indexOf(startMarker)
  assert.ok(start >= 0, `source must contain ${startMarker}`)
  const end = text.indexOf(endMarker, start + startMarker.length)
  assert.ok(end > start, `source must contain ${endMarker} after ${startMarker}`)
  return text.slice(start, end)
}

function indexOrFail(text, marker, label) {
  const index = text.indexOf(marker)
  assert.ok(index >= 0, `${label} must contain ${marker}`)
  return index
}

// --- execute the real guard from AuthGate.vue ---------------------------------------------
// The region below is the component's own code: the message, the tag decision,
// clearIdentity and applySession. Refs are plain { value } objects so the component
// logic runs unchanged under node:test.
const gateRegion = sliceBetween(source, 'const UPLOAD_TAG_MISSING_STATE', 'function publishAuthChange(')

function createGate(initialState = 'checking') {
  const refs = {
    state: { value: initialState },
    identityKey: { value: '' },
    username: { value: '' },
    displayName: { value: '' },
    userId: { value: null },
    uploadTag: { value: '' },
    appKey: { value: 0 },
    errorMessage: { value: '' },
    notice: { value: '' },
  }
  const factory = new Function(
    'state', 'identityKey', 'username', 'displayName', 'userId', 'uploadTag', 'appKey',
    'errorMessage', 'notice',
    'normalizeUploadSessionTag', 'shouldResetUploadSession', 'forgetUploadSession',
    `${gateRegion}
return { applySession, clearIdentity, gateUploadTag, UPLOAD_TAG_MISSING_STATE, UPLOAD_TAG_MISSING_MESSAGE }`,
  )
  const gate = factory(
    refs.state, refs.identityKey, refs.username, refs.displayName, refs.userId, refs.uploadTag,
    refs.appKey, refs.errorMessage, refs.notice,
    normalizeUploadSessionTag, shouldResetUploadSession, forgetUploadSession,
  )
  return { refs, ...gate }
}

const authenticated = (username, userId = null) => normalizeSession({
  state: 'authenticated', username, display_name: username, user_id: userId,
})
const anonymous = () => normalizeSession({ state: 'anonymous' })

// --- 1) authenticated + valid tag: mount, and a refresh keeps the same-session record ----
storage.clear()
assert.equal(rememberUploadSession({ id: 'same-session' }, TAG_A), true)
let gate = createGate()
assert.equal(gate.applySession(authenticated('zhangsan'), TAG_A), true, 'a tagged session mounts')
assert.equal(gate.refs.state.value, 'authenticated')
assert.equal(gate.refs.uploadTag.value, TAG_A, 'the workbench receives the valid tag')
assert.equal(gate.refs.appKey.value, 1, 'the first mount uses a fresh workbench key')
assert.equal(gate.refs.errorMessage.value, '')
assert.equal(
  readUploadSession(TAG_A)?.id,
  'same-session',
  'the first observation of a valid tag must not clear a same-session upload',
)
assert.equal(
  shouldResetUploadSession('', TAG_A),
  false,
  'the page-refresh case (previous tag empty, valid tag now) is not a tag reset',
)

// --- 2) authenticated + missing/invalid tag: never mount, clear, explain ------------------
for (const [label, tag] of [
  ['missing', ''],
  ['undefined', undefined],
  ['empty-ish', '   '],
  ['uppercase', TAG_A.toUpperCase()],
  ['short', TAG_A.slice(0, 31)],
  ['non-hex', `${'z'.repeat(31)}0`],
]) {
  storage.clear()
  assert.equal(rememberUploadSession({ id: `old-${label}` }, TAG_A), true)
  gate = createGate()
  assert.equal(gate.applySession(authenticated('zhangsan'), tag), false, `${label}: nothing new is mounted`)
  assert.equal(
    gate.refs.state.value,
    gate.UPLOAD_TAG_MISSING_STATE,
    `${label}: the gate stays closed instead of mounting the workbench`,
  )
  assert.notEqual(gate.refs.state.value, 'authenticated', `${label}: no unprotected workbench`)
  assert.notEqual(gate.refs.state.value, 'anonymous', `${label}: this is not a logout`)
  assert.equal(gate.refs.uploadTag.value, '', `${label}: no empty tag is frozen into a workbench`)
  assert.equal(gate.refs.errorMessage.value, MISSING_TAG_MESSAGE, `${label}: the user gets the explicit message`)
  assert.equal(storage.getItem(STORAGE_KEY), null, `${label}: the local old upload record is cleared`)
}
assert.equal(
  createGate().UPLOAD_TAG_MISSING_MESSAGE,
  MISSING_TAG_MESSAGE,
  'the component owns the exact user-facing message',
)

// --- 3) a mounted workbench loses its tag: unmount, clear, stay closed without looping ----
storage.clear()
gate = createGate()
gate.applySession(authenticated('zhangsan'), TAG_A)
const mountedKey = gate.refs.appKey.value
assert.equal(rememberUploadSession({ id: 'in-flight-upload' }, TAG_A), true)

assert.equal(gate.applySession(authenticated('zhangsan'), ''), false)
assert.equal(gate.refs.state.value, gate.UPLOAD_TAG_MISSING_STATE)
assert.ok(gate.refs.appKey.value > mountedKey, 'the workbench is unmounted when the tag disappears')
assert.equal(gate.refs.identityKey.value, '', 'no stale identity is kept for a blocked workbench')
assert.equal(storage.getItem(STORAGE_KEY), null, 'the in-flight record of the old tag is dropped')

const lockedKey = gate.refs.appKey.value
for (let i = 0; i < 5; i += 1) gate.applySession(authenticated('zhangsan'), '')
assert.equal(gate.refs.appKey.value, lockedKey, 'repeated missing-tag checks must not remount in a loop')
assert.equal(gate.refs.state.value, gate.UPLOAD_TAG_MISSING_STATE)

// --- 4) recovery by re-checking the session: fresh mount, protected uploads ---------------
const keyBeforeRecovery = gate.refs.appKey.value
assert.equal(gate.applySession(authenticated('zhangsan'), TAG_A), true, 'a valid tag re-opens the gate')
assert.equal(gate.refs.state.value, 'authenticated')
assert.equal(gate.refs.uploadTag.value, TAG_A, 'the recovered workbench gets the valid tag')
assert.ok(gate.refs.appKey.value > keyBeforeRecovery, 'recovery remounts even though the previous tag was empty')
assert.equal(gate.refs.errorMessage.value, '')
assert.equal(
  gate.refs.identityKey.value,
  authenticated('zhangsan').identityKey,
  'the recovered workbench keeps the verified identity',
)
assert.equal(
  shouldResetUploadSession('', TAG_A),
  false,
  'the recovery remount comes from the identity/state change, not from a tag reset',
)
assert.equal(rememberUploadSession({ id: 'new-upload' }, gate.refs.uploadTag.value), true)
assert.equal(readUploadSession(TAG_A)?.id, 'new-upload', 'the recovered workbench can record its own upload')

// The API wrapper now protects that workbench upload with the frozen tag.
const requests = []
axios.defaults.adapter = async (config) => {
  requests.push({ url: String(config.url || ''), method: String(config.method || 'get').toLowerCase(), headers: config.headers })
  return { data: { upload: { id: 'new-upload' } }, status: 200, statusText: 'OK', headers: {}, config }
}
const api = await import('../src/api/index.js')
function headerOf(headers, name) {
  if (!headers) return undefined
  if (typeof headers.get === 'function') return headers.get(name)
  for (const [key, value] of Object.entries(headers)) {
    if (key.toLowerCase() === name.toLowerCase()) return value
  }
  return undefined
}
await api.createReviewUpload({ task_type: 'new_full' }, { uploadSessionTag: gate.refs.uploadTag.value })
assert.equal(requests.length, 1)
assert.equal(headerOf(requests[0].headers, EXPECTED_HEADER), TAG_A, 'the recovered workbench upload carries the precondition')

// --- 5) switching accounts without a tag never restores the previous identity -------------
storage.clear()
gate = createGate()
gate.applySession(authenticated('zhangsan', 'u-1'), TAG_A)
assert.equal(rememberUploadSession({ id: 'zhangsan-upload' }, TAG_A), true)
assert.equal(gate.applySession(authenticated('lisi', 'u-2'), ''), false)
assert.equal(gate.refs.state.value, gate.UPLOAD_TAG_MISSING_STATE)
assert.equal(gate.refs.identityKey.value, '', 'the previous user is not kept while the gate is closed')
assert.notEqual(gate.refs.displayName.value, 'zhangsan')
assert.equal(storage.getItem(STORAGE_KEY), null, 'the previous user upload is cleared')
assert.equal(gate.applySession(authenticated('lisi', 'u-2'), TAG_B), true)
assert.equal(gate.refs.displayName.value, 'lisi', 'only the verified new identity mounts')
assert.equal(gate.refs.uploadTag.value, TAG_B)

// --- 6) anonymous sessions are untouched --------------------------------------------------
storage.clear()
gate = createGate()
gate.applySession(authenticated('zhangsan'), TAG_A)
assert.equal(rememberUploadSession({ id: 'previous-login' }, TAG_A), true)
assert.equal(gate.applySession(anonymous(), TAG_A), false)
assert.equal(gate.refs.state.value, 'anonymous', 'an anonymous session is still anonymous')
assert.equal(gate.refs.uploadTag.value, '')
assert.equal(gate.refs.errorMessage.value, '', 'anonymous is not turned into a missing-tag error')
assert.equal(storage.getItem(STORAGE_KEY), null, 'an anonymous session still drops the previous identity upload')

// --- 7) 409 identity conflict keeps its own path -------------------------------------------
const conflict = authErrorInfo({
  response: { status: 409, data: { detail: { code: 'GOC_IDENTITY_CONFLICT', message: 'raw upstream detail' } } },
})
assert.equal(conflict.message, IDENTITY_CONFLICT_MESSAGE, '409 keeps the on-site verification message')
assert.notEqual(conflict.message, MISSING_TAG_MESSAGE, '409 is not confused with a missing proxy tag')

// --- source binding ------------------------------------------------------------------------
// The workbench is only ever rendered for an authenticated gate.
assert.ok(
  source.includes(`v-if="state === 'authenticated'"`),
  'App.vue is mounted only in the authenticated state',
)
assert.ok(
  source.includes(MISSING_TAG_MESSAGE),
  'the missing-tag message is in the gate source',
)

const guardBranch = sliceBetween(source, 'if (!tag.ok) {', 'const nextTag = tag.tag')
for (const forbidden of [
  'publishAuthChange', 'logoutPlatformSession', 'exchangeGocTokenWithTag',
  'takeEntryToken', 'window.location', 'fetchAuthSessionWithTag',
]) {
  assert.equal(
    guardBranch.includes(forbidden),
    false,
    `the missing-tag branch must not call ${forbidden}`,
  )
}
assert.ok(guardBranch.includes('clearIdentity({ discardUploads: true })'), 'the blocked branch drops the identity')
assert.ok(guardBranch.includes('forgetUploadSession()'), 'the blocked branch clears the local upload record')
assert.ok(guardBranch.includes('state.value = UPLOAD_TAG_MISSING_STATE'), 'the blocked branch keeps the gate closed')
assert.ok(guardBranch.includes('errorMessage.value = tag.message'), 'the blocked branch shows the explicit message')
assert.ok(guardBranch.includes('return false'), 'the blocked branch never falls through to mounting')

const applyBody = sliceBetween(source, 'function applySession(', 'function publishAuthChange(')
assert.ok(
  indexOrFail(applyBody, 'const tag = gateUploadTag(sessionTag, normalizeUploadSessionTag)', 'applySession')
    < indexOrFail(applyBody, "state.value = 'authenticated'", 'applySession'),
  'the tag guard runs before the authenticated state is set',
)
assert.ok(
  indexOrFail(applyBody, 'if (!tag.ok)', 'applySession')
    < indexOrFail(applyBody, 'const nextTag = tag.tag', 'applySession'),
  'an invalid tag is rejected before any tag/identity bookkeeping',
)

// The entry-token exchange also goes through applySession and does not broadcast a login
// when the workbench was not mounted.
const exchangeBody = sliceBetween(source, 'async function exchangeEntry(', '// 入口只要有凭证参数')
const applyIndex = indexOrFail(exchangeBody, 'applySession(session, tag)', 'exchangeEntry')
const missingIndex = indexOrFail(
  exchangeBody,
  'if (state.value === UPLOAD_TAG_MISSING_STATE) {',
  'exchangeEntry',
)
const loginPublishIndex = indexOrFail(exchangeBody, "publishAuthChange('login')", 'exchangeEntry')
assert.ok(missingIndex > applyIndex, 'the exchange checks the guard result')
assert.ok(missingIndex < loginPublishIndex, 'a missing tag never publishes a completed login')

// The exchange did succeed (the cookie is rotated), so other tabs must be woken once to
// re-query /auth/session instead of showing the previous user until the next poll. The
// event carries no tag and no user data, and it is neither a login nor a logout event.
const missingBranch = exchangeBody.slice(missingIndex, loginPublishIndex)
assert.equal(
  (missingBranch.match(/publishAuthChange\(/g) || []).length,
  1,
  'the successful-but-untagged exchange wakes other tabs exactly once',
)
assert.ok(
  missingBranch.includes("publishAuthChange('session-changed')"),
  'the wake-up names the session change, not the login',
)
assert.ok(missingBranch.includes('return'), 'the wake-up does not fall through to the login broadcast')
for (const kind of ['login', 'logout', 'expired', 'invalidated']) {
  assert.equal(
    missingBranch.includes(`publishAuthChange('${kind}')`),
    false,
    `the missing-tag exchange must not broadcast ${kind}`,
  )
}
assert.equal(
  source.split("publishAuthChange('session-changed')").length - 1,
  1,
  'session-changed is published from that single branch only, so polling cannot loop',
)

const publishBody = sliceBetween(source, 'function publishAuthChange(', 'const statusHint = computed(')
assert.ok(publishBody.includes('{ kind, at: Date.now() }'), 'the event payload is kind + timestamp only')
for (const forbidden of ['uploadTag', 'username', 'displayName', 'userId', 'identityKey', 'session.']) {
  assert.equal(publishBody.includes(forbidden), false, `the auth event must not carry ${forbidden}`)
}
const otherTabBody = sliceBetween(source, 'function handleOtherTabAuthChange(', 'function handleStorage(')
assert.ok(otherTabBody.includes('refreshSession({ force: true })'), 'any auth event re-queries the session')
assert.equal(otherTabBody.includes('publishAuthChange'), false, 'the receiver never re-broadcasts')

// A failed exchange (409 included) still clears the old identity and never falls back.
const exchangeCatch = sliceBetween(exchangeBody, '} catch (error) {', '} finally {')
assert.equal(exchangeCatch.includes('applySession('), false, 'a failed exchange never restores an old session')
assert.ok(exchangeCatch.includes('clearIdentity({ discardUploads: true })'), 'a failed exchange clears the old identity')
assert.ok(exchangeCatch.includes("state.value = 'error'"), 'a failed exchange stays in the error state')
assert.ok(exchangeCatch.includes('authErrorMessage(error)'), 'a failed exchange keeps its error mapping')

// A background session failure while the tag is missing must not pretend the user logged out.
const sessionCheck = sliceBetween(source, 'async function runSessionCheck(', 'function refreshSession(')
const sessionCatch = sliceBetween(sessionCheck, '} catch (error) {', '} finally {')
const keepBlockedIndex = indexOrFail(
  sessionCatch,
  'if (state.value === UPLOAD_TAG_MISSING_STATE) {',
  'runSessionCheck',
)
const lastAnonymousIndex = sessionCatch.lastIndexOf("state.value = 'anonymous'")
assert.ok(lastAnonymousIndex > keepBlockedIndex, 'missing-tag state is checked before the anonymous fallback')
assert.ok(
  sessionCatch.includes("if (state.value === 'authenticated')"),
  'an authenticated session still surfaces transient errors',
)

// Retry re-queries /auth/session; it never takes a new token, re-exchanges or logs out.
const retryBody = sliceBetween(source, 'function retryCheck(', 'async function signOut(')
assert.ok(retryBody.includes('refreshSession({ force: true, initial: true })'), 'retry re-checks the session')
for (const forbidden of ['exchangeGocTokenWithTag', 'takeEntryToken', 'logoutPlatformSession']) {
  assert.equal(retryBody.includes(forbidden), false, `retry must not call ${forbidden}`)
}
assert.ok(
  source.includes("const canRetry = computed(() => !entryBlocked.value && state.value !== 'authenticated' && !busy.value)"),
  'the retry button is available while the gate is closed for a missing tag',
)
assert.ok(
  sessionCheck.includes('fetchAuthSessionWithTag(request.controller.signal)'),
  'the session re-check is the existing authenticated session endpoint',
)

// The status text for the missing-tag state must not claim the user is logged out.
const statusHint = sliceBetween(source, 'const statusHint = computed(', 'async function exchangeEntry(')
const missingHintLine = statusHint.split('\n').find((line) => line.includes('UPLOAD_TAG_MISSING_STATE'))
assert.ok(missingHintLine, 'the status text has a dedicated missing-tag branch')
assert.ok(missingHintLine.includes('上传会话未就绪'), 'the missing-tag status explains the closed workbench')
assert.equal(
  /未登录|退出/.test(missingHintLine),
  false,
  'the missing-tag status must not pretend the user is logged out',
)
assert.ok(statusHint.includes('当前未登录本平台'), 'the anonymous page keeps its original hint')

console.log('goc auth missing tag: closed gate, cleared uploads, session retry and remount passed')
