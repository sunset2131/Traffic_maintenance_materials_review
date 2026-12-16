<template>
  <div class="flex flex-col gap-5">
    <AppCard body-class="p-0">
      <template #header>
        <div class="min-w-0">
          <div class="flex flex-wrap items-center gap-2">
            <h2 class="label text-slate-800">{{ currentHeader.title }}</h2>
            <template v-if="activeTab === 'os'">
              <span class="num rounded-full border border-blue-200/60 bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-600">
                主机数（X）：{{ formatWorkload(osData.hostCount) }}
              </span>
              <span
                class="num inline-flex items-center gap-1 rounded-full border border-slate-200/80 bg-slate-100/80 px-2 py-0.5 text-xs font-semibold text-slate-700"
                :title="trendTitle(osTotalTrend)"
              >
                <span>合计：{{ formatWorkload(osData.total) }} 年/人天</span>
                <span
                  v-if="osTotalTrend.direction !== 'none'"
                  class="inline-flex items-center gap-0.5 font-semibold"
                  :class="trendColorClass(osTotalTrend)"
                >
                  <ArrowUp v-if="osTotalTrend.direction === 'up'" :size="12" :stroke-width="2.5" />
                  <ArrowDown v-else :size="12" :stroke-width="2.5" />
                  {{ formatTrendDelta(osTotalTrend) }}
                </span>
              </span>
            </template>
            <template v-else>
              <span class="num rounded-full border border-blue-200/60 bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-600">
                {{ mwData.gradeLabel }}（G={{ formatFactor(mwData.gradeFactor) }}）· {{ formatWorkload(mwData.totalCount) }} 个/套
              </span>
              <span
                class="num inline-flex items-center gap-1 rounded-full border border-slate-200/80 bg-slate-100/80 px-2 py-0.5 text-xs font-semibold text-slate-700"
                :title="trendTitle(mwSummaryTrend)"
              >
                <span>合计：{{ formatWorkload(mwData.totals.summary) }} 人天</span>
                <span
                  v-if="mwSummaryTrend.direction !== 'none'"
                  class="inline-flex items-center gap-0.5 font-semibold"
                  :class="trendColorClass(mwSummaryTrend)"
                >
                  <ArrowUp v-if="mwSummaryTrend.direction === 'up'" :size="12" :stroke-width="2.5" />
                  <ArrowDown v-else :size="12" :stroke-width="2.5" />
                  {{ formatTrendDelta(mwSummaryTrend) }}
                </span>
              </span>
            </template>
          </div>
          <p class="mt-0.5 text-xs text-slate-500">{{ currentHeader.subtitle }}</p>
        </div>
      </template>

      <template #actions>
        <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs" role="tablist" aria-label="纳管工作量分类">
          <button
            v-for="tab in subTabs"
            :key="tab.key"
            type="button"
            role="tab"
            :aria-selected="activeTab === tab.key"
            class="inline-flex h-7.5 items-center gap-1.5 rounded-[8px] px-3 text-xs font-medium transition-colors"
            :class="activeTab === tab.key
              ? 'bg-blue-600 font-semibold text-white shadow-xs'
              : 'text-slate-600 hover:bg-slate-100/80'"
            @click="activeTab = tab.key"
          >
            <component :is="tab.icon" :size="13" />
            {{ tab.label }}
          </button>
        </div>
      </template>

      <p class="border-b border-slate-100 px-4 py-2 text-xs text-slate-400 sm:hidden">表格列较多，可左右滑动查看完整内容。</p>

      <!-- OS纳管表格 -->
      <div v-if="activeTab === 'os'" class="overflow-x-auto">
        <table class="w-full min-w-[960px] border-collapse text-left text-sm">
          <thead>
            <tr class="border-b border-amber-200/80 bg-amber-50/75">
              <th class="w-48 border-r border-amber-200/80 px-4 py-2.5 text-xs font-semibold text-amber-950">
                <label for="os-host-count-input" class="inline-flex cursor-pointer items-center gap-1.5">
                  <span>主机数（X）</span>
                  <span class="inline-flex items-center gap-0.5 rounded-full bg-amber-500 px-1.5 py-0.5 text-[0.65rem] font-semibold text-white shadow-2xs">
                    <Pencil :size="9" />
                    可自定义
                  </span>
                </label>
              </th>
              <th colspan="5" class="px-4 py-2.5 text-xs font-medium text-amber-800/90">
                高亮区域支持自定义输入主机数，修改后表格内各工作项及合计按公式实时重算，并标记红/绿涨跌箭头
              </th>
            </tr>
            <tr class="border-b border-amber-200/80 bg-amber-50/40">
              <td class="border-r border-amber-200/80 bg-amber-50/70 px-4 py-2.5">
                <div class="flex items-center gap-2">
                  <div class="flex h-9 w-28 items-center gap-1.5 rounded-[var(--radius-ctl)] border-2 border-amber-400 bg-white px-2.5 shadow-xs transition-all hover:border-amber-500 focus-within:border-amber-500 focus-within:ring-4 focus-within:ring-amber-400/20">
                    <Pencil :size="12" class="shrink-0 text-amber-500" />
                    <input
                      id="os-host-count-input"
                      v-model="osHostCount"
                      type="number"
                      min="0"
                      step="1"
                      class="num w-full bg-transparent text-sm font-bold text-slate-900 outline-none"
                      @focus="beginOsEditSession"
                      @blur="endOsEditSession"
                    >
                  </div>
                  <span class="text-xs font-medium text-amber-900/80">台</span>
                </div>
              </td>
              <td colspan="5" class="px-4 py-2.5">
                <div class="flex items-center justify-between gap-2">
                  <span class="text-xs text-slate-600">
                    默认值：<span class="num font-semibold text-slate-800">{{ DEFAULT_OS_HOST_COUNT }}</span> 台
                  </span>
                  <button
                    v-if="osModified"
                    type="button"
                    class="btn btn-soft h-7.5 px-2.5 text-xs"
                    @click="resetOsParams"
                  >
                    <RotateCcw :size="12" />
                    恢复默认
                  </button>
                </div>
              </td>
            </tr>
            <tr class="border-b border-slate-200/80 bg-slate-50/90 text-xs font-semibold text-slate-600">
              <th class="w-40 border-r border-slate-200/70 px-4 py-3 font-semibold">类别</th>
              <th class="w-40 border-r border-slate-200/70 px-4 py-3 font-semibold">工作内容名称</th>
              <th class="min-w-[320px] border-r border-slate-200/70 px-4 py-3 font-semibold">工作内容</th>
              <th class="w-28 border-r border-slate-200/70 px-4 py-3 text-center font-semibold">频率</th>
              <th class="w-72 border-r border-slate-200/70 px-4 py-3 font-semibold">计算方法</th>
              <th class="w-44 px-4 py-3 text-right font-semibold">预估工作量（年/人天）</th>
            </tr>
          </thead>

          <tbody class="divide-y divide-slate-200/70">
            <tr v-for="(row, index) in osData.rows" :key="`${row.name}-${index}`" class="row-hover transition-colors">
              <td
                v-if="row.categorySpan"
                :rowspan="row.categorySpan"
                class="border-r border-slate-200/70 bg-slate-50/35 px-4 py-3 align-middle text-xs font-semibold text-slate-800"
              >
                {{ row.category }}
              </td>
              <td class="border-r border-slate-200/70 px-4 py-3 font-medium text-slate-900">
                {{ row.name }}
              </td>
              <td class="whitespace-pre-line border-r border-slate-200/70 px-4 py-3 text-xs leading-5 text-slate-600">
                {{ row.content }}
              </td>
              <td class="border-r border-slate-200/70 px-4 py-3 text-center">
                <span class="inline-flex rounded-md border border-slate-200/70 bg-slate-50 px-2 py-0.5 text-xs font-medium text-slate-700">
                  {{ row.frequency }}
                </span>
              </td>
              <td class="border-r border-slate-200/70 px-4 py-3 text-xs leading-5 text-slate-600">
                {{ row.formulaDesc }}
              </td>
              <td
                class="num px-4 py-3 text-right font-semibold transition-colors"
                :class="trendCellClass(osRowTrends[index])"
                :title="trendTitle(osRowTrends[index])"
              >
                <span class="inline-flex items-center justify-end gap-1">
                  <span>{{ formatWorkload(row.workload) }}</span>
                  <ArrowUp
                    v-if="osRowTrends[index].direction === 'up'"
                    :size="13"
                    :stroke-width="2.5"
                    class="shrink-0 text-red-600"
                    aria-label="上升"
                  />
                  <ArrowDown
                    v-else-if="osRowTrends[index].direction === 'down'"
                    :size="13"
                    :stroke-width="2.5"
                    class="shrink-0 text-emerald-600"
                    aria-label="下降"
                  />
                </span>
              </td>
            </tr>
          </tbody>

          <tfoot>
            <tr class="border-t border-slate-200/80 bg-slate-50/80">
              <td colspan="5" class="border-r border-slate-200/70 px-4 py-3 text-xs font-semibold text-slate-700">
                合计：
              </td>
              <td
                class="num px-4 py-3 text-right text-sm font-bold"
                :class="osTotalTrend.direction === 'none' ? 'text-blue-700' : trendColorClass(osTotalTrend)"
                :title="trendTitle(osTotalTrend)"
              >
                <span class="inline-flex items-center justify-end gap-1">
                  <span>{{ formatWorkload(osData.total) }}</span>
                  <ArrowUp
                    v-if="osTotalTrend.direction === 'up'"
                    :size="14"
                    :stroke-width="2.5"
                    class="shrink-0 text-red-600"
                    aria-label="上升"
                  />
                  <ArrowDown
                    v-else-if="osTotalTrend.direction === 'down'"
                    :size="14"
                    :stroke-width="2.5"
                    class="shrink-0 text-emerald-600"
                    aria-label="下降"
                  />
                </span>
              </td>
            </tr>
          </tfoot>
        </table>
      </div>

      <!-- 中间件纳管 -->
      <div v-else>
        <!-- 基准参数自定义区 -->
        <div class="border-b border-slate-200/70 bg-slate-50/55 px-5 py-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <h3 class="text-xs font-semibold text-slate-800">基准参数设置</h3>
                <span class="num rounded-md border border-slate-200/80 bg-white px-2 py-0.5 text-[0.7rem] font-medium text-slate-600">
                  固定系统系数：A级 G={{ formatFactor(MIDDLEWARE_GRADE_FACTORS.A) }} · B级 G={{ formatFactor(MIDDLEWARE_GRADE_FACTORS.B) }} · C级 G={{ formatFactor(MIDDLEWARE_GRADE_FACTORS.C) }}
                </span>
                <span class="num rounded-md border border-slate-200/80 bg-white px-2 py-0.5 text-[0.7rem] font-medium text-slate-600">
                  系统数量固定：{{ FIXED_MIDDLEWARE_SYSTEM_COUNT }}
                </span>
              </div>
              <p class="mt-0.5 text-[0.72rem] text-slate-500">
                调整参数后，明细和合计会实时更新。切换等级会重置涨跌箭头。
              </p>
            </div>
            <button
              v-if="mwModified"
              type="button"
              class="btn btn-soft h-7.5 px-2.5 text-xs"
              @click="resetMwParams"
            >
              <RotateCcw :size="12" />
              恢复默认参数
            </button>
          </div>

          <div class="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 2xl:grid-cols-5">
            <!-- ABC 等级下拉筛选（高亮可操作） -->
            <label
              for="mw-grade-select"
              class="flex cursor-pointer flex-col gap-1.5 rounded-[var(--radius-ctl)] border-2 border-amber-400/90 bg-amber-50/75 px-3 py-2.5 shadow-xs transition-all hover:border-amber-500 hover:bg-amber-50 focus-within:border-amber-500 focus-within:ring-4 focus-within:ring-amber-400/20"
            >
              <div class="flex items-center justify-between gap-1.5">
                <span class="truncate text-xs font-semibold text-amber-950">
                  中间件等级（A/B/C 级）
                </span>
                <span class="inline-flex shrink-0 items-center gap-0.5 rounded-full bg-amber-500 px-1.5 py-0.5 text-[0.65rem] font-semibold text-white">
                  <SlidersHorizontal :size="9" />
                  下拉筛选
                </span>
              </div>
              <div class="relative flex items-center rounded-md border border-amber-200/90 bg-white px-2.5 py-1.5">
                <select
                  id="mw-grade-select"
                  v-model="mwParams.grade"
                  class="num w-full cursor-pointer appearance-none bg-transparent pr-6 text-sm font-bold text-slate-900 outline-none"
                >
                  <option
                    v-for="option in MIDDLEWARE_GRADE_OPTIONS"
                    :key="option.value"
                    :value="option.value"
                  >
                    {{ option.label }}（系数 G={{ formatFactor(option.factor) }}）
                  </option>
                </select>
                <ChevronDown :size="15" class="pointer-events-none absolute right-2 text-amber-600" />
              </div>
            </label>

            <!-- 中间件数量（个/套）（高亮可自定义） -->
            <label
              for="mw-count-input"
              class="flex cursor-text flex-col gap-1.5 rounded-[var(--radius-ctl)] border-2 border-amber-400/90 bg-amber-50/75 px-3 py-2.5 shadow-xs transition-all hover:border-amber-500 hover:bg-amber-50 focus-within:border-amber-500 focus-within:ring-4 focus-within:ring-amber-400/20"
            >
              <div class="flex items-center justify-between gap-1.5">
                <span class="truncate text-xs font-semibold text-amber-950">
                  中间件数量（个/套）
                </span>
                <span class="inline-flex shrink-0 items-center gap-0.5 rounded-full bg-amber-500 px-1.5 py-0.5 text-[0.65rem] font-semibold text-white">
                  <Pencil :size="9" />
                  可自定义
                </span>
              </div>
              <div class="flex items-center gap-1.5 rounded-md border border-amber-200/90 bg-white px-2.5 py-1.5">
                <Pencil :size="12" class="shrink-0 text-amber-500" />
                <input
                  id="mw-count-input"
                  v-model="mwParams.middlewareCount"
                  type="number"
                  min="0"
                  step="1"
                  class="num w-full bg-transparent text-sm font-bold text-slate-900 outline-none"
                  @focus="beginMwEditSession"
                  @blur="endMwEditSession"
                >
              </div>
            </label>

            <!-- 工程数量(每月)（高亮可自定义） -->
            <label
              for="mw-projects-input"
              class="flex cursor-text flex-col gap-1.5 rounded-[var(--radius-ctl)] border-2 border-amber-400/90 bg-amber-50/75 px-3 py-2.5 shadow-xs transition-all hover:border-amber-500 hover:bg-amber-50 focus-within:border-amber-500 focus-within:ring-4 focus-within:ring-amber-400/20"
            >
              <div class="flex items-center justify-between gap-1.5">
                <span class="truncate text-xs font-semibold text-amber-950">
                  工程数量(每月)
                </span>
                <span class="inline-flex shrink-0 items-center gap-0.5 rounded-full bg-amber-500 px-1.5 py-0.5 text-[0.65rem] font-semibold text-white">
                  <Pencil :size="9" />
                  可自定义
                </span>
              </div>
              <div class="flex items-center gap-1.5 rounded-md border border-amber-200/90 bg-white px-2.5 py-1.5">
                <Pencil :size="12" class="shrink-0 text-amber-500" />
                <input
                  id="mw-projects-input"
                  v-model="mwParams.monthlyProjects"
                  type="number"
                  min="0"
                  step="1"
                  class="num w-full bg-transparent text-sm font-bold text-slate-900 outline-none"
                  @focus="beginMwEditSession"
                  @blur="endMwEditSession"
                >
              </div>
            </label>

            <fieldset class="min-w-0 rounded-[var(--radius-ctl)] border-2 border-amber-400/90 bg-amber-50/75 px-3 py-2.5 shadow-xs">
              <legend class="float-left mb-1.5 w-full text-xs font-semibold text-amber-950">重保是否涉及互联网</legend>
              <div class="clear-both flex gap-1 rounded-md border border-amber-200/90 bg-white p-0.5">
                <label v-for="choice in [true, false]" :key="String(choice)" class="flex-1 cursor-pointer">
                  <input
                    v-model="mwParams.protectionInvolvesInternet"
                    type="radio"
                    name="mw-protection-internet"
                    :value="choice"
                    class="peer sr-only"
                  >
                  <span class="block rounded px-2 py-1 text-center text-sm font-semibold text-slate-600 hover:bg-amber-50 peer-checked:bg-amber-100 peer-checked:text-amber-950 peer-focus-visible:ring-2 peer-focus-visible:ring-amber-600">
                    {{ choice ? '是' : '否' }}
                  </span>
                </label>
              </div>
            </fieldset>

            <!-- 工作量测算合计卡片 -->
            <div
              class="col-span-full flex flex-col justify-between gap-1 rounded-[var(--radius-ctl)] border border-blue-200/80 bg-blue-50/65 px-3.5 py-2.5 2xl:col-span-1"
              :title="trendTitle(mwSummaryTrend)"
            >
              <div class="flex items-center justify-between gap-1.5">
                <span class="text-xs font-medium text-blue-700/85">工作量测算合计（人天）</span>
                <span class="rounded-full border border-blue-200/80 bg-white/80 px-1.5 py-0.5 text-[0.65rem] font-medium text-blue-600">
                  自动计算
                </span>
              </div>
              <div class="flex items-baseline gap-1.5 py-0.5">
                <span class="num text-lg font-bold text-blue-700">
                  {{ formatWorkload(mwData.totals.summary) }}
                </span>
                <span
                  v-if="mwSummaryTrend.direction !== 'none'"
                  class="num inline-flex items-center gap-0.5 rounded-full px-1.5 py-0.5 text-[0.7rem] font-semibold"
                  :class="trendBadgeClass(mwSummaryTrend)"
                >
                  <ArrowUp v-if="mwSummaryTrend.direction === 'up'" :size="11" :stroke-width="2.5" />
                  <ArrowDown v-else :size="11" :stroke-width="2.5" />
                  {{ formatTrendDelta(mwSummaryTrend) }}
                </span>
              </div>
            </div>
          </div>
        </div>

        <!-- 中间件明细表（仅展示当前筛选的 A/B/C 等级列 + 汇总列） -->
        <div class="overflow-x-auto">
          <table class="w-full min-w-[1060px] border-collapse text-left text-sm">
            <thead>
              <tr class="border-b border-slate-200/80 bg-slate-50/90 text-xs font-semibold text-slate-600">
                <th class="w-36 border-r border-slate-200/70 px-3.5 py-3 font-semibold">类别</th>
                <th class="w-36 border-r border-slate-200/70 px-3.5 py-3 font-semibold">工作内容名称</th>
                <th class="min-w-[260px] border-r border-slate-200/70 px-3.5 py-3 font-semibold">工作内容</th>
                <th class="w-24 border-r border-slate-200/70 px-3.5 py-3 text-center font-semibold">频率</th>
                <th class="min-w-[240px] border-r border-slate-200/70 px-3.5 py-3 font-semibold">计算方法</th>
                <th class="num w-36 border-r border-slate-200/70 bg-blue-50/40 px-3 py-3 text-right font-semibold text-blue-700">
                  {{ mwData.gradeLabel }}(G={{ formatFactor(mwData.gradeFactor) }})
                </th>
                <th class="w-36 border-r border-slate-200/70 px-3 py-3 text-right font-semibold">汇总（人天）</th>
                <th class="w-40 px-3.5 py-3 font-semibold">备注</th>
              </tr>
            </thead>

            <tbody class="divide-y divide-slate-200/70">
              <tr v-for="(row, index) in mwData.rows" :key="`${row.name}-${index}`" class="row-hover transition-colors">
                <td
                  v-if="row.categorySpan"
                  :rowspan="row.categorySpan"
                  class="border-r border-slate-200/70 bg-slate-50/35 px-3.5 py-3 align-middle text-xs font-semibold text-slate-800"
                >
                  {{ row.category }}
                </td>
                <td class="border-r border-slate-200/70 px-3.5 py-3 text-xs font-medium text-slate-900">
                  {{ row.name }}
                </td>
                <td class="whitespace-pre-line border-r border-slate-200/70 px-3.5 py-3 text-xs leading-5 text-slate-600">
                  {{ row.content }}
                </td>
                <td class="border-r border-slate-200/70 px-3 py-3 text-center">
                  <span class="inline-flex whitespace-nowrap rounded-md border border-slate-200/70 bg-slate-50 px-2 py-0.5 text-xs font-medium text-slate-700">
                    {{ row.frequency }}
                  </span>
                </td>
                <td class="border-r border-slate-200/70 px-3.5 py-3 text-xs leading-5 text-slate-600">
                  {{ row.formulaDesc }}
                  <div v-if="row.expression" class="mt-1.5 rounded-md bg-blue-50 px-2 py-1.5 text-blue-900">
                    <div class="font-semibold">
                      当前 {{ mwData.gradeLabel }} · 按 {{ formatFactor(mwData.gradeFactor) }} 倍计算
                    </div>
                    <div class="num mt-0.5 font-medium">{{ row.expression }}</div>
                  </div>
                </td>
                <td
                  class="num border-r border-slate-200/70 px-3 py-3 text-right text-xs font-medium transition-colors"
                  :class="trendCellClass(mwRowTrends[index].grade, 'text-slate-700')"
                  :title="trendTitle(mwRowTrends[index].grade)"
                >
                  <span class="inline-flex items-center justify-end gap-1">
                    <span>{{ formatWorkload(row.gradeValue) }}</span>
                    <ArrowUp
                      v-if="mwRowTrends[index].grade.direction === 'up'"
                      :size="12"
                      :stroke-width="2.5"
                      class="shrink-0 text-red-600"
                      aria-label="上升"
                    />
                    <ArrowDown
                      v-else-if="mwRowTrends[index].grade.direction === 'down'"
                      :size="12"
                      :stroke-width="2.5"
                      class="shrink-0 text-emerald-600"
                      aria-label="下降"
                    />
                  </span>
                </td>
                <td
                  class="num border-r border-slate-200/70 px-3 py-3 text-right text-xs font-semibold transition-colors"
                  :class="trendCellClass(mwRowTrends[index].summary)"
                  :title="trendTitle(mwRowTrends[index].summary)"
                >
                  <span class="inline-flex items-center justify-end gap-1">
                    <span>{{ formatWorkload(row.summary) }}</span>
                    <ArrowUp
                      v-if="mwRowTrends[index].summary.direction === 'up'"
                      :size="12"
                      :stroke-width="2.5"
                      class="shrink-0 text-red-600"
                      aria-label="上升"
                    />
                    <ArrowDown
                      v-else-if="mwRowTrends[index].summary.direction === 'down'"
                      :size="12"
                      :stroke-width="2.5"
                      class="shrink-0 text-emerald-600"
                      aria-label="下降"
                    />
                  </span>
                </td>
                <td class="px-3.5 py-3 text-xs text-slate-500">
                  <span
                    v-if="row.note"
                    class="inline-flex rounded-md border border-amber-200/70 bg-amber-50/80 px-2 py-0.5 text-[0.7rem] font-medium text-amber-800"
                  >
                    {{ row.note }}
                  </span>
                  <span v-else class="text-slate-300">—</span>
                </td>
              </tr>
            </tbody>

            <tfoot>
              <tr class="border-t border-slate-200/80 bg-slate-50/80">
                <td colspan="5" class="border-r border-slate-200/70 px-3.5 py-3 text-xs font-semibold text-slate-700">
                  合计：
                </td>
                <td
                  class="num border-r border-slate-200/70 px-3 py-3 text-right text-xs font-semibold"
                  :class="mwGradeTotalTrend.direction === 'none' ? 'text-slate-800' : trendColorClass(mwGradeTotalTrend)"
                  :title="trendTitle(mwGradeTotalTrend)"
                >
                  <span class="inline-flex items-center justify-end gap-1">
                    <span>{{ formatWorkload(mwData.totals.grade) }}</span>
                    <ArrowUp
                      v-if="mwGradeTotalTrend.direction === 'up'"
                      :size="13"
                      :stroke-width="2.5"
                      class="shrink-0 text-red-600"
                      aria-label="上升"
                    />
                    <ArrowDown
                      v-else-if="mwGradeTotalTrend.direction === 'down'"
                      :size="13"
                      :stroke-width="2.5"
                      class="shrink-0 text-emerald-600"
                      aria-label="下降"
                    />
                  </span>
                </td>
                <td
                  class="num border-r border-slate-200/70 px-3 py-3 text-right text-sm font-bold"
                  :class="mwSummaryTrend.direction === 'none' ? 'text-blue-700' : trendColorClass(mwSummaryTrend)"
                  :title="trendTitle(mwSummaryTrend)"
                >
                  <span class="inline-flex items-center justify-end gap-1">
                    <span>{{ formatWorkload(mwData.totals.summary) }}</span>
                    <ArrowUp
                      v-if="mwSummaryTrend.direction === 'up'"
                      :size="14"
                      :stroke-width="2.5"
                      class="shrink-0 text-red-600"
                      aria-label="上升"
                    />
                    <ArrowDown
                      v-else-if="mwSummaryTrend.direction === 'down'"
                      :size="14"
                      :stroke-width="2.5"
                      class="shrink-0 text-emerald-600"
                      aria-label="下降"
                    />
                  </span>
                </td>
                <td class="px-3.5 py-3" />
              </tr>
            </tfoot>
          </table>
        </div>
      </div>
    </AppCard>
  </div>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { ArrowDown, ArrowUp, ChevronDown, Layers, Pencil, RotateCcw, Server, SlidersHorizontal } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import {
  DEFAULT_MIDDLEWARE_PARAMS,
  DEFAULT_OS_HOST_COUNT,
  FIXED_MIDDLEWARE_SYSTEM_COUNT,
  MIDDLEWARE_GRADE_FACTORS,
  MIDDLEWARE_GRADE_OPTIONS,
  calculateMiddlewareWorkload,
  calculateOsWorkload,
  formatFactor,
  formatWorkload,
  getWorkloadTrend,
  toSafeNumber,
} from '../../lib/workload'

const subTabs = [
  { key: 'os', label: 'OS纳管', icon: Server },
  { key: 'middleware', label: '中间件纳管', icon: Layers },
]

const HEADER_META = {
  os: {
    title: '维护工作汇总情况-100台内',
    subtitle: 'OS 纳管维护工作内容、频率、计算方法与预估工作量汇总，支持自定义主机数实时测算',
  },
  middleware: {
    title: '维护工作汇总情况-中间件',
    subtitle: '中间件维护工作内容与基准参数测算，筛选 A/B/C 级并自定义数量后实时重算',
  },
}

const activeTab = ref('os')
const currentHeader = computed(() => HEADER_META[activeTab.value] || HEADER_META.os)

function trendColorClass(trend) {
  if (trend.direction === 'up') return 'text-red-600'
  if (trend.direction === 'down') return 'text-emerald-600'
  return ''
}

function trendCellClass(trend, neutralClass = 'text-slate-900') {
  if (trend.direction === 'up') return 'bg-red-50/45 text-red-600'
  if (trend.direction === 'down') return 'bg-emerald-50/45 text-emerald-600'
  return neutralClass
}

function trendBadgeClass(trend) {
  if (trend.direction === 'up') return 'bg-red-100/90 text-red-700'
  if (trend.direction === 'down') return 'bg-emerald-100/90 text-emerald-700'
  return ''
}

function formatTrendDelta(trend) {
  if (trend.direction === 'up') return `+${formatWorkload(trend.delta)}`
  if (trend.direction === 'down') return `-${formatWorkload(trend.delta)}`
  return ''
}

function trendTitle(trend) {
  if (trend.direction === 'up') return `较修改前上升 +${formatWorkload(trend.delta)}`
  if (trend.direction === 'down') return `较修改前下降 -${formatWorkload(trend.delta)}`
  return undefined
}

// ===== OS 纳管自定义参数与涨跌追踪 =====
const osHostCount = ref(DEFAULT_OS_HOST_COUNT)
const osData = computed(() => calculateOsWorkload(osHostCount.value))
const osModified = computed(() => toSafeNumber(osHostCount.value) !== DEFAULT_OS_HOST_COUNT || osHostCount.value === '')

function snapshotOs(data) {
  return {
    rows: data.rows.map((row) => row.workload),
    total: data.total,
  }
}

const osBaseline = ref(null)
let osInputFocused = false
let osFocusSnapshot = null
let osEditCommitted = false
let osResetting = false

function beginOsEditSession() {
  osInputFocused = true
  osFocusSnapshot = snapshotOs(osData.value)
  osEditCommitted = false
}

function endOsEditSession() {
  osInputFocused = false
  osFocusSnapshot = null
  osEditCommitted = false
}

watch(
  osData,
  (_next, prev) => {
    if (osResetting) return
    if (osInputFocused) {
      if (!osEditCommitted) {
        osBaseline.value = osFocusSnapshot || (prev ? snapshotOs(prev) : null)
        osEditCommitted = true
      }
      return
    }
    osBaseline.value = prev ? snapshotOs(prev) : null
  },
  { flush: 'sync' },
)

const osRowTrends = computed(() =>
  osData.value.rows.map((row, index) => getWorkloadTrend(row.workload, osBaseline.value?.rows?.[index])),
)
const osTotalTrend = computed(() => getWorkloadTrend(osData.value.total, osBaseline.value?.total))

function resetOsParams() {
  osResetting = true
  osHostCount.value = DEFAULT_OS_HOST_COUNT
  osBaseline.value = null
  osInputFocused = false
  osFocusSnapshot = null
  osEditCommitted = false
  osResetting = false
}

// ===== 中间件纳管自定义参数与涨跌追踪 =====
const mwParams = reactive({ ...DEFAULT_MIDDLEWARE_PARAMS })
const mwData = computed(() => calculateMiddlewareWorkload(mwParams))
const mwModified = computed(() =>
  mwParams.grade !== DEFAULT_MIDDLEWARE_PARAMS.grade
  || mwParams.protectionInvolvesInternet !== DEFAULT_MIDDLEWARE_PARAMS.protectionInvolvesInternet
  || toSafeNumber(mwParams.middlewareCount) !== DEFAULT_MIDDLEWARE_PARAMS.middlewareCount
  || mwParams.middlewareCount === ''
  || toSafeNumber(mwParams.monthlyProjects) !== DEFAULT_MIDDLEWARE_PARAMS.monthlyProjects
  || mwParams.monthlyProjects === '',
)

function snapshotMw(data) {
  return {
    rows: data.rows.map((row) => ({ gradeValue: row.gradeValue, summary: row.summary })),
    totals: { grade: data.totals.grade, summary: data.totals.summary },
  }
}

const mwBaseline = ref(null)
let mwInputFocused = false
let mwFocusSnapshot = null
let mwEditCommitted = false
let mwResetting = false

function beginMwEditSession() {
  mwInputFocused = true
  mwFocusSnapshot = snapshotMw(mwData.value)
  mwEditCommitted = false
}

function endMwEditSession() {
  mwInputFocused = false
  mwFocusSnapshot = null
  mwEditCommitted = false
}

watch(
  mwData,
  (next, prev) => {
    if (mwResetting) return
    // 切换 A/B/C 等级筛选时，重置所有上升/下降箭头基准
    if (prev && next.grade !== prev.grade) {
      mwBaseline.value = null
      mwInputFocused = false
      mwFocusSnapshot = null
      mwEditCommitted = false
      return
    }
    if (mwInputFocused) {
      if (!mwEditCommitted) {
        mwBaseline.value = mwFocusSnapshot || (prev ? snapshotMw(prev) : null)
        mwEditCommitted = true
      }
      return
    }
    mwBaseline.value = prev ? snapshotMw(prev) : null
  },
  { flush: 'sync' },
)

const mwRowTrends = computed(() =>
  mwData.value.rows.map((row, index) => ({
    grade: getWorkloadTrend(row.gradeValue, mwBaseline.value?.rows?.[index]?.gradeValue),
    summary: getWorkloadTrend(row.summary, mwBaseline.value?.rows?.[index]?.summary),
  })),
)
const mwGradeTotalTrend = computed(() => getWorkloadTrend(mwData.value.totals.grade, mwBaseline.value?.totals?.grade))
const mwSummaryTrend = computed(() => getWorkloadTrend(mwData.value.totals.summary, mwBaseline.value?.totals?.summary))

function resetMwParams() {
  mwResetting = true
  Object.assign(mwParams, DEFAULT_MIDDLEWARE_PARAMS)
  mwBaseline.value = null
  mwInputFocused = false
  mwFocusSnapshot = null
  mwEditCommitted = false
  mwResetting = false
}
</script>
