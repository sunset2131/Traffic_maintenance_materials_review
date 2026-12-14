// Follow-up actions on the awaiting-confirmation panel must re-verify the login tag the
// panel was created with. Reproduction: a restored awaiting_confirmation panel in one tab,
// another tab logs in as someone else, this tab misses the broadcast, the user clicks
// 「继续预审」/「修改后重新上传」: the tab must not POST .../confirm, DELETE the upload or
// even GET the upload. The check runs again before the reconcile lookup as well.
//
// Rules covered:
// - Every panel (restored or freshly uploaded) remembers its creation tag.
// - Every follow-up (confirm, discard, reconcile) verifies that tag against
//   GET /auth/session first; a mismatch, an anonymous session or a missing tag only clears
//   local state and never reaches the upload API.
// - A network failure while verifying keeps the panel and the record, so the action can be
//   retried; an abort/unmount changes nothing.
// - In-flight actions and released panels are not acted on twice.
//
// App.vue is an SFC and cannot be imported by node:test, so the follow-up sequence is
// modelled here with the real tag helpers, and source assertions bind the model to App.vue
// (guard awaited before every upload API call, panel tag recorded at creation).
//
// Run: node --test frontend/tests/upload-confirmation-tag.test.mjs

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { verifyUploadSessionForRecovery } from '../src/lib/uploadRecovery.js'

const TAG_A = 'a'.repeat(32)
const TAG_B = '0123456789abcdef0123456789abcdef'
const STORAGE_KEY = 'handover.pendingUpload.v2'

class MemoryStorage {
  constructor() { this.map = new Map() }
  get length() { return this.map.size }
  key(index) { return [...this.map.keys()][index] ?? null }
  getItem(key) { return this.map.has(key) ? this.map.get(key) : null }
  setItem(key, value) { this.map.set(key, String(value)) }
  removeItem(key) { this.map.delete(key) }
  clear() { this.map.clear() }
}

function useStorage(store) {
  globalThis.window = { sessionStorage: store }
  return store
}

// Import after the first fake window exists; the module reads storage lazily anyway.
const upload = await import('../src/lib/uploadSession.js')

const authenticated = (username) => ({ state: 'authenticated', username, display_name: username, user_id: null })
const anonymous = { state: 'anonymous' }

// --- model of the App.vue panel flow -------------------------------------------------------
// enterUploadConfirmation: restored panels keep the record's tag, fresh panels take the live
// tag at upload time. The tag lives on the panel object, not in today's storage record.
function createPanel({ id, saved = null, liveTag = '' }) {
  return {
    id,
    sessionTag: upload.normalizeUploadSessionTag(saved?.sessionTag) || upload.normalizeUploadSessionTag(liveTag),
    canContinue: true,
    confirming: false,
    discarding: false,
    error: '',
  }
}

const apiFor = { confirm: 'confirm', discard: 'cancel', reconcile: 'fetch' }

// Mirrors ensureUploadConfirmationOwnership + the three follow-up actions: verify the panel
// tag first, only then touch the upload API. `drop` clears local state only; a verification
// network failure keeps the panel retriable; `stopped` leaves everything untouched.
function runFollowUp({ action, panel, storage, session, serverTag, networkFailure = false, aborted = false }) {
  useStorage(storage)
  const calls = []
  let current = panel
  const fail = (extra) => ({ calls, panel: current, ...extra })

  if (aborted) return fail({ stopped: true })
  if (networkFailure) {
    current.error = '无法核验当前登录状态，暂不查询上次上传记录，记录已保留，请稍后重试。'
    return fail({ retry: true })
  }
  const verified = verifyUploadSessionForRecovery(
    { id: current.id, sessionTag: upload.normalizeUploadSessionTag(current.sessionTag) },
    session,
    serverTag,
  )
  if (!verified.ok) {
    if (verified.drop) {
      // dropUploadConfirmation: only forget the local record and close the panel.
      upload.forgetUploadSession(current.id)
      current = null
    } else {
      current.error = verified.message
    }
    return fail({ verified })
  }
  calls.push([apiFor[action], panel.id])
  return { calls, panel: current, verified }
}

function storedPanel(storage, id, tag) {
  useStorage(storage)
  upload.rememberUploadSession({ id, fileName: '材料.zip' }, tag)
  return createPanel({ id, saved: upload.readUploadSession(tag), liveTag: tag })
}

// --- restored panel, missed broadcast: no confirm / no delete / no query -------------------
{
  const storage = useStorage(new MemoryStorage())
  const panel = storedPanel(storage, 'restored-upload', TAG_A)
  assert.equal(panel.sessionTag, TAG_A, 'a restored panel keeps the record tag')

  // Another tab logged in as lisi: the server session tag is now B, this tab never heard it.
  const confirm = runFollowUp({ action: 'confirm', panel, storage, session: authenticated('lisi'), serverTag: TAG_B })
  assert.deepEqual(confirm.calls, [], 'confirm must not POST after a stale-session restore')
  assert.equal(confirm.panel, null, 'the panel is closed locally')
  assert.equal(storage.getItem(STORAGE_KEY), null, 'the stale record is dropped, not sent anywhere')

  // Same for 「修改后重新上传」: no DELETE, and the stale record cannot be reused.
  const restoreAgain = storedPanel(storage, 'restored-upload', TAG_A)
  const discard = runFollowUp({ action: 'discard', panel: restoreAgain, storage, session: authenticated('lisi'), serverTag: TAG_B })
  assert.deepEqual(discard.calls, [], 'discard must not DELETE after a stale-session restore')
  assert.equal(discard.panel, null)
  assert.equal(storage.getItem(STORAGE_KEY), null)

  // And the reconcile lookup that follows a lost response is guarded too.
  const reconcilePanel = storedPanel(storage, 'restored-upload', TAG_A)
  const reconcile = runFollowUp({ action: 'reconcile', panel: reconcilePanel, storage, session: authenticated('lisi'), serverTag: TAG_B })
  assert.deepEqual(reconcile.calls, [], 'reconcile must not GET the previous session upload')
  assert.equal(reconcile.verified.reason, 'tag-mismatch')
  assert.equal(storage.getItem(STORAGE_KEY), null)
}

// --- fresh (non-restored) panel: the live tag is captured at upload time -------------------
{
  const storage = useStorage(new MemoryStorage())
  // A fresh upload under tag A records the tag at panel creation (no `saved` record object).
  upload.rememberUploadSession({ id: 'fresh-upload' }, TAG_A)
  const fresh = createPanel({ id: 'fresh-upload', liveTag: TAG_A })
  assert.equal(fresh.sessionTag, TAG_A, 'a fresh panel captures the live tag at creation')

  const sameSession = runFollowUp({ action: 'confirm', panel: fresh, storage, session: authenticated('zhangsan'), serverTag: TAG_A })
  assert.deepEqual(sameSession.calls, [['confirm', 'fresh-upload']], 'the same session may still confirm')

  const stale = createPanel({ id: 'fresh-upload', liveTag: TAG_A })
  const switched = runFollowUp({ action: 'confirm', panel: stale, storage, session: authenticated('lisi'), serverTag: TAG_B })
  assert.deepEqual(switched.calls, [], 'a fresh panel is guarded too when the session switched')
  assert.equal(switched.panel, null)
  assert.equal(storage.getItem(STORAGE_KEY), null)
}

// --- anonymous session and a missing tag header fail closed --------------------------------
{
  const storage = useStorage(new MemoryStorage())
  for (const [label, session, serverTag, reason] of [
    ['anonymous', anonymous, '', 'anonymous'],
    ['missing header', authenticated('zhangsan'), '', 'missing-tag'],
  ]) {
    const panel = storedPanel(storage, 'upload-' + reason, TAG_A)
    const confirm = runFollowUp({ action: 'confirm', panel, storage, session, serverTag })
    assert.deepEqual(confirm.calls, [], `${label}: confirm must not POST`)
    assert.equal(confirm.verified.reason, reason)
    assert.equal(confirm.panel, null, `${label}: the panel is cleared locally`)
    assert.equal(storage.getItem(STORAGE_KEY), null, `${label}: the record is cleared locally`)

    const discardPanel = storedPanel(storage, 'upload-' + reason, TAG_A)
    const discard = runFollowUp({ action: 'discard', panel: discardPanel, storage, session, serverTag })
    assert.deepEqual(discard.calls, [], `${label}: discard must not DELETE`)

    const reconcilePanel = storedPanel(storage, 'upload-' + reason, TAG_A)
    const reconcile = runFollowUp({ action: 'reconcile', panel: reconcilePanel, storage, session, serverTag })
    assert.deepEqual(reconcile.calls, [], `${label}: reconcile must not GET`)
  }
}

// --- a panel without any tag cannot be verified: local clear only --------------------------
{
  const storage = useStorage(new MemoryStorage())
  upload.rememberUploadSession({ id: 'untagged-panel' }, TAG_A)
  const panel = createPanel({ id: 'untagged-panel', liveTag: '' })
  assert.equal(panel.sessionTag, '', 'no live tag means no panel tag')
  const result = runFollowUp({ action: 'confirm', panel, storage, session: authenticated('zhangsan'), serverTag: TAG_A })
  assert.deepEqual(result.calls, [], 'an unverifiable panel must not POST')
  assert.equal(result.panel, null, 'the panel is cleared locally')
  assert.equal(storage.getItem(STORAGE_KEY), null)
}

// --- network failure while verifying keeps the panel retriable ----------------------------
{
  const storage = useStorage(new MemoryStorage())
  for (const action of ['confirm', 'discard', 'reconcile']) {
    const id = `retry-${action}`
    const panel = storedPanel(storage, id, TAG_A)
    const result = runFollowUp({ action, panel, storage, session: authenticated('zhangsan'), serverTag: TAG_A, networkFailure: true })
    assert.deepEqual(result.calls, [], `${action}: a verification network failure sends nothing`)
    assert.equal(result.panel, panel, `${action}: the panel stays open for retry`)
    assert.match(result.panel.error, /请稍后重试/, `${action}: the user is told to retry`)
    assert.equal(upload.readUploadSession(TAG_A)?.id, id, `${action}: the record is kept for retry`)

    // The retry after the network recovered still works in the same session.
    const retry = runFollowUp({ action, panel: result.panel, storage, session: authenticated('zhangsan'), serverTag: TAG_A })
    assert.deepEqual(retry.calls, [[apiFor[action], id]], `${action}: the retried action may proceed`)
  }
}

// --- abort / unmount and a released panel change nothing ----------------------------------
{
  const storage = useStorage(new MemoryStorage())
  const panel = storedPanel(storage, 'aborted-upload', TAG_A)
  const result = runFollowUp({ action: 'confirm', panel, storage, session: authenticated('zhangsan'), serverTag: TAG_B, aborted: true })
  assert.deepEqual(result.calls, [], 'an aborted verification sends nothing')
  assert.equal(result.panel, panel, 'the panel stays as it was')
  assert.equal(upload.readUploadSession(TAG_A)?.id, 'aborted-upload', 'the record is not cleared on abort')
}

// --- two tabs: another tab's re-login never revives this tab's confirmation ----------------
{
  const tabA = new MemoryStorage()
  const tabB = new MemoryStorage()
  const panel = storedPanel(tabA, 'tab-a-upload', TAG_A)
  useStorage(tabB)
  upload.rememberUploadSession({ id: 'tab-b-upload' }, TAG_A)
  // Re-login issues TAG_B for the whole browser session; tab A missed the broadcast.
  const result = runFollowUp({ action: 'confirm', panel, storage: tabA, session: authenticated('lisi'), serverTag: TAG_B })
  assert.deepEqual(result.calls, [], 'the stale tab must not confirm the previous session upload')
  assert.equal(tabA.getItem(STORAGE_KEY), null, 'tab A drops its stale record locally')
  useStorage(tabB)
  assert.equal(upload.readUploadSession(TAG_B), null, 'tab B cannot recover the old upload either')
}

// --- source binding: App.vue must implement the same sequence -----------------------------
const appSource = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')

function sliceBetween(startMarker, endMarker) {
  const start = appSource.indexOf(startMarker)
  assert.ok(start >= 0, `App.vue must contain ${startMarker}`)
  const end = appSource.indexOf(endMarker, start + startMarker.length)
  assert.ok(end > start, `App.vue must contain ${endMarker} after ${startMarker}`)
  return appSource.slice(start, end)
}

function indexOrFail(body, marker, label) {
  const index = body.indexOf(marker)
  assert.ok(index >= 0, `${label} must contain ${marker}`)
  return index
}

const enterBody = sliceBetween('function enterUploadConfirmation(', 'function syncRecoveryRequired(')
assert.match(
  enterBody,
  /sessionTag:\s*normalizeUploadSessionTag\(saved\?\.sessionTag\)\s*\|\|\s*normalizeUploadSessionTag\(props\.uploadSessionTag\)/,
  'every panel records its creation tag (restored record tag first, then the live tag)',
)

const guardBody = sliceBetween('async function ensureUploadConfirmationOwnership(', 'function dropUploadConfirmation(')
assert.ok(guardBody.includes('confirmation.sessionTag'), 'the guard verifies the panel creation tag')
assert.equal(guardBody.includes('readUploadSession'), false, 'the guard must not depend on the current storage record')
assert.ok(guardBody.includes('uploadActionController.signal'), 'the verification is abortable with the panel actions')
assert.ok(guardBody.includes('uploadConfirmation.value !== confirmation'), 'a panel released during verification is not acted on')
assert.ok(guardBody.includes('stopped: true'), 'a released panel stops the action')

const dropBody = sliceBetween('function dropUploadConfirmation(', 'async function confirmUploadContinuation(')
for (const api of ['confirmReviewUpload', 'cancelReviewUpload', 'fetchReviewUpload']) {
  assert.equal(dropBody.includes(api), false, `dropping a panel locally must never call ${api}`)
}
assert.ok(dropBody.includes('forgetUploadSession'), 'dropping a panel clears the local record')
assert.ok(dropBody.includes('uploadConfirmation.value = null'), 'dropping a panel closes it locally')

const confirmBody = sliceBetween('async function confirmUploadContinuation(', 'async function discardUploadConfirmation(')
assert.ok(
  indexOrFail(confirmBody, 'await ensureUploadConfirmationOwnership(confirmation)', 'confirmUploadContinuation')
    < indexOrFail(confirmBody, 'confirmReviewUpload(confirmation.id', 'confirmUploadContinuation'),
  'confirmUploadContinuation verifies ownership before POSTing the confirmation',
)
assert.ok(
  indexOrFail(confirmBody, 'dropUploadConfirmation(confirmation, owned.message)', 'confirmUploadContinuation')
    < indexOrFail(confirmBody, 'confirmReviewUpload(confirmation.id', 'confirmUploadContinuation'),
  'confirmUploadContinuation drops a stale panel without confirming it',
)

const discardBody = sliceBetween('async function discardUploadConfirmation(', 'async function reconcileUploadConfirmation(')
assert.ok(
  indexOrFail(discardBody, 'await ensureUploadConfirmationOwnership(confirmation)', 'discardUploadConfirmation')
    < indexOrFail(discardBody, 'cancelReviewUpload(confirmation.id', 'discardUploadConfirmation'),
  'discardUploadConfirmation verifies ownership before DELETEing the upload',
)
assert.ok(
  indexOrFail(discardBody, 'dropUploadConfirmation(confirmation, owned.message)', 'discardUploadConfirmation')
    < indexOrFail(discardBody, 'cancelReviewUpload(confirmation.id', 'discardUploadConfirmation'),
  'discardUploadConfirmation drops a stale panel without deleting it',
)

const reconcileBody = sliceBetween('async function reconcileUploadConfirmation(', 'async function settleUploadConfirmation(')
assert.ok(
  indexOrFail(reconcileBody, 'await ensureUploadConfirmationOwnership(confirmation)', 'reconcileUploadConfirmation')
    < indexOrFail(reconcileBody, 'fetchReviewUpload(confirmation.id', 'reconcileUploadConfirmation'),
  'reconcileUploadConfirmation verifies ownership before querying the upload',
)
assert.ok(
  indexOrFail(reconcileBody, 'dropUploadConfirmation(confirmation, owned.message)', 'reconcileUploadConfirmation')
    < indexOrFail(reconcileBody, 'fetchReviewUpload(confirmation.id', 'reconcileUploadConfirmation'),
  'reconcileUploadConfirmation drops a stale panel without querying it',
)

console.log('upload confirmation tag: panel creation tag, follow-up verification, local-only failures and source binding passed')
