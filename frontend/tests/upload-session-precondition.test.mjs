// In-flight uploads must freeze the workbench tag at attempt creation and send it as the
// optional X-Expected-Upload-Session precondition on every /review-uploads request
// (create, PUT content, GET, confirm, DELETE).
//
// Reproduction of the remaining window: a PUT is in flight in one tab, another tab logs in
// as someone else, this tab misses the broadcast, the user clicks 「取消上传」. The tab must
// not DELETE the previous session's upload, nor GET it afterwards, nor claim the server
// cancelled it: only the local transfer is aborted and the stale record is cleared.
//
// Rules covered:
// - The API wrapper sends the raw tag only as a same-origin upload request header, only when
//   it is a valid 32-char lowercase hex tag; never in the URL, body or non-upload endpoints.
// - A 409 UPLOAD_SESSION_CHANGED is recognized as "session changed", not as a retryable error.
// - Cancel/report/resend verify the frozen attempt tag before touching the upload API.
// - A transient verification failure keeps the record and allows a retry; a real change only
//   aborts locally and never claims a server-side cancel.
//
// App.vue is an SFC and cannot be imported by node:test, so the sequences are modelled with
// the real tag helpers and source assertions bind the model to App.vue and the API wrapper.
//
// Run: node --test frontend/tests/upload-session-precondition.test.mjs

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import axios from 'axios'

const TAG_A = 'a'.repeat(32)
const TAG_B = '0123456789abcdef0123456789abcdef'
const STORAGE_KEY = 'handover.pendingUpload.v2'
const EXPECTED_HEADER = 'x-expected-upload-session'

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
const recovery = await import('../src/lib/uploadRecovery.js')

// --- API wrapper: every upload request carries the frozen tag header ----------------------
const requests = []
let nextData = { upload: { id: 'u1', status: 'created' } }
let nextStatus = 200
let nextHeaders = {}

function headerOf(headers, name) {
  if (!headers) return undefined
  if (typeof headers.get === 'function') return headers.get(name)
  for (const [key, value] of Object.entries(headers)) {
    if (key.toLowerCase() === name.toLowerCase()) return value
  }
  return undefined
}

axios.defaults.adapter = async (config) => {
  requests.push({
    url: String(config.url || ''),
    method: String(config.method || 'get').toLowerCase(),
    headers: config.headers,
    data: config.data,
  })
  const response = {
    data: nextData,
    status: nextStatus,
    statusText: nextStatus === 200 ? 'OK' : 'Error',
    headers: nextHeaders,
    config,
  }
  if (nextStatus < 200 || nextStatus >= 300) {
    throw new axios.AxiosError('Request failed', 'ERR_BAD_REQUEST', config, null, response)
  }
  return response
}

const api = await import('../src/api/index.js')

const uploadCases = [
  {
    label: 'create',
    method: 'post',
    path: '/review-uploads',
    call: () => api.createReviewUpload(
      { task_type: 'new_full', file_name: 'a.zip', file_size: 4 },
      { uploadSessionTag: TAG_A },
    ),
  },
  {
    label: 'content PUT',
    method: 'put',
    path: '/review-uploads/u1/content',
    call: () => api.uploadReviewContent('u1', new Blob([Buffer.from('504b0506', 'hex')]), {
      uploadSessionTag: TAG_A,
    }),
  },
  {
    label: 'status GET',
    method: 'get',
    path: '/review-uploads/u1',
    call: () => api.fetchReviewUpload('u1', undefined, TAG_A),
  },
  {
    label: 'confirm POST',
    method: 'post',
    path: '/review-uploads/u1/confirm',
    call: () => api.confirmReviewUpload('u1', undefined, TAG_A),
  },
  {
    label: 'cancel DELETE',
    method: 'delete',
    path: '/review-uploads/u1',
    call: () => api.cancelReviewUpload('u1', undefined, TAG_A),
  },
]

for (const entry of uploadCases) {
  requests.length = 0
  await entry.call()
  assert.equal(requests.length, 1, `${entry.label}: exactly one request is sent`)
  const request = requests[0]
  assert.equal(request.method, entry.method, `${entry.label}: method is unchanged`)
  assert.equal(request.url, entry.path, `${entry.label}: url is unchanged`)
  assert.equal(headerOf(request.headers, EXPECTED_HEADER), TAG_A, `${entry.label}: tag is sent as a header`)
  assert.equal(request.url.includes(TAG_A), false, `${entry.label}: tag never enters the URL`)
  const body = typeof request.data === 'string' ? request.data : JSON.stringify(request.data ?? '')
  assert.equal(body.includes(TAG_A), false, `${entry.label}: tag never enters the body`)
}

// Surrounding whitespace is normalized; invalid/missing tags never produce a header.
for (const tag of [` ${TAG_A} `, TAG_A.toUpperCase(), TAG_A.slice(0, 31), `${TAG_A}0`, '', null]) {
  requests.length = 0
  await api.createReviewUpload({ task_type: 'new_full' }, { uploadSessionTag: tag })
  const expected = tag === ` ${TAG_A} ` ? TAG_A : undefined
  assert.equal(headerOf(requests[0].headers, EXPECTED_HEADER), expected, `tag ${String(tag)} follows the normalizer`)
}

// The precondition is scoped to upload requests only.
requests.length = 0
nextData = { state: 'authenticated', username: 'zhangsan' }
await api.fetchAuthSessionWithTag()
nextData = { groups: [] }
await api.fetchSettings()
for (const request of requests) {
  assert.equal(headerOf(request.headers, EXPECTED_HEADER), undefined, `${request.url} must not receive the upload tag`)
}

// --- 409 UPLOAD_SESSION_CHANGED is not a retryable transport error ------------------------
const sessionChanged = { response: { status: 409, data: { detail: { code: 'UPLOAD_SESSION_CHANGED' } } } }
assert.equal(recovery.isUploadSessionChanged(sessionChanged), true, 'the dedicated 409 code is recognized')
assert.equal(
  recovery.isUploadSessionChanged({ response: { status: 409, data: { detail: { code: 'GOC_IDENTITY_CONFLICT' } } } }),
  false,
  'an identity conflict is not an upload-session change',
)
assert.equal(recovery.isUploadSessionChanged({ response: { status: 500, data: { detail: { code: 'UPLOAD_SESSION_CHANGED' } } } }), false)
assert.equal(recovery.isUploadSessionChanged({ response: { status: 409, data: {} } }), false)
assert.equal(recovery.isUploadSessionChanged(null), false)
assert.equal(/已取消|取消成功|已清理/.test(recovery.UPLOAD_SESSION_CHANGED_MESSAGE), false, 'the message never claims a server-side cancel')

// --- model of the in-flight attempt sequence ---------------------------------------------
const authenticated = (username) => ({ state: 'authenticated', username, display_name: username, user_id: null })

function createAttempt(id = 'active-upload', tag = TAG_A) {
  return {
    id,
    tag,
    calls: [],
    cancelRequested: true,
    cancelled: false,
    sessionChanged: false,
    awaitingCancellation: false,
  }
}

function abandonLocally(attempt, message = recovery.UPLOAD_SESSION_CHANGED_MESSAGE) {
  attempt.sessionChanged = true
  attempt.cancelled = true
  attempt.awaitingCancellation = false
  if (attempt.id) upload.forgetUploadSession(attempt.id)
  return message
}

// Mirrors verifyUploadAttemptOwnership + cancelUpload: verify first, then DELETE with the
// frozen tag. `verifyFails` models a transient /auth/session failure (record kept, retryable).
function cancelAttempt({ attempt, session, serverTag, verifyFails = false, deleteError = null }) {
  if (verifyFails) {
    attempt.cancelRequested = false
    return { retry: true, calls: attempt.calls }
  }
  const owned = recovery.verifyUploadSessionForRecovery(
    { id: attempt.id, sessionTag: attempt.tag },
    session,
    serverTag,
  )
  if (!owned.ok) {
    if (owned.drop) abandonLocally(attempt, owned.message)
    return { owned, calls: attempt.calls }
  }
  if (deleteError) {
    if (recovery.isUploadSessionChanged(deleteError)) {
      abandonLocally(attempt)
      return { calls: attempt.calls, message: recovery.UPLOAD_SESSION_CHANGED_MESSAGE }
    }
    return { calls: attempt.calls, deleteError }
  }
  attempt.calls.push(['DELETE', attempt.id, attempt.tag])
  attempt.cancelled = true
  upload.forgetUploadSession(attempt.id)
  return { calls: attempt.calls }
}

// 1) Missed broadcast: another tab logged in as lisi and the server tag is B.
{
  storage.clear()
  upload.rememberUploadSession({ id: 'active-upload' }, TAG_A)
  const attempt = createAttempt()
  const result = cancelAttempt({ attempt, session: authenticated('lisi'), serverTag: TAG_B })
  assert.deepEqual(result.calls, [], 'a stale tab must not DELETE the previous session upload')
  assert.equal(attempt.cancelled, true, 'the local transfer is marked stopped')
  assert.equal(attempt.awaitingCancellation, false, 'no server cancellation is awaited')
  assert.equal(storage.getItem(STORAGE_KEY), null, 'the stale record is cleared locally')
  assert.match(result.owned.message, /已清除/, 'the user is told the stale record was cleared')
}

// 2) Transient verification failure: keep the record, allow a retry in the same session.
{
  storage.clear()
  upload.rememberUploadSession({ id: 'retry-upload' }, TAG_A)
  const attempt = createAttempt('retry-upload')
  const first = cancelAttempt({ attempt, verifyFails: true })
  assert.deepEqual(first.calls, [], 'a verification failure sends no DELETE')
  assert.equal(first.retry, true, 'the cancel action stays retryable')
  assert.equal(attempt.cancelled, false, 'the attempt is not marked cancelled')
  assert.equal(attempt.cancelRequested, false, 'the upload may continue while the user retries')
  assert.equal(upload.readUploadSession(TAG_A)?.id, 'retry-upload', 'the record is kept for the retry')

  const retry = cancelAttempt({ attempt, session: authenticated('zhangsan'), serverTag: TAG_A })
  assert.deepEqual(retry.calls, [['DELETE', 'retry-upload', TAG_A]], 'the retry verifies and then cancels')
  assert.equal(storage.getItem(STORAGE_KEY), null, 'a confirmed cancel clears the record')
}

// 3) Cookie switched between verification and DELETE: the 409 stops everything, no re-query.
{
  storage.clear()
  upload.rememberUploadSession({ id: 'race-upload' }, TAG_A)
  const attempt = createAttempt('race-upload')
  const result = cancelAttempt({
    attempt,
    session: authenticated('zhangsan'),
    serverTag: TAG_A,
    deleteError: sessionChanged,
  })
  assert.deepEqual(result.calls, [], 'the 409 path sends no follow-up GET after the DELETE')
  assert.equal(attempt.sessionChanged, true, 'the attempt is marked as a session change')
  assert.equal(attempt.cancelled, true, 'the local transfer is aborted')
  assert.equal(storage.getItem(STORAGE_KEY), null, 'the stale record is cleared')
  assert.equal(attempt.calls.some(([method]) => method === 'GET'), false, 'no old upload is queried again')
}

// --- model of reportUploadFailure / canResendContent -------------------------------------
function reportFailure({ attempt, error }) {
  if (recovery.isUploadSessionChanged(error)) {
    return { abandoned: true, message: abandonLocally(attempt), calls: attempt.calls }
  }
  const owned = recovery.verifyUploadSessionForRecovery(
    { id: attempt.id, sessionTag: attempt.tag },
    error.session,
    error.serverTag,
  )
  if (!owned.ok) {
    if (owned.drop) abandonLocally(attempt, owned.message)
    return { owned, calls: attempt.calls }
  }
  attempt.calls.push(['GET', attempt.id, attempt.tag])
  return { calls: attempt.calls }
}

{
  storage.clear()
  upload.rememberUploadSession({ id: 'stale-report' }, TAG_A)
  const attempt = createAttempt('stale-report')
  const result = reportFailure({
    attempt,
    error: { session: authenticated('lisi'), serverTag: TAG_B },
  })
  assert.deepEqual(result.calls, [], 'a stale failure must not GET the previous session upload')
  assert.equal(storage.getItem(STORAGE_KEY), null, 'the stale record is cleared without a request')
}

{
  storage.clear()
  upload.rememberUploadSession({ id: 'same-report' }, TAG_A)
  const attempt = createAttempt('same-report')
  const result = reportFailure({
    attempt,
    error: { session: authenticated('zhangsan'), serverTag: TAG_A },
  })
  assert.deepEqual(result.calls, [['GET', 'same-report', TAG_A]], 'the same session may inspect its upload with the frozen tag')
}

{
  storage.clear()
  upload.rememberUploadSession({ id: '409-report' }, TAG_A)
  const attempt = createAttempt('409-report')
  const result = reportFailure({ attempt, error: sessionChanged })
  assert.deepEqual(result.calls, [], 'a 409 upload failure must not be followed by a GET')
  assert.equal(attempt.sessionChanged, true)
  assert.equal(storage.getItem(STORAGE_KEY), null)
}

// --- source binding: App.vue and the API wrapper implement the same sequence -------------
const appSource = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')
const apiSource = readFileSync(new URL('../src/api/index.js', import.meta.url), 'utf8')

function sliceBetween(source, startMarker, endMarker) {
  const start = source.indexOf(startMarker)
  assert.ok(start >= 0, `source must contain ${startMarker}`)
  const end = source.indexOf(endMarker, start + startMarker.length)
  assert.ok(end > start, `source must contain ${endMarker} after ${startMarker}`)
  return source.slice(start, end)
}

function indexOrFail(body, marker, label) {
  const index = body.indexOf(marker)
  assert.ok(index >= 0, `${label} must contain ${marker}`)
  return index
}

assert.ok(
  appSource.includes('const workbenchUploadSessionTag = normalizeUploadSessionTag(props.uploadSessionTag)'),
  'the workbench freezes its own mount tag instead of reading a global latest tag',
)
assert.ok(
  appSource.includes('sessionTag: workbenchUploadSessionTag'),
  'every attempt freezes the tag when it is created',
)
assert.equal(appSource.includes("'X-Expected-Upload-Session'"), false, 'App.vue does not hand-roll the header; the API wrapper owns it')
assert.ok(apiSource.includes("const EXPECTED_UPLOAD_SESSION_HEADER = 'X-Expected-Upload-Session'"))
assert.ok(apiSource.includes('withUploadSessionPrecondition'), 'the small API wrapper injects the precondition')

const cancelBody = sliceBetween(appSource, 'async function cancelUpload(', '// 上传流程里查到已有审核任务时统一入口')
assert.ok(
  indexOrFail(cancelBody, 'await verifyUploadAttemptOwnership(attempt)', 'cancelUpload')
    < indexOrFail(cancelBody, 'cancelReviewUpload(attempt.id', 'cancelUpload'),
  'cancelUpload verifies the frozen attempt tag before DELETE',
)
assert.ok(
  indexOrFail(cancelBody, 'isUploadSessionChanged(error)', 'cancelUpload')
    < indexOrFail(cancelBody, 'fetchReviewUpload(attempt.id', 'cancelUpload'),
  'a 409 from DELETE drops the upload before any reconcile GET',
)
assert.ok(cancelBody.includes('abandonUploadAttempt(attempt)'), 'the 409 path only abandons locally')
assert.ok(cancelBody.includes('attempt.cancelRequested = false'), 'a transient verification failure allows a retry')

const reportBody = sliceBetween(appSource, 'async function reportUploadFailure(', 'function showUploadQueuedToast(')
assert.ok(
  indexOrFail(reportBody, 'isUploadSessionChanged(error)', 'reportUploadFailure')
    < indexOrFail(reportBody, 'fetchReviewUpload(attempt.id', 'reportUploadFailure'),
  'reportUploadFailure handles a 409 before querying the upload',
)
assert.ok(
  indexOrFail(reportBody, 'await verifyUploadAttemptOwnership(attempt)', 'reportUploadFailure')
    < indexOrFail(reportBody, 'fetchReviewUpload(attempt.id', 'reportUploadFailure'),
  'reportUploadFailure verifies ownership before querying the upload',
)
assert.ok(reportBody.includes('abandonUploadAttempt(attempt, owned.message)'), 'a changed session is only abandoned locally')
assert.ok(reportBody.includes('attempt.awaitingCancellation = true'), 'a transient verification failure keeps the attempt retryable')

const resendBody = sliceBetween(appSource, 'async function canResendContent(', '// 新增或切换材料域前的自检')
assert.ok(
  indexOrFail(resendBody, 'await verifyUploadAttemptOwnership(attempt)', 'canResendContent')
    < indexOrFail(resendBody, 'fetchReviewUpload(attempt.id', 'canResendContent'),
  'canResendContent verifies ownership before checking the upload',
)
assert.ok(resendBody.includes('abandonUploadAttempt(attempt)'), 'a changed session stops the resend locally')
assert.ok(resendBody.includes('return false'), 'a transient verification failure does not resend')

const abandonBody = sliceBetween(appSource, 'function abandonUploadAttempt(', '// 请求失败后的收尾')
for (const apiName of ['cancelReviewUpload', 'fetchReviewUpload', 'confirmReviewUpload']) {
  assert.equal(abandonBody.includes(apiName), false, `abandoning an attempt must never call ${apiName}`)
}
assert.ok(abandonBody.includes('forgetUploadSession(attempt.id)'), 'abandoning clears the stale record')
assert.ok(abandonBody.includes('attempt.controller.abort()'), 'abandoning aborts the local transfer')

const restoreBody = sliceBetween(appSource, 'async function restoreUploadSession(', 'function showUploadRecoveryError(')
for (const call of [
  'fetchReviewUpload(saved.id, signal, saved.sessionTag)',
  'cancelReviewUpload(saved.id, signal, saved.sessionTag)',
]) {
  assert.ok(restoreBody.includes(call), `restoreUploadSession must pass the record tag: ${call}`)
}
assert.ok(restoreBody.includes('dropChangedUploadLocally(saved, confirmation)'), 'a 409 during restore only clears local state')
const cancelIndex = indexOrFail(restoreBody, 'cancelReviewUpload(saved.id, signal, saved.sessionTag)', 'restoreUploadSession')
const refetchIndex = restoreBody.indexOf('fetchReviewUpload(saved.id, signal, saved.sessionTag)', cancelIndex)
const sessionChangedIndex = restoreBody.indexOf('isUploadSessionChanged(_error)', cancelIndex)
assert.ok(refetchIndex > cancelIndex, 'restoreUploadSession refetches only after a failed cancel')
assert.ok(
  sessionChangedIndex >= 0 && sessionChangedIndex < refetchIndex,
  'a 409 from the cancel DELETE is not followed by a refetch',
)

const recoverBody = sliceBetween(appSource, 'async function recoverUploadSession(', 'async function restoreUploadSession(')
assert.ok(
  indexOrFail(recoverBody, 'verifyUploadSessionTag(saved, controller.signal)', 'recoverUploadSession')
    < indexOrFail(recoverBody, 'restoreUploadSession(saved, cancelActive, controller.signal)', 'recoverUploadSession'),
  'recovery keeps verifying the live tag before touching the upload API',
)

// Panel follow-ups keep their direct verification and now also send the panel tag.
const guardBody = sliceBetween(appSource, 'async function ensureUploadConfirmationOwnership(', 'function dropUploadConfirmation(')
assert.ok(guardBody.includes('confirmation.sessionTag'), 'the panel guard still verifies its creation tag')
const panelSources = sliceBetween(appSource, 'async function confirmUploadContinuation(', 'async function settleUploadConfirmation(')
assert.ok(panelSources.includes('confirmReviewUpload(confirmation.id, uploadActionController.signal, confirmation.sessionTag)'))
assert.ok(panelSources.includes('cancelReviewUpload(confirmation.id, uploadActionController.signal, confirmation.sessionTag)'))
assert.ok(panelSources.includes('fetchReviewUpload(confirmation.id, uploadActionController.signal, confirmation.sessionTag)'))
const reconcileBody = sliceBetween(appSource, 'async function reconcileUploadConfirmation(', 'async function settleUploadConfirmation(')
assert.ok(
  indexOrFail(reconcileBody, 'isUploadSessionChanged(error)', 'reconcileUploadConfirmation')
    < indexOrFail(reconcileBody, 'ensureUploadConfirmationOwnership(confirmation)', 'reconcileUploadConfirmation'),
  'a 409 follow-up is dropped before another verification or lookup',
)

// Every upload call in App.vue carries a tag; only the wrapper defines the header.
for (const call of [
  'createReviewUpload(body, { uploadSessionTag: attempt.sessionTag })',
  'uploadSessionTag: attempt.sessionTag',
  'fetchReviewUpload(attempt.id, undefined, attempt.sessionTag)',
  'cancelReviewUpload(attempt.id, undefined, attempt.sessionTag)',
]) {
  assert.ok(appSource.includes(call), `App.vue must use the API wrapper with the frozen tag: ${call}`)
}

console.log('upload session precondition: header scoping, 409 handling, frozen attempt tags and source binding passed')
