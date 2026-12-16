import assert from 'node:assert/strict'
import test from 'node:test'
import { calculateMiddlewareWorkload, DEFAULT_MIDDLEWARE_PARAMS, getWorkloadTrend } from '../src/lib/workload.js'

test('按新版测算表核对默认参数、15 项明细和合计', () => {
  const params = { grade: 'A', middlewareCount: 12, monthlyProjects: 3 }
  const current = calculateMiddlewareWorkload(DEFAULT_MIDDLEWARE_PARAMS)
  assert.equal(DEFAULT_MIDDLEWARE_PARAMS.protectionInvolvesInternet, false)
  assert.deepEqual(calculateMiddlewareWorkload(params), current)
  // 工作表 I2:I16 与 I17，未涉及互联网。
  const expected = [8.4, 3.36, 1.68, 1.68, 1.344, 6.72, 6.72, 0, 1.344, 8.8704, 3.36, 180, 1.344, 3.36, 6]
  assert.deepEqual(current.rows.map(row => row.summary), expected)
  assert.deepEqual(current.rows.map(row => row.gradeValue), expected)
  assert.deepEqual(current.totals, { grade: 234.1824, summary: 234.1824 })
  assert.equal(calculateMiddlewareWorkload({ ...params, protectionInvolvesInternet: true }).totals.summary, 334.1824)
})

test('脚本适配算式展示实际分段、等级倍率和人天，其他行保持原有说明', () => {
  for (const [grade, middlewareCount, expected] of [
    ['A', 0, '0 × 0.5 × 1.4 = 0 人天'],
    ['A', 12, '12 × 0.5 × 1.4 = 8.4 人天'],
    ['B', 100, '100 × 0.5 × 1.0 = 50 人天'],
    ['C', 101, '(100 × 0.5 + 1 × 0.2) × 0.8 = 40.16 人天'],
    ['A', 150, '(100 × 0.5 + 50 × 0.2) × 1.4 = 84 人天'],
  ]) {
    const { rows } = calculateMiddlewareWorkload({ grade, middlewareCount })
    const expressions = rows.filter(row => row.expression).map(row => [row.name, row.expression])
    assert.deepEqual(expressions, [['脚本编写与适配', expected]])
  }
})

test('零套中间件不计脚本编写与适配人天', () => {
  const result = calculateMiddlewareWorkload({ middlewareCount: 0, monthlyProjects: 0 })
  const script = result.rows.find(row => row.name === '脚本编写与适配')
  assert.equal(script.gradeValue, 0)
  assert.equal(script.summary, 0)
  // 系统数量仍固定为 1，保留每年 6 人天应急演练。
  assert.deepEqual(result.totals, { grade: 6, summary: 6 })
})

for (const [grade, expectedDays] of [
  ['A', [69.3, 70, 70.28, 84]],
  ['B', [49.5, 50, 50.2, 60]],
  ['C', [39.6, 40, 40.16, 48]],
]) {
  test(`${grade} 级脚本适配仅对超过 100 套的部分使用较低单价`, () => {
    for (const [index, middlewareCount] of [99, 100, 101, 150].entries()) {
      const result = calculateMiddlewareWorkload({ ...DEFAULT_MIDDLEWARE_PARAMS, grade, middlewareCount })
      const script = result.rows.find(row => row.name === '脚本编写与适配')
      assert.equal(script.gradeValue, expectedDays[index])
      assert.equal(script.summary, expectedDays[index])
      for (const [total, field] of [['grade', 'gradeValue'], ['summary', 'summary']]) {
        const sum = result.rows.reduce((acc, row) => acc + row[field], 0)
        assert.equal(result.totals[total], Number(sum.toFixed(4)))
      }
    }
  })

  test(`${grade} 级切换是否涉及互联网只影响专项保障和两列合计`, () => {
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
