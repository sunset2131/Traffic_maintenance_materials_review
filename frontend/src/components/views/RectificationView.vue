<template>
  <div class="flex flex-col gap-4">
    <div class="card flex flex-wrap items-center justify-between gap-3 p-4">
      <div>
        <h2 class="label">整改清单</h2>
        <p class="mt-0.5 text-xs text-[color:var(--color-muted)]">按优先级汇总本轮未通过的检查项</p>
      </div>
      <span class="badge bg-[#f1f3f6] text-[color:var(--color-muted)]">{{ items.length }} 项</span>
    </div>

    <p v-if="!report" class="card p-10 text-center text-sm text-[color:var(--color-muted)]">选择审核历史后查看整改项。</p>
    <p v-else-if="!items.length" class="card p-10 text-center text-sm text-[color:var(--color-ok)]">本轮报告没有整改项。</p>

    <div v-else class="flex flex-col gap-4">
      <AppCard v-for="item in items" :key="item.item_name" body-class="p-5">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <h3 class="text-base font-semibold text-[color:var(--color-ink)]">{{ item.item_name || '未命名检查项' }}</h3>
              <StatusBadge kind="priority" :value="item.priority" />
            </div>
            <p class="mt-2 text-sm leading-6 text-[color:var(--color-muted)]">{{ item.reason || '暂无审核说明。' }}</p>
          </div>
          <div class="shrink-0 rounded-[var(--radius-ctl)] bg-[#f8f9fb] px-4 py-2 text-center">
            <p class="text-[0.62rem] text-[color:var(--color-faint)]">评分</p>
            <p class="num text-xl font-semibold text-[color:var(--color-ink)]">{{ formatScore(item.score) }}</p>
          </div>
        </div>

        <div class="mt-4 grid gap-4 lg:grid-cols-3">
          <div>
            <h4 class="text-xs font-semibold text-[color:var(--color-muted)]">缺失字段</h4>
            <div v-if="item.missing_fields?.length" class="mt-2 flex flex-wrap gap-2">
              <span v-for="field in item.missing_fields" :key="field" class="rounded-full bg-[color:var(--color-bad-soft)] px-2.5 py-1 text-xs font-medium text-[color:var(--color-bad)]">{{ field }}</span>
            </div>
            <p v-else class="mt-2 text-sm text-[color:var(--color-muted)]">无缺失字段。</p>
          </div>
          <div>
            <h4 class="text-xs font-semibold text-[color:var(--color-muted)]">整改建议</h4>
            <ol v-if="item.suggestions?.length" class="mt-2 space-y-2">
              <li v-for="(s, i) in item.suggestions" :key="i" class="flex gap-2 rounded-[var(--radius-ctl)] bg-[color:var(--color-primary-soft)] px-3 py-2 text-sm leading-6 text-[color:var(--color-primary-dark)]">
                <span class="shrink-0 font-semibold">{{ i + 1 }}</span>
                <span class="min-w-0 break-words">{{ s }}</span>
              </li>
            </ol>
            <p v-else class="mt-2 text-sm text-[color:var(--color-muted)]">无整改建议。</p>
          </div>
          <div>
            <h4 class="text-xs font-semibold text-[color:var(--color-muted)]">扣分原因</h4>
            <ol v-if="item.deductions?.length" class="mt-2 space-y-2">
              <li v-for="(d, i) in item.deductions" :key="i" class="flex gap-2 rounded-[var(--radius-ctl)] bg-[color:var(--color-warn-soft)] px-3 py-2 text-sm leading-6 text-[color:var(--color-warn)]">
                <span class="shrink-0 font-semibold">{{ i + 1 }}</span>
                <span class="min-w-0 break-words">{{ d.reason || '未给出原因' }}</span>
              </li>
            </ol>
            <p v-else class="mt-2 text-sm text-[color:var(--color-muted)]">无扣分项。</p>
          </div>
        </div>
      </AppCard>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import AppCard from '../ui/AppCard.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import { dedupeTextList, ensureArray, formatScore } from '../../lib/format'

const props = defineProps({
  report: { type: Object, default: null },
})

const items = computed(() => {
  const report = props.report
  if (!report) return []
  if (Array.isArray(report.rectification_items)) return report.rectification_items
  return buildItems(report.check_results || [])
})

function buildItems(checkResults) {
  return checkResults
    .filter((item) => (item.pass ?? item.passed) !== true)
    .map((item) => {
      const missingFields = ensureArray(item.missing_fields)
      const score = toOptionalScore(item.score)
      return {
        item_name: item.item_name || '未命名检查项',
        priority: priorityOf(score, missingFields),
        score,
        missing_fields: missingFields,
        suggestions: dedupeTextList(ensureArray(item.suggestions)),
        deductions: ensureArray(item.deductions),
        reason: item.reason || '',
      }
    })
    .sort(sortItems)
}

function priorityOf(score, missingFields) {
  if (score === null || score < 60 || missingFields.length >= 3) return 'high'
  if (score < 80 || missingFields.length) return 'medium'
  return 'low'
}

function sortItems(a, b) {
  const order = { high: 0, medium: 1, low: 2 }
  const diff = (order[a.priority] ?? 3) - (order[b.priority] ?? 3)
  if (diff !== 0) return diff
  const aScore = a.score ?? -1
  const bScore = b.score ?? -1
  if (aScore !== bScore) return aScore - bScore
  return String(a.item_name).localeCompare(String(b.item_name), 'zh-CN')
}

function toOptionalScore(value) {
  if (value === undefined || value === null || Number.isNaN(Number(value))) return null
  return Number(value)
}
</script>