<template>
  <details class="border border-slate-200 bg-white">
    <summary class="cursor-pointer px-4 py-3 text-sm font-semibold text-slate-800">AI 来源依据 <span class="ml-2 text-xs font-normal text-slate-500">仅对应初始草稿</span></summary>
    <div class="max-h-[420px] overflow-auto border-t border-slate-200 p-3">
      <div v-for="(entry, key) in entries" :key="key" class="border-b border-slate-100 py-3 last:border-0">
        <div class="flex items-center justify-between gap-2"><p class="text-xs font-semibold text-slate-900">{{ label(key) }}</p><span :class="pill(entry)">{{ status(entry) }}</span></div>
        <p class="mt-1 break-words text-xs text-slate-700">{{ entry.value || '无候选值' }}</p>
        <p class="mt-1 break-words text-xs text-slate-500">{{ entry.source_file || '无来源文件' }} · {{ entry.evidence || '无证据片段' }}</p>
      </div>
    </div>
  </details>
</template>
<script setup>
import { computed } from 'vue'
const props = defineProps({ profile: Object })
const entries = computed(() => props.profile?.profile || {})
const labels = { system_name: '系统名称', system_level: '系统等级', handover_start_date: '并行维护开始日期', handover_duration: '并行维护期限', involved_teams: '涉及团队', account_management: '账号管理', engineering_coordination: '工程配合', security_hardening: '安全加固', incident_handling: '故障处理', maintenance_boundary: '维护工作边界', signature_name: '签名姓名', signature_phone: '签名手机', signature_email: '签名邮箱' }
const label = key => labels[key] || key.replaceAll('_', ' ')
const status = entry => entry?.status === 'resolved' && entry?.confidence === 'high' ? 'AI 高置信度预填' : entry?.status === 'conflict' ? '候选冲突' : '待确认'
const pill = entry => ['rounded-full px-2 py-1 text-[11px] font-semibold', entry?.status === 'resolved' && entry?.confidence === 'high' ? 'bg-teal-50 text-teal-700' : 'bg-amber-50 text-amber-700']
</script>
