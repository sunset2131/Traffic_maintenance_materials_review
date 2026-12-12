// Regression test for the settings split after the document-service cutover.
//
// Rules covered:
// - document_tools exposes only DOCUMENT_SERVICE_URL / DOCUMENT_SERVICE_TOKEN and its
//   draft probe/save carry exactly that pair with the current group versions.
// - ZIP_FILENAME_ENCODING lives in the review group, saves as a normal live field and
//   can restore the file value while staying editable.
// - A scoped document-service save never submits or clears review drafts (ZIP and its
//   neighbours remain isolated).
//
// The api module (../src/api/index.js) talks to axios; we install a fake adapter on the shared
// axios defaults before importing the composable, so no backend or browser is required.
//
// Run: node frontend/tests/settings-save-scope.test.mjs

import assert from 'node:assert/strict'
import axios from 'axios'
import { effectScope, ref } from 'vue'

const SERVICE_KEYS = ['DOCUMENT_SERVICE_URL', 'DOCUMENT_SERVICE_TOKEN']
const ROOT = 'https://docs.internal:18000/document/'
const ROTATED = 'http://docs.internal:18000/document/'

const requests = []
const state = {
  document: {
    version: 7,
    effective_version: 'eff-7',
    file_version: 'file-config-3',
    url: ROOT,
    tokenConfigured: true,
  },
  review: {
    version: 11,
    effective_version: 'eff-11',
    file_version: 'file-review-2',
    zip: 'gbk',
    zipSource: 'web',
    zipFileValue: 'gb18030',
    concurrency: 3,
  },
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
  field('DOCUMENT_SERVICE_URL', { label: '服务接口地址', value: state.document.url }),
  field('DOCUMENT_SERVICE_TOKEN', {
    label: '访问 Token',
    secret: true,
    value: '',
    secret_configured: state.document.tokenConfigured,
  }),
]

const reviewFields = () => [
  field('ZIP_FILENAME_ENCODING', {
    label: 'ZIP 文件名备用编码',
    value: state.review.zip,
    source: state.review.zipSource,
    file_value: state.review.zipFileValue,
  }),
  field('REVIEW_ITEM_CONCURRENCY', {
    label: '检查项并发',
    type: 'integer',
    minimum: 1,
    maximum: 8,
    value: state.review.concurrency,
  }),
]

const payload = () => ({
  reload: { pending: false },
  groups: [
    { key: 'review_ai', label: '审核 AI', version: 1, effective_version: 'eff-ai', file_version: 'file-ai', fields: [] },
    {
      key: 'document_tools',
      label: '通用文档解析服务',
      version: state.document.version,
      effective_version: state.document.effective_version,
      file_version: state.document.file_version,
      fields: documentFields(),
    },
    {
      key: 'review',
      label: '审核与任务',
      version: state.review.version,
      effective_version: state.review.effective_version,
      file_version: state.review.file_version,
      fields: reviewFields(),
    },
  ],
})

function applyChanges(group, changes) {
  for (const [key, change] of Object.entries(changes)) {
    if (group === 'document_tools') {
      if (key === 'DOCUMENT_SERVICE_TOKEN') {
        state.document.tokenConfigured = true
      } else if (change.action === 'restore_file') {
        state.document.url = ''
      } else {
        state.document.url = change.value
      }
      continue
    }
    if (key === 'ZIP_FILENAME_ENCODING') {
      if (change.action === 'restore_file') {
        state.review.zip = state.review.zipFileValue
        state.review.zipSource = 'file'
      } else {
        state.review.zip = change.value
        state.review.zipSource = 'web'
      }
    } else if (key === 'REVIEW_ITEM_CONCURRENCY') {
      state.review.concurrency = Number(change.value)
    }
  }
  const target = state[group === 'document_tools' ? 'document' : 'review']
  target.version += 1
  target.effective_version = `eff-${target.version}`
}

const assertVersions = (body, current) => {
  assert.equal(body.group_version, current.version, 'save must send the current group version')
  assert.equal(body.effective_version, current.effective_version, 'save must send the current effective version')
  assert.equal(body.file_version, current.file_version, 'save must send the current file version')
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
    assertVersions(body, state.document)
    applyChanges('document_tools', body.changes)
    data = payload()
  } else if (method === 'patch' && url === '/settings/groups/review') {
    assertVersions(body, state.review)
    applyChanges('review', body.changes)
    data = payload()
  } else if (method === 'post' && url === '/settings/groups/document_tools/test') {
    assert.equal(body.probe, 'document_service', 'the document probe must use probe=document_service')
    assert.equal(body.mode, 'draft', 'the draft probe must use draft mode')
    assertVersions(body, state.document)
    data = { status: 'ok', message: '就绪检查与合成 DOCX 解析通过。' }
  } else {
    throw new Error(`unexpected request ${method} ${url}`)
  }
  return { data, status: 200, statusText: 'OK', headers: {}, config }
}

const {
  DOCUMENT_SERVICE_FIELDS,
  DOCUMENT_SERVICE_PROBE,
  settingsFieldValue,
  settingsSection,
  useSettings,
} = await import('../src/composables/useSettings.js')

const saved = () => requests.filter((request) => request.method === 'patch')
const changedKeys = (request) => Object.keys(request.body.changes).sort()

assert.deepEqual(DOCUMENT_SERVICE_FIELDS, SERVICE_KEYS, 'document_tools exposes only the service pair')

const scope = effectScope()
const documentSettings = scope.run(() => useSettings(ref('document_tools')))
const reviewSettings = scope.run(() => useSettings(ref('review')))
await Promise.all([documentSettings.load(), reviewSettings.load()])
assert.equal(documentSettings.loadError.value, '', 'document settings should load')
assert.equal(reviewSettings.loadError.value, '', 'review settings should load')

// --- document_tools contains only the service pair ------------------------------------------
assert.deepEqual(
  documentSettings.group.value.fields.map((item) => item.key),
  SERVICE_KEYS,
  'document_tools must no longer contain local tool fields',
)
assert.equal(
  reviewSettings.group.value.fields.some((item) => item.key === 'ZIP_FILENAME_ENCODING'),
  true,
  'ZIP_FILENAME_ENCODING must be served by the review group',
)
const zipField = () => reviewSettings.group.value.fields.find((item) => item.key === 'ZIP_FILENAME_ENCODING')
assert.equal(settingsSection(zipField()), 'live', 'ZIP encoding must be a live field')
assert.equal(settingsFieldValue(zipField()), 'gbk', 'ZIP encoding should load its saved value')

// --- mixed drafts stay isolated ---------------------------------------------------------------
documentSettings.setDraft('DOCUMENT_SERVICE_URL', { action: 'set', value: ROTATED })
reviewSettings.setDraft('ZIP_FILENAME_ENCODING', { action: 'set', value: 'utf-8' })
reviewSettings.setDraft('REVIEW_ITEM_CONCURRENCY', { action: 'set', value: '5' })
assert.equal(documentSettings.documentServiceDirty.value, true, 'service drafts should be dirty')
assert.equal(reviewSettings.dirty.value, true, 'review drafts should be dirty')
assert.deepEqual(
  documentSettings.edits.value.map(({ field: item }) => item.key),
  ['DOCUMENT_SERVICE_URL'],
  'document drafts must not include review fields',
)

// 1) The scoped service save submits only drafted service fields and never blocks on review drafts.
await documentSettings.save('live', SERVICE_KEYS)
assert.equal(documentSettings.saveError.value, null, 'scoped save should succeed')
assert.equal(saved().length, 1, 'scoped save should issue exactly one PATCH')
assert.equal(saved()[0].url, '/settings/groups/document_tools', 'scoped save must target document_tools')
assert.deepEqual(changedKeys(saved()[0]), ['DOCUMENT_SERVICE_URL'], 'PATCH must contain only the drafted service field')
assert.equal(saved()[0].body.changes.DOCUMENT_SERVICE_URL.value, ROTATED, 'URL change should be sent')
assert.equal(saved()[0].body.changes.DOCUMENT_SERVICE_TOKEN, undefined, 'a scheme-only switch must not construct a Token')
assert.equal(documentSettings.documentServiceDirty.value, false, 'saved service drafts should be cleared')

// 2) Review drafts are untouched by the service save and still save as live fields.
assert.equal(reviewSettings.drafts.value.ZIP_FILENAME_ENCODING?.value, 'utf-8', 'ZIP draft must survive the service save')
assert.equal(reviewSettings.drafts.value.REVIEW_ITEM_CONCURRENCY?.value, '5', 'other review drafts must survive')
assert.equal(state.document.url, ROTATED, 'mock backend should have received the URL')
assert.equal(state.review.zip, 'gbk', 'mock backend must not receive the ZIP draft through the service save')
await reviewSettings.save('live')
assert.equal(reviewSettings.saveError.value, null, 'review save should succeed')
assert.equal(saved().length, 2, 'review save should issue one PATCH')
assert.equal(saved()[1].url, '/settings/groups/review', 'review save must target review')
assert.deepEqual(
  changedKeys(saved()[1]),
  ['REVIEW_ITEM_CONCURRENCY', 'ZIP_FILENAME_ENCODING'],
  'review save should carry the live ZIP draft and its neighbour',
)
assert.equal(saved()[1].body.changes.ZIP_FILENAME_ENCODING.value, 'utf-8', 'ZIP change should be sent')
assert.equal(state.review.zip, 'utf-8', 'mock backend should have saved the ZIP encoding')
assert.equal(reviewSettings.drafts.value.ZIP_FILENAME_ENCODING, undefined, 'saved ZIP draft should be cleared')
assert.equal(settingsFieldValue(zipField()), 'utf-8', 'ZIP field should show the saved value')

// --- ZIP restore keeps the field live and editable -------------------------------------------
reviewSettings.setDraft('ZIP_FILENAME_ENCODING', { action: 'restore_file' })
await reviewSettings.save('live')
assert.equal(reviewSettings.saveError.value, null, 'restore save should succeed')
assert.equal(saved().length, 3, 'restore save should issue one PATCH')
assert.deepEqual(
  changedKeys(saved()[2]),
  ['ZIP_FILENAME_ENCODING'],
  'restore save must only carry the ZIP field',
)
assert.equal(saved()[2].body.changes.ZIP_FILENAME_ENCODING.action, 'restore_file', 'restore action should be sent')
assert.equal(state.review.zip, 'gb18030', 'restore should fall back to the file value')
assert.equal(state.review.zipSource, 'file', 'restore should use the file source')
assert.equal(settingsFieldValue(zipField()), 'gb18030', 'restored ZIP value should be visible')
assert.equal(settingsSection(zipField()), 'live', 'restored ZIP field must stay editable')
assert.equal(reviewSettings.drafts.value.ZIP_FILENAME_ENCODING, undefined, 'restore draft should be cleared')

reviewSettings.setDraft('ZIP_FILENAME_ENCODING', { action: 'set', value: 'cp437' })
await reviewSettings.save('live')
assert.equal(saved().length, 4, 'editing after restore should issue one PATCH')
assert.equal(saved()[3].body.changes.ZIP_FILENAME_ENCODING.value, 'cp437', 'post-restore edit should be sent')
assert.equal(state.review.zip, 'cp437', 'post-restore edit should be saved')
assert.equal(settingsSection(zipField()), 'live', 'post-restore ZIP field must remain editable')

// --- Service draft probe still carries only the service pair ---------------------------------
documentSettings.setDraft('DOCUMENT_SERVICE_URL', { action: 'set', value: 'https://docs-new.internal/document/' })
await documentSettings.test('draft', '', { probe: DOCUMENT_SERVICE_PROBE, fields: DOCUMENT_SERVICE_FIELDS })
assert.equal(documentSettings.testError.value, null, 'the service draft probe should succeed')
const probe = requests.filter((item) => item.method === 'post').at(-1)
assert.equal(probe.body.probe, 'document_service', 'the probe uses the document-service probe')
assert.deepEqual(Object.keys(probe.body.changes), ['DOCUMENT_SERVICE_URL'], 'the probe carries only the service URL')
assert.equal(probe.body.changes.DOCUMENT_SERVICE_URL.value, 'https://docs-new.internal/document/', 'the probe carries the new URL')
assert.equal(probe.body.changes.ZIP_FILENAME_ENCODING, undefined, 'the probe must never carry ZIP settings')

scope.stop()
console.log('settings save scope: document pair, review ZIP save/restore and draft isolation passed')
