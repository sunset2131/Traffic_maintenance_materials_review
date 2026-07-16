<template>
  <details class="border border-slate-200 bg-white">
    <summary class="cursor-pointer px-4 py-3 text-sm font-semibold text-slate-800">
      AI 来源依据
      <span class="ml-2 text-xs font-normal text-slate-500">{{ policyLabel }}</span>
    </summary>
    <div class="max-h-[560px] overflow-auto border-t border-slate-200">
      <div v-if="!entries.length" class="px-4 py-6 text-sm text-slate-500">没有可展示的档案字段。</div>
      <section v-for="([key, entry]) in entries" :key="key" class="border-b border-slate-100 px-4 py-4 last:border-0">
        <div class="flex flex-wrap items-start justify-between gap-2">
          <div class="min-w-0">
            <p class="text-xs font-semibold text-slate-900">{{ label(key) }}</p>
            <p class="mt-1 text-xs text-slate-500">{{ selectionText(entry) }}</p>
          </div>
          <span :class="pill(entry)">{{ statusText(entry) }}</span>
        </div>

        <div v-if="entry.value" class="mt-3 border-l-2 border-teal-500 bg-slate-50 px-3 py-2">
          <p class="text-[11px] font-semibold text-slate-500">{{ valueLabel(entry) }}</p>
          <p class="mt-1 break-words text-sm text-slate-900">{{ entry.value }}</p>
          <div class="mt-2 grid gap-1 text-xs text-slate-500 sm:grid-cols-2">
            <p>置信度：{{ confidenceText(entry.confidence) }}</p>
            <p class="break-words">检查项：{{ entry.review_item || '未记录' }}</p>
          </div>
          <p :class="metadataClass(entry.source_redacted)" class="mt-2 break-words text-xs">
            {{ sourceText(entry) }}
          </p>
          <p :class="metadataClass(entry.evidence_redacted)" class="mt-1 break-words text-xs">
            {{ evidenceText(entry) }}
          </p>
        </div>
        <p v-else class="mt-3 bg-slate-50 px-3 py-2 text-xs text-slate-500">无可用值</p>

        <p
          v-if="entry.sensitive_value_discarded_count > 0"
          class="mt-3 border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800"
        >
          有 {{ entry.sensitive_value_discarded_count }} 个候选因敏感信息被阻止。
        </p>

        <details v-if="entry.candidates?.length > 1" class="mt-3 border-t border-slate-200 pt-3">
          <summary class="cursor-pointer text-xs font-semibold text-slate-700">
            比较全部候选（{{ entry.candidates.length }}）
          </summary>
          <div class="mt-2 flex flex-col gap-2">
            <div
              v-for="(candidate, index) in entry.candidates"
              :key="`${key}-${index}`"
              :class="[
                'border px-3 py-2 text-xs',
                isSelected(entry, candidate) ? 'border-teal-300 bg-teal-50' : 'border-slate-200 bg-white',
              ]"
            >
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="font-semibold text-slate-900">候选 {{ index + 1 }}</span>
                <span v-if="isSelected(entry, candidate)" class="font-semibold text-teal-700">当前建议值</span>
              </div>
              <p class="mt-1 break-words text-slate-800">{{ candidate.value }}</p>
              <p class="mt-1 text-slate-500">置信度：{{ confidenceText(candidate.confidence) }}</p>
              <p :class="metadataClass(candidate.source_redacted)" class="mt-1 break-words">
                {{ sourceText(candidate) }}
              </p>
              <p :class="metadataClass(candidate.evidence_redacted)" class="mt-1 break-words">
                {{ evidenceText(candidate) }}
              </p>
            </div>
          </div>
        </details>
      </section>
    </div>
  </details>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  profile: { type: Object, default: null },
  prefillPolicy: { type: String, default: 'template_only' },
})

const entries = computed(() => Object.entries(props.profile?.profile || {}))
const labels = {
  system_name: '系统名称', system_level: '系统等级', handover_start_date: '并行维护开始日期',
  handover_duration: '并行维护期限', involved_teams: '涉及团队', operations_department: '运维科室',
  operations_manager: '运维主管', operations_team: '运维团队', development_department: '开发科室',
  development_manager: '开发主管', development_team: '开发团队', business_department: '运营科室',
  business_manager: '运营主管', business_team: '运营团队', database_department: '数据库科室',
  database_manager: '数据库主管', database_team: '数据库团队', host_os_department: '主机 OS 维护科室',
  host_os_manager: '主机 OS 维护主管', host_os_team: '主机 OS 维护团队', account_management: '账号管理',
  engineering_coordination: '工程配合', security_hardening: '安全加固', incident_handling: '故障处理',
  maintenance_boundary: '维护工作边界', signature_name: '签名姓名', signature_phone: '签名手机',
  signature_email: '签名邮箱',
}
const policyLabels = {
  any_safe_value: '草稿使用有值即预填规则',
  disabled: '建议值未写入草稿',
  legacy_high_only: '历史草稿（旧预填规则）',
  template_only: '人工模板模式',
}

const policyLabel = computed(() => policyLabels[props.prefillPolicy] || '预填策略未知')
const label = key => labels[key] || key.replaceAll('_', ' ')

function statusText(entry) {
  if (entry?.status === 'conflict') return '候选冲突'
  if (entry?.status === 'resolved') return '已有建议值'
  return '待确认'
}

function pill(entry) {
  return [
    'status-pill shrink-0',
    entry?.status === 'resolved'
      ? 'bg-teal-50 text-teal-700'
      : entry?.status === 'conflict'
        ? 'bg-amber-50 text-amber-700'
        : 'bg-slate-100 text-slate-600',
  ]
}

function selectionText(entry) {
  const descriptions = {
    unique: '唯一安全候选',
    internal_ai: '内部 AI 已从多个候选中选择',
    first_candidate_fallback: '内部 AI 未完成选择，按报告顺序采用首个候选，冲突仍需人工核对',
    none: '没有可用候选',
  }
  return descriptions[entry?.selection_method] || '选择方式未记录'
}

function valueLabel(entry) {
  if (props.prefillPolicy === 'any_safe_value') return '草稿初始预填值'
  if (props.prefillPolicy === 'disabled') return '建议值（未写入草稿）'
  if (props.prefillPolicy === 'legacy_high_only') return '历史档案建议值（旧预填规则）'
  if (entry?.selection_method === 'first_candidate_fallback') return '首候选初始建议值'
  return '档案建议值'
}

function confidenceText(value) {
  return ({ high: '高', medium: '中', low: '低' })[String(value || '').toLowerCase()] || '未记录'
}

function sourceText(entry) {
  if (entry?.source_redacted) return '来源已因敏感信息清除'
  return entry?.source_file ? `来源：${entry.source_file}` : '无来源文件'
}

function evidenceText(entry) {
  if (entry?.evidence_redacted) return '证据已因敏感信息清除'
  return entry?.evidence ? `证据：${entry.evidence}` : '无证据片段'
}

function metadataClass(redacted) {
  return redacted ? 'text-amber-700' : 'text-slate-500'
}

function isSelected(entry, candidate) {
  return normalize(entry?.value) === normalize(candidate?.value)
}

function normalize(value) {
  return String(value || '').trim().replace(/\s+/g, ' ').toLowerCase()
}
</script>
