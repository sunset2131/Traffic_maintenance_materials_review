<template>
  <div>
    <div class="row items-start">
      <span class="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] text-sm font-bold" :class="scorePill">
        {{ scoreText }}
      </span>

      <div class="min-w-0 flex-1">
        <div class="flex flex-wrap items-center gap-2">
          <span class="text-sm font-semibold text-[color:var(--color-ink)]">{{ item.item_name || '未命名检查项' }}</span>
          <StatusBadge v-if="item.score_level" kind="level" :value="item.score_level" />
          <StatusBadge :value="passed ? 'passed' : 'failed'" />
        </div>
        <p
          v-if="item.reason"
          ref="reasonEl"
          class="mt-1 line-clamp-2 cursor-help text-sm leading-6 text-[color:var(--color-muted)]"
          @mouseenter="showReason"
          @mouseleave="hideReason"
        >{{ item.reason }}</p>
        <p v-else class="mt-1 text-sm leading-6 text-[color:var(--color-muted)]">暂无审核说明。</p>
      </div>

      <div class="flex shrink-0 items-center gap-2">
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

    <div v-if="expanded" class="grid gap-5 border-t border-[color:var(--color-hair)] bg-[#fafbfc] px-5 py-4 lg:grid-cols-2">
      <div class="space-y-4">
        <div>
          <h4 class="text-xs font-semibold text-[color:var(--color-muted)]">扣分原因</h4>
          <ol v-if="deductions.length" class="mt-2 space-y-2">
            <li v-for="(d, i) in deductions" :key="i" class="flex gap-2 rounded-[var(--radius-ctl)] bg-[color:var(--color-warn-soft)] px-3 py-2 text-sm leading-6 text-[color:var(--color-warn)]">
              <span class="min-w-0"><strong class="font-semibold">{{ dimensionText(d.dimension) }}：</strong>{{ d.reason || '未给出原因' }}</span>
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
        <div>
          <h4 class="text-xs font-semibold text-[color:var(--color-muted)]">缺失字段</h4>
          <div v-if="missingFields.length" class="mt-2 flex flex-wrap gap-2">
            <span v-for="field in missingFields" :key="field" class="rounded-full bg-[color:var(--color-bad-soft)] px-2.5 py-1 text-xs font-medium text-[color:var(--color-bad)]">{{ field }}</span>
          </div>
          <p v-else class="mt-2 text-sm text-[color:var(--color-muted)]">关键字段已满足。</p>
        </div>
      </div>
    </div>

    <!-- 完整解释：悬停时以浮层展示，避免被卡片裁切 -->
    <Teleport to="body">
      <div
        v-if="reasonVisible"
        class="pointer-events-none fixed z-[90] max-w-[520px] rounded-[var(--radius-card)] border border-[color:var(--color-hair)] bg-white px-3.5 py-3 text-sm leading-6 text-[color:var(--color-ink-soft)] shadow-[var(--shadow-pop)]"
        :style="reasonStyle"
      >
        {{ item.reason }}
      </div>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { ChevronDown, FileSearch, ListTree } from 'lucide-vue-next'
import StatusBadge from '../ui/StatusBadge.vue'
import { dimensionText } from '../../lib/format'

const props = defineProps({
  item: { type: Object, required: true },
  index: { type: Number, default: 0 },
})

defineEmits(['open', 'open-fields'])

const expanded = ref(false)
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

const passed = computed(() => (props.item.pass ?? props.item.passed) === true)
const score = computed(() => Number(props.item.score ?? 0))
const scoreText = computed(() => (props.item.score === undefined || props.item.score === null ? '—' : String(props.item.score)))
const scorePill = computed(() => {
  if (passed.value) return 'bg-[color:var(--color-ok-soft)] text-[color:var(--color-ok)]'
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