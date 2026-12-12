<template>
  <Teleport to="body">
    <Transition name="modal">
      <div
        v-if="open"
        class="fixed inset-0 z-[85] flex items-start justify-center bg-slate-900/25 px-4 pt-[10vh] backdrop-blur-xs"
        @click.self="close"
        @keydown.esc.prevent="close"
      >
        <section
          class="modal-card glass-panel flex max-h-[74vh] w-full max-w-xl flex-col overflow-hidden rounded-[18px] border border-white/90 shadow-[var(--shadow-pop)]"
          role="dialog"
          aria-modal="true"
          aria-label="全局搜索与快捷面板"
        >
          <!-- 顶部输入栏 -->
          <div class="flex items-center gap-2.5 border-b border-slate-200/75 bg-white/80 px-4 py-3">
            <Search :size="17" class="shrink-0 text-blue-500" />
            <input
              ref="inputRef"
              v-model="keyword"
              type="text"
              placeholder="输入系统名称、业务域、页面或操作…"
              class="min-w-0 flex-1 bg-transparent text-sm text-slate-800 outline-none placeholder:text-slate-400"
              @keydown="onInputKeydown"
            >
            <button
              v-if="keyword"
              type="button"
              class="inline-flex h-6 w-6 items-center justify-center rounded-md text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              aria-label="清空输入"
              @click="keyword = ''"
            >
              <X :size="13" />
            </button>
            <kbd class="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] font-semibold text-slate-400">Esc</kbd>
          </div>

          <!-- 分组结果列表 -->
          <div class="min-h-0 flex-1 overflow-y-auto p-2">
            <div v-if="!flatEntries.length" class="px-4 py-10 text-center">
              <p class="text-sm font-medium text-slate-600">没有匹配的系统、页面或操作</p>
              <p class="mt-1 text-xs text-slate-400">试试输入系统简称、B/M/S 或“投递”“设置”等关键词</p>
            </div>

            <template v-else>
              <div v-for="section in sections" :key="section.key" class="mb-2 last:mb-0">
                <p class="px-2.5 py-1.5 text-[11px] font-semibold tracking-wider text-slate-400">
                  {{ section.label }}
                </p>
                <div class="space-y-0.5">
                  <div
                    v-for="entry in section.entries"
                    :key="entry.id"
                    class="flex items-center gap-2.5 rounded-xl px-2.5 py-2 transition-colors"
                    :class="activeId === entry.id ? 'bg-blue-50/90 text-blue-900' : 'text-slate-700 hover:bg-slate-100/75'"
                    @mouseenter="activeId = entry.id"
                  >
                    <button
                      type="button"
                      class="flex min-w-0 flex-1 items-center gap-2.5 text-left"
                      @click="runEntry(entry)"
                    >
                      <IconChip
                        :icon="entry.icon"
                        :tone="entry.tone || 'primary'"
                        size="sm"
                      />
                      <span class="min-w-0 flex-1">
                        <span class="block truncate text-[13.5px] font-semibold leading-snug">{{ entry.title }}</span>
                        <span v-if="entry.subtitle" class="mt-0.5 block truncate text-[11.5px] text-slate-500">{{ entry.subtitle }}</span>
                      </span>
                      <span v-if="entry.badge" class="num shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600">
                        {{ entry.badge }}
                      </span>
                    </button>

                    <!-- 系统条目支持一键侧滑快览 -->
                    <button
                      v-if="entry.kind === 'system'"
                      type="button"
                      class="btn btn-soft h-7 shrink-0 gap-1 px-2 text-[11.5px]"
                      title="右侧滑出快览"
                      @click.stop="quickPreviewSystem(entry.system)"
                    >
                      <PanelRightOpen :size="12" />
                      快览
                    </button>
                  </div>
                </div>
              </div>
            </template>
          </div>

          <!-- 底部快捷键提示 -->
          <footer class="flex items-center justify-between gap-3 border-t border-slate-100 bg-slate-50/75 px-4 py-2 text-[11px] text-slate-400">
            <div class="flex items-center gap-3">
              <span class="inline-flex items-center gap-1"><kbd class="rounded border border-slate-200 bg-white px-1 py-0.2 text-[10px]">↑↓</kbd> 选择</span>
              <span class="inline-flex items-center gap-1"><kbd class="rounded border border-slate-200 bg-white px-1 py-0.2 text-[10px]">Enter</kbd> 执行</span>
            </div>
            <span>共 {{ flatEntries.length }} 项匹配</span>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import {
  BookUser, Boxes, Calculator, CircleCheck, Clock3, Database, Download,
  KeyRound, LayoutDashboard, ListChecks, PanelRightOpen, Plus, RefreshCw,
  Search, Settings, TriangleAlert, X,
} from 'lucide-vue-next'
import IconChip from '../ui/IconChip.vue'
import { domainLabel, formatScore, overallScore, overallStatus } from '../../lib/format'

const props = defineProps({
  open: { type: Boolean, default: false },
  systems: { type: Array, default: () => [] },
  assetSearchVisible: { type: Boolean, default: false },
})

const emit = defineEmits(['close', 'navigate', 'open-system', 'quick-view', 'action'])

const inputRef = ref(null)
const keyword = ref('')
const activeId = ref('')

const navDefinitions = computed(() => [
  { key: 'overview', label: '概览', subtitle: '全局指标、多域成果与最新任务', icon: LayoutDashboard },
  { key: 'systems', label: '系统登记簿', subtitle: '全部在管系统筛选、排序与报告', icon: Boxes },
  { key: 'milestones', label: '交维总进度', subtitle: '全量事件时间线与 AI 进度洞察', icon: Clock3 },
  { key: 'tasks', label: '审核任务', subtitle: '进行中阶段进度与历史记录', icon: ListChecks },
  ...(props.assetSearchVisible ? [{ key: 'assets', label: '资产检索', subtitle: '按 IP、登记名称或系统查询资产', icon: Database }] : []),
  { key: 'contacts_book', label: '负责人列表', subtitle: '维护全局通知负责人通讯录', icon: BookUser },
  { key: 'workload', label: '纳管工作量', subtitle: 'OS 与中间件纳管人天测算', icon: Calculator },
  { key: 'settings', label: '系统设置', subtitle: 'AI 模型、邮件、覆盖映射与部署参数', icon: Settings },
])

const actionDefinitions = [
  { key: 'upload', label: '投递纳管材料', subtitle: '上传 ZIP 发起新系统或复审任务', icon: Plus, tone: 'primary' },
  { key: 'templates', label: '下载材料模板', subtitle: '打开标准交维模板下载弹窗', icon: Download, tone: 'info' },
  { key: 'refresh', label: '刷新全部数据', subtitle: '重新拉取系统列表、任务与开关状态', icon: RefreshCw, tone: 'neutral' },
  { key: 'change-password', label: '修改管理员密码', subtitle: '更新当前登录账号密码', icon: KeyRound, tone: 'violet' },
]

const sections = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  const matchText = (...parts) => !q || parts.some((p) => String(p || '').toLowerCase().includes(q))

  const matchedSystems = props.systems
    .filter((sys) => matchText(sys.display_name, sys.system_name, domainLabel(sys), ...(sys.review_domains || [])))
    .slice(0, 8)
    .map((sys) => ({
      id: `sys-${sys.id}`,
      kind: 'system',
      system: sys,
      title: sys.display_name || sys.system_name,
      subtitle: `${domainLabel(sys)} · ${sys.run_count || 0} 轮审核`,
      badge: `${formatScore(overallScore(sys))} 分`,
      icon: overallStatus(sys) === 'passed' ? CircleCheck : TriangleAlert,
      tone: overallStatus(sys) === 'passed' ? 'ok' : 'bad',
    }))

  const matchedPages = navDefinitions.value
    .filter((item) => matchText(item.label, item.subtitle, item.key))
    .map((item) => ({
      id: `nav-${item.key}`,
      kind: 'nav',
      target: item.key,
      title: item.label,
      subtitle: item.subtitle,
      icon: item.icon,
      tone: 'primary',
    }))

  const matchedActions = actionDefinitions
    .filter((item) => matchText(item.label, item.subtitle, item.key))
    .map((item) => ({
      id: `act-${item.key}`,
      kind: 'action',
      action: item.key,
      title: item.label,
      subtitle: item.subtitle,
      icon: item.icon,
      tone: item.tone,
    }))

  const result = []
  if (matchedSystems.length) result.push({ key: 'systems', label: '在管系统', entries: matchedSystems })
  if (matchedPages.length) result.push({ key: 'pages', label: '页面导航', entries: matchedPages })
  if (matchedActions.length) result.push({ key: 'actions', label: '快捷操作', entries: matchedActions })
  return result
})

const flatEntries = computed(() => sections.value.flatMap((sec) => sec.entries))

watch(() => props.open, async (isOpen) => {
  if (!isOpen) return
  keyword.value = ''
  await nextTick()
  activeId.value = flatEntries.value[0]?.id || ''
  inputRef.value?.focus()
})

watch(flatEntries, (list) => {
  if (!list.some((item) => item.id === activeId.value)) {
    activeId.value = list[0]?.id || ''
  }
})

function close() {
  emit('close')
}

function runEntry(entry) {
  if (!entry) return
  emit('close')
  if (entry.kind === 'system') emit('open-system', entry.system)
  else if (entry.kind === 'nav') emit('navigate', entry.target)
  else if (entry.kind === 'action') emit('action', entry.action)
}

function quickPreviewSystem(system) {
  emit('close')
  emit('quick-view', system)
}

function onInputKeydown(event) {
  const list = flatEntries.value
  if (!list.length) return
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    const idx = list.findIndex((item) => item.id === activeId.value)
    activeId.value = list[(idx + 1) % list.length].id
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    const idx = list.findIndex((item) => item.id === activeId.value)
    activeId.value = list[(idx - 1 + list.length) % list.length].id
  } else if (event.key === 'Enter') {
    event.preventDefault()
    const chosen = list.find((item) => item.id === activeId.value) || list[0]
    runEntry(chosen)
  }
}
</script>
