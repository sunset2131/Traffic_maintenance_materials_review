<template>
  <div class="relative flex h-dvh overflow-hidden bg-[color:var(--color-canvas)]">
    <SideNav
      :groups="navGroups"
      :active="activeNav"
      :open="navOpen"
      :collapsed="sidebarCollapsed"
      @select="handleNav"
      @close="navOpen = false"
      @toggle-collapse="toggleSidebarCollapsed"
      @go-home="handleNav('overview')"
    >
      <template #footer="{ collapsed }">
        <button
          type="button"
          class="nav-item mb-2 w-full text-left"
          :class="collapsed ? 'justify-center px-0' : ''"
          :data-active="activeNav === 'settings'"
          :aria-current="activeNav === 'settings' ? 'page' : undefined"
          :title="collapsed ? '系统设置' : undefined"
          @click="handleNav('settings')"
        >
          <Settings :size="17" class="shrink-0" />
          <span v-if="!collapsed">系统设置</span>
        </button>
        <div v-if="!collapsed" class="rounded-[var(--radius-card)] bg-[#f8f9fb] p-3">
          <p class="text-xs font-semibold text-[color:var(--color-ink-soft)]">多域预审工作台</p>
          <p class="mt-0.5 text-[0.68rem] leading-4 text-[color:var(--color-muted)]">上传 ZIP 并选择审核类别，自动识别系统、生成报告并归档轮次。</p>
        </div>
      </template>
    </SideNav>

    <div class="flex min-w-0 flex-1 flex-col overflow-hidden">
      <TopBar
        :breadcrumbs="breadcrumbs"
        :can-go-back="canGoBack"
        :loading="systemsLoading"
        :username="username"
        :account="account"
        @toggle-nav="navOpen = !navOpen"
        @go-back="goBack"
        @crumb-click="handleCrumbClick"
        @open-palette="paletteOpen = true"
        @upload="openUpload('new')"
        @refresh="refreshAll"
        @notify="showToast"
        @logout="emit('logout')"
      />

      <!-- 上传弹窗关闭后的状态条：进行中显示进度，待确认沿用弹窗内的琥珀色调与图标。 -->
      <div
        v-if="!uploadOpen && (reviewSubmitting || uploadConfirmation)"
        class="mx-4 mt-3 flex flex-col gap-2.5 rounded-[var(--radius-ctl)] border px-3.5 py-2.5 sm:flex-row sm:items-center sm:justify-between lg:mx-7"
        :class="uploadAwaitingConfirmation ? 'border-amber-200/80 bg-amber-50/70' : 'border-blue-200 bg-blue-50/70'"
        role="status"
      >
        <div class="flex min-w-0 items-start gap-2.5">
          <span
            class="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full"
            :class="uploadAwaitingConfirmation ? 'bg-amber-100 text-amber-700' : 'bg-blue-100 text-blue-700'"
          >
            <FileWarning v-if="uploadAwaitingConfirmation" :size="13" />
            <LoaderCircle v-else :size="13" class="animate-spin" />
          </span>
          <div class="min-w-0">
            <p class="truncate text-sm font-semibold" :class="uploadAwaitingConfirmation ? 'text-amber-900' : 'text-blue-900'">
              {{ uploadAwaitingConfirmation ? `${uploadConfirmation.fileName} · ${uploadConfirmation.canContinue ? '待确认' : '需重新上传'}` : `${uploadFileName} · ${uploadProgress}%` }}
            </p>
            <p v-if="uploadAwaitingConfirmation" class="text-xs leading-5 text-amber-800/80">
              含 {{ uploadConfirmation.legacyOfficeFiles.length }} 个旧版 Office 文件。{{ uploadConfirmation.canContinue ? '确认后才创建审核任务。' : '跳过后没有可预审的材料。' }}
            </p>
            <p v-else class="truncate text-xs text-blue-800/80">
              {{ uploadError || uploadStatus }}
            </p>
          </div>
        </div>
        <button type="button" class="btn h-8 w-full shrink-0 px-3 text-xs sm:w-auto" @click="uploadOpen = true">
          {{ uploadAwaitingConfirmation && uploadConfirmation.canContinue ? '去确认' : '查看上传' }}
        </button>
      </div>

      <main class="relative min-h-0 flex-1 overflow-x-hidden overflow-y-auto">
        <div
          class="mx-auto w-full max-w-[1600px] min-w-0 px-3 py-4 sm:px-4 sm:py-5 lg:px-7"
        >
        <Transition :name="transitionName" mode="out-in">
          <div
            :key="activeNav + (activeNav === 'system' ? `-${systemId || 'none'}` : '')"
            class="flex min-w-0 flex-col gap-5"
          >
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
                @drill-systems="drillToSystems"
                @quick-view="openQuickDrawer"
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
                :initial-preset="systemsPreset"
                @open-system="openSystem"
                @quick-view="openQuickDrawer"
                @open-rectification="openSystemRectification"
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
                @quick-view-system="openQuickDrawerByRef"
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

            <!-- 纳管工作量 -->
            <template v-else-if="activeNav === 'workload'">
              <div>
                <h1 class="text-xl font-bold tracking-tight text-[color:var(--color-ink)]">纳管工作量</h1>
                <p class="mt-1 text-sm text-[color:var(--color-muted)]">查看 OS 纳管与中间件纳管的维护工作汇总及预估工作量。</p>
              </div>
              <WorkloadView />
            </template>

            <SettingsView
              v-else-if="activeNav === 'settings'"
              :group-key="settingsGroup"
              @select-group="selectSettingsGroup"
              @dirty="settingsDirty = $event"
              @pending="settingsPending = $event"
            />

            <!-- 系统详情 -->
            <template v-else>
              <template v-if="selectedSystem">
                <SystemHeader
                  :system="selectedSystem"
                  :run="isAggregate ? null : selectedRun"
                  :runs="runs"
                  :aggregate="isAggregate"
                  :scope="reviewScope"
                  :summary="reviewSummary"
                  :busy="reviewSubmitting || forcePassSubmitting"
                  :save-alias="saveAlias"
                  @back="handleNav('systems')"
                  @manual-pass="beginForcePass"
                  @full-review="openUpload('full', uploadDomainForActions)"
                  @recheck="openUpload('recheck', uploadDomainForActions)"
                />

                <ReviewScopeBar
                  v-if="scopeBarVisible"
                  :scope="reviewScope"
                  :options="reviewScopeOptions"
                  :aggregate="isAggregate"
                  :round-label="singleRoundLabel"
                  :loading="reviewSummaryLoading"
                  @select="changeReviewScope"
                  @aggregate="showAggregate"
                />

                <p v-if="systemsError" class="card p-4 text-sm text-[color:var(--color-bad)]">{{ systemsError }}</p>

                <Transition name="fade-up">
                  <div v-if="forcePassConfirming" class="card border-amber-300/80 bg-amber-50/90 p-4">
                    <p class="text-sm font-semibold text-amber-900">确认将 {{ reviewDomainLabel(forcePassTarget?.domain) }} 人工确认为通过？</p>
                    <p class="mt-1 text-sm leading-6 text-amber-800/90">仅该材料域会追加一轮「人工确认通过」，检查项分数保留该域上一轮结果，并向已启用通知的负责人发送审核邮件。</p>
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
                  :rounds="visibleRuns"
                  :active-id="isAggregate ? null : runId"
                  :loading="runsLoading"
                  @select="openRound"
                />

                <div class="card overflow-hidden">
                  <div class="flex flex-wrap items-center justify-between gap-3 border-b border-[color:var(--color-hair)] px-4 py-2.5">
                    <nav class="flex min-w-0 flex-1 overflow-x-auto" aria-label="系统工作区">
                      <button
                        v-for="tab in tabs"
                        :key="tab.key"
                        type="button"
                        class="flex h-9 shrink-0 items-center gap-1.5 rounded-[var(--radius-ctl)] px-2.5 text-sm font-semibold transition-colors sm:px-3"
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
                    <!-- 报告导出是按轮次生成的：聚合视图没有可导出的单轮报告，先让用户选一轮 -->
                    <ReportMenu
                      v-if="activeTab === 'report'"
                      class="shrink-0"
                      :class="(isAggregate || !runId) && 'max-sm:hidden'"
                      :disabled="isAggregate || !runId"
                      :title="isAggregate ? '报告按轮次导出，请在「审核历史」里点选一轮后再下载' : ''"
                      :downloading="downloading"
                      :context-key="runId || ''"
                      @download="downloadReport"
                    />
                  </div>

                  <p v-if="downloadError" class="border-b border-[color:var(--color-hair)] bg-[color:var(--color-bad-soft)] px-4 py-2 text-sm text-[color:var(--color-bad)]">{{ downloadError }}</p>
                  <p v-if="reportError" class="border-b border-[color:var(--color-hair)] bg-[color:var(--color-bad-soft)] px-4 py-2 text-sm text-[color:var(--color-bad)]">{{ reportError }}</p>

                  <!-- 聚合视图有自己的骨架屏，这里的轮次报告骨架只在单轮模式下用 -->
                  <div v-if="reportLoading && !report && !isAggregate" class="space-y-3 p-3 sm:p-5">
                    <div v-for="n in 4" :key="n" class="loading-pulse h-16 rounded-[var(--radius-ctl)] bg-[#f1f3f6]" />
                  </div>
                  <Transition v-else name="fade-up" mode="out-in">
                    <div :key="`${activeTab}-${reviewMode}`" class="min-w-0 p-3 sm:p-5" :class="reportLoading && !isAggregate && 'opacity-60 transition-opacity'">
                      <AggregateReportView
                        v-if="activeTab === 'report' && isAggregate"
                        :scope="reviewScope"
                        :summary="reviewSummary"
                        :items="reviewItems"
                        :items-total="reviewItemsTotal"
                        :items-limit="reviewItemsLimit"
                        :items-status="reviewItemsStatus"
                        :items-loading="reviewItemsLoading"
                        :items-error="reviewItemsError"
                        :loading="reviewSummaryLoading"
                        :error="reviewSummaryError"
                        :page-index="reviewPageIndex"
                        :page-count="reviewPageCount"
                        :rounds="runs"
                        @open-item="openEvidence"
                        @open-fields="openFields"
                        @open-run="openRound"
                        @change-status="changeReviewItemStatus"
                        @change-page="changeReviewPage"
                        @refresh="ensureReviewLoaded"
                      />
                      <ReportView
                        v-else-if="activeTab === 'report'"
                        :report="report"
                        :run="selectedRun"
                        :run-id="runId"
                        :rounds="runs"
                        :system="selectedSystem"
                        :focus-item="reportFocusItem"
                        @open-item="openEvidence"
                        @open-fields="openFields"
                      />
                      <ExtractedView
                        v-else-if="activeTab === 'extracted'"
                        :system-id="systemId"
                        :run-id="isAggregate ? null : runId"
                        :review-domain="panelReviewDomain"
                        :review-domains="selectedSystem?.review_domains || []"
                        :rounds="runs"
                        :refresh-key="dataEpoch"
                      />
                      <MonitorCommandsView
                        v-else-if="activeTab === 'monitor'"
                        :system-id="systemId"
                        :run-id="isAggregate ? null : runId"
                        :review-domain="panelReviewDomain"
                        :rounds="runs"
                        :refresh-key="dataEpoch"
                      />
                      <!-- 整改项只存在于单轮报告里：聚合视图下先引导用户选一轮，避免看到空列表 -->
                      <template v-else-if="activeTab === 'rectification'">
                        <div v-if="isAggregate" class="rounded-[var(--radius-card)] border border-dashed border-slate-300/80 bg-white/60 p-10 text-center">
                          <p class="text-sm font-semibold text-[color:var(--color-ink)]">聚合视图不汇总整改项</p>
                          <p class="mx-auto mt-1 max-w-md text-sm text-[color:var(--color-muted)]">整改项按轮次生成。请在「审核历史」里点选一轮，查看该轮的整改清单。</p>
                        </div>
                        <RectificationView
                          v-else
                          :report="report"
                          :run-id="runId"
                          :can-recheck="canRecheckSelectedRun"
                          @open-item="openEvidence"
                          @open-fields="openFields"
                          @recheck="openUpload('recheck', uploadDomainForActions, selectedSystem?.display_name || selectedSystem?.system_name || '')"
                        />
                      </template>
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
                        :review-domain="panelReviewDomain"
                        :refresh-key="dataEpoch"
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
      :action="uploadChecklistAction"
      :source-domain="uploadChecklistSourceDomain"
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
      :confirmation="uploadConfirmation"
      :notice="uploadNotice"
      :initial-domain="uploadDomain"
      :initial-system-name="uploadSystemName"
      :initial-domain-action="uploadInitialDomainAction"
      :initial-source-domain="uploadInitialSourceDomain"
      @submit-file="handleUpload"
      @cancel-upload="cancelUpload"
      @cancel-previous="recoverUploadSession(true)"
      @confirm-upload="confirmUploadContinuation"
      @discard-upload="discardUploadConfirmation()"
    />

    <SystemQuickDrawer
      :open="quickDrawerOpen"
      :system="quickDrawerSystem"
      :systems="quickDrawerSystems"
      :suspended="Boolean(evidenceItem || fieldsItem || uploadOpen || uploadChecklistOpen || uploadTemplateOpen || paletteOpen)"
      @close="quickDrawerOpen = false"
      @select-system="quickDrawerSystemId = $event?.id ?? null"
      @open-detail="handleQuickDrawerOpenDetail"
      @open-item="openEvidence"
      @open-fields="openFields"
      @recheck="handleQuickDrawerRecheck"
    />

    <CommandPalette
      :open="paletteOpen"
      :systems="systems"
      @close="paletteOpen = false"
      @open-system="openSystem"
      @quick-view="openQuickDrawer"
      @navigate="handleNav"
      @action="handlePaletteAction"
    />

    <!-- 聚合视图的检查项来自各域最新轮次，证据要按该项自己所属的轮次查，不能借用当前选中的轮次 -->
    <EvidenceDrawer
      :open="Boolean(evidenceItem)"
      :run-id="evidenceRunId"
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
          class="glass-panel fixed inset-x-3 bottom-4 z-[95] flex max-w-none items-center gap-3.5 rounded-2xl border border-white/90 p-3.5 shadow-[var(--shadow-pop)] sm:inset-x-auto sm:right-6 sm:bottom-6 sm:max-w-md"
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
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  Boxes, LayoutDashboard, ListChecks, FileBarChart, ScanSearch,
  ListTodo, Users, SquareTerminal, CircleCheck, CircleX, ShieldCheck, X, Clock3, BookUser, Calculator, Settings, FileWarning, LoaderCircle,
} from 'lucide-vue-next'
import SideNav from './components/layout/SideNav.vue'
import TopBar from './components/layout/TopBar.vue'
import CommandPalette from './components/layout/CommandPalette.vue'
import OverviewView from './components/overview/OverviewView.vue'
import SystemsView from './components/systems/SystemsView.vue'
import SystemQuickDrawer from './components/systems/SystemQuickDrawer.vue'
import SystemHeader from './components/systems/SystemHeader.vue'
import ReviewScopeBar from './components/systems/ReviewScopeBar.vue'
import RoundStrip from './components/systems/RoundStrip.vue'
import AggregateReportView from './components/report/AggregateReportView.vue'
import ReportView from './components/views/ReportView.vue'
import MonitorCommandsView from './components/views/MonitorCommandsView.vue'
import RectificationView from './components/views/RectificationView.vue'
import ContactsView from './components/views/ContactsView.vue'
import MilestoneView from './components/views/MilestoneView.vue'
import TasksView from './components/views/TasksView.vue'
import AddressBookView from './components/views/AddressBookView.vue'
import WorkloadView from './components/views/WorkloadView.vue'
import UploadModal from './components/system/UploadModal.vue'
import UploadChecklistModal from './components/system/UploadChecklistModal.vue'
import MaterialTemplateModal from './components/system/MaterialTemplateModal.vue'
import ReportMenu from './components/report/ReportMenu.vue'
import EvidenceDrawer from './components/report/EvidenceDrawer.vue'
import FieldsModal from './components/report/FieldsModal.vue'
import { useSystems } from './composables/useSystems'
import { useSystemReview } from './composables/useSystemReview'
import { useReviewTasks } from './composables/useReviewTasks'
import { SETTINGS_GROUPS, settingsGroupKey } from './composables/useSettings'
import {
  downloadReviewRunPdf, downloadReviewRunXlsx, forcePassSystem,
  createReviewUpload, uploadReviewContent, fetchReviewUpload, cancelReviewUpload, confirmReviewUpload,
  fetchReviewTask, fetchAuthSessionWithTag,
} from './api'
import { DOMAIN_SCOPE_OPTIONS, readBlobError, readError, readErrorInfo, reviewDomainLabel, reviewDomainOf, taskDomainText, toneClass } from './lib/format'
import { isSettingsPath as isSettingsLocation, withBase } from './lib/basePath.js'
import { rememberUploadSession, readUploadSession, forgetUploadSession, normalizeUploadSessionTag } from './lib/uploadSession'
import { UPLOAD_SESSION_CHANGED_MESSAGE, isUploadSessionChanged, verifyUploadSessionForRecovery } from './lib/uploadRecovery'
import { requestAuthSessionRefresh } from './auth/authSession.js'

const props = defineProps({
  username: { type: String, default: '' },
  account: { type: String, default: '' },
  // 登录门禁核验过的本次登录上传标记。挂载时冻结为本工作台的合法标签：
  // 只作为同源上传接口的可选前置条件（X-Expected-Upload-Session），不参与认证。
  uploadSessionTag: { type: String, default: '' },
})
// 本工作台最初的合法标签，不属于任何全局/最新登录状态。所有 /review-uploads 请求
// 都带它作为前置条件；新工作台不会覆盖本工作台仍在处理的旧 attempt。
const workbenchUploadSessionTag = normalizeUploadSessionTag(props.uploadSessionTag)
const emit = defineEmits(['logout'])

// 提取台账引入了 vxe-table，体积较大；按需加载，避免拖慢首屏与其它页签。
const ExtractedView = defineAsyncComponent(() => import('./components/views/ExtractedView.vue'))
const SettingsView = defineAsyncComponent(() => import('./components/views/SettingsView.vue'))

const {
  systems, runs, report, systemId, runId,
  systemsLoading, runsLoading, reportLoading, systemsError, reportError,
  selectedSystem, selectedRun, loadSystems, selectSystem, selectSystemOnly, selectRun, loadRuns, loadReport,
  reportRunId,
  saveAlias: persistAlias, loadContacts, saveContacts, applySystemsRefresh,
} = useSystems()

// 详情页聚合视图的数据源（各域最新轮次汇总 + 检查项分页），与 useSystems 的历史单轮快照互不干扰。
const {
  scope: reviewScope, summary: reviewSummary,
  items: reviewItems, itemsTotal: reviewItemsTotal, itemsLimit: reviewItemsLimit,
  itemsStatus: reviewItemsStatus, itemsLoading: reviewItemsLoading, itemsError: reviewItemsError,
  summaryLoading: reviewSummaryLoading, summaryError: reviewSummaryError,
  pageIndex: reviewPageIndex, pageCount: reviewPageCount,
  setScope: setSystemReviewScope, syncScope: syncSystemReviewScope, setItemStatus: setSystemReviewItemStatus,
  goToPage: goToSystemReviewPage, reload: reloadSystemReview, clear: clearSystemReview,
} = useSystemReview()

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

const isSettingsPath = (path) => isSettingsLocation(path)
const readSettingsGroup = () => settingsGroupKey(new URLSearchParams(window.location.search).get('group'))
const activeNav = ref(isSettingsPath(window.location.pathname) ? 'settings' : 'overview')
const settingsGroup = ref(readSettingsGroup())
const settingsDirty = ref(false)
const settingsPending = ref(false)
let navigationIndex = window.history.state?.settingsNavigation?.index ?? 0
let navigationUrl = window.location.href
let restoringNavigation = false
const activeTab = ref('report')
// 详情页的两种看法：聚合看各域最新一轮（默认），单轮看轮次条里点中的那一轮。
const reviewMode = ref('aggregate')
const query = ref('')
const navOpen = ref(false)
const SIDEBAR_COLLAPSED_KEY = 'handover.sidebarCollapsed.v1'
const sidebarCollapsed = ref((() => {
  try { return window.localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === '1' } catch { return false }
})())
const paletteOpen = ref(false)
const systemsPreset = ref(null)
const quickDrawerOpen = ref(false)
const quickDrawerSystemId = ref(null)
const quickDrawerListIds = ref([])
const reportFocusItem = ref(null)
const lastNonSystemNav = ref('systems')
const lastNonSettingsNav = ref('overview')
let presetTokenSeq = 0

function toggleSidebarCollapsed() {
  sidebarCollapsed.value = !sidebarCollapsed.value
  try {
    window.localStorage.setItem(SIDEBAR_COLLAPSED_KEY, sidebarCollapsed.value ? '1' : '0')
  } catch {
    // 忽略隐私模式
  }
}
const uploadOpen = ref(false)
const uploadChecklistOpen = ref(false)
const uploadChecklistDomain = ref('')
// 自检弹窗的来因：新系统投递、新增材料域，或用目标域替换一个现有域。
const uploadChecklistAction = ref('')
const uploadChecklistSourceDomain = ref('')
const uploadTemplateOpen = ref(false)
const uploadMode = ref('new')
const uploadDomain = ref('')
const uploadSystemName = ref('')
// 恢复上传/重提失败任务时带回来的操作意图。
const uploadInitialDomainAction = ref('')
const uploadInitialSourceDomain = ref('')
// 终端任务完成后强制子视图重新取数；聚合视图下仅靠 systemId/runId/域可能不变。
const dataEpoch = ref(0)
const uploadError = ref('')
const uploadNotice = ref('')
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
// 待确认上传的确认/取消请求也随标签页卸载中止，避免旧会话的操作在新身份下继续落地。
let uploadActionController = new AbortController()
// 服务端暂存待确认的上传会话：ZIP 已落盘，等用户在「继续预审」与「修改后重新上传」之间选择。
// 确认/取消成功前 sessionStorage 记录一直保留，刷新后靠 GET 同一会话恢复清单。
const uploadConfirmation = ref(null)
// 弹窗关闭后状态条的待确认分支：与弹窗内的决定卡共用琥珀色和旧格式图标。
const uploadAwaitingConfirmation = computed(() => Boolean(uploadConfirmation.value) && !reviewSubmitting.value)
// 新增材料域（或新系统）提交前先自检：把待提交的内容暂存下来，确认后才真正开始上传。
let pendingSwitchUpload = null
const forcePassConfirming = ref(false)
const forcePassSubmitting = ref(false)
const forcePassError = ref('')
const forcePassTarget = ref(null)
const downloading = ref({ pdf: false, xlsx: false })
const downloadError = ref('')
const contactItems = ref([])
const contactsLoading = ref(false)
let contactsRequest = 0
let contactsController = null
let contactsLoadedSystemId = null
const evidenceItem = ref(null)
const fieldsItem = ref(null)
const toast = ref(null)
let toastTimer = null
let workbenchUnmounted = false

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
      { key: 'workload', label: '纳管工作量', icon: Calculator },
    ],
  },
  {
    label: '当前系统',
    items: [
      { key: 'system', label: '系统详情', icon: FileBarChart, disabled: !systemId.value },
    ],
  },
])

const quickDrawerSystem = computed(() => (
  systems.value.find((item) => item.id === quickDrawerSystemId.value) || null
))

const quickDrawerSystems = computed(() => {
  if (!quickDrawerListIds.value.length) return systems.value
  const map = new Map(systems.value.map((item) => [item.id, item]))
  const resolved = quickDrawerListIds.value.map((id) => map.get(id)).filter(Boolean)
  return resolved.length ? resolved : systems.value
})

const NAV_LABELS = {
  overview: '概览',
  systems: '系统登记簿',
  milestones: '交维总进度',
  tasks: '审核任务',
  contacts_book: '负责人列表',
  workload: '纳管工作量',
  settings: '系统设置',
}

const canGoBack = computed(() => activeNav.value === 'system' || activeNav.value === 'settings')

const breadcrumbs = computed(() => {
  if (activeNav.value === 'overview') {
    return [{ label: '工作台' }, { label: '概览' }]
  }
  if (activeNav.value === 'system') {
    const sysName = selectedSystem.value?.display_name || selectedSystem.value?.system_name || '系统详情'
    const tabLabel = tabs.find((t) => t.key === activeTab.value)?.label || '审核报告'
    return [
      { label: '系统登记簿', nav: 'systems', clickable: true },
      { label: sysName, action: 'reset-report', clickable: activeTab.value !== 'report' },
      { label: tabLabel },
    ]
  }
  if (activeNav.value === 'settings') {
    return [
      { label: '工作台', nav: 'overview', clickable: true },
      { label: '系统设置' },
      { label: SETTINGS_GROUPS[settingsGroup.value] || settingsGroup.value },
    ]
  }
  return [
    { label: '工作台', nav: 'overview', clickable: true },
    { label: NAV_LABELS[activeNav.value] || '工作台' },
  ]
})

function goBack() {
  if (activeNav.value === 'system') {
    handleNav(lastNonSystemNav.value || 'systems')
    return
  }
  if (activeNav.value === 'settings') {
    handleNav(lastNonSettingsNav.value || 'overview')
  }
}

function handleCrumbClick(crumb) {
  if (crumb?.nav) {
    handleNav(crumb.nav)
    return
  }
  if (crumb?.action === 'reset-report') {
    activeTab.value = 'report'
  }
}

function handlePaletteAction(action) {
  if (action === 'upload') openUpload('new')
  else if (action === 'templates') uploadTemplateOpen.value = true
  else if (action === 'refresh') refreshAll()
}

function drillToSystems(preset = {}) {
  systemsPreset.value = { ...preset, token: ++presetTokenSeq }
  handleNav('systems')
}

function openQuickDrawer(system, list = null) {
  if (!system?.id) return
  quickDrawerSystemId.value = system.id
  quickDrawerListIds.value = Array.isArray(list) ? list.map((item) => item.id).filter(Boolean) : []
  quickDrawerOpen.value = true
}

function openQuickDrawerByRef(systemRef) {
  if (!systemRef) return
  // 有明确 system id 时只按 id 严格匹配，避免同名系统串台。
  if (systemRef.id !== undefined && systemRef.id !== null) {
    const byId = systems.value.find((item) => item.id === systemRef.id)
    if (byId) openQuickDrawer(byId, systems.value)
    else openSystem({ id: systemRef.id })
    return
  }
  const matches = systems.value.filter((item) => (
    (systemRef.system_name && item.system_name === systemRef.system_name)
    || (systemRef.name && (item.display_name === systemRef.name || item.system_name === systemRef.name))
  ))
  if (matches.length === 1) {
    openQuickDrawer(matches[0], systems.value)
  }
}

// 仅在各材料域「当前最新一轮」里挑未通过轮次，避免打开已被后续通过轮次覆盖的历史失败轮次。
function latestFailedRunOfCurrentSystem() {
  const byId = new Map(runs.value.map((run) => [run.id, run]))
  const latestByDomain = new Map()
  const mappedDomains = new Set()
  const mapped = selectedSystem.value?.latest_runs_by_domain
  if (mapped && typeof mapped === 'object') {
    for (const [domain, runIdValue] of Object.entries(mapped)) {
      const resolved = byId.get(runIdValue)
      if (resolved) {
        const key = reviewDomainOf(domain)
        latestByDomain.set(key, resolved)
        mappedDomains.add(key)
      }
    }
  }
  for (const run of runs.value) {
    const domain = reviewDomainOf(run.review_domain || run.domain) || '__default__'
    if (mappedDomains.has(domain)) continue
    const prev = latestByDomain.get(domain)
    if (!prev || (run.run_no || 0) > (prev.run_no || 0)) {
      latestByDomain.set(domain, run)
    }
  }
  return [...latestByDomain.values()]
    .filter((run) => run.status === 'failed')
    .sort((a, b) => (b.run_no || 0) - (a.run_no || 0))[0] || null
}

async function handleQuickDrawerOpenDetail({ system, runId: targetRunId = null, tab = 'report' }) {
  if (!system?.id) return
  quickDrawerOpen.value = false
  if (!navigateTo('system')) return
  await selectSystem(system.id)
  if (systemId.value !== system.id) return
  if (targetRunId) {
    reviewMode.value = 'single'
    await selectRun(targetRunId)
    await alignScopeToRun(targetRunId)
  } else if (tab === 'rectification') {
    const failedRun = latestFailedRunOfCurrentSystem()
    if (failedRun) {
      reviewMode.value = 'single'
      await selectRun(failedRun.id)
      await alignScopeToRun(failedRun.id)
    }
  }
  activeTab.value = tab || 'report'
  // 抽屉只打开报告/整改页：汇总视图补汇总与检查项，单轮则由 selectRun 取报告。
  if (reviewMode.value === 'single') await ensureSelectedReport()
  else await ensureReviewLoaded()
}

async function handleQuickDrawerRecheck({ system, domain }) {
  if (!system?.id) return
  quickDrawerOpen.value = false
  if (systemId.value !== system.id || !selectedSystem.value) {
    // 复审只要系统对象与各域最新轮次，不为此预取详情。
    selectSystemOnly(system.id)
  }
  openUpload('recheck', domain || '', system.display_name || system.system_name || '')
}

async function openSystemRectification(system) {
  if (!system?.id) return
  if (!navigateTo('system')) return
  await selectSystem(system.id)
  if (systemId.value !== system.id) return
  const failedRun = latestFailedRunOfCurrentSystem()
  if (failedRun) {
    reviewMode.value = 'single'
    await selectRun(failedRun.id)
    await alignScopeToRun(failedRun.id)
  } else {
    await ensureReviewLoaded()
  }
  activeTab.value = 'rectification'
}

const transitionName = computed(() => (activeNav.value === 'overview' ? 'fade-l' : 'fade-r'))

const rectificationCount = computed(() => {
  const value = report.value
  if (!value) return 0
  if (Array.isArray(value.rectification_items)) return value.rectification_items.length
  return (value.check_results || []).filter((item) => (item.pass ?? item.passed) !== true).length
})

// 范围选择只列该系统实际存在的材料域（外加「全部域」），避免切到没有轮次的范围。
// 只有一个材料域时不列「全部域」：那时汇总与单轮结果相同，多给一个选项只会让人以为还有别的域。
// 一个域都还没有（没有轮次）时返回空：没有范围可谈，页面按单轮那套展示。
const reviewScopeOptions = computed(() => {
  const present = selectedSystem.value?.review_domains
  if (!Array.isArray(present) || !present.length) return []
  if (present.length === 1) return DOMAIN_SCOPE_OPTIONS.filter((option) => option.value === present[0])
  return DOMAIN_SCOPE_OPTIONS.filter((option) => option.value === 'all' || present.includes(option.value))
})

// 只有并存多个材料域时才有「汇总」这回事：汇总按各域最新轮次计算，
// 单域系统里汇总就是那一轮本身，所以那种系统直接按单轮展示（与多域改造前的用法一致）。
const canAggregate = computed(() => reviewScopeOptions.value.length > 1)
// 汇总是「全部域」独有的看法：范围落到具体材料域后和单域系统一样，直接看该域最新一轮。
const isAggregate = computed(() => canAggregate.value
  && reviewScope.value === 'all'
  && reviewMode.value === 'aggregate')

// 审核历史跟随查看范围：范围是具体材料域时只列该域的轮次，与「看该域最新一轮」保持一致。
const visibleRuns = computed(() => (reviewScope.value === 'all'
  ? runs.value
  : runs.value.filter((run) => (run.review_domain || run.domain) === reviewScope.value)))

// 单域系统整条范围栏都不显示：没有范围可切，也没有汇总可回。
// 多域系统在单轮快照下必须保留这一条，它是回到「全部域汇总」的唯一入口。
const scopeBarVisible = computed(() => runs.value.length > 0 && canAggregate.value)

// 人工确认通过只针对一个具体材料域（后端不接受 all），所以范围要是具体域才允许操作。
const scopedDomain = computed(() => isAggregate.value
  ? (reviewScope.value && reviewScope.value !== 'all' ? reviewScope.value : '')
  : selectedRun.value?.review_domain || selectedRun.value?.domain || '')
const singleRoundLabel = computed(() => (selectedRun.value
  ? `第 ${selectedRun.value.run_no} 轮 · ${reviewDomainLabel(selectedRun.value.review_domain || selectedRun.value.domain)}`
  : ''))
// 复审/重审要指定目标域：单轮模式用该轮自身的域，聚合模式用当前查看范围。
const uploadDomainForActions = computed(() => (isAggregate.value
  ? scopedDomain.value
  : selectedRun.value?.review_domain || selectedRun.value?.domain || ''))
// 提取/监控/进度按轮次或按域取数：单轮模式传 run_id 并锁定该轮所属域，聚合模式按范围选择合并展示。
const panelReviewDomain = computed(() => (isAggregate.value
  ? reviewScope.value
  : selectedRun.value?.review_domain || selectedRun.value?.domain || 'all'))

// 某材料域的历史最新一轮：优先用后端给的域→最新轮次映射，缺失时按全局轮次号取该域最大的一轮。
function domainLatestRunId(domain) {
  if (!domain || domain === 'all') return null
  const mapped = selectedSystem.value?.latest_runs_by_domain?.[domain]
  if (mapped) return mapped
  const latest = runs.value
    .filter((run) => (run.review_domain || run.domain) === domain)
    .reduce((best, run) => ((run.run_no || 0) > (best?.run_no || 0) ? run : best), null)
  return latest?.id || null
}

// 整改清单的「发起本轮复审」与 SystemHeader 口径保持一致：仅当查看的是该材料域最新一轮且未通过、无进行中操作时可用。
const selectedRunIsDomainLatest = computed(() => {
  const run = selectedRun.value
  if (!run || isAggregate.value) return false
  const domain = run.review_domain || run.domain
  const latestId = (domain ? domainLatestRunId(domain) : null) || selectedSystem.value?.latest_run_id
  return Boolean(latestId) && run.id === latestId
})

const canRecheckSelectedRun = computed(() => Boolean(
  selectedRun.value
  && !isAggregate.value
  && selectedRunIsDomainLatest.value
  && selectedRun.value.status === 'failed'
  && rectificationCount.value > 0
  && !reviewSubmitting.value
  && !forcePassSubmitting.value,
))

// 对齐范围取值：只有「全部域」有汇总要拉；具体材料域的范围和单域系统一样看单轮，不请求汇总与检查项。
function applyScope(value) {
  if (!systemId.value || !value) return Promise.resolve(null)
  if (value === 'all' && canAggregate.value) return setSystemReviewScope(systemId.value, value)
  syncSystemReviewScope(value)
  return Promise.resolve(null)
}

function ensureReviewLoaded() {
  if (!systemId.value) return Promise.resolve(null)
  const values = reviewScopeOptions.value.map((option) => option.value)
  // 范围必须在可选集合里：域被移除时多域系统回到「全部域」，单域系统锁定到那一个域（人工确认按域进行）。
  if (values.length && !values.includes(reviewScope.value)) {
    return changeReviewScope(values.includes('all') ? 'all' : values[0])
  }
  // 只有汇总视图需要 review-summary / review-items；具体域范围的数据来自 useSystems 选中的那一轮。
  if (!isAggregate.value) return Promise.resolve(null)
  return reloadSystemReview(systemId.value)
}

// 换范围：限定到具体材料域时没有汇总页，直接打开该域历史最新一轮（与单域系统用法一致）。
function changeReviewScope(value) {
  if (!systemId.value || !value) return Promise.resolve(null)
  if (value === 'all') {
    reviewMode.value = 'aggregate'
    // 取值可能已经是 all（从单轮快照回到汇总），setScope 会因未变化而跳过请求，这里显式刷新一次。
    if (reviewScope.value === 'all') return ensureReviewLoaded()
    return applyScope('all')
  }
  reviewMode.value = 'single'
  const latest = domainLatestRunId(value)
  return Promise.resolve(applyScope(value)).then(() => (latest ? selectRun(latest) : null))
}

function changeReviewItemStatus(value) {
  return setSystemReviewItemStatus(systemId.value, value)
}

function changeReviewPage(index) {
  return goToSystemReviewPage(systemId.value, index)
}

// 「回到全部域汇总」：范围也要一并回到 all，否则单域范围下没有汇总可回。
function showAggregate() {
  return changeReviewScope('all')
}

// 深链到某一轮（里程碑、任务列表）时，轮次条按查看范围过滤：目标轮属于别的材料域就把范围一并切过去，
// 否则那一轮在「审核历史」里看不到。只对齐取值范围，不抢走刚选中的这一轮。
function alignScopeToRun(id) {
  if (reviewScope.value === 'all') return Promise.resolve(null)
  const run = runs.value.find((item) => item.id === id)
  const domain = run?.review_domain || run?.domain || ''
  if (!domain || domain === reviewScope.value) return Promise.resolve(null)
  reviewMode.value = 'single'
  return applyScope(domain)
}

// 轮次条点选 / 聚合面板点某域：切到那一轮的单轮快照。
function openRound(id) {
  reviewMode.value = 'single'
  return selectRun(id)
}

// ---- 详情页按需加载 ----
// 概览、设置、登记簿只看 GET /systems；历史、单轮报告、汇总和检查项只在真正进入详情时取。

// 单轮视图才需要报告；聚合视图只读汇总和检查项，不预取任何一轮的完整报告。
async function ensureSelectedReport() {
  if (isAggregate.value || !runId.value) return null
  if (reportRunId.value === runId.value) return null
  return loadReport(runId.value)
}

// 进入系统详情：历史 + 当前视图所需数据（聚合=汇总/检查项，单轮=该轮报告）。
async function ensureSystemView(targetId = null) {
  const id = targetId ?? systemId.value
  if (!id) return
  await selectSystem(id)
  if (systemId.value !== id) return
  await ensureReviewLoaded()
  await ensureSelectedReport()
}

function allowSettingsNavigation() {
  return !settingsPending.value && (!settingsDirty.value || window.confirm('此分组有未保存的修改。要放弃草稿并离开吗？'))
}

function beforeSettingsUnload(event) {
  event.preventDefault()
  event.returnValue = ''
}

watch(() => activeNav.value === 'settings' && (settingsDirty.value || settingsPending.value), (blocked) => {
  if (blocked) window.addEventListener('beforeunload', beforeSettingsUnload)
  else window.removeEventListener('beforeunload', beforeSettingsUnload)
}, { flush: 'sync' })

function writeNavigation(url, nav, replace = false) {
  if (!replace) navigationIndex += 1
  const state = { ...window.history.state, settingsNavigation: { index: navigationIndex, nav } }
  if (replace) window.history.replaceState(state, '', url)
  else window.history.pushState(state, '', url)
  navigationUrl = window.location.href
}

function settingsUrl(group, url = new URL(withBase('/settings'), window.location.origin)) {
  if (group === 'review_ai') url.searchParams.delete('group')
  else url.searchParams.set('group', group)
  return url
}

function selectSettingsGroup(group) {
  if (restoringNavigation || group === settingsGroup.value || !allowSettingsNavigation()) return
  writeNavigation(settingsUrl(group, new URL(navigationUrl)), 'settings')
  settingsDirty.value = false
  settingsGroup.value = group
}

function handleLocationChange(event) {
  const entry = event.state?.settingsNavigation
  if (restoringNavigation && entry?.index === navigationIndex && window.location.href === navigationUrl) {
    restoringNavigation = false
    return
  }
  const inSettings = activeNav.value === 'settings'
  const nextInSettings = isSettingsPath(window.location.pathname)
  const nextGroup = readSettingsGroup()
  if (inSettings && (!nextInSettings || nextGroup !== settingsGroup.value) && !allowSettingsNavigation()) {
    if (entry && entry.index !== navigationIndex) {
      restoringNavigation = true
      window.history.go(navigationIndex - entry.index)
    } else {
      window.history.pushState({ settingsNavigation: { index: navigationIndex, nav: 'settings' } }, '', navigationUrl)
    }
    return
  }
  restoringNavigation = false
  navigationIndex = entry?.index ?? 0
  navigationUrl = window.location.href
  if (!inSettings && !nextInSettings && !entry) return
  if (inSettings !== nextInSettings || (inSettings && nextGroup !== settingsGroup.value)) settingsDirty.value = false
  const targetNav = nextInSettings ? 'settings' : entry?.nav || 'overview'
  activeNav.value = targetNav === 'system' || Object.hasOwn(NAV_LABELS, targetNav) ? targetNav : 'overview'
  if (nextInSettings) settingsGroup.value = nextGroup
}

function navigateTo(key) {
  if (restoringNavigation) return false
  const previous = activeNav.value
  if (previous !== key && previous !== 'system' && key === 'system') {
    lastNonSystemNav.value = previous === 'settings' ? 'systems' : previous
  }
  if (previous !== key && previous !== 'settings' && key === 'settings') {
    lastNonSettingsNav.value = previous
  }
  if (previous !== key && (previous === 'settings' || key === 'settings')) {
    if (previous === 'settings' && !allowSettingsNavigation()) return false
    writeNavigation(navigationUrl, previous, true)
    const url = key === 'settings' ? settingsUrl(settingsGroup.value) : withBase('/')
    writeNavigation(url, key)
    settingsDirty.value = false
  }
  navOpen.value = false
  activeNav.value = key
  return true
}

function handleNav(key) {
  if (!navigateTo(key)) return
  if (key === 'system') {
    activeTab.value = 'report'
    reviewMode.value = 'aggregate'
    clearSystemReview()
    void ensureSystemView()
  }
}

function openSystem(system) {
  if (!system?.id) return
  if (!navigateTo('system')) return
  activeTab.value = 'report'
  reviewMode.value = 'aggregate'
  // 从列表再次点进同一系统时也回到「全部域汇总」，避免停在上一次的单域范围。
  clearSystemReview()
  void ensureSystemView(system.id)
}

function openTab(key) {
  activeTab.value = key
  // 负责人按需加载：只有真的打开该页签才请求。
  if (key === 'contacts') loadContactsTab()
  else if (key === 'report') {
    // 从整改/空态回到报告时，聚合汇总可能还没取过（例如从整改入口直接进入）。
    if (isAggregate.value && !reviewSummary.value) void ensureReviewLoaded()
    else if (!isAggregate.value) void ensureSelectedReport()
  }
}

// 里程碑事件 → 打开对应轮次的审核报告。
async function openMilestoneRun(event) {
  if (!event?.review_run_id) return
  const targetSystemId = event.system?.id ?? event.system_id ?? systemId.value
  if (!targetSystemId) return
  if (!navigateTo('system')) return
  activeTab.value = 'report'
  await selectSystem(targetSystemId)
  if (systemId.value !== targetSystemId) return
  // 换系统会重置聚合状态，所以模式放在 selectSystem 之后设置。
  reviewMode.value = 'single'
  await selectRun(event.review_run_id)
  await alignScopeToRun(event.review_run_id)
  if (event.focusItemName) {
    reportFocusItem.value = { name: event.focusItemName, token: Date.now() }
  }
}

function openEvidence(item) {
  evidenceItem.value = item
}

const evidenceRunId = computed(() => evidenceItem.value?.run_id || runId.value)

function openFields(item) {
  fieldsItem.value = item
}

async function refreshAll() {
  const onSystemPage = activeNav.value === 'system'
  await Promise.all([loadSystems({ withDetail: onSystemPage }), refreshTaskLists()])
  if (onSystemPage) {
    await ensureReviewLoaded()
    await ensureSelectedReport()
    if (activeTab.value === 'contacts') await loadContactsTab()
  }
  await recoverUploadSession()
}

async function refreshTaskLists() {
  await Promise.all([refreshActiveReviewTasks(true), refreshRecentReviewTasks()])
}

async function loadContactsTab() {
  const targetId = systemId.value
  if (!targetId) return
  const request = ++contactsRequest
  contactsController?.abort()
  const controller = new AbortController()
  contactsController = controller
  contactsLoadedSystemId = null
  contactsLoading.value = true
  try {
    const items = await loadContacts(targetId, controller.signal)
    if (request !== contactsRequest || controller.signal.aborted || systemId.value !== targetId) return
    contactItems.value = items
    contactsLoadedSystemId = targetId
  } catch (error) {
    if (request !== contactsRequest || controller.signal.aborted || systemId.value !== targetId) return
    systemsError.value = readError(error, '负责人加载失败。')
  } finally {
    if (request === contactsRequest) contactsLoading.value = false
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
  const targetId = systemId.value
  if (!targetId || contactsLoadedSystemId !== targetId || contactsLoading.value) {
    throw new Error('负责人尚未加载完成，请刷新后重试。')
  }
  const request = ++contactsRequest
  contactsLoading.value = true
  try {
    const items = await saveContacts(targetId, contacts)
    if (request !== contactsRequest || systemId.value !== targetId) return
    contactItems.value = items
  } catch (error) {
    if (request !== contactsRequest || systemId.value !== targetId) return
    throw new Error(readError(error, '负责人保存失败。'))
  } finally {
    if (request === contactsRequest) contactsLoading.value = false
  }
}

// 新系统不传：材料与类别不匹配是最常见的失败原因，宁可让用户重新确认一次审核类别。
// options.action / options.sourceDomain 用于恢复上次上传或重提失败任务时带回操作意图。
function openUpload(mode, domain = '', name = '', options = {}) {
  if (reviewSubmitting.value || uploadConfirmation.value) {
    uploadOpen.value = true
    return
  }
  uploadDomain.value = domain || ''
  uploadSystemName.value = name
  uploadInitialDomainAction.value = options.action || ''
  uploadInitialSourceDomain.value = options.sourceDomain || ''
  // 投递新系统材料前先让用户确认材料自检项，确认后才打开投递窗口。
  // 此时还没选审核类别，自检弹窗走通用文案。
  if (mode === 'new') {
    uploadInitialDomainAction.value = ''
    uploadInitialSourceDomain.value = ''
    uploadChecklistDomain.value = ''
    uploadChecklistAction.value = ''
    uploadChecklistSourceDomain.value = ''
    uploadChecklistOpen.value = true
    return
  }
  startUpload(mode)
}

function startUpload(mode) {
  uploadMode.value = mode
  if (mode === 'new') {
    uploadInitialDomainAction.value = ''
    uploadInitialSourceDomain.value = ''
  }
  uploadError.value = ''
  uploadNotice.value = ''
  uploadProgress.value = 0
  uploadedBytes.value = 0
  uploadStatus.value = ''
  uploadSystem.value = mode === 'new' ? null : selectedSystem.value
  uploadFileName.value = ''
  uploadFileSize.value = 0
  uploadOpen.value = true
}

// 确认自检：新系统进入投递窗口；新增或切换材料域则把刚才拦下的提交按原样发出去。
function confirmUploadChecklist() {
  const pending = pendingSwitchUpload
  pendingSwitchUpload = null
  uploadChecklistOpen.value = false
  uploadChecklistDomain.value = ''
  uploadChecklistAction.value = ''
  uploadChecklistSourceDomain.value = ''
  if (pending) {
    startUploadRequest(pending)
    return
  }
  startUpload('new')
}

// 自检弹窗以任何方式关掉（再检查一下 / 遮罩 / Esc）都丢弃待确认的那次提交，
// 上传弹窗里的文件、负责人和域都不动，用户可以改完再提交一次。
watch(uploadChecklistOpen, (open) => {
  if (open) return
  pendingSwitchUpload = null
  uploadChecklistDomain.value = ''
  uploadChecklistAction.value = ''
  uploadChecklistSourceDomain.value = ''
})

// 上传会话的生命周期状态：这些状态下服务端还没有审核任务，可以被取消。
const ACTIVE_UPLOAD_STATUSES = ['created', 'uploading', 'validating']
// 服务端在“还没开始接收/还没入队”阶段拒绝的两种繁忙：可按 Retry-After 自动重试一次。
const ADMISSION_CODES = new Set(['UPLOAD_BUSY', 'REVIEW_QUEUE_FULL'])
// 基准过期：创建会话时是复审基准，入队时会话已被冻结的轮次基准；刷新到该域最新轮次后才能重提。
const STALE_BASIS_CODES = new Set(['REVIEW_RECHECK_BASIS_STALE', 'REVIEW_BASE_RUN_STALE'])
// 该材料域已有轮次但没带基准：刷新后按该域最新轮次补上基准（不会误判成新增材料域）。
const BASIS_REQUIRED_CODES = new Set(['REVIEW_BASE_RUN_REQUIRED'])
// 基准属于其他材料域：材料与基准不匹配，必须由用户重新选择，不能自动重传。
const BASIS_DOMAIN_CODES = new Set(['REVIEW_BASE_RUN_DOMAIN_MISMATCH'])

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

// 审核基准必须是**所选材料域**自己的最新轮次：用全局最近一轮会被服务端判为跨域基准；
// 该域还没有轮次（新增材料域）时返回 null，提交时就不带 base_run_id。
function domainBasisRunId(system, domain) {
  if (!system || !domain) return null
  return system.latest_runs_by_domain?.[domain] ?? null
}

// 基准过期说明该材料域已经有更新的一轮：刷新系统与轮次，让下一次提交带上该域新的基准
// （同时更新页面上的轮次条、域集合与聚合汇总）。
async function refreshLatestBasis(id, domain) {
  if (!id) return null
  await loadRuns(id)
  const system = systems.value.find((item) => item.id === id) || null
  if (uploadSystem.value?.id === id && system) uploadSystem.value = system
  if (domain) return system?.latest_runs_by_domain?.[domain] ?? null
  return system?.latest_run_id ?? null
}

// 内容 PUT 的 429 重发前先按 attempt 冻结的标签核验会话，并确认会话还能写。
// UPLOAD_BUSY 由请求准入中间件拒绝，会话仍是 created，可以重发；
// 入队阶段才发现的队列已满会把会话标记为 failed，重发等于白传一次整包，只能让用户稍后手动重试。
// 换人时只停本地并抛出取消，不查询旧上传；核验临时失败时不重发，也不清记录。
async function canResendContent(attempt) {
  const owned = await verifyUploadAttemptOwnership(attempt)
  if (!owned.ok) {
    if (owned.stopped) throw cancelledError()
    if (owned.drop) {
      abandonUploadAttempt(attempt, owned.message)
      throw cancelledError()
    }
    return false
  }
  try {
    const { upload } = await fetchReviewUpload(attempt.id, attempt.controller.signal, attempt.sessionTag)
    return upload.status === 'created'
  } catch (error) {
    if (isUploadSessionChanged(error)) {
      requestAuthSessionRefresh()
      abandonUploadAttempt(attempt)
      throw cancelledError()
    }
    return false
  }
}

// 新增或切换材料域前的自检：目标域没有历史可参照，类别选错是最常见的失败原因；
// 切换还会删除源域，所以要在上传前再次确认后果。更新已有域不需要再确认。
function uploadChecklistActionFor({ mode, domain, system, domainAction }) {
  if (mode !== 'full' || !domain) return ''
  if (domainAction === 'switch_domain') return 'switch_domain'
  if (domainAction === 'add_domain') return 'add_domain'
  if (domainAction === 'update_domain') return ''
  // 旧调用没有显式 action 时，按目标域是否已有轮次判断。
  return domainBasisRunId(system, domain) ? '' : 'add_domain'
}

async function handleUpload(payload) {
  if (reviewSubmitting.value || uploadPreparing.value || uploadChecklistOpen.value) return
  const checklistAction = uploadChecklistActionFor(payload)
  if (checklistAction) {
    pendingSwitchUpload = payload
    uploadChecklistDomain.value = payload.domain
    uploadChecklistAction.value = checklistAction
    uploadChecklistSourceDomain.value = checklistAction === 'switch_domain' ? payload.sourceDomain : ''
    uploadChecklistOpen.value = true
    return
  }
  await startUploadRequest(payload)
}

async function startUploadRequest({ file, mode, contacts, domain, system, systemName, domainAction = '', sourceDomain = '' }) {
  if (reviewSubmitting.value || uploadPreparing.value) return
  uploadNotice.value = ''
  const targetSystem = mode === 'new' ? null : system || uploadSystem.value || selectedSystem.value
  const targetSystemId = targetSystem?.id || null
  const requestedDomain = String(domain || '')
  // 基准按所选材料域取：更新已有域用目标域最新轮次；新增/切换不带目标基准。
  const domainBase = domainBasisRunId(targetSystem, requestedDomain)
  // 旧调用没有显式 action 时按目标域是否有轮次推断；新弹窗始终显式给出。
  let requestedAction = mode === 'full' ? String(domainAction || '') : ''
  if (mode === 'full' && !requestedAction) requestedAction = domainBase ? 'update_domain' : 'add_domain'
  const requestedSource = requestedAction === 'switch_domain' ? String(sourceDomain || '') : ''
  let targetBaseRunId = null
  if (mode === 'recheck') targetBaseRunId = domainBase || targetSystem?.latest_run_id || null
  else if (requestedAction === 'update_domain') targetBaseRunId = domainBase
  let sourceBaseRunId = requestedAction === 'switch_domain' ? domainBasisRunId(targetSystem, requestedSource) : null
  if (targetSystem) uploadSystem.value = targetSystem
  uploadPreparing.value = true
  try {
    const savedBeforeUpload = readUploadSession(workbenchUploadSessionTag)
    if (savedBeforeUpload?.id) {
      await recoverUploadSession()
    }
    if (uploadConfirmation.value) return
    if (readUploadSession(workbenchUploadSessionTag)?.id) {
      uploadError.value = '上次上传尚未结束或状态未确认，请先处理上次上传，再提交材料。'
      return
    }
  } finally {
    uploadPreparing.value = false
  }
  if (mode !== 'new' && !targetSystemId) {
    uploadError.value = '请先选择要提交的系统。'
    return
  }
  if (mode === 'full') {
    if (!requestedDomain) {
      uploadError.value = '请先选择本次材料对应的审核类别。'
      return
    }
    if (!['update_domain', 'add_domain', 'switch_domain'].includes(requestedAction)) {
      uploadError.value = '请选择本次是更新已有域、新增材料域，还是切换材料域。'
      return
    }
    if (requestedAction === 'update_domain' && !targetBaseRunId) {
      uploadError.value = '目标材料域已有历史但基准缺失，正在刷新，请重新确认后再提交。'
      await refreshLatestBasis(targetSystemId, requestedDomain).catch(() => null)
      return
    }
    if (requestedAction === 'add_domain' && domainBase) {
      uploadError.value = '目标材料域已存在，请改为更新该域，或选择其他目标域。'
      await refreshLatestBasis(targetSystemId, requestedDomain).catch(() => null)
      return
    }
    if (requestedAction === 'switch_domain') {
      if (!requestedSource) {
        uploadError.value = '请选择被替换的源域。'
        return
      }
      if (requestedSource === requestedDomain) {
        uploadError.value = '源域不能与目标域相同。'
        return
      }
      if (domainBase) {
        uploadError.value = '目标材料域已存在，不能切换；请改为更新该域，或选择其他目标域。'
        await refreshLatestBasis(targetSystemId, requestedDomain).catch(() => null)
        return
      }
      if (!sourceBaseRunId) {
        uploadError.value = '源域没有可用的最新轮次，正在刷新，请重新确认后再提交。'
        await refreshLatestBasis(targetSystemId, requestedSource).catch(() => null)
        return
      }
    }
  }
  if (mode === 'recheck' && !targetBaseRunId) {
    uploadError.value = '该系统还没有可复审的轮次，请先投递材料完成一次完整审核。'
    return
  }
  uploadError.value = ''
  reviewSubmitting.value = true
  uploadProgress.value = 0
  uploadedBytes.value = 0
  uploadStatus.value = '正在创建上传会话…'
  uploadFileName.value = file.name
  uploadFileSize.value = file.size
  // attempt 创建时冻结本工作台的标签：后续取消、补查、重发都带它作为前置条件，
  // 即使页面后来错过身份广播，也不会拿旧 id 去操作新会话的上传。
  const attempt = { controller: new AbortController(), id: '', sessionTag: workbenchUploadSessionTag, sessionChanged: false, systemId: targetSystemId, domain: requestedDomain, domainAction: requestedAction, sourceDomain: requestedSource, cancelRequested: false, cancelled: false, cancelling: null, retryController: null, running: true, awaitingCancellation: false, queued: false }
  uploadAttempt = attempt
  try {
    await runUpload(attempt, { file, mode, contacts, domain: requestedDomain, systemName, systemId: targetSystemId, baseRunId: targetBaseRunId, domainAction: requestedAction, sourceDomain: requestedSource, sourceBaseRunId })
  } catch (error) {
    if (isCancelledError(error)) return
    // 取消期间内容请求必然报错，先等取消结果，只有确认取消成功才不显示上传失败。
    if (attempt.cancelling) await attempt.cancelling
    if (attempt.cancelled || attempt.queued) return
    await reportUploadFailure(attempt, error)
    if (!attempt.sessionChanged && uploadError.value && !uploadOpen.value) {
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
async function runUpload(attempt, { file, mode, contacts, domain, systemName, systemId: targetSystemId, baseRunId: initialBaseRunId, domainAction = '', sourceDomain = '', sourceBaseRunId: initialSourceBaseRunId = null }) {
  const taskType = mode === 'recheck' ? 'recheck' : mode === 'full' ? 'existing_full' : 'new_full'
  const requestedDomain = String(domain || '')
  const requestedAction = mode === 'full' ? String(domainAction || '') : ''
  const requestedSource = requestedAction === 'switch_domain' ? String(sourceDomain || '') : ''
  // 新系统不登记系统身份：不带 system_id，改由 system_name 决定是新建还是归入同名系统。
  const payload = { task_type: taskType, file_name: file.name, file_size: file.size }
  if (targetSystemId) payload.system_id = targetSystemId
  if (requestedDomain) payload.domain = requestedDomain
  if (mode === 'new') payload.system_name = systemName
  // 操作意图只在已有系统的完整审核上出现；新系统与复审不能带域操作字段。
  if (requestedAction) payload.material_domain_action = requestedAction
  if (requestedAction === 'switch_domain' && requestedSource) payload.source_review_domain = requestedSource
  // 更新已有域冻结目标域最新轮次；新增/切换不传目标基准。切换另带源域基准。
  let baseRunId = mode === 'new' ? null : initialBaseRunId
  let sourceBaseRunId = requestedAction === 'switch_domain' ? initialSourceBaseRunId : null
  let basisRebuilds = mode === 'new' ? 0 : 1
  let retriesLeft = 1

  let session = null
  while (!session) {
    assertNotCancelled(attempt)
    try {
      const body = { ...payload, contacts: mode === 'new' ? (contacts || []) : [] }
      // 新增/切换必须省略 base_run_id（而不是传 null），服务端据此判断这不是目标域更新。
      if (baseRunId) body.base_run_id = baseRunId
      if (sourceBaseRunId) body.source_base_run_id = sourceBaseRunId
      session = await createReviewUpload(body, { uploadSessionTag: attempt.sessionTag })
    } catch (error) {
      const info = readErrorInfo(error)
      // 切换的基准在源域上：只刷新源域最新轮次，不能改用目标域基准。
      if (requestedAction === 'switch_domain' && info.code === 'REVIEW_SOURCE_BASE_RUN_STALE' && basisRebuilds > 0) {
        basisRebuilds -= 1
        uploadStatus.value = '源域已有更新的一轮，正在用源域最新轮次重试…'
        sourceBaseRunId = await refreshLatestBasis(targetSystemId, requestedSource)
        if (!sourceBaseRunId) throw error
        continue
      }
      if (requestedAction !== 'switch_domain' && STALE_BASIS_CODES.has(info.code) && basisRebuilds > 0) {
        basisRebuilds -= 1
        uploadStatus.value = '该材料域已有更新的一轮，正在用最新轮次重试…'
        baseRunId = await refreshLatestBasis(targetSystemId, requestedDomain)
        if (!baseRunId) throw error
        continue
      }
      // 该域其实已有轮次却没带基准：刷新后按该域最新轮次重试一次。
      if (requestedAction !== 'switch_domain' && BASIS_REQUIRED_CODES.has(info.code) && basisRebuilds > 0) {
        basisRebuilds -= 1
        uploadStatus.value = '该材料域已有历史轮次，正在按最新轮次重试…'
        baseRunId = await refreshLatestBasis(targetSystemId, requestedDomain)
        if (!baseRunId) throw error
        continue
      }
      // 基准属于其他材料域：只刷新本地状态并交给用户重选，不自动重传整包。
      if (requestedAction !== 'switch_domain' && BASIS_DOMAIN_CODES.has(info.code)) {
        await refreshLatestBasis(targetSystemId, requestedDomain).catch(() => null)
        throw error
      }
      // 目标域已存在：刷新状态让用户改选，不能自动把切换降级成更新或新增。
      if (info.code === 'REVIEW_DOMAIN_ALREADY_EXISTS') {
        await refreshLatestBasis(targetSystemId, requestedDomain).catch(() => null)
        throw error
      }
      // 源域失效/被删除/基准不再命中：刷新后由用户重新确认。
      if (info.code === 'REVIEW_DOMAIN_SOURCE_INVALID') {
        await refreshLatestBasis(targetSystemId, requestedSource || null).catch(() => null)
        throw error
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
  if (workbenchUnmounted) {
    // 登录门禁在身份切换时会卸载工作台；旧身份的上传不能继续登记或入队。
    attempt.cancelled = true
    attempt.controller.abort()
    forgetUploadSession(attempt.id)
    return
  }
  rememberUploadSession({
    id: attempt.id,
    mode,
    systemId: targetSystemId,
    systemName: mode === 'new' ? systemName : (uploadSystem.value?.display_name || uploadSystem.value?.system_name || ''),
    domain: requestedDomain,
    domainAction: requestedAction,
    sourceDomain: requestedSource,
    fileName: file.name,
    fileSize: file.size,
  }, attempt.sessionTag)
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
  // 含旧版 Office 文件的 ZIP：服务端暂存会话并列出清单，等用户确认后再入队（会话记录保留供刷新恢复）。
  if (!response.task?.id && response.upload?.status === 'awaiting_confirmation') {
    enterUploadConfirmation(response.upload)
    return
  }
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
        uploadSessionTag: attempt.sessionTag,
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
      // 切换在入队阶段发现源域基准变化：只刷新源域，不自动重传整包。
      if (info.code === 'REVIEW_SOURCE_BASE_RUN_STALE' && attempt.sourceDomain) {
        try {
          await refreshLatestBasis(attempt.systemId, attempt.sourceDomain)
        } catch (_error) {
          // 刷新失败不影响展示服务端给的失败原因。
        }
        throw error
      }
      if (info.code === 'REVIEW_DOMAIN_ALREADY_EXISTS' || info.code === 'REVIEW_DOMAIN_SOURCE_INVALID') {
        const refreshDomain = info.code === 'REVIEW_DOMAIN_SOURCE_INVALID' ? attempt.sourceDomain : attempt.domain
        try {
          await refreshLatestBasis(attempt.systemId, refreshDomain)
        } catch (_error) {
          // 刷新失败不影响展示服务端给的失败原因。
        }
        throw error
      }
      if (STALE_BASIS_CODES.has(info.code) || BASIS_REQUIRED_CODES.has(info.code) || BASIS_DOMAIN_CODES.has(info.code)) {
        // 入队前才发现基准有问题：服务端已把这个会话置为失败并清掉临时文件，
        // 只能刷新轮次、由用户确认后重新提交，不自动重传整包。
        try {
          await refreshLatestBasis(attempt.systemId, attempt.domain)
        } catch (_error) {
          // 刷新失败不影响展示服务端给的失败原因。
        }
        throw error
      }
      if (retriesLeft > 0 && info.code === 'UPLOAD_BUSY' && await canResendContent(attempt)) {
        retriesLeft -= 1
        await waitBeforeRetry(attempt, info)
        continue
      }
      throw error
    }
  }
}

// 进行中的上传：attempt 创建时冻结标签；DELETE/补查/重发前先拿它核对实时会话。
// 没有合法标签（旧后端或代理未透传）时跳过核验，保持原有上传流程且不发前置条件。
async function verifyUploadAttemptOwnership(attempt) {
  if (!attempt?.sessionTag) return { ok: true, drop: false, reason: 'no-tag' }
  return verifyUploadSessionTag(
    { id: attempt.id, sessionTag: attempt.sessionTag },
    attempt.controller.signal,
  )
}

// 会话已换人：只中止本地传输、清旧记录并关闭弹窗。
// 这里不 DELETE、不 GET，也不能对用户说服务端已取消或已清理。
function abandonUploadAttempt(attempt, message = UPLOAD_SESSION_CHANGED_MESSAGE) {
  if (attempt.sessionChanged) return
  attempt.sessionChanged = true
  attempt.cancelRequested = true
  attempt.cancelled = true
  attempt.awaitingCancellation = false
  attempt.controller.abort()
  attempt.retryController?.abort()
  if (attempt.id) forgetUploadSession(attempt.id)
  uploadOpen.value = false
  uploadStatus.value = ''
  uploadError.value = message
  showToast({ title: '登录会话已变化', message, tone: 'warn', icon: Clock3 })
}

// 请求失败后的收尾：先核验 attempt 的会话归属，再查会话状态；能入队的接着跟踪，
// 有业务原因的优先展示业务原因。换人时只停本地，不补查旧上传。
async function reportUploadFailure(attempt, error) {
  if (isUploadSessionChanged(error)) {
    requestAuthSessionRefresh()
    abandonUploadAttempt(attempt)
    return
  }
  if (attempt.id) {
    const owned = await verifyUploadAttemptOwnership(attempt)
    if (!owned.ok) {
      if (owned.stopped) return
      if (owned.drop) {
        abandonUploadAttempt(attempt, owned.message)
        return
      }
      // 核验临时失败：保留记录和 attempt，允许稍后重试取消/恢复，但不查询旧上传。
      attempt.awaitingCancellation = true
      uploadStatus.value = '上传状态未确认，请稍后重试。'
      uploadError.value = readError(error, '上传失败，请稍后重试。')
      return
    }
    try {
      const { upload } = await fetchReviewUpload(attempt.id, undefined, attempt.sessionTag)
      if (upload.review_task_id) {
        const { task } = await fetchReviewTask(upload.review_task_id)
        forgetUploadSession(attempt.id)
        uploadOpen.value = false
        // 跑得快的任务可能在响应丢失期间已经结束：走同一终态提示，而不是谎报“已排队”。
        const terminal = await adoptUploadedTask(task)
        if (!terminal) {
          showToast({
            title: '材料已上传，审核已排队',
            message: '响应丢失但服务端已入队，正在跟踪审核进度。',
            tone: 'ok',
            icon: CircleCheck,
          })
        }
        return
      }
      // 上传响应丢失但服务端已暂存待确认：恢复清单等待用户确认，不按失败处理，也不自动取消。
      if (upload.status === 'awaiting_confirmation') {
        attempt.awaitingCancellation = false
        enterUploadConfirmation(upload)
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
        // 取消过程中才发现换人：abandon 已给出准确提示，不能再谎报会话已清理。
        if (attempt.sessionChanged) return
        if (attempt.cancelled) {
          uploadError.value = readError(error, '上传失败，请稍后重试。')
          uploadStatus.value = '上传失败，未完成的会话已清理。'
          uploadOpen.value = wasOpen
        }
        return
      }
      forgetUploadSession(attempt.id)
    } catch (_error) {
      if (isUploadSessionChanged(_error)) {
        requestAuthSessionRefresh()
        abandonUploadAttempt(attempt)
        return
      }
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

// ---- 待确认上传（旧版 Office 文件确认）----

// 进入待确认状态：ZIP 已由服务端暂存，会话记录保留到 sessionStorage，刷新后靠 GET 恢复同一份清单。
function enterUploadConfirmation(upload, saved = null) {
  const id = upload?.id || saved?.id || ''
  if (!id) return
  if (uploadConfirmation.value?.id === id) {
    uploadOpen.value = true
    return
  }
  if (saved) {
    uploadMode.value = saved.mode || 'new'
    uploadSystem.value = systems.value.find((system) => system.id === saved.systemId) || null
    uploadSystemName.value = upload.requested_system_name || saved.systemName || ''
    uploadDomain.value = upload.requested_review_domain || saved.domain || ''
    uploadInitialDomainAction.value = upload.material_domain_action || saved.domainAction || ''
    uploadInitialSourceDomain.value = upload.source_review_domain || saved.sourceDomain || ''
  }
  // 面板创建时的登录标记：恢复面板沿用记录上的标记，新面板取本工作台挂载时的实时标记。
  // 确认、取消和补查状态前都拿它向服务端重验，广播丢失时不能只信本标签页的旧标记；
  // 这些请求随后还会带上它作为 X-Expected-Upload-Session 前置条件。
  uploadConfirmation.value = {
    id,
    fileName: upload?.file_name || saved?.fileName || uploadFileName.value || '材料',
    fileSize: Number(upload?.file_size || saved?.fileSize || uploadFileSize.value) || 0,
    legacyOfficeFiles: Array.isArray(upload?.legacy_office_files) ? upload.legacy_office_files.filter(Boolean) : [],
    canContinue: upload?.can_continue === true,
    sessionTag: normalizeUploadSessionTag(saved?.sessionTag) || normalizeUploadSessionTag(props.uploadSessionTag),
    restored: Boolean(saved),
    confirming: false,
    discarding: false,
    error: '',
  }
  uploadError.value = ''
  uploadNotice.value = ''
  uploadStatus.value = ''
  uploadOpen.value = true
}

// 会话记录与待确认面板同步：记录还在但面板没开时才提示「取消上次上传」。
function syncRecoveryRequired() {
  uploadRecoveryRequired.value = Boolean(readUploadSession(workbenchUploadSessionTag)?.id) && !uploadConfirmation.value
}

// 释放待确认面板：清掉记录并给出后续提示（message 为空则不打扰）；确认入队、取消、过期都走这里。
function releaseUploadConfirmation(confirmation, message, { notice = false } = {}) {
  forgetUploadSession(confirmation.id)
  if (uploadConfirmation.value?.id === confirmation.id) uploadConfirmation.value = null
  uploadStatus.value = ''
  if (message) {
    if (notice) uploadNotice.value = message
    else uploadError.value = message
  }
  syncRecoveryRequired()
}

const discardedUploadNotice = '已取消待确认上传，请重新选择压缩包。'

// 确认/取消成功后发现任务已存在（幂等重试或响应丢失后接管）：注册任务并只提示一次。
// 任务若已结束，走与轮询相同的终态入口，避免重复通知。
async function adoptQueuedUpload(confirmation, { task = null, taskId = '', warning = null } = {}) {
  if (!task?.id && taskId) {
    try {
      ({ task } = await fetchReviewTask(taskId))
    } catch (_error) {
      await Promise.all([refreshActiveReviewTasks(), refreshRecentReviewTasks()])
    }
  }
  forgetUploadSession(confirmation.id)
  if (uploadConfirmation.value?.id === confirmation.id) uploadConfirmation.value = null
  uploadError.value = ''
  uploadNotice.value = ''
  uploadStatus.value = ''
  syncRecoveryRequired()
  uploadOpen.value = false
  if (!task?.id) {
    showUploadQueuedToast(warning)
    return
  }
  const terminal = await adoptUploadedTask(task)
  if (!terminal) showUploadQueuedToast(warning)
}

// 待确认操作前再核验一次归属：广播可能丢失，拿旧会话的记录去确认/取消
// 会作用到新登录后的同 id 上传。以面板创建时的标记为准（恢复面板来自记录，
// 新面板来自上传时的实时标记）；核验不通过只清本地记录，绝不发确认/取消/查询请求。
// 核验通过后的请求还会带上同一标记作为前置条件，防止核验与请求之间切换 Cookie。
async function ensureUploadConfirmationOwnership(confirmation) {
  const verified = await verifyUploadSessionTag(
    { id: confirmation.id, sessionTag: normalizeUploadSessionTag(confirmation.sessionTag) },
    uploadActionController.signal,
  )
  // 核验期间面板已被释放、组件已卸载或请求被中止：结果不再落地。
  if (workbenchUnmounted || uploadConfirmation.value !== confirmation) {
    return { ok: false, drop: false, stopped: true }
  }
  return verified
}

function dropUploadConfirmation(confirmation, message) {
  forgetUploadSession(confirmation.id)
  if (uploadConfirmation.value === confirmation) uploadConfirmation.value = null
  uploadStatus.value = ''
  syncRecoveryRequired()
  showDiscardedUploadRecovery(message)
}

// 「继续预审」：同一 ZIP 入队新任务并跳过旧格式文件；确认幂等，重试返回同一任务。
async function confirmUploadContinuation() {
  const confirmation = uploadConfirmation.value
  if (!confirmation?.canContinue || confirmation.confirming || confirmation.discarding) return
  confirmation.confirming = true
  confirmation.error = ''
  try {
    const owned = await ensureUploadConfirmationOwnership(confirmation)
    if (!owned.ok) {
      if (owned.stopped) return
      if (owned.drop) {
        dropUploadConfirmation(confirmation, owned.message)
        return
      }
      confirmation.error = owned.message
      return
    }
    if (workbenchUnmounted) return
    const { upload, task, warning } = await confirmReviewUpload(confirmation.id, uploadActionController.signal, confirmation.sessionTag)
    if (workbenchUnmounted) return
    const taskId = task?.id || upload?.review_task_id
    if (!taskId) throw new Error('服务端未返回审核任务。')
    await adoptQueuedUpload(confirmation, { task, taskId, warning })
  } catch (error) {
    if (workbenchUnmounted) return
    await reconcileUploadConfirmation(confirmation, error, '确认继续预审失败，请重试。')
  } finally {
    if (uploadConfirmation.value === confirmation) confirmation.confirming = false
  }
}

// 「修改后重新上传」：取消待确认会话并释放 ZIP；成功后表单值保留、清空文件选择，用户重新选包。
// 防重入：确认或取消进行中时忽略再次触发。
async function discardUploadConfirmation() {
  const confirmation = uploadConfirmation.value
  if (!confirmation || confirmation.confirming || confirmation.discarding) return
  confirmation.discarding = true
  confirmation.error = ''
  try {
    const owned = await ensureUploadConfirmationOwnership(confirmation)
    if (!owned.ok) {
      if (owned.stopped) return
      if (owned.drop) {
        dropUploadConfirmation(confirmation, owned.message)
        return
      }
      confirmation.error = owned.message
      return
    }
    if (workbenchUnmounted) return
    const { upload } = await cancelReviewUpload(confirmation.id, uploadActionController.signal, confirmation.sessionTag)
    if (workbenchUnmounted) return
    if (upload?.status !== 'cancelled') throw new Error('服务端未确认取消。')
    releaseUploadConfirmation(confirmation, discardedUploadNotice, { notice: true })
  } catch (error) {
    if (workbenchUnmounted) return
    await reconcileUploadConfirmation(confirmation, error, '取消待确认上传失败，请重试。')
  } finally {
    if (uploadConfirmation.value === confirmation) confirmation.discarding = false
  }
}

// 确认或取消的响应丢失时，以同一个上传会话的状态为准。
// 补查同样先重验面板归属：会话已换人时绝不拿旧 id 去查询上传。
// 若 POST/DELETE 本身被前置条件判为换人（409），直接清本地，不重验、不补查。
async function reconcileUploadConfirmation(confirmation, error, fallbackMessage) {
  if (isUploadSessionChanged(error)) {
    requestAuthSessionRefresh()
    dropUploadConfirmation(confirmation, UPLOAD_SESSION_CHANGED_MESSAGE)
    return
  }
  const owned = await ensureUploadConfirmationOwnership(confirmation)
  if (!owned.ok) {
    if (owned.stopped) return
    if (owned.drop) {
      dropUploadConfirmation(confirmation, owned.message)
      return
    }
    confirmation.error = `${readError(error, fallbackMessage)} 状态未确认，请稍后重试。`
    return
  }
  let upload = null
  try {
    ({ upload } = await fetchReviewUpload(confirmation.id, uploadActionController.signal, confirmation.sessionTag))
  } catch (lookupError) {
    if (workbenchUnmounted) return
    if (isUploadSessionChanged(lookupError)) {
      requestAuthSessionRefresh()
      dropUploadConfirmation(confirmation, UPLOAD_SESSION_CHANGED_MESSAGE)
      return
    }
    if (readErrorInfo(lookupError).status === 404) {
      releaseUploadConfirmation(confirmation, '待确认上传已过期或不存在，请重新选择压缩包。')
      return
    }
    confirmation.error = `${readError(error, fallbackMessage)} 状态未确认，请稍后重试。`
    return
  }
  if (upload?.status === 'awaiting_confirmation') {
    // 队列满（429）等可重试错误：清单保留，按钮解除防重入后可再次确认。
    confirmation.error = readError(error, fallbackMessage)
    return
  }
  await settleUploadConfirmation(confirmation, upload)
}

async function settleUploadConfirmation(confirmation, upload) {
  if (upload?.review_task_id) {
    await adoptQueuedUpload(confirmation, { taskId: upload.review_task_id })
    return
  }
  if (upload?.status === 'cancelled') {
    releaseUploadConfirmation(confirmation, discardedUploadNotice, { notice: true })
    return
  }
  releaseUploadConfirmation(confirmation, upload?.error_message ? `待确认上传已失效：${upload.error_message}` : '待确认上传已失效，请重新选择压缩包。')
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
      // 换人检测必须在 DELETE 之前：广播可能丢失，旧 attempt 的 id 不能拿去删新会话的上传。
      // attempt 创建时冻结的标签同时作为请求前置条件，消除核验与 DELETE 之间换 Cookie 的竞态。
      const owned = await verifyUploadAttemptOwnership(attempt)
      if (!owned.ok) {
        if (owned.stopped) return
        if (owned.drop) {
          abandonUploadAttempt(attempt, owned.message)
          return
        }
        // 核验临时失败：不删除、不清记录，上传继续，取消按钮可重试。
        attempt.cancelRequested = false
        uploadStatus.value = attempt.running
          ? '取消未执行，上传仍在进行，请稍后重试。'
          : '上传状态未确认，请稍后重试。'
        uploadError.value = owned.message
        return
      }
      // 先让服务端确认取消，再中止内容请求；重复取消是幂等的。
      const { upload } = await cancelReviewUpload(attempt.id, undefined, attempt.sessionTag)
      if (upload?.status !== 'cancelled') throw new Error('服务端未确认取消。')
      attempt.cancelled = true
      attempt.awaitingCancellation = false
      forgetUploadSession(attempt.id)
      attempt.controller.abort()
      attempt.retryController?.abort()
      uploadOpen.value = false
    } catch (error) {
      // 核验期间换了 Cookie：DELETE 被前置条件拒绝，只停本地，不再补查。
      if (isUploadSessionChanged(error)) {
        requestAuthSessionRefresh()
        abandonUploadAttempt(attempt)
        return
      }
      uploadError.value = readError(error, '取消上传失败，请重试。')
      try {
        const { upload } = await fetchReviewUpload(attempt.id, undefined, attempt.sessionTag)
        if (upload.review_task_id) {
          const { task } = await fetchReviewTask(upload.review_task_id)
          attempt.queued = true
          attempt.awaitingCancellation = false
          attempt.controller.abort()
          attempt.retryController?.abort()
          forgetUploadSession(attempt.id)
          uploadOpen.value = false
          const terminal = await adoptUploadedTask(task)
          if (!terminal) showUploadQueuedToast()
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
        // 补查也被前置条件拒绝：不重试、不再查，只清本地旧记录。
        if (isUploadSessionChanged(lookupError)) {
          requestAuthSessionRefresh()
          abandonUploadAttempt(attempt)
          return
        }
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

// 上传流程里查到已有审核任务时统一入口：已结束的沿用原终态通知（不登记，避免轮询再提示一次），
// 进行中的照常进任务列表继续跟踪。返回 true 表示已按终态处理。
async function adoptUploadedTask(task) {
  if (!task?.id) return false
  if (task.status === 'succeeded' || task.status === 'failed') {
    await handleTaskTerminal(task)
    return true
  }
  await registerReviewTask(task)
  return false
}

async function viewTaskReport(task) {
  if (!task?.system_id || !task?.review_run_id) return
  if (!navigateTo('system')) return
  activeTab.value = 'report'
  await selectSystem(task.system_id)
  // 从任务列表进来是要看这一轮的结论，所以直接落到单轮快照（换系统会重置成聚合，故放在后面设置）。
  reviewMode.value = 'single'
  await selectRun(task.review_run_id)
  await alignScopeToRun(task.review_run_id)
}

async function resubmitTask(task) {
  // 任务上冻结的 requested_domain 是当时的意图，重提时带回来，避免用户重选域。
  const domain = task?.requested_review_domain || task?.requested_domain || ''
  if (task?.task_type === 'new_full') {
    openUpload('new', domain, task?.requested_system_name || '')
    return
  }
  if (!task?.system_id) return
  if (!navigateTo('system')) return
  const mode = task.task_type === 'recheck' ? 'recheck' : 'full'
  // 失败任务保留当时的操作意图：切换失败重提时仍默认切换，源域也带回去。
  const options = mode === 'full'
    ? { action: task?.material_domain_action || '', sourceDomain: task?.source_review_domain || '' }
    : {}
  await ensureSystemView(task.system_id)
  openUpload(mode, domain, '', options)
}

let uploadRecoveryPromise = null
// 身份切换或卸载时中止仍在途的恢复核验/查询，避免旧会话的请求继续落地。
let uploadRecoveryController = null

// 恢复前必须先向服务端核验当前会话的上传标记：广播可能丢失、其他标签页可能已经换登，
// 只凭本标签页内存里的旧标记不够。核验不通过时只清本地记录，不查询、确认或取消旧上传。
// 核验通过后的上传请求还会带上记录创建时的标签作为前置条件，兜住核验与请求之间的换人竞态。
async function verifyUploadSessionTag(saved, signal) {
  if (!saved?.sessionTag) {
    return { ok: false, drop: true, message: '上次上传记录缺少登录会话信息，已清除，请重新选择材料。' }
  }
  let verified = null
  try {
    verified = await fetchAuthSessionWithTag(signal)
  } catch (error) {
    if (workbenchUnmounted || signal?.aborted
      || error?.code === 'ERR_CANCELED' || error?.name === 'CanceledError') {
      return { ok: false, drop: false, stopped: true }
    }
    return { ok: false, drop: false, message: '无法核验当前登录状态，暂不查询上次上传记录，记录已保留，请稍后重试。' }
  }
  if (workbenchUnmounted || signal?.aborted) return { ok: false, drop: false, stopped: true }
  return verifyUploadSessionForRecovery(saved, verified?.session, verified?.uploadSessionTag)
}

function showDiscardedUploadRecovery(message) {
  uploadError.value = ''
  uploadStatus.value = ''
  showToast({ title: '已清除上次上传记录', message, tone: 'warn', icon: Clock3 })
}

// 服务端以 UPLOAD_SESSION_CHANGED 拒绝上传请求：只清本地记录（和对应面板），
// 不再补查/重试旧上传，也不提供“重试查看”入口。
function dropChangedUploadLocally(saved, confirmation = null) {
  if (confirmation?.id === saved?.id) {
    dropUploadConfirmation(confirmation, UPLOAD_SESSION_CHANGED_MESSAGE)
    return
  }
  if (saved?.id) forgetUploadSession(saved.id)
  uploadStatus.value = ''
  showDiscardedUploadRecovery(UPLOAD_SESSION_CHANGED_MESSAGE)
}

async function recoverUploadSession(cancelActive = false) {
  if (uploadRecoveryPromise) {
    await uploadRecoveryPromise
    if (!cancelActive) return
  }
  const saved = readUploadSession(workbenchUploadSessionTag)
  if (!saved?.id || reviewSubmitting.value) {
    syncRecoveryRequired()
    return
  }
  uploadRecoveryRequired.value = true
  const controller = new AbortController()
  uploadRecoveryController = controller
  const recovery = (async () => {
    const verified = await verifyUploadSessionTag(saved, controller.signal)
    if (!verified.ok) {
      if (verified.stopped) return
      if (verified.drop) {
        // 只清记录，绝不拿旧 id 去查询、确认或取消旧会话的上传。
        forgetUploadSession(saved.id)
        if (uploadConfirmation.value?.id === saved.id) uploadConfirmation.value = null
        showDiscardedUploadRecovery(verified.message)
        return
      }
      uploadError.value = verified.message
      showToast({
        title: '未能核验登录状态',
        message: verified.message,
        tone: 'warn',
        icon: Clock3,
        action: { label: '重试查看', handler: () => recoverUploadSession(cancelActive) },
      })
      return
    }
    await restoreUploadSession(saved, cancelActive, controller.signal)
  })()
  uploadRecoveryPromise = recovery
  try {
    await recovery
  } finally {
    if (uploadRecoveryController === controller) uploadRecoveryController = null
    if (uploadRecoveryPromise === recovery) uploadRecoveryPromise = null
    syncRecoveryRequired()
  }
}

async function restoreUploadSession(saved, cancelActive, signal = undefined) {
  if (workbenchUnmounted) return
  const confirmation = uploadConfirmation.value
  if (confirmation?.confirming || confirmation?.discarding) return
  let upload = null
  try {
    ({ upload } = await fetchReviewUpload(saved.id, signal, saved.sessionTag))
  } catch (error) {
    if (workbenchUnmounted) return
    if (confirmation && (uploadConfirmation.value !== confirmation || confirmation.confirming || confirmation.discarding)) return
    if (isUploadSessionChanged(error)) {
      requestAuthSessionRefresh()
      dropChangedUploadLocally(saved, confirmation)
      return
    }
    if (readErrorInfo(error).status === 404) {
      if (confirmation?.id === saved.id) {
        releaseUploadConfirmation(confirmation, '待确认上传已过期或不存在，请重新选择压缩包。')
      } else forgetUploadSession(saved.id)
    } else showUploadRecoveryError(error)
    return
  }

  if (workbenchUnmounted) return
  if (confirmation && (uploadConfirmation.value !== confirmation || confirmation.confirming || confirmation.discarding)) return
  if (upload.status === 'awaiting_confirmation') {
    enterUploadConfirmation(upload, saved)
    return
  }
  if (confirmation?.id === saved.id) {
    await settleUploadConfirmation(confirmation, upload)
    return
  }

  if (cancelActive && (ACTIVE_UPLOAD_STATUSES.includes(upload.status) || upload.error_code === 'UPLOAD_CLIENT_DISCONNECTED')) {
    try {
      ({ upload } = await cancelReviewUpload(saved.id, signal, saved.sessionTag))
    } catch (_error) {
      if (workbenchUnmounted) return
      // 前置条件判定换人：不补查、不重试，只清本地旧记录。
      if (isUploadSessionChanged(_error)) {
        requestAuthSessionRefresh()
        dropChangedUploadLocally(saved, confirmation)
        return
      }
      // 多半是已经入队：重新查一次，以服务端状态为准，只重试这一次，不循环。
      try {
        ({ upload } = await fetchReviewUpload(saved.id, signal, saved.sessionTag))
      } catch (_error2) {
        if (workbenchUnmounted) return
        if (isUploadSessionChanged(_error2)) {
          requestAuthSessionRefresh()
          dropChangedUploadLocally(saved, confirmation)
          return
        }
        showUploadRecoveryError(_error2)
        return
      }
      if (workbenchUnmounted) return
    }
    if (workbenchUnmounted) return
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
    // 只要把系统选回来供投递使用，不预取详情。
    selectSystemOnly(saved.systemId)
  } catch (_error) {
    // 系统已不存在时仍按原类型打开弹窗，由提交时的校验给出提示。
  }
  // 恢复当时的操作意图；源域已不存在时弹窗会要求重新选择，不静默改成新增。
  openUpload(saved.mode, saved.domain, '', {
    action: saved.domainAction || '',
    sourceDomain: saved.sourceDomain || '',
  })
}

const handledTerminalTaskIds = new Set()

async function handleTaskTerminal(task) {
  if (!task?.id || (task.status !== 'succeeded' && task.status !== 'failed')) return
  const taskKey = String(task.id)
  if (handledTerminalTaskIds.has(taskKey)) return
  handledTerminalTaskIds.add(taskKey)
  const switchApplied = task?.material_domain_action === 'switch_domain' && Boolean(task?.domain_switch_applied)
  try {
    const onDetailPage = activeNav.value === 'system'
    await applySystemsRefresh(task.system_id, { withDetail: onDetailPage })
    // 新轮次会改变该域的整体统计，详情页正看着这个系统时同步刷新聚合视图。
    // 不在详情页时只对齐列表，不为全局页面预取历史/报告/汇总/检查项。
    if (onDetailPage && task.system_id && task.system_id === systemId.value) {
      // 聚合视图下 systemId/runId/域可能都不变，用 epoch 强制提取、监控和交维进度重新取数。
      dataEpoch.value += 1
      if (switchApplied) {
        // 源域已删除：查看范围、选中轮次和筛选都回到新目标域。
        reviewItemsStatus.value = ''
        const targetDomain = task.requested_review_domain || task.requested_domain || ''
        if (targetDomain) {
          reviewMode.value = 'single'
          await changeReviewScope(targetDomain)
          if (task.review_run_id) await selectRun(task.review_run_id)
        } else {
          await ensureReviewLoaded()
        }
      } else {
        await ensureReviewLoaded()
      }
      await ensureSelectedReport()
    }
  } catch (error) {
    console.warn('refresh after task failed', error)
  }

  // 任务上的域是本次提交的目标域；新增/更新/切换由 taskDomainText 说明意图。
  const domainNote = taskDomainText(task)

  if (task.status === 'succeeded') {
    if (switchApplied) {
      const sourceLabel = task.source_review_domain ? reviewDomainLabel(task.source_review_domain) : '原域'
      const targetLabel = reviewDomainLabel(task.requested_review_domain || task.requested_domain)
      const reviewNote = task.review_status === 'failed' ? '审核结论未通过，但切换已保存' : '审核已完成'
      showToast({
        title: '材料域切换已生效',
        message: `${sourceLabel} → ${targetLabel} 已保存：${reviewNote}。${sourceLabel} 的历史已删除，其他域不受影响；新域索引和台账可能仍在后台处理。`,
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
    } else {
      showToast({
        title: '材料审核已完成',
        message: `${task.source_file_name} 审核完成${task.average_score ? `（得分 ${task.average_score} 分）` : ''}${domainNote ? `，${domainNote}` : ''}`,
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
    }
  } else if (task.status === 'failed') {
    if (task.material_domain_action === 'switch_domain') {
      const sourceLabel = task.source_review_domain ? reviewDomainLabel(task.source_review_domain) : '原域'
      showToast({
        title: '材料域切换未生效',
        message: `${task.source_file_name}：${task.error_message || '任务执行失败'}；${sourceLabel} 的历史已保留，其他域不受影响。`,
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
    } else {
      showToast({
        title: '材料审核未通过/失败',
        message: `${task.source_file_name}：${task.error_message || '任务执行失败'}${domainNote ? `（${domainNote}未生效，历史轮次不受影响）` : ''}`,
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
}

function beginForcePass() {
  const domain = scopedDomain.value
  const baseRunId = domainLatestRunId(domain)
  if (!domain || !baseRunId || (!isAggregate.value && runId.value !== baseRunId)) return
  forcePassTarget.value = { systemId: systemId.value, domain, baseRunId, name: selectedSystem.value?.display_name || selectedSystem.value?.system_name || '该系统' }
  forcePassError.value = ''
  forcePassConfirming.value = true
}

function cancelForcePass() {
  if (forcePassSubmitting.value) return
  forcePassConfirming.value = false
  forcePassTarget.value = null
  forcePassError.value = ''
}

async function confirmForcePass() {
  const target = forcePassTarget.value
  if (!target || forcePassSubmitting.value) return
  if (systemId.value !== target.systemId || scopedDomain.value !== target.domain
    || domainLatestRunId(target.domain) !== target.baseRunId
    || (!isAggregate.value && runId.value !== target.baseRunId)) {
    forcePassError.value = '当前系统、材料域或轮次已变化，请重新确认。'
    return
  }
  forcePassSubmitting.value = true
  forcePassError.value = ''
  try {
    const result = await forcePassSystem(target.systemId, target.domain)
    forcePassConfirming.value = false
    await refreshAll()
    if (systemId.value === target.systemId && scopedDomain.value === target.domain && result.run?.id) {
      await selectRun(result.run.id)
    }
    showToast({
      title: '人工确认已生效',
      message: `${target.name} 的 ${reviewDomainLabel(target.domain)} 已人工确认为通过`,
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

// 域集合变化（换系统、新增材料域、域被移除）后把范围收拢到仍可选的值：
// 单域系统锁定到那一个域；从单域变成多域或系统新增了域，都回到「全部域」看汇总，否则刚登记的域在统计里看不到。
watch(reviewScopeOptions, (options, previous) => {
  if (activeNav.value !== 'system' || !options.length || !systemId.value) return
  const values = options.map((option) => option.value)
  const before = previous?.length || 0
  if (!values.includes(reviewScope.value)) {
    changeReviewScope(values.includes('all') ? 'all' : values[0])
    return
  }
  // 首次进入详情由入口读取汇总，域集合后续变化才由这里刷新。
  if (before > 0 && options.length > before && reviewScope.value === 'all') changeReviewScope('all')
})

// 选中系统变化时回到报告页与聚合视图；聚合数据按新系统重新拉取。
watch(systemId, () => {
  contactsRequest += 1
  contactsController?.abort()
  contactItems.value = []
  contactsLoadedSystemId = null
  contactsLoading.value = false
}, { flush: 'sync' })

watch([systemId, runId, reviewScope], () => {
  forcePassConfirming.value = false
  forcePassTarget.value = null
})

// 选中系统变化只重置本地视图状态。详情数据由打开详情的入口（导航、抽屉、任务/时间线跳转）
// 显式加载，避免在概览或设置页被默认系统顺带预取。
watch(systemId, (value) => {
  if (!value) return
  evidenceItem.value = null
  forcePassConfirming.value = false
  reviewMode.value = 'aggregate'
  clearSystemReview()
  if (activeNav.value === 'system') activeTab.value = 'report'
})

const hasBlockingOverlay = computed(() => Boolean(
  uploadChecklistOpen.value
  || uploadTemplateOpen.value
  || uploadOpen.value
  || evidenceItem.value
  || fieldsItem.value
  || settingsPending.value,
))

watch(hasBlockingOverlay, (blocked) => {
  if (blocked && paletteOpen.value) paletteOpen.value = false
})

function handleGlobalShortcut(event) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    if (!paletteOpen.value && (hasBlockingOverlay.value || document.querySelector('dialog[open]'))) {
      return
    }
    event.preventDefault()
    paletteOpen.value = !paletteOpen.value
  }
}

// 系统列表与审核任务互不依赖，首屏并行发起，避免串行等待。
// 首屏只取登记簿与任务列表：不自动选中默认系统，因此概览/设置不会带出历史、报告、汇总或检查项。
onMounted(async () => {
  if (activeNav.value === 'settings') writeNavigation(navigationUrl, 'settings', true)
  window.addEventListener('popstate', handleLocationChange)
  window.addEventListener('keydown', handleGlobalShortcut)
  await Promise.all([loadSystems(), startReviewTasks()])
  // 首屏数据就绪后再处理上次没走完的上传：注册任务会刷新活动任务列表，
  // 与首刷并行会互相覆盖。
  if (!workbenchUnmounted) await recoverUploadSession()
})

onBeforeUnmount(() => {
  workbenchUnmounted = true
  uploadActionController.abort()
  uploadRecoveryController?.abort()
  window.removeEventListener('popstate', handleLocationChange)
  window.removeEventListener('keydown', handleGlobalShortcut)
  window.removeEventListener('beforeunload', beforeSettingsUnload)
  clearTimeout(toastTimer)
  contactsRequest += 1
  contactsController?.abort()
  // 缓存页面恢复时也会重挂工作台。由 AuthGate 在换人或退出时清理上传恢复记录。
  if (uploadAttempt) {
    const attempt = uploadAttempt
    attempt.cancelRequested = true
    attempt.cancelled = true
    attempt.controller.abort()
    attempt.retryController?.abort()
    uploadAttempt = null
    reviewSubmitting.value = false
  }
})
</script>
