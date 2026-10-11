<template>
  <div class="flex flex-col gap-4">
    <AppCard body-class="p-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 class="label">信息提取</h2>
          <p class="mt-0.5 text-xs text-[color:var(--color-muted)]">结果仅来自本次 ZIP 的全部可读文件，与评分互不影响。</p>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <span class="badge" :class="toneClass(statusTone)">{{ statusText }}</span>
          <span class="badge bg-[#f1f3f6] text-[color:var(--color-muted)]">AI {{ info.ai_called ? '已调用' : '未调用' }}</span>
        </div>
      </div>
    </AppCard>

    <p v-if="!result" class="card p-10 text-center text-sm text-[color:var(--color-muted)]">选择审核历史后查看信息提取结果。</p>

    <template v-else>
      <div v-if="info.warnings?.length" class="rounded-[var(--radius-card)] bg-[color:var(--color-warn-soft)] px-4 py-3 text-sm leading-6 text-[color:var(--color-warn)]">
        <p class="font-semibold">处理提示</p>
        <ul class="mt-1 list-disc pl-5"><li v-for="warning in info.warnings" :key="warning">{{ warning }}</li></ul>
      </div>

      <div class="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div v-for="metric in metrics" :key="metric.label" class="card flex items-center gap-3 p-4">
          <IconChip :icon="metric.icon" :tone="metric.tone" size="md" />
          <div>
            <p class="num text-2xl font-semibold text-[color:var(--color-ink)]">{{ metric.value }}</p>
            <p class="text-xs text-[color:var(--color-muted)]">{{ metric.label }}</p>
          </div>
        </div>
      </div>

      <EntityTable title="主机" :rows="hostRows" :columns="hostColumns" kind="host" />
      <EntityTable title="接口与 URL" :rows="interfaceRows" :columns="interfaceColumns" kind="interface" />
      <EntityTable title="账号" :rows="accountRows" :columns="accountColumns" kind="account" />
      <EntityTable title="程序" :rows="programRows" :columns="programColumns" kind="program" />
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { KeyRound, Link2, Package, Server } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import IconChip from '../ui/IconChip.vue'
import EntityTable from '../extraction/EntityTable.vue'
import { extractionMethodText, toneClass } from '../../lib/format'

const props = defineProps({
  result: { type: Object, default: null },
})

const info = computed(() => props.result?.extracted_information || {
  status: 'empty', ai_called: false, hosts: [], interfaces: [], accounts: [], programs: [], warnings: [],
})

const statusText = computed(() => ({
  complete: '已完成', partial: '部分完成', failed: '提取失败', empty: '无可读文本',
}[info.value.status] || '未知状态'))

const statusTone = computed(() => ({
  complete: 'ok', partial: 'warn', failed: 'bad', empty: 'neutral',
}[info.value.status] || 'neutral'))

const metrics = computed(() => [
  { label: '主机', value: info.value.hosts?.length || 0, icon: Server, tone: 'primary' },
  { label: '接口与 URL', value: info.value.interfaces?.length || 0, icon: Link2, tone: 'info' },
  { label: '账号', value: info.value.accounts?.length || 0, icon: KeyRound, tone: 'violet' },
  { label: '程序', value: info.value.programs?.length || 0, icon: Package, tone: 'ok' },
])

const hostLabels = computed(() => {
  const map = new Map()
  ;(info.value.hosts || []).forEach((host) => {
    const label = [...(host.ips || []), ...(host.hostnames || [])].join('、') || host.id || '未关联'
    if (host.id) map.set(host.id, label)
  })
  return map
})

const hostRows = computed(() => (info.value.hosts || []).map((host) => ({
  ...host, method_labels: (host.extraction_methods || []).map(extractionMethodText),
})))
const interfaceRows = computed(() => (info.value.interfaces || []).map((item) => ({
  ...item, host_label: hostLabels.value.get(item.host_id) || '未关联',
})))
const accountRows = computed(() => (info.value.accounts || []).map((item) => ({
  ...item, host_label: hostLabels.value.get(item.host_id) || '未关联',
})))
const programRows = computed(() => info.value.programs || [])

const hostColumns = [
  { key: 'ips', label: 'IP' }, { key: 'hostnames', label: '主机名' }, { key: 'system', label: '系统' },
]
const interfaceColumns = [
  { key: 'url', label: 'URL' }, { key: 'method', label: '方法' },
  { key: 'name', label: '名称' }, { key: 'host_label', label: '关联主机' },
]
const accountColumns = [
  { key: 'username', label: '用户名' }, { key: 'system', label: '系统' }, { key: 'host_label', label: '关联主机' },
]
const programColumns = [
  { key: 'name', label: '程序' }, { key: 'version', label: '版本' },
  { key: 'service_name', label: '服务名' }, { key: 'config_path', label: '配置路径' },
]
</script>