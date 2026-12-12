// Regression test for container-managed deployment fields and deployment_mode.
//
// Rules covered:
// - GET/PATCH top-level deployment_mode is recognized as compose/container/native;
//   a missing or unknown value falls back to the old interface.
// - Only deployment fields flagged read_only with managed_by are container-managed.
// - Read-only fields have no section, never become drafts, pending or PATCH changes,
//   and always report no pending state even if a mock sends next_*/file_*/pending.
// - DATABASE_URL only exposes secret_configured; the frontend container value stays null.
// - Fields without read_only keep the old editable / restart-pending behaviour.
//
// No backend is required: axios gets a fake in-memory adapter.
// Run: node frontend/tests/settings-deployment-managed.test.mjs

import assert from 'node:assert/strict'
import axios from 'axios'
import { effectScope, ref } from 'vue'

const requests = []
const DEPLOYMENT_SECRET = 'postgresql+psycopg://secret-user:secret-pass@db:5432/review'
const DEPLOYMENT_SECRET_DEFAULT = 'postgresql://default-user:default-pass@localhost/review'

const state = {
  mode: 'compose',
  deployment: {
    version: 5,
    effectiveVersion: 'eff-5',
    fileVersion: 'file-5',
  },
}

const field = (key, extra) => ({
  key,
  label: key,
  type: 'string',
  advanced: false,
  source: 'file',
  status: 'available',
  apply_action: 'restart',
  secret: false,
  secret_configured: false,
  pending: false,
  ...extra,
})

const managed = (key, managedBy, extra) => field(key, { read_only: true, managed_by: managedBy, ...extra })

function deploymentFields() {
  const editable = [
    field('EVIDENCE_MARKDOWN_ENABLED', { label: '启用证据正文阅读和下载', type: 'boolean', value: true, file_value: true }),
    field('BACKEND_PORT', {
      label: '后端端口',
      type: 'integer',
      source: 'process',
      value: 8000,
      file_value: 8100,
      minimum: 1,
      maximum: 65535,
    }),
    field('DATABASE_POOL_SIZE', { label: '数据库连接池容量', type: 'integer', value: 5, file_value: 5, minimum: 1 }),
    field('DEBUG_REVIEW_ENDPOINTS_ENABLED', {
      label: '启用调试接口',
      type: 'boolean',
      value: false,
      file_value: false,
      status: 'inactive',
    }),
    field('PROXY_READ_TIMEOUT', {
      label: '代理读取超时（秒）',
      type: 'integer',
      value: 300,
      file_value: 300,
      minimum: 30,
      pending: true,
      next_value: 320,
      status: 'pending_restart',
    }),
  ]
  if (state.mode === undefined) {
    return [...editable, field('DATABASE_URL', { label: 'PostgreSQL 连接', secret: true, secret_configured: true, value: '' })]
  }
  return [
    ...editable,
    managed('BACKEND_HOST', 'environment', {
      label: '后端监听地址',
      source: 'process',
      status: 'process_override',
      value: '0.0.0.0',
      // A read-only field must ignore these even if an upstream payload includes them.
      pending: true,
      next_value: '127.0.0.1',
      file_value: '0.0.0.0',
    }),
    managed('DATABASE_URL', 'environment', {
      label: 'PostgreSQL 连接',
      source: 'process',
      secret: true,
      secret_configured: true,
      value: DEPLOYMENT_SECRET,
      default: DEPLOYMENT_SECRET_DEFAULT,
    }),
    managed('FRONTEND_PORT', 'frontend', {
      label: '前端端口',
      type: 'integer',
      source: 'process',
      value: null,
      default: 8080,
    }),
    managed('ENTITY_INFORMATION_ENABLED', 'build', {
      label: '主体信息前端构建开关',
      type: 'boolean',
      apply_action: 'rebuild',
      source: 'process',
      value: true,
    }),
    managed('HANDOVER_DELIVERY_ENABLED', 'build', {
      label: '启用主动交维邮件',
      type: 'boolean',
      apply_action: 'rebuild',
      source: 'process',
      value: null,
    }),
    managed('WIDGET_FLAG', 'custom', { label: '未知托管开关', type: 'boolean', value: false }),
  ]
}

function settingsPayload() {
  const data = {
    reload: { status: 'ok', message: '' },
    groups: [
      { key: 'review_ai', label: '审核 AI', version: 1, effective_version: 'eff-ai', file_version: 'file-ai', fields: [] },
      { key: 'mail', label: '邮件通道', version: 1, effective_version: 'eff-mail', file_version: 'file-mail', fields: [] },
      { key: 'notifications', label: '通知策略', version: 1, effective_version: 'eff-notify', file_version: 'file-notify', fields: [] },
      { key: 'document_tools', label: '通用文档解析服务', version: 1, effective_version: 'eff-doc', file_version: 'file-doc', fields: [] },
      { key: 'review', label: '审核与任务', version: 1, effective_version: 'eff-review', file_version: 'file-review', fields: [] },
      {
        key: 'deployment',
        label: '部署参数',
        version: state.deployment.version,
        effective_version: state.deployment.effectiveVersion,
        file_version: state.deployment.fileVersion,
        fields: deploymentFields(),
      },
    ],
  }
  if (state.mode !== undefined) data.deployment_mode = state.mode
  return data
}

function applyChanges(changes) {
  for (const [key, change] of Object.entries(changes || {})) {
    if (key === 'BACKEND_PORT' && change.action === 'set') {
      const target = deploymentFields().find((item) => item.key === 'BACKEND_PORT')
      if (target) target.value = change.value
    }
  }
  state.deployment.version += 1
  state.deployment.effectiveVersion = `eff-${state.deployment.version}`
}

axios.defaults.adapter = async (config) => {
  const method = String(config.method || 'get').toLowerCase()
  const url = String(config.url || '')
  const body = config.data ? JSON.parse(config.data) : undefined
  requests.push({ method, url, body })
  let data
  if (method === 'get' && url === '/settings') {
    data = settingsPayload()
  } else if (method === 'patch' && url === '/settings/groups/deployment') {
    assert.equal(body.group_version, state.deployment.version, 'save must send the current group version')
    assert.equal(body.effective_version, state.deployment.effectiveVersion, 'save must send the current effective version')
    assert.equal(body.file_version, state.deployment.fileVersion, 'save must send the current file version')
    applyChanges(body.changes)
    data = settingsPayload()
  } else {
    throw new Error(`unexpected request ${method} ${url}`)
  }
  return { data, status: 200, statusText: 'OK', headers: {}, config }
}

const {
  SETTINGS_MANAGED_SECTION,
  settingsDeploymentMode,
  settingsFieldManagedBy,
  settingsFieldReadOnly,
  settingsFieldStatusLabel,
  settingsFieldValue,
  settingsManagedByLabel,
  settingsPending,
  settingsSection,
  useSettings,
} = await import('../src/composables/useSettings.js')

// --- pure helpers ---------------------------------------------------------------------------
assert.equal(settingsDeploymentMode({ deployment_mode: 'compose' }), 'compose')
assert.equal(settingsDeploymentMode({ deployment_mode: 'container' }), 'container')
assert.equal(settingsDeploymentMode({ deployment_mode: 'native' }), 'native')
assert.equal(settingsDeploymentMode({ deployment_mode: 'kubernetes' }), '', 'unknown modes fall back to the old interface')
assert.equal(settingsDeploymentMode({}), '', 'a missing deployment_mode is the old interface')
assert.equal(settingsDeploymentMode(null), '')

assert.equal(settingsFieldReadOnly({ read_only: true }), true)
assert.equal(settingsFieldReadOnly({ read_only: false }), false)
assert.equal(settingsFieldReadOnly({}), false)
assert.equal(settingsFieldReadOnly(undefined), false)

assert.equal(settingsFieldManagedBy({ read_only: true, managed_by: 'environment' }), 'environment')
assert.equal(settingsFieldManagedBy({ read_only: true, managed_by: 'build' }), 'build')
assert.equal(settingsFieldManagedBy({ read_only: true, managed_by: 'custom' }), '', 'unknown managed_by is not guessed')
assert.equal(settingsFieldManagedBy({ managed_by: 'build' }), '', 'managed_by only applies to read-only fields')
assert.equal(settingsManagedByLabel('environment'), '容器环境变量')
assert.equal(settingsManagedByLabel('build'), '镜像构建参数')
assert.equal(settingsManagedByLabel('custom'), '部署托管')
assert.equal(settingsFieldStatusLabel({ status: 'inactive' }), '未启用')
assert.equal(settingsFieldStatusLabel({ status: 'unknown' }), '')

// --- composable behaviour -------------------------------------------------------------------
const scope = effectScope()
const deployment = scope.run(() => useSettings(ref('deployment')))
await deployment.load()
assert.equal(deployment.loadError.value, '', 'deployment settings should load')
assert.equal(settingsDeploymentMode(deployment.settings.value), 'compose', 'compose mode should be recognized')

const group = deployment.group.value
const byKey = Object.fromEntries(group.fields.map((item) => [item.key, item]))
const readOnlyKeys = ['BACKEND_HOST', 'DATABASE_URL', 'FRONTEND_PORT', 'ENTITY_INFORMATION_ENABLED', 'HANDOVER_DELIVERY_ENABLED', 'WIDGET_FLAG']
const editableKeys = ['EVIDENCE_MARKDOWN_ENABLED', 'BACKEND_PORT', 'DATABASE_POOL_SIZE', 'DEBUG_REVIEW_ENDPOINTS_ENABLED', 'PROXY_READ_TIMEOUT']

assert.deepEqual(group.fields.filter((item) => settingsFieldReadOnly(item)).map((item) => item.key), readOnlyKeys)
assert.equal(settingsSection(byKey.BACKEND_HOST), SETTINGS_MANAGED_SECTION, 'read-only fields have no .env section')
assert.equal(settingsSection(byKey.BACKEND_PORT), 'file', 'restart fields keep the editable .env section')
assert.equal(settingsSection(byKey.DATABASE_POOL_SIZE), 'file', 'file fields keep the restart section')
assert.equal(settingsSection(byKey.EVIDENCE_MARKDOWN_ENABLED), 'file')

assert.equal(settingsPending(byKey.BACKEND_HOST), false, 'read-only fields must never be pending')
assert.equal(settingsPending(byKey.PROXY_READ_TIMEOUT), true, 'editable restart-pending fields keep the old behaviour')
assert.equal(settingsFieldValue(byKey.FRONTEND_PORT), '', 'the frontend container value is not fabricated from a default')
assert.equal(settingsFieldValue(byKey.DATABASE_URL), '', 'DATABASE_URL value is never returned to the page')
assert.equal(settingsFieldValue(byKey.BACKEND_HOST), '0.0.0.0', 'environment values are displayable')

// Drafts for managed fields never become edits, even when injected directly.
deployment.setDraft('BACKEND_HOST', { action: 'set', value: '127.0.0.1' })
deployment.setDraft('FRONTEND_PORT', { action: 'restore_file' })
deployment.setDraft('DATABASE_URL', { action: 'set', value: DEPLOYMENT_SECRET })
deployment.drafts.value = {
  ...deployment.drafts.value,
  ENTITY_INFORMATION_ENABLED: { action: 'set', value: false },
}
assert.deepEqual(deployment.edits.value, [], 'managed fields must not create drafts')
assert.equal(deployment.dirty.value, false, 'managed fields must not make the page dirty')

const savesBefore = requests.filter((item) => item.method === 'patch').length
await deployment.save('file')
assert.equal(requests.filter((item) => item.method === 'patch').length, savesBefore, 'a save with only managed drafts must not issue a PATCH')

// An editable file field still saves with restart semantics, and only that field is sent.
deployment.setDraft('DATABASE_POOL_SIZE', { action: 'set', value: '9' })
assert.equal(deployment.dirty.value, true)
assert.deepEqual(deployment.edits.value.map(({ field: item }) => item.key), ['DATABASE_POOL_SIZE'])
await deployment.save('file')
assert.equal(deployment.saveError.value, null, 'file save should succeed')
const patch = requests.filter((item) => item.method === 'patch').at(-1)
assert.deepEqual(Object.keys(patch.body.changes), ['DATABASE_POOL_SIZE'], 'PATCH carries only the editable field')
assert.equal(patch.body.changes.DATABASE_POOL_SIZE.value, 9)
for (const key of readOnlyKeys) {
  assert.equal(key in patch.body.changes, false, `${key} must never be written by the page`)
}
assert.equal(deployment.settings.value.deployment_mode, 'compose', 'PATCH response mode is applied')
assert.equal(deployment.dirty.value, false)

// PATCH responses may switch the identified deployment mode.
state.mode = 'container'
await deployment.load()
assert.equal(settingsDeploymentMode(deployment.settings.value), 'container')

state.mode = 'native'
await deployment.load()
assert.equal(settingsDeploymentMode(deployment.settings.value), 'native')
assert.equal(deployment.group.value.fields.some((item) => settingsFieldReadOnly(item)), true, 'read-only flags are independent of the mode label')

// Old interface: no deployment_mode and no read_only flags.  Everything stays editable/pending.
state.mode = undefined
await deployment.load()
assert.equal(settingsDeploymentMode(deployment.settings.value), '', 'missing mode keeps the old interface')
const legacy = Object.fromEntries(deployment.group.value.fields.map((item) => [item.key, item]))
assert.equal(legacy.BACKEND_HOST, undefined, 'the old payload has no managed field')
assert.equal(settingsSection(legacy.BACKEND_PORT), 'file', 'the old deployment fields keep their sections')
assert.equal(settingsPending(legacy.PROXY_READ_TIMEOUT), true, 'the old pending indicator still works')
assert.equal(settingsFieldValue(legacy.BACKEND_PORT), '8000', 'old deployment values still resolve as before')
assert.equal(settingsFieldValue(legacy.DATABASE_URL), '', 'DATABASE_URL stays blank in the old interface as before')

scope.stop()
console.log('settings deployment managed: mode detection, read-only isolation and legacy fallback passed')
