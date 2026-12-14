// Run with Node and a test-only Playwright installation after building frontend/dist.
// All requests are intercepted, including static resources. No listening port or live credentials.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require('playwright')

const root = path.resolve(process.env.GOC_TEST_DIST || path.join(__dirname, '../frontend/dist'))
const origin = 'https://review.test'
const entry = origin + '/smc/'
const key = 'handover.pendingUpload.v2'
const uploadPath = '/smc_api/review-uploads/recover-me'

async function check(browser) {
  const context = await browser.newContext({ serviceWorkers: 'block' })
  const uploads = []
  const errors = []
  let account = 'alice'
  let tag = 'a'.repeat(32)
  let pending = false
  let rejectAction = false
  const recoveryHeaders = []
  let sessionUnavailable = false
  let exchanges = 0
  let ticketCount = 0
  let tagOverride
  let busyAtPut = false
  let retryAt = 0
  let releasePut
  let holdPut
  const attemptHeaders = []

  await context.route('**/*', async route => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin !== origin) return route.abort()
    const p = url.pathname
    if (p.startsWith('/smc/')) {
      const file = path.resolve(root, p.slice(5) || 'index.html')
      if (file.startsWith(root + path.sep) && fs.existsSync(file)) return route.fulfill({ path: file })
      return route.fulfill({ status: 404 })
    }
    if (p === '/smc_api/auth/goc') {
      ticketCount++
      const ticket = request.postDataJSON().snc_token
      if (ticket === 'conflict') {
        account = null
        return route.fulfill({ status: 409, json: { detail: { code: 'GOC_IDENTITY_CONFLICT' } } })
      }
      account = ticket
      tag = (account === 'alice' ? 'a' : 'b').repeat(32)
    }
    if (p === '/smc_api/auth/logout') {
      assert.equal(request.method(), 'POST')
      account = null
    }
    if (p.startsWith('/smc_api/auth/')) {
      exchanges++
      if (sessionUnavailable) return route.fulfill({ status: 503, json: { detail: { code: 'AUTH_UNAVAILABLE' } } })
      const json = account ? {
        state: 'authenticated', username: account, display_name: account, user_id: account === 'alice' ? '101' : '102',
      } : { state: 'anonymous' }
      const header = tagOverride?.path === p ? tagOverride.value : tag
      return route.fulfill({ json, headers: account && header ? { 'X-Upload-Session-Tag': header } : {} })
    }
    if (p === '/smc_api/review-uploads' || p.includes('/review-uploads/active')) {
      uploads.push(request.method() + ' ' + p)
      attemptHeaders.push(request.headers()['x-expected-upload-session'])
      if (request.method() === 'PUT') {
        if (retryAt === -1) {
          retryAt = Date.now()
          return route.fulfill({ status: 429, headers: { 'Retry-After': '1' }, json: { detail: { code: 'UPLOAD_BUSY' } } })
        }
        if (retryAt > 0) {
          return route.fulfill({ json: { upload: {
            id: 'active', status: 'awaiting_confirmation', can_continue: true, file_name: 'synthetic.zip',
          } } })
        }
        if (busyAtPut) {
          account = 'bob'
          tag = 'b'.repeat(32)
          return route.fulfill({ status: 429, json: { detail: { code: 'UPLOAD_BUSY' } } })
        }
        await holdPut
        return route.abort('aborted')
      }
      return route.fulfill({ json: { upload: {
        id: 'active', status: request.method() === 'DELETE' ? 'cancelled' : 'created',
      } } })
    }
    if (p.includes('/review-uploads/')) {
      uploads.push(request.method() + ' ' + p)
      recoveryHeaders.push(request.headers()['x-expected-upload-session'])
      if (rejectAction && request.method() === 'DELETE') {
        account = 'bob'
        tag = 'b'.repeat(32)
        return route.fulfill({ status: 409, json: { detail: { code: 'UPLOAD_SESSION_CHANGED' } } })
      }
      if (!pending) return route.fulfill({ status: 404, json: { detail: { code: 'TEST' } } })
      if (request.method() === 'DELETE') {
        return route.fulfill({ json: { upload: { id: 'recover-me', status: 'cancelled' } } })
      }
      return route.fulfill({ json: { upload: {
        id: 'recover-me', status: 'awaiting_confirmation', can_continue: true, file_name: 'sample.zip',
      } } })
    }
    return route.fulfill({ json: { items: [], total: 0, systems: [], tasks: [], active_tasks: [], results: [] } })
  })

  const a = await context.newPage()
  const b = await context.newPage()
  for (const page of [a, b]) {
    page.on('pageerror', error => errors.push(error.name))
    page.setDefaultTimeout(7000)
  }
  async function seed(sessionTag, storageKey = key) {
    await a.evaluate(([name, value]) => {
      sessionStorage.setItem(name, JSON.stringify({ id: 'recover-me', sessionTag: value, savedAt: Date.now() }))
    }, [storageKey, sessionTag])
  }
  async function ready(page) {
    await page.waitForLoadState('networkidle')
    assert.equal(await page.locator('.auth-checking').count(), 0)
  }

  await a.goto(entry)
  await ready(a)
  await seed(tag)
  await a.reload()
  await ready(a)
  assert.deepEqual(uploads.splice(0), ['GET ' + uploadPath])
  await seed('', 'handover.pendingUpload.v1')
  await a.reload()
  await ready(a)
  assert.equal(await a.evaluate(() => sessionStorage.getItem('handover.pendingUpload.v1')), null)
  await seed(tag)
  await b.goto(entry + '?snc-token=bob')
  await ready(b)
  await a.reload()
  await ready(a)
  await seed('a'.repeat(32))
  await a.reload()
  await ready(a)
  assert.equal(await a.evaluate(k => sessionStorage.getItem(k), key), null)
  await seed(tag)
  await b.goto(entry + '?snc-token=conflict')
  await b.waitForLoadState('networkidle')
  await a.locator('.auth-checking').waitFor()
  assert.equal(await a.evaluate(k => sessionStorage.getItem(k), key), null)
  assert.deepEqual(uploads, [])
  assert.equal(b.url(), entry)
  await b.close()
  console.log('PASS same-session recovery, legacy record, two tabs, stale tag and conflict')

  pending = true
  async function openConfirmation(label) {
    account = 'alice'
    tag = 'a'.repeat(32)
    await a.goto(entry)
    await ready(a)
    await seed(tag)
    await a.reload()
    await ready(a)
    const button = a.getByRole('button', { name: label, exact: true })
    await button.waitFor()
    assert.deepEqual(uploads.splice(0), ['GET ' + uploadPath])
    return button
  }
  for (const label of ['继续预审', '修改后重新上传']) {
    const button = await openConfirmation(label)
    // A different tab exchanged its cookie, but this document missed the broadcast.
    account = 'bob'
    tag = 'b'.repeat(32)
    const before = exchanges
    await button.click()
    await a.waitForLoadState('networkidle')
    assert.deepEqual(uploads, [], 'no stale upload action or follow-up query')
    assert.ok(exchanges > before, 'open dialog must reconfirm the session')
    await a.waitForFunction(k => sessionStorage.getItem(k) === null, key)
    console.log('PASS stale open dialog:', label)
  }
  const discard = await openConfirmation('修改后重新上传')
  sessionUnavailable = true
  const before = exchanges
  await discard.click()
  await a.waitForLoadState('networkidle')
  assert.ok(exchanges > before)
  assert.deepEqual(uploads, [], 'do not cancel if the session could not be verified')
  assert.ok(await a.evaluate(k => sessionStorage.getItem(k), key), 'temporary failure must be retryable')
  sessionUnavailable = false
  await discard.click()
  await a.waitForFunction(k => sessionStorage.getItem(k) === null, key)
  assert.deepEqual(uploads.splice(0), ['DELETE ' + uploadPath], 'valid session may still discard the pending upload')
  console.log('PASS transient verification failure and successful retry')
  const racing = await openConfirmation('修改后重新上传')
  rejectAction = true
  await racing.click()
  await a.waitForFunction(k => sessionStorage.getItem(k) === null, key)
  await a.waitForLoadState('networkidle')
  assert.deepEqual(uploads.splice(0), ['DELETE ' + uploadPath], 'do not retry or reconcile after a session mismatch')
  assert.ok(recoveryHeaders.every(value => value === 'a'.repeat(32)), 'use the original session for recovery and discard')
  rejectAction = false
  account = 'alice'
  tag = 'a'.repeat(32)
  console.log('PASS session change between verification and DELETE does not trigger a follow-up lookup')
  // Hold the PUT open. Compare a valid cancellation with a missed change broadcast.
  for (const scenario of ['normal', 'changed', 'retry', 'busy']) {
    account = 'alice'
    tag = 'a'.repeat(32)
    const attemptTag = tag
    busyAtPut = scenario === 'busy'
    retryAt = scenario === 'retry' ? -1 : 0
    holdPut = new Promise(resolve => { releasePut = resolve })
    await a.goto(entry)
    await ready(a)
    await a.getByRole('button', { name: '投递纳管材料', exact: true }).click()
    await a.getByRole('button', { name: '确认无误，去上传', exact: true }).click()
    await a.getByPlaceholder('请输入系统名称').fill('Synthetic demo')
    await a.getByText('B 域', { exact: true }).last().click()
    await a.locator('input[type=file][accept=".zip"]').last().setInputFiles({
      name: 'synthetic.zip', mimeType: 'application/zip', buffer: Buffer.from('504b0506' + '00'.repeat(18), 'hex'),
    })
    await Promise.all([
      a.waitForRequest(r => r.method() === 'PUT' && r.url().endsWith('/active/content')),
      a.getByRole('button', { name: '开始完整审核', exact: true }).click(),
    ])
    if (scenario === 'retry') {
      await a.getByRole('button', { name: '继续预审', exact: true }).waitFor()
      assert.ok(retryAt > 0 && Date.now() - retryAt >= 950, 'respect Retry-After')
      assert.deepEqual(uploads.splice(0).map(item => item.split(' ')[0]), ['POST', 'PUT', 'GET', 'PUT'])
      assert.deepEqual(attemptHeaders.splice(0), Array(4).fill(attemptTag))
      await a.evaluate(k => sessionStorage.removeItem(k), key)
      console.log('PASS same-session 429 content retry')
      continue
    }
    if (scenario === 'changed') {
      account = 'bob'
      tag = 'b'.repeat(32)
    }
    try {
      if (!busyAtPut) await a.getByRole('button', { name: '取消上传', exact: true }).click()
      await a.waitForFunction(k => sessionStorage.getItem(k) === null, key)
    } finally {
      releasePut()
    }
    await a.waitForLoadState('networkidle')
    const expected = ['POST /smc_api/review-uploads', 'PUT /smc_api/review-uploads/active/content']
    if (scenario === 'normal') expected.push('DELETE /smc_api/review-uploads/active')
    assert.deepEqual(uploads.splice(0), expected, 'only the original session may cancel the upload')
    assert.deepEqual(attemptHeaders.splice(0), expected.map(() => attemptTag))
    console.log('PASS in-flight upload:', scenario)
  }
  for (const [path, value] of [
    ['/smc_api/auth/session', ''],
    ['/smc_api/auth/session', 'malformed'],
    ['/smc_api/auth/goc', ''],
    ['/smc_api/auth/goc', 'malformed'],
  ]) {
    const viaMenu = path === '/smc_api/auth/goc'
    let previousTab
    if (viaMenu) {
      // Only the exchange header is affected. The old tab can still query the new session.
      account = 'bob'
      tag = 'b'.repeat(32)
      previousTab = await context.newPage()
      await previousTab.goto(entry)
      await previousTab.getByRole('button', { name: 'bob 账号操作' }).waitFor({ timeout: 7000 })
    }
    await seed(tag)
    tagOverride = { path, value }
    const ticketsBefore = ticketCount
    await a.goto(entry + (viaMenu ? '?snc-token=alice' : ''))
    await a.waitForLoadState('networkidle')
    assert.equal(await a.getByRole('button', { name: '投递纳管材料' }).count(), 0)
    assert.match(await a.locator('.auth-checking [role=alert]').innerText(), /上传会话标记/)
    assert.equal(await a.evaluate(k => sessionStorage.getItem(k), key), null)
    if (previousTab) {
      await previousTab.getByRole('button', { name: 'alice 账号操作' }).waitFor({ timeout: 5000 })
      await previousTab.close()
    }
    tagOverride = undefined
    await a.getByRole('button', { name: '重新检查登录状态' }).click()
    await a.getByRole('button', { name: '投递纳管材料' }).waitFor()
    assert.equal(ticketCount, ticketsBefore + Number(viaMenu), 'retry must not exchange a second ticket')
    assert.deepEqual(uploads, [])
    console.log('PASS', path, value || 'missing', 'tag and retry')
  }
  console.log('PASS missing and malformed tags block upload until authenticated retry')
  await a.evaluate(() => history.pushState(history.state, '', '?view=synthetic'))
  const beforeLogout = ticketCount
  await a.getByRole('button', { name: /账号操作$/ }).click()
  await a.getByText('退出本平台', { exact: true }).click()
  await a.locator('.auth-checking').waitFor()
  assert.equal(account, null)
  for (const navigate of [() => a.goBack(), () => a.goForward()]) {
    await navigate()
    await a.waitForLoadState('networkidle')
    await a.locator('.auth-checking').waitFor()
    assert.equal(await a.getByRole('button', { name: '投递纳管材料' }).count(), 0)
    assert.equal(ticketCount, beforeLogout)
    assert.ok(!a.url().includes('snc-token'))
  }
  console.log('PASS logout and history navigation cannot restore a user or replay a ticket')
  assert.deepEqual(errors, [])
  await context.close()
}

async function run() {
  const browser = await chromium.launch({ headless: true, channel: process.env.GOC_TEST_BROWSER || undefined })
  try {
    await check(browser)
  } finally {
    await browser.close()
  }
}
run().catch(error => {
  console.error(error.message)
  process.exitCode = 1
})
