<template>
  <main class="min-h-screen">
    <div class="mx-auto flex w-full max-w-[1440px] flex-col gap-5 px-4 py-5 lg:px-6">
      <header class="motion-enter flex flex-col gap-4 border-b border-slate-200 pb-5 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <p class="text-xs font-semibold uppercase tracking-[0.22em] text-teal-700">AI handover review</p>
          <h1 class="mt-2 text-2xl font-semibold text-slate-950 sm:text-3xl">交维材料 AI 审核工作台</h1>
          <p class="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
            按系统保存审核历史，支持复审未通过项、查看报告详情和原始 JSON。
          </p>
        </div>
        <button
          type="button"
          class="motion-control h-9 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:text-slate-400"
          :disabled="systemsLoading"
          @click="loadSystems"
        >
          {{ systemsLoading ? '刷新中...' : '刷新系统' }}
        </button>
      </header>

      <ReviewTaskStatus
        :active-tasks="activeReviewTasks"
        :recent-tasks="recentReviewTasks"
        :error="reviewTasksError"
        :announcement="reviewTaskAnnouncement"
        @view-report="viewTaskReport"
        @resubmit="resubmitTask"
        @refresh="refreshReviewTaskLists"
      />

      <div class="grid gap-5 lg:grid-cols-[300px_minmax(0,1fr)]">
        <aside class="motion-enter work-panel h-fit p-4 lg:sticky lg:top-5">
          <button
            type="button"
            :class="[
              'motion-control mb-4 w-full border px-3 py-3 text-left transition',
              activeView === 'upload'
                ? 'border-teal-300 bg-teal-50 text-teal-950'
                : 'border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50',
            ]"
            @click="openUploadPage"
          >
            <span class="block text-sm font-semibold">上传新系统材料</span>
            <span class="mt-1 block text-xs text-slate-500">新系统完整审核</span>
          </button>

          <div class="flex items-center justify-between">
            <h2 class="section-title">系统列表</h2>
            <span class="text-xs font-medium text-slate-400">{{ systems.length }} 个系统</span>
          </div>

          <div v-if="systemsLoading" class="mt-4 border border-slate-200 bg-slate-50 px-3 py-8 text-center text-sm text-slate-500">
            正在加载系统...
          </div>
          <div v-else-if="!systems.length" class="mt-4 border border-slate-200 bg-slate-50 px-3 py-8 text-center text-sm text-slate-500">
            暂无历史系统。
          </div>
          <nav v-else class="mt-4 flex max-h-[680px] flex-col gap-2 overflow-auto pr-1">
            <button
              v-for="system in systems"
              :key="system.id"
              type="button"
              :class="[
                'motion-control border px-3 py-3 text-left transition',
                selectedSystemId === system.id
                  && activeView === 'system'
                  ? 'border-teal-300 bg-teal-50 text-teal-950'
                  : 'border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50',
              ]"
              @click="selectSystem(system.id)"
            >
              <div class="flex items-start justify-between gap-2">
                <div class="min-w-0">
                  <p class="truncate text-sm font-semibold">{{ system.display_name || system.system_name || '未知系统' }}</p>
                  <p v-if="system.system_alias" class="mt-1 truncate text-xs text-slate-500" :title="system.system_name">
                    原名称：{{ system.system_name }}
                  </p>
                  <p class="mt-1 text-xs text-slate-500">{{ system.domain || '-' }} · {{ system.run_count || 0 }} 次审核</p>
                  <p v-if="activeTaskForSystem(system.id)" class="mt-1 text-xs font-semibold text-sky-700">
                    {{ activeTaskForSystem(system.id).status === 'running' ? '审核中' : '排队中' }}
                  </p>
                </div>
                <span :class="['status-pill shrink-0', statusClass(system.latest_status)]">
                  {{ statusText(system.latest_status) }}
                </span>
              </div>
              <div class="mt-3 flex items-center justify-between text-xs text-slate-500">
                <span>均分 {{ formatScore(system.latest_score) }}</span>
                <span>{{ formatDate(system.latest_review_at) }}</span>
              </div>
            </button>
          </nav>
        </aside>

        <section class="flex min-w-0 flex-col gap-5">
          <Transition
            :name="viewTransitionName"
            mode="out-in"
            @enter="animateMotionItems"
          >
          <div v-if="activeView === 'upload'" key="upload-view" class="flex flex-col gap-5">
            <section class="work-panel p-4 sm:p-5">
              <div class="flex flex-col gap-3 border-b border-slate-200 pb-4 xl:flex-row xl:items-center xl:justify-between">
                <div>
                  <h2 class="section-title">上传新系统材料</h2>
                  <p class="muted mt-1">{{ uploadPageHint }}</p>
                </div>
                <span class="status-pill bg-slate-100 text-slate-600">新系统入口</span>
              </div>
              <div class="mt-4 grid gap-3 sm:grid-cols-2">
                <div class="metric-tile" data-motion-item>
                  <p class="text-xs font-medium text-slate-500">处理范围</p>
                  <p class="mt-2 text-lg font-semibold text-slate-950">完整审核</p>
                  <p class="mt-1 text-xs text-slate-500">自动识别系统名称和 BM/S 域</p>
                </div>
                <div class="metric-tile" data-motion-item>
                  <p class="text-xs font-medium text-slate-500">保存方式</p>
                  <p class="mt-2 text-lg font-semibold text-slate-950">新增或归档</p>
                  <p class="mt-1 text-xs text-slate-500">按识别出的系统维度保存历史</p>
                </div>
              </div>
            </section>

            <ContactEditor
              ref="contactEditorRef"
              v-model="uploadContacts"
              :loading="reviewSubmitting"
            />

            <UploadZone
              :loading="reviewSubmitting"
              :error-message="errorMessage"
              :selected-system="null"
              :allowed-modes="['new']"
              @submit-file="handleUpload"
            />
          </div>

          <div v-else :key="`system-view-${selectedSystemId || 'empty'}`" class="flex flex-col gap-5">
          <section class="work-panel p-4 sm:p-5">
            <div class="flex flex-col gap-4 border-b border-slate-200 pb-4 xl:flex-row xl:items-center xl:justify-between">
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <template v-if="selectedSystem && systemAliasEditing">
                    <label for="system-alias-input" class="sr-only">系统别名</label>
                    <input
                      id="system-alias-input"
                      ref="systemAliasInputRef"
                      v-model="systemAliasDraft"
                      type="text"
                      maxlength="255"
                      class="h-9 min-w-0 w-full border border-teal-400 bg-white px-3 text-sm font-semibold text-slate-950 outline-none focus:ring-2 focus:ring-teal-100 sm:w-80"
                      placeholder="输入系统别名，留空可清除"
                      :disabled="systemAliasSaving"
                      @keydown.enter.prevent="saveSelectedSystemAlias"
                      @keydown.esc.prevent="cancelSystemAliasEdit"
                    >
                    <button
                      type="button"
                      class="motion-control flex h-9 w-9 shrink-0 items-center justify-center border border-teal-600 bg-teal-600 text-white transition hover:bg-teal-700 disabled:bg-slate-300"
                      title="保存别名"
                      aria-label="保存别名"
                      :disabled="systemAliasSaving"
                      @click="saveSelectedSystemAlias"
                    >
                      <Check class="h-4 w-4" />
                    </button>
                    <button
                      type="button"
                      class="motion-control flex h-9 w-9 shrink-0 items-center justify-center border border-slate-300 bg-white text-slate-600 transition hover:bg-slate-100 disabled:text-slate-300"
                      title="取消编辑"
                      aria-label="取消编辑"
                      :disabled="systemAliasSaving"
                      @click="cancelSystemAliasEdit"
                    >
                      <X class="h-4 w-4" />
                    </button>
                  </template>
                  <template v-else>
                    <h2 class="min-w-0 truncate text-lg font-semibold text-slate-950">
                      {{ selectedSystem ? (selectedSystem.display_name || selectedSystem.system_name) : '系统概览' }}
                    </h2>
                    <button
                      v-if="selectedSystem"
                      type="button"
                      class="motion-control flex h-8 w-8 shrink-0 items-center justify-center border border-slate-300 bg-white text-slate-600 transition hover:bg-slate-100"
                      title="编辑系统别名"
                      aria-label="编辑系统别名"
                      @click="beginSystemAliasEdit"
                    >
                      <Pencil class="h-4 w-4" />
                    </button>
                  </template>
                  <span v-if="selectedSystem" :class="['status-pill', statusClass(selectedSystem.latest_status)]">
                    {{ statusText(selectedSystem.latest_status) }}
                  </span>
                </div>
                <p v-if="systemAliasError" class="mt-1 text-sm text-red-600">{{ systemAliasError }}</p>
                <p class="muted mt-1">
                  {{ selectedSystemMeta }}
                </p>
              </div>
              <div v-if="selectedSystem" class="flex flex-wrap gap-2">
                <button
                  v-if="selectedSystem.latest_status === 'failed'"
                  type="button"
                  class="motion-control h-9 border border-amber-300 bg-amber-50 px-3 text-sm font-semibold text-amber-900 transition hover:bg-amber-100 disabled:border-slate-200 disabled:bg-slate-100 disabled:text-slate-400"
                  :disabled="reviewSubmitting || forcePassSubmitting || Boolean(activeTaskForSystem(selectedSystem.id))"
                  @click="beginForcePass"
                >
                  人工确认通过
                </button>
                <button
                  v-if="selectedSystem.latest_status === 'failed'"
                  type="button"
                  class="motion-control h-9 bg-teal-600 px-4 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:bg-slate-300"
                  :disabled="reviewSubmitting || forcePassSubmitting || Boolean(activeTaskForSystem(selectedSystem.id))"
                  @click="toggleReviewAction('recheck')"
                >
                  {{ reviewActionMode === 'recheck' ? '收起复审' : '复审未通过项' }}
                </button>
                <button
                  type="button"
                  class="motion-control h-9 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:text-slate-400"
                  :disabled="reviewSubmitting || forcePassSubmitting"
                  @click="toggleReviewAction('full')"
                >
                  {{ reviewActionMode === 'full' ? '收起上传' : '重新完整审核' }}
                </button>
              </div>
            </div>

            <div
              v-if="forcePassConfirming"
              class="mt-4 border border-amber-200 bg-amber-50 px-4 py-3"
            >
              <p class="text-sm font-semibold text-amber-950">确认将该系统人工确认为通过？</p>
              <p class="mt-1 text-sm leading-6 text-amber-900">
                系统状态将变为通过，检查项分数仍保留上一轮结果，并向已启用通知的负责人发送审核邮件。
              </p>
              <p v-if="forcePassError" class="mt-2 text-sm text-red-600">{{ forcePassError }}</p>
              <div class="mt-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  class="motion-control h-9 bg-amber-700 px-4 text-sm font-semibold text-white transition hover:bg-amber-800 disabled:bg-slate-300"
                  :disabled="forcePassSubmitting"
                  @click="confirmForcePass"
                >
                  {{ forcePassSubmitting ? '确认中...' : '确认通过并通知负责人' }}
                </button>
                <button
                  type="button"
                  class="motion-control h-9 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:text-slate-400"
                  :disabled="forcePassSubmitting"
                  @click="cancelForcePass"
                >
                  取消
                </button>
              </div>
            </div>

            <div v-if="selectedSystem" class="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <div v-for="metric in overviewMetrics" :key="metric.label" class="metric-tile">
                <p class="text-xs font-medium text-slate-500">{{ metric.label }}</p>
                <p class="mt-2 text-xl font-semibold text-slate-950">{{ metric.value }}</p>
                <p class="mt-1 text-xs text-slate-500">{{ metric.hint }}</p>
              </div>
            </div>
            <div v-else class="mt-4 border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
              上传新系统材料或从左侧选择已有系统。
            </div>
          </section>

          <Transition name="panel-expand">
            <UploadZone
              v-if="reviewActionMode"
              :key="reviewActionMode"
              :loading="reviewSubmitting"
              :error-message="errorMessage"
              :selected-system="selectedSystem"
              :allowed-modes="[reviewActionMode]"
              @submit-file="handleUpload"
            />
          </Transition>

          <section class="work-panel p-4 sm:p-5">
            <div class="mb-3 flex items-center justify-between">
              <h2 class="section-title">审核历史</h2>
              <span class="text-xs text-slate-500">{{ runs.length }} 条记录</span>
            </div>
            <div v-if="runsLoading" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
              正在加载历史...
            </div>
            <div v-else-if="!runs.length" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
              暂无审核历史。
            </div>
            <div v-else class="overflow-x-auto border border-slate-200">
              <div class="min-w-[720px]">
                <div class="grid grid-cols-[72px_88px_88px_90px_90px_minmax(150px,1fr)] bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-500">
                  <span>轮次</span>
                  <span>类型</span>
                  <span>状态</span>
                  <span>平均分</span>
                  <span>失败项</span>
                  <span>审核时间</span>
                </div>
                <div class="max-h-[220px] overflow-y-auto">
                  <button
                    v-for="run in runs"
                    :key="run.id"
                    type="button"
                    :class="[
                      'grid w-full grid-cols-[72px_88px_88px_90px_90px_minmax(150px,1fr)] items-center border-t border-slate-200 px-3 py-2.5 text-left text-sm transition',
                      selectedRunId === run.id ? 'bg-teal-50' : 'bg-white hover:bg-slate-50',
                    ]"
                    @click="selectRun(run.id)"
                  >
                    <span class="font-semibold text-slate-950">第 {{ run.run_no }} 次</span>
                    <span class="text-slate-600">{{ reviewTypeText(run.review_type) }}</span>
                    <span><span :class="['status-pill', statusClass(run.status)]">{{ statusText(run.status) }}</span></span>
                    <span class="font-semibold text-slate-700">{{ formatScore(run.average_score) }}</span>
                    <span class="text-slate-600">{{ run.failed ?? 0 }} 项</span>
                    <span class="text-slate-500">{{ formatDate(run.created_at) }}</span>
                  </button>
                </div>
              </div>
            </div>
          </section>

          <section :class="workspaceTab === 'handover' ? 'overflow-hidden' : 'work-panel overflow-hidden'">
            <div class="border-b border-slate-200 bg-slate-50 px-3 sm:px-5">
              <div class="flex min-w-0 items-center justify-between gap-4">
                <div class="min-w-0 overflow-x-auto">
                  <div class="flex min-w-max" role="tablist" aria-label="系统工作区">
                    <button
                      v-for="tab in workspaceTabs"
                      :key="tab.value"
                      type="button"
                      role="tab"
                      :aria-selected="workspaceTab === tab.value"
                      :disabled="tab.value === 'handover' && selectedRun?.status !== 'passed'"
                      :class="[
                        'motion-control h-12 border-b-2 px-3 text-sm font-semibold transition sm:px-4',
                        workspaceTab === tab.value
                          ? 'border-teal-600 text-teal-700'
                          : 'border-transparent text-slate-500 hover:text-slate-800 disabled:text-slate-300',
                      ]"
                      @click="selectWorkspaceTab(tab.value)"
                    >
                      {{ tab.label }}
                      <span v-if="tab.value === 'rectification'" class="ml-1 text-xs">{{ rectificationItems.length }}</span>
                      <span v-if="tab.value === 'notifications'" class="ml-1 text-xs">{{ notificationItems.length }}</span>
                    </button>
                  </div>
                </div>
                <ReportDownloadMenu
                  v-if="workspaceTab === 'report'"
                  class="hidden shrink-0 sm:block"
                  :disabled="!selectedRunId"
                  :downloading-formats="reportDownloadingFormats"
                  :context-key="selectedRunId || ''"
                  @download="downloadReport"
                />
              </div>
            </div>

            <Transition
              :name="workspaceTransitionName"
              mode="out-in"
              @enter="animateMotionItems"
            >
            <div :key="workspaceTab" class="workspace-transition-shell">
            <div v-if="workspaceTab === 'report'">
              <div class="flex items-center justify-between border-b border-slate-200 px-4 py-3 sm:px-5">
                <p class="muted">{{ selectedRun ? `第 ${selectedRun.run_no} 次 · ${reviewTypeText(selectedRun.review_type)} · ${formatDate(selectedRun.created_at)}` : '选择审核历史后查看报告。' }}</p>
                <ReportDownloadMenu
                  class="shrink-0 sm:hidden"
                  :disabled="!selectedRunId"
                  :downloading-formats="reportDownloadingFormats"
                  :context-key="selectedRunId || ''"
                  @download="downloadReport"
                />
              </div>
              <p v-if="reportDownloadError" class="border-b border-red-200 bg-red-50 px-4 py-2 text-sm text-red-700 sm:px-5">
                {{ reportDownloadError }}
              </p>
              <p
                v-if="selectedRun?.review_type === 'force_pass'"
                class="border-b border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-900 sm:px-5"
              >
                本轮为人工确认通过。系统已列为通过，检查项分数仍来自上一轮审核。
              </p>
              <ReviewResult
                :result="currentReport"
                :run-id="selectedRunId"
                :loading="detailLoading"
                :file-name="currentFileName"
                embedded
              />
            </div>

            <ExtractedInformation
              v-else-if="workspaceTab === 'extracted'"
              :result="currentReport"
              :loading="detailLoading"
            />

            <div v-else-if="workspaceTab === 'rectification'" class="p-4 sm:p-5">
              <div class="mb-4 flex items-center justify-between">
                <div>
                  <h2 class="section-title">整改项清单</h2>
                  <p class="muted mt-1">按优先级汇总当前报告中的未通过检查项。</p>
                </div>
                <span class="status-pill bg-slate-100 text-slate-600">{{ rectificationItems.length }} 项</span>
              </div>
              <div v-if="!currentReport" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">
                选择审核历史后查看整改项。
              </div>
              <div v-else-if="!rectificationItems.length" class="border border-emerald-200 bg-emerald-50 px-4 py-8 text-center text-sm text-emerald-700">
                当前报告暂无整改项。
              </div>
              <div v-else class="flex flex-col gap-3">
                <article v-for="item in rectificationItems" :key="item.item_name" class="border border-slate-200 bg-white p-4" data-motion-item>
                  <div class="flex flex-col gap-3 xl:flex-row xl:items-start xl:justify-between">
                    <div class="min-w-0">
                      <div class="flex flex-wrap items-center gap-2">
                        <h3 class="text-base font-semibold text-slate-950">{{ item.item_name || '未命名检查项' }}</h3>
                        <span :class="['status-pill', priorityClass(item.priority)]">{{ priorityText(item.priority) }}</span>
                      </div>
                      <p class="mt-2 text-sm leading-6 text-slate-600">{{ item.reason || '暂无审核说明。' }}</p>
                    </div>
                    <div class="shrink-0 border border-slate-200 bg-slate-50 px-3 py-2 text-center">
                      <p class="text-xs font-medium text-slate-500">评分</p>
                      <p class="mt-1 text-xl font-semibold text-slate-950">{{ formatScore(item.score) }}</p>
                    </div>
                  </div>
                  <div class="mt-4 grid gap-4 lg:grid-cols-3">
                    <div>
                      <p class="text-xs font-semibold text-slate-500">缺失字段</p>
                      <div v-if="item.missing_fields?.length" class="mt-2 flex flex-wrap gap-2">
                        <span v-for="field in item.missing_fields" :key="field" class="inline-flex min-h-8 max-w-full items-center border border-red-200 bg-red-50 px-2.5 py-1 text-xs font-medium leading-5 text-red-700">{{ field }}</span>
                      </div>
                      <p v-else class="mt-2 text-sm text-slate-500">暂无缺失字段。</p>
                    </div>
                    <div>
                      <p class="text-xs font-semibold text-slate-500">整改建议</p>
                      <ol v-if="item.suggestions?.length" class="mt-2 space-y-2">
                        <li v-for="(suggestion, idx) in item.suggestions" :key="idx" class="flex gap-2 border border-sky-200 bg-sky-50 px-3 py-2 text-sm leading-6 text-sky-950">
                          <span class="shrink-0 font-semibold">{{ idx + 1 }}.</span>
                          <span class="min-w-0 break-words">{{ suggestion }}</span>
                        </li>
                      </ol>
                      <p v-else class="mt-2 text-sm text-slate-500">暂无整改建议。</p>
                    </div>
                    <div>
                      <p class="text-xs font-semibold text-slate-500">扣分原因</p>
                      <ol v-if="item.deductions?.length" class="mt-2 space-y-2">
                        <li v-for="(deduction, idx) in item.deductions" :key="idx" class="flex gap-2 border border-amber-200 bg-amber-50 px-3 py-2 text-sm leading-6 text-amber-950">
                          <span class="shrink-0 font-semibold">{{ idx + 1 }}.</span>
                          <span class="min-w-0 break-words">{{ deduction.reason || '未给出原因' }}</span>
                        </li>
                      </ol>
                      <p v-else class="mt-2 text-sm text-slate-500">暂无扣分项。</p>
                    </div>
                  </div>
                </article>
              </div>
            </div>

            <ContactEditor
              v-else-if="workspaceTab === 'contacts'"
              ref="systemContactEditorRef"
              v-model="systemContacts"
              :loading="systemContactsLoading || systemContactsSaving"
              embedded
            >
              <template #footer>
                <div class="mt-4 flex flex-col gap-3 border-t border-slate-200 pt-4 sm:flex-row sm:items-center sm:justify-between">
                  <div>
                    <p v-if="systemContactsEmpty && !systemContactsLoading" class="mb-1 text-sm font-semibold text-slate-700">暂无负责人</p>
                    <p class="text-sm text-slate-500">{{ systemContactsStatusText }}</p>
                  </div>
                  <div class="flex flex-wrap gap-2">
                    <button type="button" class="h-9 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:text-slate-400" :disabled="!selectedSystemId || systemContactsLoading || systemContactsSaving" @click="loadSystemContacts(selectedSystemId)">
                      {{ systemContactsLoading ? '刷新中...' : '刷新负责人' }}
                    </button>
                    <button type="button" class="h-9 bg-teal-600 px-4 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:bg-slate-300" :disabled="!selectedSystemId || systemContactsLoading || systemContactsSaving" @click="saveSelectedSystemContacts">
                      {{ systemContactsSaving ? '保存中...' : '保存负责人' }}
                    </button>
                  </div>
                </div>
              </template>
            </ContactEditor>

            <div v-else-if="workspaceTab === 'notifications'" class="p-4 sm:p-5">
              <div class="mb-4 flex items-center justify-between">
                <div>
                  <h2 class="section-title">通知记录</h2>
                  <p class="muted mt-1">当前审核记录的邮件发送结果。</p>
                </div>
                <span class="status-pill bg-slate-100 text-slate-600">{{ notificationItems.length }} 条</span>
              </div>
              <div v-if="!selectedRunId" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">选择审核历史后查看通知状态。</div>
              <div v-else-if="notificationsLoading" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">正在加载通知状态...</div>
              <div v-else-if="notificationsError" class="border border-red-200 bg-red-50 px-4 py-8 text-center text-sm text-red-700">{{ notificationsError }}</div>
              <div v-else-if="!notificationItems.length" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">暂无通知记录。</div>
              <div v-else class="grid gap-3 lg:grid-cols-2">
                <article v-for="item in notificationItems" :key="`${item.email}-${item.sent_at || item.status}`" class="border border-slate-200 bg-white px-4 py-3" data-motion-item>
                  <div class="flex items-start justify-between gap-3">
                    <p class="min-w-0 break-words text-sm font-semibold text-slate-950">{{ notificationRecipientText(item) }}</p>
                    <span :class="['status-pill shrink-0', item.status === 'sent' ? 'bg-emerald-50 text-emerald-700' : item.status === 'failed' ? 'bg-red-50 text-red-700' : 'bg-amber-50 text-amber-700']">{{ notificationStatusText(item.status) }}</span>
                  </div>
                  <p class="mt-2 text-xs text-slate-500">{{ formatDate(item.sent_at) }}</p>
                  <p v-if="item.status === 'failed' && item.error_message" class="mt-2 break-words text-sm text-red-700">发送失败：{{ item.error_message }}</p>
                </article>
              </div>
            </div>

            <div v-else-if="workspaceTab === 'handover'" class="p-4 sm:p-5">
              <HandoverEmailWorkspace v-if="selectedRunId && selectedSystemId && selectedRun?.status === 'passed'" ref="handoverWorkspaceRef" :key="selectedRunId" :run-id="selectedRunId" :system-id="selectedSystemId" />
              <div v-else class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">只有审核通过的轮次可以创建确认交维邮件。</div>
            </div>

            <div v-else class="p-4 sm:p-5">
              <div v-if="rawLoading" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">正在加载原始 JSON...</div>
              <div v-else-if="!rawPayload" class="border border-slate-200 bg-slate-50 px-4 py-8 text-center text-sm text-slate-500">暂无原始 JSON。</div>
              <div v-else class="flex flex-col gap-3">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <select v-model="jsonMode" class="h-9 border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-600 outline-none">
                    <option value="raw">raw_report</option>
                    <option value="merged">merged_report</option>
                  </select>
                  <div class="flex flex-wrap gap-2">
                    <button type="button" class="h-9 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100" @click="copyJson">复制 JSON</button>
                    <button type="button" class="h-9 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100" @click="downloadJson">下载 JSON</button>
                  </div>
                </div>
                <pre class="max-h-[680px] overflow-auto border border-slate-200 bg-slate-950 p-4 text-xs leading-5 text-slate-100">{{ formattedJson }}</pre>
              </div>
            </div>
            </div>
            </Transition>
          </section>
          </div>
          </Transition>
        </section>
      </div>
    </div>
  </main>
</template>

<script setup>
import { computed, defineAsyncComponent, nextTick, onMounted, ref } from 'vue'
import { animate, stagger } from 'motion'
import { Check, Pencil, X } from 'lucide-vue-next'
import ContactEditor from './components/ContactEditor.vue'
import UploadZone from './components/UploadZone.vue'
import ReviewResult from './components/ReviewResult.vue'
import ExtractedInformation from './components/ExtractedInformation.vue'
import ReportDownloadMenu from './components/ReportDownloadMenu.vue'
import ReviewTaskStatus from './components/ReviewTaskStatus.vue'
import { useReviewTasks } from './composables/useReviewTasks'
import {
  downloadReviewRunPdf,
  downloadReviewRunXlsx,
  fetchReviewRun,
  fetchReviewRunRaw,
  fetchRunNotifications,
  fetchSystemContacts,
  fetchSystemRuns,
  fetchSystems,
  forcePassSystem,
  recheckSystem,
  reviewExistingSystemFull,
  saveSystemAlias,
  saveSystemContacts,
  uploadFullReview,
} from './api'

const HandoverEmailWorkspace = defineAsyncComponent(() => import('./components/HandoverEmailWorkspace.vue'))

const systems = ref([])
const runs = ref([])
const selectedSystemId = ref(null)
const selectedRunId = ref(null)
const activeView = ref('upload')
const currentReport = ref(null)
const rawPayload = ref(null)
const rawPayloadRunId = ref(null)
const currentFileName = ref('')
const contactEditorRef = ref(null)
const systemContactEditorRef = ref(null)
const handoverWorkspaceRef = ref(null)
const uploadContacts = ref([createBlankContact()])
const systemContacts = ref([createBlankContact()])
const systemContactsLoading = ref(false)
const systemContactsSaving = ref(false)
const systemContactsMessage = ref('')
const systemContactsEmpty = ref(false)
const notificationItems = ref([])
const notificationRunId = ref(null)
const notificationsLoading = ref(false)
const notificationsError = ref('')
const errorMessage = ref('')
const reviewSubmitting = ref(false)
const forcePassConfirming = ref(false)
const forcePassSubmitting = ref(false)
const forcePassError = ref('')
const systemsLoading = ref(false)
const runsLoading = ref(false)
const detailLoading = ref(false)
const rawLoading = ref(false)
const reportDownloadingFormats = ref({ pdf: false, xlsx: false })
const reportDownloadError = ref('')
const systemAliasEditing = ref(false)
const systemAliasSaving = ref(false)
const systemAliasDraft = ref('')
const systemAliasError = ref('')
const systemAliasInputRef = ref(null)
const workspaceTab = ref('report')
const workspaceTabTransition = ref('workspace-tab-forward')
const reviewActionMode = ref(null)
const jsonMode = ref('raw')

const {
  activeTasks: activeReviewTasks,
  recentTasks: recentReviewTasks,
  tasksError: reviewTasksError,
  latestAnnouncement: reviewTaskAnnouncement,
  start: startReviewTasks,
  registerTask: registerReviewTask,
  refreshActive: refreshActiveReviewTasks,
  refreshRecent: refreshRecentReviewTasks,
} = useReviewTasks({ onTaskTerminal: handleReviewTaskTerminal })

const entityInformationEnabled = __ENTITY_INFORMATION_ENABLED__
const workspaceTabs = [
  { label: '审核报告', value: 'report' },
  ...(entityInformationEnabled ? [{ label: '信息提取', value: 'extracted' }] : []),
  { label: '整改清单', value: 'rectification' },
  { label: '负责人', value: 'contacts' },
  { label: '通知记录', value: 'notifications' },
  { label: '确认交维邮件', value: 'handover' },
  { label: '原始 JSON', value: 'json' },
]

const workspaceTabOrder = Object.fromEntries(
  workspaceTabs.map((tab, index) => [tab.value, index]),
)

const viewTransitionName = computed(() => (
  activeView.value === 'upload' ? 'workspace-view-backward' : 'workspace-view-forward'
))

const workspaceTransitionName = computed(() => workspaceTabTransition.value)

const selectedSystem = computed(() => systems.value.find((item) => item.id === selectedSystemId.value) || null)

const selectedRun = computed(() => runs.value.find((item) => item.id === selectedRunId.value) || null)

const selectedSystemMeta = computed(() => {
  if (!selectedSystem.value) return '选择左侧系统后查看概览和审核历史。'
  const parts = []
  if (selectedSystem.value.system_alias) {
    parts.push(`原名称：${selectedSystem.value.system_name || '未知系统'}`)
  }
  parts.push(`${selectedSystem.value.domain || '-'} 域`)
  parts.push(`最近审核 ${formatDate(selectedSystem.value.latest_review_at)}`)
  return parts.join(' · ')
})

const systemContactsStatusText = computed(() => {
  if (systemContactsLoading.value) return '正在加载负责人...'
  if (systemContactsSaving.value) return '正在保存负责人...'
  if (systemContactsMessage.value) return systemContactsMessage.value
  if (systemContactsEmpty.value) return '填写上方空白行后保存即可。'
  return '修改后请保存，只有启用负责人会收到通知。'
})

const uploadPageHint = computed(() => {
  return '上传一个新的交维材料 ZIP，系统会自动识别系统名称和域类型，并保存为完整审核历史。 PS:每次提交的压缩包名称和文件夹尽量一致。'
})

const overviewMetrics = computed(() => {
  const summary = currentReport.value?.summary || {}
  return [
    {
      label: '审核次数',
      value: selectedSystem.value?.run_count ?? runs.value.length,
      hint: '完整审核和复审合计',
    },
    {
      label: '平均分',
      value: formatScore(selectedSystem.value?.latest_score),
      hint: selectedRun.value ? `当前第 ${selectedRun.value.run_no} 次` : '最新记录',
    },
    {
      label: '通过 / 未通过',
      value: `${summary.passed ?? selectedRun.value?.passed ?? 0}/${summary.failed ?? selectedRun.value?.failed ?? 0}`,
      hint: '当前报告统计',
    },
    {
      label: '最近审核',
      value: formatDate(selectedSystem.value?.latest_review_at),
      hint: selectedSystem.value?.domain || '-',
    },
  ]
})

const rectificationItems = computed(() => {
  const report = currentReport.value
  if (!report) return []
  if (Array.isArray(report.rectification_items)) {
    return report.rectification_items
  }
  return buildRectificationItems(report.check_results || [])
})

const formattedJson = computed(() => {
  if (!rawPayload.value) return ''
  const data = jsonMode.value === 'raw' ? rawPayload.value.raw_report : rawPayload.value.merged_report
  return JSON.stringify(data || {}, null, 2)
})

async function loadSystems(selectLatest = false) {
  if (!await flushHandoverIfNeeded()) return
  systemsLoading.value = true
  errorMessage.value = ''
  try {
    const data = await fetchSystems()
    systems.value = data.items || []
    if (selectLatest || !selectedSystemId.value || !systems.value.some((item) => item.id === selectedSystemId.value)) {
      selectedSystemId.value = systems.value[0]?.id || null
    }
    if (selectedSystemId.value) {
      await loadRuns(selectedSystemId.value, true)
      await loadSystemContacts(selectedSystemId.value)
    } else {
      runs.value = []
      selectedRunId.value = null
      currentReport.value = null
      rawPayload.value = null
      rawPayloadRunId.value = null
      resetNotifications()
      resetSystemContacts()
    }
  } catch (error) {
    errorMessage.value = readError(error, '系统列表加载失败。')
  } finally {
    systemsLoading.value = false
  }
}

async function selectSystem(systemId) {
  if (!await flushHandoverIfNeeded()) return
  activeView.value = 'system'
  if (selectedSystemId.value === systemId) return
  cancelSystemAliasEdit()
  reviewActionMode.value = null
  forcePassConfirming.value = false
  forcePassError.value = ''
  selectedSystemId.value = systemId
  await loadRuns(systemId, true)
  await loadSystemContacts(systemId)
}

async function openUploadPage() {
  if (!await flushHandoverIfNeeded()) return
  cancelSystemAliasEdit()
  reviewActionMode.value = null
  forcePassConfirming.value = false
  forcePassError.value = ''
  activeView.value = 'upload'
}

function toggleReviewAction(mode) {
  forcePassConfirming.value = false
  forcePassError.value = ''
  reviewActionMode.value = reviewActionMode.value === mode ? null : mode
}

function beginForcePass() {
  reviewActionMode.value = null
  forcePassError.value = ''
  forcePassConfirming.value = true
}

function cancelForcePass() {
  if (forcePassSubmitting.value) return
  forcePassConfirming.value = false
  forcePassError.value = ''
}

async function confirmForcePass() {
  if (!selectedSystemId.value || forcePassSubmitting.value) return
  forcePassError.value = ''
  forcePassSubmitting.value = true
  try {
    const result = await forcePassSystem(selectedSystemId.value)
    forcePassConfirming.value = false
    const data = await fetchSystems()
    systems.value = data.items || []
    await loadRuns(selectedSystemId.value, true)
    if (result?.message) {
      errorMessage.value = ''
    }
  } catch (error) {
    forcePassError.value = readError(error, '人工确认通过失败，请稍后重试。')
  } finally {
    forcePassSubmitting.value = false
  }
}

async function refreshSystemsSilently(affectedSystemId = null) {
  try {
    const data = await fetchSystems()
    systems.value = data.items || []
    if (!selectedSystemId.value || affectedSystemId !== selectedSystemId.value) return

    const previousRunId = selectedRunId.value
    const history = await fetchSystemRuns(selectedSystemId.value)
    runs.value = history.runs || []
    if (previousRunId && runs.value.some((run) => run.id === previousRunId)) {
      selectedRunId.value = previousRunId
    }
  } catch (error) {
    reviewTasksError.value = readError(error, '审核完成后的系统数据刷新失败。')
  }
}

async function beginSystemAliasEdit() {
  if (!selectedSystem.value) return
  systemAliasDraft.value = selectedSystem.value.system_alias || ''
  systemAliasError.value = ''
  systemAliasEditing.value = true
  await nextTick()
  systemAliasInputRef.value?.focus()
  systemAliasInputRef.value?.select()
}

function cancelSystemAliasEdit() {
  systemAliasEditing.value = false
  systemAliasDraft.value = ''
  systemAliasError.value = ''
}

async function saveSelectedSystemAlias() {
  if (!selectedSystem.value || systemAliasSaving.value) return
  const alias = systemAliasDraft.value.trim()
  if (alias.length > 255) {
    systemAliasError.value = '系统别名不能超过 255 个字符。'
    return
  }
  systemAliasSaving.value = true
  systemAliasError.value = ''
  try {
    const updated = await saveSystemAlias(selectedSystem.value.id, alias || null)
    const index = systems.value.findIndex((item) => item.id === updated.id)
    if (index >= 0) {
      systems.value[index] = { ...systems.value[index], ...updated }
    }
    systemAliasEditing.value = false
    systemAliasDraft.value = ''
  } catch (error) {
    systemAliasError.value = readError(error, '系统别名保存失败。')
  } finally {
    systemAliasSaving.value = false
  }
}

async function loadRuns(systemId, selectFirst = false) {
  runsLoading.value = true
  errorMessage.value = ''
  try {
    const data = await fetchSystemRuns(systemId)
    runs.value = data.runs || []
    selectedRunId.value = selectFirst ? runs.value[0]?.id || null : selectedRunId.value
    if (selectedRunId.value) {
      await loadRunDetail(selectedRunId.value)
    } else {
      currentReport.value = null
      rawPayload.value = null
      rawPayloadRunId.value = null
      resetNotifications()
    }
  } catch (error) {
    errorMessage.value = readError(error, '审核历史加载失败。')
  } finally {
    runsLoading.value = false
  }
}

async function loadSystemContacts(systemId) {
  if (!systemId) {
    resetSystemContacts()
    return
  }
  systemContactsLoading.value = true
  systemContactsMessage.value = ''
  try {
    const data = await fetchSystemContacts(systemId)
    systemContactsEmpty.value = !data.items?.length
    systemContacts.value = normalizeContactsForEditor(data.items || [])
    systemContactsMessage.value = systemContactsEmpty.value ? '' : '负责人已加载。'
  } catch (error) {
    systemContactsMessage.value = '负责人加载失败。'
    errorMessage.value = readError(error, '负责人加载失败。')
  } finally {
    systemContactsLoading.value = false
  }
}

async function saveSelectedSystemContacts() {
  if (!selectedSystemId.value) return
  errorMessage.value = ''
  const validation = systemContactEditorRef.value?.validate()
  if (!validation?.valid) {
    systemContactsMessage.value = '请检查负责人信息。'
    return
  }

  systemContactsSaving.value = true
  systemContactsMessage.value = ''
  try {
    await saveSystemContacts(selectedSystemId.value, validation.contacts)
    systemContactsMessage.value = '负责人已保存。'
    await loadSystemContacts(selectedSystemId.value)
  } catch (error) {
    systemContactsMessage.value = '负责人保存失败。'
    errorMessage.value = readError(error, '负责人保存失败。')
  } finally {
    systemContactsSaving.value = false
  }
}

async function selectRun(runId) {
  if (selectedRunId.value === runId) return
  if (!await flushHandoverIfNeeded()) return
  selectedRunId.value = runId
  await loadRunDetail(runId)
}

async function selectWorkspaceTab(tab) {
  if (tab === 'extracted' && !entityInformationEnabled) return
  if (tab === 'handover' && selectedRun.value?.status !== 'passed') return
  if (workspaceTab.value === tab) return
  if (!await flushHandoverIfNeeded()) return
  setWorkspaceTab(tab)
  if (tab === 'json') await loadRawJson()
}

function setWorkspaceTab(nextTab) {
  if (workspaceTab.value === nextTab) return
  const currentIndex = workspaceTabOrder[workspaceTab.value] ?? 0
  const nextIndex = workspaceTabOrder[nextTab] ?? currentIndex
  workspaceTabTransition.value = nextIndex >= currentIndex
    ? 'workspace-tab-forward'
    : 'workspace-tab-backward'
  workspaceTab.value = nextTab
}

async function loadRunDetail(runId) {
  detailLoading.value = true
  reportDownloadError.value = ''
  rawPayload.value = null
  rawPayloadRunId.value = null
  resetNotifications()
  errorMessage.value = ''
  try {
    const data = await fetchReviewRun(runId)
    currentReport.value = data.report
    if (!entityInformationEnabled && workspaceTab.value === 'extracted') {
      setWorkspaceTab('report')
    }
    if (workspaceTab.value === 'report' || workspaceTab.value === 'rectification') {
      setWorkspaceTab(data.run?.status === 'failed' ? 'rectification' : 'report')
    }
    if (workspaceTab.value === 'json') await loadRawJson(runId)
    await loadRunNotifications(runId)
  } catch (error) {
    errorMessage.value = readError(error, '报告详情加载失败。')
  } finally {
    detailLoading.value = false
  }
}

async function loadRawJson(runId = selectedRunId.value) {
  if (!runId) return
  if (rawPayload.value && rawPayloadRunId.value === runId) return
  rawLoading.value = true
  errorMessage.value = ''
  try {
    const payload = await fetchReviewRunRaw(runId)
    if (selectedRunId.value === runId) {
      rawPayload.value = payload
      rawPayloadRunId.value = runId
    }
  } catch (error) {
    rawPayloadRunId.value = null
    errorMessage.value = readError(error, '原始 JSON 加载失败。')
  } finally {
    rawLoading.value = false
  }
}

async function loadRunNotifications(runId = selectedRunId.value) {
  if (!runId) {
    resetNotifications()
    return
  }
  notificationsLoading.value = true
  notificationsError.value = ''
  try {
    const data = await fetchRunNotifications(runId)
    if (selectedRunId.value === runId) {
      notificationItems.value = data.items || []
      notificationRunId.value = runId
    }
  } catch (error) {
    if (selectedRunId.value === runId) {
      notificationItems.value = []
      notificationRunId.value = null
      notificationsError.value = readError(error, '通知状态加载失败。')
    }
  } finally {
    if (selectedRunId.value === runId) {
      notificationsLoading.value = false
    }
  }
}

async function handleUpload({ file, mode }) {
  errorMessage.value = ''
  currentFileName.value = file.name

  let contactsForSubmit = []
  if (mode === 'new') {
    const validation = contactEditorRef.value?.validate()
    if (!validation?.valid) {
      errorMessage.value = '请检查系统负责人。'
      return
    }
    contactsForSubmit = validation.contacts
  }

  reviewSubmitting.value = true
  try {
    let result
    if (mode === 'recheck') {
      result = await recheckSystem(selectedSystemId.value, file)
    } else if (mode === 'full') {
      result = await reviewExistingSystemFull(selectedSystemId.value, file)
    } else {
      result = await uploadFullReview(file, contactsForSubmit)
    }

    if (result.status === 'passed' && result.message && !result.task) {
      errorMessage.value = result.message
      return
    }
    if (!result.task?.id) {
      throw new Error('服务端未返回审核任务。')
    }
    await registerReviewTask(result.task)
    if (mode === 'new') {
      uploadContacts.value = [createBlankContact()]
    }
  } catch (error) {
    errorMessage.value = readError(error, '上传或审核失败，请稍后重试。')
  } finally {
    reviewSubmitting.value = false
  }
}

async function handleReviewTaskTerminal(task) {
  await refreshSystemsSilently(task.system_id)
}

async function refreshReviewTaskLists() {
  await Promise.all([
    refreshActiveReviewTasks(true),
    refreshRecentReviewTasks(),
  ])
}

function activeTaskForSystem(systemId) {
  return activeReviewTasks.value.find((task) => task.system_id === systemId) || null
}

async function viewTaskReport(task) {
  if (!task?.system_id || !task?.review_run_id) return
  if (!await flushHandoverIfNeeded()) return
  cancelSystemAliasEdit()
  reviewActionMode.value = null
  activeView.value = 'system'
  selectedSystemId.value = task.system_id
  selectedRunId.value = task.review_run_id
  await loadRuns(task.system_id, false)
}

async function resubmitTask(task) {
  if (task?.task_type === 'new_full') {
    await openUploadPage()
    return
  }
  if (!task?.system_id) return
  await selectSystem(task.system_id)
  reviewActionMode.value = task.task_type === 'recheck' ? 'recheck' : 'full'
}

async function copyJson() {
  if (!formattedJson.value) return
  try {
    await navigator.clipboard.writeText(formattedJson.value)
  } catch (_error) {
    errorMessage.value = '复制失败，请手动选择文本复制。'
  }
}

function downloadJson() {
  if (!formattedJson.value || !selectedRunId.value) return
  const mode = jsonMode.value === 'raw' ? 'raw' : 'merged'
  const blob = new Blob([formattedJson.value], { type: 'application/json;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `review-run-${selectedRunId.value}-${mode}.json`
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

async function downloadReport(format) {
  if (!selectedRunId.value || reportDownloadingFormats.value[format]) return
  if (!['pdf', 'xlsx'].includes(format)) return

  const runId = selectedRunId.value
  reportDownloadingFormats.value[format] = true
  reportDownloadError.value = ''
  try {
    const download = format === 'pdf' ? downloadReviewRunPdf : downloadReviewRunXlsx
    const { blob, filename } = await download(runId)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  } catch (error) {
    reportDownloadError.value = await readBlobError(
      error,
      `${format.toUpperCase()} 报告下载失败。`,
    )
  } finally {
    reportDownloadingFormats.value[format] = false
  }
}

function prefersReducedMotion() {
  return typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function runMotionAnimation(target, keyframes, options) {
  try {
    return animate(target, keyframes, options)
  } catch (error) {
    console.warn('Motion animation skipped:', error)
    return null
  }
}

function animateMotionItems(root) {
  if (prefersReducedMotion() || !root?.querySelectorAll) return
  const items = Array.from(root.querySelectorAll('[data-motion-item]'))
  if (!items.length) return
  runMotionAnimation(
    items,
    { opacity: [0, 1], y: [10, 0] },
    { duration: 0.32, delay: stagger(0.045) },
  )
}

function statusText(status) {
  if (status === 'passed') return '通过'
  if (status === 'failed') return '未通过'
  if (status === 'reviewing') return '审核中'
  return '未知'
}

function statusClass(status) {
  if (status === 'passed') return 'bg-emerald-50 text-emerald-700'
  if (status === 'failed') return 'bg-red-50 text-red-700'
  if (status === 'reviewing') return 'bg-sky-50 text-sky-700'
  return 'bg-slate-100 text-slate-600'
}

function reviewTypeText(type) {
  if (type === 'recheck') return '复审'
  if (type === 'force_pass') return '人工确认通过'
  return '完整审核'
}

function notificationStatusText(status) {
  if (status === 'sent') return '已发送'
  if (status === 'failed') return '发送失败'
  if (status === 'skipped') return '已跳过'
  if (status === 'pending') return '待发送'
  return '未知'
}

function notificationRecipientText(item) {
  const email = item?.email || ''
  const contact = systemContacts.value.find((candidate) => {
    return candidate.email?.toLowerCase() === email.toLowerCase()
  })
  const name = contact?.name?.trim()
  return name ? `${name} ${email}` : email || '未知收件人'
}

function priorityText(priority) {
  if (priority === 'high') return '高优先级'
  if (priority === 'medium') return '中优先级'
  if (priority === 'low') return '低优先级'
  return '未分级'
}

function priorityClass(priority) {
  if (priority === 'high') return 'bg-red-50 text-red-700'
  if (priority === 'medium') return 'bg-amber-50 text-amber-700'
  if (priority === 'low') return 'bg-sky-50 text-sky-700'
  return 'bg-slate-100 text-slate-600'
}

function buildRectificationItems(checkResults) {
  return checkResults
    .filter((item) => (item.pass ?? item.passed) !== true)
    .map((item) => {
      const missingFields = ensureArray(item.missing_fields)
      const score = toOptionalScore(item.score)
      return {
        item_name: item.item_name || '未命名检查项',
        priority: rectificationPriority(score, missingFields),
        score,
        missing_fields: missingFields,
        suggestions: dedupeTextList(ensureArray(item.suggestions)),
        deductions: ensureArray(item.deductions),
        reason: item.reason || '',
      }
    })
    .sort(rectificationSort)
}

function rectificationPriority(score, missingFields) {
  if (score === null || score < 60 || missingFields.length >= 3) return 'high'
  if (score < 80 || missingFields.length) return 'medium'
  return 'low'
}

function rectificationSort(a, b) {
  const priorityOrder = { high: 0, medium: 1, low: 2 }
  const aPriority = priorityOrder[a.priority] ?? 3
  const bPriority = priorityOrder[b.priority] ?? 3
  if (aPriority !== bPriority) return aPriority - bPriority

  const aScore = a.score ?? -1
  const bScore = b.score ?? -1
  if (aScore !== bScore) return aScore - bScore

  const missingDiff = (b.missing_fields?.length || 0) - (a.missing_fields?.length || 0)
  if (missingDiff !== 0) return missingDiff

  return String(a.item_name || '').localeCompare(String(b.item_name || ''), 'zh-CN')
}

function ensureArray(value) {
  if (Array.isArray(value)) return value
  if (value === undefined || value === null) return []
  return [value]
}

function dedupeTextList(values) {
  const seen = new Set()
  const result = []
  values.forEach((value) => {
    const text = String(value || '').trim()
    if (!text || seen.has(text)) return
    seen.add(text)
    result.push(text)
  })
  return result
}

function toOptionalScore(value) {
  if (value === undefined || value === null || Number.isNaN(Number(value))) return null
  return Number(value)
}

function formatScore(value) {
  if (value === undefined || value === null || Number.isNaN(Number(value))) return '-'
  return Number(value).toFixed(1)
}

function formatDate(value) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '-'
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function readError(error, fallback) {
  const detail = error?.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.message || detail?.detail || error.message || fallback
}

async function readBlobError(error, fallback) {
  const data = error?.response?.data
  if (data instanceof Blob) {
    try {
      const text = await data.text()
      const parsed = JSON.parse(text)
      return typeof parsed.detail === 'string' ? parsed.detail : fallback
    } catch (_error) {
      return fallback
    }
  }
  return readError(error, fallback)
}

function createBlankContact() {
  return {
    name: '',
    email: '',
    role: '',
    phone: '',
    enabled: true,
  }
}

function normalizeContactsForEditor(items) {
  if (!Array.isArray(items) || !items.length) return [createBlankContact()]
  return items.map((item) => ({
    name: item.name || '',
    email: item.email || '',
    role: item.role || '',
    phone: item.phone || '',
    enabled: item.enabled !== false,
  }))
}

function resetSystemContacts() {
  systemContacts.value = [createBlankContact()]
  systemContactsMessage.value = ''
  systemContactsEmpty.value = false
}

function resetNotifications() {
  notificationItems.value = []
  notificationRunId.value = null
  notificationsError.value = ''
  notificationsLoading.value = false
}

async function flushHandoverIfNeeded() {
  if (workspaceTab.value !== 'handover' || !handoverWorkspaceRef.value) return true
  return handoverWorkspaceRef.value.ensureSaved()
}

onMounted(async () => {
  if (!prefersReducedMotion()) {
    runMotionAnimation(
      '.motion-enter',
      { opacity: [0, 1], y: [10, 0] },
      { duration: 0.45, delay: stagger(0.08) },
    )
  }
  await loadSystems(true)
  await startReviewTasks()
  await nextTick()
  animateMotionItems(document.querySelector('main'))
})
</script>
