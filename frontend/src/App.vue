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
          <p class="mt-0.5 text-[0.68rem] leading-4 text-[color:var(--color-muted)]">上传 ZIP 并选择审核类别，自动识别系统，生成审核报告并归档轮次。</p>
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

      <div v-if="reviewSubmitting && !uploadOpen" class="mx-4 mt-3 flex items-center justify-between gap-3 rounded-[var(--radius-ctl)] border border-blue-200 bg-blue-50/70 px-3.5 py-2.5 lg:mx-7" role="status">
        <div class="min-w-0">
          <p class="truncate text-sm font-semibold text-blue-900">{{ uploadFileName }} · {{ uploadProgress }}%</p>
          <p class="truncate text-xs text-blue-800/80">{{ uploadError || uploadStatus }}</p>
        </div>
        <button type="button" class="btn h-8 shrink-0 px-3 text-xs" @click="uploadOpen = true">查看上传</button>
      </div>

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
                        :run="selectedRun"
                        :run-id="runId"
                        :rounds="runs"
                        :system="selectedSystem"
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

    <UploadChecklistModal
      v-model="uploadChecklistOpen"
      :domain="uploadChecklistDomain"
      :from-domain="uploadChecklistFromDomain"
      @confirm="confirmUploadChecklist"
      @open-templates="uploadTemplateOpen = true"
    />

    <!-- 层级固定为 上传弹窗 80 < 自检弹窗 90 < 模板下载 92，不依赖挂载顺序。 -->
    <MaterialTemplateModal
      v-model="uploadTemplateOpen"
      @notify="showToast"
    />

    <UploadModal
      v-model="uploadOpen"
      :mode="uploadMode"
      :system="uploadMode === 'new' ? null : uploadSystem || selectedSystem"
      :loading="reviewSubmitting"
      :preparing="uploadPreparing"
      :recovery-required="uploadRecoveryRequired"
      :error-message="uploadError"
      :progress="uploadProgress"
      :uploaded-bytes="uploadedBytes"
      :upload-status="uploadStatus"
      :upload-file-name="uploadFileName"
      :upload-file-size="uploadFileSize"
      :initial-domain="uploadDomain"
      :initial-system-name="uploadSystemName"
      @submit-file="handleUpload"
      @cancel-upload="cancelUpload"
      @cancel-previous="recoverUploadSession(true)"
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
import UploadChecklistModal from './components/system/UploadChecklistModal.vue'
import MaterialTemplateModal from './components/system/MaterialTemplateModal.vue'
import ReportMenu from './components/report/ReportMenu.vue'
import EvidenceDrawer from './components/report/EvidenceDrawer.vue'
import FieldsModal from './components/report/FieldsModal.vue'
import { useSystems } from './composables/useSystems'
import { useReviewTasks } from './composables/useReviewTasks'
import {
  downloadReviewRunPdf, downloadReviewRunXlsx, forcePassSystem,
  createReviewUpload, uploadReviewContent, fetchReviewUpload, cancelReviewUpload,
  fetchReviewTask, fetchSystemRuns,
} from './api'
import { readBlobError, readError, readErrorInfo, reviewDomainLabel, toneClass } from './lib/format'
import { rememberUploadSession, readUploadSession, forgetUploadSession } from './lib/uploadSession'

const {
  systems, runs, report, systemId, runId,
  systemsLoading, runsLoading, reportLoading, systemsError, reportError,
  selectedSystem, selectedRun, loadSystems, selectSystem, selectRun, loadRuns,
  saveAlias: persistAlias, loadContacts, saveContacts, applySystemsRefresh,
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
const uploadChecklistOpen = ref(false)
const uploadChecklistDomain = ref('')
const uploadChecklistFromDomain = ref('')
const uploadTemplateOpen = ref(false)
const uploadMode = ref('new')
const uploadDomain = ref('')
const uploadSystemName = ref('')
const uploadError = ref('')
const reviewSubmitting = ref(false)
const uploadPreparing = ref(false)
const uploadRecoveryRequired = ref(false)
const uploadProgress = ref(0)
const uploadedBytes = ref(0)
const uploadStatus = ref('')
const uploadFileName = ref('')
const uploadFileSize = ref(0)
const uploadSystem = ref(null)
// 一次上传会话的运行态；同一时刻只有一次上传，重试复用同一个对象。
let uploadAttempt = null
// 提交域切换时先自检：把待提交的内容暂存下来，确认后才真正开始上传。
let pendingSwitchUpload = null
const forcePassConfirming = ref(false)
const forcePassSubmitting = ref(false)
const forcePassError = ref('')
const downloading = ref({ pdf: false, xlsx: false })
const downloadError = ref('')
const contactItems = ref([])
const contactsLoading = ref(false)
const evidenceItem = ref(null)
const fieldsItem = ref(null)
const toast = ref(null)
let toastTimer = null

function showToast({ title, message, tone = 'ok', icon = CircleCheck, action = null }) {
  clearTimeout(toastTimer)
  toast.value = { title, message, tone, icon, action }
  toastTimer = setTimeout(() => { toast.value = null }, 6000)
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
  if (systemId.value && activeNav.value === 'system') await loadContactsTab()
  await recoverUploadSession()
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

// 新系统不传：材料与类别不匹配是最常见的失败原因，宁可让用户重新确认一次审核类别。
function openUpload(mode, domain = '', name = '') {
  // 上传进行中再次点投递：只把弹窗弹回来展示进度，不重置状态。
  if (reviewSubmitting.value) {
    uploadOpen.value = true
    return
  }
  uploadDomain.value = domain || ''
  uploadSystemName.value = name
  // 投递新系统材料前先让用户确认材料自检项，确认后才打开投递窗口。
  // 此时还没选审核类别，自检弹窗走通用文案。
  if (mode === 'new') {
    uploadChecklistDomain.value = ''
    uploadChecklistFromDomain.value = ''
    uploadChecklistOpen.value = true
    return
  }
  startUpload(mode)
}

function startUpload(mode) {
  uploadMode.value = mode
  uploadError.value = ''
  uploadProgress.value = 0
  uploadedBytes.value = 0
  uploadStatus.value = ''
  uploadSystem.value = mode === 'new' ? null : selectedSystem.value
  uploadFileName.value = ''
  uploadFileSize.value = 0
  uploadOpen.value = true
}

// 确认自检：新系统进入投递窗口；域切换则把刚才拦下的提交按原样发出去。
function confirmUploadChecklist() {
  const pending = pendingSwitchUpload
  pendingSwitchUpload = null
  uploadChecklistOpen.value = false
  uploadChecklistDomain.value = ''
  uploadChecklistFromDomain.value = ''
  if (pending) {
    startUploadRequest(pending)
    return
  }
  startUpload('new')
}

// 自检弹窗以任何方式关掉（再检查一下 / 遮罩 / Esc）都丢弃待确认的域切换提交，
// 上传弹窗里的文件、负责人和域都不动，用户可以改完再提交一次。
watch(uploadChecklistOpen, (open) => {
  if (open) return
  pendingSwitchUpload = null
  uploadChecklistDomain.value = ''
  uploadChecklistFromDomain.value = ''
})

// 上传会话的生命周期状态：这些状态下服务端还没有审核任务，可以被取消。
const ACTIVE_UPLOAD_STATUSES = ['created', 'uploading', 'validating']
// 服务端在“还没开始接收/还没入队”阶段拒绝的两种繁忙：可按 Retry-After 自动重试一次。
const ADMISSION_CODES = new Set(['UPLOAD_BUSY', 'REVIEW_QUEUE_FULL'])
// 基准过期：创建会话时是复审基准，入队时会话已被冻结的轮次基准；刷新到最新轮次后才能重提。
const STALE_BASIS_CODES = new Set(['REVIEW_RECHECK_BASIS_STALE', 'REVIEW_BASE_RUN_STALE'])

function isAdmissionError(info) {
  return info.status === 429 && ADMISSION_CODES.has(info.code)
}

// 取消期间的等待与重试用它跳出流程，避免被当成上传失败。
function cancelledError() {
  const error = new Error('上传已取消')
  error.cancelled = true
  return error
}

function isCancelledError(error) {
  return Boolean(error?.cancelled)
}

// 可被取消打断的等待：AbortController 一旦中止立即返回，不等满整个 Retry-After。
function waitFor(ms, signal) {
  return new Promise((resolve) => {
    if (signal?.aborted) {
      resolve()
      return
    }
    const done = () => {
      clearTimeout(timer)
      signal?.removeEventListener('abort', done)
      resolve()
    }
    const timer = setTimeout(done, ms)
    signal?.addEventListener('abort', done, { once: true })
  })
}

function assertNotCancelled(attempt) {
  if (attempt.cancelRequested || attempt.cancelled || attempt.controller.signal.aborted) {
    throw cancelledError()
  }
}

// 429 按服务端给的 Retry-After 等待后重试一次；等待期间用户取消要立刻停。
async function waitBeforeRetry(attempt, info) {
  const seconds = info.retryAfter || 5
  const reason = info.code === 'REVIEW_QUEUE_FULL' ? '审核队列已满' : '上传接收繁忙'
  uploadStatus.value = `${reason}，${seconds} 秒后自动重试…`
  attempt.retryController = new AbortController()
  try {
    assertNotCancelled(attempt)
    await waitFor(seconds * 1000, attempt.retryController.signal)
  } finally {
    attempt.retryController = null
  }
  assertNotCancelled(attempt)
}

// 已有系统的审核基准 = 该系统当前最新轮次；完整审核与复审都必须带上它，服务端会校验是否过期。
function basisRunId() {
  return uploadSystem.value?.latest_run_id ?? selectedSystem.value?.latest_run_id ?? selectedRun.value?.id ?? null
}

// 基准过期说明该系统已经有更新的一轮：刷新系统与轮次并选中最新一轮，
// 让下一次提交带上正确的 base_run_id（同时更新页面上的轮次条与系统域）。
async function refreshLatestBasis(id) {
  if (!id) return null
  const data = await fetchSystemRuns(id)
  if (uploadSystem.value?.id === id) uploadSystem.value = data.system
  return data.system?.latest_run_id ?? null
}

// 内容 PUT 的 429 重发前先确认会话还能写。
// UPLOAD_BUSY 由请求准入中间件拒绝，会话仍是 created，可以重发；
// 入队阶段才发现的队列已满会把会话标记为 failed，重发等于白传一次整包，只能让用户稍后手动重试。
async function canResendContent(uploadId) {
  try {
    const { upload } = await fetchReviewUpload(uploadId)
    return upload.status === 'created'
  } catch (_error) {
    return false
  }
}

// 提交时的当前域：与弹窗里显示的来源保持一致（弹窗用的是打开时的系统快照）。
function currentUploadDomain() {
  const system = uploadSystem.value || selectedSystem.value
  return system?.review_domain || system?.domain || ''
}

// 域切换提交前的自检：拦下来先把材料三项确认一遍，确认后再走原来的上传流程。
function isDomainSwitch({ mode, domain, system }) {
  const current = system?.review_domain || system?.domain || currentUploadDomain()
  return mode === 'full' && Boolean(domain) && Boolean(current) && domain !== current
}

async function handleUpload(payload) {
  if (reviewSubmitting.value || uploadPreparing.value || uploadChecklistOpen.value) return
  if (isDomainSwitch(payload)) {
    pendingSwitchUpload = payload
    uploadChecklistDomain.value = payload.domain
    uploadChecklistFromDomain.value = payload.system?.review_domain || payload.system?.domain || currentUploadDomain()
    uploadChecklistOpen.value = true
    return
  }
  await startUploadRequest(payload)
}

async function startUploadRequest({ file, mode, contacts, domain, system, systemName }) {
  if (reviewSubmitting.value || uploadPreparing.value) return
  const targetSystem = mode === 'new' ? null : system || uploadSystem.value || selectedSystem.value
  const targetSystemId = targetSystem?.id || null
  const targetBaseRunId = targetSystem?.latest_run_id || null
  if (targetSystem) uploadSystem.value = targetSystem
  uploadPreparing.value = true
  try {
    if (readUploadSession()?.id) {
      await recoverUploadSession()
      if (readUploadSession()?.id) {
        uploadError.value = '上次上传尚未结束或状态未确认，请先处理上次上传，再提交材料。'
        return
      }
    }
  } finally {
    uploadPreparing.value = false
  }
  if (mode !== 'new' && !targetSystemId) {
    uploadError.value = '请先选择要提交的系统。'
    return
  }
  if (mode !== 'new' && !targetBaseRunId) {
    uploadError.value = '该系统还没有可用的审核轮次，请先投递材料完成首次完整审核。'
    return
  }
  uploadError.value = ''
  reviewSubmitting.value = true
  uploadProgress.value = 0
  uploadedBytes.value = 0
  uploadStatus.value = '正在创建上传会话…'
  uploadFileName.value = file.name
  uploadFileSize.value = file.size
  const attempt = { controller: new AbortController(), id: '', systemId: targetSystemId, cancelRequested: false, cancelled: false, cancelling: null, retryController: null, running: true, awaitingCancellation: false, queued: false }
  uploadAttempt = attempt
  try {
    await runUpload(attempt, { file, mode, contacts, domain, systemName, systemId: targetSystemId, baseRunId: targetBaseRunId })
  } catch (error) {
    if (isCancelledError(error)) return
    // 取消期间内容请求必然报错，先等取消结果，只有确认取消成功才不显示上传失败。
    if (attempt.cancelling) await attempt.cancelling
    if (attempt.cancelled || attempt.queued) return
    await reportUploadFailure(attempt, error)
    if (uploadError.value && !uploadOpen.value) {
      showToast({
        title: '上传失败或状态未确认',
        message: uploadError.value,
        tone: 'bad',
        icon: CircleX,
        action: { label: '查看上传', handler: () => { toast.value = null; uploadOpen.value = true } },
      })
    }
  } finally {
    if (attempt.cancelling) await attempt.cancelling
    attempt.running = false
    if (uploadAttempt === attempt && !attempt.awaitingCancellation) {
      uploadAttempt = null
      reviewSubmitting.value = false
    }
  }
}

// 创建会话 → 上传内容 → 自动入队。整个过程复用同一个 attempt，
// 否则前一次请求的 finally 会把新一次的状态提前清掉。
async function runUpload(attempt, { file, mode, contacts, domain, systemName, systemId: targetSystemId, baseRunId: initialBaseRunId }) {
  const taskType = mode === 'recheck' ? 'recheck' : mode === 'full' ? 'existing_full' : 'new_full'
  // 复审不接受域参数：跨域必须走完整审核，服务端会按系统当前域复审。
  const requestedDomain = mode === 'recheck' ? '' : String(domain || '')
  const payload = { task_type: taskType, system_id: targetSystemId, file_name: file.name, file_size: file.size }
  if (requestedDomain) payload.domain = requestedDomain
  if (mode === 'new') payload.system_name = systemName
  // 已有系统的完整审核与复审都要冻结当前最新轮次作为基准；新系统没有基准。
  let baseRunId = mode === 'new' ? null : initialBaseRunId
  let basisRebuilds = mode === 'new' ? 0 : 1
  let retriesLeft = 1

  let session = null
  while (!session) {
    assertNotCancelled(attempt)
    try {
      session = await createReviewUpload({
        ...payload,
        base_run_id: baseRunId,
        contacts: mode === 'new' ? (contacts || []) : [],
      })
    } catch (error) {
      const info = readErrorInfo(error)
      if (STALE_BASIS_CODES.has(info.code) && basisRebuilds > 0) {
        basisRebuilds -= 1
        uploadStatus.value = '审核基准已更新，正在用最新轮次重试…'
        baseRunId = await refreshLatestBasis(targetSystemId)
        if (!baseRunId) throw error
        continue
      }
      if (retriesLeft > 0 && isAdmissionError(info)) {
        retriesLeft -= 1
        await waitBeforeRetry(attempt, info)
        continue
      }
      throw error
    }
  }

  attempt.id = session.upload?.id || ''
  if (!attempt.id) throw new Error('服务端未返回上传会话。')
  rememberUploadSession({
    id: attempt.id,
    mode,
    systemId: targetSystemId,
    systemName: mode === 'new' ? systemName : (uploadSystem.value?.display_name || uploadSystem.value?.system_name || ''),
    domain: requestedDomain,
    fileName: file.name,
    fileSize: file.size,
  })
  if (attempt.cancelRequested) {
    await cancelUpload()
    attempt.awaitingCancellation = !attempt.cancelled && !attempt.queued
    if (attempt.awaitingCancellation) uploadStatus.value = '取消未确认，请重试取消上传。'
    return
  }

  uploadStatus.value = '正在上传材料…'
  const response = await putUploadContent(attempt, file)
  if (attempt.cancelling) await attempt.cancelling
  if (attempt.cancelled || attempt.queued) return
  if (!response.task?.id) throw new Error('服务端未返回审核任务。')
  uploadStatus.value = '上传完成，审核已排队。'
  await registerReviewTask(response.task)
  attempt.queued = true
  forgetUploadSession(attempt.id)
  uploadOpen.value = false
  showUploadQueuedToast(response.warning)
}

async function putUploadContent(attempt, file) {
  let retriesLeft = 1
  for (;;) {
    assertNotCancelled(attempt)
    try {
      return await uploadReviewContent(attempt.id, file, {
        signal: attempt.controller.signal,
        onProgress: ({ loaded, total }) => {
          uploadedBytes.value = loaded
          uploadProgress.value = total ? Math.min(100, Math.round((loaded * 100) / total)) : 0
          // 浏览器发完 ≠ 已入队：后面还要等校验和创建审核任务。
          if (total && loaded >= total) uploadStatus.value = '上传完成，正在校验并创建审核任务…'
        },
      })
    } catch (error) {
      if (isCancelledError(error)) throw error
      const info = readErrorInfo(error)
      if (STALE_BASIS_CODES.has(info.code)) {
        // 入队前才发现基准过期：服务端已把这个会话置为失败并清掉临时文件，
        // 只能刷新轮次、由用户确认后重新提交，不自动重传整包。
        try {
          await refreshLatestBasis(attempt.systemId)
        } catch (_error) {
          // 刷新失败不影响展示服务端给的失败原因。
        }
        throw error
      }
      if (retriesLeft > 0 && info.code === 'UPLOAD_BUSY' && await canResendContent(attempt.id)) {
        retriesLeft -= 1
        await waitBeforeRetry(attempt, info)
        continue
      }
      throw error
    }
  }
}

// 请求失败后的收尾：先查会话，能入队的接着跟踪，有业务原因的优先展示业务原因。
async function reportUploadFailure(attempt, error) {
  if (attempt.id) {
    try {
      const { upload } = await fetchReviewUpload(attempt.id)
      if (upload.review_task_id) {
        const { task } = await fetchReviewTask(upload.review_task_id)
        await registerReviewTask(task)
        forgetUploadSession(attempt.id)
        uploadOpen.value = false
        showToast({
          title: '材料已上传，审核已排队',
          message: '响应丢失但服务端已入队，正在跟踪审核进度。',
          tone: 'ok',
          icon: CircleCheck,
        })
        return
      }
      if (upload.error_message) {
        // 业务原因优先于网络层文案。
        uploadError.value = `上传失败：${upload.error_message}`
        attempt.awaitingCancellation = false
        forgetUploadSession(attempt.id)
        return
      }
      if (ACTIVE_UPLOAD_STATUSES.includes(upload.status)) {
        attempt.awaitingCancellation = true
        const wasOpen = uploadOpen.value
        await cancelUpload()
        if (attempt.cancelled) {
          uploadError.value = readError(error, '上传失败，请稍后重试。')
          uploadStatus.value = '上传失败，未完成的会话已清理。'
          uploadOpen.value = wasOpen
        }
        return
      }
      forgetUploadSession(attempt.id)
    } catch (_error) {
      if (readErrorInfo(_error).status === 404) {
        forgetUploadSession(attempt.id)
      } else {
        attempt.awaitingCancellation = true
        uploadStatus.value = '上传状态未确认，请重试取消上传。'
      }
    }
  }
  uploadError.value = readError(error, '上传失败，请稍后重试。')
}

function showUploadQueuedToast(warning) {
  if (warning?.message) {
    // 202 带 warning 不是上传失败：文件和任务都已保存，只是审核服务暂未唤醒。
    showToast({
      title: '材料已上传，审核服务稍后唤醒',
      message: warning.message,
      tone: 'warn',
      icon: Clock3,
      action: { label: '查看任务', handler: () => { toast.value = null; handleNav('tasks') } },
    })
    return
  }
  showToast({
    title: '材料已上传，审核已排队',
    message: '审核在后台执行，完成后会自动提示结果。',
    tone: 'ok',
    icon: CircleCheck,
    action: { label: '查看任务', handler: () => { toast.value = null; handleNav('tasks') } },
  })
}

async function cancelUpload() {
  if (!reviewSubmitting.value) {
    uploadOpen.value = false
    return
  }
  const attempt = uploadAttempt
  if (!attempt) return false
  if (attempt.cancelling) return attempt.cancelling
  attempt.cancelRequested = true
  uploadStatus.value = '正在取消上传…'
  if (!attempt.id) {
    if (attempt.retryController) {
      attempt.cancelled = true
      attempt.retryController.abort()
      uploadOpen.value = false
    }
    return attempt.cancelled
  }
  attempt.cancelling = (async () => {
    try {
      // 先让服务端确认取消，再中止内容请求；重复取消是幂等的。
      const { upload } = await cancelReviewUpload(attempt.id)
      if (upload?.status !== 'cancelled') throw new Error('服务端未确认取消。')
      attempt.cancelled = true
      attempt.awaitingCancellation = false
      forgetUploadSession(attempt.id)
      attempt.controller.abort()
      attempt.retryController?.abort()
      uploadOpen.value = false
    } catch (error) {
      uploadError.value = readError(error, '取消上传失败，请重试。')
      try {
        const { upload } = await fetchReviewUpload(attempt.id)
        if (upload.review_task_id) {
          const { task } = await fetchReviewTask(upload.review_task_id)
          await registerReviewTask(task)
          attempt.queued = true
          attempt.awaitingCancellation = false
          attempt.controller.abort()
          attempt.retryController?.abort()
          forgetUploadSession(attempt.id)
          uploadOpen.value = false
          showUploadQueuedToast()
        } else if (upload.status === 'cancelled' || (upload.status === 'failed' && upload.error_code !== 'UPLOAD_CLIENT_DISCONNECTED')) {
          attempt.cancelled = true
          attempt.awaitingCancellation = false
          forgetUploadSession(attempt.id)
          attempt.controller.abort()
          attempt.retryController?.abort()
          if (upload.status === 'cancelled') uploadOpen.value = false
          else {
            uploadError.value = `上传失败：${upload.error_message || '请重新提交材料。'}`
            uploadOpen.value = true
          }
        }
      } catch (lookupError) {
        if (readErrorInfo(lookupError).status === 404) {
          attempt.cancelled = true
          attempt.awaitingCancellation = false
          forgetUploadSession(attempt.id)
          attempt.controller.abort()
          attempt.retryController?.abort()
          uploadError.value = '上传会话已不存在，请重新提交材料。'
          uploadOpen.value = true
        }
      }
      attempt.cancelRequested = false
      if (!attempt.cancelled && !attempt.queued) {
        uploadStatus.value = attempt.running && !attempt.awaitingCancellation
          ? '取消未确认，正在等待上传结果…'
          : '取消未确认，请重试取消上传。'
      }
    }
  })()
  await attempt.cancelling
  attempt.cancelling = null
  if (!attempt.running && (attempt.cancelled || attempt.queued) && uploadAttempt === attempt) {
    uploadAttempt = null
    reviewSubmitting.value = false
  }
  return attempt.cancelled || attempt.queued
}

async function viewTaskReport(task) {
  if (!task?.system_id || !task?.review_run_id) return
  activeNav.value = 'system'
  activeTab.value = 'report'
  await selectSystem(task.system_id)
  await selectRun(task.review_run_id)
}

async function resubmitTask(task) {
  // 任务上冻结的 requested_domain 是当时的意图，重提时带回来，避免用户重选域。
  const domain = task?.requested_review_domain || task?.requested_domain || ''
  if (task?.task_type === 'new_full') {
    openUpload('new', domain, task?.requested_system_name || '')
    return
  }
  if (!task?.system_id) return
  activeNav.value = 'system'
  await selectSystem(task.system_id)
  openUpload(task.task_type === 'recheck' ? 'recheck' : 'full', domain)
}

let uploadRecoveryPromise = null

async function recoverUploadSession(cancelActive = false) {
  if (uploadRecoveryPromise) {
    await uploadRecoveryPromise
    if (!cancelActive) return
  }
  const saved = readUploadSession()
  if (!saved?.id || reviewSubmitting.value) return
  uploadRecoveryRequired.value = true
  uploadRecoveryPromise = restoreUploadSession(saved, cancelActive)
  try {
    await uploadRecoveryPromise
  } finally {
    uploadRecoveryPromise = null
    uploadRecoveryRequired.value = Boolean(readUploadSession()?.id)
  }
}

async function restoreUploadSession(saved, cancelActive) {
  let upload = null
  try {
    ({ upload } = await fetchReviewUpload(saved.id))
  } catch (error) {
    // 会话已不存在：清掉记录。其它错误（网络、服务未就绪）保留记录，下次进页面再试。
    if (readErrorInfo(error).status === 404) forgetUploadSession(saved.id)
    else showUploadRecoveryError(error)
    return
  }

  if (cancelActive && (ACTIVE_UPLOAD_STATUSES.includes(upload.status) || upload.error_code === 'UPLOAD_CLIENT_DISCONNECTED')) {
    try {
      ({ upload } = await cancelReviewUpload(saved.id))
    } catch (_error) {
      // 多半是已经入队：重新查一次，以服务端状态为准，只重试这一次，不循环。
      try {
        ({ upload } = await fetchReviewUpload(saved.id))
      } catch (_error2) {
        showUploadRecoveryError(_error2)
        return
      }
    }
  }

  const label = saved.fileName || upload.file_name || '材料'
  const retryAction = saved.mode ? {
    label: '重新提交',
    handler: () => { toast.value = null; resumeSavedUpload(saved) },
  } : null

  if (ACTIVE_UPLOAD_STATUSES.includes(upload.status)) {
    uploadError.value = cancelActive
      ? '上次上传尚未确认取消，请重试。'
      : '上次上传仍有未完成的会话。如果其他页面仍在上传，请等待；否则请取消上次上传后重新提交。'
    showToast({
      title: cancelActive ? '取消未确认' : '发现上次上传',
      message: `《${label}》${cancelActive ? '尚未确认取消。' : '仍有未完成的会话。'}如果其他页面仍在上传，请等待；否则可取消后重新提交。`,
      tone: 'warn',
      icon: Clock3,
      action: { label: '取消上次上传', handler: () => recoverUploadSession(true) },
    })
    return
  }

  if (upload.review_task_id) {
    try {
      const { task } = await fetchReviewTask(upload.review_task_id)
      if (task.status === 'succeeded' || task.status === 'failed') {
        // 页面关着的时候已经跑完：复用终态提示与“重新提交”入口。
        // 不放进活动任务列表，否则下一轮轮询会把它当成刚刚结束的任务再提示一次。
        await handleTaskTerminal(task)
      } else {
        await registerReviewTask(task)
        showToast({
          title: '已恢复上次上传',
          message: `《${label}》已进入审核队列，正在跟踪进度。`,
          tone: 'ok',
          icon: CircleCheck,
          action: { label: '查看任务', handler: () => { toast.value = null; handleNav('tasks') } },
        })
      }
      forgetUploadSession(saved.id)
    } catch (_error) {
      showToast({
        title: '材料已入队',
        message: `《${label}》的审核任务暂时查询失败，请重试查看。`,
        tone: 'warn',
        icon: Clock3,
        action: { label: '重试查看', handler: () => recoverUploadSession() },
      })
    }
    return
  }

  if (upload.status === 'failed') {
    forgetUploadSession(saved.id)
    uploadError.value = ''
    const interrupted = upload.error_code === 'UPLOAD_INTERRUPTED'
    showToast({
      title: interrupted ? '上次上传被中断' : '上次上传失败',
      message: `《${label}》：${upload.error_message || '请重新提交材料。'}`,
      tone: 'bad',
      icon: CircleX,
      action: retryAction,
    })
    return
  }

  if (upload.status === 'cancelled') {
    forgetUploadSession(saved.id)
    uploadError.value = ''
    showToast({
      title: '上次上传没有传完',
      message: `《${label}》已取消，请重新提交。`,
      tone: 'warn',
      icon: Clock3,
      action: retryAction,
    })
  }
}

function showUploadRecoveryError(error) {
  uploadError.value = readError(error, '上次上传状态查询失败，请稍后重试。')
  showToast({
    title: '上次上传状态查询失败',
    message: readError(error, '请稍后重试，上传记录已保留。'),
    tone: 'warn',
    icon: Clock3,
    action: { label: '重试查看', handler: () => recoverUploadSession() },
  })
}

// 恢复提示里的“重新提交”：先把系统选回来，复审才能取到最新基准；并把当时的审核类别带回去。
async function resumeSavedUpload(saved) {
  if (saved.mode === 'new' || !saved.systemId) {
    openUpload('new', saved.domain, saved.systemName || '')
    return
  }
  try {
    await selectSystem(saved.systemId)
  } catch (_error) {
    // 系统已不存在时仍按原类型打开弹窗，由提交时的校验给出提示。
  }
  openUpload(saved.mode, saved.domain)
}

async function handleTaskTerminal(task) {
  try {
    await applySystemsRefresh(task.system_id)
  } catch (error) {
    console.warn('refresh after task failed', error)
  }

  // 域切换以报告成功保存为准：任务失败只是保留切换意图，系统当前域仍是原来的。
  const switched = Boolean((task.review_domain_changed || task.domain_changed) && (task.requested_review_domain || task.requested_domain) && (task.previous_review_domain || task.previous_domain))

  if (task.status === 'succeeded') {
    const switchNote = switched ? `，审核类别已切换为 ${reviewDomainLabel(task.requested_review_domain || task.requested_domain)}` : ''
    showToast({
      title: '材料审核已完成',
      message: `${task.source_file_name} 审核完成${task.average_score ? `（得分 ${task.average_score} 分）` : ''}${switchNote}`,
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
    const switchNote = switched ? `（本次未切换审核类别，仍为 ${reviewDomainLabel(task.previous_review_domain || task.previous_domain)}）` : ''
    showToast({
      title: '材料审核未通过/失败',
      message: `${task.source_file_name}：${task.error_message || '任务执行失败'}${switchNote}`,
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

// 系统列表与审核任务互不依赖，首屏并行发起，避免串行等待。
onMounted(async () => {
  await Promise.all([loadSystems({ selectLatest: false }), startReviewTasks()])
  // 首屏数据就绪后再处理上次没走完的上传：注册任务会刷新活动任务列表，
  // 与首刷并行会互相覆盖。
  await recoverUploadSession()
})
</script>
