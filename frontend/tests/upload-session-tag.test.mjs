// Upload-recovery records are bound to the platform session's upload tag
// (X-Upload-Session-Tag, 32 lowercase hex, random per login, never an auth token).
//
// Rules covered:
// - A record may only be read with the exact tag of the live session.
// - Legacy (v1) records and records without a tag are discarded before any caller can
//   query/confirm/cancel the old upload.
// - A tag change, a missing tag or an invalid tag drops the record instead of keeping it.
// - Same-session refresh keeps the record usable; another login (new tag) does not.
// - Two tabs (separate sessionStorage) never revive each other's records after re-login.
// - 409 GOC_IDENTITY_CONFLICT maps to a friendly, non-retrying message.
//
// Run: node --test frontend/tests/upload-session-tag.test.mjs

import assert from 'node:assert/strict'
import { authErrorInfo } from '../src/auth/authSession.js'
import { verifyUploadSessionForRecovery } from '../src/lib/uploadRecovery.js'

const TAG_A = 'a'.repeat(32)
const TAG_B = '0123456789abcdef0123456789abcdef'
const KEY_V2 = 'handover.pendingUpload.v2'
const KEY_V1 = 'handover.pendingUpload.v1'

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

const storage = useStorage(new MemoryStorage())
const upload = await import('../src/lib/uploadSession.js')

// --- tag shape ---------------------------------------------------------------------------
assert.equal(upload.normalizeUploadSessionTag(TAG_A), TAG_A, 'a 32-char lowercase hex tag is valid')
assert.equal(upload.normalizeUploadSessionTag(`  ${TAG_A}  `), TAG_A, 'surrounding whitespace is tolerated')
assert.equal(upload.normalizeUploadSessionTag(TAG_A.toUpperCase()), '', 'uppercase tags are not accepted')
assert.equal(upload.normalizeUploadSessionTag(TAG_A.slice(0, 31)), '', 'a short tag is not accepted')
assert.equal(upload.normalizeUploadSessionTag(`${TAG_A}0`), '', 'an over-long tag is not accepted')
assert.equal(upload.normalizeUploadSessionTag(`${'g'.repeat(31)}0`), '', 'non-hex tags are not accepted')
assert.equal(upload.normalizeUploadSessionTag(null), '', 'missing tags are not accepted')
assert.equal(upload.normalizeUploadSessionTag({ tag: TAG_A }), '', 'non-string tags are not accepted')

// --- remembering requires a tag ----------------------------------------------------------
assert.equal(
  upload.rememberUploadSession({ id: 'u1', fileName: 'a.zip' }, ''),
  false,
  'an untagged record must not be written',
)
assert.equal(storage.getItem(KEY_V2), null, 'an untagged record must not reach storage')
assert.equal(
  upload.rememberUploadSession({ id: 'u1' }, TAG_A.toUpperCase()),
  false,
  'an invalid tag must not be persisted',
)
assert.equal(storage.getItem(KEY_V2), null, 'an invalid tag must not reach storage')
assert.equal(
  upload.rememberUploadSession({ id: '' }, TAG_A),
  false,
  'a record without an upload id must not be written',
)

assert.equal(upload.rememberUploadSession({ id: 'u1', fileName: 'a.zip' }, TAG_A), true, 'tagged records are written')
const saved = upload.readUploadSession(TAG_A)
assert.equal(saved?.id, 'u1', 'a matching tag returns the record')
assert.equal(saved?.sessionTag, TAG_A, 'the record keeps its session tag for later comparison')
assert.equal(typeof saved?.savedAt, 'number', 'the record still records when it was saved')

// --- mismatch / missing tag never yield a record ------------------------------------------
assert.equal(upload.readUploadSession(TAG_B), null, 'a record from another session must not be returned')
assert.equal(storage.getItem(KEY_V2), null, 'a mismatched record must be removed before any restore request')
assert.equal(upload.rememberUploadSession({ id: 'u2' }, TAG_A), true)
assert.equal(upload.readUploadSession(''), null, 'a missing session tag must not return a record')
assert.equal(storage.getItem(KEY_V2), null, 'a record is dropped when the live session has no tag')
assert.equal(upload.rememberUploadSession({ id: 'u3' }, TAG_A), true)
assert.equal(upload.readUploadSession(TAG_A.toUpperCase()), null, 'an invalid live tag must not return a record')
assert.equal(storage.getItem(KEY_V2), null, 'a record is dropped when the live tag is invalid')

// --- same-session refresh still recovers --------------------------------------------------
assert.equal(upload.rememberUploadSession({ id: 'u4', mode: 'full' }, TAG_A), true)
const refreshed = upload.readUploadSession(TAG_A)
assert.equal(refreshed?.id, 'u4', 'a refresh with the same tag must keep the record')
assert.equal(refreshed?.mode, 'full', 'the record keeps the upload intent for the retry action')
assert.equal(upload.readUploadSession(TAG_A)?.id, 'u4', 'a second read within the same session still returns the record')

// --- legacy and malformed records are discarded -------------------------------------------
storage.clear()
storage.setItem(KEY_V1, JSON.stringify({ id: 'legacy', mode: 'full', fileName: 'old.zip' }))
assert.equal(upload.readUploadSession(TAG_A), null, 'a v1 record must never be restored')
assert.equal(storage.getItem(KEY_V1), null, 'the v1 record is deleted so no later code can read it')

storage.clear()
storage.setItem(KEY_V2, JSON.stringify({ id: 'untagged', fileName: 'x.zip', savedAt: 1 }))
assert.equal(upload.readUploadSession(TAG_A), null, 'a v2 record without a tag must never be restored')
assert.equal(storage.getItem(KEY_V2), null, 'the untagged v2 record is deleted')

storage.clear()
storage.setItem(KEY_V2, '{not json')
assert.equal(upload.readUploadSession(TAG_A), null, 'corrupt storage must fail closed')
assert.equal(storage.getItem(KEY_V2), null, 'corrupt storage is cleared rather than retried')

storage.clear()
storage.setItem(KEY_V2, JSON.stringify({ id: 'wrongtag', sessionTag: TAG_B, savedAt: 1 }))
assert.equal(upload.readUploadSession(TAG_A), null, 'a record tagged with another session must never be restored')
assert.equal(storage.getItem(KEY_V2), null, 'the foreign record is deleted')

// --- new login drops legacy entries as well -----------------------------------------------
storage.clear()
storage.setItem(KEY_V1, JSON.stringify({ id: 'legacy' }))
assert.equal(upload.rememberUploadSession({ id: 'u5' }, TAG_A), true)
assert.equal(storage.getItem(KEY_V1), null, 'writing a new record also removes the legacy key')

// --- explicit forget keeps its id guard ---------------------------------------------------
storage.clear()
upload.rememberUploadSession({ id: 'keep' }, TAG_A)
upload.forgetUploadSession('other')
assert.equal(upload.readUploadSession(TAG_A)?.id, 'keep', 'a different id must not clear the current record')
upload.forgetUploadSession('keep')
assert.equal(upload.readUploadSession(TAG_A), null, 'the matching id clears the record')

storage.clear()
storage.setItem(KEY_V1, JSON.stringify({ id: 'legacy' }))
upload.rememberUploadSession({ id: 'u6' }, TAG_A)
storage.setItem(KEY_V1, JSON.stringify({ id: 'legacy' }))
upload.forgetUploadSession()
assert.equal(storage.getItem(KEY_V2), null, 'forgetting without an id clears the tagged record')
assert.equal(storage.getItem(KEY_V1), null, 'forgetting also clears the legacy record')

// --- two tabs: re-login in one tab must not revive the other tab's record ------------------
const tabA = new MemoryStorage()
const tabB = new MemoryStorage()
useStorage(tabA)
upload.rememberUploadSession({ id: 'tab-a-upload' }, TAG_A)
useStorage(tabB)
upload.rememberUploadSession({ id: 'tab-b-upload' }, TAG_A)
// The server session is re-issued on the next login (user switch): every tab sees TAG_B.
assert.equal(upload.readUploadSession(TAG_B), null, 'tab B must not restore the old session upload after re-login')
assert.equal(tabB.getItem(KEY_V2), null, 'tab B drops its stale record before any upload request')
useStorage(tabA)
assert.equal(upload.readUploadSession(TAG_B), null, 'tab A also refuses to restore the old session upload')
assert.equal(tabA.getItem(KEY_V2), null, 'tab A drops its stale record too')
// A record written by the new session is usable in both tabs.
upload.rememberUploadSession({ id: 'tab-a-new' }, TAG_B)
assert.equal(upload.readUploadSession(TAG_B)?.id, 'tab-a-new', 'the new session can still recover its own upload')
useStorage(storage)

// --- reset decision used by the auth gate -------------------------------------------------
assert.equal(upload.shouldResetUploadSession('', TAG_A), false, 'the first observation of a session must keep a valid record')
assert.equal(upload.shouldResetUploadSession(TAG_A, TAG_A), false, 'the same tag across a refresh must keep the record')
assert.equal(upload.shouldResetUploadSession(TAG_A, TAG_B), true, 'a changed tag must discard the record')
assert.equal(upload.shouldResetUploadSession(TAG_A, ''), true, 'losing the tag must discard the record once')
assert.equal(upload.shouldResetUploadSession(TAG_A, TAG_A.toUpperCase()), true, 'an invalid tag must discard the record')
assert.equal(upload.shouldResetUploadSession('', ''), false, 'an absent tag on the first observation is not a change')

// --- 409 identity conflict is friendly and never auto-retried -----------------------------
const conflict = authErrorInfo({
  response: { status: 409, data: { detail: { code: 'GOC_IDENTITY_CONFLICT', message: 'raw upstream detail' } } },
})
assert.equal(conflict.status, 409, 'the conflict status is preserved for callers')
assert.equal(conflict.code, 'GOC_IDENTITY_CONFLICT', 'the conflict code is preserved for callers')
assert(conflict.message.includes('核实'), 'the conflict message tells the user to verify the account on site')
assert.equal(/raw upstream detail/.test(conflict.message), false, 'upstream detail must not be echoed')
assert.equal(/admin|张三|zhangsan/.test(conflict.message), false, 'the conflict must not leak another account')
assert.equal(authErrorInfo({ response: { status: 409, data: {} } }).message.includes('核实'), true, 'a bare 409 is still a conflict')

// --- restore gate: verify first, then (and only then) touch the upload API -----------------
// Reproduces the App sequence: read with the live tag, verify the server's tag, only then
// query the upload. Missed broadcasts, 409 aftermaths and upgraded leftovers must leave the
// upload API untouched.
function attemptRecovery({ liveTag, session, serverTag }) {
  const calls = []
  const saved = upload.readUploadSession(liveTag)
  if (!saved) return { calls, saved: null }
  const decision = verifyUploadSessionForRecovery(saved, session, serverTag)
  if (!decision.ok) {
    upload.forgetUploadSession(saved.id)
    return { calls, saved, decision }
  }
  calls.push(['fetch', saved.id])
  return { calls, saved, decision }
}

const authenticated = (username) => ({ state: 'authenticated', username, display_name: username, user_id: null })

// The pure gate rejects every record that cannot prove it belongs to the live session.
assert.equal(verifyUploadSessionForRecovery(null, authenticated('zhangsan'), TAG_A).reason, 'missing-record')
assert.equal(
  verifyUploadSessionForRecovery({ id: 'x' }, authenticated('zhangsan'), TAG_A).reason,
  'legacy-record',
  'a record without its own tag is refused even if the live tag is valid',
)
assert.equal(
  verifyUploadSessionForRecovery({ id: 'x', sessionTag: TAG_A }, { state: 'anonymous' }, TAG_A).reason,
  'anonymous',
  'an anonymous session can never own a record',
)
assert.equal(
  verifyUploadSessionForRecovery({ id: 'x', sessionTag: TAG_A }, authenticated('zhangsan'), TAG_A).ok,
  true,
  'a matching record is allowed to proceed',
)

// 1) Same-session refresh: the record stays and the upload is queried once.
useStorage(new MemoryStorage())
upload.rememberUploadSession({ id: 'same-session' }, TAG_A)
const refreshedRecovery = attemptRecovery({ liveTag: TAG_A, session: authenticated('zhangsan'), serverTag: TAG_A })
assert.deepEqual(refreshedRecovery.calls, [['fetch', 'same-session']], 'a same-session refresh may query its upload')
assert.equal(refreshedRecovery.decision.ok, true)

// 2) Missed broadcast (another tab logged in as someone else): verify by server tag, never query.
const tabMissedBroadcast = new MemoryStorage()
useStorage(tabMissedBroadcast)
upload.rememberUploadSession({ id: 'old-session-upload' }, TAG_A)
const missed = attemptRecovery({ liveTag: TAG_A, session: authenticated('lisi'), serverTag: TAG_B })
assert.deepEqual(missed.calls, [], 'a stale tab must not query the previous session upload')
assert.equal(missed.decision.ok, false)
assert.equal(missed.decision.reason, 'tag-mismatch')
assert.equal(tabMissedBroadcast.getItem(KEY_V2), null, 'the stale record is dropped before any request')

// 3) 409 aftermath: the server already revoked the old session, the browser is anonymous.
const tabAfterConflict = new MemoryStorage()
useStorage(tabAfterConflict)
upload.rememberUploadSession({ id: 'conflict-upload' }, TAG_A)
const afterConflict = attemptRecovery({ liveTag: TAG_A, session: { state: 'anonymous' }, serverTag: '' })
assert.deepEqual(afterConflict.calls, [], 'an anonymous session must not query a previous upload')
assert.equal(afterConflict.decision.reason, 'anonymous')
assert.equal(tabAfterConflict.getItem(KEY_V2), null, 'the record is cleared after the failed switch')

// 4) Missing header (proxy stripped it): fail closed instead of guessing ownership.
const tabNoHeader = new MemoryStorage()
useStorage(tabNoHeader)
upload.rememberUploadSession({ id: 'no-header' }, TAG_A)
const noHeader = attemptRecovery({ liveTag: TAG_A, session: authenticated('zhangsan'), serverTag: '' })
assert.deepEqual(noHeader.calls, [], 'a missing tag header must not fall back to querying the upload')
assert.equal(noHeader.decision.reason, 'missing-tag')

// 5) Upgraded leftover: the v1 record has no tag, so it is never even readable.
const tabUpgrade = new MemoryStorage()
useStorage(tabUpgrade)
tabUpgrade.setItem(KEY_V1, JSON.stringify({ id: 'upgraded-leftover', mode: 'full' }))
const upgraded = attemptRecovery({ liveTag: TAG_A, session: authenticated('zhangsan'), serverTag: TAG_A })
assert.deepEqual(upgraded.calls, [], 'an upgraded (v1) record must not query the upload')
assert.equal(upgraded.saved, null)
assert.equal(tabUpgrade.getItem(KEY_V1), null, 'the upgraded leftover is removed')

// 6) A v2 record without a tag (hand-crafted/older build) is also never queried.
const tabUntagged = new MemoryStorage()
useStorage(tabUntagged)
tabUntagged.setItem(KEY_V2, JSON.stringify({ id: 'untagged-restore', savedAt: 1 }))
const untagged = attemptRecovery({ liveTag: TAG_A, session: authenticated('zhangsan'), serverTag: TAG_A })
assert.deepEqual(untagged.calls, [], 'an untagged v2 record must not query the upload')
assert.equal(untagged.saved, null)
useStorage(storage)

console.log('upload session tag: per-session binding, legacy cleanup, restore gate and 409 mapping passed')
