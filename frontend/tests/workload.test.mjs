import assert from 'node:assert/strict'
import test from 'node:test'
import { calculateMiddlewareWorkload, DEFAULT_MIDDLEWARE_PARAMS, getWorkloadTrend } from '../src/lib/workload.js'

test('默认不涉及互联网，未传重保选项时采用相同口径', () => {
  const params = { grade: 'A', middlewareCount: 30, monthlyProjects: 1 }
  const current = calculateMiddlewareWorkload(DEFAULT_MIDDLEWARE_PARAMS)
  assert.equal(DEFAULT_MIDDLEWARE_PARAMS.protectionInvolvesInternet, false)
  assert.deepEqual(calculateMiddlewareWorkload(params), current)
  assert.deepEqual(current.totals, { grade: 201.156, summary: 201.156 })
})

test('零套中间件不计脚本编写与适配人天', () => {
  const result = calculateMiddlewareWorkload({ middlewareCount: 0, monthlyProjects: 0 })
  const script = result.rows.find(row => row.name === '脚本编写与适配')
  assert.equal(script.gradeValue, 0)
  assert.equal(script.summary, 0)
  // 系统数量仍固定为 1，保留每年 6 人天应急演练。
  assert.deepEqual(result.totals, { grade: 6, summary: 6 })
})

for (const [grade, expected] of [['A', 2.1], ['B', 1.5], ['C', 1.2]]) {
  test(`${grade} 级 30 套脚本适配按等级系数计算并计入两列合计`, () => {
    const result = calculateMiddlewareWorkload({ ...DEFAULT_MIDDLEWARE_PARAMS, grade, middlewareCount: 30 })
    const script = result.rows.find(row => row.name === '脚本编写与适配')
    assert.equal(script.gradeValue, expected)
    assert.equal(script.summary, expected)
    for (const [total, field] of [['grade', 'gradeValue'], ['summary', 'summary']]) {
      const sum = result.rows.reduce((acc, row) => acc + row[field], 0)
      assert.equal(result.totals[total], Number(sum.toFixed(4)))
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
