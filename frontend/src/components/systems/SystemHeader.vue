<template>
  <div class="card overflow-hidden">
    <div class="flex flex-col gap-4 p-4 sm:p-5">
      <button type="button" class="btn btn-ghost h-7 -ml-2 self-start px-2 text-xs" @click="$emit('back')">
        <ArrowLeft :size="14" />
        返回系统登记簿
      </button>

      <!-- 标题、元信息与审核结论 -->
      <div class="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
        <div class="min-w-0 flex-1">
          <div class="flex flex-wrap items-center gap-x-3 gap-y-2">
            <template v-if="editing">
              <input
                ref="aliasInput"
                v-model="aliasDraft"
                type="text"
                maxlength="255"
                placeholder="输入显示名称，留空恢复原名称"
                class="h-10 min-w-0 flex-1 rounded-[var(--radius-ctl)] border border-[color:var(--color-primary)] bg-white px-3 text-xl font-semibold outline-none sm:max-w-md"
                :disabled="saving"
                @keydown.enter.prevent="commit"
                @keydown.esc.prevent="cancel"
              >
              <button type="button" class="btn btn-primary h-10 w-10 p-0" title="保存别名" @click="commit"><Check :size="16" /></button>
              <button type="button" class="btn h-10 w-10 p-0" title="取消" @click="cancel"><X :size="16" /></button>
            </template>
            <template v-else>
              <h1 class="truncate text-2xl font-bold tracking-tight text-[color:var(--color-ink)]">
                {{ system.display_name || system.system_name }}
              </h1>
              <button type="button" class="btn btn-ghost h-8 w-8 p-0" title="编辑展示别名" aria-label="编辑展示别名" @click="begin">
                <Pencil :size="15" />
              </button>
              <span class="badge bg-[#f1f3f6] text-[color:var(--color-muted)]">{{ domainLabel(system) }}</span>
            </template>
          </div>

          <p class="mt-2 text-sm text-[color:var(--color-muted)]">
            最近审核 {{ formatDate(system.latest_review_at) }} · 累计 {{ system.run_count ?? runs.length }} 轮
          </p>
          <p v-if="aliasError" class="mt-1 text-sm text-[color:var(--color-bad)]">{{ aliasError }}</p>
        </div>

        <!-- 审核结论胶囊：聚合模式看整体结论，单轮模式看该轮结论 -->
        <span
          v-if="sealStatus"
          class="badge h-7.5 px-3 text-xs font-semibold shadow-2xs"
          :class="sealStatus === 'passed'
            ? 'border border-emerald-300/80 bg-emerald-50/90 text-emerald-700'
            : 'border border-rose-300/80 bg-rose-50/90 text-rose-700'"
        >
          <component :is="sealStatus === 'passed' ? CircleCheck : TriangleAlert" :size="14" :stroke-width="2.4" />
          {{ sealStatus === 'passed' ? '审核通过' : '审核未通过' }}
        </span>
      </div>

      <!-- 指标与操作按钮同一行；没有轮次时只保留操作入口 -->
      <div class="flex flex-wrap items-center gap-x-6 gap-y-4 border-t border-slate-200/70 pt-4">
        <dl v-if="metrics" class="flex flex-wrap items-center gap-x-8 gap-y-3">
          <div>
            <dt class="text-xs text-slate-400 font-medium">{{ aggregate ? '整体均分' : '本轮均分' }}</dt>
            <dd class="num mt-1 text-2xl font-bold leading-none text-slate-900">{{ formatScore(metrics.score) }} <span class="text-xs font-normal text-slate-400">分</span></dd>
          </div>
          <div>
            <dt class="text-xs text-slate-400 font-medium">通过 / 未通过</dt>
            <dd class="num mt-1 text-xl font-bold leading-none text-slate-900 flex items-center gap-1.5">
              <span class="text-emerald-700">{{ metrics.passed }}</span>
              <span class="text-slate-300">/</span>
              <span class="text-rose-700">{{ metrics.failed }}</span>
            </dd>
          </div>
          <div>
            <dt class="text-xs text-slate-400 font-medium">材料覆盖</dt>
            <dd class="num mt-1 text-xl font-bold leading-none text-slate-900">{{ formatPercent(metrics.coverage) }}</dd>
          </div>
          <div>
            <dt class="text-xs text-slate-400 font-medium">{{ metrics.extraLabel }}</dt>
            <dd class="mt-1 text-sm font-semibold leading-none text-slate-700">{{ metrics.extraText }}</dd>
          </div>
        </dl>
        <p v-else class="text-sm text-[color:var(--color-muted)]">{{ aggregate ? '该系统还没有审核轮次。' : '该轮还没有可展示的指标。' }}</p>

        <div class="ml-auto flex flex-wrap gap-2">
          <button
            v-if="showRecheck"
            type="button"
            class="btn btn-primary"
            :disabled="busy || scopedActionDisabled"
            :title="scopedActionTitle"
            @click="$emit('recheck')"
          >
            <RotateCcw :size="15" /> 复审未通过项
          </button>
          <button type="button" class="btn" :disabled="busy || fullReviewDisabled" :title="fullReviewTitle" @click="$emit('full-review')">
            <RefreshCw :size="15" /> 重新完整审核
          </button>
          <button
            v-if="showRecheck"
            type="button"
            class="btn btn-danger"
            :disabled="busy || manualPassDisabled"
            :title="manualPassTitle"
            @click="$emit('manual-pass')"
          >
            <ShieldCheck :size="15" /> 人工确认通过
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, ref } from 'vue'
import {
  ArrowLeft, Check, CircleCheck, Pencil, RefreshCw, RotateCcw, ShieldCheck, TriangleAlert, X,
} from 'lucide-vue-next'
import {
  domainLabel, formatDate, formatPercent, formatScore, overallCoverage, overallScore, reviewDomainLabel, reviewTypeText,
} from '../../lib/format'

const props = defineProps({
  system: { type: Object, required: true },
  run: { type: Object, default: null },
  runs: { type: Array, default: () => [] },
  // 聚合模式：指标来自各域最新轮次的汇总，操作针对所选材料域而不是某一轮。
  aggregate: { type: Boolean, default: false },
  scope: { type: String, default: 'all' },
  summary: { type: Object, default: null },
  busy: { type: Boolean, default: false },
  saveAlias: { type: Function, required: true },
})

defineEmits(['back', 'manual-pass', 'full-review', 'recheck'])

const editing = ref(false)
const aliasDraft = ref('')
const aliasInput = ref(null)
const aliasError = ref('')
const saving = ref(false)

const sealStatus = computed(() => (props.aggregate
  ? props.summary?.status || props.system.overall_status
  : props.run?.status || props.system.latest_status))
// 只有当前查看的轮次是最新轮次时，复审/人工确认等操作才可用。
const isLatest = computed(() => {
  if (!props.run) return false
  const domain = props.run.review_domain || props.run.domain
  const latest = props.system.latest_runs_by_domain?.[domain]
    || props.runs.filter((run) => (run.review_domain || run.domain) === domain)
      .reduce((best, run) => ((run.run_no || 0) > (best?.run_no || 0) ? run : best), null)?.id
    || props.system.latest_run_id
  return props.run.id === latest
})
// 人工确认通过只针对一个具体材料域（后端不接受 all），聚合模式下必须先选单域。
const scopedDomain = computed(() => props.aggregate
  ? (props.scope && props.scope !== 'all' ? props.scope : '')
  : props.run?.review_domain || props.run?.domain || '')

const metrics = computed(() => {
  if (!props.aggregate) {
    const run = props.run
    if (!run) return null
    return {
      score: run.average_score,
      passed: run.passed ?? 0,
      failed: run.failed ?? 0,
      coverage: run.coverage_rate,
      extraLabel: '审核类型',
      extraText: reviewTypeText(run.review_type),
    }
  }
  const summary = props.summary
  const system = props.system || {}
  return {
    score: summary?.average_score ?? overallScore(system),
    passed: summary?.passed ?? system.overall_passed ?? 0,
    failed: summary?.failed ?? system.overall_failed ?? 0,
    coverage: summary?.coverage_rate ?? overallCoverage(system),
    extraLabel: '材料域',
    extraText: summary ? `${(summary.domains || []).length} 个` : '—',
  }
})

// 复审与人工确认都只在存在未通过时才有意义。
const showRecheck = computed(() => sealStatus.value === 'failed' && (props.aggregate ? true : isLatest.value))
// 复审与人工确认都要落到一个具体材料域上，所以汇总范围（全部域）下不可用。
const scopedActionDisabled = computed(() => (props.aggregate ? !scopedDomain.value : !isLatest.value))
const scopedActionTitle = computed(() => {
  if (props.aggregate) {
    return scopedDomain.value ? `针对 ${reviewDomainLabel(scopedDomain.value)}` : '请先在上方选择要操作的材料域'
  }
  return isLatest.value ? '' : '仅可对最新一轮操作'
})
// 完整审核的材料域在投递弹窗里选：既可以是已有材料域的新材料，也可以是系统还没有的新域，所以汇总范围下也能直接发起。
const fullReviewDisabled = computed(() => (props.aggregate ? false : !isLatest.value))
const fullReviewTitle = computed(() => {
  if (props.aggregate) {
    return scopedDomain.value
      ? `投递 ${reviewDomainLabel(scopedDomain.value)} 的新材料，或在弹窗里改选其他材料域`
      : '可投递某个已有材料域的新材料，也可以上传一个新材料域的完整材料'
  }
  return isLatest.value ? '' : '仅可对最新一轮操作'
})
const manualPassDisabled = computed(() => props.busy || !scopedDomain.value || (!props.aggregate && !isLatest.value))
const manualPassTitle = computed(() => (scopedDomain.value
  ? `仅给 ${reviewDomainLabel(scopedDomain.value)} 追加一轮人工确认通过`
  : '人工确认按材料域进行，请先在上方选择具体材料域'))

async function begin() {
  aliasError.value = ''
  aliasDraft.value = props.system.system_alias || ''
  editing.value = true
  await nextTick()
  aliasInput.value?.focus()
  aliasInput.value?.select()
}

function cancel() {
  editing.value = false
  aliasDraft.value = ''
  aliasError.value = ''
}

async function commit() {
  const alias = aliasDraft.value.trim()
  if (alias.length > 255) {
    aliasError.value = '别名不能超过 255 个字符。'
    return
  }
  saving.value = true
  try {
    await props.saveAlias(alias || null)
    saving.value = false
    editing.value = false
    aliasDraft.value = ''
  } catch (error) {
    aliasError.value = error?.message || '别名保存失败。'
    saving.value = false
  }
}
</script>
