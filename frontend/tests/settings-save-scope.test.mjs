// Targeted regression test for 保存服务设置 (document_tools group).
//
// The service button must PATCH only DOCUMENT_SERVICE_URL / DOCUMENT_SERVICE_TOKEN even when
// the page also holds drafts for local doc tools (LibreOffice path, timeouts...), and those
// local drafts must stay editable/savable afterwards. The generic section save keeps sending
// every draft of the section.
//
// The api module (../src/api/index.js) talks to axios; we install a fake adapter on the shared
// axios defaults before importing the composable, so no backend or browser is required.
//
// Run: node frontend/tests/settings-save-scope.test.mjs

import assert from 'node:assert/strict'
import axios from 'axios'
import { effectScope, ref } from 'vue'

const SERVICE_KEYS = ['DOCUMENT_SERVICE_URL', 'DOCUMENT_SERVICE_TOKEN']
const ROOT = 'https://docs.internal/document/'
const ROTATED = 'https://docs-new.internal/document/'
const TOKEN = 'RotatedToken-9'

const requests = []
const state = {
  version: 7,
  effective_version: 'eff-7',
  file_version: 'file-config-3',
  values: {
    DOCUMENT_SERVICE_URL: ROOT,
    DOCUMENT_SERVICE_TOKEN: '',
    LIBREOFFICE_PATH: '',
    ANTIWORD_MAP: 'UTF-8.txt',
    OFFICE_AUTOMATION_TIMEOUT: 60,
  },
  tokenConfigured: true,
  fileUrl: 'https://file.internal/document/',
}

const field = (key, extra) => ({
  key,
  label: key,
  type: 'string',
  source: 'web',
  status: 'available',
  apply_action: 'live',
  secret: false,
  secret_configured: false,
  pending: false,
  ...extra,
})

const documentFields = () => [
  field('DOCUMENT_SERVICE_URL', { label: '服务接口地址', value: state.values.DOCUMENT_SERVICE_URL }),
  field('DOCUMENT_SERVICE_TOKEN', {
    label: '访问 Token',
    secret: true,
    value: '',
    secret_configured: state.tokenConfigured,
  }),
  field('LIBREOFFICE_PATH', { label: 'LibreOffice 路径', value: state.values.LIBREOFFICE_PATH }),
  field('ANTIWORD_MAP', { label: 'Antiword 字符映射', value: state.values.ANTIWORD_MAP }),
  field('OFFICE_AUTOMATION_TIMEOUT', {
    label: 'Office 转换超时（秒）',
    type: 'integer',
    minimum: 10,
    maximum: 600,
    value: state.values.OFFICE_AUTOMATION_TIMEOUT,
  }),
]

const payload = () => ({
  reload: { pending: false },
  groups: [
    { key: 'review_ai', label: '审核 AI', version: 1, effective_version: 'eff-ai', file_version: 'file-ai', fields: [] },
    {
      key: 'document_tools',
      label: '通用文档解析服务',
      version: state.version,
      effective_version: state.effective_version,
      file_version: state.file_version,
      fields: documentFields(),
    },
  ],
})

function applyChanges(changes) {
  for (const [key, change] of Object.entries(changes)) {
    if (change.action === 'restore_file') {
      if (key === 'DOCUMENT_SERVICE_URL') state.values[key] = state.fileUrl
      else if (key === 'DOCUMENT_SERVICE_TOKEN') state.tokenConfigured = false
      else state.values[key] = ''
      continue
    }
    if (key === 'DOCUMENT_SERVICE_TOKEN') state.tokenConfigured = true
    else state.values[key] = change.value
  }
  state.version += 1
  state.effective_version = `eff-${state.version}`
}

axios.defaults.adapter = async (config) => {
  const method = String(config.method || 'get').toLowerCase()
  const url = String(config.url || '')
  const body = config.data ? JSON.parse(config.data) : undefined
  requests.push({ method, url, body })
  let data
  if (method === 'get' && url === '/settings') {
    data = payload()
  } else if (method === 'patch' && url === '/settings/groups/document_tools') {
    assert.equal(body.group_version, state.version, 'save must send the current group version')
    assert.equal(body.effective_version, state.effective_version, 'save must send the current effective version')
    assert.equal(body.file_version, state.file_version, 'save must send the current file version')
    applyChanges(body.changes)
    data = payload()
  } else {
    throw new Error(`unexpected request ${method} ${url}`)
  }
  return { data, status: 200, statusText: 'OK', headers: {}, config }
}

const { useSettings } = await import('../src/composables/useSettings.js')

const saved = () => requests.filter((request) => request.method === 'patch')
const changedKeys = (request) => Object.keys(request.body.changes).sort()

const scope = effectScope()
const settings = scope.run(() => useSettings(ref('document_tools')))
await settings.load()
assert.equal(settings.loadError.value, '', 'settings should load')
assert.equal(settings.group.value.key, 'document_tools', 'document_tools group should be active')

// --- Mixed drafts: service fields + local doc tools, one local draft invalid. -------------------
settings.setDraft('DOCUMENT_SERVICE_URL', { action: 'set', value: ROTATED })
settings.setDraft('DOCUMENT_SERVICE_TOKEN', { action: 'set', value: TOKEN })
settings.setDraft('LIBREOFFICE_PATH', { action: 'set', value: '/opt/libreoffice/program/soffice' })
settings.setDraft('OFFICE_AUTOMATION_TIMEOUT', { action: 'set', value: 'soon' })
assert.equal(settings.documentServiceDirty.value, true, 'service drafts should be dirty')
assert.equal(settings.dirty.value, true, 'mixed drafts should be dirty')

// 1) 保存服务设置 must carry only the service pair and must not be blocked by the bad local draft.
const scopedSave = await settings.save('live', SERVICE_KEYS)
assert.equal(settings.saveError.value, null, 'scoped save should succeed despite the unrelated invalid draft')
assert.equal(saved().length, 1, 'scoped save should issue exactly one PATCH')
assert.deepEqual(changedKeys(saved()[0]), [...SERVICE_KEYS].sort(), 'PATCH must contain only the service fields')
assert.equal(saved()[0].body.changes.DOCUMENT_SERVICE_URL.value, ROTATED, 'URL change should be sent')
assert.equal(saved()[0].body.changes.DOCUMENT_SERVICE_TOKEN.value, TOKEN, 'Token change should be sent once')
assert.equal(scopedSave, undefined)

// 2) Only the drafts that were submitted are cleared.
assert.equal(settings.documentServiceDirty.value, false, 'service drafts should be cleared after the save')
assert.deepEqual(settings.group.value.fields.find((item) => item.key === 'DOCUMENT_SERVICE_URL').value, ROTATED)
assert.equal(settings.drafts.value.DOCUMENT_SERVICE_URL, undefined, 'saved URL draft should be removed')
assert.equal(settings.drafts.value.DOCUMENT_SERVICE_TOKEN, undefined, 'saved Token draft should be removed')
assert.equal(
  settings.drafts.value.LIBREOFFICE_PATH?.value,
  '/opt/libreoffice/program/soffice',
  'unsaved local draft must survive the service save',
)
assert.equal(
  settings.drafts.value.OFFICE_AUTOMATION_TIMEOUT?.value,
  'soon',
  'invalid local draft must survive the service save',
)
assert.equal(settings.dirty.value, true, 'local drafts keep the group dirty')

// 3) The leftover local drafts can still be saved by the normal section save.
settings.setDraft('OFFICE_AUTOMATION_TIMEOUT', { action: 'set', value: '15' })
await settings.save('live')
assert.equal(saved().length, 2, 'generic save should issue another PATCH')
assert.deepEqual(changedKeys(saved()[1]), ['LIBREOFFICE_PATH', 'OFFICE_AUTOMATION_TIMEOUT'], 'leftover local drafts should be sent')
assert.equal(settings.dirty.value, false, 'generic save clears the section drafts')
assert.equal(settings.drafts.value.LIBREOFFICE_PATH, undefined, 'generic save clears the local draft')

// 4) Generic save behaviour is unchanged: a section save still carries every live draft at once.
settings.setDraft('DOCUMENT_SERVICE_URL', { action: 'set', value: 'https://docs-mixed.internal/document/' })
settings.setDraft('ANTIWORD_MAP', { action: 'set', value: '8859-1.txt' })
await settings.save('live')
assert.equal(saved().length, 3, 'unscoped save should still save the whole section')
assert.deepEqual(
  changedKeys(saved()[2]),
  ['ANTIWORD_MAP', 'DOCUMENT_SERVICE_URL'],
  'unscoped save keeps submitting services together with local fields',
)
assert.equal(settings.documentServiceDirty.value, false, 'generic save clears service drafts too')

// 5) The scoped save ignores drafts outside its field set instead of sending them.
settings.setDraft('LIBREOFFICE_PATH', { action: 'set', value: '/usr/bin/libreoffice' })
await settings.save('live', SERVICE_KEYS)
assert.equal(saved().length, 3, 'scoped save with no service change must not send a request')
assert.equal(settings.drafts.value.LIBREOFFICE_PATH?.value, '/usr/bin/libreoffice', 'out-of-scope draft stays')
assert.equal(settings.documentServiceDirty.value, false, 'out-of-scope draft is not reported as a service change')

scope.stop()
console.log('settings save scope: 5 scenarios passed')
