// Repeatable browser check for container-managed deployment settings.
//
// Run with a Playwright page against http://127.0.0.1:4173/smc/settings?group=deployment.
// The script intercepts /smc_api itself: no backend, database or container runtime is required.
//
// It covers: compose/container/native mode banners, the legacy (missing deployment_mode)
// fallback, read-only managed rows without any edit control or backup/pending value,
// frontend-container value hidden, build booleans, DATABASE_URL secret masking,
// dirty/save isolation, search focus, and wide + narrow layouts.
async (page) => {
  const assert = (condition, message) => {
    if (!condition) throw new Error(message)
  }
  const bodyText = () => page.locator('body').innerText()
  const requests = []
  const SECRET = 'postgresql+psycopg://secret-user:secret-pass@db:5432/review'
  const SECRET_DEFAULT = 'postgresql://default-user:default-pass@localhost/review'
  const state = {
    mode: 'compose',
    deployment: {
      version: 6,
      effectiveVersion: 'eff-6',
      fileVersion: 'file-6',
      poolSize: 5,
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
        value: 9100,
        file_value: 9101,
        minimum: 1,
        maximum: 65535,
      }),
      field('DATABASE_POOL_SIZE', {
        label: '数据库连接池容量',
        type: 'integer',
        value: state.deployment.poolSize,
        file_value: state.deployment.poolSize,
        minimum: 1,
      }),
      field('DEBUG_REVIEW_ENDPOINTS_ENABLED', {
        label: '启用调试接口',
        type: 'boolean',
        value: false,
        file_value: false,
        status: 'inactive',
      }),
    ]
    if (state.mode === undefined || state.mode === 'native') {
      return [
        ...editable,
        field('BACKEND_HOST', { label: '后端监听地址', source: 'process', value: '0.0.0.0', file_value: '0.0.0.0' }),
        field('DATABASE_URL', {
          label: 'PostgreSQL 连接',
          secret: true,
          secret_configured: true,
          value: SECRET,
          default: SECRET_DEFAULT,
        }),
      ]
    }
    return [
      ...editable,
      managed('BACKEND_HOST', 'environment', {
        label: '后端监听地址',
        source: 'process',
        status: 'process_override',
        value: '0.0.0.0',
        pending: true,
        next_value: '127.0.0.1',
        file_value: '10.0.0.9',
      }),
      managed('UPLOAD_DIR', 'environment', { label: '上传目录', source: 'process', value: '/app/uploads' }),
      managed('DATABASE_URL', 'environment', {
        label: 'PostgreSQL 连接',
        source: 'process',
        secret: true,
        secret_configured: true,
        value: SECRET,
        default: SECRET_DEFAULT,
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
    ]
  }

  const settingsPayload = () => {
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

  if (typeof page.unrouteAll === 'function') await page.unrouteAll({ behavior: 'ignoreErrors' })
  page.removeAllListeners('dialog')
  page.on('dialog', (dialog) => dialog.accept().catch(() => {}))
  await page.route('http://127.0.0.1:4173/smc_api/**', async (route) => {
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

    if (path === '/smc_api/auth/session') return json({ state: 'authenticated', username: 'admin' })
    if (path === '/smc_api/systems') return json({ items: [] })
    if (path === '/smc_api/review-tasks') return json({ items: [] })
    if (path === '/smc_api/settings/history') return json({ items: [], total: 0 })
    if (path === '/smc_api/settings') return json(settingsPayload())
    if (path === '/smc_api/settings/groups/deployment' && request.method() === 'PATCH') {
      assert(payload?.group_version === state.deployment.version, 'save must use the current group version')
      assert(payload?.effective_version === state.deployment.effectiveVersion, 'save must use the current effective version')
      assert(payload?.file_version === state.deployment.fileVersion, 'save must use the current file version')
      const changes = payload?.changes || {}
      for (const key of ['BACKEND_HOST', 'UPLOAD_DIR', 'DATABASE_URL', 'FRONTEND_PORT', 'ENTITY_INFORMATION_ENABLED', 'HANDOVER_DELIVERY_ENABLED']) {
        assert(!(key in changes), `${key} is read-only and must never be saved`)
      }
      if (changes.DATABASE_POOL_SIZE?.action === 'set') {
        state.deployment.poolSize = Number(changes.DATABASE_POOL_SIZE.value)
      }
      state.deployment.version += 1
      state.deployment.effectiveVersion = `eff-${state.deployment.version}`
      return json(settingsPayload())
    }
    return json({ detail: { code: 'not_found', message: `unmocked ${request.method()} ${path}` } }, 404)
  })

  const modeCard = () => page.locator('section[aria-labelledby="settings-deployment-mode-title"]')
  const managedCard = () => page.locator('section[aria-labelledby="settings-managed-title"]')
  const managedRow = (key) => page.locator(`#setting-${key}-field`)
  const searchResults = () => page.locator('section[aria-label="搜索结果"]')

  async function reloadSettingsPage() {
    await page.goto('http://127.0.0.1:4173/smc/settings?group=deployment', { waitUntil: 'domcontentloaded' })
    await modeCard().waitFor({ state: 'visible' })
  }

  await page.setViewportSize({ width: 1440, height: 900 })
  await reloadSettingsPage()

  // --- Compose mode: mode banner + grouped read-only card ---------------------------------
  let text = await modeCard().innerText()
  assert(text.includes('部署方式'), 'deployment mode card should be titled 部署方式')
  assert(text.includes('Compose 编排'), 'compose mode should be labelled')
  assert(text.includes('使用项目自带的 Compose 编排'), 'compose mode should explain its maintenance flow')
  assert(text.includes('/app/settings/.env'), 'compose mode should point at the backend settings file')
  await managedCard().waitFor({ state: 'visible' })
  text = await managedCard().innerText()
  assert(text.includes('容器托管参数'), 'managed card title should be present')
  assert(text.includes('6 项只读'), 'managed card should count the read-only fields')
  assert(text.includes('容器环境变量') && text.includes('独立前端容器') && text.includes('镜像构建参数'), 'managed fields should be grouped by maintenance location')
  assert(await managedCard().locator('input, textarea, select, button').count() === 0, 'read-only card must not contain edit controls')

  // Rows explain value, source and key without exposing backups or pending values.
  text = await managedRow('BACKEND_HOST').innerText()
  assert(text.includes('后端监听地址') && text.includes('0.0.0.0'), 'environment value should be shown')
  assert(text.includes('来源') && text.includes('容器环境变量'), 'row should show the container environment source')
  assert(!text.includes('127.0.0.1'), 'next_value must not be shown for a read-only field')
  assert(!text.includes('10.0.0.9'), 'file backup value must not be shown for a read-only field')
  assert(await managedRow('BACKEND_HOST').locator('input').count() === 0, 'read-only row must not render an input')

  text = await managedRow('FRONTEND_PORT').innerText()
  assert(text.includes('独立前端容器') && !text.includes('默认值'), 'backend defaults must not be represented as the frontend source')
  assert(text.includes('请在前端容器查看'), 'frontend container fields should point at the frontend container')
  assert(!text.includes('8080'), 'frontend container default must not be shown')

  text = await managedRow('DATABASE_URL').innerText()
  assert(text.includes('已配置'), 'DATABASE_URL should only show secret_configured')
  assert(text.includes('页面不回显内容'), 'secret read-only field should explain masking')
  assert(await managedRow('DATABASE_URL').locator('input').count() === 0, 'DATABASE_URL must not render an input')
  const pageText = await bodyText()
  assert(!pageText.includes('secret-pass'), 'DATABASE_URL content must never reach the page')
  assert(!pageText.includes('default-pass'), 'DATABASE_URL default must never reach the page')

  assert((await managedRow('ENTITY_INFORMATION_ENABLED').innerText()).includes('已启用'), 'true build record should show 已启用')
  assert((await managedRow('ENTITY_INFORMATION_ENABLED').innerText()).includes('镜像构建参数'), 'build source must identify the image')
  assert((await managedRow('HANDOVER_DELIVERY_ENABLED').innerText()).includes('未知'), 'null build record should show 未知')

  // Read-only pending flags must not produce pending pills or save labels.
  assert(!(await bodyText()).includes('项待生效'), 'read-only fields must not count as pending')
  assert(await page.getByText('清除设置覆盖', { exact: true }).count() === 0, 'read-only fields must not offer restore actions')
  assert(await page.getByText('撤销恢复', { exact: true }).count() === 0, 'read-only fields must not offer undo actions')

  // --- Editable file field keeps restart-save behaviour -----------------------------------
  assert(!(await bodyText()).includes('项未保存'), 'read-only fields must not create an unsaved draft')
  await page.locator('#setting-DATABASE_POOL_SIZE').fill('9')
  await page.getByText('1 项未保存', { exact: false }).waitFor()
  const fileSection = page.locator('section[aria-labelledby="settings-section-file"]')
  await fileSection.getByRole('button', { name: '保存（需重启）' }).click()
  await page.getByText('已写入 .env', { exact: false }).waitFor()
  const patch = requests.filter((item) => item.method === 'PATCH').at(-1)
  assert(JSON.stringify(Object.keys(patch?.payload?.changes || {})) === JSON.stringify(['DATABASE_POOL_SIZE']), 'PATCH must contain only the editable field')
  assert(patch.payload.changes.DATABASE_POOL_SIZE.value === 9, 'the editable value should be saved')
  assert(state.deployment.poolSize === 9, 'mock backend should have received the new pool size')
  assert(!(await bodyText()).includes('项待生效'), 'saving an editable field still leaves no read-only pending item')

  // --- Search can locate a read-only row ---------------------------------------------------
  await page.locator('#settings-search').fill('FRONTEND_PORT')
  await searchResults().waitFor({ state: 'visible' })
  await searchResults().getByRole('button', { name: /FRONTEND_PORT/ }).click()
  await page.waitForFunction(() => document.activeElement?.id === 'setting-FRONTEND_PORT-field')
  assert(await page.locator('#settings-search').inputValue() === '', 'search should clear after focusing the read-only row')

  // Cross-group search also jumps to a managed row in the deployment group.
  await page.goto('http://127.0.0.1:4173/smc/settings?group=review', { waitUntil: 'domcontentloaded' })
  await page.locator('#settings-search').fill('FRONTEND_PORT')
  await searchResults().getByRole('button', { name: /FRONTEND_PORT/ }).click()
  await page.waitForFunction(() => document.activeElement?.id === 'setting-FRONTEND_PORT-field')
  assert(new URL(page.url()).searchParams.get('group') === 'deployment', 'cross-group search should switch to deployment')
  await page.waitForFunction(() => document.activeElement?.id === 'setting-FRONTEND_PORT-field')

  // --- Container mode ---------------------------------------------------------------------
  state.mode = 'container'
  await reloadSettingsPage()
  text = await modeCard().innerText()
  assert(text.includes('独立容器'), 'container mode should be labelled 独立容器')
  assert(text.includes('后端运行在容器中') && !text.includes('/app/settings/.env'), 'container mode should not assume the Compose volume path')
  assert(!text.includes('使用项目自带的 Compose 编排'), 'container mode must not show the compose paragraph')
  assert(await managedCard().innerText().then((value) => value.includes('容器托管参数')), 'managed card should stay in container mode')

  // --- Native mode ------------------------------------------------------------------------
  state.mode = 'native'
  await reloadSettingsPage()
  text = await modeCard().innerText()
  assert(text.includes('原生环境'), 'native mode should be labelled 原生环境')
  assert(text.includes('原生进程部署'), 'native hint should be retained')
  assert(text.includes('系统环境变量优先') && text.includes('重启对应服务后生效'), 'native hint should explain restart semantics')
  assert(await managedCard().count() === 0, 'native deployments have no container-managed read-only fields')
  assert(await page.locator('#setting-BACKEND_HOST').count() === 1, 'native deployment fields should stay editable')
  assert(!(await page.locator('#setting-BACKEND_HOST').isDisabled()), 'native deployment fields should not be disabled')

  // --- Legacy interface: missing deployment_mode ------------------------------------------
  state.mode = undefined
  await reloadSettingsPage()
  text = await modeCard().innerText()
  assert(text.includes('部署与生效方式'), 'legacy mode should use the neutral heading')
  assert(text.includes('未标识部署方式'), 'legacy mode should state that the mode is unknown')
  assert(text.includes('使用项目自带的 Compose 时'), 'legacy note should be unchanged')
  assert(await managedCard().count() === 0, 'legacy payloads must not render a managed card')
  assert(await page.locator('#setting-BACKEND_HOST').count() === 1, 'legacy fields should stay editable')
  assert(!(await page.locator('#setting-BACKEND_HOST').isDisabled()), 'legacy deployment field should remain editable')
  assert(await page.locator('#setting-DATABASE_URL').count() === 1, 'legacy DATABASE_URL stays a normal secret input')
  assert(await page.locator('#setting-DATABASE_URL').inputValue() === '', 'legacy DATABASE_URL still never echoes content')

  // --- Narrow layout ----------------------------------------------------------------------
  state.mode = 'compose'
  await page.setViewportSize({ width: 390, height: 844 })
  await reloadSettingsPage()
  const narrowOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  assert(narrowOverflow <= 1, `narrow layout must not overflow horizontally (${narrowOverflow}px)`)
  assert(await modeCard().isVisible(), 'mode card should remain visible on narrow screens')
  assert(await managedCard().isVisible(), 'managed card should remain visible on narrow screens')
  const narrowRow = await managedRow('FRONTEND_PORT').boundingBox()
  assert(narrowRow && narrowRow.width < 350, 'managed row should fit the narrow viewport')
  const narrowPool = await page.locator('#setting-DATABASE_POOL_SIZE').boundingBox()
  assert(narrowPool && narrowPool.width < 350, 'editable deployment field should fit the narrow viewport')
  assert(await page.locator('#setting-DATABASE_POOL_SIZE').isVisible(), 'editable deployment field should be reachable on narrow screens')
  const narrowText = await bodyText()
  assert(narrowText.includes('请在前端容器查看'), 'frontend container hint should stay readable on narrow screens')

  await page.setViewportSize({ width: 1440, height: 900 })
  await reloadSettingsPage()
  await page.getByRole('button', { name: '取消修改' }).first().click().catch(() => {})

  return {
    ok: true,
    checked: [
      'compose/container/native mode banners', 'legacy interface fallback',
      'managed_by grouping', 'no edit controls in read-only rows', 'no backup/pending values',
      'frontend value hidden with default', 'DATABASE_URL secret masking', 'build booleans and unknown',
      'dirty/pending/save isolation', 'search focus on read-only row', 'wide + narrow layouts',
    ],
    requestCount: requests.length,
    lastPatch: patch?.payload || null,
  }
}
