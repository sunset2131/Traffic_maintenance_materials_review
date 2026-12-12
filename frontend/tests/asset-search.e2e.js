// Run against the built SPA with a Playwright Page. No model or real API needed.
async (page) => {
  const base = 'http://127.0.0.1:4173'
  const calls = []
  const check = (ok, message) => { if (!ok) throw new Error(message) }
  await page.route(base + '/api/**', async route => {
    const url = new URL(route.request().url())
    const path = url.pathname
    calls.push(path)
    const send = json => route.fulfill({ json })
    if (path === '/api/auth/session') return send({ state: 'authenticated', username: 'admin' })
    if (path === '/api/features') return send({ asset_qa_visible: true })
    if (path === '/api/systems') return send({ items: [{ id: 8, system_name: '样例系统' }] })
    if (path === '/api/systems/8/runs') return send({ runs: [{ id: 61, run_no: 3, review_domain: 'B' }] })
    if (path === '/api/asset-search') {
      const offset = Number(url.searchParams.get('offset'))
      const historical = url.searchParams.get('run_id') === '61' && url.searchParams.get('system_id') === '8'
      return send({ items: [{
        id: String(offset + 1), kind: 'host', name: historical ? '历史主机' : '服务器' + (offset + 1),
        system_name: '样例系统', review_run_id: 61, review_domain: 'B', values: { IP: '10.0.0.8' },
      }], offset, total: historical ? 1 : 51, index_state: [], warnings: [] })
    }
    return send({ items: [] })
  })
  await page.goto(base)
  await page.getByText('资产检索', { exact: true }).first().click()
  const button = name => page.getByRole('button', { name, exact: true })
  await button('检索').click()
  await page.getByText('服务器1', { exact: true }).waitFor()
  await button('下一页').click()
  await page.getByText('服务器51', { exact: true }).waitFor()
  await page.locator('main select').first().selectOption('8')
  await page.getByRole('button', { name: /第 3 轮/ }).click()
  await button('检索').click()
  await page.getByText('历史主机', { exact: true }).waitFor()
  check(!/追问|新对话|资产问答/.test(await page.locator('body').innerText()), 'chat controls still present')
  check(!calls.some(path => path.includes('/asset-qa/')), 'unexpected conversation request')
  check(calls.filter(path => path === '/api/asset-search').length === 3, 'unexpected search count')
  return { ok: true }
}
