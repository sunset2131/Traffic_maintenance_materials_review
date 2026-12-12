// Repeatable browser check for ZIP_FILENAME_ENCODING after it moved to the review group.
//
// Run with a Playwright page against
// http://127.0.0.1:4173/settings?group=review.
//
// The script intercepts /api itself: no backend or database is needed. It verifies that the
// migrated field is editable, saves as a normal live field, restores the file value, and stays
// editable after that restore. No local document-tool entries or duplicate service save are
// expected anywhere on the settings page.
async (page) => {
  const assert = (condition, message) => {
    if (!condition) throw new Error(message)
  }
  const field = (key) => page.locator(`#setting-${key}`)
  const requests = []
  const state = {
    version: 11,
    effectiveVersion: 'eff-11',
    fileVersion: 'file-review-2',
    zip: 'gbk',
    zipSource: 'web',
    fileZip: 'gb18030',
  }

  const settingsPayload = () => ({
    groups: [
      { key: 'review_ai', label: '审核 AI', version: 1, effective_version: 'eff-ai', file_version: 'file-ai', fields: [] },
      { key: 'mail', label: '邮件通道', version: 1, effective_version: 'eff-mail', file_version: 'file-mail', fields: [] },
      {
        key: 'document_tools',
        label: '通用文档解析服务',
        version: 3,
        effective_version: 'eff-doc',
        file_version: 'file-doc',
        fields: [
          {
            key: 'DOCUMENT_SERVICE_URL',
            label: '服务接口地址',
            type: 'string',
            advanced: false,
            source: 'web',
            status: 'available',
            apply_action: 'live',
            secret: false,
            secret_configured: false,
            pending: false,
            value: 'https://docs.internal:18000/document/',
          },
          {
            key: 'DOCUMENT_SERVICE_TOKEN',
            label: '访问 Token',
            type: 'string',
            advanced: false,
            source: 'web',
            status: 'available',
            apply_action: 'live',
            secret: true,
            secret_configured: true,
            pending: false,
          },
        ],
      },
      {
        key: 'review',
        label: '审核与任务',
        version: state.version,
        effective_version: state.effectiveVersion,
        file_version: state.fileVersion,
        fields: [
          {
            key: 'ZIP_FILENAME_ENCODING',
            label: 'ZIP 文件名备用编码',
            type: 'string',
            advanced: false,
            source: state.zipSource,
            status: 'available',
            apply_action: 'live',
            secret: false,
            secret_configured: false,
            pending: false,
            value: state.zip,
            file_value: state.fileZip,
          },
        ],
      },
    ],
  })

  function applyChanges(changes) {
    for (const [key, change] of Object.entries(changes || {})) {
      if (key !== 'ZIP_FILENAME_ENCODING') continue
      if (change.action === 'restore_file') {
        state.zip = state.fileZip
        state.zipSource = 'file'
      } else {
        state.zip = change.value
        state.zipSource = 'web'
      }
    }
    state.version += 1
    state.effectiveVersion = `eff-${state.version}`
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
    if (path === '/api/settings/groups/review' && request.method() === 'PATCH') {
      assert(payload?.group_version === state.version, 'review save must use the current group version')
      assert(payload?.effective_version === state.effectiveVersion, 'review save must use the current effective version')
      assert(payload?.file_version === state.fileVersion, 'review save must use the current file version')
      applyChanges(payload.changes)
      return json(settingsPayload())
    }
    return json({ detail: { code: 'not_found', message: `unmocked ${request.method()} ${path}` } }, 404)
  })

  async function reloadReviewPage() {
    await page.goto('http://127.0.0.1:4173/settings?group=review', { waitUntil: 'domcontentloaded' })
    await revealZip()
  }

  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('http://127.0.0.1:4173/settings?group=document_tools', { waitUntil: 'domcontentloaded' })
  await field('DOCUMENT_SERVICE_URL').waitFor({ state: 'visible' })
  const documentText = await page.locator('body').innerText()
  assert(!documentText.includes('本机文档工具'), 'legacy local tool card must be gone')
  assert(!documentText.includes('LibreOffice') && !documentText.includes('Antiword'), 'legacy local tool fields must be gone')
  assert(await page.getByRole('button', { name: '保存服务设置' }).count() === 0, 'duplicate service save must be gone')
  assert(await page.getByRole('button', { name: '检查本机文档工具' }).count() === 0, 'legacy local tool check must be gone')

  await reloadReviewPage()

  const zipTrigger = field('ZIP_FILENAME_ENCODING')
  assert(await zipTrigger.isVisible(), 'ZIP encoding must be visible in the review group')
  assert(!(await zipTrigger.isDisabled()), 'ZIP encoding must be editable in the review group')
  assert((await zipTrigger.innerText()).includes('gbk'), 'initial ZIP encoding should be visible')
  assert((await page.locator('body').innerText()).includes('ZIP_FILENAME_ENCODING'), 'ZIP env key hint should be shown')

  // Edit and save as a normal live field.
  await chooseZip('utf-8（跨平台标准编码）')
  await saveButton().click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const zipSave = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(
    JSON.stringify(Object.keys(zipSave?.payload?.changes || {})) === JSON.stringify(['ZIP_FILENAME_ENCODING']),
    `ZIP save must submit only ZIP_FILENAME_ENCODING, got ${JSON.stringify(Object.keys(zipSave?.payload?.changes || {}))}`,
  )
  assert(zipSave.payload.changes.ZIP_FILENAME_ENCODING?.value === 'utf-8', 'ZIP save must send the new encoding')
  assert(state.zip === 'utf-8', 'mock backend should have saved the new encoding')
  assert((await zipTrigger.innerText()).includes('utf-8'), 'saved ZIP encoding should remain visible')
  assert(!(await zipTrigger.isDisabled()), 'ZIP encoding must remain editable after save')

  // Restore the file value and keep the control editable.
  await revealZip()
  await page.locator('#setting-ZIP_FILENAME_ENCODING-field').getByRole('button', { name: '清除设置覆盖' }).click()
  await page.getByText('保存时将恢复文件配置', { exact: false }).waitFor()
  await saveButton().click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const restoreRequest = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(
    restoreRequest?.payload?.changes?.ZIP_FILENAME_ENCODING?.action === 'restore_file',
    'ZIP restore must send restore_file',
  )
  assert(state.zipSource === 'file', 'ZIP restore must use the file source')
  assert(state.zip === state.fileZip, 'ZIP restore must fall back to the file value')
  assert((await zipTrigger.innerText()).includes('gb18030'), 'restored ZIP encoding should be visible')
  assert(!(await zipTrigger.isDisabled()), 'ZIP encoding must stay editable after restore')

  await chooseZip('cp437（传统英文 ZIP）')
  await saveButton().click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const editAfterRestore = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(
    editAfterRestore?.payload?.changes?.ZIP_FILENAME_ENCODING?.value === 'cp437',
    'ZIP encoding must be editable after restore',
  )
  assert(state.zip === 'cp437', 'post-restore edit should be saved')

  // Leave the page clean so the next repeatable run does not hit a beforeunload prompt.
  const discard = page.getByRole('button', { name: '取消修改' }).first()
  if (await discard.count()) await discard.click()

  return {
    ok: true,
    checked: [
      'ZIP lives in review and is editable',
      'ZIP saves as a live field',
      'ZIP restores the file value',
      'ZIP stays editable after restore',
      'no legacy local tools or duplicate service save',
    ],
  }
}
