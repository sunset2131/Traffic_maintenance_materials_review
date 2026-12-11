// Repeatable browser check: 保存服务设置 must not submit unrelated local doc-tool drafts.
//
// Run with a Playwright page (for example the Playwright MCP
// browser_run_code_unsafe tool, passing this file as `filename`) against
// http://127.0.0.1:4173/settings?group=document_tools.
//
// The script intercepts /api itself: no backend, database or document service is needed.
async (page) => {
  const assert = (condition, message) => {
    if (!condition) throw new Error(message)
  }
  const field = (key) => page.locator(`#setting-${key}`)
  const requests = []
  const TOKEN = 'MixedDraftToken-5'
  const state = {
    version: 4,
    effectiveVersion: 'eff-4',
    fileVersion: 'file-4',
    url: 'https://docs.internal/document/',
    libreoffice: '',
    antiwordMap: 'UTF-8.txt',
  }

  const settingsPayload = () => ({
    groups: [
      { key: 'review_ai', label: '审核 AI', version: 1, effective_version: 'eff-ai', file_version: 'file-ai', fields: [] },
      { key: 'mail', label: '邮件通道', version: 1, effective_version: 'eff-mail', file_version: 'file-mail', fields: [] },
      {
        key: 'document_tools',
        label: '通用文档解析服务',
        version: state.version,
        effective_version: state.effectiveVersion,
        file_version: state.fileVersion,
        fields: [
          {
            key: 'DOCUMENT_SERVICE_URL', label: '服务接口地址', type: 'string', advanced: false,
            source: 'web', status: 'available', apply_action: 'live', secret: false,
            secret_configured: false, pending: false, value: state.url,
          },
          {
            key: 'DOCUMENT_SERVICE_TOKEN', label: '访问 Token', type: 'string', advanced: false,
            source: 'web', status: 'available', apply_action: 'live', secret: true,
            secret_configured: true, pending: false,
          },
          {
            key: 'LIBREOFFICE_PATH', label: 'LibreOffice 路径', type: 'string', advanced: false,
            source: 'web', status: 'available', apply_action: 'live', secret: false,
            secret_configured: false, pending: false, value: state.libreoffice,
          },
          {
            key: 'ANTIWORD_MAP', label: 'Antiword 字符映射', type: 'string', advanced: true,
            source: 'web', status: 'available', apply_action: 'live', secret: false,
            secret_configured: false, pending: false, value: state.antiwordMap,
          },
        ],
      },
    ],
  })

  function applyChanges(changes) {
    for (const [key, change] of Object.entries(changes || {})) {
      if (change.action === 'restore_file') continue
      if (key === 'DOCUMENT_SERVICE_URL') state.url = String(change.value).trim()
      else if (key === 'LIBREOFFICE_PATH') state.libreoffice = change.value
      else if (key === 'ANTIWORD_MAP') state.antiwordMap = change.value
    }
    state.version += 1
    state.effectiveVersion = `eff-${state.version}`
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
      assert(payload?.group_version === state.version, 'save must use the current group version')
      applyChanges(payload.changes)
      return json(settingsPayload())
    }
    return json({ detail: { code: 'not_found', message: `unmocked ${request.method()} ${path}` } }, 404)
  })

  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('http://127.0.0.1:4173/settings?group=document_tools', { waitUntil: 'domcontentloaded' })
  await field('DOCUMENT_SERVICE_URL').waitFor({ state: 'visible' })

  // Mixed drafts: service pair plus an unrelated local doc-tool draft.
  await field('LIBREOFFICE_PATH').fill('/opt/libreoffice/program/soffice')
  await field('DOCUMENT_SERVICE_URL').fill('https://docs-mixed.internal/document/')
  await field('DOCUMENT_SERVICE_TOKEN').fill(TOKEN)
  await page.getByRole('button', { name: '保存服务设置' }).click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()

  const serviceSave = requests.filter((item) => item.method === 'PATCH').at(-1)
  const savedKeys = Object.keys(serviceSave?.payload?.changes || {}).sort()
  assert(
    JSON.stringify(savedKeys) === JSON.stringify(['DOCUMENT_SERVICE_TOKEN', 'DOCUMENT_SERVICE_URL']),
    `保存服务设置 must send only the service pair, got ${JSON.stringify(savedKeys)}`,
  )
  assert(serviceSave.payload.changes.DOCUMENT_SERVICE_TOKEN?.value === TOKEN, 'service save must include the new Token')
  assert(serviceSave.payload.changes.DOCUMENT_SERVICE_URL?.value === 'https://docs-mixed.internal/document/', 'service save must include the new URL')
  assert(!('LIBREOFFICE_PATH' in (serviceSave?.payload?.changes || {})), 'local doc-tool draft must stay out of the service save')
  assert(state.libreoffice === '', 'mock backend must not have received the local draft')

  // The unrelated draft is still there and still dirty, so the section save can submit it.
  assert(await field('LIBREOFFICE_PATH').inputValue() === '/opt/libreoffice/program/soffice', 'local draft must survive the service save')
  assert(await field('DOCUMENT_SERVICE_URL').inputValue() === 'https://docs-mixed.internal/document/', 'saved URL should remain visible')
  assert(await field('DOCUMENT_SERVICE_TOKEN').inputValue() === '', 'Token input should be blank after save')
  assert(!(await page.locator('body').innerText()).includes(TOKEN), 'saved page must not echo the Token')

  await page.locator('section[aria-labelledby="settings-section-live"]').getByRole('button', { name: '保存', exact: true }).click()
  await page.getByText('运行时设置已保存并生效。', { exact: false }).waitFor()
  const sectionSave = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(
    JSON.stringify(Object.keys(sectionSave?.payload?.changes || {})) === JSON.stringify(['LIBREOFFICE_PATH']),
    `section save must submit the leftover local draft, got ${JSON.stringify(Object.keys(sectionSave?.payload?.changes || {}))}`,
  )
  assert(state.libreoffice === '/opt/libreoffice/program/soffice', 'mock backend should now receive the local draft')

  // Leave the page clean so the next repeatable run does not hit a beforeunload prompt.
  const discard = page.getByRole('button', { name: '取消修改' }).first()
  if (await discard.count()) await discard.click()

  return { ok: true, checked: ['service save excludes local drafts', 'leftover local draft still saves'] }
}
