<template>
  <div class="flex h-screen overflow-hidden bg-[color:var(--color-canvas)]">
    <SideNav
      :groups="navGroups"
      :active="activeNav"
      :open="navOpen"
      @select="handleNav"
      @close="navOpen = false"
    >
      <template #footer>
        <div class="rounded-[var(--radius-card)] bg-[#f8f9fb] p-3">
          <p class="text-xs font-semibold text-[color:var(--color-ink-soft)]">交维材料 AI 审核</p>
          <p class="mt-0.5 text-[0.68rem] leading-4 text-[color:var(--color-muted)]">上传 ZIP，自动识别系统与域，生成审核报告并归档轮次。</p>
        </div>
      </template>
    </SideNav>

    <div class="flex min-w-0 flex-1 flex-col overflow-hidden">
      <TopBar
        :active="topNav"
        :loading="systemsLoading"
        :query="query"
        :nav="topNavItems"
        :systems="systems"
        @navigate="handleNav"
        @upload="openUpload('new')"
        @refresh="refreshAll"
        @toggle-nav="navOpen = !navOpen"
        @go-home="handleNav('overview')"
        @update:query="query = $event"
        @open-system="openSystem"
        @notify="showToast"
      />

      <main class="min-h-0 flex-1 overflow-y-auto">
        <div class="mx-auto w-full max-w-[1600px] px-4 py-5 lg:px-7">
        <Transition :name="transitionName" mode="out-in">
          <div :key="activeNav + (activeNav === 'system' ? `-${systemId || 'none'}` : '')" class="flex flex-col gap-5">
            <!-- 概览 -->
            <template v-if="activeNav === 'overview'">
              <div class="flex items-center justify-between gap-3">
                <div>
                  <h1 class="text-xl font-bold tracking-tight text-[color:var(--color-ink)]">概览</h1>
                  <p class="mt-1 text-sm text-[color:var(--color-muted)]">全部在管系统、审核结论与任务进度总览。</p>
                </div>
              </div>
              <OverviewView
                :systems="systems"
                :active-tasks="activeReviewTasks"
                :recent-tasks="recentReviewTasks"
                :tasks-error="reviewTasksError"
                :tasks-loading="reviewTasksLoading"
                :systems-loading="systemsLoading"
                @go="handleNav"
                @open-system="openSystem"
                @view-task-report="viewTaskReport"
                @refresh-tasks="refreshTaskLists"
              />
            </template>

            <!-- 系统登记簿 -->
            <template v-else-if="activeNav === 'systems'">
              <SystemsView
                :systems="systems"
                :query="query"
                :loading="systemsLoading"
                @open-system="openSystem"
                @upload="openUpload('new')"
              />
            </template>

            <!-- 交维总进度 (全局时间线) -->
            <template v-else-if="activeNav === 'milestones'">
              <div>
                <h1 class="text-xl font-bold tracking-tight text-[color:var(--color-ink)]">交维总进度</h1>
                <p class="mt-1 text-sm text-[color:var(--color-muted)]">追踪所有在管系统材料投递、自动审核及 AI 进度洞察时间线。</p>
              </div>
              <MilestoneView
                :is-global="true"
                @open-run="openMilestoneRun"
              />
            </template>

            <!-- 审核任务 -->
            <template v-else-if="activeNav === 'tasks'">
              <div>
                <h1 class="text-xl font-bold tracking-tight text-[color:var(--color-ink)]">审核任务</h1>
                <p class="mt-1 text-sm text-[color:var(--color-muted)]">后台审核任务的排队与完成情况。</p>
              </div>
              <TasksView
                :active-tasks="activeReviewTasks"
                :recent-tasks="recentReviewTasks"
                :error="reviewTasksError"
                :loading="reviewTasksLoading"
                @view-report="viewTaskReport"
                @resubmit="resubmitTask"
              />
            </template>

            <!-- 负责人列表 -->
            <template v-else-if="activeNav === 'contacts_book'">
              <div>
                <h1 class="text-xl font-bold tracking-tight text-[color:var(--color-ink)]">负责人列表</h1>
                <p class="mt-1 text-sm text-[color:var(--color-muted)]">维护全局可复用的系统通知负责人，支持快速导入到各系统与投递材料表单。</p>
              </div>
              <AddressBookView
                @notify="showToast"
              />
            </template>

            <!-- 系统详情 -->
            <template v-else>
              <template v-if="selectedSystem">
                <SystemHeader
                  :system="selectedSystem"
                  :run="selectedRun"
                  :runs="runs"
                  :busy="reviewSubmitting || forcePassSubmitting"
                  :save-alias="saveAlias"
                  @back="handleNav('systems')"
                  @manual-pass="beginForcePass"
                  @full-review="openUpload('full')"
                  @recheck="openUpload('recheck')"
                />

                <p v-if="systemsError" class="card p-4 text-sm text-[color:var(--color-bad)]">{{ systemsError }}</p>

                <Transition name="fade-up">
                  <div v-if="forcePassConfirming" class="card border-amber-300/80 bg-amber-50/90 p-4">
                    <p class="text-sm font-semibold text-amber-900">确认将该系统人工确认为通过？</p>
                    <p class="mt-1 text-sm leading-6 text-amber-800/90">系统状态将变为通过，检查项分数保留上一轮结果，并向已启用通知的负责人发送审核邮件。</p>
                    <p v-if="forcePassError" class="mt-2 text-sm text-[color:var(--color-bad)]">{{ forcePassError }}</p>
                    <div class="mt-3 flex flex-wrap gap-2">
                      <button type="button" class="btn btn-primary" :disabled="forcePassSubmitting" @click="confirmForcePass">
                        {{ forcePassSubmitting ? '确认中…' : '确认通过并通知负责人' }}
                      </button>
                      <button type="button" class="btn" :disabled="forcePassSubmitting" @click="cancelForcePass">取消</button>
                    </div>
                  </div>
                </Transition>

                <RoundStrip
                  :rounds="runs"
                  :active-id="runId"
                  :loading="runsLoading"
                  @select="selectRun"
                />

                <div class="card overflow-hidden">
                  <div class="flex flex-wrap items-center justify-between gap-3 border-b border-[color:var(--color-hair)] px-4 py-2.5">
                    <nav class="flex min-w-0 overflow-x-auto" aria-label="系统工作区">
                      <button
                        v-for="tab in tabs"
                        :key="tab.key"
                        type="button"
                        class="flex h-9 shrink-0 items-center gap-1.5 rounded-[var(--radius-ctl)] px-3 text-sm font-semibold transition-colors"
                        :class="activeTab === tab.key
                          ? 'bg-[color:var(--color-primary-soft)] text-[color:var(--color-primary-dark)]'
                          : 'text-[color:var(--color-muted)] hover:bg-[#f2f4f7] hover:text-[color:var(--color-ink)]'"
                        @click="openTab(tab.key)"
                      >
                        <component :is="tab.icon" :size="15" />
                        {{ tab.label }}
                        <span v-if="tab.key === 'rectification' && rectificationCount" class="num ml-0.5 rounded-full bg-[color:var(--color-bad-soft)] px-1.5 text-[0.68rem] font-semibold text-[color:var(--color-bad)]">{{ rectificationCount }}</span>
                      </button>
                    </nav>
                    <ReportMenu
                      v-if="activeTab === 'report'"
                      :disabled="!runId"
                      :downloading="downloading"
                      :context-key="runId || ''"
                      @download="downloadReport"
                    />
                  </div>

                  <p v-if="downloadError" class="border-b border-[color:var(--color-hair)] bg-[color:var(--color-bad-soft)] px-4 py-2 text-sm text-[color:var(--color-bad)]">{{ downloadError }}</p>
                  <p v-if="reportError" class="border-b border-[color:var(--color-hair)] bg-[color:var(--color-bad-soft)] px-4 py-2 text-sm text-[color:var(--color-bad)]">{{ reportError }}</p>

                  <div v-if="reportLoading && !report" class="space-y-3 p-5">
                    <div v-for="n in 4" :key="n" class="loading-pulse h-16 rounded-[var(--radius-ctl)] bg-[#f1f3f6]" />
                  </div>
                  <Transition v-else name="fade-up" mode="out-in">
                    <div :key="activeTab" class="p-5" :class="reportLoading && 'opacity-60 transition-opacity'">
                      <ReportView
                        v-if="activeTab === 'report'"
                        :report="report"
                        :run-id="runId"
                        :rounds="runs"
                        @open-item="openEvidence"
                        @open-fields="openFields"
                      />
                      <ExtractedView
                        v-else-if="activeTab === 'extracted'"
                        :system-id="systemId"
                        :run-id="runId"
                        :rounds="runs"
                      />
                      <MonitorCommandsView
                        v-else-if="activeTab === 'monitor'"
                        :system-id="systemId"
                        :run-id="runId"
                        :rounds="runs"
                      />
                      <RectificationView v-else-if="activeTab === 'rectification'" :report="report" />
                      <ContactsView
                        v-else-if="activeTab === 'contacts'"
                        :items="contactItems"
                        :loading="contactsLoading"
                        :save-contacts="saveContactsHandler"
                      />
                      <MilestoneView
                        v-else-if="activeTab === 'progress'"
                        :system-id="systemId"
                        :system-name="selectedSystem?.display_name || selectedSystem?.system_name || ''"
                        @open-run="openMilestoneRun"
                      />
                    </div>
                  </Transition>
                </div>
              </template>

              <div v-else class="card p-10 text-center">
                <p class="text-sm font-semibold text-[color:var(--color-ink)]">还没有可查看的系统</p>
                <p class="mx-auto mt-1 max-w-md text-sm text-[color:var(--color-muted)]">从系统登记簿选择一个系统，或投递新的交维材料 ZIP 建立台账。</p>
                <button type="button" class="btn btn-primary mt-4" @click="openUpload('new')">投递材料</button>
              </div>
            </template>
          </div>
        </Transition>
        </div>
      </main>
    </div>

    <UploadModal
      v-model="uploadOpen"
      :mode="uploadMode"
      :system="selectedSystem"
      :loading="reviewSubmitting"
      :error-message="uploadError"
      @submit-file="handleUpload"
    />

    <EvidenceDrawer
      :open="Boolean(evidenceItem)"
      :run-id="runId"
      :item="evidenceItem"
      @close="evidenceItem = null"
    />

    <FieldsModal
      :open="Boolean(fieldsItem)"
      :item="fieldsItem"
      @close="fieldsItem = null"
    />

    <!-- 全局轻量毛玻璃 Toast 提醒卡片 -->
    <Teleport to="body">
      <Transition name="fade-up">
        <div
          v-if="toast"
          class="glass-panel fixed bottom-6 right-6 z-[95] flex max-w-md items-center gap-3.5 rounded-2xl border border-white/90 p-3.5 shadow-[var(--shadow-pop)]"
        >
          <span class="chip h-9 w-9 shrink-0" :class="toneClass(toast.tone)">
            <component :is="toast.icon" :size="18" />
          </span>
          <div class="min-w-0 pr-2">
            <p class="text-sm font-semibold text-slate-800">{{ toast.title }}</p>
            <p class="mt-0.5 text-xs text-slate-500 leading-normal">{{ toast.message }}</p>
          </div>
          <button
            v-if="toast.action"
            type="button"
            class="btn btn-primary h-8 shrink-0 px-3 text-xs"
            @click="toast.action.handler"
          >
            {{ toast.action.label }}
          </button>
          <button
            type="button"
            class="btn btn-ghost h-7 w-7 shrink-0 p-0 text-slate-400 hover:text-slate-600"
            aria-label="关闭提示"
            @click="toast = null"
          >
            <X :size="15" />
          </button>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import {
  Boxes, LayoutDashboard, ListChecks, FileBarChart, ScanSearch,
  ListTodo, Users, SquareTerminal, CircleCheck, CircleX, ShieldCheck, X, Clock3, BookUser,
} from 'lucide-vue-next'
import SideNav from './components/layout/SideNav.vue'
import TopBar from './components/layout/TopBar.vue'
import OverviewView from './components/overview/OverviewView.vue'
import SystemsView from './components/systems/SystemsView.vue'
import SystemHeader from './components/systems/SystemHeader.vue'
import RoundStrip from './components/systems/RoundStrip.vue'
import ReportView from './components/views/ReportView.vue'
import MonitorCommandsView from './components/views/MonitorCommandsView.vue'
import ExtractedView from './components/views/ExtractedView.vue'
import RectificationView from './components/views/RectificationView.vue'
import ContactsView from './components/views/ContactsView.vue'
import MilestoneView from './components/views/MilestoneView.vue'
import TasksView from './components/views/TasksView.vue'
import AddressBookView from './components/views/AddressBookView.vue'
import UploadModal from './components/system/UploadModal.vue'
import ReportMenu from './components/report/ReportMenu.vue'
import EvidenceDrawer from './components/report/EvidenceDrawer.vue'
import FieldsModal from './components/report/FieldsModal.vue'
import { useSystems } from './composables/useSystems'
import { useReviewTasks } from './composables/useReviewTasks'
import {
  downloadReviewRunPdf, downloadReviewRunXlsx, forcePassSystem,
  recheckSystem, reviewExistingSystemFull, uploadFullReview,
} from './api'
import { readBlobError, readError, toneClass } from './lib/format'

const {
  systems, runs, report, systemId, runId,
  systemsLoading, runsLoading, reportLoading, systemsError, reportError,
  selectedSystem, selectedRun, loadSystems, selectSystem, selectRun, loadRuns,
  saveAlias: persistAlias, loadContacts, saveContacts, loadRecentScores, applySystemsRefresh,
} = useSystems()

const {
  activeTasks: activeReviewTasks, recentTasks: recentReviewTasks,
  tasksError: reviewTasksError, tasksLoading: reviewTasksLoading,
  start: startReviewTasks, registerTask: registerReviewTask,
  refreshActive: refreshActiveReviewTasks, refreshRecent: refreshRecentReviewTasks,
} = useReviewTasks({ onTaskTerminal: handleTaskTerminal })

const tabs = [
  { key: 'report', label: '审核报告', icon: FileBarChart },
  { key: 'extracted', label: '信息提取', icon: ScanSearch },
  { key: 'monitor', label: '监控命令参考', icon: SquareTerminal },
  { key: 'rectification', label: '整改清单', icon: ListTodo },
  { key: 'contacts', label: '负责人', icon: Users },
  { key: 'progress', label: '交维进度', icon: Clock3 },
]

const activeNav = ref('overview')
const activeTab = ref('report')
const query = ref('')
const navOpen = ref(false)
const uploadOpen = ref(false)
const uploadMode = ref('new')
const uploadError = ref('')
const reviewSubmitting = ref(false)
const forcePassConfirming = ref(false)
const forcePassSubmitting = ref(false)
const forcePassError = ref('')
const downloading = ref({ pdf: false, xlsx: false })
const downloadError = ref('')
const contactItems = ref([])
const contactsLoading = ref(false)
const evidenceItem = ref(null)
const fieldsItem = ref(null)
const recentScores = ref([])
const toast = ref(null)
let toastTimer = null

function showToast({ title, message, tone = 'ok', icon = CircleCheck, action = null }) {
  clearTimeout(toastTimer)
  toast.value = { title, message, tone, icon, action }
  toastTimer = setTimeout(() => { toast.value = null }, 6000)
}

async function refreshRecentScores() {
  try {
    recentScores.value = await loadRecentScores(10)
  } catch (_error) {
    recentScores.value = []
  }
}

const navGroups = computed(() => [
  {
    label: '工作台',
    items: [
      { key: 'overview', label: '概览', icon: LayoutDashboard },
      { key: 'systems', label: '系统登记簿', icon: Boxes, count: systems.value.length },
      { key: 'milestones', label: '交维总进度', icon: Clock3 },
      { key: 'tasks', label: '审核任务', icon: ListChecks, count: activeReviewTasks.value.length },
      { key: 'contacts_book', label: '负责人列表', icon: BookUser },
    ],
  },
  {
    label: '当前系统',
    items: [
      { key: 'system', label: '系统详情', icon: FileBarChart, disabled: !systemId.value },
    ],
  },
])

const topNavItems = [
  { key: 'overview', label: '概览' },
  { key: 'systems', label: '系统登记簿' },
  { key: 'milestones', label: '交维总进度' },
  { key: 'tasks', label: '审核任务' },
  { key: 'contacts_book', label: '负责人列表' },
]

// 顶部导航高亮：详情页回到“系统登记簿”。
const topNav = computed(() => (activeNav.value === 'system' ? 'systems' : activeNav.value))
const transitionName = computed(() => (activeNav.value === 'overview' ? 'fade-l' : 'fade-r'))

const rectificationCount = computed(() => {
  const value = report.value
  if (!value) return 0
  if (Array.isArray(value.rectification_items)) return value.rectification_items.length
  return (value.check_results || []).filter((item) => (item.pass ?? item.passed) !== true).length
})

function handleNav(key) {
  navOpen.value = false
  activeNav.value = key
  if (key === 'system') {
    activeTab.value = 'report'
    if (systemId.value) loadContactsTab()
  }
}

function openSystem(system) {
  activeNav.value = 'system'
  activeTab.value = 'report'
  selectSystem(system.id).then(() => loadContactsTab())
}

function openTab(key) {
  activeTab.value = key
  if (key === 'contacts') loadContactsTab()
}

// 里程碑事件 → 打开对应轮次的审核报告。
async function openMilestoneRun(event) {
  if (!event?.review_run_id) return
  const targetSystemId = event.system?.id ?? event.system_id ?? systemId.value
  if (!targetSystemId) return
  activeNav.value = 'system'
  activeTab.value = 'report'
  if (targetSystemId !== systemId.value || !selectedSystem.value) {
    await selectSystem(targetSystemId)
  }
  await selectRun(event.review_run_id)
}

function openEvidence(item) {
  evidenceItem.value = item
}

function openFields(item) {
  fieldsItem.value = item
}

async function refreshAll() {
  await Promise.all([loadSystems(), refreshTaskLists()])
  await refreshRecentScores()
  if (systemId.value && activeNav.value === 'system') await loadContactsTab()
}

async function refreshTaskLists() {
  await Promise.all([refreshActiveReviewTasks(true), refreshRecentReviewTasks()])
}

async function loadContactsTab() {
  if (!systemId.value) return
  contactsLoading.value = true
  try {
    contactItems.value = await loadContacts(systemId.value)
  } catch (error) {
    systemsError.value = readError(error, '负责人加载失败。')
  } finally {
    contactsLoading.value = false
  }
}

async function saveAlias(alias) {
  try {
    await persistAlias(systemId.value, alias)
  } catch (error) {
    throw new Error(readError(error, '别名保存失败。'))
  }
}

async function saveContactsHandler(contacts) {
  try {
    contactItems.value = await saveContacts(systemId.value, contacts)
  } catch (error) {
    throw new Error(readError(error, '负责人保存失败。'))
  }
}

function openUpload(mode) {
  uploadMode.value = mode
  uploadError.value = ''
  reviewSubmitting.value = false
  uploadOpen.value = true
}

async function handleUpload({ file, mode, contacts }) {
  uploadError.value = ''
  reviewSubmitting.value = true
  try {
    let response
    if (mode === 'recheck') response = await recheckSystem(systemId.value, file)
    else if (mode === 'full') response = await reviewExistingSystemFull(systemId.value, file)
    else response = await uploadFullReview(file, contacts || [])

    if (response.status === 'passed' && response.message && !response.task) {
      uploadError.value = response.message
      return
    }
    if (!response.task?.id) throw new Error('服务端未返回审核任务。')
    await registerReviewTask(response.task)
    uploadOpen.value = false
  } catch (error) {
    uploadError.value = readError(error, '提交失败，请稍后重试。')
  } finally {
    reviewSubmitting.value = false
  }
}

async function viewTaskReport(task) {
  if (!task?.system_id || !task?.review_run_id) return
  activeNav.value = 'system'
  activeTab.value = 'report'
  await selectSystem(task.system_id)
  await selectRun(task.review_run_id)
}

async function resubmitTask(task) {
  if (task?.task_type === 'new_full') {
    openUpload('new')
    return
  }
  if (!task?.system_id) return
  activeNav.value = 'system'
  await selectSystem(task.system_id)
  openUpload(task.task_type === 'recheck' ? 'recheck' : 'full')
}

async function handleTaskTerminal(task) {
  try {
    await applySystemsRefresh(task.system_id)
    await refreshRecentScores()
  } catch (error) {
    console.warn('refresh after task failed', error)
  }

  if (task.status === 'succeeded') {
    showToast({
      title: '材料审核已完成',
      message: `${task.source_file_name} 审核完成${task.average_score ? `（得分 ${task.average_score} 分）` : ''}`,
      tone: 'ok',
      icon: CircleCheck,
      action: task.system_id && task.review_run_id ? {
        label: '查看报告',
        handler: () => {
          toast.value = null
          viewTaskReport(task)
        },
      } : null,
    })
  } else if (task.status === 'failed') {
    showToast({
      title: '材料审核未通过/失败',
      message: `${task.source_file_name}：${task.error_message || '任务执行失败'}`,
      tone: 'bad',
      icon: CircleX,
      action: {
        label: '重新提交',
        handler: () => {
          toast.value = null
          resubmitTask(task)
        },
      },
    })
  }
}

function beginForcePass() {
  forcePassError.value = ''
  forcePassConfirming.value = true
}

function cancelForcePass() {
  if (forcePassSubmitting.value) return
  forcePassConfirming.value = false
  forcePassError.value = ''
}

async function confirmForcePass() {
  if (!systemId.value || forcePassSubmitting.value) return
  forcePassSubmitting.value = true
  forcePassError.value = ''
  try {
    await forcePassSystem(systemId.value)
    forcePassConfirming.value = false
    await refreshAll()
    showToast({
      title: '人工确认已生效',
      message: `${selectedSystem.value?.display_name || selectedSystem.value?.system_name || '该系统'} 已人工确认为通过`,
      tone: 'ok',
      icon: ShieldCheck,
    })
  } catch (error) {
    forcePassError.value = readError(error, '人工确认通过失败，请稍后重试。')
  } finally {
    forcePassSubmitting.value = false
  }
}

async function downloadReport(format) {
  if (!runId.value || downloading.value[format]) return
  if (!['pdf', 'xlsx'].includes(format)) return
  downloading.value = { ...downloading.value, [format]: true }
  downloadError.value = ''
  try {
    const download = format === 'pdf' ? downloadReviewRunPdf : downloadReviewRunXlsx
    const { blob, filename } = await download(runId.value)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  } catch (error) {
    downloadError.value = await readBlobError(error, `${format.toUpperCase()} 报告下载失败。`)
  } finally {
    downloading.value = { ...downloading.value, [format]: false }
  }
}

// 选中系统变化时回到报告页；详情页保持数据同步。
watch(systemId, (value) => {
  if (!value) return
  evidenceItem.value = null
  forcePassConfirming.value = false
  if (activeNav.value === 'system') {
    activeTab.value = 'report'
    loadContactsTab()
  }
})

onMounted(async () => {
  await loadSystems({ selectLatest: false })
  await startReviewTasks()
  await refreshRecentScores()
})
</script>