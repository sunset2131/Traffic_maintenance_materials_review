import assert from 'node:assert/strict'
import test from 'node:test'
import { calculateMiddlewareWorkload, DEFAULT_MIDDLEWARE_PARAMS, getWorkloadTrend } from '../src/lib/workload.js'

test('未指定重保范围时保持原有的中间件工作量', () => {
  const previous = { grade: 'A', middlewareCount: 30, monthlyProjects: 1 }
  const current = calculateMiddlewareWorkload(DEFAULT_MIDDLEWARE_PARAMS)
  assert.deepEqual(calculateMiddlewareWorkload(previous), current)
  assert.equal(current.totals.summary, 350.556)
})

for (const grade of ['A', 'B', 'C']) {
  test(`${grade} 级切换外网重保只影响专项保障和两列合计`, () => {
    const params = { ...DEFAULT_MIDDLEWARE_PARAMS, grade }
    const on = calculateMiddlewareWorkload({ ...params, protectionInvolvesInternet: true })
    const off = calculateMiddlewareWorkload({ ...params, protectionInvolvesInternet: false })
    const index = on.rows.findIndex(row => row.name === '专项保障')
    assert.notEqual(index, -1)
    assert.equal(on.rows[index].gradeValue, 100)
    assert.equal(on.rows[index].summary, 100)
    assert.deepEqual(off.rows, on.rows.map((row, i) =>
      i === index ? { ...row, gradeValue: 0, summary: 0 } : row,
    ))
    for (const column of ['grade', 'summary']) {
      assert.deepEqual(getWorkloadTrend(off.totals[column], on.totals[column]), { direction: 'down', delta: 100 })
    }
  })
}
