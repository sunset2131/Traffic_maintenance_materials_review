<template>
  <div class="card overflow-hidden">
    <div class="flex flex-col gap-4 p-5">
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
                placeholder="输入展示别名，留空恢复登记名"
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
              <span class="badge bg-[#f1f3f6] text-[color:var(--color-muted)]">{{ system.domain || '—' }} 域</span>
            </template>
          </div>

          <p class="mt-2 text-sm text-[color:var(--color-muted)]">
            <template v-if="system.system_alias">登记名 {{ system.system_name }} · </template>
            最近审核 {{ formatDate(system.latest_review_at) }} · 累计 {{ system.run_count ?? runs.length }} 轮
          </p>
          <p v-if="aliasError" class="mt-1 text-sm text-[color:var(--color-bad)]">{{ aliasError }}</p>
        </div>

        <!-- 审核结论胶囊 -->
        <span
          v-if="run"
          class="badge h-7.5 px-3 text-xs font-semibold shadow-2xs"
          :class="sealStatus === 'passed'
            ? 'border border-emerald-300/80 bg-emerald-50/90 text-emerald-700'
            : 'border border-rose-300/80 bg-rose-50/90 text-rose-700'"
        >
          <component :is="sealStatus === 'passed' ? CircleCheck : TriangleAlert" :size="14" :stroke-width="2.4" />
          {{ sealStatus === 'passed' ? '审核通过' : '审核未通过' }}
        </span>
      </div>

      <!-- 本轮指标与操作按钮同一行 -->
      <div v-if="run" class="flex flex-wrap items-center gap-x-6 gap-y-4 border-t border-slate-200/70 pt-4">
        <dl class="flex flex-wrap items-center gap-x-8 gap-y-3">
          <div>
            <dt class="text-xs text-slate-400 font-medium">本轮均分</dt>
            <dd class="num mt-1 text-2xl font-bold leading-none text-slate-900">{{ formatScore(run.average_score) }} <span class="text-xs font-normal text-slate-400">分</span></dd>
          </div>
          <div>
            <dt class="text-xs text-slate-400 font-medium">通过 / 未通过</dt>
            <dd class="num mt-1 text-xl font-bold leading-none text-slate-900 flex items-center gap-1.5">
              <span class="text-emerald-700">{{ run.passed ?? 0 }}</span>
              <span class="text-slate-300">/</span>
              <span class="text-rose-700">{{ run.failed ?? 0 }}</span>
              <span v-if="run.warning_count" class="text-xs font-medium text-amber-600 bg-amber-50 px-1.5 py-0.2 rounded border border-amber-200/60" title="预警检查项已通过但存在提醒">
                {{ run.warning_count }} 预警
              </span>
            </dd>
          </div>
          <div>
            <dt class="text-xs text-slate-400 font-medium">材料覆盖</dt>
            <dd class="num mt-1 text-xl font-bold leading-none text-slate-900">{{ formatPercent(run.coverage_rate) }}</dd>
          </div>
          <div>
            <dt class="text-xs text-slate-400 font-medium">审核类型</dt>
            <dd class="mt-1 text-sm font-semibold leading-none text-slate-700">{{ reviewTypeText(run.review_type) }}</dd>
          </div>
        </dl>

        <div class="ml-auto flex flex-wrap gap-2">
          <button v-if="needsRecheck" type="button" class="btn btn-primary" :disabled="busy || !isLatest" :title="isLatest ? '' : '仅可对最新一轮操作'" @click="$emit('recheck')">
            <RotateCcw :size="15" /> 复审未通过项
          </button>
          <button type="button" class="btn" :disabled="busy || !isLatest" :title="isLatest ? '' : '仅可对最新一轮操作'" @click="$emit('full-review')">
            <RefreshCw :size="15" /> 重新完整审核
          </button>
          <button v-if="needsRecheck" type="button" class="btn btn-danger" :disabled="busy || !isLatest" :title="isLatest ? '' : '仅可对最新一轮操作'" @click="$emit('manual-pass')">
            <ShieldCheck :size="15" /> 人工确认通过
          </button>
        </div>
      </div>

      <!-- 无本轮记录时仍保留操作入口 -->
      <div v-else class="flex flex-wrap gap-2 border-t border-[color:var(--color-hair)] pt-4">
        <button type="button" class="btn" :disabled="busy" @click="$emit('full-review')">
          <RefreshCw :size="15" /> 重新完整审核
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, ref } from 'vue'
import {
  ArrowLeft, Check, CircleCheck, Pencil, RefreshCw, RotateCcw, ShieldCheck, TriangleAlert, X,
} from 'lucide-vue-next'
import { formatDate, formatPercent, formatScore, reviewTypeText } from '../../lib/format'

const props = defineProps({
  system: { type: Object, required: true },
  run: { type: Object, default: null },
  runs: { type: Array, default: () => [] },
  busy: { type: Boolean, default: false },
  saveAlias: { type: Function, required: true },
})

defineEmits(['back', 'manual-pass', 'full-review', 'recheck'])

const editing = ref(false)
const aliasDraft = ref('')
const aliasInput = ref(null)
const aliasError = ref('')
const saving = ref(false)

const sealStatus = computed(() => props.run?.status || props.system.latest_status || '')
// 只有当前查看的轮次是最新轮次时，复审/人工确认等操作才可用。
const isLatest = computed(() => !props.run || props.run.id === props.system.latest_run_id)
const needsRecheck = computed(() => isLatest.value && sealStatus.value === 'failed')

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
