// R3 phase eight: the settings page must consume the backend AIOS status instead of the
// retired model connection fields.
//
// Rules covered:
// - GET /settings top-level aios {configured, handover_enabled, last_probe} is normalized;
//   untested / ok / failed / timeout stay distinguishable and checked_at is UTC or null.
// - review_ai still exists as an empty group: no legacy AI fields, no drafts, no PATCH,
//   no draft probe. The only probe is POST {mode:"saved"}, then a GET refreshes the
//   latest aios.last_probe.
// - Opening the page / loading settings only issues GET /settings; it never triggers inference.
// - AIOS upstream auth failures (AIOS_*) never ask the login gate to revalidate the platform
//   session, so an adapter key problem cannot log the user out.
// - F3: only 409 UPLOAD_SESSION_CHANGED requests an immediate platform-session refresh through
//   the existing gate listener, and the upload is never retried; GOC_IDENTITY_CONFLICT is not
//   treated as an upload-session change.
//
// No backend, browser or real network: axios gets a fake in-memory adapter.
// Run: node --test frontend/tests/aios-settings.test.mjs

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import axios from 'axios'
import { effectScope, ref } from 'vue'

const requests = []
const state = {
  aios: {
    configured: false,
    handover_enabled: false,
    last_probe: { status: 'untested', message: '尚未试调', checked_at: null },
  },
  reviewFields: [],
  postResult: { status: 'ok', message: 'AIOS 试调成功，已核对计算结果。' },
  postStatus: 200,
}

const clone = (value) => JSON.parse(JSON.stringify(value))

function settingsPayload() {
  return {
    aios: clone(state.aios),
    reload: { status: 'ok', message: '' },
    groups: [
      {
        key: 'review_ai',
        label: 'AIOS',
        version: 1,
        effective_version: 'eff-ai',
        file_version: 'file-ai',
        fields: clone(state.reviewFields),
      },
      { key: 'mail', label: '邮件通道', version: 1, effective_version: 'eff-mail', file_version: 'file-mail', fields: [] },
      { key: 'notifications', label: '通知策略', version: 1, effective_version: 'eff-notify', file_version: 'file-notify', fields: [] },
      { key: 'document_tools', label: '通用文档解析服务', version: 1, effective_version: 'eff-doc', file_version: 'file-doc', fields: [] },
      { key: 'review', label: '审核与任务', version: 1, effective_version: 'eff-review', file_version: 'file-review', fields: [] },
      { key: 'deployment', label: '部署参数', version: 1, effective_version: 'eff-dep', file_version: 'file-dep', fields: [] },
    ],
  }
}

axios.defaults.adapter = async (config) => {
  const method = String(config.method || 'get').toLowerCase()
  const url = String(config.url || '')
  const body = config.data ? JSON.parse(config.data) : undefined
  requests.push({ method, url, body })
  let data
  if (method === 'get' && url === '/settings') {
    data = settingsPayload()
  } else if (method === 'post' && url === '/settings/groups/review_ai/test') {
    data = { ...state.postResult }
    // The real backend updates aios.last_probe before returning, so the follow-up GET sees it.
    state.aios = {
      configured: true,
      handover_enabled: false,
      last_probe: { status: data.status, message: data.message, checked_at: '2026-12-14T08:00:00+00:00' },
    }
  } else if (method === 'patch' && url === '/settings/groups/review_ai') {
    throw new Error('review_ai must never be saved from the page')
  } else {
    throw new Error(`unexpected request ${method} ${url}`)
  }
  const response = { data, status: state.postStatus, statusText: 'OK', headers: {}, config }
  if (response.status < 200 || response.status >= 300) {
    throw new axios.AxiosError(`Request failed with status code ${response.status}`, 'ERR_BAD_REQUEST', config, null, response)
  }
  return response
}

const {
  AIOS_PROBE_STATUSES,
  aiosProbeStatusInfo,
  settingsAios,
  settingsAiosProbe,
  useSettings,
} = await import('../src/composables/useSettings.js')
const api = await import('../src/api/index.js')

const count = (method, url) => requests.filter((item) => item.method === method && item.url === url).length
const getCount = () => count('get', '/settings')

// --- status normalization -----------------------------------------------------------------
const untested = settingsAios({ aios: { configured: true, handover_enabled: false, last_probe: { status: 'untested', message: '尚未试调', checked_at: null } } })
assert.equal(untested.configured, true)
assert.equal(untested.handover_enabled, false)
assert.deepEqual(untested.last_probe, { status: 'untested', message: '尚未试调', checked_at: null })

for (const status of ['untested', 'ok', 'failed', 'timeout']) {
  assert.equal(settingsAiosProbe({ aios: { last_probe: { status, message: 'x', checked_at: null } } }).status, status)
  assert.equal(typeof AIOS_PROBE_STATUSES[status].label, 'string')
}
assert.deepEqual(aiosProbeStatusInfo('ok'), AIOS_PROBE_STATUSES.ok, 'ok keeps its own label')
assert.deepEqual(aiosProbeStatusInfo('timeout'), AIOS_PROBE_STATUSES.timeout, 'timeout is distinct from failure')
assert.deepEqual(aiosProbeStatusInfo('unexpected'), AIOS_PROBE_STATUSES.untested, 'unknown states fall back to untested')

const stale = settingsAiosProbe({
  aios: { last_probe: { status: 'failed', message: 42, checked_at: '2026-12-14T08:00:00' } },
})
assert.equal(stale.message, '', 'non-string messages are not rendered')
assert.equal(stale.checked_at, null, 'a non-UTC timestamp is not presented as a probe time')
const utc = settingsAiosProbe({ aios: { last_probe: { status: 'ok', message: 'ok', checked_at: '2026-12-14T08:00:00+00:00' } } })
assert.equal(utc.checked_at, '2026-12-14T08:00:00+00:00', 'UTC ISO timestamps are kept')
assert.equal(settingsAios(null).configured, false, 'a missing aios block is not reported as configured')

// --- review_ai: empty group, no save, no draft probe, saved probe refreshes GET -----------
const scope = effectScope()
const reviewSettings = scope.run(() => useSettings(ref('review_ai')))
await reviewSettings.load()
assert.equal(reviewSettings.loadError.value, '', 'settings should load')
assert.equal(getCount(), 1, 'opening the settings page only issues GET /settings')
assert.equal(requests.filter((item) => item.method === 'post').length, 0, 'loading settings must not trigger inference')
assert.equal(reviewSettings.group.value.key, 'review_ai')
assert.deepEqual(reviewSettings.group.value.fields, [], 'review_ai is present but has no editable fields')
assert.equal(reviewSettings.aios.value.configured, false)
assert.equal(reviewSettings.aiosProbe.value.status, 'untested')

// Injected drafts cannot turn an empty group into an edit or a PATCH.
reviewSettings.setDraft('AI_BASE_URL', { action: 'set', value: 'https://old.example/v1' })
reviewSettings.setDraft('AI_MODEL', { action: 'set', value: 'mimo-v2.5' })
assert.deepEqual(reviewSettings.edits.value, [], 'empty group never produces edits')
assert.equal(reviewSettings.dirty.value, false, 'empty group never becomes dirty')
await reviewSettings.save('live')
assert.equal(count('patch', '/settings/groups/review_ai'), 0, 'empty group never issues a PATCH')

// Draft mode is refused before any request; the saved probe is exactly {mode:"saved"}.
await reviewSettings.test('draft', '', { fields: ['AI_BASE_URL'] })
assert.equal(count('post', '/settings/groups/review_ai/test'), 0, 'a review_ai draft probe is not allowed')

const getsBeforeProbe = getCount()
await reviewSettings.test('saved', '')
assert.equal(count('post', '/settings/groups/review_ai/test'), 1, 'the saved probe is sent once')
assert.deepEqual(
  requests.find((item) => item.method === 'post' && item.url === '/settings/groups/review_ai/test').body,
  { mode: 'saved' },
  'the AIOS probe carries only mode:"saved"',
)
assert.equal(getCount(), getsBeforeProbe + 1, 'a completed probe refreshes GET /settings for the latest status')
assert.equal(reviewSettings.testOutcome.value.status, 'ok', 'the probe result is displayed')
assert.equal(reviewSettings.testError.value, null)
assert.equal(reviewSettings.aiosProbe.value.status, 'ok', 'the follow-up GET applies the latest probe state')
assert.equal(reviewSettings.aiosProbe.value.checked_at, '2026-12-14T08:00:00+00:00', 'the follow-up GET applies the probe time')

// The refreshed GET carries the new latest probe (simulated by the next payload below).
state.aios = {
  configured: true,
  handover_enabled: true,
  last_probe: { status: 'ok', message: 'AIOS 试调成功，已核对计算结果。', checked_at: '2026-12-14T08:00:00+00:00' },
}
await reviewSettings.load()
assert.equal(reviewSettings.aios.value.configured, true, 'configured is read from the refreshed payload')
assert.equal(reviewSettings.aios.value.handover_enabled, true, 'handover switch is read-only status')
assert.equal(reviewSettings.aiosProbe.value.status, 'ok', 'the latest probe state is refreshed')
assert.equal(reviewSettings.aiosProbe.value.checked_at, '2026-12-14T08:00:00+00:00')

// Failed / timeout probes remain distinguishable and do not become success.
for (const status of ['failed', 'timeout']) {
  state.aios = {
    configured: true,
    handover_enabled: false,
    last_probe: { status, message: `状态 ${status}`, checked_at: '2026-12-14T09:00:00Z' },
  }
  await reviewSettings.load()
  assert.equal(reviewSettings.aiosProbe.value.status, status)
  assert.notEqual(aiosProbeStatusInfo(status).label, AIOS_PROBE_STATUSES.ok.label)
}

// --- old backends with legacy AI fields: the page still hides them -------------------------
state.reviewFields = [
  { key: 'AI_BASE_URL', label: '服务地址', value: 'https://old.example/v1', type: 'string', source: 'web', status: 'available', apply_action: 'live' },
  { key: 'AI_MODEL', label: '模型', value: 'mimo-v2.5', type: 'string', source: 'web', status: 'available', apply_action: 'live' },
  { key: 'AI_API_KEY', label: 'API Key', secret: true, secret_configured: true, value: '', type: 'string', source: 'web', status: 'available', apply_action: 'live' },
  { key: 'AI_THINKING_TYPE', label: '思考模式', value: 'enabled', type: 'string', source: 'web', status: 'available', apply_action: 'live' },
  { key: 'AI_REASONING_EFFORT', label: '推理强度', value: 'low', type: 'string', source: 'web', status: 'available', apply_action: 'live' },
  { key: 'AI_MAX_RETRIES', label: '最多请求次数', value: 3, type: 'integer', source: 'web', status: 'available', apply_action: 'live' },
]
await reviewSettings.load()
assert.deepEqual(reviewSettings.group.value.fields, [], 'all retired model fields are filtered out')

// --- AIOS upstream auth failures do not revalidate / clear the platform login --------------
let authFailures = 0
const eject = api.observeBusinessAuthFailure(() => { authFailures += 1 })

state.reviewFields = []
state.postStatus = 502
state.postResult = { detail: { code: 'AIOS_ACCESS_DENIED', message: '上游拒绝了适配器凭证。' } }
await assert.rejects(() => api.testSettingsGroup('review_ai', { mode: 'saved' }), /502/)
assert.equal(authFailures, 0, 'a 502 AIOS_ACCESS_DENIED never asks the login gate to revalidate')

state.postStatus = 401
state.postResult = { detail: { code: 'AIOS_ACCESS_DENIED', message: '上游拒绝了适配器凭证。' } }
await assert.rejects(() => api.testSettingsGroup('review_ai', { mode: 'saved' }), /401/)
assert.equal(authFailures, 0, 'an upstream 401 with an AIOS code is not a platform session failure')

state.postStatus = 401
state.postResult = { detail: { code: 'AUTH_REQUIRED', message: '请先登录。' } }
await assert.rejects(() => api.testSettingsGroup('review_ai', { mode: 'saved' }), /401/)
assert.equal(authFailures, 1, 'a real platform 401 still revalidates the session')
eject()

scope.stop()

// --- F3: only 409 UPLOAD_SESSION_CHANGED refreshes the existing session listener ----------
const dispatched = []
globalThis.window = { dispatchEvent: (event) => { dispatched.push(event); return true } }
const authSession = await import('../src/auth/authSession.js')
assert.equal(authSession.requestAuthSessionRefresh(), true)
assert.equal(dispatched.length, 1)
assert.equal(dispatched[0].type, authSession.AUTH_SESSION_REFRESH_EVENT, 'the existing gate listener event is reused')

const recovery = await import('../src/lib/uploadRecovery.js')
assert.equal(recovery.isUploadSessionChanged({ response: { status: 409, data: { detail: { code: 'UPLOAD_SESSION_CHANGED' } } } }), true)
assert.equal(
  recovery.isUploadSessionChanged({ response: { status: 409, data: { detail: { code: 'GOC_IDENTITY_CONFLICT' } } } }),
  false,
  'an identity conflict must never trigger the upload-session refresh path',
)

const appSource = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')
const gateSource = readFileSync(new URL('../src/components/auth/AuthGate.vue', import.meta.url), 'utf8')
const checks = [...appSource.matchAll(/isUploadSessionChanged\(/g)].length
const guardedRefreshes = [...appSource.matchAll(/if \(isUploadSessionChanged\([^)]*\)\) \{\s*requestAuthSessionRefresh\(\)/g)].length
assert.ok(checks > 0, 'App.vue must keep handling upload session changes')
assert.equal(guardedRefreshes, checks, 'every 409 UPLOAD_SESSION_CHANGED branch refreshes the session first')
assert.equal(appSource.includes('GOC_IDENTITY_CONFLICT'), false, 'App.vue does not treat identity conflicts as upload changes')
assert.ok(
  gateSource.includes('window.addEventListener(AUTH_SESSION_REFRESH_EVENT, handleOtherTabAuthChange)'),
  'the gate reuses its existing session listener for the refresh',
)
assert.ok(
  gateSource.includes('window.removeEventListener(AUTH_SESSION_REFRESH_EVENT, handleOtherTabAuthChange)'),
  'the gate removes the listener on unmount',
)

function sliceBetween(source, startMarker, endMarker) {
  const start = source.indexOf(startMarker)
  assert.ok(start >= 0, `source must contain ${startMarker}`)
  const end = source.indexOf(endMarker, start + startMarker.length)
  assert.ok(end > start, `source must contain ${endMarker} after ${startMarker}`)
  return source.slice(start, end)
}

const abandonBody = sliceBetween(appSource, 'function abandonUploadAttempt(', '// 请求失败后的收尾')
assert.equal(abandonBody.includes('requestAuthSessionRefresh'), false, 'local ownership drops do not refresh the session')
const reportBody = sliceBetween(appSource, 'async function reportUploadFailure(', 'function showUploadQueuedToast(')
const changedIndex = reportBody.indexOf('if (isUploadSessionChanged(error)) {')
assert.ok(changedIndex >= 0)
assert.ok(
  reportBody.indexOf('requestAuthSessionRefresh()', changedIndex) > changedIndex,
  'reportUploadFailure refreshes the session on the 409 branch',
)
assert.equal(
  reportBody.slice(changedIndex, reportBody.indexOf('return', changedIndex)).includes('fetchReviewUpload'),
  false,
  'the 409 branch never retries or re-queries the upload',
)

console.log('aios settings: status, empty review_ai group, upstream auth isolation and F3 passed')
