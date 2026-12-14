// 材料提取页的系统概述展示判定。
//
// 隔离来源（SUMMARY_SOURCE_QUARANTINED）和无来源记录（SUMMARY_SOURCE_MISSING）都是后端的
// 最终结论：概述不会再生成，后台也不会补算，人工重试只会收到同样的 409。页面必须展示服务端
// 给出的真实原因，不能继续显示“排队中 / 后台按批次补充 / 重试”。
// 正常的独立 failed 仍允许人工重试；已有正文（包括历史 ready 正文）仍照常展示。

import { readErrorInfo, reviewDomainOf } from './format.js'

const FINAL_SOURCE_ERROR_CODES = new Set(['SUMMARY_SOURCE_QUARANTINED', 'SUMMARY_SOURCE_MISSING'])

export function summaryErrorInfo(summary) {
  const error = summary && typeof summary.error === 'object' ? summary.error : null
  const code = String(error?.code || '')
  const message = String(error?.message || '').trim()
  return { code, message, final: FINAL_SOURCE_ERROR_CODES.has(code) }
}

export function isFinalSummarySourceError(code) {
  return FINAL_SOURCE_ERROR_CODES.has(String(code || ''))
}

// 隔离来源/无来源记录是最终原因：即使旧数据残留正文，也不能再把它当作可用概述展示。
export function summaryShowsFinalReason(summary) {
  return summary?.status === 'unavailable' && summaryErrorInfo(summary).final
}

export function summaryStatusText(status, text = '', error = null) {
  if (status === 'unavailable') {
    if (String(error?.message || '').trim()) return '无法生成'
    return String(text || '').trim() ? '材料不足' : '暂未生成'
  }
  const map = {
    ready: '已生成',
    pending: '排队中',
    generating: '生成中',
    failed: '生成失败',
  }
  return map[status] || status || '未就绪'
}

// 可直接展示的正文：ready 的历史正文、材料不足说明都保留；最终原因只显示原因本身。
export function summaryBodyText(summary) {
  if (!summary || summaryShowsFinalReason(summary)) return ''
  return String(summary.text || '')
}

// 失败或不可用的真实原因；没有服务端原因时返回空串，由页面用中性兜底文案。
export function summaryReasonText(summary) {
  if (!summary) return ''
  const { message } = summaryErrorInfo(summary)
  if (summary.status === 'failed') return message || '系统概述生成失败，请稍后点击重试。'
  if (summary.status === 'unavailable') return message
  return ''
}

export function summaryCanRetry(summary) {
  if (summary?.status !== 'failed') return false
  return !summaryErrorInfo(summary).final
}

// 只有“暂无正文且没有最终原因”的历史轮次才值得低频探测后台回填。
export function summaryNeedsBackfill(summary) {
  if (!summary) return true
  if (summary.status !== 'unavailable') return false
  if (String(summary.text || '').trim()) return false
  return !summaryShowsFinalReason(summary)
}

// 单域直接取顶层 summary；合并域顶层没有 error，需要看各域分段是否已给出最终原因。
export function summaryStatusLabel(summary, merged = false) {
  const items = Array.isArray(summary?.domain_summaries) ? summary.domain_summaries : []
  if (merged && summary?.status === 'unavailable' && items.some((item) => summaryErrorInfo(item).final)) {
    return summaryBodyText(summary).trim() ? '部分无法生成' : '无法生成'
  }
  return summaryStatusText(summary?.status, summaryBodyText(summary), summary?.error)
}

// 合并模式下按 domain_summaries 生成每域卡片；单域模式由调用方直接使用顶层 summary。
export function buildSummarySections(summary, sourceRuns = []) {
  const list = Array.isArray(summary?.domain_summaries) ? summary.domain_summaries : []
  return list.map((item, index) => {
    const domain = reviewDomainOf(item.review_domain)
    const source = (sourceRuns || []).find((run) => reviewDomainOf(run.review_domain) === domain)
    const status = item.status || 'unavailable'
    const error = summaryErrorInfo(item)
    return {
      key: `${domain}-${index}`,
      reviewDomain: domain,
      status,
      text: summaryBodyText(item),
      error,
      reason: summaryReasonText(item),
      runText: source ? `域内第 ${source.domain_run_no ?? source.run_no} 轮` : '',
      retryRunId: source?.review_run_id || null,
      canRetry: Boolean(source?.review_run_id) && summaryCanRetry(item),
    }
  })
}

// POST retry 的 409 detail 与 GET 使用同一 code/message，直接取服务端原因。
export function summaryRetryFailure(error, fallback = '重试生成概述失败。') {
  const info = readErrorInfo(error, fallback)
  return {
    status: info.status,
    code: info.code || '',
    message: info.message || fallback,
    final: isFinalSummarySourceError(info.code),
  }
}
