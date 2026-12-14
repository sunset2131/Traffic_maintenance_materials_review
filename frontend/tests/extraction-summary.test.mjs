// GOC 历史概述的最终原因展示。
//
// Rules covered:
// - 单域 GET 的 unavailable + SUMMARY_SOURCE_QUARANTINED 展示服务端 message，
//   状态不再写成“暂未生成/材料不足”，也不提供重试或后台补算。
// - 合并域 domain_summaries 子项同样展示真实原因，且该分段没有重试入口。
// - 无来源记录（SUMMARY_SOURCE_MISSING）按服务消息展示，同样视为最终状态。
// - 正常的独立 failed 仍可重试；已有 ready 历史正文仍可展示；材料不足说明仍按正文展示。
// - 没有最终原因的空 unavailable 不再承诺“历史轮次会由后台按批次补充”。
// - POST retry 的 409 detail code/message 会落回对应概述卡片，而不是泛化成重试失败。
//
// ExtractedView.vue 是 SFC，node:test 不能直接 import；展示判定集中在
// src/lib/extractionSummary.js，末尾再用源码断言把它绑定回组件。
//
// Run: node --test frontend/tests/extraction-summary.test.mjs

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  buildSummarySections,
  summaryBodyText,
  summaryCanRetry,
  summaryNeedsBackfill,
  summaryReasonText,
  summaryRetryFailure,
  summaryStatusLabel,
  summaryStatusText,
} from '../src/lib/extractionSummary.js'

const QUARANTINED = {
  code: 'SUMMARY_SOURCE_QUARANTINED',
  message: '概述来源已隔离，不能重新生成。请在新一轮审核中重新提交对应清单。',
}
const MISSING = {
  code: 'SUMMARY_SOURCE_MISSING',
  message: '无法确认概述来源。请在新一轮审核中重新提交对应清单。',
}

const statusOf = (summary) => summaryStatusText(summary.status, summaryBodyText(summary), summary.error)

// --- 单域 ---------------------------------------------------------------------------------
const quarantined = { status: 'unavailable', text: null, source_run_id: 12, error: QUARANTINED }
assert.equal(statusOf(quarantined), '无法生成', '隔离来源必须是最终不可用状态')
assert.equal(summaryStatusLabel(quarantined), '无法生成', '单域顶层状态同样不能显示“暂未生成”')
assert.equal(summaryReasonText(quarantined), QUARANTINED.message, '必须展示服务端真实原因')
assert.equal(summaryBodyText(quarantined), '')
assert.equal(summaryCanRetry(quarantined), false, '隔离来源不能重试')
assert.equal(summaryNeedsBackfill(quarantined), false, '隔离来源不能继续探测后台补算')

const missing = { status: 'unavailable', text: null, error: MISSING }
assert.equal(statusOf(missing), '无法生成')
assert.equal(summaryReasonText(missing), MISSING.message, '无来源记录同样使用服务消息')
assert.equal(summaryCanRetry(missing), false)
assert.equal(summaryNeedsBackfill(missing), false)

const failed = {
  status: 'failed',
  text: null,
  error: { code: 'ASSET_SUMMARY_AI_FAILED', message: '系统概述生成失败，请稍后重试。' },
}
assert.equal(statusOf(failed), '生成失败')
assert.equal(summaryReasonText(failed), failed.error.message)
assert.equal(summaryCanRetry(failed), true, '正常独立 failed 仍可人工重试')
assert.equal(summaryNeedsBackfill(failed), false)

const ready = { status: 'ready', text: '历史轮次已生成的系统概述。', source_run_id: 9, error: null }
assert.equal(statusOf(ready), '已生成')
assert.equal(summaryStatusLabel(ready), '已生成')
assert.equal(summaryBodyText(ready), ready.text, '已有 ready 历史正文保持可用')
assert.equal(summaryCanRetry(ready), false)
assert.equal(summaryNeedsBackfill(ready), false)

const shortage = { status: 'unavailable', text: '暂无可用于生成概述的有效资产清单或接口清单内容。', error: null }
assert.equal(statusOf(shortage), '材料不足')
assert.equal(summaryBodyText(shortage), shortage.text, '材料不足说明继续作为正文展示')
assert.equal(summaryReasonText(shortage), '')
assert.equal(summaryNeedsBackfill(shortage), false)

const empty = { status: 'unavailable', text: null, error: null }
assert.equal(statusOf(empty), '暂未生成')
assert.equal(summaryReasonText(empty), '', '没有服务端原因时用中性兜底文案，不承诺后台回填')
assert.equal(summaryNeedsBackfill(empty), true, '仅没有最终原因的空状态才值得低频探测')

// --- 合并域 -------------------------------------------------------------------------------
const merged = {
  status: 'unavailable',
  text: '[B] B 域历史正文',
  domain_summaries: [
    { review_domain: 'B', status: 'ready', text: 'B 域历史正文', source_run_id: 11 },
    { review_domain: 'M', status: 'unavailable', text: null, source_run_id: 22, error: QUARANTINED },
    { review_domain: 'S-OS', status: 'unavailable', text: null, source_run_id: 33, error: MISSING },
  ],
}
const sourceRuns = [
  { review_domain: 'B', review_run_id: 11, run_no: 2, domain_run_no: 2 },
  { review_domain: 'M', review_run_id: 22, run_no: 3, domain_run_no: 2 },
  { review_domain: 'S-OS', review_run_id: 33, run_no: 4, domain_run_no: 1 },
]
assert.equal(summaryStatusLabel(merged, true), '部分无法生成', '合并域有真实正文但存在隔离来源时不能报材料不足')
assert.equal(summaryStatusLabel({ ...merged, text: '', domain_summaries: merged.domain_summaries.slice(1) }, true), '无法生成')
assert.equal(summaryStatusLabel({
  status: 'generating',
  text: '',
  domain_summaries: [{ review_domain: 'M', status: 'unavailable', error: QUARANTINED }, { review_domain: 'B', status: 'generating' }],
}, true), '生成中', '仍有域在生成时不能被最终原因掩盖进度')
const sections = buildSummarySections(merged, sourceRuns)
assert.equal(sections.length, 3)

const [bSection, mSection, osSection] = sections
assert.equal(bSection.status, 'ready')
assert.equal(bSection.text, 'B 域历史正文', '合并域中的 ready 历史正文仍可用')
assert.equal(bSection.canRetry, false)

assert.equal(mSection.reviewDomain, 'M')
assert.equal(mSection.status, 'unavailable')
assert.equal(mSection.text, '')
assert.equal(mSection.error.code, 'SUMMARY_SOURCE_QUARANTINED')
assert.equal(mSection.error.final, true)
assert.equal(mSection.reason, QUARANTINED.message, '合并域子项必须展示真实原因')
assert.equal(mSection.canRetry, false, '隔离来源分段不显示重试')
assert.equal(summaryNeedsBackfill(merged.domain_summaries[1]), false)

assert.equal(osSection.reviewDomain, 'S-OS')
assert.equal(osSection.reason, MISSING.message)
assert.equal(osSection.canRetry, false)

const mergedFailed = buildSummarySections({
  domain_summaries: [
    { review_domain: 'B', status: 'failed', text: null, error: { code: 'ASSET_SUMMARY_SOURCE_CHANGED', message: '清单已变化，请重新核对。' } },
  ],
}, sourceRuns)
assert.equal(mergedFailed[0].status, 'failed')
assert.equal(mergedFailed[0].canRetry, true, '合并域中的正常 failed 仍可单独重试该来源轮次')
assert.equal(mergedFailed[0].retryRunId, 11)

// --- POST retry 的 409 detail --------------------------------------------------------------
function conflict(detail) {
  const error = new Error('Request failed with status code 409')
  error.response = { status: 409, data: { detail } }
  return error
}
const quarantinedRetry = summaryRetryFailure(conflict(QUARANTINED))
assert.equal(quarantinedRetry.status, 409)
assert.equal(quarantinedRetry.code, QUARANTINED.code)
assert.equal(quarantinedRetry.message, QUARANTINED.message)
assert.equal(quarantinedRetry.final, true)

const missingRetry = summaryRetryFailure(conflict(MISSING))
assert.equal(missingRetry.code, MISSING.code)
assert.equal(missingRetry.message, MISSING.message)
assert.equal(missingRetry.final, true)

const transientRetry = summaryRetryFailure(conflict({ code: 'ASSET_EXTRACTION_UNAVAILABLE', message: '该轮没有可用于生成概述的清单内容。' }))
assert.equal(transientRetry.final, false, '非最终错误码仍按原有错误提示处理')

// --- 组件绑定 -----------------------------------------------------------------------------
const source = readFileSync(new URL('../src/components/views/ExtractedView.vue', import.meta.url), 'utf8')
assert.ok(source.includes('buildSummarySections'), 'ExtractedView 必须使用统一的合并域分段判定')
assert.ok(source.includes('summaryCanRetry(assetSummary)'), '单域重试入口必须尊重最终原因')
assert.ok(source.includes('summaryNeedsBackfill'), '后台补算探测必须跳过最终原因')
assert.ok(source.includes('summaryRetryFailure'), '重试失败必须读取服务端 409 code/message')
assert.ok(source.includes('applySummaryRetryFailure'), '409 原因必须落回概述卡片')
assert.ok(source.includes('assetSummaryReason'), '单域不可用必须展示真实原因')
assert.ok(source.includes('assetSummaryStatusLabel'), '合并域顶层状态必须反映最终原因')
assert.equal(source.includes('历史轮次会由后台按批次补充'), false, '不能再无条件承诺历史轮次后台回填')
assert.equal(source.includes('后台按批次补充'), false, '不能保留无条件后台回填文案')
