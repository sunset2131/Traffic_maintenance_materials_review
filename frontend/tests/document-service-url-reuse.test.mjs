// Targeted regression test for reusing the saved document-service Token when only the
// URL scheme switches (http://127.0.0.1:18000 -> https://127.0.0.1:18000 and back).
//
// Rules covered:
// - The saved Token is reusable only when it is configured, set from the web and not
//   deployment-locked.
// - A URL draft keeps that Token when the normalized host, effective port (http 80 /
//   https 443) and path (one trailing slash ignored) are unchanged.
// - Host/port/path changes, a non-web Token or an unconfigured Token still warn.
// - A draft probe / save for such a switch submits the URL only and never echoes or
//   constructs the Token.
//
// No backend, browser or document service is required: axios gets a fake adapter.
// Run: node frontend/tests/document-service-url-reuse.test.mjs

import assert from 'node:assert/strict'
import axios from 'axios'
import { effectScope, ref } from 'vue'

const SERVICE_KEYS = ['DOCUMENT_SERVICE_URL', 'DOCUMENT_SERVICE_TOKEN']
const REQUESTS = []

const state = {
  groupVersion: 3,
  effectiveVersion: 'eff-3',
  fileVersion: 'file-3',
  url: 'https://127.0.0.1:18000',
}

const field = (key, extra) => ({
  key,
  label: key,
  type: 'string',
  advanced: false,
  source: 'web',
  status: 'available',
  apply_action: 'live',
  secret: false,
  secret_configured: false,
  pending: false,
  ...extra,
})

const settingsPayload = () => ({
  reload: { pending: false },
  groups: [{
    key: 'document_tools',
    label: '通用文档解析服务',
    version: state.groupVersion,
    effective_version: state.effectiveVersion,
    file_version: state.fileVersion,
    fields: [
      field('DOCUMENT_SERVICE_URL', { label: '服务接口地址', value: state.url }),
      field('DOCUMENT_SERVICE_TOKEN', { label: '访问 Token', secret: true, value: '', secret_configured: true }),
    ],
  }],
})

axios.defaults.adapter = async (config) => {
  const method = String(config.method || 'get').toLowerCase()
  const url = String(config.url || '')
  const body = config.data ? JSON.parse(config.data) : undefined
  REQUESTS.push({ method, url, body })
  if (method === 'get' && url === '/settings') {
    return { data: settingsPayload(), status: 200, statusText: 'OK', headers: {}, config }
  }
  if (method === 'post' && url === '/settings/groups/document_tools/test') {
    return { data: { status: 'ok', message: '就绪检查与合成 DOCX 解析通过。' }, status: 200, statusText: 'OK', headers: {}, config }
  }
  if (method === 'patch' && url === '/settings/groups/document_tools') {
    assert.equal(body.group_version, state.groupVersion, 'save must send the current group version')
    assert.equal(body.effective_version, state.effectiveVersion, 'save must send the current effective version')
    assert.equal(body.file_version, state.fileVersion, 'save must send the current file version')
    const urlChange = body.changes?.DOCUMENT_SERVICE_URL
    if (urlChange?.action === 'set') state.url = urlChange.value
    state.groupVersion += 1
    state.effectiveVersion = `eff-${state.groupVersion}`
    return { data: settingsPayload(), status: 200, statusText: 'OK', headers: {}, config }
  }
  throw new Error(`unexpected request ${method} ${url}`)
}

const {
  DOCUMENT_SERVICE_FIELDS,
  DOCUMENT_SERVICE_PROBE,
  documentServiceAddressChange,
  documentServicePairingHint,
  documentServiceTokenReusable,
  settingsFieldValue,
  useSettings,
} = await import('../src/composables/useSettings.js')

// --- 1. Address comparison --------------------------------------------------------------------
const change = (current, next) => documentServiceAddressChange(current, next)

assert.equal(change('https://127.0.0.1:18000', 'http://127.0.0.1:18000'), 'scheme', 'HTTPS -> HTTP on the same explicit port is a scheme-only switch')
assert.equal(change('http://127.0.0.1:18000', 'https://127.0.0.1:18000'), 'scheme', 'HTTP -> HTTPS on the same explicit port is a scheme-only switch')
assert.equal(change('https://127.0.0.1:18000/', 'http://127.0.0.1:18000'), 'scheme', 'one trailing slash is ignored')
assert.equal(change('https://DOCS.internal:18000/a', 'http://docs.internal.:18000/a/'), 'scheme', 'host case and one trailing dot are normalized')
assert.equal(change('https://[::1]:18000', 'http://[::1]:18000'), 'scheme', 'IPv6 literal keeps the same effective port')
assert.equal(change('https://127.0.0.1:18000', 'https://127.0.0.1:18000/'), 'same', 'normalized-equal addresses must not look like a change')
assert.equal(change('https://docs.internal:443/document', 'https://docs.internal/document'), 'same', 'explicit default port equals the implicit one')
assert.equal(change('http://docs.internal:80', 'http://docs.internal/'), 'same', 'HTTP default port is 80')
assert.equal(change('https://127.0.0.1', 'http://127.0.0.1'), 'other', 'HTTPS 443 -> HTTP 80 changes the effective port')
assert.equal(change('https://127.0.0.1:18000', 'http://127.0.0.1:18001'), 'other', 'a port change is not a scheme switch')
assert.equal(change('https://docs.internal/document/', 'http://docs-other.internal/document/'), 'other', 'a host change is not a scheme switch')
assert.equal(change('https://docs.internal/document/', 'http://docs.internal/other/'), 'other', 'a path change is not a scheme switch')
assert.equal(change('https://docs.internal/document//', 'https://docs.internal/document'), 'other', 'only one trailing slash is ignored')
assert.equal(change('https://docs.internal/document/', 'https://docs.internal/document/?x=1'), 'other', 'a query makes the address incomparable')
assert.equal(change('https://docs.internal/document/', 'ftp://docs.internal/document'), 'other', 'only HTTP(S) is accepted')
assert.equal(change('https://docs.internal/document/', 'not a url'), 'other', 'invalid addresses are incomparable')

// --- 2. Token reusability ---------------------------------------------------------------------
const tokenField = (extra) => field('DOCUMENT_SERVICE_TOKEN', { secret: true, secret_configured: true, ...extra })
assert.equal(documentServiceTokenReusable(tokenField()), true, 'a configured web Token is reusable')
assert.equal(documentServiceTokenReusable(tokenField({ source: 'db_override' })), true, 'page overrides count as web')
assert.equal(documentServiceTokenReusable(tokenField({ secret_configured: false })), false, 'an unconfigured Token is not reusable')
assert.equal(documentServiceTokenReusable(tokenField({ source: 'file' })), false, 'a file Token is not reusable')
assert.equal(documentServiceTokenReusable(tokenField({ source: 'process' })), false, 'a deployment-locked Token is not reusable')
assert.equal(documentServiceTokenReusable(tokenField({ locked: true })), false, 'an explicitly locked Token is not reusable')
assert.equal(documentServiceTokenReusable(field('DOCUMENT_SERVICE_URL', { value: 'https://127.0.0.1:18000' })), false, 'only the Token field is reusable')
assert.equal(documentServiceTokenReusable(undefined), false, 'a missing field is not reusable')

// --- 3. Pairing hint --------------------------------------------------------------------------
const urlField = field('DOCUMENT_SERVICE_URL', { value: 'https://127.0.0.1:18000' })
const hint = (nextUrl, { tokenDraft, urlDraft, token = tokenField() } = {}) => documentServicePairingHint({
  urlField,
  tokenField: token,
  urlDraft: urlDraft ?? { action: 'set', value: nextUrl },
  tokenDraft,
})
const schemeSwitch = hint('http://127.0.0.1:18000')
assert.equal(schemeSwitch.warning, '', 'scheme-only switch must not ask for a new Token')
assert.match(schemeSwitch.note, /继续使用已保存的访问 Token/, 'scheme-only switch should explain that the saved Token is reused')
assert.match(schemeSwitch.note, /HTTP 为明文传输/, 'switching to HTTP should mention plaintext transport')
assert.equal(hint('http://127.0.0.1:18000', { token: tokenField({ source: 'file' }) }).warning,
  '更换服务地址时请重新填写访问 Token，或恢复匹配的文件配置。', 'an unusable saved Token still requires a new one')
assert.equal(hint('http://127.0.0.1:18001').warning, '更换服务地址时请重新填写访问 Token，或恢复匹配的文件配置。', 'a port change still requires a new Token')
assert.equal(hint('http://127.0.0.1').warning,
  '更换服务地址时请重新填写访问 Token，或恢复匹配的文件配置。', 'HTTPS 443 -> HTTP 80 still requires a new Token')
assert.equal(hint('http://other.internal:18000').warning, '更换服务地址时请重新填写访问 Token，或恢复匹配的文件配置。', 'a host change still requires a new Token')
assert.equal(hint('http://127.0.0.1:18000/other').warning, '更换服务地址时请重新填写访问 Token，或恢复匹配的文件配置。', 'a path change still requires a new Token')
assert.deepEqual(hint('https://127.0.0.1:18000/'), { warning: '', note: '' }, 'normalized-equal addresses must not warn or add a note')
assert.deepEqual(hint('https://127.0.0.1:18000/', { token: tokenField({ source: 'file' }) }),
  { warning: '', note: '' }, 'normalization alone does not change the file credential binding')
assert.equal(
  hint('http://127.0.0.1:18000', { tokenDraft: { action: 'restore_file' } }).warning,
  '更换服务地址时请填写新的访问 Token，不能沿用文件中的不同凭证。',
  'pairing with a file restore is still rejected',
)
assert.equal(
  hint('http://127.0.0.1:18000', { tokenDraft: { action: 'set', value: 'typed' } }).warning,
  '',
  'a newly typed Token needs no extra warning',
)
assert.deepEqual(
  documentServicePairingHint({ urlField, tokenField: tokenField(), urlDraft: { action: 'restore_file' }, tokenDraft: { action: 'restore_file' } }),
  { warning: '', note: '' },
  'a paired restore of URL and Token stays allowed',
)
assert.equal(
  documentServicePairingHint({ urlField, tokenField: tokenField(), urlDraft: { action: 'restore_file' }, tokenDraft: undefined }).warning,
  '恢复服务地址时请同时恢复访问 Token，避免凭证与地址错配。',
  'restoring only the URL still requires the paired Token restore',
)
assert.deepEqual(documentServicePairingHint({ urlField, tokenField: tokenField(), urlDraft: undefined, tokenDraft: undefined }),
  { warning: '', note: '' }, 'no drafts means no hint')

// --- 4. Draft probe and scoped save submit the URL only --------------------------------------
const scope = effectScope()
const settings = scope.run(() => useSettings(ref('document_tools')))
await settings.load()
assert.equal(settings.loadError.value, '', 'settings should load')
const loadedToken = settings.group.value.fields.find((item) => item.key === 'DOCUMENT_SERVICE_TOKEN')
assert.equal(settingsFieldValue(loadedToken), '', 'the saved Token is never echoed into the page')
assert.equal(settings.documentServiceDirty.value, false, 'a fresh page has no service draft')

settings.setDraft('DOCUMENT_SERVICE_URL', { action: 'set', value: 'http://127.0.0.1:18000' })
const draftHint = documentServicePairingHint({
  urlField: settings.group.value.fields.find((item) => item.key === 'DOCUMENT_SERVICE_URL'),
  tokenField: loadedToken,
  urlDraft: settings.drafts.value.DOCUMENT_SERVICE_URL,
  tokenDraft: settings.drafts.value.DOCUMENT_SERVICE_TOKEN,
})
assert.equal(draftHint.warning, '', 'the live draft must not show the re-enter-Token warning')
assert.equal(settings.documentServiceDirty.value, true, 'the URL draft is the only service change')

await settings.test('draft', '', { probe: DOCUMENT_SERVICE_PROBE, fields: DOCUMENT_SERVICE_FIELDS })
assert.equal(settings.testError.value, null, 'the draft probe should succeed')
const probe = REQUESTS.filter((item) => item.method === 'post').at(-1)
assert.equal(probe.body.probe, 'document_service', 'the draft probe uses the document-service probe')
assert.equal(probe.body.mode, 'draft', 'the draft probe uses the draft mode')
assert.deepEqual(Object.keys(probe.body.changes), ['DOCUMENT_SERVICE_URL'], 'the draft probe submits the URL only')
assert.equal(probe.body.changes.DOCUMENT_SERVICE_URL.value, 'http://127.0.0.1:18000', 'the draft probe carries the new URL')
assert.equal(probe.body.changes.DOCUMENT_SERVICE_TOKEN, undefined, 'the draft probe must not construct a Token')

await settings.save('live', SERVICE_KEYS)
assert.equal(settings.saveError.value, null, 'the scoped save should succeed')
const patch = REQUESTS.filter((item) => item.method === 'patch').at(-1)
assert.deepEqual(Object.keys(patch.body.changes), ['DOCUMENT_SERVICE_URL'], 'the save submits the URL only')
assert.equal(patch.body.changes.DOCUMENT_SERVICE_URL.value, 'http://127.0.0.1:18000', 'the save carries the new URL')
assert.equal(patch.body.changes.DOCUMENT_SERVICE_TOKEN, undefined, 'the save must not construct a Token')
assert.equal(settings.documentServiceDirty.value, false, 'the saved URL draft is cleared')
assert.equal(settings.drafts.value.DOCUMENT_SERVICE_TOKEN, undefined, 'no Token draft is created')
assert.equal(settings.group.value.fields.find((item) => item.key === 'DOCUMENT_SERVICE_URL').value, 'http://127.0.0.1:18000')
assert.equal(
  settings.group.value.fields.find((item) => item.key === 'DOCUMENT_SERVICE_TOKEN').secret_configured,
  true,
  'the saved Token stays configured after the URL-only save',
)
assert(REQUESTS.every((item) => !('DOCUMENT_SERVICE_TOKEN' in (item.body?.changes || {}))), 'no request may carry a Token change')

scope.stop()
console.log('document service URL reuse: 4 groups passed')
