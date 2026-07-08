<template>
  <article
    ref="cardRef"
    class="check-card relative border border-slate-200 bg-white p-4 shadow-sm"
    @mouseenter="handleCardEnter"
    @mouseleave="handleCardLeave"
  >
    <div
      v-if="showFieldPopover"
      class="fixed z-50 max-h-[420px] w-[420px] max-w-[calc(100vw-2rem)] overflow-auto border border-slate-200 bg-white p-4 text-left shadow-xl"
      :style="popoverStyle"
      @mouseenter="handlePopoverEnter"
      @mouseleave="handlePopoverLeave"
    >
      <div class="flex items-center justify-between border-b border-slate-200 pb-3">
        <p class="text-sm font-semibold text-slate-950">提取信息</p>
        <span class="text-xs text-slate-500">{{ fieldEntries.length }} 个字段</span>
      </div>

      <div v-if="fieldEntries.length" class="mt-3 flex flex-col gap-3">
        <div
          v-for="field in fieldEntries"
          :key="field.name"
          class="min-w-0 border border-slate-200 bg-slate-50 px-3 py-2"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <p class="min-w-0 break-words text-sm font-semibold text-slate-950">{{ field.name }}</p>
            <span :class="['status-pill', field.found ? 'bg-emerald-50 text-emerald-700' : 'bg-red-50 text-red-700']">
              {{ field.found ? '已发现' : '未发现' }}
            </span>
          </div>
          <div v-if="field.found" class="mt-2 space-y-1 text-xs leading-5 text-slate-600">
            <p class="min-w-0 break-words">
              <span class="font-semibold text-slate-700">值：</span>{{ field.value }}
            </p>
            <p class="min-w-0 break-words text-slate-500">
              <span class="font-semibold text-slate-600">来源：</span>{{ field.source }}
            </p>
            <p class="min-w-0 break-words">
              <span class="font-semibold text-slate-700">置信度：</span>{{ field.confidence }}
            </p>
            <p class="min-w-0 break-words text-slate-500">
              <span class="font-semibold text-slate-600">证据：</span>{{ field.evidence }}
            </p>
          </div>
          <p v-else class="mt-2 text-xs leading-5 text-slate-500">
            未发现
          </p>
          <div v-if="field.found && (field.matchedBy !== '-' || field.originalField !== '-')" class="mt-2 flex flex-wrap gap-2 text-xs text-slate-400">
            <span v-if="field.matchedBy !== '-'" class="min-w-0 break-words">匹配：{{ field.matchedBy }}</span>
            <span v-if="field.originalField !== '-'" class="min-w-0 break-words">原字段：{{ field.originalField }}</span>
          </div>
        </div>
      </div>

      <div v-else class="mt-3 border border-slate-200 bg-slate-50 px-3 py-6 text-center text-sm text-slate-500">
        暂无提取字段信息
      </div>
    </div>

    <div class="flex flex-col gap-4 xl:flex-row xl:items-start xl:justify-between">
      <div class="min-w-0">
        <div class="flex flex-wrap items-center gap-2">
          <span class="text-xs font-semibold text-slate-400">#{{ String(index + 1).padStart(2, '0') }}</span>
          <h4 class="text-base font-semibold text-slate-950">{{ item.item_name || '未命名检查项' }}</h4>
          <span :class="['status-pill', levelClass]">{{ levelText }}</span>
          <span :class="['status-pill', passStatus.className]">
            {{ passStatus.text }}
          </span>
        </div>
        <p class="mt-3 text-sm leading-6 text-slate-600">{{ item.reason || '暂无审核说明。' }}</p>
      </div>

      <div class="flex shrink-0 items-center gap-3">
        <div class="relative flex h-20 w-20 items-center justify-center rounded-full" :style="scoreRingStyle">
          <div class="flex h-16 w-16 flex-col items-center justify-center rounded-full bg-white">
            <span class="text-xl font-semibold text-slate-950">{{ score }}</span>
            <span class="text-[11px] text-slate-500">score</span>
          </div>
        </div>
      </div>
    </div>

    <div class="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <div v-for="detail in scoreDetails" :key="detail.key" class="border border-slate-200 bg-slate-50 px-3 py-2">
        <div class="flex items-center justify-between text-xs">
          <span class="font-medium text-slate-600">{{ detail.label }}</span>
          <span class="font-semibold text-slate-900">{{ detail.value }}/{{ detail.max }}</span>
        </div>
        <div class="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-200">
          <div class="h-full rounded-full bg-teal-500" :style="{ width: `${detail.percent}%` }"></div>
        </div>
      </div>
    </div>

    <div class="mt-4 flex flex-col gap-4">
      <div>
        <p class="text-xs font-semibold uppercase tracking-[0.14em] text-slate-400">扣分原因</p>
        <ol v-if="deductions.length" class="mt-2 space-y-2">
          <li
            v-for="(deduction, idx) in deductions"
            :key="idx"
            class="flex gap-2 border border-amber-200 bg-amber-50 px-3 py-2 text-sm leading-6 text-amber-950"
          >
            <span class="shrink-0 font-semibold">{{ idx + 1 }}.</span>
            <span class="min-w-0">
              <strong class="font-semibold">{{ formatDimension(deduction.dimension) }} -{{ deduction.points ?? 0 }}：</strong>
              {{ deduction.reason || '未给出原因' }}
            </span>
          </li>
        </ol>
        <p v-else class="mt-2 text-sm text-slate-500">暂无扣分项。</p>
      </div>

      <div>
        <p class="text-xs font-semibold uppercase tracking-[0.14em] text-slate-400">整改建议</p>
        <ol v-if="suggestions.length" class="mt-2 space-y-2">
          <li
            v-for="(suggestion, idx) in suggestions"
            :key="idx"
            class="flex gap-2 border border-sky-200 bg-sky-50 px-3 py-2 text-sm leading-6 text-sky-950"
          >
            <span class="shrink-0 font-semibold">{{ idx + 1 }}.</span>
            <span class="min-w-0 break-words">{{ suggestion }}</span>
          </li>
        </ol>
        <p v-else class="mt-2 text-sm text-slate-500">暂无整改建议。</p>
      </div>

      <div>
        <p class="text-xs font-semibold uppercase tracking-[0.14em] text-slate-400">缺失字段</p>
        <div v-if="missingFields.length" class="mt-2 flex flex-wrap gap-2">
          <span
            v-for="field in missingFields"
            :key="field"
            class="inline-flex min-h-8 max-w-full items-center border border-red-200 bg-red-50 px-2.5 py-1 text-xs font-medium leading-5 text-red-700"
          >
            {{ field }}
          </span>
        </div>
        <p v-else class="mt-2 text-sm text-slate-500">关键字段已满足或通过语义补全。</p>
      </div>
    </div>
  </article>
</template>

<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'

const props = defineProps({
  item: {
    type: Object,
    required: true,
  },
  index: {
    type: Number,
    default: 0,
  },
})

const score = computed(() => Number(props.item.score ?? 0))
const deductions = computed(() => props.item.deductions || [])
const suggestions = computed(() => props.item.suggestions || [])
const missingFields = computed(() => props.item.missing_fields || [])
const showFieldPopover = ref(false)
const hoverTimer = ref(null)
const hideTimer = ref(null)
const cardRef = ref(null)
const popoverPosition = ref({ left: 0, top: 0 })
const fieldEntries = computed(() => {
  const fields = props.item.fields || {}
  if (!fields || typeof fields !== 'object' || Array.isArray(fields)) return []

  return Object.entries(fields).map(([name, rawEntry]) => {
    const entry = rawEntry && typeof rawEntry === 'object' && !Array.isArray(rawEntry)
      ? rawEntry
      : { found: Boolean(rawEntry), value: rawEntry }

    return {
      name: fallbackText(name),
      found: entry.found === true,
      value: truncateText(fallbackText(entry.value), 160),
      source: fallbackText(entry.source),
      evidence: truncateText(fallbackText(entry.evidence), 240),
      confidence: fallbackText(entry.confidence),
      matchedBy: fallbackText(entry.matched_by),
      originalField: fallbackText(entry.original_field),
    }
  })
})

const levelMap = {
  excellent: { text: '优秀', className: 'bg-emerald-50 text-emerald-700' },
  pass: { text: '通过', className: 'bg-sky-50 text-sky-700' },
  warning: { text: '预警', className: 'bg-amber-50 text-amber-700' },
  fail: { text: '失败', className: 'bg-red-50 text-red-700' },
}

const levelText = computed(() => levelMap[props.item.score_level]?.text || props.item.score_level || '未评级')
const levelClass = computed(() => levelMap[props.item.score_level]?.className || 'bg-slate-100 text-slate-600')
const isPassed = computed(() => props.item.pass ?? props.item.passed)
const passStatus = computed(() => {
  if (isPassed.value === true) {
    return { text: '通过', className: 'bg-emerald-50 text-emerald-700' }
  }
  if (props.item.score_level === 'warning') {
    return { text: '待整改', className: 'bg-amber-50 text-amber-700' }
  }
  return { text: '不通过', className: 'bg-red-50 text-red-700' }
})
const scoreRingStyle = computed(() => ({
  background: `conic-gradient(#14b8a6 ${Math.min(score.value, 100)}%, #e2e8f0 0)`,
}))
const popoverStyle = computed(() => ({
  left: `${popoverPosition.value.left}px`,
  top: `${popoverPosition.value.top}px`,
}))

const dimensionMap = {
  completeness: '完整性',
  compliance: '合规性',
  evidence_quality: '证据可信度',
  defect_risk: '历史缺陷风险',
}

function formatDimension(dimension) {
  return dimensionMap[dimension] || dimension || '评分维度'
}

function fallbackText(value) {
  if (value === undefined || value === null) return '-'
  const text = String(value).trim()
  return text || '-'
}

function truncateText(value, maxLength) {
  const text = fallbackText(value)
  if (text === '-' || text.length <= maxLength) return text
  return `${text.slice(0, maxLength)}...`
}

function clearHoverTimer() {
  if (!hoverTimer.value) return
  window.clearTimeout(hoverTimer.value)
  hoverTimer.value = null
}

function clearHideTimer() {
  if (!hideTimer.value) return
  window.clearTimeout(hideTimer.value)
  hideTimer.value = null
}

function handleCardEnter() {
  clearHoverTimer()
  clearHideTimer()
  hoverTimer.value = window.setTimeout(() => {
    updatePopoverPosition()
    showFieldPopover.value = true
    hoverTimer.value = null
  }, 600)
}

function handleCardLeave() {
  clearHoverTimer()
  schedulePopoverHide()
}

function handlePopoverEnter() {
  clearHideTimer()
}

function handlePopoverLeave() {
  schedulePopoverHide()
}

function schedulePopoverHide() {
  clearHideTimer()
  hideTimer.value = window.setTimeout(() => {
    showFieldPopover.value = false
    hideTimer.value = null
  }, 250)
}

function updatePopoverPosition() {
  const rect = cardRef.value?.getBoundingClientRect()
  if (!rect) return

  const gap = 12
  const margin = 16
  const popoverWidth = Math.min(420, window.innerWidth - margin * 2)
  const popoverHeight = 420
  const rightSideLeft = rect.right + gap
  const left = rightSideLeft + popoverWidth <= window.innerWidth - margin
    ? rightSideLeft
    : Math.max(margin, window.innerWidth - margin - popoverWidth)
  const top = Math.min(
    Math.max(margin, rect.top),
    Math.max(margin, window.innerHeight - margin - popoverHeight),
  )

  popoverPosition.value = { left, top }
}

onBeforeUnmount(() => {
  clearHoverTimer()
  clearHideTimer()
})

const scoreDetails = computed(() => {
  const detail = props.item.score_detail || {}
  return [
    { key: 'completeness', label: '完整性', value: detail.completeness ?? 0, max: 40 },
    { key: 'compliance', label: '合规性', value: detail.compliance ?? 0, max: 30 },
    { key: 'evidence_quality', label: '证据可信度', value: detail.evidence_quality ?? 0, max: 15 },
    { key: 'defect_risk', label: '缺陷风险', value: detail.defect_risk ?? 0, max: 15 },
  ].map((entry) => ({
    ...entry,
    percent: Math.max(0, Math.min(100, (Number(entry.value) / entry.max) * 100)),
  }))
})
</script>
