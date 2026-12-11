// Repeatable SettingsView interaction check for the document-service client.
//
// Run with a Playwright page (for example the Playwright MCP
// browser_run_code_unsafe tool, passing this file as `filename`) against
// http://127.0.0.1:4173/settings?group=document_tools.
//
// The script intercepts /api itself: no backend, database, credentials or
// document service is required. It covers wide and narrow layouts, saved and
// draft probes, save/restore, stale-version recovery, deployment locks and
// the rule that the Token is never rendered back into the page.
async (page) => {
  const assert = (condition, message) => {
    if (!condition) throw new Error(message)
  }
  const field = (key) => page.locator(`#setting-${key}`)
  const bodyText = () => page.locator('body').innerText()
  const requests = []
  const TYPED_TOKEN = 'SuperSecretToken-42'
  const RETRY_TOKEN = 'RetryToken-7'
  const state = {
    groupVersion: 7,
    effectiveVersion: 'eff-7',
    fileVersion: 'file-config-3',
    url: 'https://docs.internal/document/',
    tokenConfigured: true,
    urlSource: 'web',
    tokenSource: 'web',
    fileUrl: 'https://file.internal/document/',
    fileTokenConfigured: false,
    lastSavedToken: '',
    conflictNextPatch: false,
    testResponses: [],
  }

  const settingsPayload = () => ({
    groups: [
      { key: 'review_ai', label: '审核 AI', version: 1, effective_version: 'eff-ai', file_version: 'file-ai', fields: [] },
      { key: 'mail', label: '邮件通道', version: 1, effective_version: 'eff-mail', file_version: 'file-mail', fields: [] },
      {
        key: 'document_tools',
        label: '通用文档解析服务',
        version: state.groupVersion,
        effective_version: state.effectiveVersion,
        file_version: state.fileVersion,
        fields: [
          {
            key: 'DOCUMENT_SERVICE_URL',
            label: '服务接口地址',
            type: 'string',
            advanced: false,
            source: state.urlSource,
            status: 'available',
            apply_action: 'live',
            secret: false,
            secret_configured: false,
            pending: false,
            value: state.url,
          },
          {
            key: 'DOCUMENT_SERVICE_TOKEN',
            label: '访问 Token',
            type: 'string',
            advanced: false,
            source: state.tokenSource,
            status: 'available',
            apply_action: 'live',
            secret: true,
            secret_configured: state.tokenConfigured,
            pending: false,
          },
          {
            key: 'LIBREOFFICE_PATH',
            label: 'LibreOffice 路径',
            type: 'string',
            advanced: false,
            source: 'default',
            status: 'available',
            apply_action: 'live',
            secret: false,
            secret_configured: false,
            pending: false,
            value: '',
          },
          {
            key: 'ANTIWORD_MAP',
            label: 'Antiword 字符映射',
            type: 'string',
            advanced: false,
            source: 'default',
            status: 'available',
            apply_action: 'live',
            secret: false,
            secret_configured: false,
            pending: false,
            value: 'UTF-8.txt',
          },
          {
            key: 'OFFICE_AUTOMATION_ENABLED',
            label: '启用 Microsoft Office 自动化',
            type: 'boolean',
            advanced: false,
            source: 'default',
            status: 'available',
            apply_action: 'live',
            secret: false,
            secret_configured: false,
            pending: false,
            value: true,
          },
          {
            key: 'ZIP_FILENAME_ENCODING',
            label: 'ZIP 文件名备用编码',
            type: 'string',
            advanced: false,
            source: 'file',
            status: 'available',
            apply_action: 'live',
            secret: false,
            secret_configured: false,
            pending: false,
            value: 'gbk',
          },
        ],
      },
    ],
    reload: { status: 'ok', message: '' },
  })

  function applyChanges(changes) {
    for (const [key, change] of Object.entries(changes || {})) {
      if (key === 'DOCUMENT_SERVICE_TOKEN') {
        if (change.action === 'set') {
          state.lastSavedToken = change.value
          state.tokenConfigured = true
          state.tokenSource = 'web'
        } else if (change.action === 'restore_file') {
          state.lastSavedToken = ''
          state.tokenConfigured = state.fileTokenConfigured
          state.tokenSource = 'file'
        }
      }
      if (key === 'DOCUMENT_SERVICE_URL') {
        if (change.action === 'set') {
          state.url = change.value
          state.urlSource = 'web'
        } else if (change.action === 'restore_file') {
          state.url = state.fileUrl
          state.urlSource = 'file'
        }
      }
    }
  }

  if (typeof page.unrouteAll === 'function') await page.unrouteAll({ behavior: 'ignoreErrors' })
  page.removeAllListeners('dialog')
  page.on('dialog', (dialog) => dialog.accept().catch(() => {}))
  await page.route('http://127.0.0.1:4173/api/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    let payload = null
    if (request.postData()) {
      try {
        payload = JSON.parse(request.postData())
      } catch {
        payload = request.postData()
      }
    }
    if (request.method() !== 'GET') requests.push({ method: request.method(), path, payload })
    const json = (data, status = 200) => route.fulfill({
      status,
      headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' },
      body: JSON.stringify(data),
    })

    if (path === '/api/auth/session') return json({ state: 'authenticated', username: 'admin' })
    if (path === '/api/features') return json({ asset_qa_visible: false })
    if (path === '/api/systems') return json({ items: [] })
    if (path === '/api/review-tasks') return json({ items: [] })
    if (path === '/api/settings/history') return json({ items: [], total: 0 })
    if (path === '/api/settings') return json(settingsPayload())
    if (path === '/api/settings/groups/document_tools' && request.method() === 'PATCH') {
      if (state.conflictNextPatch) {
        state.conflictNextPatch = false
        state.groupVersion += 1
        state.effectiveVersion = `eff-${state.groupVersion}`
        return json({
          detail: {
            code: 'settings_conflict',
            message: '设置已被其他管理员更新，请重新加载后再保存。',
            fields: {},
          },
        }, 409)
      }
      assert(payload?.group_version === state.groupVersion, 'save must use the current group version')
      assert(payload?.effective_version === state.effectiveVersion, 'save must use the current effective version')
      assert(payload?.file_version === state.fileVersion, 'save must use the current file version')
      applyChanges(payload.changes)
      state.groupVersion += 1
      state.effectiveVersion = `eff-${state.groupVersion}`
      return json(settingsPayload())
    }
    if (path === '/api/settings/groups/document_tools/test' && request.method() === 'POST') {
      const next = state.testResponses.shift()
      return json(next || { status: 'ok', message: '就绪检查与合成 DOCX 解析通过。', request_id: '0123456789abcdef0123456789abcdef' })
    }
    return json({ detail: { code: 'not_found', message: `unmocked ${request.method()} ${path}` } }, 404)
  })

  async function reloadSettingsPage() {
    await page.goto('http://127.0.0.1:4173/settings?group=document_tools', { waitUntil: 'domcontentloaded' })
    await field('DOCUMENT_SERVICE_URL').waitFor({ state: 'visible' })
  }

  async function selectTestMode(triggerId, label) {
    await page.locator(`#${triggerId}`).click()
    await page.getByRole('option', { name: label, exact: true }).click()
  }

  await page.setViewportSize({ width: 1440, height: 900 })
  await reloadSettingsPage()

  // Initial saved state: URL visible, Token never echoed, both checks present.
  assert(await field('DOCUMENT_SERVICE_URL').inputValue() === state.url, 'saved URL should be shown')
  assert(await field('DOCUMENT_SERVICE_TOKEN').inputValue() === '', 'saved Token must not be echoed')
  assert(await field('DOCUMENT_SERVICE_TOKEN').getAttribute('type') === 'password', 'Token must use a password input')
  const initialText = await bodyText()
  assert(initialText.includes('通用文档解析服务'), 'group label should be 通用文档解析服务')
  assert(initialText.includes('测试连接'), 'service test button should be present')
  assert(initialText.includes('检查本机文档工具'), 'legacy local tool check should be preserved')

  // Draft probe: changed URL without a new Token warns, then tests only the two service fields.
  await field('DOCUMENT_SERVICE_URL').fill('https://docs-new.internal/document/')
  await page.getByText('更换服务地址时请重新填写访问 Token', { exact: false }).waitFor()
  await selectTestMode('settings-service-test-mode', '当前草稿')
  state.testResponses.push({
    status: 'auth_failed',
    message: '访问 Token 被拒绝。',
    code: 'UNAUTHORIZED',
    request_id: 'fedcba9876543210fedcba9876543210',
  })
  await page.getByRole('button', { name: '测试连接' }).click()
  await page.getByText('认证失败', { exact: false }).waitFor()
  const draftTest = requests.filter((item) => item.path.endsWith('/test')).at(-1)
  assert(draftTest?.payload?.probe === 'document_service', 'draft probe must send probe=document_service')
  assert(draftTest?.payload?.mode === 'draft', 'draft probe must send mode=draft')
  assert(draftTest?.payload?.group_version === state.groupVersion, 'draft probe must send group_version')
  assert(draftTest?.payload?.effective_version === state.effectiveVersion, 'draft probe must send effective_version')
  assert(draftTest?.payload?.file_version === state.fileVersion, 'draft probe must send file_version')
  assert(Object.keys(draftTest.payload.changes).length === 1, 'draft probe should send only the changed service field')
  assert(draftTest.payload.changes.DOCUMENT_SERVICE_URL?.action === 'set', 'draft probe should send the URL change')
  assert(!('DOCUMENT_SERVICE_TOKEN' in draftTest.payload.changes), 'blank Token must not be sent')
  const authText = await bodyText()
  assert(authText.includes('fedcba9876543210fedcba9876543210'), 'trusted request id should be shown')
  assert(authText.includes('UNAUTHORIZED'), 'upstream error code should be shown')

  // Changing a service field clears the old result; a new Token enables a complete draft.
  await field('DOCUMENT_SERVICE_TOKEN').fill(TYPED_TOKEN)
  assert(await page.getByText('认证失败', { exact: false }).count() === 0, 'service result should clear after a service change')
  assert(!(await bodyText()).includes(TYPED_TOKEN), 'typed Token must not appear as page text')
  await page.getByRole('button', { name: '测试连接' }).click()
  await page.getByText('成功', { exact: false }).waitFor()
  const completeDraft = requests.filter((item) => item.path.endsWith('/test')).at(-1)
  assert(completeDraft?.payload?.changes?.DOCUMENT_SERVICE_TOKEN?.value === TYPED_TOKEN, 'draft probe should send the typed Token')
  assert(completeDraft?.payload?.changes?.DOCUMENT_SERVICE_URL?.value === 'https://docs-new.internal/document/', 'draft probe should send the new URL')
  assert(!(await bodyText()).includes(TYPED_TOKEN), 'probe result must not echo the Token')

  // Save: versions and changes match the API contract; response never contains the Token.
  await page.getByRole('button', { name: '保存服务设置' }).click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const saveRequest = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(saveRequest?.payload?.changes?.DOCUMENT_SERVICE_URL?.action === 'set', 'save should include the URL')
  assert(saveRequest?.payload?.changes?.DOCUMENT_SERVICE_TOKEN?.value === TYPED_TOKEN, 'save should include the Token once')
  assert(await field('DOCUMENT_SERVICE_TOKEN').inputValue() === '', 'Token input should be blank after save')
  assert(await field('DOCUMENT_SERVICE_URL').inputValue() === 'https://docs-new.internal/document/', 'saved URL should remain visible')
  assert(state.lastSavedToken === TYPED_TOKEN, 'mock backend should have received the Token')
  assert(!(await bodyText()).includes(TYPED_TOKEN), 'saved page must not echo the Token')
  assert(!JSON.stringify(settingsPayload()).includes(TYPED_TOKEN), 'GET/save response fixture must not contain the Token')

  // Saved probe does not send draft changes or version fields.
  await selectTestMode('settings-service-test-mode', '已保存设置')
  await page.getByRole('button', { name: '测试连接' }).click()
  await page.getByText('成功', { exact: false }).waitFor()
  const savedTest = requests.filter((item) => item.path.endsWith('/test')).at(-1)
  assert(savedTest?.payload?.mode === 'saved', 'saved probe must send mode=saved')
  assert(Object.keys(savedTest?.payload?.changes || {}).length === 0, 'saved probe must not send changes')
  assert(!('group_version' in savedTest.payload), 'saved probe should not send draft version fields')

  // Changing the URL prompts for a new Token or a paired restore; choose the paired restore.
  await field('DOCUMENT_SERVICE_URL').fill('https://restore-candidate.internal/document/')
  await page.getByText('更换服务地址时请重新填写访问 Token', { exact: false }).waitFor()
  await page.getByRole('button', { name: '地址与 Token 一起恢复文件配置' }).click()
  assert(await page.getByText('保存时将恢复文件配置', { exact: false }).count() >= 2, 'both service fields should show restore state')
  await page.getByRole('button', { name: '保存服务设置' }).click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const restoreRequest = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(restoreRequest?.payload?.changes?.DOCUMENT_SERVICE_URL?.action === 'restore_file', 'restore should include URL')
  assert(restoreRequest?.payload?.changes?.DOCUMENT_SERVICE_TOKEN?.action === 'restore_file', 'restore should include Token')
  assert(await field('DOCUMENT_SERVICE_URL').inputValue() === state.fileUrl, 'restored URL should come from file config')
  assert(await field('DOCUMENT_SERVICE_TOKEN').inputValue() === '', 'restored Token must stay blank')

  // Stale save returns 409, keeps drafts, reloads versions, then retries successfully.
  await field('DOCUMENT_SERVICE_URL').fill('https://retry.internal/document/')
  await field('DOCUMENT_SERVICE_TOKEN').fill(RETRY_TOKEN)
  state.conflictNextPatch = true
  await page.getByRole('button', { name: '保存服务设置' }).click()
  await page.getByText('设置已被其他管理员更新，请重新加载后再保存。', { exact: false }).waitFor()
  assert(await field('DOCUMENT_SERVICE_URL').inputValue() === 'https://retry.internal/document/', 'conflict should keep the URL draft')
  assert(await field('DOCUMENT_SERVICE_TOKEN').inputValue() === RETRY_TOKEN, 'conflict should keep the Token draft')
  await page.getByRole('button', { name: '重新读取并保留草稿' }).click()
  await page.getByText('已载入最新设置。请核对保留的草稿后再保存。', { exact: false }).waitFor()
  assert(await field('DOCUMENT_SERVICE_URL').inputValue() === 'https://retry.internal/document/', 'reload should keep the URL draft')
  assert(await field('DOCUMENT_SERVICE_TOKEN').inputValue() === RETRY_TOKEN, 'reload should keep the Token draft')
  await page.getByRole('button', { name: '保存服务设置' }).click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  assert(state.lastSavedToken === RETRY_TOKEN, 'retry should save the new Token')

  // Legacy local check remains a separate probe without the document_service flag.
  await selectTestMode('settings-test-mode', '已保存设置')
  await page.getByRole('button', { name: '检查本机文档工具' }).click()
  const localTest = requests.filter((item) => item.path.endsWith('/test')).at(-1)
  assert(!('probe' in (localTest?.payload || {})), 'local tool check must omit probe')
  assert(Object.keys(localTest?.payload?.changes || {}).length === 0, 'saved local tool check should not send changes')
  assert(!(await bodyText()).includes('通用文档解析服务 · 已保存设置 · 认证失败'), 'local check should not reuse service result')

  // Deployment locks: process URL is read-only while a web Token may still be rotated.
  state.urlSource = 'process'
  state.tokenSource = 'web'
  await reloadSettingsPage()
  assert(await field('DOCUMENT_SERVICE_URL').isDisabled(), 'deployment-locked URL must be read-only')
  assert(!(await field('DOCUMENT_SERVICE_TOKEN').isDisabled()), 'web Token should remain editable when only the URL is locked')
  assert(await page.locator('#setting-DOCUMENT_SERVICE_URL-field').getByText('部署锁定', { exact: true }).count() > 0, 'URL should show a deployment lock tag')
  state.tokenSource = 'process'
  await reloadSettingsPage()
  assert(await field('DOCUMENT_SERVICE_TOKEN').isDisabled(), 'deployment-locked Token must be read-only')
  assert((await bodyText()).includes('由部署环境锁定，不能在此修改'), 'locked fields should explain the lock')

  // A locked deployment Token also pins the URL because there is no new Token to pair with it.
  state.urlSource = 'web'
  await reloadSettingsPage()
  assert(await field('DOCUMENT_SERVICE_URL').isDisabled(), 'URL must be read-only while the Token is deployment-locked')
  assert(await field('DOCUMENT_SERVICE_TOKEN').isDisabled(), 'locked Token remains read-only')

  // Responsive layout: no horizontal overflow at desktop or phone widths.
  state.urlSource = 'web'
  state.tokenSource = 'web'
  state.url = 'https://docs.internal/document/'
  await page.setViewportSize({ width: 1440, height: 900 })
  await reloadSettingsPage()
  const wideOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  assert(wideOverflow <= 1, `wide layout must not overflow horizontally (${wideOverflow}px)`)
  const wideUrlBox = await field('DOCUMENT_SERVICE_URL').boundingBox()
  const wideTokenBox = await field('DOCUMENT_SERVICE_TOKEN').boundingBox()
  assert(wideUrlBox && wideUrlBox.width > 300, 'wide URL field should use the available width')
  assert(wideTokenBox && wideTokenBox.width > 300, 'wide Token field should use the available width')

  await page.setViewportSize({ width: 390, height: 844 })
  await reloadSettingsPage()
  const narrowOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  assert(narrowOverflow <= 1, `narrow layout must not overflow horizontally (${narrowOverflow}px)`)
  const narrowUrlBox = await field('DOCUMENT_SERVICE_URL').boundingBox()
  const narrowTokenBox = await field('DOCUMENT_SERVICE_TOKEN').boundingBox()
  assert(narrowUrlBox && narrowUrlBox.width < 350, 'narrow URL field should fit the viewport')
  assert(narrowTokenBox && narrowTokenBox.y > narrowUrlBox.y, 'narrow service fields should stack vertically')
  assert(await page.getByRole('button', { name: '测试连接' }).isVisible(), 'service test button should remain visible on narrow screens')
  assert((await bodyText()).includes('本机文档工具'), 'legacy local tools should remain on narrow screens')
  await field('DOCUMENT_SERVICE_URL').fill('https://narrow-change.internal/document/')
  await page.getByText('更换服务地址时请重新填写访问 Token', { exact: false }).waitFor()
  assert(await page.getByRole('button', { name: '地址与 Token 一起恢复文件配置' }).isVisible(), 'paired restore should be offered on narrow screens')
  const warningOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  assert(warningOverflow <= 1, `narrow warning layout must not overflow horizontally (${warningOverflow}px)`)

  // Leave the page clean so the next repeatable run does not hit a beforeunload prompt.
  await page.getByRole('button', { name: '取消修改' }).first().click()

  return {
    ok: true,
    checked: [
      'wide layout', 'narrow layout', 'saved/draft probes', 'probe version fields',
      'save and paired restore', '409 reload with retained drafts', 'deployment lock states',
      'legacy local tool probe', 'Token not echoed',
    ],
    requestCount: requests.length,
    lastTestPayload: requests.filter((item) => item.path.endsWith('/test')).at(-2)?.payload || null,
  }
}
