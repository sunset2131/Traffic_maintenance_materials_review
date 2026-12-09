<template>
  <div class="flex flex-col gap-4">
    <div class="card flex flex-wrap items-center justify-between gap-3 p-4">
      <div class="flex items-center gap-3">
        <div>
          <h2 class="label text-slate-800">整改清单</h2>
          <p class="mt-0.5 text-xs text-slate-500">按优先级汇总本轮未通过的检查项及整改建议</p>
        </div>
        <span class="badge border border-slate-200/60 bg-slate-100/90 text-slate-600">
          {{ filteredItems.length }} / {{ items.length }} 项
        </span>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <!-- 优先级筛选 -->
        <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs">
          <button
            v-for="opt in priorityOptions"
            :key="opt.value"
            type="button"
            class="h-7.5 rounded-[8px] px-3 text-xs font-medium transition-colors"
            :class="priorityFilter === opt.value ? 'bg-blue-600 font-semibold text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100/80'"
            @click="priorityFilter = opt.value"
          >
            {{ opt.label }}
          </button>
        </div>

        <!-- 复制整改清单按钮 -->
        <button
          v-if="items.length"
          type="button"
          class="btn h-9 px-3 text-xs text-slate-700"
          :disabled="copied"
          @click="copyRectificationList"
        >
          <component :is="copied ? Check : Copy" :size="13" :class="copied ? 'text-emerald-600' : 'text-slate-500'" />
          <span>{{ copied ? '已复制清单' : '一键复制整改意见' }}</span>
        </button>

        <!-- 发起本轮复审 -->
        <button
          v-if="canRecheck && items.length"
          type="button"
          class="btn btn-primary h-9 px-3 text-xs"
          @click="$emit('recheck')"
        >
          <RefreshCw :size="13" />
          <span>发起本轮复审</span>
        </button>
      </div>
    </div>

    <p v-if="!report" class="rounded-[var(--radius-card)] border border-dashed border-slate-200/90 bg-white/50 p-10 text-center text-sm text-slate-400">选择审核历史后查看整改项。</p>
    <div v-else-if="!items.length" class="rounded-[var(--radius-card)] border border-dashed border-slate-200/90 bg-white/50 p-12 text-center">
      <div class="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-600">
        <Check :size="24" stroke-width="2.5" />
      </div>
      <p class="mt-3 text-sm font-semibold text-slate-800">本轮报告全部检查项通过！</p>
      <p class="mt-1 text-xs text-slate-400">无可整改项，系统质量状态优良。</p>
    </div>

    <div v-else-if="!filteredItems.length" class="rounded-[var(--radius-card)] border border-dashed border-slate-200/90 bg-white/50 p-10 text-center text-sm text-slate-400">
      当前优先级筛选下没有整改项。
    </div>

    <div v-else class="flex flex-col gap-4">
      <AppCard v-for="item in filteredItems" :key="item.item_name" body-class="p-5">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div class="min-w-0 flex-1">
            <div class="flex flex-wrap items-center gap-2">
              <h3 class="text-base font-semibold text-slate-900">{{ item.item_name || '未命名检查项' }}</h3>
              <StatusBadge kind="priority" :value="item.priority" />
            </div>
            <p class="mt-2 text-sm leading-6 text-slate-600">{{ item.reason || '暂无审核说明。' }}</p>
          </div>

          <div class="flex shrink-0 items-center gap-2.5">
            <div class="flex items-center gap-1.5">
              <button
                v-if="hasMatchedFields(item.item_name)"
                type="button"
                class="btn btn-soft h-8 px-2.5 text-xs"
                @click="$emit('open-fields', matchedCheck(item.item_name))"
              >
                <ListTree :size="14" />
                <span>证据</span>
              </button>
              <button
                v-if="matchedCheck(item.item_name)?.review_item_id"
                type="button"
                class="btn btn-soft h-8 px-2.5 text-xs"
                @click="$emit('open-item', matchedCheck(item.item_name))"
              >
                <FileSearch :size="14" />
                <span>源文件</span>
              </button>
            </div>

            <div class="rounded-[var(--radius-ctl)] border border-slate-200/60 bg-slate-50/70 px-4 py-2 text-center">
              <p class="text-[0.62rem] text-slate-400">评分</p>
              <p class="num text-xl font-bold text-slate-900">{{ formatScore(item.score) }}</p>
            </div>
          </div>
        </div>

        <div class="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
          <!-- 缺失字段与语义审查 -->
          <div class="space-y-3 rounded-xl border border-slate-100 bg-slate-50/50 p-3.5">
            <div>
              <h4 class="text-xs font-semibold text-slate-500">缺失字段</h4>
              <div v-if="item.critical_missing_fields?.length || item.optional_missing_fields?.length || item.missing_fields?.length" class="mt-2 space-y-1.5">
                <div v-if="item.critical_missing_fields?.length" class="flex flex-wrap items-center gap-1">
                  <span class="rounded bg-rose-100 px-1.5 py-0.2 text-[0.65rem] font-semibold text-rose-700">关键缺失</span>
                  <span v-for="field in item.critical_missing_fields" :key="'crit-'+field" class="rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-xs font-medium text-rose-700">{{ field }}</span>
                </div>
                <div v-if="item.optional_missing_fields?.length" class="flex flex-wrap items-center gap-1">
                  <span class="rounded bg-amber-100 px-1.5 py-0.2 text-[0.65rem] font-semibold text-amber-700">普通缺失</span>
                  <span v-for="field in item.optional_missing_fields" :key="'opt-'+field" class="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-700">{{ field }}</span>
                </div>
                <div v-if="!item.critical_missing_fields?.length && !item.optional_missing_fields?.length && item.missing_fields?.length" class="flex flex-wrap gap-1.5">
                  <span v-for="field in item.missing_fields" :key="field" class="rounded-full border border-rose-200 bg-rose-50/80 px-2.5 py-0.5 text-xs font-medium text-rose-700">{{ field }}</span>
                </div>
              </div>
              <p v-else class="mt-2 text-xs text-slate-400">无缺失字段。</p>
            </div>

            <!-- 语义审查问题 -->
            <div v-if="item.semantic_findings?.length || item.critical_semantic_findings?.length" class="border-t border-slate-200/60 pt-2.5">
              <h4 class="text-xs font-semibold text-slate-500">语义问题</h4>
              <ul class="mt-1.5 space-y-1.5">
                <li
                  v-for="(f, fi) in getSemanticFindings(item)"
                  :key="fi"
                  class="rounded border bg-white p-2 text-[0.72rem] leading-normal"
                  :class="f.is_critical ? 'border-rose-200 text-rose-800' : 'border-slate-200 text-slate-700'"
                >
                  <div class="flex items-center gap-1 font-semibold">
                    <span v-if="f.is_critical" class="rounded bg-rose-100 px-1 text-[0.62rem] text-rose-700">阻断</span>
                    <span>{{ f.field }}</span>
                  </div>
                  <p class="mt-0.5 text-slate-600">{{ f.issue }}</p>
                </li>
              </ul>
            </div>
          </div>

          <!-- 整改建议 -->
          <div class="rounded-xl border border-blue-100/60 bg-blue-50/30 p-3.5">
            <h4 class="text-xs font-semibold text-blue-900">整改建议</h4>
            <ol v-if="item.suggestions?.length" class="mt-2 space-y-1.5">
              <li v-for="(s, i) in item.suggestions" :key="i" class="flex gap-2 rounded-lg bg-blue-50/80 px-2.5 py-1.5 text-xs leading-5 text-blue-900">
                <span class="shrink-0 font-semibold">{{ i + 1 }}.</span>
                <span class="min-w-0 break-words">{{ s }}</span>
              </li>
            </ol>
            <p v-else class="mt-2 text-xs text-slate-400">无整改建议。</p>
          </div>

          <!-- 扣分原因 -->
          <div class="rounded-xl border border-amber-100/60 bg-amber-50/30 p-3.5">
            <h4 class="text-xs font-semibold text-amber-900">扣分原因</h4>
            <ol v-if="item.deductions?.length" class="mt-2 space-y-1.5">
              <li v-for="(d, i) in item.deductions" :key="i" class="flex gap-2 rounded-lg bg-amber-50/80 px-2.5 py-1.5 text-xs leading-5 text-amber-900">
                <span class="shrink-0 font-semibold">•</span>
                <span class="min-w-0 break-words">{{ d.reason || '未给出原因' }}</span>
              </li>
            </ol>
            <p v-else class="mt-2 text-xs text-slate-400">无扣分项。</p>
          </div>
        </div>
      </AppCard>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { Check, Copy, FileSearch, ListTree, RefreshCw } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import { dedupeTextList, ensureArray, formatScore } from '../../lib/format'

const props = defineProps({
  report: { type: Object, default: null },
  runId: { type: [Number, String], default: null },
  canRecheck: { type: Boolean, default: false },
})

defineEmits(['open-item', 'open-fields', 'recheck'])

const priorityFilter = ref('all')
const copied = ref(false)

const priorityOptions = [
  { label: '全部', value: 'all' },
  { label: '高优先级', value: 'high' },
  { label: '中优先级', value: 'medium' },
  { label: '低优先级', value: 'low' },
]

const items = computed(() => {
  const report = props.report
  if (!report) return []
  if (Array.isArray(report.rectification_items)) return report.rectification_items
  return buildItems(report.check_results || [])
})

const checkByName = computed(() => {
  const map = new Map()
  for (const check of props.report?.check_results || []) {
    if (check?.item_name) map.set(check.item_name, check)
  }
  return map
})

function matchedCheck(name) {
  return checkByName.value.get(name) || null
}

function hasMatchedFields(name) {
  const check = matchedCheck(name)
  const fields = check?.fields
  return Boolean(fields && typeof fields === 'object' && !Array.isArray(fields) && Object.keys(fields).length)
}

const filteredItems = computed(() => {
  if (priorityFilter.value === 'all') return items.value
  return items.value.filter((item) => item.priority === priorityFilter.value)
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
        critical_missing_fields: ensureArray(item.critical_missing_fields),
        optional_missing_fields: ensureArray(item.optional_missing_fields),
        semantic_findings: ensureArray(item.semantic_findings),
        critical_semantic_findings: ensureArray(item.critical_semantic_findings),
        suggestions: dedupeTextList(ensureArray(item.suggestions)),
        deductions: ensureArray(item.deductions),
        reason: item.reason || '',
      }
    })
    .sort(sortItems)
}

function getSemanticFindings(item) {
  const critical = (item.critical_semantic_findings || []).map((f) => ({ ...f, is_critical: true }))
  const normal = (item.semantic_findings || [])
    .filter((f) => !critical.some((c) => c.field === f.field && c.issue === f.issue))
    .map((f) => ({ ...f, is_critical: false }))
  return [...critical, ...normal]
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

async function copyRectificationList() {
  if (!items.value.length || copied.value) return
  const lines = items.value.map((item, idx) => {
    const fields = item.missing_fields?.length ? `（缺失字段: ${item.missing_fields.join(', ')}）` : ''
    const suggestions = item.suggestions?.length ? `整改建议: ${item.suggestions.join('；')}` : ''
    return `${idx + 1}. 【${item.item_name}】 当前得分 ${formatScore(item.score)} 分 ${fields}\n   ${suggestions}`
  })
  const text = `【交维审核整改清单 - 共 ${items.value.length} 项】\n\n` + lines.join('\n\n')
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
    } else {
      const textarea = document.createElement('textarea')
      textarea.value = text
      textarea.style.position = 'fixed'
      textarea.style.opacity = '0'
      document.body.appendChild(textarea)
      textarea.select()
      document.execCommand('copy')
      textarea.remove()
    }
    copied.value = true
    setTimeout(() => { copied.value = false }, 2500)
  } catch (err) {
    console.warn('Clipboard write failed', err)
  }
}
</script>
