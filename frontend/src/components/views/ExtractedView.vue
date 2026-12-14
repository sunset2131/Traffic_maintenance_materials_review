<template>
  <div class="flex flex-col gap-4">
    <!-- 顶部工作簿状态与 AI 概述卡片 -->
    <div v-if="loading && !extractions" class="space-y-3">
      <div class="loading-pulse h-28 rounded-xl bg-white" />
      <div class="loading-pulse h-64 rounded-xl bg-white" />
    </div>

    <div v-else-if="error" class="card border border-rose-200 bg-rose-50/80 p-5 text-sm text-rose-700">
      <div class="flex items-center justify-between">
        <div class="flex items-center gap-2">
          <AlertCircle :size="18" />
          <span>{{ error }}</span>
        </div>
        <button type="button" class="btn h-7.5 px-3 text-xs bg-white text-rose-700 border border-rose-200" @click="loadData">
          重试
        </button>
      </div>
    </div>

    <!-- 无数据状态 -->
    <div v-else-if="!hasAnyWorkbookData" class="rounded-[var(--radius-card)] border border-dashed border-slate-200/90 bg-white/50 p-12 text-center">
      <div class="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
        <FileSpreadsheet :size="24" />
      </div>
      <p class="mt-3 text-sm font-semibold text-slate-700">暂无标准清单提取数据</p>
      <p class="mx-auto mt-1 max-w-md text-xs text-slate-400">
        本功能自动提取 B/M/S 应用系统模板中的《接口清单》《系统资产表》（均可另含可选的《容器K8S资产表》），以及 S 域 OS 纳管模板中的《交维设备清单》《主机账号清单》。当前查看范围下尚未检测到匹配的标准 Excel 文件。
      </p>
      <button type="button" class="btn btn-soft mt-4 h-8 px-3 text-xs" @click="ledgerOpen = true">
        <History :size="13" />
        修改历史
      </button>
    </div>

    <template v-else>
      <!-- AI 资产系统概述卡片（如果存在系统概述或生成中） -->
      <AppCard v-if="assetSummary" body-class="p-4 sm:p-5">
        <div class="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
          <div class="flex items-center gap-2.5">
            <div class="flex h-7.5 w-7.5 items-center justify-center rounded-lg bg-blue-50 text-blue-600 border border-blue-200/50">
              <Sparkles :size="15" />
            </div>
            <div>
              <div class="flex items-center gap-2">
                <h3 class="text-sm sm:text-base font-semibold text-slate-800">系统概述</h3>
                <span
                  class="rounded-full px-2 py-0.5 text-xs font-medium border"
                  :class="summaryStatusBadgeClass(assetSummary.status)"
                >
                  {{ assetSummaryStatusLabel }}
                </span>
                <span v-if="isMerged" class="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-500">
                  各域概述合并
                </span>
                <span v-else-if="assetSummaryRoundText" class="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-500">
                  {{ assetSummaryRoundText }}
                </span>
                <span v-if="assetSummary.input_truncated" class="rounded bg-amber-50 px-2 py-0.5 text-xs text-amber-600 border border-amber-200/60" title="清单内容较长，已按上限截断输入">
                  输入已截断
                </span>
              </div>
            </div>
          </div>

          <!-- 合并模式下重试必须逐来源轮次发起，撤掉这里的整体重试入口 -->
          <div v-if="!isMerged && summaryCanRetry(assetSummary)" class="flex items-center gap-2">
            <button
              type="button"
              class="btn h-7.5 px-3 text-xs text-rose-700 border border-rose-200 bg-rose-50/80 hover:bg-rose-100"
              :disabled="retryingRunId !== null"
              @click="handleRetrySummary()"
            >
              <RotateCw :size="12" :class="retryingRunId !== null && 'animate-spin'" />
              {{ retryingRunId !== null ? '排队中…' : '重试生成概述' }}
            </button>
          </div>
        </div>

        <!-- 合并模式：按 domain_summaries 分段，每段带域标签、状态与来源轮次 -->
        <div v-if="isMerged && summarySections.length" class="space-y-3 pt-3">
          <div
            v-for="section in summarySections"
            :key="section.key"
            class="rounded-[var(--radius-ctl)] border border-slate-100 bg-slate-50/50 p-3"
          >
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex flex-wrap items-center gap-2">
                <span class="rounded bg-white px-2 py-0.5 text-xs font-semibold text-slate-700 border border-slate-200/70">
                  {{ reviewDomainLabel(section.reviewDomain) }}
                </span>
                <span class="rounded-full px-2 py-0.5 text-xs font-medium border" :class="summaryStatusBadgeClass(section.status)">
                  {{ summaryStatusText(section.status, section.text, section.error) }}
                </span>
                <span v-if="section.runText" class="text-xs text-slate-400">{{ section.runText }}</span>
              </div>
              <button
                v-if="section.canRetry"
                type="button"
                class="btn h-7 px-2.5 text-xs text-rose-700 border border-rose-200 bg-rose-50/80 hover:bg-rose-100"
                :disabled="retryingRunId !== null"
                @click="handleRetrySummary(section.retryRunId)"
              >
                <RotateCw :size="12" :class="retryingRunId === section.retryRunId && 'animate-spin'" />
                {{ retryingRunId === section.retryRunId ? '排队中…' : '重试生成概述' }}
              </button>
            </div>
            <p v-if="section.text" class="mt-2 text-sm leading-6 text-slate-700 whitespace-pre-wrap">
              {{ section.text }}
            </p>
            <div v-else-if="section.status === 'pending' || section.status === 'generating'" class="mt-2 flex items-center gap-2 py-1 text-xs text-slate-400">
              <RotateCw :size="13" class="animate-spin text-blue-500" />
              <span>该域概述正在生成，稍后自动刷新…</span>
            </div>
            <p v-else-if="section.status === 'failed'" class="mt-2 text-xs text-rose-600">
              {{ section.error?.message || '该域系统概述生成失败' }}{{ section.canRetry ? '，可单独重试该来源轮次。' : '。' }}
            </p>
            <p v-else-if="section.status === 'unavailable'" class="mt-2 text-xs" :class="section.error?.final ? 'text-amber-700' : 'text-slate-400'">
              {{ section.reason || '该域概述暂未生成。' }}
            </p>
            <p v-else class="mt-2 text-xs text-slate-400">该域暂无概述内容。</p>
          </div>
        </div>

        <!-- 单轮模式：沿用原有整段渲染 -->
        <div v-else class="pt-3">
          <p v-if="assetSummaryText" class="text-sm leading-6 text-slate-700 whitespace-pre-wrap">
            {{ assetSummaryText }}
          </p>
          <div v-else-if="assetSummary.status === 'pending' || assetSummary.status === 'generating'" class="flex items-center gap-2 py-2 text-xs text-slate-400">
            <RotateCw :size="13" class="animate-spin text-blue-500" />
            <span>AI 正在分析清单并生成系统概述，稍后自动刷新…</span>
          </div>
          <p v-else-if="assetSummary.status === 'failed'" class="text-xs text-rose-600">
            {{ assetSummary.error?.message || '系统概述生成失败，请稍后点击重试。' }}
          </p>
          <p v-else-if="assetSummary.status === 'unavailable'" class="text-xs" :class="assetSummary.error?.message ? 'text-amber-700' : 'text-slate-400'">
            {{ assetSummaryReason || '概述暂未生成。' }}
          </p>
          <p v-else class="text-xs text-slate-400">暂无概述内容。</p>
        </div>
      </AppCard>

      <!-- 工作簿与 Sheet 数据台账主体 -->
      <AppCard body-class="p-0">
        <template #header>
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2.5">
              <h2 class="text-base font-bold text-slate-800">材料提取信息台账</h2>
              <span class="rounded-full bg-blue-50 px-2.5 py-0.5 text-xs font-semibold text-blue-600 border border-blue-200/60">
                共 {{ displaySheets.length }} 个工作表
              </span>
              <button
                type="button"
                class="inline-flex h-5 w-5 shrink-0 cursor-help items-center justify-center rounded-full bg-slate-100 text-slate-500 transition-colors hover:bg-blue-50 hover:text-blue-600"
                aria-label="查看数据来源"
                @mouseenter="showSourceTip"
                @mouseleave="hideSourceTip"
                @focus="showSourceTip"
                @blur="hideSourceTip"
              >
                <AlertCircle :size="14" />
              </button>
              <span
                v-if="isMerged"
                class="max-w-[28rem] truncate rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600 border border-slate-200/60"
                :title="mergedSourceText"
              >
                合并来源：{{ mergedSourceText }}
              </span>
              <span v-else-if="currentRunNo" class="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600 border border-slate-200/60">
                第 {{ currentRunNo }} 轮
              </span>
            </div>
          </div>
        </template>

        <template #actions>
          <div class="flex flex-wrap items-center gap-2.5">
            <!-- 正式台账修改历史：只读抽屉，与当前审核轮次的材料差异无关 -->
            <button type="button" class="btn h-8 px-3 text-xs text-slate-700" @click="ledgerOpen = true">
              <History :size="13" />
              修改历史
            </button>

            <!-- 提取快照 Excel 走后端接口：包含当前范围全部工作簿/Sheet 与原始值。
                 不使用 vxe 客户端导出：它只能导当前页数据，还需额外 xlsx 插件。 -->
            <button
              type="button"
              class="btn h-8 px-3 text-xs text-slate-700"
              title="导出当前范围的全部工作簿与工作表，不受当前分页、搜索和列宽影响"
              :disabled="downloadingXlsx || !hasAnyWorkbookData"
              @click="downloadXlsx"
            >
              <Download :size="13" :class="downloadingXlsx && 'animate-pulse'" />
              {{ downloadingXlsx ? '导出中…' : '下载提取表' }}
            </button>

            <!-- 工作簿分类过滤 -->
            <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs">
              <button
                v-for="cat in categoryOptions"
                :key="cat.value"
                type="button"
                class="h-8 px-3 text-xs sm:text-[0.8125rem] font-medium transition-colors rounded-[8px]"
                :class="selectedCategory === cat.value ? 'bg-blue-600 text-white font-semibold shadow-xs' : 'text-slate-600 hover:bg-slate-100/80'"
                @click="selectedCategory = cat.value"
              >
                {{ cat.label }}
              </button>
            </div>

            <!-- 搜索框 -->
            <div v-if="!isTopologySheet" class="relative w-52 sm:w-64">
              <Search :size="15" class="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
              <input
                v-model="searchQuery"
                type="search"
                placeholder="搜索当前表格内容..."
                class="h-8.5 w-full rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white pl-9 pr-2.5 text-xs sm:text-[0.8125rem] outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15"
              >
            </div>
          </div>
        </template>

        <!-- 下载失败提示：错误正文是 JSON blob，需单独解析 -->
        <p v-if="downloadError" class="border-t border-slate-100 bg-rose-50/80 px-5 py-2 text-xs text-rose-700">
          {{ downloadError }}
        </p>

        <!-- Sheet 页签选择栏：工作表较多时换行铺开，不横向滚动，避免页签被挤出屏幕 -->
        <div class="flex flex-wrap items-center gap-2 border-t border-slate-100 bg-slate-50/70 px-4 py-2.5">
          <button
            v-for="(item, idx) in displaySheets"
            :key="item.sourceType + '-' + item.name"
            type="button"
            class="flex min-w-0 max-w-full items-center gap-1.5 rounded-[var(--radius-ctl)] px-3 py-1.5 text-xs sm:text-[0.8125rem] font-medium transition-[background-color,color]"
            :class="activeIdx === idx
              ? 'bg-blue-600 text-white font-semibold shadow-xs'
              : 'bg-white/90 text-slate-600 shadow-[inset_0_0_0_1px_rgba(226,232,240,0.85)] hover:bg-white hover:text-slate-900'"
            @click="activeIdx = idx"
          >
            <FileSpreadsheet :size="14" class="shrink-0" :class="activeIdx === idx ? 'text-white' : 'text-blue-500'" />
            <span class="truncate text-xs sm:text-[0.8125rem] font-medium" :title="item.name">{{ item.name }}</span>
            <span
              class="shrink-0 rounded-full px-1.5 py-0.5 text-[0.68rem] leading-none"
              :class="activeIdx === idx ? 'bg-white/20 text-white' : 'bg-slate-100 text-slate-500'"
            >
              {{ item.isTopology ? `${item.images.length} 张` : item.row_count }}
            </span>
            <span
              v-if="item.isChanged"
              class="h-1.5 w-1.5 shrink-0 rounded-full"
              :class="activeIdx === idx ? 'bg-amber-300' : 'bg-amber-500'"
              title="本轮相较历史有变更"
            />
          </button>

          <span v-if="displaySheets.length === 0" class="py-1.5 text-xs sm:text-sm text-slate-400">
            当前分类下无可用工作表
          </span>
        </div>

        <!-- 当前选中 Sheet 基础信息栏 -->
        <div
          v-if="currentSheet"
          class="flex flex-wrap items-center justify-between gap-3 border-t border-b border-slate-100 bg-white px-5 py-3 text-xs sm:text-[0.8125rem] text-slate-500"
        >
          <div class="flex flex-wrap items-center gap-2.5">
            <span class="text-sm sm:text-[0.9375rem] font-bold text-slate-800">{{ currentSheet.name }}</span>
            <span class="rounded bg-blue-50/80 px-2 py-0.5 text-xs font-medium text-blue-700 border border-blue-200/60">
              {{ currentSheet.sourceTitle }}
            </span>
            <span v-if="isTopologySheet">共 <strong class="font-semibold text-slate-700">{{ topologyImages.length }}</strong> 张图片</span>
            <span v-else>共 <strong class="font-semibold text-slate-700">{{ currentSheet.row_count }}</strong> 条记录 · <strong class="font-semibold text-slate-700">{{ currentSheet.headers.length }}</strong> 个字段列</span>
            <span v-if="currentSheet.headers_projected" class="text-xs text-slate-500">旧数据格式已兼容</span>
            <span
              v-if="currentSheet.sourceType === 'accounts'"
              class="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-500 border border-slate-200/60"
              title="密码、口令、登录密码列在服务端提取前已剔除，不进入提取快照"
            >
              密码列已屏蔽
            </span>
            <span v-if="currentSheet.sourceRoundText" class="text-slate-400">
              {{ currentSheet.sourceRoundText }}
            </span>
          </div>

          <!-- 合并模式的来源域筛选放在表名这一行右侧：它筛的就是这张表，不另占一行 -->
          <div class="flex flex-wrap items-center gap-x-3 gap-y-2">
            <template v-if="showSourceDomainFilter">
              <span class="font-medium text-slate-400">来源域</span>
              <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs">
                <button
                  v-for="opt in sourceDomainOptions"
                  :key="opt.value"
                  type="button"
                  class="h-7 px-2.5 text-xs font-medium transition-colors rounded-[7px]"
                  :class="sourceDomainFilter === opt.value ? 'bg-blue-600 text-white font-semibold shadow-xs' : 'text-slate-600 hover:bg-slate-100/80'"
                  @click="sourceDomainFilter = opt.value"
                >
                  {{ opt.label }}
                </button>
              </div>
              <span v-if="sourceDomainFilter !== 'all' && !isTopologySheet" class="text-slate-400">
                共 {{ totalRows }} 条来源域记录
              </span>
            </template>
            <span v-if="searchQuery && !isTopologySheet" class="text-xs sm:text-[0.8125rem] text-slate-500">
              筛选出 <strong class="text-blue-600 font-semibold">{{ totalRows }}</strong> 条符合条件
            </span>
            <button
              v-if="!isTopologySheet && (currentSheet.headers_projected || headerView === 'original')"
              type="button"
              class="btn h-8 px-2.5 text-xs text-slate-700"
              :disabled="loading"
              @click="toggleHeaderView"
            >
              {{ headerView === 'current' ? '原始表头' : '新版表头' }}
            </button>
            <button
              v-if="!isTopologySheet"
              type="button"
              class="btn h-8 px-2.5 text-xs text-slate-700"
              title="弹出大窗口查看表格"
              @click="tableExpanded = true"
            >
              <Maximize2 :size="13" class="text-slate-500" />
              <span>放大表格</span>
            </button>
          </div>
        </div>

        <p v-if="!isTopologySheet && currentSheet" class="border-b border-slate-100 bg-white px-4 py-2 text-xs text-slate-400 sm:hidden">表格可左右滑动查看完整列，也可点击上方「放大表格」。</p>

        <!-- 表格内容：vxe-table 固定 15 行展示高度，超出滚轮滚动，切换工作表时不再向上弹跳 -->
        <div v-if="isTopologySheet" :style="{ minHeight: `${gridHeight}px` }">
          <TopologySheet
            :system-id="systemId"
            :images="topologyImages"
            :restricted="currentSheet.image_preview_restricted"
            :source-round="roundText"
          />
        </div>
        <div
          v-else-if="currentSheet"
          ref="gridWrap"
          class="extract-grid-wrap"
          :style="{ height: `${gridHeight}px` }"
        >
          <vxe-table
            :key="gridKey"
            class="extract-grid"
            :data="gridRows"
            :height="gridHeight"
            border
            stripe
            :size="gridSize"
            show-overflow="title"
            show-header-overflow="title"
            :row-config="{ isHover: true, keyField: 'row_key' }"
            :column-config="{ resizable: true }"
            :keyboard-config="{ isArrow: true, isEnter: false }"
          >
            <vxe-column field="row_number" title="#" width="64" fixed="left" align="center" :resizable="false" />

            <vxe-column v-if="isMerged" field="source_review_domain" title="来源域" width="110" fixed="left">
              <template #default="{ row }">
                <span
                  class="inline-block rounded bg-slate-100/90 px-2 py-0.5 text-xs font-medium text-slate-700 border border-slate-200/70 whitespace-nowrap"
                  :title="rowSourceTitle(row)"
                >
                  {{ reviewDomainLabel(row.source_review_domain) }}
                </span>
                <span v-if="row.source_extraction_status === 'stale'" class="mt-1 block text-[0.68rem] text-amber-600">已陈旧</span>
              </template>
            </vxe-column>

            <vxe-column
              v-for="(header, cIdx) in currentSheet.headers"
              :key="cIdx + '-' + header"
              :field="`c${cIdx}`"
              :min-width="gridColumnWidth(header, cIdx)"
              :class-name="cellClass(header, cIdx)"
              :header-class-name="isKeyColumn(header, cIdx) ? 'extract-key-header' : ''"
            >
              <template #header>
                <div class="whitespace-normal text-left leading-snug font-semibold text-slate-800">
                  {{ splitHeader(header).title }}
                </div>
                <div
                  v-if="splitHeader(header).sub"
                  class="mt-0.5 max-w-[180px] text-left text-[0.68rem] font-normal leading-tight text-slate-400"
                >
                  {{ splitHeader(header).sub }}
                </div>
              </template>
              <template #default="{ row }">
                <span v-if="row[`f${cIdx}`]" class="inline-block max-w-full truncate rounded bg-amber-50 px-2 py-0.5 align-bottom font-mono text-xs text-amber-700 border border-amber-200">
                  {{ row[`c${cIdx}`] }}
                </span>
                <span v-else-if="row[`e${cIdx}`]" class="select-none text-slate-300">—</span>
                <span
                  v-else-if="isAddressColumn(header)"
                  class="inline-block max-w-full truncate rounded bg-slate-100/90 px-2 py-0.5 align-bottom font-mono text-xs font-medium text-slate-800 border border-slate-200/70"
                >
                  {{ row[`c${cIdx}`] }}
                </span>
                <span v-else class="block truncate">{{ row[`c${cIdx}`] }}</span>
              </template>
            </vxe-column>

            <!-- 无记录、无匹配或读取失败；加载中也走这里，避免 vxe 的 loading 覆盖层压住表头 -->
            <template #empty>
              <div class="py-12 text-center">
                <div v-if="rowLoading" class="flex items-center justify-center gap-2 text-xs text-slate-400">
                  <RotateCw :size="14" class="animate-spin text-blue-500" />
                  <span>正在读取工作表数据…</span>
                </div>
                <template v-else-if="rowError">
                  <p class="text-sm font-semibold text-rose-600">{{ rowError }}</p>
                  <button type="button" class="mt-2 text-xs text-blue-600" @click="loadRows">重试</button>
                </template>
                <template v-else>
                  <p class="text-sm sm:text-base font-semibold text-slate-600">{{ emptyRowTitle }}</p>
                  <p class="mt-1 text-xs sm:text-sm text-slate-400">{{ emptyRowHint }}</p>
                </template>
              </div>
            </template>
          </vxe-table>
        </div>
        <div v-if="currentSheet && !isTopologySheet" class="flex items-center justify-end gap-3 border-t border-slate-100 px-5 py-3 text-xs text-slate-500">
          <span>第 {{ page + 1 }} / {{ Math.max(1, Math.ceil(totalRows / PAGE_SIZE)) }} 页 · 每页 {{ PAGE_SIZE }} 条</span>
          <button type="button" class="rounded border px-2 py-1 disabled:opacity-40" :disabled="rowLoading || page === 0" @click="page -= 1">上一页</button>
          <button type="button" class="rounded border px-2 py-1 disabled:opacity-40" :disabled="rowLoading || (page + 1) * PAGE_SIZE >= totalRows" @click="page += 1">下一页</button>
        </div>
      </AppCard>
    </template>

    <!-- 数据来源浮层：悬停「!」时展示，沿用审核报告正文的浮层样式，不占用页面高度 -->
    <Teleport to="body">
      <div
        v-if="sourceTipVisible"
        class="pointer-events-none fixed z-[90] rounded-xl border border-slate-200/90 bg-white/95 px-4 py-3 shadow-[var(--shadow-pop)] backdrop-blur-md"
        :style="sourceTipStyle"
        role="tooltip"
      >
        <div class="flex flex-wrap items-baseline gap-x-2">
          <p class="text-sm font-semibold text-slate-800">数据来源</p>
          <p class="text-[0.7rem] text-slate-400">共 {{ metaWorkbooks.length }} 类工作簿</p>
        </div>
        <p v-if="isMerged" class="mt-0.5 text-[0.7rem] text-slate-500">合并来源：{{ mergedSourceText }}</p>
        <ul v-if="metaWorkbooks.length" class="mt-2 space-y-2.5">
          <li
            v-for="item in metaWorkbooks"
            :key="item.key"
            class="border-t border-slate-100 pt-2 first:border-t-0 first:pt-0"
          >
            <div class="flex flex-wrap items-center gap-1.5 text-xs">
              <span class="min-w-24 font-semibold text-slate-700">{{ item.label }}</span>

              <!-- 合并模式：来源域各有各的材料文件，状态与文件名按域成对列出 -->
              <template v-if="item.data.sources?.length">
                <span
                  v-for="source in item.data.sources"
                  :key="source.review_domain"
                  class="flex items-center gap-1.5"
                >
                  <span class="rounded px-1.5 py-0.5 text-[0.7rem] font-medium border" :class="workbookStatusClass(source.status)" :title="source.error?.message || ''">
                    {{ reviewDomainLabel(source.review_domain) }}·{{ workbookStatusText(source.status) }}
                  </span>
                  <span v-if="source.source_file" class="max-w-64 truncate text-slate-400" :title="source.source_file">
                    {{ source.source_file }}
                  </span>
                </span>
              </template>

              <!-- 单轮模式：只有一个工作簿状态与一个来源文件 -->
              <template v-else>
                <span class="rounded px-1.5 py-0.5 text-[0.7rem] font-medium border" :class="workbookStatusClass(item.data.status)">
                  {{ workbookStatusText(item.data.status) }}
                </span>
                <span class="max-w-72 truncate text-slate-400" :title="item.data.source_file">{{ item.data.source_file || '未提交' }}</span>
              </template>

              <span v-if="item.data.changes?.status === 'changed'" class="rounded bg-amber-50 px-1.5 py-0.5 text-[0.7rem] text-amber-700 border border-amber-200" :title="formatChangesTooltip(item.data.changes)">
                有变更
              </span>
              <span v-else-if="item.data.changes?.status === 'baseline'" class="text-[0.7rem] text-slate-400" title="本轮为该工作簿的首轮基准数据">
                首轮基准
              </span>
              <span v-else-if="item.data.changes?.status === 'template_changed'" class="text-[0.7rem] text-slate-500" title="新旧模板表头不同，不按资产增删比较">
                模板已更新
              </span>
            </div>
            <p v-if="item.data.error?.message" class="mt-1 text-[0.7rem] text-rose-600">{{ item.data.error.message }}</p>
          </li>
        </ul>
        <p v-else class="mt-2 text-slate-400">本轮没有可用的来源工作簿。</p>
      </div>
    </Teleport>

    <!-- 放大表格弹窗 -->
    <Teleport to="body">
      <Transition name="modal">
        <div
          v-if="tableExpanded && currentSheet && !isTopologySheet"
          class="fixed inset-0 z-[80] flex items-center justify-center bg-slate-900/35 p-3 backdrop-blur-xs sm:p-5"
          role="dialog"
          aria-modal="true"
          :aria-label="`${currentSheet.name} 放大表格`"
          @click.self="tableExpanded = false"
        >
          <section class="modal-card flex h-[92vh] w-[96vw] max-w-[1800px] flex-col overflow-hidden rounded-2xl border border-slate-200/90 bg-white shadow-2xl">
            <!-- 弹窗顶栏 -->
            <header class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-slate-200/80 bg-slate-50/70 px-5 py-3.5">
              <div class="flex min-w-0 flex-wrap items-center gap-2.5">
                <h3 class="truncate text-base font-bold text-slate-900">{{ currentSheet.name }}</h3>
                <span class="rounded border border-blue-200/60 bg-blue-50/80 px-2 py-0.5 text-xs font-medium text-blue-700">
                  {{ currentSheet.sourceTitle }}
                </span>
                <span class="text-xs text-slate-500">
                  共 <strong class="font-semibold text-slate-700">{{ currentSheet.row_count }}</strong> 条记录 ·
                  <strong class="font-semibold text-slate-700">{{ currentSheet.headers.length }}</strong> 个字段列
                </span>
                <span v-if="searchQuery" class="text-xs text-slate-500">
                  · 筛选出 <strong class="font-semibold text-blue-600">{{ totalRows }}</strong> 条
                </span>
              </div>

              <div class="flex flex-wrap items-center gap-2.5">
                <template v-if="showSourceDomainFilter">
                  <span class="text-xs font-medium text-slate-400">来源域</span>
                  <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs">
                    <button
                      v-for="opt in sourceDomainOptions"
                      :key="`exp-${opt.value}`"
                      type="button"
                      class="h-7 rounded-[7px] px-2.5 text-xs font-medium transition-colors"
                      :class="sourceDomainFilter === opt.value ? 'bg-blue-600 font-semibold text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100/80'"
                      @click="sourceDomainFilter = opt.value"
                    >
                      {{ opt.label }}
                    </button>
                  </div>
                </template>

                <div class="relative w-52 sm:w-64">
                  <Search :size="14" class="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-slate-400" />
                  <input
                    v-model="searchQuery"
                    type="search"
                    placeholder="搜索当前表格内容..."
                    class="field h-8.5 w-full pl-8 pr-2.5 text-xs"
                  >
                </div>

                <button
                  type="button"
                  class="btn h-8.5 px-3 text-xs"
                  aria-label="关闭放大表格"
                  @click="tableExpanded = false"
                >
                  <Minimize2 :size="14" class="text-slate-500" />
                  <span>退出放大</span>
                </button>
              </div>
            </header>

            <!-- 弹窗内快捷工作表切换条 -->
            <div
              v-if="expandableSheets.length > 1"
              class="flex shrink-0 items-center gap-1.5 overflow-x-auto border-b border-slate-100 bg-white px-5 py-2"
            >
              <button
                v-for="entry in expandableSheets"
                :key="`exp-tab-${entry.sheet.sourceType}-${entry.sheet.name}`"
                type="button"
                class="flex shrink-0 items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium transition-colors"
                :class="activeIdx === entry.idx
                  ? 'bg-blue-600 font-semibold text-white shadow-2xs'
                  : 'bg-slate-100/80 text-slate-600 hover:bg-slate-200/70 hover:text-slate-900'"
                @click="activeIdx = entry.idx"
              >
                <span>{{ entry.sheet.name }}</span>
                <span
                  class="rounded-full px-1.5 py-0.2 text-[0.65rem]"
                  :class="activeIdx === entry.idx ? 'bg-white/20 text-white' : 'bg-white text-slate-500'"
                >
                  {{ entry.sheet.row_count }}
                </span>
              </button>
            </div>

            <!-- 铺满弹窗主体高度的放大表格 -->
            <div class="min-h-0 flex-1 bg-white">
              <vxe-table
                :key="`expanded-${gridKey}`"
                class="extract-grid"
                :data="gridRows"
                height="100%"
                border
                stripe
                size="small"
                show-overflow="title"
                show-header-overflow="title"
                :row-config="{ isHover: true, keyField: 'row_key' }"
                :column-config="{ resizable: true }"
                :keyboard-config="{ isArrow: true, isEnter: false }"
              >
                <vxe-column field="row_number" title="#" width="64" fixed="left" align="center" :resizable="false" />

                <vxe-column v-if="isMerged" field="source_review_domain" title="来源域" width="110" fixed="left">
                  <template #default="{ row }">
                    <span
                      class="inline-block whitespace-nowrap rounded border border-slate-200/70 bg-slate-100/90 px-2 py-0.5 text-xs font-medium text-slate-700"
                      :title="rowSourceTitle(row)"
                    >
                      {{ reviewDomainLabel(row.source_review_domain) }}
                    </span>
                    <span v-if="row.source_extraction_status === 'stale'" class="mt-1 block text-[0.68rem] text-amber-600">已陈旧</span>
                  </template>
                </vxe-column>

                <vxe-column
                  v-for="(header, cIdx) in currentSheet.headers"
                  :key="`exp-col-${cIdx}-${header}`"
                  :field="`c${cIdx}`"
                  :min-width="gridColumnWidth(header, cIdx)"
                  :class-name="cellClass(header, cIdx)"
                  :header-class-name="isKeyColumn(header, cIdx) ? 'extract-key-header' : ''"
                >
                  <template #header>
                    <div class="whitespace-normal text-left font-semibold leading-snug text-slate-800">
                      {{ splitHeader(header).title }}
                    </div>
                    <div
                      v-if="splitHeader(header).sub"
                      class="mt-0.5 max-w-[180px] text-left text-[0.68rem] font-normal leading-tight text-slate-400"
                    >
                      {{ splitHeader(header).sub }}
                    </div>
                  </template>
                  <template #default="{ row }">
                    <span v-if="row[`f${cIdx}`]" class="inline-block max-w-full truncate rounded border border-amber-200 bg-amber-50 px-2 py-0.5 align-bottom font-mono text-xs text-amber-700">
                      {{ row[`c${cIdx}`] }}
                    </span>
                    <span v-else-if="row[`e${cIdx}`]" class="select-none text-slate-300">—</span>
                    <span
                      v-else-if="isAddressColumn(header)"
                      class="inline-block max-w-full truncate rounded border border-slate-200/70 bg-slate-100/90 px-2 py-0.5 align-bottom font-mono text-xs font-medium text-slate-800"
                    >
                      {{ row[`c${cIdx}`] }}
                    </span>
                    <span v-else class="block truncate">{{ row[`c${cIdx}`] }}</span>
                  </template>
                </vxe-column>

                <template #empty>
                  <div class="py-12 text-center">
                    <div v-if="rowLoading" class="flex items-center justify-center gap-2 text-xs text-slate-400">
                      <RotateCw :size="14" class="animate-spin text-blue-500" />
                      <span>正在读取工作表数据…</span>
                    </div>
                    <template v-else-if="rowError">
                      <p class="text-sm font-semibold text-rose-600">{{ rowError }}</p>
                      <button type="button" class="mt-2 text-xs text-blue-600" @click="loadRows">重试</button>
                    </template>
                    <template v-else>
                      <p class="text-sm font-semibold text-slate-600">{{ emptyRowTitle }}</p>
                      <p class="mt-1 text-xs text-slate-400">{{ emptyRowHint }}</p>
                    </template>
                  </div>
                </template>
              </vxe-table>
            </div>

            <!-- 底部翻页栏 -->
            <footer class="flex shrink-0 items-center justify-between gap-3 border-t border-slate-100 bg-slate-50/70 px-5 py-2.5 text-xs text-slate-500">
              <span class="text-[0.72rem] text-slate-400">支持拖拽列边框调整列宽 · 按 Esc 退出放大</span>
              <div class="flex items-center gap-3">
                <span>第 {{ page + 1 }} / {{ Math.max(1, Math.ceil(totalRows / PAGE_SIZE)) }} 页 · 每页 {{ PAGE_SIZE }} 条</span>
                <button type="button" class="rounded border bg-white px-2.5 py-1 disabled:opacity-40" :disabled="rowLoading || page === 0" @click="page -= 1">上一页</button>
                <button type="button" class="rounded border bg-white px-2.5 py-1 disabled:opacity-40" :disabled="rowLoading || (page + 1) * PAGE_SIZE >= totalRows" @click="page += 1">下一页</button>
              </div>
            </footer>
          </section>
        </div>
      </Transition>
    </Teleport>

    <LedgerHistoryDrawer
      :open="ledgerOpen"
      :system-id="systemId"
      :review-domain="reviewDomain"
      :review-domains="ledgerDomains"
      @close="ledgerOpen = false"
    />
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AlertCircle, Download, FileSpreadsheet, History, Maximize2, Minimize2, RotateCw, Search, Sparkles } from 'lucide-vue-next'
// 只按需引入表格与列，避免整包注册（vxe-grid/toolbar 等）把首屏体积翻倍。
import VxeTable from 'vxe-table/es/table/index.js'
import VxeColumn from 'vxe-table/es/column/index.js'
import AppCard from '../ui/AppCard.vue'
import LedgerHistoryDrawer from '../assets/LedgerHistoryDrawer.vue'
import TopologySheet from './TopologySheet.vue'
import { downloadSystemExtractionsXlsx, fetchAssetSummary, fetchExtractionMetadata, fetchExtractionRows, retryAssetSummary, scopeParams } from '../../api'
import { readBlobError, readError, reviewDomainLabel, reviewDomainOf, saveBlob } from '../../lib/format'
import { buildSummarySections, summaryBodyText, summaryCanRetry, summaryNeedsBackfill, summaryReasonText, summaryRetryFailure, summaryStatusLabel, summaryStatusText } from '../../lib/extractionSummary'
// 语言包与完整 CSS 由共享模块安装。
import '../../lib/vxe'

const props = defineProps({
  systemId: { type: [Number, String], default: null },
  runId: { type: [Number, String], default: null },
  // 'all' 为各域最新快照合并，其余为单个材料域；聚合模式由上层把 runId 传成 null。
  reviewDomain: { type: String, default: 'all' },
  // 系统实际存在的材料域；历史抽屉据此决定材料域能否切换，只有单域时直接锁定。
  reviewDomains: { type: Array, default: () => [] },
  rounds: { type: Array, default: () => [] },
  // 终端任务完成后由父组件递增，强制聚合视图重新取数（system/run/域可能都没变）。
  refreshKey: { type: Number, default: 0 },
})

// 优先用系统登记的材料域；旧数据没有该集合时，退回到已有轮次里的域。
const ledgerDomains = computed(() => {
  const domains = new Set()
  ;(props.reviewDomains || []).forEach((value) => {
    const domain = reviewDomainOf(value)
    if (domain && domain !== 'all') domains.add(domain)
  })
  if (!domains.size) {
    ;(props.rounds || []).forEach((run) => {
      const domain = reviewDomainOf(run.review_domain || run.domain)
      if (domain && domain !== 'all') domains.add(domain)
    })
  }
  return [...domains]
})

const loading = ref(false)
const error = ref('')
const extractions = ref(null)
// 正在重试的具体来源轮次 id；null 表示当前没有重试在排队。
const retryingRunId = ref(null)

// 「数据来源」浮层：与审核报告正文一致，悬停「!」时按锚点位置弹出，不占页面高度。
const sourceTipVisible = ref(false)
const sourceTipStyle = ref({})

function showSourceTip(event) {
  const rect = event.currentTarget.getBoundingClientRect()
  const width = Math.min(620, window.innerWidth - 24)
  const left = Math.min(Math.max(12, rect.left), window.innerWidth - width - 12)
  const openUp = rect.bottom + 320 > window.innerHeight
  sourceTipStyle.value = openUp
    ? { left: `${left}px`, width: `${width}px`, bottom: `${window.innerHeight - rect.top + 8}px` }
    : { left: `${left}px`, width: `${width}px`, top: `${rect.bottom + 8}px` }
  sourceTipVisible.value = true
}

function hideSourceTip() {
  sourceTipVisible.value = false
}
const downloadingXlsx = ref(false)
const downloadError = ref('')
const ledgerOpen = ref(false)
const tableExpanded = ref(false)
const selectedCategory = ref('all') // 'all' 或 WORKBOOK_LABELS 中的工作簿类型
const activeIdx = ref(0)
const headerView = ref('current')
// 只由【示例】填表说明行组成的工作表：屏蔽后没有任何真实数据，直接不展示页签。
const sampleOnlySheets = ref(new Set())
const SAMPLE_PROBE_MAX_ROWS = 20
let probeControllers = []
let probeTimer = null
const searchQuery = ref('')
const appliedSearch = ref('')
const sourceDomainFilter = ref('all')
const page = ref(0)
const PAGE_SIZE = 100
const pageRows = ref([])
const totalRows = ref(0)
const rowLoading = ref(false)
const rowError = ref('')
let dataController = null
let rowsController = null
let searchTimer = null

let pollTimer = null
let pollCount = 0
// 概述生成包含 AI 排队与调用，4 秒间隔最多轮询约 3 分钟。
const MAX_POLLS = 45
// 历史“仅接口表、无概述”轮次可能由后台按批回填；仅在还没有最终原因时做少量低频探测，
// 已判定来源隔离/无来源记录的概述不会再变化，不再探测。
let probeCount = 0
const MAX_PROBES = 6
const PROBE_INTERVAL_MS = 15000

// 后端按审核类别返回工作簿：BM/S 为接口清单与系统资产表（两域都可另含可选的容器 K8S），OS 为交维设备清单与主机账号清单。
const WORKBOOK_LABELS = {
  interfaces: '接口清单',
  assets: '系统资产表',
  k8s: '容器 K8S 资产表',
  devices: '交维设备清单',
  accounts: '主机账号清单',
}

const workbooks = computed(() => extractions.value?.workbooks || {})

// 合并结果的判定：顶层 review_domain 为 all 并带回各来源轮次。
const isMerged = computed(() => extractions.value?.review_domain === 'all' && Array.isArray(extractions.value?.source_runs))

// 提取族接口的范围参数：带 run_id 看历史轮次，否则按 review_domain 取；
// 两者冲突会 404，所以统一由 scopeParams 互斥构造，组件内不再自行判断。
// 聚合模式必须显式给 review_domain=all，不能什么都不传（会落到全局最近单轮的兼容分支）。
const scope = computed(() => scopeParams({
  reviewDomain: props.reviewDomain,
  runId: props.runId,
}))
const extractionScope = computed(() => ({ ...scope.value, header_view: headerView.value }))

// 合并模式各域最新轮次：{ review_domain, review_run_id, run_no, domain_run_no }
const sourceRuns = computed(() => (isMerged.value ? extractions.value.source_runs : []))

const mergedSourceText = computed(() => sourceRuns.value
  .map((source) => `${reviewDomainLabel(source.review_domain)}第 ${source.domain_run_no ?? source.run_no} 轮`)
  .join('、'))

// 轮次 id -> 轮次对象：合并模式用顶层 source_runs，单轮模式回落到 rounds 列表。
const roundMap = computed(() => {
  const map = {}
  props.rounds.forEach((round) => {
    if (round.id) map[round.id] = round
  })
  return map
})

const sourceRunMap = computed(() => {
  const map = {}
  sourceRuns.value.forEach((source) => {
    if (source?.review_run_id) map[source.review_run_id] = source
  })
  return map
})

// 轮次文字：「B 域第 2 轮（域内第 2 轮）」；域无从得知时只给全局轮次。
function roundText(runId) {
  if (!runId) return ''
  const merged = sourceRunMap.value[runId]
  if (merged) {
    return `${reviewDomainLabel(merged.review_domain)}第 ${merged.run_no} 轮（域内第 ${merged.domain_run_no ?? merged.run_no} 轮）`
  }
  const round = roundMap.value[runId]
  if (!round) return ''
  const domain = reviewDomainOf(round.review_domain || round.domain)
  const domainPart = domain && domain !== 'all' ? reviewDomainLabel(domain) : ''
  return `${domainPart}第 ${round.run_no} 轮（域内第 ${round.domain_run_no ?? round.run_no} 轮）`
}

// 只列出后端实际返回的工作簿；不属于当前范围、或未提交的工作簿整个键都不存在。
const categoryOptions = computed(() => [
  { label: '全部表格', value: 'all' },
  ...Object.entries(WORKBOOK_LABELS)
    .filter(([kind]) => workbooks.value[kind])
    .map(([kind, label]) => ({ label, value: kind })),
])

const currentRunNo = computed(() => extractions.value?.run_no || null)
const assetSummary = computed(() => extractions.value?.summary || null)
const assetSummaryText = computed(() => summaryBodyText(assetSummary.value))
const assetSummaryReason = computed(() => summaryReasonText(assetSummary.value))
const assetSummaryStatusLabel = computed(() => summaryStatusLabel(assetSummary.value, isMerged.value))

const hasAnyWorkbookData = computed(() => {
  const wb = workbooks.value
  const kinds = Object.keys(WORKBOOK_LABELS)
  const validStatus = (s) => ['ready', 'inherited', 'stale', 'failed', 'ambiguous'].includes(s)
  return Boolean(
    kinds.some((kind) => wb[kind]?.sheets?.length) ||
    assetSummary.value ||
    kinds.some((kind) => validStatus(wb[kind]?.status)),
  )
})

// 元信息栏逐项展示各工作簿来源与状态。
const metaWorkbooks = computed(() => Object.entries(WORKBOOK_LABELS)
  .filter(([kind]) => workbooks.value[kind])
  .map(([kind, label]) => ({ key: kind, label, data: workbooks.value[kind] })))

// summary.source_run_id 是生成说明所在的轮次，不代表该轮次有资产表，文案要与此区分。
const assetSummaryRoundText = computed(() => {
  const text = roundText(assetSummary.value?.source_run_id)
  return text ? `概述生成于 ${text}` : ''
})

// 各域概述分段：隔离来源/无来源记录只展示服务端原因，且不提供重试入口。
const summarySections = computed(() => buildSummarySections(assetSummary.value, sourceRuns.value))

// 将各工作簿的 sheets 组合成台账；填写说明不属于台账内容，统一过滤。
const allSheets = computed(() => {
  const list = []
  Object.entries(WORKBOOK_LABELS).forEach(([kind, label]) => {
    const workbook = workbooks.value[kind]
    if (!workbook?.sheets) return
    const changedSet = new Set([...(workbook.changes?.changed || []), ...(workbook.changes?.added || [])])
    workbook.sheets.forEach((sheet) => {
      if (sheet.name.includes('填写说明')) return
      const isTopology = kind === 'assets' && sheet.name === '系统拓扑图'
      // 合并模式下工作簿的 source_run_id 只是首个可用来源，挂到每个 Sheet 上会误导，故只在单轮模式显示。
      const sourceRound = !isMerged.value && workbook.source_run_id ? roundText(workbook.source_run_id) : ''
      list.push({
        ...sheet,
        isTopology,
        images: (sheet.images || []).map(image => ({
          ...image,
          source_run_id: image.source_run_id || workbook.source_run_id,
        })),
        sourceType: kind,
        sourceTitle: label,
        sourceRoundText: sourceRound ? `数据来自 ${sourceRound}` : '',
        isChanged: changedSet.has(sheet.name),
      })
    })
  })
  return list
})

const visibleSheets = computed(() => allSheets.value.filter((sheet) => !sampleOnlySheets.value.has(sheetKey(sheet))))

const displaySheets = computed(() => {
  if (selectedCategory.value === 'all') return visibleSheets.value
  return visibleSheets.value.filter((s) => s.sourceType === selectedCategory.value)
})

watch(selectedCategory, () => {
  activeIdx.value = 0
})

// 隐藏工作表后页签数量可能变少，把选中位置收回到有效范围。
watch(() => displaySheets.value.length, (length) => {
  if (activeIdx.value > length - 1) activeIdx.value = Math.max(0, length - 1)
})

// 换轮次或换范围后某些工作簿可能不再返回，回落到全部表格，避免停在空分类。
watch(categoryOptions, (options) => {
  if (!options.some((option) => option.value === selectedCategory.value)) {
    selectedCategory.value = 'all'
  }
})

const currentSheet = computed(() => displaySheets.value[activeIdx.value] || null)
const isTopologySheet = computed(() => Boolean(currentSheet.value?.isTopology))
const expandableSheets = computed(() => displaySheets.value
  .map((sheet, idx) => ({ sheet, idx }))
  .filter(({ sheet }) => !sheet.isTopology))

watch([currentSheet, isTopologySheet], ([sheet, topology]) => {
  if (!sheet || topology) tableExpanded.value = false
})
const topologyImages = computed(() => (currentSheet.value?.images || []).filter(image => (
  sourceDomainFilter.value === 'all' || image.source_review_domain === sourceDomainFilter.value
)))

// 当前工作表所属工作簿的各来源（合并模式）：既用于来源域筛选，也用于陈旧提示。
const currentSheetSources = computed(() => {
  const kind = currentSheet.value?.sourceType
  return kind ? (workbooks.value[kind]?.sources || []) : []
})

// 「全部」+ 该工作簿实际出现的来源域；顺序固定按 B/M/S/S-OS，未知域排后。
const sourceDomainOptions = computed(() => {
  const domains = new Set()
  currentSheetSources.value.forEach((source) => { if (source.review_domain) domains.add(reviewDomainOf(source.review_domain)) })
  pageRows.value.forEach((row) => { if (row.source_review_domain) domains.add(reviewDomainOf(row.source_review_domain)) })
  const known = ['B', 'M', 'S', 'S-OS'].filter((domain) => domains.has(domain))
  const rest = [...domains].filter((domain) => !['B', 'M', 'S', 'S-OS'].includes(domain))
  return [{ value: 'all', label: '全部' }, ...[...known, ...rest].map((value) => ({ value, label: reviewDomainLabel(value) }))]
})

// 来源域筛选只在合并结果里出现（同名 Sheet 由多个来源域合并而来），且要真有多个域才值得出这一排按钮。
const showSourceDomainFilter = computed(() => isMerged.value
  && Boolean(currentSheet.value)
  && sourceDomainOptions.value.length > 2)

// 某个来源解析失败或沿用旧值时后端会把工作簿整体压成 stale；
// 各域状态已在「数据来源」浮层里逐条列出，行上还有「已陈旧」标记，这里不再重复提示。

// 合并后同一行的来源域由 source_review_domain 标识；来源轮次取行上的 source_run_id。
function rowSourceTitle(row) {
  const text = roundText(row.source_run_id)
  if (text) return `来自 ${text}`
  const label = reviewDomainLabel(row.source_review_domain)
  return row.source_run_id ? `${label}（沿用历史轮次数据）` : label
}

// 材料模板里用来做填表说明的【示例】行会被当成真实数据提取出来；它不属于交维内容，展示时直接屏蔽。
function isSampleRow(row) {
  if (row?.is_sample === true) return true
  return (row?.values || []).some((value) => {
    if (typeof value === 'string') return value.includes('【示例】')
    if (isFormula(value)) return String(value.formula || '').includes('【示例】')
    return false
  })
}

function sheetKey(sheet) {
  return `${sheet?.sourceType || ''}\u0000${sheet?.name || ''}`
}

function hideSampleOnlySheet(sheet) {
  const key = sheetKey(sheet)
  if (!key || sampleOnlySheets.value.has(key)) return
  const next = new Set(sampleOnlySheets.value)
  next.add(key)
  sampleOnlySheets.value = next
}

function resetSampleProbes() {
  clearTimeout(probeTimer)
  probeTimer = null
  probeControllers.forEach((controller) => controller.abort())
  probeControllers = []
  if (sampleOnlySheets.value.size) sampleOnlySheets.value = new Set()
}

// 只探测行数很少的工作表：整表只有【示例】说明行时，页签直接不显示。
// 行数较多的表一定有真实数据，不必额外请求；探测失败就保留页签，打开时再按实际行判断。
async function probeSampleOnlySheets() {
  if (!props.systemId) return
  const scopeValue = extractionScope.value
  const targets = allSheets.value.filter((sheet) => {
    const count = Number(sheet.row_count)
    return count > 0 && count <= SAMPLE_PROBE_MAX_ROWS && !sampleOnlySheets.value.has(sheetKey(sheet))
  })
  for (const sheet of targets) {
    const controller = new AbortController()
    probeControllers.push(controller)
    try {
      const result = await fetchExtractionRows(props.systemId, {
        ...scopeValue,
        workbook_type: sheet.sourceType,
        sheet_name: sheet.name,
        offset: 0,
        limit: 100,
      }, controller.signal)
      if (controller.signal.aborted) return
      const rows = result.rows || []
      const total = Number(result.total ?? rows.length)
      if (rows.length && total <= rows.length && rows.every(isSampleRow)) hideSampleOnlySheet(sheet)
    } catch (_error) {
      if (controller.signal.aborted) return
    }
  }
}

const filteredRows = computed(() => pageRows.value.filter((row) => !isSampleRow(row)))

// 表格容器实测宽度决定列宽与行密度：窄屏/浏览器放大时收窄列、改用 mini 行高，
// 宽屏再恢复完整默认列宽。用容器宽度而不是 window.innerWidth，避免侧边栏折叠时判断失真。
const gridWrap = ref(null)
const gridWidth = ref(0)
let gridObserver = null

// 表格固定保留 15 行高度（small 行高 40px / mini 行高 36px + 表头），超出在表内滚轮滚动，切换工作表不弹跳。
const GRID_VISIBLE_ROWS = 15

const GRID_WIDTH_PRESETS = {
  compact: { url: 180, address: 132, key: 136, base: 88 },
  medium: { url: 200, address: 142, key: 144, base: 94 },
  regular: { url: 220, address: 150, key: 150, base: 100 },
}

const gridDensity = computed(() => {
  if (!gridWidth.value) return 'regular'
  if (gridWidth.value < 760) return 'compact'
  if (gridWidth.value < 1040) return 'medium'
  return 'regular'
})

const gridSize = computed(() => (gridDensity.value === 'compact' ? 'mini' : 'small'))
const gridHeight = computed(() => {
  const rowHeight = gridSize.value === 'mini' ? 36 : 40
  const headerHeight = gridSize.value === 'mini' ? 44 : 48
  return GRID_VISIBLE_ROWS * rowHeight + headerHeight
})
const gridWidths = computed(() => GRID_WIDTH_PRESETS[gridDensity.value])

function measureGridWidth() {
  const next = Math.round(gridWrap.value?.clientWidth || 0)
  if (next && next !== gridWidth.value) gridWidth.value = next
}

function bindGridObserver() {
  gridObserver?.disconnect()
  gridObserver = null
  if (!gridWrap.value) return
  if (typeof ResizeObserver !== 'undefined') {
    gridObserver = new ResizeObserver((entries) => {
      const next = Math.round(entries[0]?.contentRect?.width || 0)
      if (next && next !== gridWidth.value) gridWidth.value = next
    })
    gridObserver.observe(gridWrap.value)
  }
  measureGridWidth()
}

function handleGridResize() {
  measureGridWidth()
}

// 切换系统/轮次/工作表时强制重建表格列，避免上一张表的拖拽宽度与列状态残留。
// 宽度断点也纳入 key：缩放或侧栏折叠跨档时重新套用该档默认列宽。
const gridKey = computed(() => [
  props.systemId,
  props.runId,
  props.reviewDomain,
  currentSheet.value ? sheetKey(currentSheet.value) : '',
  isMerged.value ? 'merged' : 'single',
  gridDensity.value,
].join('|'))

watch(currentSheet, async (sheet) => {
  if (!sheet) {
    gridObserver?.disconnect()
    gridObserver = null
    return
  }
  await nextTick()
  bindGridObserver()
})

// vxe-table 按 field 取值：把 values 数组摊平成 c{idx}，并预计算公式/空值标记，
// 这样列宽拖拽、溢出提示和后续复制拿到的都是单元格实际文本。
const gridRows = computed(() => filteredRows.value.map((row, index) => {
  const flat = {
    ...row,
    row_key: `${row.source_review_domain || ''}-${row.row_number || index}-${index}`,
    // 行号按当前页连续编号：源 Excel 行号会因屏蔽【示例】行而跳号，和表内「序号」列对不上。
    row_number: page.value * PAGE_SIZE + index + 1,
  }
  ;(currentSheet.value?.headers || []).forEach((_header, cIdx) => {
    const value = row.values?.[cIdx]
    flat[`c${cIdx}`] = cellText(value)
    flat[`f${cIdx}`] = isFormula(value)
    flat[`e${cIdx}`] = !isFormula(value) && !hasCellValue(value)
  })
  return flat
}))

// 公式展示为公式文本（不当作有效值），其余沿用表格单元格的显示规则。
function cellText(value) {
  if (isFormula(value)) return String(value.formula || '')
  if (!hasCellValue(value)) return ''
  return renderCell(value)
}

// URL 往往很长，单独给更宽的初始列；关键实体、地址列次之，其余列保持统一最小宽度。
// 列宽只是默认值，用户仍可拖拽调整。
function isUrlColumn(header) {
  return /URL|URI|链接/i.test(String(header || ''))
}

function gridColumnWidth(header, idx) {
  const widths = gridWidths.value
  if (isUrlColumn(header)) return widths.url
  if (isAddressColumn(header)) return widths.address
  if (isKeyColumn(header, idx)) return widths.key
  return widths.base
}

const emptyRowHint = computed(() => {
  // 这一页取到了记录却一条都不剩，说明整页都是被屏蔽的示例行。
  if (pageRows.value.length) return '当前工作表只有【示例】填表说明行，已在前端屏蔽'
  if (searchQuery.value) return '请尝试清除或更改搜索关键字'
  if (sourceDomainFilter.value !== 'all') return '当前工作表没有来自该来源域的记录'
  return '当前工作表暂无数据行'
})

const emptyRowTitle = computed(() => {
  if (pageRows.value.length) return '示例行已屏蔽'
  return searchQuery.value ? '未找到匹配记录' : '暂无记录'
})

async function loadRows() {
  rowsController?.abort()
  const controller = new AbortController()
  rowsController = controller
  pageRows.value = []
  rowError.value = ''
  const sheet = currentSheet.value
  if (loading.value || !sheet || sheet.isTopology || !props.systemId) {
    totalRows.value = 0
    rowLoading.value = false
    return
  }
  rowLoading.value = true
  try {
    const result = await fetchExtractionRows(props.systemId, {
      ...extractionScope.value,
      workbook_type: sheet.sourceType, sheet_name: sheet.name,
      offset: page.value * PAGE_SIZE, limit: PAGE_SIZE, q: appliedSearch.value,
      source_review_domain: sourceDomainFilter.value,
    }, controller.signal)
    if (controller.signal.aborted) return
    // 打开的工作表如果整表都是被屏蔽的【示例】行，就不再保留这个页签，直接切到相邻工作表。
    const rows = result.rows || []
    const onlySamples = !appliedSearch.value
      && sourceDomainFilter.value === 'all'
      && page.value === 0
      && rows.length > 0
      && Number(result.total ?? rows.length) <= rows.length
      && rows.every(isSampleRow)
    if (onlySamples) {
      hideSampleOnlySheet(sheet)
      return
    }
    pageRows.value = result.rows
    totalRows.value = result.total
  } catch (err) {
    if (!controller.signal.aborted) rowError.value = readError(err, '读取工作表失败。')
  } finally {
    if (rowsController === controller) rowLoading.value = false
  }
}

let watchedSheet = currentSheet.value
watch([currentSheet, page, sourceDomainFilter, appliedSearch], ([sheet]) => {
  const sheetChanged = sheetKey(sheet) !== sheetKey(watchedSheet)
  watchedSheet = sheet
  if (sheetChanged) {
    if (page.value !== 0) {
      page.value = 0
      return
    }
    if (sourceDomainFilter.value !== 'all') {
      sourceDomainFilter.value = 'all'
      return
    }
  }
  loadRows()
})
watch(searchQuery, () => {
  rowsController?.abort()
  rowLoading.value = true
  pageRows.value = []
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    const query = searchQuery.value.trim()
    if (query === appliedSearch.value) loadRows()
    else appliedSearch.value = query
  }, 300)
})

// 将包含换行或括号说明的长表头拆分为主标题与副标题，避免列宽被长说明撑开。
function splitHeader(raw) {
  const text = String(raw || '').trim()
  if (!text) return { title: '—', sub: '' }
  const lines = text.split(/\r?\n/).map((s) => s.trim()).filter(Boolean)
  if (lines.length > 1) {
    return { title: lines[0], sub: lines.slice(1).join(' ') }
  }
  const match = text.match(/^(.+?)\s*([（(][^）)]+[）)])$/)
  if (match && match[1].length >= 2) {
    return { title: match[1].trim(), sub: match[2].trim() }
  }
  return { title: text, sub: '' }
}

// 关键实体列（主机名、各类名称、模块名、用户名、网段）加粗突出，作为扫读锚点。
// 序号只是行序不承载信息，明确排除；其余工作表首列通常也是该表的实体标识，作为兜底。
function isKeyColumn(header, idx) {
  const h = String(header || '')
  if (/^(序号|编号)$/.test(h.trim())) return false
  if (/主机名|名称|模块名|用户名|帐号名|IP网段/.test(h)) return true
  return idx === 0
}

// IP、VIP、URL、网段等地址列以浅底胶囊等宽样式突出。
function isAddressColumn(header) {
  const h = String(header || '')
  return /\bIP\b|IPV4|VIP|URL|网段|映射地址/i.test(h)
}

function isCodeLike(header) {
  return /IP|URL|地址|端口|UUID|MDCN|ID|CPU|内存|磁盘|版本|编号|序号|目录|路径|命令|vg|lv/i.test(header)
}

function cellClass(header, idx) {
  const classes = []
  if (isKeyColumn(header, idx)) {
    classes.push('font-semibold text-slate-900')
  } else {
    classes.push('text-slate-700')
  }
  if (isCodeLike(header) && !isAddressColumn(header)) {
    classes.push('font-mono text-xs')
  }
  return classes.join(' ')
}

// 合并后缺列补 null，一律按「空」渲染，不要把 null 字样显示出来。
function hasCellValue(val) {
  return val !== null && val !== undefined && val !== ''
}

function isFormula(val) {
  return typeof val === 'object' && val !== null && Boolean(val.formula)
}

function renderCell(val) {
  if (typeof val === 'boolean') return val ? '是' : '否'
  return String(val)
}

function formatChangesTooltip(changes) {
  if (!changes || changes.status !== 'changed') return ''
  const parts = []
  if (changes.added?.length) parts.push(`新增工作表: ${changes.added.join('、')}`)
  if (changes.changed?.length) parts.push(`变更工作表: ${changes.changed.join('、')}`)
  if (changes.removed?.length) parts.push(`移除工作表: ${changes.removed.join('、')}`)
  return parts.join('\n')
}

function workbookStatusText(status) {
  const map = {
    ready: '本轮解析',
    inherited: '沿用历史',
    stale: '材料已陈旧',
    missing: '未提交',
    failed: '解析失败',
    ambiguous: '路径冲突',
  }
  return map[status] || status || '未知'
}

function workbookStatusClass(status) {
  if (status === 'ready') return 'bg-emerald-50 text-emerald-700 border-emerald-200'
  if (status === 'inherited') return 'bg-blue-50 text-blue-700 border-blue-200'
  if (status === 'stale') return 'bg-amber-50 text-amber-700 border-amber-200'
  if (status === 'failed' || status === 'ambiguous') return 'bg-rose-50 text-rose-700 border-rose-200'
  return 'bg-slate-100 text-slate-600 border-slate-200'
}

function summaryStatusBadgeClass(status) {
  if (status === 'ready') return 'bg-emerald-50 text-emerald-700 border-emerald-200/60'
  if (status === 'pending' || status === 'generating') return 'bg-blue-50 text-blue-700 border-blue-200/60'
  if (status === 'failed') return 'bg-rose-50 text-rose-700 border-rose-200/60'
  return 'bg-slate-100 text-slate-600 border-slate-200/60'
}

function toggleHeaderView() {
  if (loading.value) return
  headerView.value = headerView.value === 'current' ? 'original' : 'current'
  page.value = 0
  loadData(true, sheetKey(currentSheet.value))
}

async function loadData(resetPoll = true, selectedSheetKey = null) {
  dataController?.abort()
  rowsController?.abort()
  pageRows.value = []
  clearTimeout(pollTimer)
  if (!props.systemId) {
    loading.value = false
    return
  }
  // 换轮次/范围后重新判断哪些工作表只有示例行，避免沿用上一轮的结论。
  resetSampleProbes()
  const controller = new AbortController()
  dataController = controller
  if (resetPoll) {
    pollCount = 0
    probeCount = 0
    loading.value = true
  }
  error.value = ''
  try {
    const res = await fetchExtractionMetadata(props.systemId, extractionScope.value, controller.signal)
    if (controller.signal.aborted) return
    extractions.value = res
    if (selectedSheetKey) {
      const index = displaySheets.value.findIndex((sheet) => sheetKey(sheet) === selectedSheetKey)
      if (index >= 0) activeIdx.value = index
    }
    // 稍后再探测示例表，先让当前工作表的数据请求拿到队列，避免首屏被探测请求拖慢。
    clearTimeout(probeTimer)
    probeTimer = setTimeout(probeSampleOnlySheets, 1200)
    schedulePoll()
  } catch (err) {
    if (!controller.signal.aborted) error.value = readError(err, '读取标准清单提取数据失败。')
  } finally {
    if (resetPoll && dataController === controller) {
      loading.value = false
    }
  }
}

async function pollSummary() {
  const systemId = props.systemId
  const controller = dataController
  if (!systemId || !controller || controller.signal.aborted) return
  try {
    // 聚合模式同样只取轻量的 assets-summary，参数与 metadata 保持同一范围。
    const result = await fetchAssetSummary(systemId, scopeParams({ reviewDomain: props.reviewDomain, runId: props.runId }), controller.signal)
    if (controller.signal.aborted || dataController !== controller) return
    if (result && extractions.value) {
      extractions.value.summary = result.summary
    }
    rowError.value = ''
  } catch (err) {
    if (!controller.signal.aborted) rowError.value = readError(err, '读取概述状态失败。')
  }
  if (!controller.signal.aborted) schedulePoll()
}

// 历史轮次可能由后台按批回填接口清单概述：assets 行可能还不存在，summary 也可能为空。
// 只有没有最终原因的“暂无正文”才继续探测；已判定隔离来源或无来源记录的概述不会再变化。
function summaryAwaitingBackfill() {
  const wb = workbooks.value
  if (!wb.interfaces?.sheets?.length) return false
  if (wb.assets && !['missing', 'failed', 'ambiguous'].includes(wb.assets.status)) return false
  const summary = assetSummary.value
  if (!isMerged.value) return summaryNeedsBackfill(summary)
  const sections = summary?.domain_summaries || []
  return (wb.interfaces.sources || []).some((source) => {
    if (!['ready', 'inherited'].includes(source.status)) return false
    const entry = sections.find((item) => item.review_domain === source.review_domain)
    return summaryNeedsBackfill(entry)
  })
}

function schedulePoll() {
  clearTimeout(pollTimer)
  const status = assetSummary.value?.status
  if (status === 'pending' || status === 'generating') {
    if (pollCount < MAX_POLLS) {
      pollCount += 1
      pollTimer = setTimeout(() => {
        pollSummary()
      }, 4000)
    }
    return
  }
  // 有正文或已给出最终原因的 unavailable 是最终结论，不再探测。
  if (summaryAwaitingBackfill() && probeCount < MAX_PROBES) {
    probeCount += 1
    pollTimer = setTimeout(() => {
      pollSummary()
    }, PROBE_INTERVAL_MS)
  }
}

async function downloadXlsx() {
  if (!props.systemId || downloadingXlsx.value) return
  downloadingXlsx.value = true
  downloadError.value = ''
  try {
    const { blob, filename } = await downloadSystemExtractionsXlsx(props.systemId, scope.value)
    saveBlob(blob, filename)
  } catch (err) {
    // 下载失败只提示本行，避免整页被错误卡片替换掉。
    downloadError.value = await readBlobError(err, '提取信息表下载失败。')
  } finally {
    downloadingXlsx.value = false
  }
}

// 重试已被后端判定为隔离来源/无来源记录时，把 409 detail 的 code/message 落回对应概述卡片；
// 不再显示排队中或可重试，也停止后台补算探测。
function applySummaryRetryFailure(targetRunId, failure) {
  const section = summarySections.value.find((item) => Number(item.retryRunId) === Number(targetRunId))
  const domainSummaries = assetSummary.value?.domain_summaries
  const entry = section && Array.isArray(domainSummaries)
    ? domainSummaries.find((item) => reviewDomainOf(item.review_domain) === section.reviewDomain)
    : assetSummary.value
  if (!entry) {
    error.value = failure.message
    return
  }
  entry.status = 'unavailable'
  entry.text = ''
  entry.error = { code: failure.code, message: failure.message }
  probeCount = MAX_PROBES
}

// 重试按来源轮次逐个发起：合并模式的每个概述分段传自己的 review_run_id，
// 单轮模式不带参数，回落到当前查看的轮次。
async function handleRetrySummary(retryRunId = null) {
  const targetRunId = Number(retryRunId) || props.runId || extractions.value?.review_run_id
  if (!props.systemId || !targetRunId || retryingRunId.value !== null) return
  const controller = dataController
  retryingRunId.value = targetRunId
  try {
    await retryAssetSummary(props.systemId, targetRunId)
    if (controller?.signal.aborted || dataController !== controller) return
    const section = summarySections.value.find((item) => Number(item.retryRunId) === Number(targetRunId))
    const entry = assetSummary.value?.domain_summaries?.find((item) => reviewDomainOf(item.review_domain) === section?.reviewDomain)
    if (entry) entry.status = 'pending'
    else if (assetSummary.value) assetSummary.value.status = 'pending'
    pollCount = 0
    probeCount = 0
    await pollSummary()
  } catch (err) {
    if (controller?.signal.aborted || dataController !== controller) return
    const failure = summaryRetryFailure(err)
    if (failure.final) {
      applySummaryRetryFailure(targetRunId, failure)
      return
    }
    error.value = readError(err, '重试生成概述失败。')
  } finally {
    retryingRunId.value = null
  }
}

watch(
  () => [props.systemId, props.runId, props.reviewDomain, props.refreshKey],
  () => {
    rowsController?.abort()
    extractions.value = null
    activeIdx.value = 0
    headerView.value = 'current'
    page.value = 0
    clearTimeout(searchTimer)
    searchQuery.value = ''
    appliedSearch.value = ''
    sourceDomainFilter.value = 'all'
    downloadError.value = ''
    loadData()
  },
  { immediate: true },
)

function handleExpandedEsc(event) {
  if (event.key === 'Escape' && tableExpanded.value) {
    event.preventDefault()
    tableExpanded.value = false
  }
}

onMounted(() => {
  window.addEventListener('resize', handleGridResize)
  window.addEventListener('keydown', handleExpandedEsc)
})

onBeforeUnmount(() => {
  clearTimeout(pollTimer)
  clearTimeout(searchTimer)
  dataController?.abort()
  rowsController?.abort()
  clearTimeout(probeTimer)
  probeControllers.forEach((controller) => controller.abort())
  gridObserver?.disconnect()
  gridObserver = null
  window.removeEventListener('resize', handleGridResize)
  window.removeEventListener('keydown', handleExpandedEsc)
})
</script>
