<template>
  <section class="settings-shell min-w-0" aria-labelledby="settings-title">
    <!-- 顶部通栏（严格对齐 127.0.0.1:8000/settings .page-header-row） -->
    <header class="settings-header-row">
      <div class="flex min-w-0 flex-wrap items-center gap-2.5">
        <h1 id="settings-title" class="text-[22px] font-bold leading-tight tracking-[-0.02em] text-[#0f172a]">
          设置
        </h1>

        <!-- 状态胶囊组 -->
        <div v-if="settings" class="flex flex-wrap items-center gap-1.5">
          <span class="app-pill" :class="aiosConfigured ? 'app-pill--ok' : 'app-pill--muted'">
            AIOS {{ aiosConfigured ? '已配置' : '未配置' }}
          </span>
          <span class="app-pill" :class="aiosProbeClass">
            AIOS 试调 {{ aiosProbeInfo.label }}
          </span>
          <span class="app-pill" :class="mailReady ? 'app-pill--ok' : 'app-pill--muted'">
            SMTP {{ mailReady ? '已就绪' : '未配置' }}
          </span>
          <span v-if="totalPendingCount > 0" class="app-pill app-pill--warn">
            {{ totalPendingCount }} 项待生效
          </span>
          <span v-if="dirty" class="app-pill app-pill--blue">
            {{ edits.length }} 项未保存
          </span>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <!-- 紧凑搜索框 -->
        <div class="relative w-52 sm:w-60">
          <label for="settings-search" class="sr-only">查找设置</label>
          <Search :size="14" class="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
          <input
            id="settings-search"
            v-model="search"
            type="search"
            placeholder="检索配置名称或变量名..."
            class="settings-search-input w-full pl-8"
            :class="search ? 'pr-7' : 'pr-2.5'"
            :disabled="!settings"
          >
          <button
            v-if="search"
            type="button"
            class="absolute right-1.5 top-1/2 inline-flex size-5 -translate-y-1/2 items-center justify-center rounded text-slate-400 hover:bg-slate-200/70 hover:text-slate-600"
            aria-label="清空搜索"
            @click="search = ''"
          >
            <X :size="12" />
          </button>
        </div>

        <button type="button" class="settings-soft-btn" @click="openHistory">
          <History :size="14" />
          <span>修改历史</span>
        </button>
        <button
          type="button"
          class="settings-soft-btn"
          :disabled="Boolean(busy) || dirty"
          :title="dirty ? '保存或取消修改后即可重新读取 .env' : '重新读取服务器 .env 文件'"
          @click="reload"
        >
          <RefreshCw :size="14" :class="busy === 'reload' && 'animate-spin'" />
          <span>{{ busy === 'reload' ? '读取中…' : '重新读取' }}</span>
        </button>
      </div>
    </header>

    <!-- 顶部全局状态/报错条 -->
    <div v-if="reloadProblem" ref="reloadAlert" class="settings-alert mt-3" role="alert" tabindex="-1">
      <div class="flex items-start gap-2">
        <AlertCircle :size="15" class="mt-0.5 shrink-0 text-rose-500" />
        <div class="min-w-0 flex-1">
          <p class="font-medium">{{ reloadProblem.message }}</p>
          <ul v-if="Object.keys(reloadProblem.fields).length" class="mt-1 list-inside list-disc space-y-0.5 text-xs">
            <li v-for="(message, key) in reloadProblem.fields" :key="key">
              <code class="rounded bg-rose-100/80 px-1 py-0.5 font-mono">{{ key }}</code> {{ message }}
            </li>
          </ul>
        </div>
      </div>
    </div>

    <div
      v-else-if="reloadStatus?.status && reloadStatus.status !== 'ok' || reloadStatus?.message"
      class="mt-3 flex items-center gap-2 rounded-xl border border-blue-200/75 bg-blue-50/70 px-3.5 py-2 text-xs text-blue-800 [overflow-wrap:anywhere]"
      role="status"
    >
      <CheckCircle2 :size="14" class="shrink-0 text-blue-600" />
      <span>
        <strong class="font-semibold">.env 重载：</strong>
        {{ reloadStatus.message || resultStatus(reloadStatus.status) }}
      </span>
    </div>

    <!-- 搜索结果浮层列表 -->
    <section v-if="keyword" aria-label="搜索结果" class="settings-card mt-3 !p-2.5">
      <div class="flex items-center justify-between px-2 pb-1.5 text-xs text-slate-500">
        <span>匹配结果</span>
        <span class="num font-semibold text-slate-700">{{ matches.length }} 项</span>
      </div>
      <p v-if="!matches.length" class="px-2 py-3 text-center text-xs text-slate-500" role="status">
        没有找到匹配“{{ search.trim() }}”的设置项。
      </p>
      <ul v-else class="max-h-60 divide-y divide-slate-100 overflow-y-auto">
        <li v-for="match in matches" :key="`${match.group.key}-${match.field.key}`">
          <button
            type="button"
            class="flex w-full items-center justify-between gap-3 rounded-lg px-2.5 py-2 text-left transition-colors hover:bg-[#eff6ff] disabled:opacity-50"
            :disabled="pendingOperation"
            @click="openMatch(match)"
          >
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-2">
                <span class="text-[13px] font-semibold text-slate-800 [overflow-wrap:anywhere]">{{ match.field.label || match.field.key }}</span>
                <span class="source-tag-inline">{{ groupLabel(match.group.key) }}</span>
              </div>
              <code class="mt-0.5 block font-mono text-[11px] text-slate-500 [overflow-wrap:anywhere]">{{ match.field.key }}</code>
            </div>
            <ChevronRight :size="14" class="shrink-0 text-slate-400" />
          </button>
        </li>
      </ul>
    </section>

    <!-- 双栏工作区（严格对齐 .settings-workbench：224px 左侧粘性导航 + 右侧独立卡片栈） -->
    <div class="settings-workbench">
      <!-- 桌面端左侧粘性配置项导航 -->
      <nav class="settings-subnav hidden lg:block" aria-label="设置分组">
        <div class="mb-2 flex items-center justify-between px-2 pt-0.5">
          <span class="text-[12px] font-semibold tracking-wide text-[#64748b]">配置项</span>
          <span class="num inline-flex h-[18px] min-w-[20px] items-center justify-center rounded-full bg-[#f1f5f9] px-1.5 text-[11px] font-semibold text-[#475569]">
            {{ Object.keys(SETTINGS_GROUPS).length }}
          </span>
        </div>

        <div class="flex flex-col gap-1">
          <button
            v-for="(label, key) in SETTINGS_GROUPS"
            :key="key"
            type="button"
            class="settings-subnav__item"
            :class="key === groupKey && 'is-active'"
            :data-active="key === groupKey"
            :aria-current="key === groupKey ? 'page' : undefined"
            :disabled="pendingOperation"
            @click="$emit('select-group', key)"
          >
            <component :is="GROUP_ICONS[key] || SlidersHorizontal" :size="15" class="settings-subnav__icon" />
            <span class="min-w-0 flex-1 text-left">
              <span class="block truncate text-[13.5px] font-semibold leading-snug">{{ groupLabel(key) }}</span>
              <span class="mt-0.5 block truncate text-[11.5px] leading-tight text-[#64748b]">{{ groupShortDesc(key) }}</span>
            </span>
            <span
              class="settings-subnav__dot"
              :class="groupDotClass(key)"
              :title="groupDotTitle(key)"
            />
          </button>
        </div>
      </nav>

      <!-- 窄屏横向滚动胶囊导航 -->
      <div class="flex flex-wrap gap-1.5 lg:hidden" role="tablist" aria-label="设置分组">
        <button
          v-for="(label, key) in SETTINGS_GROUPS"
          :key="key"
          type="button"
          class="inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition-colors"
          :class="key === groupKey
            ? 'border-[#bfdbfe] bg-[#eff6ff] text-[#1e40af]'
            : 'border-slate-200/80 bg-white/80 text-slate-600 hover:bg-slate-100'"
          :disabled="pendingOperation"
          @click="$emit('select-group', key)"
        >
          <component :is="GROUP_ICONS[key] || SlidersHorizontal" :size="13" />
          {{ groupLabel(key) }}
        </button>
      </div>

      <!-- 右侧内容列（每个配置区块与测试区均为独立轻量卡片 .settings-card） -->
      <div class="min-w-0 space-y-3.5" :aria-busy="Boolean(busy)">
        <!-- 加载骨架屏 -->
        <div v-if="!settings && !loadError" class="settings-card space-y-4" role="status" aria-label="正在读取设置">
          <div class="flex items-center gap-3 border-b border-slate-100 pb-3">
            <div class="loading-pulse size-8 rounded-lg" />
            <div class="space-y-1.5">
              <div class="loading-pulse h-4 w-32 rounded" />
              <div class="loading-pulse h-3 w-56 rounded" />
            </div>
          </div>
          <div class="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div v-for="n in 4" :key="n" class="space-y-1.5">
              <div class="loading-pulse h-3.5 w-24 rounded" />
              <div class="loading-pulse h-9 w-full rounded-lg" />
            </div>
          </div>
        </div>

        <!-- 加载失败 -->
        <div v-if="loadError" class="settings-alert flex flex-wrap items-center justify-between gap-2" role="alert">
          <span class="flex items-center gap-2">
            <AlertCircle :size="15" class="shrink-0 text-rose-500" />
            {{ loadError }}
          </span>
          <button type="button" class="settings-soft-btn" :disabled="Boolean(busy)" @click="load">
            <RefreshCw :size="13" />
            重新读取设置
          </button>
        </div>

        <!-- 空分组 -->
        <div v-if="settings && !group" class="settings-card py-8 text-center text-sm text-slate-500">
          该分组当前没有可用设置。
        </div>

        <template v-if="group">
          <!-- 保存冲突/错误提示 -->
          <div v-if="saveError" ref="saveAlert" class="settings-alert" role="alert" tabindex="-1">
            <div class="flex items-start gap-2">
              <AlertCircle :size="15" class="mt-0.5 shrink-0 text-rose-500" />
              <div class="min-w-0 flex-1">
                <p class="font-medium">{{ saveError.message }}</p>
                <div v-if="saveError.conflict" class="mt-2 flex flex-wrap items-center gap-2 text-xs">
                  <span>草稿已保留。重新读取后请核对最新值，再保存修改。</span>
                  <button type="button" class="settings-soft-btn" :disabled="Boolean(busy)" @click="load">
                    重新读取并保留草稿
                  </button>
                </div>
              </div>
            </div>
          </div>

          <!-- 保存成功通知 -->
          <div
            v-if="saveNotice"
            class="flex items-center gap-2 rounded-xl border border-[#a7f3d0] bg-[#ecfdf5] px-4 py-2.5 text-xs font-medium text-[#047857]"
            role="status"
          >
            <CheckCircle2 :size="14" class="shrink-0" />
            <span>{{ saveNotice.message || SAVE_MESSAGES[saveNotice.section] }}</span>
          </div>

          <!-- 部署形态 + 容器托管参数（只读字段独立于编辑区） -->
          <DeploymentOverview
            v-if="groupKey === 'deployment'"
            :mode="deploymentMode"
            :fields="managedFields"
          />

          <!-- AIOS 只显示后端下发的配置状态和最近一次主动试调，不提供旧模型直连输入 -->
          <section
            v-if="groupKey === 'review_ai'"
            class="settings-card"
            aria-labelledby="settings-aios-title"
          >
            <header class="settings-card__head !mb-3.5 !pb-3">
              <div class="flex min-w-0 items-start gap-3">
                <div class="settings-card__icon">
                  <Sparkles :size="16" />
                </div>
                <div class="min-w-0">
                  <h2 id="settings-aios-title" class="text-[16px] font-bold leading-snug tracking-[-0.01em] text-[#0f172a]">
                    AIOS 服务
                  </h2>
                  <p class="mt-0.5 text-[12px] leading-relaxed text-[#64748b]">
                    审核、摘要与交接预填统一经平台内部的 AIOS 适配服务。此处只显示部署配置状态和最近一次主动试调结果；打开页面或轮询不会触发推理。
                  </p>
                </div>
              </div>
              <span class="app-pill" :class="aiosConfigured ? 'app-pill--ok' : 'app-pill--muted'">
                部署配置：{{ aiosConfigured ? '已配置' : '未配置' }}
              </span>
            </header>

            <dl class="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <div class="rounded-xl border border-slate-200/80 bg-[#f8fafc]/70 px-3.5 py-2.5">
                <dt class="text-[11.5px] font-medium text-[#64748b]">服务配置</dt>
                <dd class="mt-0.5 text-[13px] font-semibold text-[#0f172a]">
                  {{ aiosConfigured ? '已配置' : '未配置' }}
                </dd>
              </div>
              <div class="rounded-xl border border-slate-200/80 bg-[#f8fafc]/70 px-3.5 py-2.5">
                <dt class="text-[11.5px] font-medium text-[#64748b]">交接预填</dt>
                <dd class="mt-0.5 text-[13px] font-semibold text-[#0f172a]">
                  {{ aiosHandoverEnabled ? '已开启' : '未开启' }}
                </dd>
              </div>
              <div class="rounded-xl border border-slate-200/80 bg-[#f8fafc]/70 px-3.5 py-2.5">
                <dt class="text-[11.5px] font-medium text-[#64748b]">最近试调</dt>
                <dd class="mt-1">
                  <span class="app-pill" :class="aiosProbeClass">{{ aiosProbeInfo.label }}</span>
                </dd>
              </div>
              <div class="rounded-xl border border-slate-200/80 bg-[#f8fafc]/70 px-3.5 py-2.5">
                <dt class="text-[11.5px] font-medium text-[#64748b]">试调时间</dt>
                <dd class="num mt-0.5 text-[13px] font-semibold text-[#0f172a]">{{ aiosProbeTime }}</dd>
              </div>
            </dl>

            <p v-if="aiosProbe.message" class="settings-note mt-3 [overflow-wrap:anywhere]" role="status">
              <Info :size="14" class="mt-0.5 shrink-0 text-slate-400" />
              <span class="min-w-0 flex-1">{{ aiosProbe.message }}</span>
            </p>

            <div class="mt-3 flex flex-wrap items-center gap-2.5">
              <button type="button" class="settings-soft-btn" :disabled="Boolean(busy)" @click="runTest">
                <FlaskConical :size="14" class="text-[#2563eb]" />
                <span>{{ busy === 'test' ? '试调中…' : '发起 AIOS 试调' }}</span>
              </button>
              <span class="text-[12px] text-[#64748b]">
                只发送固定合成题并核对返回 JSON；不会保存设置，也不会发送真实材料。
              </span>
            </div>

            <div v-if="testError && testError.probe !== DOCUMENT_SERVICE_PROBE" ref="testAlert" class="settings-alert mt-3" role="alert" tabindex="-1">
              <div class="flex items-start gap-2">
                <AlertCircle :size="15" class="mt-0.5 shrink-0 text-rose-500" />
                <span>{{ testError.message }}</span>
              </div>
            </div>

            <div
              v-if="testOutcome && testOutcome.probe !== DOCUMENT_SERVICE_PROBE"
              class="mt-3 break-words rounded-xl border px-3.5 py-2.5 text-xs"
              :class="testOutcomeClass"
              role="status"
            >
              <div class="flex items-center gap-1.5 font-semibold">
                <CheckCircle2 v-if="isSuccessStatus(testOutcome.status)" :size="14" class="shrink-0 text-emerald-600" />
                <AlertCircle v-else :size="14" class="shrink-0 text-rose-500" />
                <span>AIOS 试调 · {{ resultStatus(testOutcome.status) }}</span>
              </div>
              <p v-if="testOutcome.message" class="mt-1 leading-relaxed opacity-90">{{ testOutcome.message }}</p>
            </div>
          </section>

          <!-- 每个配置区块独立成卡片（头部直接带图标 + 状态胶囊 + 取消修改 + 蓝色保存按钮） -->
          <section
            v-for="(section, sIndex) in sections"
            :key="section.key"
            class="settings-card"
            :aria-labelledby="`settings-section-${section.key}`"
          >
            <!-- 卡片头部（完全复刻 .settings-card__head） -->
            <header class="settings-card__head">
              <div class="flex min-w-0 items-start gap-3">
                <div class="settings-card__icon">
                  <component :is="GROUP_ICONS[groupKey] || SlidersHorizontal" :size="16" />
                </div>
                <div class="min-w-0">
                  <h2 :id="`settings-section-${section.key}`" class="text-[16px] font-bold leading-snug tracking-[-0.01em] text-[#0f172a]">
                    {{ sections.length === 1 ? sectionSingleTitle(groupKey) : `${groupLabel(groupKey)} · ${section.title}` }}
                  </h2>
                  <p class="mt-0.5 text-[12px] leading-relaxed text-[#64748b]">
                    {{ sectionDescription(section.key, sIndex) }}
                  </p>
                </div>
              </div>

              <div class="flex shrink-0 flex-wrap items-center gap-2">
                <span
                  v-if="sIndex === 0"
                  class="app-pill"
                  :class="pendingFields > 0 ? 'app-pill--warn' : 'app-pill--ok'"
                >
                  <span class="size-1.5 rounded-full" :class="pendingFields > 0 ? 'bg-amber-500' : 'bg-emerald-500'" />
                  {{ pendingFields > 0 ? `${pendingFields} 项待生效` : '已就绪' }}
                </span>
                <button
                  v-if="sectionEditCount(section.key) > 0 || (section === sections.at(-1) && dirty)"
                  type="button"
                  class="settings-text-btn"
                  :disabled="!dirty || Boolean(busy)"
                  @click="discard"
                >
                  <RotateCcw :size="13" />
                  <span>取消修改</span>
                </button>
                <button
                  type="button"
                  class="settings-primary-btn"
                  :disabled="saveDisabled(section.key)"
                  @click="save(section.key)"
                >
                  {{ saveLabel(section.key) }}
                </button>
              </div>
            </header>

            <!-- 表单字段网格 -->
            <div class="space-y-4">
              <div v-for="block in section.blocks" :key="block.key" class="space-y-4">
                <h3 v-if="block.title" class="border-t border-slate-100 pt-3.5 text-[14px] font-semibold text-[#334155]">
                  {{ block.title }}
                </h3>

                <div v-if="block.common.length" class="grid grid-cols-1 gap-x-4 gap-y-4 md:grid-cols-2">
                  <SettingsField
                    v-for="field in block.common"
                    :key="field.key"
                    :field="field"
                    :draft="drafts[field.key]"
                    :error="fieldError(field.key)"
                    :busy="Boolean(busy)"
                    :force-locked="serviceFieldLocked(field)"
                    @change="handleFieldChange(field.key, $event)"
                  />
                </div>

                <div v-if="block.key.endsWith('-service') && servicePairingWarning" class="settings-note flex-wrap" role="status">
                  <Info :size="14" class="mt-0.5 shrink-0 text-amber-500" />
                  <span class="min-w-0 flex-1">{{ servicePairingWarning }}</span>
                  <button
                    v-if="canRestoreServicePair"
                    type="button"
                    class="w-full text-left text-[12px] font-semibold text-[#2563eb] underline underline-offset-2 disabled:opacity-45 sm:w-auto sm:shrink-0"
                    :disabled="Boolean(busy)"
                    @click="restoreServicePair"
                  >
                    地址与 Token 一起恢复文件配置
                  </button>
                </div>

                <div v-if="block.key.endsWith('-service') && serviceReuseNote" class="settings-note flex-wrap" role="status">
                  <Info :size="14" class="mt-0.5 shrink-0 text-slate-400" />
                  <span class="min-w-0 flex-1">{{ serviceReuseNote }}</span>
                </div>

                <!-- 高级参数子面板（轻量化展开，无厚重嵌套框） -->
                <details
                  v-if="block.advanced.length"
                  class="settings-subpanel"
                  :open="expanded[block.key]"
                  @toggle="expanded[block.key] = $event.target.open"
                >
                  <summary class="flex cursor-pointer list-none items-center justify-between gap-2 py-1 text-[13.5px] font-semibold text-[#334155] hover:text-[#0f172a]">
                    <span class="inline-flex items-center gap-1.5">
                      <ChevronRight
                        :size="14"
                        class="text-slate-400 transition-transform duration-150"
                        :class="expanded[block.key] && 'rotate-90 text-[#2563eb]'"
                      />
                      <span>高级参数</span>
                      <span class="num rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-500">
                        {{ block.advanced.length }}
                      </span>
                    </span>
                    <span class="text-[12px] font-normal text-[#64748b]">
                      {{ expanded[block.key] ? '点击收起' : '展开配置并发、超时与高级项' }}
                    </span>
                  </summary>
                  <div class="mt-3.5 grid grid-cols-1 gap-x-4 gap-y-4 md:grid-cols-2">
                    <SettingsField
                      v-for="field in block.advanced"
                      :key="field.key"
                      :field="field"
                      :draft="drafts[field.key]"
                      :error="fieldError(field.key)"
                      :busy="Boolean(busy)"
                      :force-locked="serviceFieldLocked(field)"
                      @change="handleFieldChange(field.key, $event)"
                    />
                  </div>
                </details>
              </div>
            </div>
          </section>

          <!-- 通用文档解析服务连接测试 -->
          <section
            v-if="groupKey === 'document_tools' && serviceFields.length"
            class="settings-card"
            aria-labelledby="settings-document-service-test-title"
          >
            <header class="settings-card__head !mb-3.5 !pb-3">
              <div class="flex min-w-0 items-start gap-3">
                <div class="settings-card__icon">
                  <ServerCog :size="16" />
                </div>
                <div class="min-w-0">
                  <h2 id="settings-document-service-test-title" class="text-[16px] font-bold leading-snug tracking-[-0.01em] text-[#0f172a]">
                    文档服务连接测试
                  </h2>
                  <p class="mt-0.5 text-[12px] leading-relaxed text-[#64748b]">
                    先检查就绪状态，再用合成的 DOCX 验证 Token 和解析契约；不会保存修改，也不会发送真实材料。
                  </p>
                </div>
              </div>
              <span class="app-pill" :class="serviceConfigured ? 'app-pill--ok' : 'app-pill--muted'">
                当前配置：{{ serviceStateLabel }}
              </span>
            </header>

            <div class="mt-3 flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                class="settings-soft-btn"
                :disabled="Boolean(busy) || (serviceTestMode === 'draft' && !documentServiceDirty)"
                @click="testDocumentService"
              >
                <FlaskConical :size="14" class="text-[#2563eb]" />
                <span>{{ busy === 'test' ? '测试中…' : '测试连接' }}</span>
              </button>

              <div class="relative inline-flex items-center">
                <label for="settings-service-test-mode" class="sr-only">文档服务测试配置来源</label>
                <SettingsSelect
                  id="settings-service-test-mode"
                  v-model="serviceTestMode"
                  size="sm"
                  :options="serviceTestModeOptions"
                  :disabled="Boolean(busy)"
                />
              </div>

              <span class="text-[12px] text-[#64748b]">
                {{ documentServiceDirty ? '保存请使用上方「保存」；当前草稿可直接测试。' : '修改服务地址或 Token 后可测试当前草稿。' }}
              </span>
            </div>

            <div v-if="testError?.probe === DOCUMENT_SERVICE_PROBE" ref="serviceTestAlert" class="settings-alert mt-3" role="alert" tabindex="-1">
              <div class="flex items-start gap-2">
                <AlertCircle :size="15" class="mt-0.5 shrink-0 text-rose-500" />
                <span>{{ testError.message }}</span>
              </div>
            </div>

            <div
              v-if="testOutcome?.probe === DOCUMENT_SERVICE_PROBE"
              class="mt-3 break-words rounded-xl border px-3.5 py-2.5 text-xs"
              :class="testOutcomeClass"
              role="status"
            >
              <div class="flex items-center gap-1.5 font-semibold">
                <CheckCircle2 v-if="isSuccessStatus(testOutcome.status)" :size="14" class="shrink-0 text-emerald-600" />
                <AlertCircle v-else :size="14" class="shrink-0 text-rose-500" />
                <span>
                  通用文档解析服务 ·
                  {{ testOutcome.mode === 'draft' ? '当前草稿' : '已保存设置' }} ·
                  {{ resultStatus(testOutcome.status) }}
                </span>
              </div>
              <p v-if="testOutcome.message" class="mt-1 leading-relaxed opacity-90">{{ testOutcome.message }}</p>
              <p v-if="testOutcome.code || testOutcome.request_id" class="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[11.5px] opacity-90">
                <span v-if="testOutcome.code">错误码 <code class="font-mono">{{ testOutcome.code }}</code></span>
                <span v-if="testOutcome.request_id">请求 ID <code class="font-mono [overflow-wrap:anywhere]">{{ testOutcome.request_id }}</code></span>
              </p>
            </div>
          </section>

          <!-- 独立「连接测试 / 配置测试」卡片（严格复刻 step_2_shot_1.png） -->
          <section
            v-if="TEST_LABELS[groupKey]"
            class="settings-card"
            aria-labelledby="settings-test-title"
          >
            <header class="settings-card__head !mb-3.5 !pb-3">
              <div class="flex min-w-0 items-start gap-3">
                <div class="settings-card__icon">
                  <FlaskConical :size="16" />
                </div>
                <div class="min-w-0">
                  <h2 id="settings-test-title" class="text-[16px] font-bold leading-snug tracking-[-0.01em] text-[#0f172a]">
                    连接测试
                  </h2>
                  <p class="mt-0.5 text-[12px] leading-relaxed text-[#64748b]">
                    使用当前有效配置或运行时草稿发送最小化连通校验，仅验证连接、鉴权与参数可用性。
                  </p>
                </div>
              </div>
            </header>

            <div class="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                class="settings-soft-btn"
                :disabled="Boolean(busy) || (testMode === 'draft' && !testableDirty)"
                @click="runTest"
              >
                <Sparkles v-if="groupKey === 'review_ai'" :size="14" class="text-[#2563eb]" />
                <FlaskConical v-else :size="14" class="text-[#2563eb]" />
                <span>{{ busy === 'test' ? '测试中…' : TEST_LABELS[groupKey] }}</span>
              </button>

              <div class="relative inline-flex items-center">
                <label for="settings-test-mode" class="sr-only">测试配置来源</label>
                <SettingsSelect
                  id="settings-test-mode"
                  v-model="testMode"
                  size="sm"
                  :options="testModeOptions"
                  :disabled="Boolean(busy)"
                />
              </div>

              <span
                v-if="dirty && edits.some(({ field }) => settingsSection(field) !== 'live')"
                class="text-[12px] text-[#64748b]"
              >
                草稿测试仅覆盖运行时设置，文件设置请先保存。
              </span>
            </div>

            <div
              v-if="testError && testError.probe !== DOCUMENT_SERVICE_PROBE"
              ref="testAlert"
              class="settings-alert mt-3"
              role="alert"
              tabindex="-1"
            >
              <div class="flex items-start gap-2">
                <AlertCircle :size="15" class="mt-0.5 shrink-0 text-rose-500" />
                <span>{{ testError.message }}</span>
              </div>
            </div>

            <div
              v-if="testOutcome && testOutcome.probe !== DOCUMENT_SERVICE_PROBE"
              class="mt-3 break-words rounded-xl border px-3.5 py-2.5 text-xs"
              :class="testOutcomeClass"
              role="status"
            >
              <div class="flex items-center gap-1.5 font-semibold">
                <CheckCircle2 v-if="isSuccessStatus(testOutcome.status)" :size="14" class="shrink-0 text-emerald-600" />
                <AlertCircle v-else :size="14" class="shrink-0 text-rose-500" />
                <span>
                  {{ testOutcome.mode === 'draft' ? '当前运行时草稿' : '已保存设置' }} ·
                  {{ testOutcome.sentMail ? '测试邮件' : TEST_LABELS[groupKey] }} ·
                  {{ resultStatus(testOutcome.status) }}
                </span>
              </div>
              <p v-if="testOutcome.message" class="mt-1 leading-relaxed opacity-90">{{ testOutcome.message }}</p>
            </div>
          </section>

          <!-- 邮件分组专属「发送测试」卡片（严格复刻 final_step_23.png 底部卡片） -->
          <section v-if="groupKey === 'mail'" ref="mailTestForm" class="settings-card">
            <header class="settings-card__head !mb-3.5 !pb-3">
              <div class="flex min-w-0 items-start gap-3">
                <div class="settings-card__icon">
                  <Send :size="15" />
                </div>
                <div class="min-w-0">
                  <h2 class="text-[16px] font-bold leading-snug tracking-[-0.01em] text-[#0f172a]">发送测试</h2>
                  <p class="mt-0.5 text-[12px] leading-relaxed text-[#64748b]">
                    立即使用上方所选配置发送一封真实测试邮件，请填写部署允许的测试邮箱地址。
                  </p>
                </div>
              </div>
            </header>

            <div class="relative space-y-2.5">
              <label for="settings-test-recipient" class="sr-only">测试收件地址</label>
              <input
                id="settings-test-recipient"
                ref="recipientInput"
                v-model.trim="recipient"
                type="email"
                required
                placeholder="收件人邮箱，例如 operator@example.com"
                class="settings-mail-input w-full"
                :disabled="Boolean(busy)"
                :aria-invalid="Boolean(recipientError)"
                :aria-describedby="recipientError ? 'settings-recipient-error' : undefined"
                autocomplete="off"
              >
              <div class="flex flex-wrap items-center gap-2.5">
                <button type="button" class="settings-soft-btn" :disabled="Boolean(busy)" @click="sendTestMail">
                  <Send :size="13" />
                  <span>发送测试邮件</span>
                </button>
                <p v-if="recipientError" id="settings-recipient-error" class="text-xs font-medium text-rose-600">
                  {{ recipientError }}
                </p>
              </div>
            </div>
          </section>
          <!-- 审核与任务分组专属「报告材料覆盖联动映射」维护卡片 -->
          <CoverageMapCard v-if="groupKey === 'review'" />
        </template>
      </div>
    </div>

    <!-- 修改历史侧滑抽屉 -->
    <Teleport to="body">
      <dialog
        ref="historyDialog"
        class="settings-history m-0 ml-auto h-dvh max-h-none w-full max-w-xl border-0 border-l border-slate-200/85 bg-white p-0 text-slate-800 shadow-2xl"
        aria-labelledby="settings-history-title"
        @click.self="closeHistory"
      >
        <div class="flex h-full flex-col">
          <header class="flex items-center justify-between gap-3 border-b border-slate-200/80 bg-white px-5 py-4">
            <div class="flex items-center gap-2.5">
              <div class="settings-card__icon">
                <History :size="16" />
              </div>
              <div>
                <div class="flex items-center gap-2">
                  <h2 id="settings-history-title" class="text-[16px] font-bold text-[#0f172a]">修改历史</h2>
                  <span v-if="history" class="num rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600">
                    共 {{ history.total }} 条
                  </span>
                </div>
                <p class="text-[12px] text-[#64748b]">追踪页面设置与 .env 文件的变更审计记录</p>
              </div>
            </div>
            <button
              type="button"
              class="settings-text-btn !size-8 !justify-center !p-0"
              aria-label="关闭修改历史"
              autofocus
              @click="closeHistory"
            >
              <X :size="17" />
            </button>
          </header>

          <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-[#f8fafc] px-5 py-2.5">
            <div class="relative inline-flex items-center">
              <label for="settings-history-group" class="sr-only">分组筛选</label>
              <SettingsSelect
                id="settings-history-group"
                v-model="historyGroup"
                size="sm"
                class="min-w-[160px]"
                :options="historyGroupOptions"
                @change="showHistoryPage(0)"
              />
            </div>
            <button type="button" class="settings-soft-btn" :disabled="historyLoading" @click="showHistoryPage(historyOffset)">
              <RefreshCw :size="13" :class="historyLoading && 'animate-spin'" />
              <span>刷新</span>
            </button>
          </div>

          <div class="min-h-0 flex-1 space-y-2.5 overflow-y-auto p-5">
            <div v-if="historyLoading" class="space-y-2.5" role="status" aria-label="正在读取修改历史">
              <div v-for="n in 4" :key="n" class="loading-pulse h-20 rounded-xl" />
            </div>

            <div v-else-if="historyError" class="settings-alert flex items-center justify-between gap-2" role="alert">
              <span>{{ historyError }}</span>
              <button type="button" class="settings-soft-btn" @click="showHistoryPage(historyOffset)">重试</button>
            </div>

            <template v-else-if="history">
              <div v-if="!history.items.length" class="settings-note justify-center py-8">
                当前筛选条件下暂无修改记录。
              </div>

              <ul v-else class="space-y-2.5">
                <li
                  v-for="item in history.items"
                  :key="item.id"
                  class="rounded-xl border border-slate-200/80 bg-[#f8fafc]/70 p-3.5 [overflow-wrap:anywhere]"
                >
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <div class="flex flex-wrap items-center gap-1.5">
                      <span class="source-tag-inline">{{ groupLabel(item.group) }}</span>
                      <span class="text-[13px] font-semibold text-[#0f172a]">{{ historyAction(item.action) }}</span>
                    </div>
                    <time class="num text-[11.5px] text-[#64748b]" :datetime="item.created_at">
                      {{ historyDate(item.created_at) }}
                    </time>
                  </div>
                  <div v-if="item.keys?.length" class="mt-2 flex flex-wrap gap-1">
                    <code
                      v-for="keyName in item.keys"
                      :key="keyName"
                      class="rounded-md border border-slate-200/80 bg-white px-1.5 py-0.5 font-mono text-[11px] text-slate-600"
                    >
                      {{ keyName }}
                    </code>
                  </div>
                  <p class="mt-2 text-[11.5px] text-[#64748b]">
                    {{ settingsSourceLabel(item.source) }}<span v-if="item.client"> · {{ item.client }}</span>
                  </p>
                </li>
              </ul>
            </template>
          </div>

          <footer
            v-if="history && history.total > SETTINGS_HISTORY_LIMIT"
            class="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/80 bg-[#f8fafc] px-5 py-3 text-xs text-slate-600"
          >
            <span class="num">
              第 {{ historyOffset + 1 }}–{{ Math.min(historyOffset + SETTINGS_HISTORY_LIMIT, history.total) }} 条，共 {{ history.total }} 条
            </span>
            <div class="flex items-center gap-2">
              <button
                type="button"
                class="settings-soft-btn"
                :disabled="historyOffset === 0 || historyLoading"
                @click="showHistoryPage(historyOffset - SETTINGS_HISTORY_LIMIT)"
              >
                上一页
              </button>
              <button
                type="button"
                class="settings-soft-btn"
                :disabled="historyOffset + SETTINGS_HISTORY_LIMIT >= history.total || historyLoading"
                @click="showHistoryPage(historyOffset + SETTINGS_HISTORY_LIMIT)"
              >
                下一页
              </button>
            </div>
          </footer>
        </div>
      </dialog>
    </Teleport>
  </section>
</template>

<script setup>
import { computed, nextTick, onMounted, ref, toRef, watch } from 'vue'
import {
  AlertCircle,
  Bell,
  CheckCircle2,
  ChevronRight,
  FileText,
  FlaskConical,
  History,
  Info,
  Mail,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  ServerCog,
  SlidersHorizontal,
  Sparkles,
  X,
} from 'lucide-vue-next'
import SettingsField from './SettingsField.vue'
import SettingsSelect from './SettingsSelect.vue'
import CoverageMapCard from './CoverageMapCard.vue'
import DeploymentOverview from './DeploymentOverview.vue'
import {
  DOCUMENT_SERVICE_FIELDS, DOCUMENT_SERVICE_PROBE, SETTINGS_DEPLOYMENT_MODES, SETTINGS_GROUPS, SETTINGS_HISTORY_LIMIT,
  SETTINGS_MANAGED_SECTION, aiosProbeStatusInfo, documentServiceFieldLocked, documentServicePairingHint,
  isDocumentServiceField, settingsDeploymentMode, settingsFieldReadOnly,
  settingsPending, settingsSection, settingsSourceLabel, useSettings,
} from '../../composables/useSettings'

const props = defineProps({ groupKey: { type: String, required: true } })
const emit = defineEmits(['select-group', 'dirty', 'pending'])
const {
  settings, group, aios, aiosProbe, drafts, edits, dirty, testableDirty, documentServiceDirty, busy, loadError, saveError, saveNotice,
  reloadError, reloadStatus, testOutcome, testError, history, historyLoading, historyError, setDraft, discard, load, save,
  reload, test, loadHistory,
} = useSettings(toRef(props, 'groupKey'))

const GROUP_ICONS = {
  review_ai: Sparkles,
  mail: Mail,
  notifications: Bell,
  document_tools: FileText,
  review: SlidersHorizontal,
  deployment: ServerCog,
}

const GROUP_SHORT_DESC = {
  review_ai: 'AIOS 状态与试调',
  mail: 'SMTP 与认证配置',
  notifications: '审后邮件提醒开关',
  document_tools: '解析服务地址与凭证',
  review: '并发、限流与材料分类',
  deployment: '端口、目录与数据库',
}

const GROUP_FULL_DESC = {
  review_ai: '所有 AI 调用都经平台内部的 AIOS 适配服务；此处只显示部署配置状态、交接预填开关和最近一次主动试调结果。',
  mail: '配置发信 SMTP 服务器、端口加密方式与登录凭据。',
  notifications: '控制审核完成或人工确认通过后的邮件通知投递策略。',
  document_tools: '配置通用文档解析服务的内网地址与访问 Token，保存后立即生效；仅切换协议且目标不变时可沿用已保存的 Token。',
  review: '控制单任务并发、上传体积上限、ZIP 文件名编码与超时保护。',
  deployment: '管理服务监听地址、数据存储目录与 PostgreSQL 连接参数。',
}

const TEST_LABELS = {
  mail: '测试 SMTP 连接',
}
const ACTION_LABELS = {
  set: '更新设置', restore_file: '恢复文件配置', save: '保存设置', reload: '重载 .env', reload_env: '重载 .env',
  runtime: '保存运行时设置', file: '保存文件设置',
}
const SECTION_TITLES = { live: '运行时设置', standby: '部署环境备用值', file: '文件设置 (.env)' }
const SAVE_MESSAGES = {
  live: '运行时设置已保存并生效。',
  standby: '备用值已写入 .env，现用值仍由部署环境控制。',
  file: '已写入 .env，请按字段提示完成重启或重新构建。',
}
const RESULT_LABELS = {
  ok: '成功', success: '成功', passed: '通过', reloaded: '已重载', unchanged: '配置无变更',
  untested: '未测',
  error: '失败', failed: '失败', timeout: '超时', unavailable: '服务不可用',
  auth_failed: '认证失败', unreachable: '无法连接', model_unavailable: '模型不可用', pending: '等待处理',
  invalid_recipient: '收件地址无效', invalid_target: '连接目标无效', not_configured: '配置不完整',
  invalid_config: '配置无效', busy: '服务繁忙', protocol_error: '响应不符合约定',
  rate_limited: '请求频率过高', unsupported: '测试不可用',
}
const dateFormatter = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'medium', timeZone: 'Asia/Shanghai' })

const search = ref('')
const keyword = computed(() => search.value.trim().toLowerCase())
const expanded = ref({})
const testMode = ref('saved')
const serviceTestMode = ref('saved')
const recipient = ref('')
const recipientInput = ref(null)
const mailTestForm = ref(null)
const saveAlert = ref(null)
const testAlert = ref(null)
const serviceTestAlert = ref(null)
const reloadAlert = ref(null)
const historyDialog = ref(null)
const historyGroup = ref('')
const historyOffset = ref(0)

const pendingOperation = computed(() => Boolean(busy.value && busy.value !== 'load'))
const testModeOptions = computed(() => [
  { value: 'saved', label: '已保存设置' },
  { value: 'draft', label: '当前运行时草稿', disabled: !testableDirty.value },
])
const serviceTestModeOptions = computed(() => [
  { value: 'saved', label: '已保存设置' },
  { value: 'draft', label: '当前草稿', disabled: !documentServiceDirty.value },
])
const serviceFields = computed(() => (group.value?.fields ?? []).filter(isDocumentServiceField))
const serviceUrlField = computed(() => serviceFields.value.find((field) => field.key === 'DOCUMENT_SERVICE_URL'))
const serviceTokenField = computed(() => serviceFields.value.find((field) => field.key === 'DOCUMENT_SERVICE_TOKEN'))
const serviceConfigured = computed(() => Boolean(
  serviceUrlField.value?.value && serviceTokenField.value?.secret_configured
))
const serviceStateLabel = computed(() => {
  if (!serviceUrlField.value && !serviceTokenField.value) return '未配置'
  if (serviceConfigured.value) return '已配置'
  if (!serviceUrlField.value?.value) return '缺少服务地址'
  return '缺少访问 Token'
})
const serviceRestorableFields = computed(() => serviceFields.value.filter((field) => (
  settingsSection(field) === 'live'
  && !serviceFieldLocked(field)
  && field.status !== 'deprecated'
  && settingsSourceLabel(field.source) === '页面设置'
)))
const canRestoreServicePair = computed(() => serviceRestorableFields.value.length === 2)
const servicePairingHint = computed(() => documentServicePairingHint({
  urlField: serviceUrlField.value,
  tokenField: serviceTokenField.value,
  urlDraft: serviceUrlField.value ? drafts.value[serviceUrlField.value.key] : undefined,
  tokenDraft: serviceTokenField.value ? drafts.value[serviceTokenField.value.key] : undefined,
}))
const servicePairingWarning = computed(() => servicePairingHint.value.warning)
const serviceReuseNote = computed(() => servicePairingHint.value.note)
const historyGroupOptions = computed(() => [
  { value: '', label: '全部分组' },
  ...Object.keys(SETTINGS_GROUPS).map((key) => ({ value: key, label: groupLabel(key) })),
])
const pendingFields = computed(() => group.value?.fields.filter(settingsPending).length ?? 0)
const totalPendingCount = computed(() => (settings.value?.groups ?? []).reduce((sum, item) => sum + item.fields.filter(settingsPending).length, 0))
const deploymentMode = computed(() => settingsDeploymentMode(settings.value))
const managedFields = computed(() => (group.value?.fields ?? []).filter(settingsFieldReadOnly))

const aiosConfigured = computed(() => aios.value.configured)
const aiosHandoverEnabled = computed(() => aios.value.handover_enabled)
const aiosProbeInfo = computed(() => aiosProbeStatusInfo(aiosProbe.value.status))
const aiosProbeClass = computed(() => `app-pill--${aiosProbeInfo.value.tone}`)
const aiosProbeTime = computed(() => (aiosProbe.value.checked_at ? historyDate(aiosProbe.value.checked_at) : '—'))

const mailReady = computed(() => {
  const g = settings.value?.groups.find((item) => item.key === 'mail')
  if (!g) return false
  const byKey = Object.fromEntries(g.fields.map((f) => [f.key, f]))
  return Boolean(byKey.SMTP_HOST?.value && (byKey.SMTP_FROM?.value || byKey.SMTP_USERNAME?.value))
})

const reloadProblem = computed(() => reloadError.value || (reloadStatus.value?.status === 'error' ? {
  message: reloadStatus.value.message || '重载失败，请检查 .env 后重试。',
  fields: reloadStatus.value.fields || {},
} : null))
const recipientError = computed(() => testError.value?.fields.recipient
  || (testOutcome.value?.sentMail && testOutcome.value.status === 'invalid_recipient' ? testOutcome.value.message : ''))
const matches = computed(() => {
  if (!keyword.value) return []
  return (settings.value?.groups ?? []).flatMap((item) => item.fields
    .filter((field) => [field.key, field.label, groupLabel(item.key)].some((text) => text?.toLowerCase().includes(keyword.value)))
    .map((field) => ({ group: item, field })))
})

// 部署分组的只读字段由部署总览卡片展示；其他分组若收到只读标记，
// 仍按原分区展示为只读行，避免字段消失在编辑区之外。
function settingsFieldBelongsTo(field, section) {
  if (settingsFieldReadOnly(field)) {
    return props.groupKey === 'deployment'
      ? section === SETTINGS_MANAGED_SECTION
      : section === (field.apply_action === 'live' ? 'live' : 'file')
  }
  return settingsSection(field) === section
}

const sections = computed(() => Object.keys(SECTION_TITLES).flatMap((key) => {
  const fields = (group.value?.fields ?? []).filter((field) => settingsFieldBelongsTo(field, key))
  if (!fields.length) return []
  const service = props.groupKey === 'document_tools' ? fields.filter(isDocumentServiceField) : []
  const local = fields.filter((field) => !service.includes(field))
  const blocks = [
    { key: `${key}-service`, title: service.length && local.length ? '通用文档解析服务' : '', fields: service },
    { key, title: '', fields: local },
  ].filter((block) => block.fields.length).map((block) => {
    const commonFields = block.fields.filter((field) => !field.advanced || isDocumentServiceField(field))
    const advancedFields = block.fields.filter((field) => field.advanced && !isDocumentServiceField(field))
    const promoteAdvanced = commonFields.length === 0 && advancedFields.length > 0
    return {
      ...block,
      common: promoteAdvanced ? advancedFields : commonFields,
      advanced: promoteAdvanced ? [] : advancedFields,
    }
  })
  return [{ key, title: SECTION_TITLES[key], blocks }]
}))

const testOutcomeClass = computed(() => {
  const status = testOutcome.value?.status
  if (isSuccessStatus(status)) return 'border-[#a7f3d0] bg-[#ecfdf5] text-[#047857]'
  if (['pending', 'not_configured', 'invalid_config', 'busy', 'unsupported', 'timeout'].includes(status)) {
    return 'border-[#fde68a] bg-[#fffbeb] text-[#b45309]'
  }
  return 'border-[#fecaca] bg-[#fef2f2] text-[#dc2626]'
})

watch(dirty, (value) => emit('dirty', value), { flush: 'sync' })
watch(testableDirty, (value) => {
  if (!value) testMode.value = 'saved'
}, { flush: 'sync' })
watch(documentServiceDirty, (value) => {
  if (!value) serviceTestMode.value = 'saved'
}, { flush: 'sync' })
watch(pendingOperation, (value) => emit('pending', value), { flush: 'sync' })
watch(() => props.groupKey, () => {
  expanded.value = {}
  testMode.value = 'saved'
  serviceTestMode.value = 'saved'
  recipient.value = ''
})
watch(saveError, (error) => focusError(error, saveAlert))
watch(testError, (error) => {
  if (!error) return
  if (error.probe === DOCUMENT_SERVICE_PROBE) {
    focusError(error, serviceTestAlert)
  } else if (!error.fields.recipient) {
    focusError(error, testAlert)
  }
})
watch(recipient, () => {
  if (testError.value?.fields.recipient) testError.value = null
  if (testOutcome.value?.sentMail && testOutcome.value.status === 'invalid_recipient') testOutcome.value = null
})
watch(recipientError, async (error) => {
  if (!error) return
  await nextTick()
  recipientInput.value?.focus()
})
watch(reloadProblem, (error) => focusError(error, reloadAlert))
onMounted(load)

function isSuccessStatus(status) {
  return ['ok', 'success', 'passed', 'reloaded', 'unchanged'].includes(status)
}

function groupLabel(key) {
  return settings.value?.groups.find((item) => item.key === key)?.label || SETTINGS_GROUPS[key] || key
}

function groupShortDesc(key) {
  if (key === 'deployment' && deploymentMode.value) {
    return `${SETTINGS_DEPLOYMENT_MODES[deploymentMode.value].label} · 端口与目录`
  }
  return GROUP_SHORT_DESC[key]
}

function sectionSingleTitle(key) {
  const label = groupLabel(key)
  return /[A-Za-z0-9]$/.test(label) ? `${label} 配置` : `${label}配置`
}

function groupPendingCount(key) {
  const item = settings.value?.groups.find((entry) => entry.key === key)
  return item ? item.fields.filter(settingsPending).length : 0
}

function groupDotClass(key) {
  if (groupPendingCount(key) > 0) return 'is-warn'
  const item = settings.value?.groups.find((entry) => entry.key === key)
  if (!item) return 'is-off'
  if (key === 'review_ai') {
    if (['failed', 'timeout', 'untested'].includes(aiosProbe.value.status)) return aiosConfigured.value ? 'is-warn' : 'is-off'
    return aiosConfigured.value ? 'is-on' : 'is-off'
  }
  if (key === 'mail') return mailReady.value ? 'is-on' : 'is-off'
  if (key === 'notifications') {
    const enabled = item.fields.find((f) => f.key === 'NOTIFICATION_ENABLED')?.value
    return enabled ? 'is-on' : 'is-off'
  }
  return 'is-on'
}

function groupDotTitle(key) {
  const p = groupPendingCount(key)
  if (p > 0) return `${p} 项部署变更待生效`
  if (key === 'review_ai') {
    return aiosConfigured.value ? `AIOS 已配置 · 最近试调${aiosProbeInfo.value.label}` : 'AIOS 未配置'
  }
  return groupDotClass(key) === 'is-on' ? '已启用或就绪' : '未启用或待配置'
}

function sectionDescription(sectionKey, sIndex) {
  if (sIndex === 0 && sections.value.length === 1) return GROUP_FULL_DESC[props.groupKey] || ''
  if (sectionKey === 'live') return GROUP_FULL_DESC[props.groupKey] || '保存后立即在运行时生效。'
  if (sectionKey === 'standby') return '当前由服务器环境变量接管，此处保存仅写入 .env 备用值。'
  return '保存到后端 .env。进程环境变量优先，前端和构建参数需在部署端同步修改。'
}

function sectionEditCount(sectionKey) {
  return edits.value.filter(({ field }) => settingsSection(field) === sectionKey).length
}

function fieldError(key) {
  return saveError.value?.fields[key] || testError.value?.fields[key] || reloadProblem.value?.fields[key] || ''
}

function saveDisabled(section) {
  return Boolean(busy.value) || Boolean(saveError.value?.conflict) || !edits.value.some(({ field }) => settingsSection(field) === section)
}

function saveLabel(section) {
  if (section === 'live') return '保存'
  if (section === 'standby') return '保存备用值'
  const actions = edits.value.filter(({ field }) => settingsSection(field) === section).map(({ field }) => field.apply_action)
  const restart = actions.some((action) => action === 'restart' || action === 'restart_and_rebuild')
  const rebuild = actions.some((action) => action === 'rebuild' || action === 'restart_and_rebuild')
  if (restart && rebuild) return '保存（需重启重建）'
  if (restart) return '保存（需重启）'
  if (rebuild) return '保存（需重建）'
  return '保存文件'
}

async function focusField(key) {
  const block = sections.value.flatMap((section) => section.blocks).find((item) => item.advanced.some((field) => field.key === key))
  if (block) expanded.value[block.key] = true
  await nextTick()
  const input = document.getElementById(`setting-${key}`)
  const undo = document.getElementById(`setting-${key}-undo`)
  const card = document.getElementById(`setting-${key}-field`)
  const target = [input, undo, card].find((element) => element && !element.disabled)
  target?.focus()
  return Boolean(target)
}

async function focusError(error, alert) {
  if (!error) return
  const keys = Object.keys(error.fields)
  const field = group.value?.fields.find((item) => keys.includes(item.key))
  if (field && await focusField(field.key)) return
  await nextTick()
  alert.value?.focus()
}

async function openMatch({ group: matchGroup, field }) {
  if (matchGroup.key !== props.groupKey) {
    emit('select-group', matchGroup.key)
    await nextTick()
    if (matchGroup.key !== props.groupKey) return
  }
  if (await focusField(field.key)) search.value = ''
}

function serviceFieldLocked(field) {
  if (!isDocumentServiceField(field)) return undefined
  // 部署锁定的 Token 也锁住地址：没有可配对的凭证时不能改目标。
  if (field.key === 'DOCUMENT_SERVICE_URL' && documentServiceFieldLocked(serviceTokenField.value)) return true
  return documentServiceFieldLocked(field)
}

function handleFieldChange(key, change) {
  // 更换解析服务地址并恢复文件配置时，地址与 Token 必须成对恢复。
  if (props.groupKey === 'document_tools' && key === 'DOCUMENT_SERVICE_URL' && change?.action === 'restore_file') {
    const token = serviceTokenField.value
    if (token && serviceRestorableFields.value.some((field) => field.key === token.key)) {
      setDraft(token.key, { action: 'restore_file' })
    }
  }
  setDraft(key, change)
}

function restoreServicePair() {
  for (const field of serviceRestorableFields.value) setDraft(field.key, { action: 'restore_file' })
}

function runTest() {
  // AIOS 只支持固定的已保存试调，不读取草稿或旧模型连接参数。
  return test(props.groupKey === 'review_ai' ? 'saved' : testMode.value, '')
}

function testDocumentService() {
  return test(serviceTestMode.value, '', {
    probe: DOCUMENT_SERVICE_PROBE,
    fields: DOCUMENT_SERVICE_FIELDS,
  })
}

function sendTestMail() {
  if (recipientInput.value?.reportValidity()) test(testMode.value, recipient.value)
}

function resultStatus(status) {
  return Object.hasOwn(RESULT_LABELS, status) ? RESULT_LABELS[status] : status || '完成'
}

function historyAction(action) {
  return Object.hasOwn(ACTION_LABELS, action) ? ACTION_LABELS[action] : action || '更新设置'
}

function historyDate(value) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : dateFormatter.format(date)
}

function showHistoryPage(offset) {
  historyOffset.value = offset
  loadHistory({ group: historyGroup.value, offset })
}

function openHistory() {
  historyDialog.value?.showModal()
  showHistoryPage(0)
}

function closeHistory() {
  historyDialog.value?.close()
}
</script>

<style scoped>
/* 外层轻磨砂玻璃大卡片（对齐 .glass-page-view.settings-page） */
.settings-shell {
  padding: 20px 24px 22px;
  border-radius: 20px;
  background: rgba(255, 255, 255, 0.84);
  border: 1px solid rgba(255, 255, 255, 0.85);
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04), 0 18px 40px -24px rgba(15, 23, 42, 0.2);
}

.settings-header-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 12px;
  padding-bottom: 14px;
  border-bottom: 1px solid rgba(226, 232, 240, 0.85);
}

.settings-workbench {
  margin-top: 16px;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

@media (min-width: 1024px) {
  .settings-workbench {
    grid-template-columns: 224px minmax(0, 1fr);
    gap: 18px;
  }
}

/* 左侧粘性二级导航（对齐 .settings-subnav） */
.settings-subnav {
  position: sticky;
  top: 16px;
  padding: 10px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.72);
  border: 1px solid rgba(226, 232, 240, 0.85);
}

.settings-subnav__item {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  padding: 9px 10px;
  border-radius: 12px;
  border: 1px solid transparent;
  background: transparent;
  color: #334155;
  transition: background-color 140ms ease, color 140ms ease;
}

.settings-subnav__item:hover:not(:disabled):not(.is-active) {
  background: #f1f5f9;
  color: #0f172a;
}

.settings-subnav__item.is-active {
  background: #eff6ff;
  border-color: #bfdbfe;
  color: #1e40af;
}

.settings-subnav__icon {
  flex-shrink: 0;
  color: #475569;
}

.settings-subnav__item.is-active .settings-subnav__icon {
  color: #2563eb;
}

.settings-subnav__dot {
  width: 7px;
  height: 7px;
  border-radius: 9999px;
  flex-shrink: 0;
}

.settings-subnav__dot.is-on {
  background: #10b981;
}

.settings-subnav__dot.is-warn {
  background: #f59e0b;
}

.settings-subnav__dot.is-off {
  background: rgba(148, 163, 184, 0.65);
}

/* 右侧独立轻量配置卡片（对齐 .settings-card） */
.settings-card {
  border-radius: 16px;
  padding: 18px 20px;
  background: rgba(255, 255, 255, 0.78);
  border: 1px solid rgba(226, 232, 240, 0.85);
}

.settings-card__head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 13px;
  margin-bottom: 15px;
  border-bottom: 1px solid rgba(241, 245, 249, 0.95);
}

.settings-card__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex-shrink: 0;
  border-radius: 8px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #2563eb;
}

.settings-subpanel {
  border-top: 1px solid rgba(241, 245, 249, 0.95);
  padding-top: 12px;
}

.settings-subpanel > summary::-webkit-details-marker {
  display: none;
}

.settings-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 12px;
  border-radius: 8px;
  border: 1px dashed rgba(226, 232, 240, 0.95);
  background: rgba(248, 250, 252, 0.6);
  font-size: 12px;
  line-height: 1.55;
  color: #64748b;
}

/* 顶部/卡片胶囊标签（对齐 .app-tag） */
.app-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 22px;
  padding: 0 9px;
  border-radius: 9999px;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
}

.app-pill--ok {
  background: #ecfdf5;
  color: #047857;
}

.app-pill--warn {
  background: #fffbeb;
  color: #b45309;
}

.app-pill--error {
  background: #fef2f2;
  color: #b91c1c;
}

.app-pill--blue {
  background: #eff6ff;
  color: #2563eb;
}

.app-pill--muted {
  background: #f1f5f9;
  color: #64748b;
}

.source-tag-inline {
  display: inline-flex;
  align-items: center;
  height: 18px;
  padding: 0 6px;
  border-radius: 9999px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  font-size: 11px;
  font-weight: 500;
  color: #2563eb;
}

/* 按钮体系（严格复刻 32px 高、8px 圆角） */
.settings-primary-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: 32px;
  padding: 0 14px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: #2563eb;
  color: #ffffff;
  font-size: 13px;
  font-weight: 500;
  white-space: nowrap;
  transition: background-color 140ms ease, opacity 140ms ease;
}

.settings-primary-btn:hover:not(:disabled) {
  background: #1d4ed8;
}

.settings-primary-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.settings-soft-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  border-radius: 8px;
  border: 1px solid rgba(226, 232, 240, 0.9);
  background: rgba(255, 255, 255, 0.94);
  color: #334155;
  font-size: 13px;
  font-weight: 500;
  white-space: nowrap;
  transition: background-color 140ms ease, color 140ms ease;
}

.settings-soft-btn:hover:not(:disabled) {
  background: #f8fafc;
  color: #0f172a;
}

.settings-soft-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.settings-text-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 32px;
  padding: 0 8px;
  border-radius: 8px;
  border: 0;
  background: transparent;
  color: #475569;
  font-size: 13px;
  font-weight: 500;
  white-space: nowrap;
  transition: background-color 140ms ease, color 140ms ease;
}

.settings-text-btn:hover:not(:disabled) {
  background: #f1f5f9;
  color: #0f172a;
}

.settings-text-btn:disabled {
  opacity: 0.4;
}

/* 顶部搜索与测试下拉 */
.settings-search-input {
  height: 32px;
  border: 1px solid rgba(226, 232, 240, 0.9);
  border-radius: 8px;
  background: #f8fafc;
  color: #0f172a;
  font-size: 12.5px;
  transition: background-color 140ms ease, box-shadow 140ms ease;
}

.settings-search-input::placeholder {
  color: #94a3b8;
}

.settings-search-input:focus {
  background: #ffffff;
  border-color: #2563eb;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
  outline: none;
}

.settings-mail-input {
  height: 36px;
  padding: 0 11px;
  border-radius: 8px;
  border: 1px solid rgba(226, 232, 240, 0.95);
  background: #ffffff;
  color: #0f172a;
  font-size: 13.5px;
}

.settings-mail-input::placeholder {
  color: #94a3b8;
}

.settings-mail-input:focus {
  border-color: #2563eb;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
  outline: none;
}

.settings-alert {
  overflow-wrap: anywhere;
  border: 1px solid #fecaca;
  border-radius: 12px;
  background: #fef2f2;
  padding: 10px 14px;
  color: #dc2626;
  font-size: 13px;
}

.settings-history {
  inset: 0 0 0 auto;
}

.settings-history::backdrop {
  background-color: rgba(15, 23, 42, 0.25);
  backdrop-filter: blur(2px);
}
</style>
