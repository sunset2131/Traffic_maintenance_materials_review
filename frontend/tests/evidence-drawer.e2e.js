// Repeatable browser check for the review evidence drawer (source evidence list + PDF preview).
//
// Run with a Playwright page (for example the Playwright MCP
// browser_run_code_unsafe tool, passing this file as `filename`) against
// http://127.0.0.1:4173/ (build with `npm --prefix frontend run build`, then
// `npm --prefix frontend run preview -- --port 4173`).
//
// The script stubs /api itself: no backend, database or document service is needed.
// It covers: historical evidence run labels, fast row switching with a slow success and a
// slow failure, manual retry after 429 / 503, readable PDFs without a match, Blob JSON
// error decoding, closing mid-flight, focus restore and a 390px viewport.
async (page) => {
  const BASE = 'http://127.0.0.1:4173'
  const assert = (condition, message) => {
    if (!condition) throw new Error(message)
  }
  const text = async (locator) => (await locator.innerText()).replace(/\s+/g, ' ').trim()
  const bodyText = async () => (await page.locator('body').innerText()).replace(/\s+/g, ' ')

  if (typeof page.unrouteAll === 'function') await page.unrouteAll({ behavior: 'ignoreErrors' })
  page.removeAllListeners('dialog')
  page.on('dialog', (dialog) => dialog.accept().catch(() => {}))

  // Track object URLs so leak assertions can see both creation and revocation.
  await page.addInitScript(() => {
    const created = []
    const revoked = []
    const create = URL.createObjectURL.bind(URL)
    const revoke = URL.revokeObjectURL.bind(URL)
    URL.createObjectURL = (blob) => {
      const url = create(blob)
      created.push(url)
      return url
    }
    URL.revokeObjectURL = (url) => {
      revoked.push(url)
      revoke(url)
    }
    window.__evidenceUrls = { created, revoked }
  })

  const SYSTEM_ID = 11
  const ITEM_ONE = 501
  const ITEM_TWO = 502
  const ITEM_THREE = 503
  // Primary keys and system-global round numbers are deliberately different, and the domain
  // round numbers differ too: the drawer must display run_no and never fall back to either id.
  const RUN_ONE = 101
  const RUN_TWO = 102
  const RUN_THREE = 103
  const HISTORIC_RUN = 77
  const ROUND_ONE = 3
  const ROUND_TWO = 4
  const ROUND_THREE = 5
  const ROUND_HISTORIC = 2

  const system = {
    id: SYSTEM_ID,
    system_name: '临港生产系统',
    display_name: '临港生产系统',
    review_domain: 'B',
    system_type: '应用系统',
    run_count: 4,
    latest_review_at: '2026-12-12T09:30:00',
    latest_status: 'failed',
    latest_score: 72.5,
    overall_status: 'failed',
    overall_score: 72.5,
    overall_coverage_rate: 88,
  }

  const itemOne = {
    id: ITEM_ONE,
    review_item_id: ITEM_ONE,
    run_id: RUN_ONE,
    run_no: ROUND_ONE,
    domain_run_no: 9,
    system_id: SYSTEM_ID,
    review_domain: 'B',
    item_name: '网络访问控制',
    reason: '边界访问控制策略缺少默认拒绝说明。',
    score: 72,
    passed: false,
    pass: false,
    review_status: 'failed',
    fields: { source_ip: { value: '10.20.30.40', source: 'A-网络配置.docx', evidence: '10.20.30.40' } },
  }
  const itemTwo = {
    id: ITEM_TWO,
    review_item_id: ITEM_TWO,
    run_id: RUN_TWO,
    run_no: ROUND_TWO,
    domain_run_no: 8,
    system_id: SYSTEM_ID,
    review_domain: 'B',
    item_name: '访问控制策略',
    reason: '策略命中顺序缺少说明。',
    score: 65,
    passed: false,
    pass: false,
    review_status: 'failed',
    fields: { policy: { value: 'deny all', source: 'B-访问控制.xlsx', evidence: 'deny all' } },
  }

  const itemThree = {
    id: ITEM_THREE,
    review_item_id: ITEM_THREE,
    run_id: RUN_THREE,
    run_no: ROUND_THREE,
    domain_run_no: 7,
    system_id: SYSTEM_ID,
    review_domain: 'B',
    item_name: '人工确认复核',
    reason: '人工确认轮次沿用基准轮次的原句证据。',
    score: 80,
    passed: true,
    pass: true,
    review_status: 'warning',
    fields: { conclusion: { value: '确认通过', source: 'H-确认单.pdf', evidence: '确认通过' } },
  }

  let markdownReads = 0
  let readingScenario = 'ok'
  let comparisonMode = 'changed'
  const evidenceOne = {
    can_compare: true,
    run_id: RUN_ONE,
    run_no: ROUND_ONE,
    item_id: ITEM_ONE,
    item_name: itemOne.item_name,
    evidences: [
      {
        id: 'ev-a',
        markdown_status: 'available',
        field_name: '源 IP 地址',
        value: '10.20.30.40',
        source_file_name: 'A-网络配置.docx',
        evidence: '10.20.30.40',
        evidence_run_id: HISTORIC_RUN,
        evidence_run_no: ROUND_HISTORIC,
        status: 'ready',
      },
      {
        id: 'ev-b',
        field_name: '监听端口',
        value: 'TCP 443',
        source_file_name: 'B-访问控制.xlsx',
        evidence: 'TCP 443',
        evidence_run_id: RUN_ONE,
        evidence_run_no: ROUND_ONE,
        status: 'ready',
      },
      {
        // Old row from an API version without evidence_run_no: the record id must be labelled
        // as a record id, never rendered as a round number.
        id: 'ev-c',
        field_name: '扫描件说明',
        value: '边界策略已评审',
        source_file_name: 'C-扫描.pdf',
        evidence: '边界策略已评审',
        evidence_run_id: HISTORIC_RUN,
        status: 'ready',
      },
      {
        id: 'ev-d',
        field_name: '运维账号',
        value: 'admin',
        source_file_name: 'D-账号.xlsx',
        evidence: 'admin',
        evidence_run_id: HISTORIC_RUN,
        evidence_run_no: ROUND_HISTORIC,
        status: 'privacy_redacted',
      },
      {
        id: 'ev-e',
        field_name: '接口地址',
        value: 'https://docs.internal',
        source_file_name: 'E-接口配置.docx',
        evidence: 'https://docs.internal',
        evidence_run_id: RUN_ONE,
        evidence_run_no: ROUND_ONE,
        status: 'ready',
      },
      {
        id: 'ev-f',
        field_name: '服务响应',
        value: 'invalid',
        source_file_name: 'F-服务.docx',
        evidence: 'invalid',
        evidence_run_id: RUN_ONE,
        evidence_run_no: ROUND_ONE,
        status: 'ready',
      },
      {
        // No traceable source origin at all: both the record id and the round number are empty.
        id: 'ev-i',
        field_name: '未归属来源',
        value: 'n/a',
        source_file_name: 'I-旧档案.txt',
        evidence: '历史片段',
        evidence_run_id: null,
        evidence_run_no: null,
        status: 'archive_missing',
      },
    ],
  }

  const evidenceThree = {
    run_id: RUN_THREE,
    run_no: ROUND_THREE,
    item_id: ITEM_THREE,
    item_name: itemThree.item_name,
    evidences: [
      {
        id: 'ev-h',
        field_name: '确认结论',
        value: '确认通过',
        source_file_name: 'H-确认单.pdf',
        evidence: '确认通过',
        evidence_run_id: RUN_ONE,
        evidence_run_no: ROUND_ONE,
        status: 'ready',
      },
    ],
  }

  const evidenceTwo = {
    run_id: RUN_TWO,
    run_no: ROUND_TWO,
    item_id: ITEM_TWO,
    item_name: itemTwo.item_name,
    evidences: [
      {
        id: 'ev-g',
        field_name: '默认策略',
        value: 'deny all',
        source_file_name: 'G-策略.xlsx',
        evidence: 'deny all',
        evidence_run_id: RUN_TWO,
        evidence_run_no: ROUND_TWO,
        status: 'ready',
      },
    ],
  }

  // Simulates an older backend: no top-level run_no and no per-row evidence_run_no.
  const legacyEvidence = (payload) => {
    const { run_no, ...rest } = payload
    return {
      ...rest,
      evidences: rest.evidences.map(({ evidence_run_no, ...row }) => row),
    }
  }
  let stripRounds = false
  // Optional per-request delay for the evidence list, keyed "runId:itemId".
  const evidenceDelays = {}

  // Per-evidence preview plan. Handlers read this object at request time, so a test step can
  // change the plan before clicking. `mode`: matches | no-match | ambiguous | down | config |
  // invalid | busy1 | busy2.
  const previews = {
    'ev-a': { delay: 70, mode: 'matches', matches: '2:100:200,3:10:20' },
    'ev-b': { delay: 60, mode: 'matches', matches: '1:11:22' },
    'ev-c': { delay: 40, mode: 'no-match' },
    'ev-e': { delay: 40, mode: 'config' },
    'ev-f': { delay: 40, mode: 'invalid' },
    'ev-g': { delay: 40, mode: 'matches', matches: '1:5:6' },
    'ev-h': { delay: 40, mode: 'matches', matches: '1:7:8' },
  }
  const attempts = {}
  const pdfBytes = Buffer.from('%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n')
  const previewPaths = []
  const evidencePaths = []

  const json = (route, data, status = 200, headers = {}) => route.fulfill({
    status,
    headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', ...headers },
    body: JSON.stringify(data),
  })
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

  await page.route(`${BASE}/api/**`, async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname

    if (path === '/api/auth/session') return json(route, { state: 'authenticated', username: 'admin' })
    if (path === '/api/features') return json(route, { asset_qa_visible: false })
    if (path === '/api/systems') return json(route, { items: [system] })
    if (path === '/api/review-tasks') return json(route, { items: [] })
    if (path === `/api/systems/${SYSTEM_ID}/review-summary`) {
      return json(route, {
        average_score: 72.5,
        passed: 5,
        total: 8,
        coverage_rate: 88,
        domains: [{
          id: RUN_ONE,
          run_no: ROUND_ONE,
          domain_run_no: 9,
          status: 'failed',
          review_domain: 'B',
          average_score: 72.5,
          reviewed_at: '2026-12-01T10:00:00',
        }],
      })
    }
    if (path === `/api/systems/${SYSTEM_ID}/review-items`) {
      return json(route, { items: [itemOne, itemTwo, itemThree], total: 3 })
    }

    const evidenceMatch = path.match(new RegExp(`^/api/review-runs/(\\d+)/items/(\\d+)/evidence$`))
    if (evidenceMatch) {
      evidencePaths.push(path)
      const runId = Number(evidenceMatch[1])
      const itemId = Number(evidenceMatch[2])
      const delay = evidenceDelays[`${runId}:${itemId}`] || 0
      if (delay) await sleep(delay)
      let payload = null
      if (runId === RUN_ONE && itemId === ITEM_ONE) payload = evidenceOne
      else if (runId === RUN_TWO && itemId === ITEM_TWO) payload = evidenceTwo
      else if (runId === RUN_THREE && itemId === ITEM_THREE) payload = evidenceThree
      try {
        if (!payload) return await json(route, { detail: { code: 'item_missing', message: '检查项不存在。' } }, 404)
        return await json(route, stripRounds ? legacyEvidence(payload) : payload)
      } catch (_error) {
        // The drawer aborted this list request (close, item switch): nothing left to answer.
        return undefined
      }
    }

    if (path.endsWith('/evidence/ev-a/comparison')) {
      const side = markdown => ({ file_name: 'A-网络配置.docx', markdown, warnings: [] })
      if (comparisonMode === 'error') return json(route, { detail: { code: 'source_ambiguous', message: '无法配对。' } }, 409)
      if (comparisonMode === 'slow') await page.waitForTimeout(600)
      return json(route, {
        run_id: RUN_ONE, item_id: ITEM_ONE, evidence_id: 'ev-a', evidence_run_id: HISTORIC_RUN,
        previous_run_no: 2, base_run_no: 2, current_run_no: 3, status: 'changed',
        before: side('变更前'), after: side('变更后'), lines: [[1, null, '变更前'], [null, 1, '变更后']],
      })
    }
    if (path.endsWith('/evidence/ev-a/markdown')) {
      markdownReads++
      if (readingScenario === 'busy') {
        return json(route, { detail: { code: 'HEAVY_REQUEST_BUSY', message: '服务繁忙' } }, 429, { 'Retry-After': '1' })
      }
      return json(route, {
        run_id: RUN_ONE, item_id: ITEM_ONE, evidence_id: 'ev-a',
        evidence_run_id: readingScenario === 'mismatch' ? RUN_ONE : HISTORIC_RUN,
        evidence_run_no: ROUND_HISTORIC, file_name: 'A-网络配置.docx', format: 'docx',
        markdown: '## 概况\n\n| 位置 | 说明 |\n| --- | --- |\n| 甲 | 交接记录 |\n\n## 步骤\n\n- 交接记录\n\n<img src="https://example.invalid/x">', warnings: [],
      })
    }

    const previewMatch = path.match(new RegExp(`^/api/review-runs/(\\d+)/items/(\\d+)/evidence/([^/]+)/preview\\.pdf$`))
    if (previewMatch) {
      const evidenceId = decodeURIComponent(previewMatch[3])
      previewPaths.push({ path, runId: Number(previewMatch[1]), itemId: Number(previewMatch[2]), evidenceId })
      const plan = previews[evidenceId] || { delay: 40, mode: 'matches', matches: '' }
      attempts[evidenceId] = (attempts[evidenceId] || 0) + 1
      const attempt = attempts[evidenceId]
      await sleep(plan.delay || 0)
      try {
        if (plan.mode === 'matches') {
          return await route.fulfill({
            status: 200,
            headers: {
              'content-type': 'application/pdf',
              'x-evidence-preview-status': 'ready',
              'x-evidence-matches': plan.matches || '',
              'cache-control': 'no-store',
            },
            body: pdfBytes,
          })
        }
        if (plan.mode === 'no-match') {
          return await route.fulfill({
            status: 200,
            headers: {
              'content-type': 'application/pdf',
              'x-evidence-preview-status': 'evidence_not_found',
              'x-evidence-matches': '',
              'cache-control': 'no-store',
            },
            body: pdfBytes,
          })
        }
        if (plan.mode === 'ambiguous') {
          return await json(route, { detail: { code: 'source_ambiguous', message: '同名来源不唯一，无法确定原件。' } }, 409)
        }
        if (plan.mode === 'down') {
          return await json(route, { detail: { code: 'service_unavailable', message: '文档服务暂时不可用。' } }, 503)
        }
        if (plan.mode === 'damaged') {
          return await json(route, { detail: { code: 'conversion_failed', message: '来源文件无法打开。' } }, 409)
        }
        if (plan.mode === 'non-pdf') {
          return await route.fulfill({ status: 200, contentType: 'text/html', body: '<p>Preview temporarily unavailable</p>' })
        }
        if (plan.mode === 'config') {
          return await json(route, { detail: { code: 'service_configuration_error', message: '文档服务配置无效。' } }, 503)
        }
        if (plan.mode === 'invalid') {
          return await json(route, {
            detail: { code: 'service_response_invalid', message: '文档服务响应无效。', request_id: 'a'.repeat(32) },
          }, 502, { 'x-request-id': 'b'.repeat(32) })
        }
        if (plan.mode === 'busy1' && attempt <= 1) {
          return await json(route, { detail: { code: 'HEAVY_REQUEST_BUSY', message: '平台请求过于频繁。' } }, 429, { 'retry-after': '1' })
        }
        if (plan.mode === 'busy2' && attempt <= 2) {
          return await json(route, { detail: { code: 'HEAVY_REQUEST_BUSY', message: '平台请求过于频繁。' } }, 429, { 'retry-after': '1' })
        }
        // busy1 / busy2 recover after their 429 budget; everything else falls back to a match.
        return await route.fulfill({
          status: 200,
          headers: {
            'content-type': 'application/pdf',
            'x-evidence-preview-status': 'ready',
            'x-evidence-matches': plan.matches || '',
            'cache-control': 'no-store',
          },
          body: pdfBytes,
        })
      } catch (_error) {
        // The page aborted the request (row/item switch, close): nothing left to answer.
        return undefined
      }
    }

    return json(route, { detail: { code: 'not_found', message: `unmocked ${request.method()} ${path}` } }, 404)
  })

  const urls = () => page.evaluate(() => window.__evidenceUrls)
  const previewFrame = () => page.locator('iframe[title="带证据高亮的源文件预览"]')
  const frameSrc = () => previewFrame().getAttribute('src')
  const previewTitle = () => page.locator('section[aria-modal="true"] p.font-semibold.text-xs').filter({ hasText: /来源轮次|源文件版式预览/ }).first()
  const locate = (fieldName) => page.getByRole('button', { name: `在源文件中定位：${fieldName}` })
  const drawer = () => page.locator('section[aria-modal="true"][aria-label$="源文件"]')
  const drawerText = async () => text(drawer())

  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`${BASE}/?e2e=${Date.now()}`, { waitUntil: 'domcontentloaded' })
  await page.getByRole('button', { name: '快览' }).first().waitFor()
  await page.getByRole('button', { name: '快览' }).first().click()
  const quickDrawer = page.locator('div[role="dialog"][aria-label$="快速预览"]')
  await quickDrawer.waitFor()
  await quickDrawer.getByRole('button', { name: '源文件', exact: true }).first().waitFor()
  await quickDrawer.getByRole('button', { name: '源文件', exact: true }).first().click()
  await drawer().waitFor()

  // 1. History source: evidence run differs from the check item's own run, but the request still
  //    uses the item's own run id, and the excerpt/report context stays visible. Displayed rounds
  //    are the system-global run_no values, which differ from both primary keys and domain rounds.
  await locate('源 IP 地址').waitFor()
  assert(evidencePaths.includes(`/api/review-runs/${RUN_ONE}/items/${ITEM_ONE}/evidence`), 'evidence list must use the item run id')
  const firstText = await drawerText()
  assert(firstText.includes('检查项所属轮次 第 3 轮'), `item round must use the global run_no, got "${firstText}"`)
  assert(!firstText.includes('检查项所属轮次 #101'), 'item round must not fall back to the primary key')
  assert(firstText.includes('证据来源轮次 第 2 轮'), 'historical evidence source round must use the global run_no')
  assert(firstText.includes('历史轮次'), 'historical evidence must be labelled as a historical run')
  assert(!firstText.includes('证据来源轮次 #'), 'evidence source round must not fall back to the primary key')
  assert(!firstText.includes('第 77 轮') && !firstText.includes('第 101 轮'), 'primary keys must never be rendered as round numbers')
  assert(!firstText.includes('第 9 轮'), 'domain_run_no must never be rendered as the system round')
  assert(firstText.includes('来源记录 ID #77'), 'old row without evidence_run_no must label its primary key as a record id')
  // ev-c (old API row) and ev-i (no traceable source at all) both show an explicit missing round.
  const notRecordedCount = (firstText.match(/证据来源轮次 未记录/g) || []).length
  assert(notRecordedCount === 2, `missing source rounds must be shown as 未记录, got ${notRecordedCount} labels`)
  assert(firstText.includes('I-旧档案.txt'), 'empty-source evidence must still list its saved source name')
  assert(!firstText.includes('证据来源轮次 null'), 'missing source round must not render null')
  assert(firstText.includes('原文摘录'), 'evidence excerpt must stay visible')
  assert(firstText.includes('复制原文'), 'excerpt copy action must stay available')
  assert(firstText.includes('边界访问控制策略缺少默认拒绝说明。'), 'check item reason must stay visible')

  assert(markdownReads === 0, 'should not prefetch markdown')
  await drawer().getByRole('button', { name: '阅读正文：源 IP 地址' }).click()
  const reader = drawer().locator('section[aria-label="材料正文"]')
  await reader.locator('table').waitFor({ timeout: 6000 })
  assert(await reader.locator('img, a, script').count() === 0, 'no live HTML')
  await reader.getByRole('button', { name: '目录', exact: true }).click()
  await reader.getByRole('button', { name: '步骤' }).click()
  await reader.getByPlaceholder('在正文中查找').fill('交接记录')
  await reader.locator('table mark').waitFor()
  await reader.getByRole('button', { name: '下一个搜索结果' }).click()
  await reader.locator('p mark').waitFor()
  const downloadReady = page.waitForEvent('download')
  await reader.getByRole('button', { name: '下载 Markdown' }).click()
  const download = await downloadReady
  assert(download.suggestedFilename() === 'A-网络配置.md', 'markdown filename')
  assert(markdownReads === 1, 'one request including search and download')

  const afterDownload = await urls()
  assert(afterDownload.created.length === 1 && afterDownload.revoked.includes(afterDownload.created[0]), 'release markdown download URL')

  const compare = drawer().getByRole('button', { name: '对比材料：源 IP 地址' })
  await compare.click()
  const comparison = drawer().locator('section[aria-label="复审材料对比"]')
  await comparison.getByText('内容变化待核').waitFor()
  assert((await text(comparison)).includes('变更前') && (await text(comparison)).includes('变更后'), 'both sides of comparison')
  for (const [side, no] of [['基准', 2], ['本轮', 3]]) {
    const ready = page.waitForEvent('download')
    await comparison.getByRole('button', { name: '下载' + side + ' Markdown' }).click()
    assert((await ready).suggestedFilename().startsWith('第' + no + '轮-'), 'download identifies source')
  }
  const comparisonDownloads = await urls()
  assert(comparisonDownloads.created.every(url => comparisonDownloads.revoked.includes(url)), "release comparison URLs")
  assert(comparisonDownloads.created.length === 3, 'paired downloads')
  comparisonMode = 'error'
  await drawer().getByRole('button', { name: '阅读正文：源 IP 地址' }).click()
  await reader.locator('table').waitFor()
  await compare.click()
  await comparison.getByText(/无法配对/).waitFor()
  assert(!(await text(comparison)).includes('变更前'), 'error clears old content')
  comparisonMode = 'slow'
  await drawer().getByRole('button', { name: '阅读正文：源 IP 地址' }).click()
  await reader.locator('table').waitFor()
  await compare.click()
  await comparison.getByText(/正在核对/).waitFor()

  // 2. Fast row switching: a slow success for row A must not replace the current row B preview.
  previews['ev-a'].delay = 800
  previews['ev-b'].delay = 60
  await locate('源 IP 地址').click()
  await locate('监听端口').click()
  await previewFrame().waitFor()
  let title = await text(previewTitle())
  assert(title.includes('B-访问控制.xlsx'), `slow success must not impersonate the current row, got "${title}"`)
  assert(title.includes('来源轮次 第 3 轮'), 'preview title must show the current evidence global run_no')
  assert(!title.includes('#101'), 'preview title must not show the primary key as a round')
  let src = await frameSrc()
  assert(src.includes('#page=1&zoom=125,11,22'), `current match highlight expected, got ${src}`)
  await page.waitForTimeout(1000)
  src = await frameSrc()
  title = await text(previewTitle())
  assert(title.includes('B-访问控制.xlsx'), 'stale slow success must not update the preview title later')
  assert(src.includes('#page=1&zoom=125,11,22'), 'stale slow success must not replace match points')
  let state = await urls()
  const staleUrls = state.created.slice(comparisonDownloads.created.length).filter((url) => state.revoked.includes(url))
  assert(state.created.length === comparisonDownloads.created.length + 1, `aborted requests must not create object URLs, created ${state.created.length}`)
  assert(staleUrls.length === 0, 'the displayed object URL must still be alive')

  // 3. Switching after a successful preview frees the old PDF immediately.
  const bUrl = src.split('#')[0]
  previews['ev-a'].delay = 500
  await locate('源 IP 地址').click()
  await page.getByText('正在生成带高亮的源文件预览…').waitFor()
  state = await urls()
  assert(state.revoked.includes(bUrl), 'the previous PDF object URL must be revoked when switching rows')
  await previewFrame().waitFor()
  title = await text(previewTitle())
  src = await frameSrc()
  assert(title.includes('A-网络配置.docx') && title.includes('来源轮次 第 2 轮'), `historical preview title expected, got "${title}"`)
  assert(!title.includes('#77'), 'historical preview title must not show the primary key as a round')
  assert(src.includes('#page=2&zoom=125,100,200'), 'first match of the slow success should be highlighted')
  assert((await bodyText()).includes('第 2 页 · 1/2'), 'match counter must use the parsed page/coordinate header')
  await page.getByRole('button', { name: '下一处证据' }).click()
  src = await frameSrc()
  assert(src.includes('#page=3&zoom=125,10,20'), 'next match navigation must move to the second match point')

  // 4. A slow failure from an abandoned row must never surface on the current evidence.
  previews['ev-a'] = { delay: 700, mode: 'ambiguous' }
  previews['ev-b'].delay = 50
  await locate('源 IP 地址').click()
  await locate('监听端口').click()
  await page.waitForTimeout(950)
  assert(!(await bodyText()).includes('无法预览该证据'), 'stale slow failure must not show an error for the current row')
  assert(!(await bodyText()).includes('source_ambiguous'), 'stale failure code must not leak into the drawer')
  assert((await text(previewTitle())).includes('B-访问控制.xlsx'), 'current preview must survive a stale failure')

  // 5. Current row failure: Blob JSON detail is decoded, reason + stable code are shown, and only
  //    non-retryable failures hide the manual retry.
  previews['ev-a'] = { delay: 120, mode: 'ambiguous' }
  await locate('源 IP 地址').click()
  await page.getByText('无法预览该证据').waitFor()
  const failureText = await bodyText()
  assert(failureText.includes('同名来源不唯一，无法确定原件。'), `Blob error detail must be decoded, got "${failureText}"`)
  assert(failureText.includes('错误码 source_ambiguous'), 'stable error code must be shown')
  assert(failureText.includes('同名文件'), 'ambiguous source must explain its own reason')
  assert((await page.getByRole('button', { name: '重试当前证据' }).count()) === 0, 'ambiguous evidence must not offer a retry')
  assert((await previewFrame().count()) === 0, 'a failed preview must not keep the previous PDF')

  // 6. 503 service_unavailable: manual retry for the current evidence, then success.
  previews['ev-b'] = { delay: 80, mode: 'down' }
  await locate('监听端口').click()
  await page.getByText('无法预览该证据').waitFor()
  assert((await bodyText()).includes('文档服务暂时不可用'), 'unavailable service reason must be shown')
  const retryButton = page.getByRole('button', { name: '重试当前证据' })
  assert(await retryButton.count() === 1, 'service_unavailable must offer a manual retry')
  previews['ev-b'] = { delay: 50, mode: 'matches', matches: '1:11:22' }
  attempts['ev-b'] = 0
  await retryButton.click()
  await previewFrame().waitFor()
  assert(!(await bodyText()).includes('无法预览该证据'), 'successful retry must clear the failure panel')
  assert(!(await bodyText()).includes('重试当前证据'), 'retry action must disappear after success')
  assert((await frameSrc()).includes('#page=1&zoom=125,11,22'), 'retry must load the current evidence preview')

  // 7. 429 keeps the platform auto-retry (once, honouring Retry-After) and then offers the
  //    manual retry for the current evidence.
  previews['ev-b'] = { delay: 30, mode: 'busy1' }
  attempts['ev-b'] = 0
  await locate('监听端口').click()
  await previewFrame().waitFor({ timeout: 8000 })
  assert(attempts['ev-b'] === 2, `HEAVY_REQUEST_BUSY must auto-retry once, got ${attempts['ev-b']} attempts`)

  previews['ev-b'] = { delay: 30, mode: 'busy2' }
  attempts['ev-b'] = 0
  await locate('监听端口').click()
  await page.getByText('无法预览该证据').waitFor({ timeout: 8000 })
  const busyText = await bodyText()
  assert(busyText.includes('平台请求过于频繁。'), '429 server message must be shown')
  assert(busyText.includes('请等待 1 秒后重试'), '429 must keep the Retry-After hint')
  assert(await page.getByRole('button', { name: '重试当前证据' }).count() === 1, '429 must offer a manual retry')
  previews['ev-b'] = { delay: 40, mode: 'matches', matches: '1:11:22' }
  attempts['ev-b'] = 0
  await page.getByRole('button', { name: '重试当前证据' }).click()
  await previewFrame().waitFor()
  assert(!(await bodyText()).includes('无法预览该证据'), 'manual retry after 429 must recover')

  // 8. Readable PDF without a match: the PDF stays available, the hint replaces the error, and
  //    there is no match navigation or retry.
  previews['ev-c'] = { delay: 40, mode: 'no-match' }
  await locate('扫描件说明').click()
  await previewFrame().waitFor()
  const noMatchText = await bodyText()
  assert(noMatchText.includes('保存的证据原句未在文件中精确命中'), 'no-match PDF must explain why there is no highlight')
  assert((await previewFrame().count()) === 1, 'no-match PDF must still be readable')
  assert((await page.getByRole('button', { name: '下一处证据' }).count()) === 0, 'no-match PDF must not show match navigation')
  assert((await page.getByRole('button', { name: '重试当前证据' }).count()) === 0, 'no-match PDF is not an error and must not offer a retry')

  // 9. Configuration / invalid response errors: tell the user to contact the administrator and
  //    do not offer retry; expose the safe request id when the service returns one.
  previews['ev-e'] = { delay: 40, mode: 'config' }
  await locate('接口地址').click()
  await page.getByText('无法预览该证据').waitFor()
  let errorText = await bodyText()
  assert(errorText.includes('联系管理员检查配置'), 'configuration errors must point to the administrator')
  assert((await page.getByRole('button', { name: '重试当前证据' }).count()) === 0, 'configuration errors must not offer retry')

  previews['ev-f'] = { delay: 40, mode: 'invalid' }
  await locate('服务响应').click()
  await page.getByText('无法预览该证据').waitFor()
  errorText = await bodyText()
  assert(errorText.includes('联系管理员核对服务版本'), 'invalid responses must point to the administrator')
  assert(errorText.includes('请求标识 ' + 'b'.repeat(32)), 'platform request id must remain available')
  assert(errorText.includes('文档服务请求标识 ' + 'a'.repeat(32)), 'document service request id must remain available')
  assert((await page.getByRole('button', { name: '重试当前证据' }).count()) === 0, 'invalid responses must not offer retry')

  for (const [mode, reason] of [['damaged', '来源文件无法打开'], ['non-pdf', '未返回有效的 PDF']]) {
    previews['ev-f'] = { mode }
    await locate('服务响应').click()
    await page.getByText(reason, { exact: false }).waitFor()
    assert(await previewFrame().count() === 0, 'invalid content must not open in the preview frame')
    assert(await retryButton.count() === 0, 'file and protocol errors must not prompt an immediate retry')
  }

  // 10. Non-ready rows keep their own reason and do not start a preview.
  assert((await bodyText()).includes('未开放原文'), 'privacy_redacted row must show its own reason')
  assert((await page.getByRole('button', { name: '在源文件中定位：运维账号' }).count()) === 0, 'non-ready rows must not offer a preview button')

  // 11. Close during a slow preview: the request is cancelled, nothing is applied, focus returns
  //     to the trigger, and an already displayed object URL is revoked on close.
  previews['ev-a'] = { delay: 700, mode: 'matches', matches: '2:100:200' }
  await locate('源 IP 地址').click()
  await page.waitForTimeout(120)
  const beforeClose = await urls()
  await page.keyboard.press('Escape')
  await drawer().waitFor({ state: 'detached' })
  await page.waitForTimeout(900)
  state = await urls()
  assert(state.created.length === beforeClose.created.length, 'a cancelled preview must not create an object URL after close')
  assert(!(await bodyText()).includes('无法预览该证据'), 'cancelled previews must not render errors')
  const focusedName = await page.evaluate(() => document.activeElement?.innerText?.replace(/\s+/g, ' ').trim() || '')
  assert(focusedName === '源文件', `closing must restore focus to the trigger, got "${focusedName}"`)

  // 12. Reopen, get a preview, close: the displayed object URL is released.
  await quickDrawer.getByRole('button', { name: '源文件', exact: true }).first().click()
  await locate('源 IP 地址').waitFor()
  previews['ev-a'] = { delay: 50, mode: 'matches', matches: '2:100:200' }
  await locate('源 IP 地址').click()
  await previewFrame().waitFor()
  const liveUrl = (await frameSrc()).split('#')[0]
  await page.keyboard.press('Escape')
  await drawer().waitFor({ state: 'detached' })
  state = await urls()
  assert(state.revoked.includes(liveUrl), 'closing must revoke the displayed PDF object URL')

  // 13. Switching check item/run: the drawer requests evidence with the new item's own run id and
  //     never reuses the previous item's preview state.
  await quickDrawer.waitFor()
  await quickDrawer.getByRole('button', { name: '源文件', exact: true }).nth(1).click()
  await drawer().waitFor()
  await locate('默认策略').waitFor()
  await page.waitForTimeout(100)
  assert(evidencePaths.includes(`/api/review-runs/${RUN_TWO}/items/${ITEM_TWO}/evidence`), 'switching items must query the new item run')
  assert((await drawerText()).includes('检查项所属轮次 第 4 轮'), 'the drawer must show the current item global run_no')
  assert(!(await drawerText()).includes('第 8 轮'), 'domain_run_no must not replace the global run_no')
  assert(!(await drawerText()).includes('第 3 轮'), 'the previous item round must not survive the switch')
  assert(!(await bodyText()).includes('A-网络配置.docx'), 'the previous item evidence must not survive the switch')
  previews['ev-g'] = { delay: 40, mode: 'matches', matches: '1:5:6' }
  await locate('默认策略').click()
  await previewFrame().waitFor()
  assert((await text(previewTitle())).includes('来源轮次 第 4 轮'), 'the new item preview must carry its own global run_no')
  assert((await bodyText()).includes('本轮'), 'same-run evidence must be labelled as the current round')

  // 14. Mobile readability: at 390px the evidence rows, source-run label and retry flow stay
  //     usable and the page does not overflow horizontally.
  const smallPreview = page.getByRole('button', { name: '重试当前证据' })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.waitForTimeout(150)
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  assert(overflow <= 1, `mobile drawer must not overflow horizontally (${overflow}px)`)
  const mobileTitle = page.getByText('G-策略.xlsx · 来源轮次 第 4 轮')
  assert(await mobileTitle.isVisible(), 'mobile preview title must stay readable')
  await mobileTitle.scrollIntoViewIfNeeded()
  const titleBox = await mobileTitle.boundingBox()
  assert(titleBox && titleBox.y >= 0 && titleBox.y + titleBox.height <= 845, 'mobile preview title must scroll into view')
  const mobileFrameBox = await previewFrame().boundingBox()
  assert(mobileFrameBox && mobileFrameBox.height >= 200, `mobile preview iframe must keep a usable height, got ${mobileFrameBox?.height}`)
  await drawer().getByRole('button', { name: '关闭' }).click()
  await drawer().waitFor({ state: 'detached' })
  await quickDrawer.waitFor()
  await quickDrawer.getByRole('button', { name: '源文件', exact: true }).first().click()
  await locate('监听端口').waitFor()
  const readFirst = drawer().getByRole('button', { name: '阅读正文：源 IP 地址' })
  readingScenario = 'busy'
  await readFirst.click()
  await reader.getByRole('alert').waitFor({ timeout: 4000 })
  await reader.getByRole('button', { name: '重试读取' }).waitFor({ timeout: 4000 })
  assert(markdownReads === 4, 'a busy reader must not automatically re-submit')
  readingScenario = 'ok'
  await reader.getByRole('button', { name: '重试读取' }).click()
  await reader.locator('table').waitFor({ timeout: 4000 })
  assert(markdownReads === 5, 'manual retry must send exactly one request')
  const mobileOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  assert(mobileOverflow <= 1, 'mobile reader must not overflow the viewport')
  await reader.getByRole('button', { name: '查看版式' }).click()
  await reader.waitFor({ state: 'detached' })
  readingScenario = 'mismatch'
  await readFirst.click()
  await reader.getByText(/无法核对正文与证据来源/).waitFor({ timeout: 4000 })
  assert(await reader.locator('table').count() === 0, 'discard a response for another source run')
  assert(await reader.getByRole('button', { name: '下载 Markdown' }).count() === 0, 'do not download mismatched content')
  readingScenario = 'ok'
  previews['ev-b'] = { delay: 40, mode: 'down' }
  await locate('监听端口').click()
  await page.getByText('无法预览该证据').waitFor()
  assert(await smallPreview.count() === 1, 'mobile failure must expose the manual retry')
  await smallPreview.scrollIntoViewIfNeeded()
  const retryBox = await smallPreview.boundingBox()
  assert(retryBox && retryBox.y >= 0 && retryBox.y + retryBox.height <= 845, 'mobile retry must be reachable by scrolling the drawer')
  previews['ev-b'] = { delay: 40, mode: 'matches', matches: '1:11:22' }
  attempts['ev-b'] = 0
  await smallPreview.click()
  await previewFrame().waitFor()
  const recoveredBox = await previewFrame().boundingBox()
  assert(recoveredBox && recoveredBox.height >= 200, 'mobile retry result must stay readable')
  await drawer().getByRole('button', { name: '关闭' }).click()
  await drawer().waitFor({ state: 'detached' })

  // 15. Recheck / manual-confirmation shaped data: the check item belongs to a later run while
  //     the saved evidence points to the base run. The preview must query the item's own run and
  //     the drawer must label the base run as historical.
  await page.setViewportSize({ width: 1440, height: 900 })
  await quickDrawer.waitFor()
  await quickDrawer.getByRole('button', { name: '源文件', exact: true }).nth(2).click()
  await drawer().waitFor()
  await locate('确认结论').waitFor()
  assert(evidencePaths.includes(`/api/review-runs/${RUN_THREE}/items/${ITEM_THREE}/evidence`), 'recheck evidence list must use the recheck run id')
  const recheckText = await drawerText()
  assert(recheckText.includes('检查项所属轮次 第 5 轮'), 'recheck item global run_no must be displayed')
  assert(recheckText.includes('证据来源轮次 第 3 轮'), 'recheck evidence must point at its base run global run_no')
  assert(!recheckText.includes('检查项所属轮次 #103') && !recheckText.includes('证据来源轮次 #101'), 'recheck rounds must not show primary keys')
  assert(recheckText.includes('历史轮次'), 'base-run evidence must be labelled historical')
  await locate('确认结论').click()
  await previewFrame().waitFor()
  assert((await text(previewTitle())).includes('H-确认单.pdf · 来源轮次 第 3 轮'), 'recheck preview title must show the base global run_no')
  assert(previewPaths.some((entry) => entry.runId === RUN_THREE && entry.itemId === ITEM_THREE && entry.evidenceId === 'ev-h'), 'recheck preview must query the recheck run')
  await drawer().getByRole('button', { name: '关闭' }).click()
  await drawer().waitFor({ state: 'detached' })

  // 16. Loading / close / late list response: a pending list shows 读取中… instead of a stale round,
  //     and a slow response from a closed drawer must not repopulate a later item's rows or round.
  evidenceDelays[`${RUN_ONE}:${ITEM_ONE}`] = 600
  await quickDrawer.waitFor()
  await quickDrawer.getByRole('button', { name: '源文件', exact: true }).first().click()
  await drawer().waitFor()
  await page.getByText('检查项所属轮次 读取中…').waitFor()
  const loadingText = await drawerText()
  assert(loadingText.includes('检查项所属轮次 读取中…'), `pending list must show a loading round, got "${loadingText}"`)
  assert(!loadingText.includes('检查项所属轮次 第 5 轮'), 'pending list must clear the previous item round')
  await page.keyboard.press('Escape')
  await drawer().waitFor({ state: 'detached' })
  await page.waitForTimeout(800)
  await quickDrawer.waitFor()
  await quickDrawer.getByRole('button', { name: '源文件', exact: true }).nth(1).click()
  await drawer().waitFor()
  await locate('默认策略').waitFor()
  await page.waitForTimeout(400)
  const afterLate = await drawerText()
  assert(afterLate.includes('检查项所属轮次 第 4 轮'), 'a late response must not replace the current item round')
  assert(afterLate.includes('证据来源轮次 第 4 轮'), 'a late response must not replace the current item rows')
  assert(!afterLate.includes('A-网络配置.docx'), 'a late response from a closed drawer must not repopulate rows')
  delete evidenceDelays[`${RUN_ONE}:${ITEM_ONE}`]
  await drawer().getByRole('button', { name: '关闭' }).click()
  await drawer().waitFor({ state: 'detached' })

  // 17. Legacy API without run_no / evidence_run_no: the item round, every source round and the
  //     preview title explicitly say 未记录, while primary keys stay labelled as record ids only.
  stripRounds = true
  await quickDrawer.waitFor()
  await quickDrawer.getByRole('button', { name: '源文件', exact: true }).first().click()
  await drawer().waitFor()
  await locate('源 IP 地址').waitFor()
  const legacyText = await drawerText()
  assert(legacyText.includes('检查项所属轮次 未记录'), 'legacy item without run_no must show 未记录')
  assert(!legacyText.includes('检查项所属轮次 #101'), 'legacy item must not show its primary key as a round')
  assert(legacyText.includes('来源记录 ID #77'), 'legacy source id must be labelled as a record id')
  assert(!legacyText.includes('第 2 轮') && !legacyText.includes('第 77 轮') && !legacyText.includes('第 101 轮'), 'legacy response must not invent a round number')
  assert(!legacyText.includes('第 9 轮'), 'legacy item must not use domain_run_no as a round')
  const legacyNotRecorded = (legacyText.match(/证据来源轮次 未记录/g) || []).length
  assert(legacyNotRecorded === 7, `every legacy row must show an explicit missing round, got ${legacyNotRecorded}`)
  assert(!legacyText.includes('证据来源轮次 null'), 'legacy missing round must not render null')
  previews['ev-a'] = { delay: 40, mode: 'matches', matches: '2:100:200' }
  await locate('源 IP 地址').click()
  await previewFrame().waitFor()
  const legacyTitle = await text(previewTitle())
  assert(legacyTitle.includes('来源轮次未记录'), `legacy preview title must say 未记录, got "${legacyTitle}"`)
  assert(legacyTitle.includes('记录 ID #77'), 'legacy preview title must label the primary key as a record id')
  assert(!legacyTitle.includes('第 2 轮') && !legacyTitle.includes('第 77 轮'), 'legacy preview title must not fake a round number')
  assert(previewPaths.some((entry) => entry.runId === RUN_ONE && entry.itemId === ITEM_ONE && entry.evidenceId === 'ev-a'), 'legacy preview must still query by primary key ids')
  await drawer().getByRole('button', { name: '关闭' }).click()
  await drawer().waitFor({ state: 'detached' })
  stripRounds = false

  // 18. Switching back to the current API shows the global rounds again: no stale 未记录 survives.
  await quickDrawer.waitFor()
  await quickDrawer.getByRole('button', { name: '源文件', exact: true }).first().click()
  await drawer().waitFor()
  await locate('源 IP 地址').waitFor()
  const restoredText = await drawerText()
  assert(restoredText.includes('检查项所属轮次 第 3 轮'), 'restored response must show the item global run_no again')
  assert(!restoredText.includes('检查项所属轮次 未记录'), 'a stale 未记录 must not survive a fresh response')
  assert(restoredText.includes('证据来源轮次 第 2 轮'), 'restored rows must show their global run_no again')
  await drawer().getByRole('button', { name: '关闭' }).click()
  await drawer().waitFor({ state: 'detached' })

  return {
    ok: true,
    checked: [
      'historical source run label and item run request',
      'global run_no differs from primary keys and domain rounds',
      'legacy row / empty source show explicit 未记录',
      'fast row switch drops slow success',
      'fast row switch drops slow failure',
      'Blob JSON error decoding and stable code',
      'manual retry after 503 and 429 (auto-retry preserved)',
      'readable PDF without match',
      'configuration / invalid response hints',
      'close cancels slow preview and releases object URLs',
      'focus restore after close',
      'item/run switch uses the new run and clears old state',
      'loading round, close and late list response isolation',
      'legacy API without run_no shows 未记录 and record ids only',
      '390px mobile readability and retry',
      'Markdown reading, search, download, manual retry and source mismatch',
      'recheck/manual-confirmation base-run evidence',
    ],
    markdownReads,
    previewRequests: previewPaths.length,
  }
}
