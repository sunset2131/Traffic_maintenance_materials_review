// Repeatable SettingsView interaction check for the document-service cutover.
//
// Run with a Playwright page (for example the Playwright MCP
// browser_run_code_unsafe tool, passing this file as `filename`) against
// http://127.0.0.1:4173/settings?group=document_tools.
//
// The script intercepts /api itself: no backend, database, credentials or
// document service is required. It covers wide and narrow layouts, saved and
// draft probes, scheme-only Token reuse, Token rotation, paired restore,
// stale-version recovery, deployment locks, the migration of
// ZIP_FILENAME_ENCODING to the review group (save + restore + editable), and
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
    document: {
      version: 7,
      effectiveVersion: 'eff-7',
      fileVersion: 'file-config-3',
      url: 'https://docs.internal:18000/document/',
      urlSource: 'web',
      tokenSource: 'web',
      tokenConfigured: true,
      fileUrl: 'https://file.internal:18000/document/',
      fileTokenConfigured: true,
      lastSavedToken: '',
      conflictNextPatch: false,
    },
    review: {
      version: 11,
      effectiveVersion: 'eff-11',
      fileVersion: 'file-review-2',
      zip: 'gbk',
      zipSource: 'web',
      fileZip: 'gb18030',
    },
    testResponses: [],
  }

  const settingsPayload = () => ({
    groups: [
      { key: 'review_ai', label: '审核 AI', version: 1, effective_version: 'eff-ai', file_version: 'file-ai', fields: [] },
      { key: 'mail', label: '邮件通道', version: 1, effective_version: 'eff-mail', file_version: 'file-mail', fields: [] },
      {
        key: 'document_tools',
        label: '通用文档解析服务',
        version: state.document.version,
        effective_version: state.document.effectiveVersion,
        file_version: state.document.fileVersion,
        fields: [
          {
            key: 'DOCUMENT_SERVICE_URL',
            label: '服务接口地址',
            type: 'string',
            advanced: false,
            source: state.document.urlSource,
            status: 'available',
            apply_action: 'live',
            secret: false,
            secret_configured: false,
            pending: false,
            value: state.document.url,
          },
          {
            key: 'DOCUMENT_SERVICE_TOKEN',
            label: '访问 Token',
            type: 'string',
            advanced: false,
            source: state.document.tokenSource,
            status: 'available',
            apply_action: 'live',
            secret: true,
            secret_configured: state.document.tokenConfigured,
            pending: false,
          },
        ],
      },
      {
        key: 'review',
        label: '审核与任务',
        version: state.review.version,
        effective_version: state.review.effectiveVersion,
        file_version: state.review.fileVersion,
        fields: [
          {
            key: 'ZIP_FILENAME_ENCODING',
            label: 'ZIP 文件名备用编码',
            type: 'string',
            advanced: false,
            source: state.review.zipSource,
            status: 'available',
            apply_action: 'live',
            secret: false,
            secret_configured: false,
            pending: false,
            value: state.review.zip,
            file_value: state.review.fileZip,
          },
        ],
      },
    ],
    reload: { status: 'ok', message: '' },
  })

  function applyDocumentChanges(changes) {
    for (const [key, change] of Object.entries(changes || {})) {
      if (key === 'DOCUMENT_SERVICE_TOKEN') {
        if (change.action === 'set') {
          state.document.lastSavedToken = change.value
          state.document.tokenConfigured = true
          state.document.tokenSource = 'web'
        } else if (change.action === 'restore_file') {
          state.document.lastSavedToken = ''
          state.document.tokenConfigured = state.document.fileTokenConfigured
          state.document.tokenSource = 'file'
        }
      }
      if (key === 'DOCUMENT_SERVICE_URL') {
        if (change.action === 'set') {
          state.document.url = change.value
          state.document.urlSource = 'web'
        } else if (change.action === 'restore_file') {
          state.document.url = state.document.fileUrl
          state.document.urlSource = 'file'
        }
      }
    }
    state.document.version += 1
    state.document.effectiveVersion = `eff-${state.document.version}`
  }

  function applyReviewChanges(changes) {
    for (const [key, change] of Object.entries(changes || {})) {
      if (key !== 'ZIP_FILENAME_ENCODING') continue
      if (change.action === 'restore_file') {
        state.review.zip = state.review.fileZip
        state.review.zipSource = 'file'
      } else {
        state.review.zip = change.value
        state.review.zipSource = 'web'
      }
    }
    state.review.version += 1
    state.review.effectiveVersion = `eff-${state.review.version}`
  }

  const saveButton = () => page
    .locator('section[aria-labelledby="settings-section-live"]')
    .getByRole('button', { name: '保存', exact: true })

  async function revealZip() {
    const trigger = field('ZIP_FILENAME_ENCODING')
    if (await trigger.count() && await trigger.isVisible()) return
    const advanced = page.locator('summary', { hasText: '高级参数' })
    if (await advanced.count()) await advanced.first().click()
    await trigger.waitFor({ state: 'visible' })
  }

  async function chooseZip(label) {
    await revealZip()
    await field('ZIP_FILENAME_ENCODING').click()
    await page.getByRole('option', { name: label, exact: true }).click()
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
      if (state.document.conflictNextPatch) {
        state.document.conflictNextPatch = false
        state.document.version += 1
        state.document.effectiveVersion = `eff-${state.document.version}`
        return json({
          detail: {
            code: 'settings_conflict',
            message: '设置已被其他管理员更新，请重新加载后再保存。',
            fields: {},
          },
        }, 409)
      }
      assert(payload?.group_version === state.document.version, 'save must use the current group version')
      assert(payload?.effective_version === state.document.effectiveVersion, 'save must use the current effective version')
      assert(payload?.file_version === state.document.fileVersion, 'save must use the current file version')
      applyDocumentChanges(payload.changes)
      return json(settingsPayload())
    }
    if (path === '/api/settings/groups/review' && request.method() === 'PATCH') {
      assert(payload?.group_version === state.review.version, 'review save must use the current group version')
      assert(payload?.effective_version === state.review.effectiveVersion, 'review save must use the current effective version')
      assert(payload?.file_version === state.review.fileVersion, 'review save must use the current file version')
      applyReviewChanges(payload.changes)
      return json(settingsPayload())
    }
    if (path === '/api/settings/groups/document_tools/test' && request.method() === 'POST') {
      const next = state.testResponses.shift()
      return json(next || { status: 'ok', message: '就绪检查与合成 DOCX 解析通过。', request_id: '0123456789abcdef0123456789abcdef' })
    }
    return json({ detail: { code: 'not_found', message: `unmocked ${request.method()} ${path}` } }, 404)
  })

  async function reloadSettingsPage(group = 'document_tools') {
    await page.goto(`http://127.0.0.1:4173/settings?group=${group}`, { waitUntil: 'domcontentloaded' })
    if (group === 'review') await revealZip()
    else await field('DOCUMENT_SERVICE_URL').waitFor({ state: 'visible' })
  }

  async function selectTestMode(triggerId, label) {
    await page.locator(`#${triggerId}`).click()
    await page.getByRole('option', { name: label, exact: true }).click()
  }

  await page.setViewportSize({ width: 1440, height: 900 })
  await reloadSettingsPage()

  // Initial saved state: only the service pair remains, Token is never echoed.
  assert(await field('DOCUMENT_SERVICE_URL').inputValue() === state.document.url, 'saved URL should be shown')
  assert(await field('DOCUMENT_SERVICE_TOKEN').inputValue() === '', 'saved Token must not be echoed')
  assert(await field('DOCUMENT_SERVICE_TOKEN').getAttribute('type') === 'password', 'Token must use a password input')
  const initialText = await bodyText()
  assert(initialText.includes('通用文档解析服务'), 'group label should be 通用文档解析服务')
  assert(initialText.includes('文档服务连接测试'), 'service test card should be present')
  assert(initialText.includes('测试连接'), 'service test button should be present')
  assert(!initialText.includes('本机文档工具'), 'legacy local tool card must be gone')
  assert(!initialText.includes('LibreOffice') && !initialText.includes('Antiword'), 'legacy local tool fields must be gone')
  assert(await page.getByRole('button', { name: '保存服务设置' }).count() === 0, 'duplicate service save button must be gone')
  assert(await page.getByRole('button', { name: '检查本机文档工具' }).count() === 0, 'legacy local tool check must be gone')

  // Scheme-only switch: the saved web Token is reused for the draft probe without being sent.
  await field('DOCUMENT_SERVICE_URL').fill('http://docs.internal:18000/document/')
  await page.getByText('继续使用已保存的访问 Token。HTTP 为明文传输。', { exact: false }).waitFor()
  assert(await page.getByText('更换服务地址时请重新填写访问 Token', { exact: false }).count() === 0, 'scheme-only switch must not require a new Token')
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
  assert(draftTest?.payload?.group_version === state.document.version, 'draft probe must send group_version')
  assert(draftTest?.payload?.effective_version === state.document.effectiveVersion, 'draft probe must send effective_version')
  assert(draftTest?.payload?.file_version === state.document.fileVersion, 'draft probe must send file_version')
  assert(Object.keys(draftTest.payload.changes).length === 1, 'draft probe should send only the changed service field')
  assert(draftTest.payload.changes.DOCUMENT_SERVICE_URL?.value === 'http://docs.internal:18000/document/', 'draft probe should send the new URL')
  assert(!('DOCUMENT_SERVICE_TOKEN' in draftTest.payload.changes), 'a reused Token must not be constructed or sent')
  const authText = await bodyText()
  assert(authText.includes('fedcba9876543210fedcba9876543210'), 'trusted request id should be shown')
  assert(authText.includes('UNAUTHORIZED'), 'upstream error code should be shown')

  // Saving the scheme-only draft sends the URL only and keeps the saved Token.
  await saveButton().click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const schemeSave = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(Object.keys(schemeSave?.payload?.changes || {}).length === 1, 'scheme-only save must send one field')
  assert(schemeSave.payload.changes.DOCUMENT_SERVICE_URL?.value === 'http://docs.internal:18000/document/', 'save should include the new URL')
  assert(!('DOCUMENT_SERVICE_TOKEN' in schemeSave.payload.changes), 'save must not construct a Token for a scheme-only switch')
  assert(await field('DOCUMENT_SERVICE_TOKEN').inputValue() === '', 'Token input should stay blank')
  assert(state.document.tokenConfigured === true, 'the saved Token must remain configured')
  assert(state.document.lastSavedToken === '', 'mock backend should not receive a Token')
  assert(!(await bodyText()).includes(TYPED_TOKEN), 'saved page must not echo a Token')

  // Token rotation on the same target only submits the Token.
  await field('DOCUMENT_SERVICE_TOKEN').fill(TYPED_TOKEN)
  assert(!(await bodyText()).includes(TYPED_TOKEN), 'typed Token must not appear as page text')
  await saveButton().click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const rotateSave = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(Object.keys(rotateSave?.payload?.changes || {}).length === 1, 'Token rotation must send one field')
  assert(rotateSave.payload.changes.DOCUMENT_SERVICE_TOKEN?.value === TYPED_TOKEN, 'save should include the Token once')
  assert(await field('DOCUMENT_SERVICE_TOKEN').inputValue() === '', 'Token input should be blank after save')
  assert(state.document.lastSavedToken === TYPED_TOKEN, 'mock backend should have received the Token')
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

  // Changing the target prompts for a new Token; choose the paired file restore.
  await field('DOCUMENT_SERVICE_URL').fill('https://restore-candidate.internal/document/')
  await page.getByText('更换服务地址时请重新填写访问 Token', { exact: false }).waitFor()
  await page.getByRole('button', { name: '地址与 Token 一起恢复文件配置' }).click()
  assert(await page.getByText('保存时将恢复文件配置', { exact: false }).count() >= 2, 'both service fields should show restore state')
  await saveButton().click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const restoreRequest = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(restoreRequest?.payload?.changes?.DOCUMENT_SERVICE_URL?.action === 'restore_file', 'restore should include URL')
  assert(restoreRequest?.payload?.changes?.DOCUMENT_SERVICE_TOKEN?.action === 'restore_file', 'restore should include Token')
  assert(await field('DOCUMENT_SERVICE_URL').inputValue() === state.document.fileUrl, 'restored URL should come from file config')
  assert(await field('DOCUMENT_SERVICE_TOKEN').inputValue() === '', 'restored Token must stay blank')

  // Stale save returns 409, keeps drafts, reloads versions, then retries successfully.
  await field('DOCUMENT_SERVICE_URL').fill('https://retry.internal/document/')
  await field('DOCUMENT_SERVICE_TOKEN').fill(RETRY_TOKEN)
  state.document.conflictNextPatch = true
  await saveButton().click()
  await page.getByText('设置已被其他管理员更新，请重新加载后再保存。', { exact: false }).waitFor()
  assert(await field('DOCUMENT_SERVICE_URL').inputValue() === 'https://retry.internal/document/', 'conflict should keep the URL draft')
  assert(await field('DOCUMENT_SERVICE_TOKEN').inputValue() === RETRY_TOKEN, 'conflict should keep the Token draft')
  await page.getByRole('button', { name: '重新读取并保留草稿' }).click()
  await page.getByText('已载入最新设置。请核对保留的草稿后再保存。', { exact: false }).waitFor()
  assert(await field('DOCUMENT_SERVICE_URL').inputValue() === 'https://retry.internal/document/', 'reload should keep the URL draft')
  assert(await field('DOCUMENT_SERVICE_TOKEN').inputValue() === RETRY_TOKEN, 'reload should keep the Token draft')
  await saveButton().click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  assert(state.document.lastSavedToken === RETRY_TOKEN, 'retry should save the new Token')

  // Deployment locks: a process URL is read-only while a web Token may rotate.
  state.document.urlSource = 'process'
  state.document.tokenSource = 'web'
  await reloadSettingsPage()
  assert(await field('DOCUMENT_SERVICE_URL').isDisabled(), 'deployment-locked URL must be read-only')
  assert(!(await field('DOCUMENT_SERVICE_TOKEN').isDisabled()), 'web Token should remain editable when only the URL is locked')
  assert(await page.locator('#setting-DOCUMENT_SERVICE_URL-field').getByText('部署锁定', { exact: true }).count() > 0, 'URL should show a deployment lock tag')
  state.document.tokenSource = 'process'
  await reloadSettingsPage()
  assert(await field('DOCUMENT_SERVICE_TOKEN').isDisabled(), 'deployment-locked Token must be read-only')
  assert((await bodyText()).includes('由部署环境锁定，不能在此修改'), 'locked fields should explain the lock')

  // A locked deployment Token also pins the URL because there is no new Token to pair with it.
  state.document.urlSource = 'web'
  await reloadSettingsPage()
  assert(await field('DOCUMENT_SERVICE_URL').isDisabled(), 'URL must be read-only while the Token is deployment-locked')
  assert(await field('DOCUMENT_SERVICE_TOKEN').isDisabled(), 'locked Token remains read-only')

  // Responsive layout: no horizontal overflow at desktop or phone widths.
  state.document.urlSource = 'web'
  state.document.tokenSource = 'web'
  state.document.url = 'https://docs.internal:18000/document/'
  await page.setViewportSize({ width: 1440, height: 900 })
  await reloadSettingsPage()
  const wideOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  assert(wideOverflow <= 1, `wide layout must not overflow horizontally (${wideOverflow}px)`)
  const wideUrlBox = await field('DOCUMENT_SERVICE_URL').boundingBox()
  const wideTokenBox = await field('DOCUMENT_SERVICE_TOKEN').boundingBox()
  assert(wideUrlBox && wideUrlBox.width > 300, 'wide URL field should use the available width')
  assert(wideTokenBox && wideTokenBox.width > 300, 'wide Token field should use the available width')
  assert(await page.getByRole('button', { name: '保存服务设置' }).count() === 0, 'no duplicate service save in wide layout')

  await page.setViewportSize({ width: 390, height: 844 })
  await reloadSettingsPage()
  const narrowOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  assert(narrowOverflow <= 1, `narrow layout must not overflow horizontally (${narrowOverflow}px)`)
  const narrowUrlBox = await field('DOCUMENT_SERVICE_URL').boundingBox()
  const narrowTokenBox = await field('DOCUMENT_SERVICE_TOKEN').boundingBox()
  assert(narrowUrlBox && narrowUrlBox.width < 350, 'narrow URL field should fit the viewport')
  assert(narrowTokenBox && narrowTokenBox.y > narrowUrlBox.y, 'narrow service fields should stack vertically')
  assert(await page.getByRole('button', { name: '测试连接' }).isVisible(), 'service test button should remain visible on narrow screens')
  assert(!(await bodyText()).includes('本机文档工具'), 'legacy local tools must be gone on narrow screens')
  await field('DOCUMENT_SERVICE_URL').fill('http://docs.internal:18000/document/')
  await page.getByText('继续使用已保存的访问 Token。HTTP 为明文传输。', { exact: false }).waitFor()
  await field('DOCUMENT_SERVICE_URL').fill('https://narrow-change.internal/document/')
  await page.getByText('更换服务地址时请重新填写访问 Token', { exact: false }).waitFor()
  assert(await page.getByRole('button', { name: '地址与 Token 一起恢复文件配置' }).isVisible(), 'paired restore should be offered on narrow screens')
  const warningOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  assert(warningOverflow <= 1, `narrow warning layout must not overflow horizontally (${warningOverflow}px)`)

  // Leave the service page clean before switching groups.
  await page.getByRole('button', { name: '取消修改' }).first().click()

  // Migration: ZIP_FILENAME_ENCODING moved to review and must stay a normal live field.
  await page.setViewportSize({ width: 1440, height: 900 })
  await reloadSettingsPage('review')
  const zipTrigger = field('ZIP_FILENAME_ENCODING')
  assert(await zipTrigger.isVisible(), 'ZIP encoding should be visible in the review group')
  assert(!(await zipTrigger.isDisabled()), 'ZIP encoding should be editable in the review group')
  assert((await zipTrigger.innerText()).includes('gbk'), 'ZIP encoding should show the saved value')
  assert((await bodyText()).includes('ZIP_FILENAME_ENCODING'), 'ZIP encoding should retain its env key hint')
  await chooseZip('utf-8（跨平台标准编码）')
  await saveButton().click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const zipSave = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(JSON.stringify(Object.keys(zipSave?.payload?.changes || {})) === JSON.stringify(['ZIP_FILENAME_ENCODING']), 'ZIP save should submit only the ZIP field')
  assert(zipSave.payload.changes.ZIP_FILENAME_ENCODING?.value === 'utf-8', 'ZIP save should carry the new encoding')
  assert(state.review.zip === 'utf-8', 'mock backend should have saved the new ZIP encoding')
  assert((await zipTrigger.innerText()).includes('utf-8'), 'saved ZIP encoding should remain visible')
  assert(!(await zipTrigger.isDisabled()), 'ZIP encoding must stay editable after save')

  // Restore the file value and prove the field remains editable afterwards.
  await revealZip()
  await page.locator('#setting-ZIP_FILENAME_ENCODING-field').getByRole('button', { name: '清除设置覆盖' }).click()
  await page.getByText('保存时将恢复文件配置', { exact: false }).waitFor()
  await saveButton().click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const zipRestore = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(zipRestore?.payload?.changes?.ZIP_FILENAME_ENCODING?.action === 'restore_file', 'ZIP restore should send restore_file')
  assert(state.review.zipSource === 'file', 'ZIP restore should use the file source')
  assert(state.review.zip === state.review.fileZip, 'ZIP restore should fall back to the file value')
  assert((await zipTrigger.innerText()).includes('gb18030'), 'restored ZIP value should be visible')
  assert(!(await zipTrigger.isDisabled()), 'ZIP encoding must stay editable after restore')
  await chooseZip('cp437（传统英文 ZIP）')
  await saveButton().click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const zipEditAfterRestore = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(zipEditAfterRestore?.payload?.changes?.ZIP_FILENAME_ENCODING?.value === 'cp437', 'ZIP should be editable after restore')
  assert(state.review.zip === 'cp437', 'post-restore ZIP edit should be saved')

  // Narrow review layout: ZIP is reachable, editable and restorable without overflow.
  await page.setViewportSize({ width: 390, height: 844 })
  await reloadSettingsPage('review')
  const narrowZipOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  assert(narrowZipOverflow <= 1, `narrow ZIP layout must not overflow horizontally (${narrowZipOverflow}px)`)
  const narrowZipBox = await zipTrigger.boundingBox()
  assert(narrowZipBox && narrowZipBox.width < 350, 'narrow ZIP field should fit the viewport')
  assert(!(await zipTrigger.isDisabled()), 'narrow ZIP encoding should remain editable')
  await revealZip()
  await page.locator('#setting-ZIP_FILENAME_ENCODING-field').getByRole('button', { name: '清除设置覆盖' }).click()
  await page.getByText('保存时将恢复文件配置', { exact: false }).waitFor()
  await saveButton().click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const narrowZipRestore = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(narrowZipRestore?.payload?.changes?.ZIP_FILENAME_ENCODING?.action === 'restore_file', 'narrow ZIP restore should send restore_file')
  assert(!(await zipTrigger.isDisabled()), 'narrow ZIP encoding must stay editable after restore')

  // Leave the page clean so the next repeatable run does not hit a beforeunload prompt.
  const discard = page.getByRole('button', { name: '取消修改' }).first()
  if (await discard.count()) await discard.click()

  return {
    ok: true,
    checked: [
      'wide layout', 'narrow layout', 'saved/draft probes', 'probe version fields',
      'scheme-only Token reuse', 'Token rotation', 'paired restore', '409 reload with retained drafts',
      'deployment lock states', 'no legacy local tools', 'one save action',
      'review ZIP save/restore/editable', 'Token not echoed',
    ],
    requestCount: requests.length,
    lastTestPayload: requests.filter((item) => item.path.endsWith('/test')).at(-2)?.payload || null,
  }
}
