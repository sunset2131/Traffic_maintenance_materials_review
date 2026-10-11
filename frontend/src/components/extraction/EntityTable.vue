<template>
  <AppCard body-class="p-0">
    <template #header>
      <div class="min-w-0">
        <h2 class="label">{{ title }}</h2>
        <p class="mt-0.5 text-xs text-[color:var(--color-muted)]">{{ rows.length }} 条记录</p>
      </div>
    </template>

    <div v-if="!rows.length" class="p-5">
      <EmptyState :icon="icon" title="未提取到记录" :hint="emptyHint" />
    </div>

    <div v-else class="overflow-x-auto">
      <table class="w-full min-w-[640px] border-collapse text-left text-sm">
        <thead>
          <tr class="border-b border-[color:var(--color-hair)] text-xs font-semibold text-[color:var(--color-muted)]">
            <th v-for="column in columns" :key="column.key" class="whitespace-nowrap px-5 py-2.5 font-semibold">{{ column.label }}</th>
            <th class="w-28 px-4 py-2.5" />
          </tr>
        </thead>
        <tbody class="divide-hair">
          <template v-for="(row, index) in rows" :key="row.id || index">
            <tr class="row-hover align-top">
              <td v-for="column in columns" :key="column.key" class="max-w-[320px] break-words px-5 py-3 text-[color:var(--color-ink-soft)]">
                {{ display(row[column.key]) }}
              </td>
              <td class="px-4 py-3 text-right">
                <button type="button" class="btn h-8 px-2.5 text-xs" :aria-expanded="expanded.has(row.id || index)" @click="toggle(row.id || index)">
                  详情
                  <ChevronDown :size="13" :class="expanded.has(row.id || index) && 'rotate-180'" />
                </button>
              </td>
            </tr>
            <tr v-if="expanded.has(row.id || index)" class="border-t border-[color:var(--color-hair)] bg-[#fafbfc]">
              <td :colspan="columns.length + 1" class="px-5 py-4">
                <dl v-if="details(row).length" class="grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-2 lg:grid-cols-3">
                  <div v-for="field in details(row)" :key="field.label">
                    <dt class="text-[0.68rem] font-medium text-[color:var(--color-faint)]">{{ field.label }}</dt>
                    <dd class="mt-0.5 break-words text-xs text-[color:var(--color-ink-soft)]">{{ display(field.value) }}</dd>
                  </div>
                </dl>

                <div class="mt-3 border-t border-[color:var(--color-hair)] pt-3">
                  <p class="text-xs font-semibold text-[color:var(--color-ink-soft)]">来源与证据</p>
                  <div v-if="sources(row).length" class="mt-1.5 space-y-2">
                    <div v-for="(source, i) in sources(row)" :key="i" class="text-xs leading-5">
                      <p class="font-medium text-[color:var(--color-muted)]">
                        {{ source.file }}<span v-if="source.locationText"> · {{ source.locationText }}</span>
                      </p>
                      <p v-if="source.evidence" class="mt-0.5 whitespace-pre-wrap break-words text-[color:var(--color-ink-soft)]">{{ source.evidence }}</p>
                      <p v-if="source.methodText" class="mt-0.5 text-[0.65rem] text-[color:var(--color-faint)]">{{ source.methodText }} · 置信度{{ source.confidenceText }}</p>
                    </div>
                  </div>
                  <p v-else class="mt-1 text-xs text-[color:var(--color-muted)]">未记录来源证据。</p>
                </div>

                <div v-if="row.conflicts?.length" class="mt-3 border-t border-[color:var(--color-warn)] pt-3">
                  <p class="text-xs font-semibold text-[color:var(--color-warn)]">属性冲突</p>
                  <p v-for="(conflict, i) in row.conflicts" :key="i" class="mt-1 text-xs leading-5 text-[color:var(--color-warn)]">
                    {{ attributeText(conflict.field) }}：{{ display(conflict.values) }}（{{ display(conflict.sources) }}）
                  </p>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
  </AppCard>
</template>

<script setup>
import { computed, ref } from 'vue'
import { ChevronDown, KeyRound, Link2, Package, Server } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import EmptyState from '../ui/EmptyState.vue'
import { attributeText, confidenceText, extractionMethodText, locationText } from '../../lib/format'

const props = defineProps({
  title: { type: String, required: true },
  columns: { type: Array, required: true },
  rows: { type: Array, default: () => [] },
  kind: { type: String, required: true }, // host | interface | account | program
})

const expanded = ref(new Set())
const icon = computed(() => ({ host: Server, interface: Link2, account: KeyRound, program: Package }[props.kind] || Server))
const emptyHint = computed(() => ({
  host: '本次材料未提取到主机信息。',
  interface: '本次材料未提取到接口或 URL。',
  account: '本次材料未提取到账号信息。',
  program: '本次材料未提取到程序信息。',
}[props.kind] || ''))

function toggle(key) {
  const next = new Set(expanded.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  expanded.value = next
}

function display(value) {
  if (Array.isArray(value)) return value.join('、') || '未提供'
  return String(value ?? '').trim() || '未提供'
}

function details(row) {
  if (props.kind === 'host') {
    return [
      { label: '操作系统', value: row.os }, { label: '环境', value: row.environment },
      { label: '端口', value: row.ports }, { label: '服务', value: row.services },
      { label: '识别方式', value: row.method_labels },
    ].filter((field) => hasValue(field.value))
  }
  if (props.kind === 'interface') {
    return [
      { label: '参数', value: row.parameters }, { label: '用途', value: row.purpose },
      { label: '提供方', value: row.provider }, { label: '调用方', value: row.consumer },
      { label: '关联方式', value: row.association_method },
    ].filter((field) => hasValue(field.value))
  }
  if (props.kind === 'program') {
    return [
      { label: '版本', value: row.version }, { label: '安装路径', value: row.install_path },
      { label: '配置路径', value: row.config_path }, { label: '服务名', value: row.service_name },
      { label: '监听端口', value: row.ports }, { label: '运行时', value: row.runtime },
      { label: '主机', value: row.host }, { label: '系统', value: row.system },
      { label: '环境', value: row.environment },
      ...attributeEntries(row.attributes),
    ].filter((field) => hasValue(field.value))
  }
  return [
    { label: '角色', value: row.role }, { label: '权限', value: row.permissions },
    { label: '用途', value: row.purpose }, { label: '关联方式', value: row.association_method },
  ].filter((field) => hasValue(field.value))
}

// 程序的其他明确记载属性，透传为“键：值”明细。
function attributeEntries(attributes) {
  if (!attributes || typeof attributes !== 'object' || Array.isArray(attributes)) return []
  return Object.entries(attributes).map(([key, value]) => ({ label: key, value }))
}

function sources(row) {
  const evidence = Array.isArray(row.source_evidence) ? row.source_evidence : []
  if (evidence.length) {
    return evidence.map((entry) => ({
      file: entry.source_file || '未知来源',
      locationText: entry.location && Object.keys(entry.location).length
        ? Object.entries(entry.location).map(([key, value]) => `${locationText(key)} ${value}`).join(' · ')
        : '',
      evidence: entry.evidence || '',
      methodText: extractionMethodText(entry.extraction_method),
      confidenceText: confidenceText(entry.confidence),
    }))
  }
  const fallback = []
  ;(row.sources || []).forEach((source) => fallback.push({ file: source, locationText: '', evidence: '', methodText: '', confidenceText: '' }))
  ;(row.evidence || []).forEach((text) => fallback.push({ file: '证据', locationText: '', evidence: text, methodText: '', confidenceText: '' }))
  return fallback
}

function hasValue(value) {
  return Array.isArray(value) ? value.length > 0 : String(value ?? '').trim() !== ''
}
</script>