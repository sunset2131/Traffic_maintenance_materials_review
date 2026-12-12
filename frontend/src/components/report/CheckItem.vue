<template>
  <div
    :data-check-item-name="item.item_name || ''"
    class="transition-colors duration-300"
    :class="highlighted ? 'bg-blue-50/75 ring-2 ring-inset ring-blue-400/70' : ''"
  >
    <div :class="item.review_item_id && 'cursor-pointer row-hover'" @click="openFromBody">
      <slot name="round" />
      <div class="row flex-wrap items-start px-3.5 py-3 sm:flex-nowrap sm:px-5">
        <div class="flex min-w-0 flex-1 items-start gap-2.5 sm:gap-3.5">
          <span class="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] text-sm font-bold" :class="scorePill">
            {{ scoreText }}
          </span>

          <div class="min-w-0 flex-1">
            <div class="flex min-w-0 flex-wrap items-center gap-2">
              <span class="min-w-0 break-words text-sm font-semibold text-[color:var(--color-ink)]">{{ item.item_name || '未命名检查项' }}</span>
              <StatusBadge v-if="item.score_level" kind="level" :value="item.score_level" />
              <StatusBadge :value="conclusionStatus" />
              <span v-if="item.inherited_from_run_no" class="break-words text-xs text-[color:var(--color-muted)]">沿用第 {{ item.inherited_from_run_no }} 轮，未重新审核</span>
              <span
                v-if="reviewStatus === 'warning'"
                class="rounded-full bg-amber-50 px-2 py-0.5 text-[0.68rem] font-medium text-amber-700 border border-amber-200/60"
              >
                检查通过但存在预警提醒
              </span>
            </div>
            <p
              v-if="item.reason"
              ref="reasonEl"
              :class="{ 'cursor-help': !item.review_item_id }"
              class="mt-1 line-clamp-2 break-words text-sm leading-6 text-[color:var(--color-muted)]"
              @mouseenter="showReason"
              @mouseleave="hideReason"
            >{{ item.reason }}</p>
            <p v-else class="mt-1 break-words text-sm leading-6 text-[color:var(--color-muted)]">暂无审核说明。</p>
          </div>
        </div>

        <div class="flex w-full shrink-0 cursor-default items-center justify-end gap-1.5 sm:w-auto sm:gap-2" @click.stop>
          <button
            v-if="fieldEntries.length"
            type="button"
            class="btn btn-soft h-8 px-2.5 text-xs"
            @click="$emit('open-fields', item)"
          >
            <ListTree :size="14" /> 证据
          </button>
          <button
            v-if="item.review_item_id"
            ref="sourceButton"
            type="button"
            class="btn btn-soft h-8 px-2.5 text-xs"
            @click="$emit('open', item)"
          >
            <FileSearch :size="14" /> 源文件
          </button>
          <button
            type="button"
            class="btn btn-soft h-8 w-8 p-0"
            :aria-expanded="expanded"
            :aria-label="expanded ? '收起详情' : '展开详情'"
            @click="expanded = !expanded"
          >
            <ChevronDown :size="16" class="transition-transform" :class="expanded && 'rotate-180'" />
          </button>
        </div>
      </div>
    </div>

    <div v-if="expanded" class="grid grid-cols-1 gap-5 border-t border-[color:var(--color-hair)] bg-[#fafbfc] px-3.5 py-4 sm:px-5 lg:grid-cols-2">
      <div class="space-y-4">
        <div>
          <h4 class="text-xs font-semibold text-[color:var(--color-muted)]">扣分原因</h4>
          <ol v-if="deductions.length" class="mt-2 space-y-2">
            <li v-for="(d, i) in deductions" :key="i" class="flex gap-2 rounded-[var(--radius-ctl)] border border-amber-200/60 bg-amber-50/80 px-3 py-2 text-sm leading-6 text-amber-900">
              <span class="min-w-0"><strong class="font-semibold text-amber-950">{{ dimensionText(d.dimension) }}：</strong>{{ d.reason || '未给出原因' }}</span>
            </li>
          </ol>
          <p v-else class="mt-2 text-sm text-[color:var(--color-muted)]">无扣分项。</p>
        </div>
        <div>
          <h4 class="text-xs font-semibold text-[color:var(--color-muted)]">整改建议</h4>
          <ol v-if="suggestions.length" class="mt-2 space-y-2">
            <li v-for="(s, i) in suggestions" :key="i" class="flex gap-2 rounded-[var(--radius-ctl)] bg-[color:var(--color-primary-soft)] px-3 py-2 text-sm leading-6 text-[color:var(--color-primary-dark)]">
              <span class="shrink-0 font-semibold">{{ i + 1 }}</span>
              <span class="min-w-0 break-words">{{ s }}</span>
            </li>
          </ol>
          <p v-else class="mt-2 text-sm text-[color:var(--color-muted)]">无整改建议。</p>
        </div>
      </div>

      <div class="space-y-4">
        <!-- 缺失字段分类 -->
        <div>
          <h4 class="text-xs font-semibold text-[color:var(--color-muted)]">缺失字段</h4>
          <div v-if="criticalMissingFields.length || optionalMissingFields.length || missingFields.length" class="mt-2 space-y-2">
            <div v-if="criticalMissingFields.length" class="flex flex-wrap items-center gap-1.5">
              <span class="rounded bg-rose-100 px-1.5 py-0.5 text-[0.68rem] font-semibold text-rose-700">关键缺失</span>
              <span v-for="field in criticalMissingFields" :key="'crit-'+field" class="rounded-full bg-[color:var(--color-bad-soft)] px-2.5 py-0.5 text-xs font-medium text-[color:var(--color-bad)]">{{ field }}</span>
            </div>
            <div v-if="optionalMissingFields.length" class="flex flex-wrap items-center gap-1.5">
              <span class="rounded bg-amber-100 px-1.5 py-0.5 text-[0.68rem] font-semibold text-amber-700">普通缺失</span>
              <span v-for="field in optionalMissingFields" :key="'opt-'+field" class="rounded-full bg-amber-50 border border-amber-200/60 px-2.5 py-0.5 text-xs font-medium text-amber-700">{{ field }}</span>
            </div>
            <div v-if="!criticalMissingFields.length && !optionalMissingFields.length && missingFields.length" class="flex flex-wrap gap-2">
              <span v-for="field in missingFields" :key="field" class="rounded-full bg-[color:var(--color-bad-soft)] px-2.5 py-1 text-xs font-medium text-[color:var(--color-bad)]">{{ field }}</span>
            </div>
          </div>
          <p v-else class="mt-2 text-sm text-[color:var(--color-muted)]">无缺失字段。</p>
        </div>

        <!-- 语义审查不足发现 -->
        <div v-if="semanticFindings.length || criticalSemanticFindings.length">
          <h4 class="text-xs font-semibold text-[color:var(--color-muted)]">语义审查发现</h4>
          <ul class="mt-2 space-y-2">
            <li
              v-for="(finding, i) in displaySemanticFindings"
              :key="i"
              class="rounded-lg p-2.5 text-xs leading-5 border"
              :class="finding.is_critical ? 'bg-rose-50/60 border-rose-200/70 text-rose-800' : 'bg-slate-50 border-slate-200/70 text-slate-700'"
            >
              <div class="flex items-center gap-1.5 font-semibold">
                <span v-if="finding.is_critical" class="rounded bg-rose-200 px-1 text-[0.65rem] text-rose-800">阻断项</span>
                <span>{{ finding.field || '相关字段' }}</span>
              </div>
              <p class="mt-0.5 text-slate-600">{{ finding.issue }}</p>
              <blockquote v-if="finding.evidence" class="mt-1 border-l-2 border-slate-300 pl-2 text-[0.7rem] text-slate-500 italic">
                {{ finding.evidence }}
              </blockquote>
            </li>
          </ul>
        </div>
      </div>
    </div>

    <!-- 完整解释：悬停时以浮层展示，避免被卡片裁切 -->
    <Teleport to="body">
      <div
        v-if="reasonVisible"
        class="pointer-events-none fixed z-[90] max-w-[520px] rounded-xl border border-slate-200/90 bg-white/95 backdrop-blur-md px-4 py-3 text-sm leading-relaxed text-slate-700 shadow-[var(--shadow-pop)]"
        :style="reasonStyle"
      >
        {{ item.reason }}
      </div>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ChevronDown, FileSearch, ListTree } from 'lucide-vue-next'
import StatusBadge from '../ui/StatusBadge.vue'
import { dimensionText } from '../../lib/format'

const props = defineProps({
  item: { type: Object, required: true },
  index: { type: Number, default: 0 },
  expandCommand: { type: Object, default: null },
  highlighted: { type: Boolean, default: false },
})

const emit = defineEmits(['open', 'open-fields'])

const sourceButton = ref(null)

function openFromBody(event) {
  if (!sourceButton.value) return
  // 拖选审核说明时保留选区，不触发抽屉。
  const selection = window.getSelection()
  if (selection && !selection.isCollapsed && selection.containsNode(event.currentTarget, true)) return
  hideReason()
  sourceButton.value.focus({ preventScroll: true })
  emit('open', props.item)
}

const expanded = ref(false)
watch(
  () => props.expandCommand?.token,
  (token) => {
    if (!token) return
    expanded.value = Boolean(props.expandCommand?.state)
  },
)
const reasonEl = ref(null)
const reasonVisible = ref(false)
const reasonStyle = ref({})

function showReason() {
  const el = reasonEl.value
  if (!el) return
  const rect = el.getBoundingClientRect()
  const width = Math.min(520, window.innerWidth - 24)
  const left = Math.min(Math.max(12, rect.left), window.innerWidth - width - 12)
  const openUp = rect.bottom + 160 > window.innerHeight
  reasonStyle.value = openUp
    ? { left: `${left}px`, width: `${width}px`, bottom: `${window.innerHeight - rect.top + 8}px` }
    : { left: `${left}px`, width: `${width}px`, top: `${rect.bottom + 8}px` }
  reasonVisible.value = true
}

function hideReason() {
  reasonVisible.value = false
}

const reviewStatus = computed(() => {
  if (props.item.review_status) return props.item.review_status
  return (props.item.pass ?? props.item.passed) === true ? 'passed' : 'failed'
})

// 结论主状态只保留通过/未通过；预警项本质仍是通过，预警信息由评级胶囊与提示条承载。
const conclusionStatus = computed(() => {
  if (props.item.review_status === 'failed') return 'failed'
  if (['passed', 'warning'].includes(props.item.review_status)) return 'passed'
  return (props.item.pass ?? props.item.passed) === true ? 'passed' : 'failed'
})

const criticalMissingFields = computed(() => props.item.critical_missing_fields || [])
const optionalMissingFields = computed(() => props.item.optional_missing_fields || [])
const semanticFindings = computed(() => props.item.semantic_findings || [])
const criticalSemanticFindings = computed(() => props.item.critical_semantic_findings || [])

const displaySemanticFindings = computed(() => {
  const criticalList = criticalSemanticFindings.value.map((f) => ({ ...f, is_critical: true }))
  const normalList = semanticFindings.value
    .filter((f) => !criticalSemanticFindings.value.some((c) => c.field === f.field && c.issue === f.issue))
    .map((f) => ({ ...f, is_critical: false }))
  return [...criticalList, ...normalList]
})
const score = computed(() => Number(props.item.score ?? 0))
const scoreText = computed(() => (props.item.score === undefined || props.item.score === null ? '—' : String(props.item.score)))
const scorePill = computed(() => {
  if (reviewStatus.value === 'passed') return 'bg-[color:var(--color-ok-soft)] text-[color:var(--color-ok)]'
  if (reviewStatus.value === 'warning') return 'bg-amber-50 text-amber-600 border border-amber-200/60'
  return 'bg-[color:var(--color-bad-soft)] text-[color:var(--color-bad)]'
})

const deductions = computed(() => props.item.deductions || [])
const suggestions = computed(() => props.item.suggestions || [])
const missingFields = computed(() => props.item.missing_fields || [])
const fieldEntries = computed(() => {
  const fields = props.item.fields || {}
  if (!fields || typeof fields !== 'object' || Array.isArray(fields)) return []
  return Object.entries(fields).map(([name, raw]) => {
    const entry = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : { found: Boolean(raw), value: raw }
    const text = (value) => (value === undefined || value === null ? '—' : String(value).trim() || '—')
    return { name: text(name), found: entry.found === true, value: text(entry.value) }
  })
})
</script>
