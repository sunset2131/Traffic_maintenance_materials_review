<template>
  <div class="p-4 sm:p-5">
    <div class="flex flex-col gap-3 border-b border-slate-200 pb-4 lg:flex-row lg:items-start lg:justify-between">
      <div>
        <h2 class="section-title">信息提取</h2>
        <p class="muted mt-1">结果仅来自本次上传 ZIP 的全部可读取文件。</p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <span :class="['status-pill', statusClass(info.status)]">{{ statusText(info.status) }}</span>
        <span class="status-pill bg-slate-100 text-slate-600">AI {{ info.ai_called ? '已调用' : '未调用' }}</span>
      </div>
    </div>

    <div v-if="loading" class="mt-4 border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
      正在加载信息提取结果...
    </div>
    <div v-else-if="!result" class="mt-4 border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
      选择审核历史后查看信息提取结果。
    </div>
    <template v-else>
      <div v-if="info.warnings?.length" class="mt-4 border border-amber-200 bg-amber-50 px-3 py-3 text-sm leading-6 text-amber-950">
        <p class="font-semibold">处理提示</p>
        <ul class="mt-1 list-disc pl-5">
          <li v-for="warning in info.warnings" :key="warning">{{ warning }}</li>
        </ul>
      </div>

      <div class="mt-4 grid gap-3 sm:grid-cols-3">
        <div v-for="metric in metrics" :key="metric.label" class="metric-tile">
          <p class="text-xs font-medium text-slate-500">{{ metric.label }}</p>
          <p class="mt-2 text-xl font-semibold text-slate-950">{{ metric.value }}</p>
        </div>
      </div>

      <EntityTable class="mt-5" title="主机" :columns="hostColumns" :rows="hostRows" />
      <EntityTable class="mt-5" title="接口&URL" :columns="interfaceColumns" :rows="interfaceRows" />
      <EntityTable class="mt-5" title="账号" :columns="accountColumns" :rows="accountRows" />
    </template>
  </div>
</template>

<script setup>
import { computed, defineComponent, h } from 'vue'

const props = defineProps({
  result: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})

const info = computed(() => props.result?.extracted_information || {
  status: 'empty',
  ai_called: false,
  hosts: [],
  interfaces: [],
  accounts: [],
  warnings: [],
})

const metrics = computed(() => [
  { label: '主机', value: info.value.hosts?.length || 0 },
  { label: '接口&URL', value: info.value.interfaces?.length || 0 },
  { label: '账号', value: info.value.accounts?.length || 0 },
])

const extractionMethodLabels = {
  ip: 'IP 枚举',
  url: 'URL 主机',
  explicit_label: '明确字段',
  table_column: '主机名列',
  ip_context: 'IP 上下文',
  ai: 'AI 提取',
}

const hostRows = computed(() => (info.value.hosts || []).map((host) => ({
  ...host,
  extraction_method_labels: (host.extraction_methods || []).map(
    (method) => extractionMethodLabels[method] || method,
  ),
})))

const hostLabels = computed(() => {
  const labels = new Map()
  ;(info.value.hosts || []).forEach((host) => {
    const label = [...(host.ips || []), ...(host.hostnames || [])].join('、') || host.id || '未关联'
    if (host.id) labels.set(host.id, label)
  })
  return labels
})

const interfaceRows = computed(() => (info.value.interfaces || []).map((item) => ({
  ...item,
  host_label: hostLabels.value.get(item.host_id) || '未关联',
})))

const accountRows = computed(() => (info.value.accounts || []).map((item) => ({
  ...item,
  host_label: hostLabels.value.get(item.host_id) || '未关联',
})))

const hostColumns = [
  { key: 'ips', label: 'IP' },
  { key: 'hostnames', label: '主机名' },
  { key: 'system', label: '系统' },
  { key: 'extraction_method_labels', label: '识别方式' },
  { key: 'sources', label: '来源' },
  { key: 'evidence', label: '证据' },
]
const interfaceColumns = [
  { key: 'url', label: 'URL' },
  { key: 'method', label: '方法' },
  { key: 'name', label: '名称' },
  { key: 'host_label', label: '关联主机' },
  { key: 'association_method', label: '关联方式' },
  { key: 'sources', label: '来源' },
  { key: 'evidence', label: '证据' },
]
const accountColumns = [
  { key: 'username', label: '用户名' },
  { key: 'system', label: '系统' },
  { key: 'host', label: '主机' },
  { key: 'host_label', label: '关联主机' },
  { key: 'association_method', label: '关联方式' },
  { key: 'sources', label: '来源' },
  { key: 'evidence', label: '证据' },
]

const EntityTable = defineComponent({
  name: 'EntityTable',
  props: {
    title: { type: String, required: true },
    columns: { type: Array, required: true },
    rows: { type: Array, default: () => [] },
  },
  setup(tableProps) {
    const display = (value) => {
      if (Array.isArray(value)) return value.join('、') || '未提供'
      return String(value || '').trim() || '未提供'
    }
    const renderCell = (row, column) => h(
      'td',
      { class: 'max-w-[340px] break-words px-3 py-2.5 text-slate-700', key: column.key },
      display(row[column.key]),
    )
    const renderRow = (row) => h(
      'tr',
      { class: 'border-b border-slate-100 align-top last:border-0', key: row.id },
      tableProps.columns.map((column) => renderCell(row, column)),
    )
    const renderTable = () => h('table', { class: 'min-w-[760px] w-full border-collapse text-left text-sm' }, [
      h('thead', { class: 'bg-slate-50 text-xs font-semibold text-slate-500' }, [
        h('tr', {}, tableProps.columns.map((column) => h(
          'th',
          { class: 'whitespace-nowrap border-b border-slate-200 px-3 py-2', key: column.key },
          column.label,
        ))),
      ]),
      h('tbody', {}, tableProps.rows.map(renderRow)),
    ])
    return () => h('section', { class: 'border-t border-slate-200 pt-4' }, [
      h('div', { class: 'mb-2 flex items-center justify-between gap-3' }, [
        h('h3', { class: 'text-sm font-semibold text-slate-950' }, tableProps.title),
        h('span', { class: 'text-xs text-slate-500' }, `${tableProps.rows.length} 条`),
      ]),
      tableProps.rows.length
        ? h('div', { class: 'overflow-x-auto border border-slate-200' }, [renderTable()])
        : h('div', { class: 'border border-slate-200 bg-slate-50 px-3 py-5 text-sm text-slate-500' }, '未提取到记录。'),
    ])
  },
})

function statusText(status) {
  if (status === 'complete') return '已完成'
  if (status === 'partial') return '部分完成'
  if (status === 'failed') return '提取失败'
  if (status === 'empty') return '无可读文本'
  return '未知状态'
}

function statusClass(status) {
  if (status === 'complete') return 'bg-emerald-50 text-emerald-700'
  if (status === 'partial') return 'bg-amber-50 text-amber-700'
  if (status === 'failed') return 'bg-red-50 text-red-700'
  return 'bg-slate-100 text-slate-600'
}
</script>
