// Run with Node and a test-only Playwright installation after building frontend/dist.
// All requests are intercepted, including static resources. No listening port or live credentials.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require('playwright')

const root = path.resolve(__dirname, '../frontend/dist')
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
  let sessionUnavailable = false
  let exchanges = 0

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
      const ticket = request.postDataJSON().snc_token
      if (ticket === 'conflict') {
        account = null
        return route.fulfill({ status: 409, json: { detail: { code: 'GOC_IDENTITY_CONFLICT' } } })
      }
      account = ticket
      tag = 'b'.repeat(32)
    }
    if (p.startsWith('/smc_api/auth/')) {
      exchanges++
      if (sessionUnavailable) return route.fulfill({ status: 503, json: { detail: { code: 'AUTH_UNAVAILABLE' } } })
      const json = account ? {
        state: 'authenticated', username: account, display_name: account, user_id: account === 'alice' ? '101' : '102',
      } : { state: 'anonymous' }
      return route.fulfill({ json, headers: account ? { 'X-Upload-Session-Tag': tag } : {} })
    }
    if (p.includes('/review-uploads/')) {
      uploads.push(request.method() + ' ' + p)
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
  assert.deepEqual(uploads, ['DELETE ' + uploadPath], 'valid session may still discard the pending upload')
  console.log('PASS transient verification failure and successful retry')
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
