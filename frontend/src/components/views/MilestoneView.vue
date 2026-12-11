<template>
  <div class="flex flex-col gap-5">
    <div
      v-if="error"
      class="card flex flex-wrap items-center justify-between gap-3 border border-rose-200 bg-rose-50/80 px-5 py-3 text-sm text-rose-700"
    >
      <span class="min-w-0">{{ error }}</span>
      <button type="button" class="btn h-8 shrink-0 px-3 text-xs" :disabled="loading" @click="reload()">
        <RotateCw :size="13" :class="loading && 'animate-spin'" />
        <span>重新加载</span>
      </button>
    </div>

    <!-- 全局模式顶部紧凑概览统计条（固定 4 栏，不随筛选跳动高度）。
         统计口径来自服务端未筛选窗口，不随下面的材料域/状态筛选变化。 -->
    <div v-if="isGlobal" class="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-4">
      <button
        type="button"
        class="group card card-hover flex items-center gap-3.5 px-4 py-3.5 text-left transition-all"
        :class="selectedStatus === 'all' ? 'border-blue-300/90 ring-2 ring-blue-500/15' : ''"
        @click="changeFilter('all')"
      >
        <IconChip :icon="Activity" tone="primary" size="md" />
        <div class="min-w-0 flex-1">
          <p class="text-xs font-medium text-slate-500">全部进度事件</p>
          <p class="num mt-0.5 text-2xl font-bold tracking-tight text-slate-900">
            {{ globalSummary.total }}
            <span class="text-xs font-normal text-slate-400">条</span>
          </p>
        </div>
        <span class="rounded-full bg-slate-100 px-2 py-0.5 text-[0.68rem] font-medium text-slate-500">
          {{ globalSummary.systems }} 个系统
        </span>
      </button>

      <button
        type="button"
        class="group card card-hover flex items-center gap-3.5 px-4 py-3.5 text-left transition-all"
        :class="selectedStatus === 'passed' ? 'border-emerald-300/90 ring-2 ring-emerald-500/15' : ''"
        @click="changeFilter(selectedStatus === 'passed' ? 'all' : 'passed')"
      >
        <IconChip :icon="CircleCheck" tone="ok" size="md" />
        <div class="min-w-0 flex-1">
          <p class="text-xs font-medium text-slate-500">审核通过事件</p>
          <p class="num mt-0.5 text-2xl font-bold tracking-tight text-emerald-600">
            {{ globalSummary.passed }}
            <span class="text-xs font-normal text-slate-400">条</span>
          </p>
        </div>
        <span v-if="globalSummary.passRateText" class="rounded-full border border-emerald-200/70 bg-emerald-50 px-2 py-0.5 text-[0.68rem] font-semibold text-emerald-700">
          {{ globalSummary.passRateText }}
        </span>
      </button>

      <button
        type="button"
        class="group card card-hover flex items-center gap-3.5 px-4 py-3.5 text-left transition-all"
        :class="selectedStatus === 'failed' ? 'border-rose-300/90 ring-2 ring-rose-500/15' : ''"
        @click="changeFilter(selectedStatus === 'failed' ? 'all' : 'failed')"
      >
        <IconChip :icon="TriangleAlert" tone="bad" size="md" />
        <div class="min-w-0 flex-1">
          <p class="text-xs font-medium text-slate-500">未通过 / 异常</p>
          <p class="num mt-0.5 text-2xl font-bold tracking-tight text-rose-600">
            {{ globalSummary.failed }}
            <span class="text-xs font-normal text-slate-400">条</span>
          </p>
        </div>
        <span v-if="globalSummary.failed" class="rounded-full border border-rose-200/70 bg-rose-50 px-2 py-0.5 text-[0.68rem] font-semibold text-rose-600">
          待跟进
        </span>
      </button>

      <div class="card flex items-center gap-3.5 px-4 py-3.5">
        <IconChip :icon="Sparkles" tone="violet" size="md" />
        <div class="min-w-0 flex-1">
          <p class="text-xs font-medium text-slate-500">AI 进度洞察</p>
          <p class="num mt-0.5 text-2xl font-bold tracking-tight text-slate-900">
            {{ globalSummary.readySummaries }}
            <span class="text-xs font-normal text-slate-400">条已生成</span>
          </p>
        </div>
        <span
          v-if="globalSummary.pendingSummaries"
          class="inline-flex items-center gap-1 rounded-full border border-blue-200/70 bg-blue-50 px-2 py-0.5 text-[0.68rem] font-medium text-blue-600"
        >
          <LoaderCircle class="h-3 w-3 animate-spin" />
          {{ globalSummary.pendingSummaries }} 生成中
        </span>
        <span
          v-else-if="globalSummary.latestDate"
          class="truncate text-[0.7rem] text-slate-400"
          :title="`最近事件：${globalSummary.latestFullDate}`"
        >
          {{ globalSummary.latestDate }}
        </span>
      </div>
    </div>

    <!-- 统计窗口口径：顶部数字是服务端未筛选窗口，下面的列表按当前筛选分页加载 -->
    <p v-if="isGlobal && globalSummary.windowSize" class="-mt-2 text-[0.7rem] leading-4 text-slate-400">
      顶部统计基于最近 {{ globalSummary.windowSize }} 条事件窗口（不随材料域/状态筛选变化）；时间线按当前筛选分页加载。
    </p>

    <div v-if="loading && !items.length" class="card space-y-3 p-6">
      <div class="flex items-center gap-3">
        <div class="loading-pulse h-6 w-28 rounded-full" />
        <div class="loading-pulse h-px flex-1" />
      </div>
      <div v-for="n in 3" :key="n" class="loading-pulse h-24 rounded-2xl" />
    </div>

    <!-- 当前最新进度概览（单系统模式）：一个系统可并存多个材料域，逐域卡片展示 -->
    <AppCard
      v-else-if="!isGlobal && currentCards.length"
      title="当前最新进度"
      :subtitle="systemName || currentCards[0].event.system?.name || ''"
    >
      <template v-if="!splitByDomain" #actions>
        <button
          v-if="currentCards[0].event.review_run_id"
          type="button"
          class="btn h-8 px-3 text-xs"
          @click="$emit('open-run', currentCards[0].event)"
        >
          <FileBarChart class="h-3.5 w-3.5 text-slate-500" />
          <span>查看报告</span>
        </button>
        <button
          v-if="currentCards[0].event.summary_status === 'failed'"
          type="button"
          class="btn h-8 px-3 text-xs text-rose-600"
          :disabled="retrying === currentCards[0].event.review_run_id"
          @click="retry(currentCards[0].event)"
        >
          <RotateCw :size="13" :class="retrying === currentCards[0].event.review_run_id && 'animate-spin'" />
          <span>{{ retrying === currentCards[0].event.review_run_id ? '重试中…' : '重试生成说明' }}</span>
        </button>
      </template>

      <div class="grid min-w-0 grid-cols-1 gap-4" :class="splitByDomain ? 'lg:grid-cols-2' : ''">
        <section
          v-for="card in currentCards"
          :key="card.key"
          class="rounded-2xl border border-slate-200/80 bg-slate-50/45 p-4 transition-colors hover:bg-white"
        >
          <div class="flex flex-wrap items-start justify-between gap-2.5">
            <div class="flex flex-wrap items-center gap-2">
              <span
                v-if="splitByDomain"
                class="rounded-md border px-2 py-0.5 text-xs font-semibold"
                :class="domainPillClass(card.domain)"
              >
                {{ card.title }}
              </span>
              <StatusBadge v-if="card.event.processing_status && card.event.processing_status !== 'succeeded'" :value="card.event.processing_status" />
              <StatusBadge v-if="card.event.review_status" :value="card.event.review_status" />
              <span
                v-if="card.event.summary_status && card.event.summary_status !== 'ready'"
                class="badge"
                :class="toneClass(summaryMeta(card.event.summary_status).tone)"
              >
                {{ summaryMeta(card.event.summary_status).text }}
              </span>
              <span v-if="card.event.run_no" class="num rounded-md border border-slate-200/70 bg-white px-2 py-0.5 text-xs font-semibold text-slate-600">
                第 {{ card.event.run_no }} 轮
              </span>
            </div>

            <div class="flex shrink-0 items-center gap-2">
              <span class="text-xs text-slate-400">{{ formatFullDate(card.event.event_at) }}</span>
              <button
                v-if="splitByDomain && card.event.review_run_id"
                type="button"
                class="btn h-7.5 px-2.5 text-xs"
                @click="$emit('open-run', card.event)"
              >
                查看报告
              </button>
              <button
                v-if="splitByDomain && card.event.summary_status === 'failed'"
                type="button"
                class="btn h-7.5 px-2.5 text-xs text-rose-600"
                :disabled="retrying === card.event.review_run_id"
                @click="retry(card.event)"
              >
                <RotateCw :size="12" :class="retrying === card.event.review_run_id && 'animate-spin'" />
                <span>重试</span>
              </button>
            </div>
          </div>

          <div
            v-if="card.segments.length"
            class="mt-3 rounded-xl border border-slate-200/65 bg-white/90 px-3.5 py-2.5"
          >
            <div class="mb-1.5 flex items-center gap-1.5 text-[0.7rem] font-semibold text-violet-600">
              <Sparkles class="h-3.5 w-3.5" />
              <span>AI 进度洞察</span>
            </div>
            <div class="space-y-1.5">
              <p v-for="(segment, segIndex) in card.segments" :key="segIndex" class="whitespace-pre-line text-sm leading-6 text-slate-700">
                {{ segment }}
              </p>
            </div>
          </div>
          <p v-else-if="card.event.error" class="mt-3 rounded-xl border border-rose-200/80 bg-rose-50/70 px-3.5 py-2.5 text-sm leading-6 text-rose-700">
            {{ card.event.error.message }}
          </p>
          <p v-else-if="card.event.summary_status && card.event.summary_status !== 'ready'" class="mt-3 text-sm leading-6 text-slate-400">
            进度说明生成中，稍后自动刷新。
          </p>

          <!-- feed 的当前进度只带基础事件：检查项按需展开，不把历史明细一次拉全。 -->
          <div v-if="canExpandDetails(card.event)" class="mt-3 flex flex-wrap items-center gap-2">
            <button
              type="button"
              class="btn h-7.5 px-2.5 text-xs"
              :disabled="detailLoading(card.event)"
              @click="loadEventDetail(card.event)"
            >
              <LoaderCircle v-if="detailLoading(card.event)" :size="12" class="animate-spin" />
              <ListTree v-else :size="12" class="text-slate-500" />
              <span>{{ detailLoading(card.event) ? '加载检查项…' : expandLabel(card.event) }}</span>
            </button>
            <p v-if="detailError(card.event)" class="text-xs text-rose-600">{{ detailError(card.event) }}</p>
          </div>

          <div v-if="card.event.failed_items?.length" class="mt-3.5">
            <h4 class="flex items-center gap-1.5 text-xs font-semibold text-rose-600">
              <AlertCircle class="h-3.5 w-3.5" />
              <span>未通过项（{{ card.event.failed_items.length }}）</span>
            </h4>
            <div class="mt-2 flex flex-wrap gap-1.5">
              <template v-for="(item, itemIndex) in card.event.failed_items" :key="`failed-${itemIndex}`">
                <button
                  v-if="card.event.review_run_id"
                  type="button"
                  class="group/chip inline-flex items-center gap-1 rounded-full border border-rose-200/90 bg-rose-50/90 px-2.5 py-0.5 text-xs font-medium text-rose-700 transition-colors hover:border-rose-300 hover:bg-rose-100"
                  :title="`点击定位到报告中的「${item.item_name}」`"
                  @click="$emit('open-run', { ...card.event, focusItemName: item.item_name })"
                >
                  <span>{{ item.item_name }}</span>
                  <ArrowUpRight class="h-3 w-3 text-rose-400 transition-transform group-hover/chip:translate-x-0.5 group-hover/chip:-translate-y-0.5 group-hover/chip:text-rose-600" />
                </button>
                <span
                  v-else
                  class="rounded-full border border-rose-200/90 bg-rose-50/90 px-2.5 py-0.5 text-xs font-medium text-rose-700"
                >
                  {{ item.item_name }}
                </span>
              </template>
            </div>
          </div>

          <div v-if="card.event.passed_items?.length" class="mt-3">
            <h4 class="flex items-center gap-1.5 text-xs font-semibold text-emerald-600">
              <CheckCircle2 class="h-3.5 w-3.5" />
              <span>已通过项（{{ card.event.passed_items.length }}）</span>
            </h4>
            <div class="mt-2 flex flex-wrap gap-1.5">
              <span
                v-for="(item, itemIndex) in card.event.passed_items"
                :key="`passed-${itemIndex}`"
                class="rounded-full border border-emerald-200/80 bg-emerald-50/80 px-2.5 py-0.5 text-xs font-medium text-emerald-700"
              >
                {{ item.item_name }}
              </span>
            </div>
          </div>
        </section>
      </div>
    </AppCard>

    <!-- 交维进度时间线：全局模式按动态行高虚拟渲染，滚到底部哨兵续页；系统模式保留顺序滚动。 -->
    <AppCard v-if="(items.length || isGlobal) && !(loading && !items.length)" body-class="p-5 sm:p-6">
      <template #header>
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <h2 class="label text-slate-800">{{ isGlobal ? '全量事件时间线' : '系统纳管时间线' }}</h2>
            <span class="num rounded-full border border-blue-200/60 bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-600">
              {{ hasAnyFilter ? `匹配 ${total} 条` : `共 ${total} 条` }}
            </span>
            <span v-if="loading || loadingMore" class="inline-flex items-center gap-1 text-[0.7rem] text-slate-400">
              <LoaderCircle :size="12" class="animate-spin" />
              加载中
            </span>
          </div>
          <p class="mt-0.5 text-xs text-slate-500">
            按日期归档展示材料提交、自动审核判定与 AI 进度洞察<template v-if="hasMore">（已加载 {{ items.length }} 条，滚动到底部继续）</template>
          </p>
        </div>
      </template>

      <template v-if="isGlobal" #actions>
        <div class="relative w-44 sm:w-52">
          <Search class="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
          <input
            v-model="keyword"
            type="text"
            class="field h-9 w-full pl-8 pr-7 text-xs"
            placeholder="搜系统 / 文件 / 检查项…"
            aria-label="筛选时间线事件"
          />
          <button
            v-if="keyword"
            type="button"
            class="absolute top-1/2 right-2 -translate-y-1/2 text-slate-400 hover:text-slate-700"
            aria-label="清除搜索词"
            @click="keyword = ''"
          >
            <X class="h-3.5 w-3.5" />
          </button>
        </div>

        <button
          type="button"
          class="btn h-9 shrink-0 px-2.5 text-xs"
          :disabled="!hasAnyFilter"
          aria-label="重置筛选"
          title="重置全部筛选"
          @click="resetAllFilters"
        >
          <RotateCcw :size="13" />
        </button>

        <div
          class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs"
          role="group"
          aria-label="按材料域筛选"
        >
          <button
            v-for="opt in domainFilters"
            :key="opt.value"
            type="button"
            class="h-7.5 rounded-[8px] px-2.5 text-xs font-medium transition-[background-color,color]"
            :class="selectedDomain === opt.value ? 'bg-blue-600 font-semibold text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100/70'"
            @click="selectedDomain = opt.value"
          >
            {{ opt.label }}
          </button>
        </div>

        <div
          class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs"
          role="group"
          aria-label="按审核状态筛选"
        >
          <button
            v-for="opt in statusFilters"
            :key="opt.value"
            type="button"
            class="h-7.5 rounded-[8px] px-3 text-xs font-medium transition-[background-color,color]"
            :class="selectedStatus === opt.value ? 'bg-blue-600 font-semibold text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100/70'"
            @click="changeFilter(opt.value)"
          >
            {{ opt.label }}
          </button>
        </div>
      </template>

      <div v-if="!feedRows.length && !loading" class="rounded-[var(--radius-card)] border border-dashed border-slate-200/90 bg-slate-50/40 p-12 text-center">
        <div class="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
          <Milestone :size="24" />
        </div>
        <p class="mt-3 text-sm font-semibold text-slate-700">{{ hasAnyFilter ? '没有匹配的进度事件' : '暂无交维进度事件' }}</p>
        <p class="mt-1 text-xs text-slate-400">
          {{ hasAnyFilter ? '调整关键词、材料域或审核状态后重试。' : '提交材料开始审核后，将在此聚合展示时间线。' }}
        </p>
        <button v-if="hasAnyFilter" type="button" class="btn mt-4 h-8 px-3 text-xs" @click="resetAllFilters">
          重置全部筛选
        </button>
      </div>

      <div
        v-else
        ref="listRoot"
        class="relative"
        @focusin="onFocusIn"
        @focusout="onFocusOut"
      >
        <!-- 虚拟列表上垫片：未渲染行的高度，保证滚动位置与文档高度稳定 -->
        <div v-if="isGlobal" :style="{ height: `${topSpacer}px` }" aria-hidden="true" />

        <template v-for="row in renderedRows" :key="row.key">
          <div v-if="row.type === 'spacer'" :style="{ height: `${row.height}px` }" aria-hidden="true" />
          <!-- 日期分组横标 -->
          <div
            v-else-if="row.type === 'day'"
            :ref="rowRef(row.key)"
            :data-row-key="row.key"
            :class="row.first ? 'pt-0' : 'pt-6'"
          >
            <div class="mb-4 flex items-center gap-3">
              <span class="inline-flex items-center gap-1.5 rounded-full border border-slate-200/85 bg-slate-50 px-3 py-1 text-xs font-semibold text-slate-700 shadow-2xs">
                <Calendar class="h-3.5 w-3.5 text-blue-500" />
                <span>{{ row.meta.label }}</span>
                <span v-if="row.meta.subLabel" class="font-normal text-slate-400">{{ row.meta.subLabel }}</span>
              </span>
              <div class="h-px flex-1 bg-gradient-to-r from-slate-200/80 via-slate-200/40 to-transparent" />
              <span class="num text-[0.72rem] font-medium text-slate-400">{{ row.count }} 条动态</span>
            </div>
          </div>

          <!-- 单个事件 -->
          <div
            v-else
            :ref="rowRef(row.key)"
            :data-row-key="row.key"
            class="group relative ml-3.5 pb-4 pl-6"
          >
            <!-- 时间线竖线：按行拼出连续的轴 -->
            <span class="pointer-events-none absolute top-0 bottom-0 left-0 w-0.5 bg-slate-200/75" aria-hidden="true" />
            <!-- 时间线节点圆点 -->
            <span
              class="absolute -left-[13px] top-4 flex h-7 w-7 items-center justify-center rounded-full border-2 border-white shadow-xs transition-transform duration-150 group-hover:scale-110"
              :class="toneClass(eventTone(row.event))"
            >
              <component :is="eventIcon(row.event)" :size="14" :class="row.event.processing_status === 'running' && 'animate-spin'" />
            </span>

            <!-- 单个事件卡片 -->
            <article class="rounded-2xl border border-slate-200/75 bg-white p-4 shadow-2xs transition-all duration-150 hover:border-slate-300/90 hover:shadow-sm">
              <!-- 顶行：系统身份 + 状态 + 时间与操作 -->
              <div class="flex flex-wrap items-start justify-between gap-3">
                <div class="min-w-0 flex-1 space-y-1.5">
                  <div class="flex flex-wrap items-center gap-2">
                    <!-- 系统名称（全局模式点击快览） -->
                    <button
                      v-if="row.event.system && isGlobal"
                      type="button"
                      class="group/sys inline-flex max-w-full items-center gap-1.5 rounded-lg bg-slate-100/90 px-2.5 py-1 text-[13.5px] font-bold text-slate-900 transition-colors hover:bg-blue-50 hover:text-blue-700"
                      title="点击侧滑快览该系统"
                      @click="$emit('quick-view-system', row.event.system)"
                    >
                      <span class="truncate">{{ row.event.system.name || row.event.system.system_name }}</span>
                      <Eye class="h-3.5 w-3.5 shrink-0 text-slate-400 transition-colors group-hover/sys:text-blue-600" />
                    </button>
                    <span
                      v-else-if="row.event.system"
                      class="inline-flex items-center rounded-lg bg-slate-100/80 px-2.5 py-0.5 text-xs font-semibold text-slate-700"
                    >
                      {{ row.event.system.name || row.event.system.system_name }}
                    </span>

                    <!-- 材料域胶囊 -->
                    <span
                      v-if="(multiDomain || isGlobal) && row.event.review_domain"
                      class="rounded-md border px-2 py-0.5 text-[0.72rem] font-semibold"
                      :class="domainPillClass(row.event.review_domain)"
                    >
                      {{ reviewDomainLabel(row.event.review_domain) }}
                    </span>

                    <!-- 轮次号 -->
                    <span v-if="row.event.run_no" class="num rounded-md border border-slate-200/70 bg-slate-50 px-2 py-0.5 text-[0.72rem] font-semibold text-slate-600">
                      第 {{ row.event.run_no }} 轮
                    </span>

                    <!-- 状态徽章 -->
                    <StatusBadge v-if="row.event.processing_status && row.event.processing_status !== 'succeeded'" :value="row.event.processing_status" />
                    <StatusBadge v-if="row.event.review_status" :value="row.event.review_status" />
                    <span
                      v-if="row.event.summary_status && row.event.summary_status !== 'ready'"
                      class="badge"
                      :class="toneClass(summaryMeta(row.event.summary_status).tone)"
                    >
                      {{ summaryMeta(row.event.summary_status).text }}
                    </span>
                  </div>

                  <!-- 第二行：材料包文件名 + 精确时间 -->
                  <div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
                    <span class="inline-flex min-w-0 items-center gap-1.5" :title="row.event.source_file_name || '材料提交'">
                      <FileArchive class="h-3.5 w-3.5 shrink-0 text-slate-400" />
                      <span class="truncate font-medium text-slate-600">{{ row.event.source_file_name || '材料提交' }}</span>
                    </span>
                    <span class="text-slate-300">·</span>
                    <time
                      class="num inline-flex shrink-0 items-center gap-1 text-slate-400"
                      :title="formatFullDate(row.event.event_at)"
                    >
                      <Clock3 class="h-3 w-3" />
                      {{ formatShortTime(row.event.event_at) }}
                    </time>
                  </div>
                </div>

                <!-- 右侧操作按钮 -->
                <div class="flex shrink-0 items-center gap-1.5">
                  <button
                    v-if="row.event.summary_status === 'failed'"
                    type="button"
                    class="btn h-8 px-2.5 text-xs text-rose-600 hover:border-rose-200 hover:bg-rose-50"
                    :disabled="retrying === row.event.review_run_id"
                    @click="retry(row.event)"
                  >
                    <RotateCw :size="12" :class="retrying === row.event.review_run_id && 'animate-spin'" />
                    <span>重试说明</span>
                  </button>
                  <button
                    v-if="row.event.review_run_id"
                    type="button"
                    class="btn h-8 px-3 text-xs font-medium"
                    @click="$emit('open-run', row.event)"
                  >
                    <span>查看报告</span>
                    <ChevronRight class="h-3.5 w-3.5 text-slate-400" />
                  </button>
                </div>
              </div>

              <!-- AI 进度洞察 / 错误信息块 -->
              <div
                v-if="splitSummary(row.event.summary_text).length"
                class="mt-3 rounded-xl border border-slate-200/65 bg-slate-50/75 px-3.5 py-2.5"
              >
                <div class="mb-1 flex items-center gap-1.5 text-[0.7rem] font-semibold text-violet-600">
                  <Sparkles class="h-3 w-3" />
                  <span>AI 进度洞察</span>
                </div>
                <div class="space-y-1.5">
                  <p
                    v-for="(segment, index) in splitSummary(row.event.summary_text)"
                    :key="index"
                    class="whitespace-pre-line text-[13.5px] leading-6 text-slate-600"
                  >
                    {{ segment }}
                  </p>
                </div>
              </div>
              <div
                v-else-if="row.event.error"
                class="mt-3 flex items-start gap-2 rounded-xl border border-rose-200/80 bg-rose-50/70 px-3.5 py-2.5 text-xs leading-5 text-rose-700"
              >
                <AlertCircle class="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-500" />
                <p class="min-w-0 break-words">{{ row.event.error.message }}</p>
              </div>

              <!-- 基础事件（feed）按需展开检查项明细 -->
              <div v-if="canExpandDetails(row.event)" class="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
                <button
                  type="button"
                  class="btn h-7.5 px-2.5 text-xs"
                  :disabled="detailLoading(row.event)"
                  @click="loadEventDetail(row.event)"
                >
                  <LoaderCircle v-if="detailLoading(row.event)" :size="12" class="animate-spin" />
                  <ListTree v-else :size="12" class="text-slate-500" />
                  <span>{{ detailLoading(row.event) ? '加载检查项…' : expandLabel(row.event) }}</span>
                </button>
                <p v-if="detailError(row.event)" class="text-xs text-rose-600">{{ detailError(row.event) }}</p>
              </div>

              <!-- 底部检查项标签区（支持超出折叠，避免单条卡片过长） -->
              <div
                v-if="row.event.failed_items?.length || (!isGlobal && row.event.passed_items?.length)"
                class="mt-3 space-y-2 border-t border-slate-100 pt-3"
              >
                <div v-if="row.event.failed_items?.length" class="flex flex-wrap items-center gap-1.5">
                  <span class="inline-flex items-center gap-1 text-[0.72rem] font-semibold text-rose-600">
                    <AlertCircle class="h-3.5 w-3.5" />
                    未通过 ({{ row.event.failed_items.length }})
                  </span>
                  <template v-for="item in visibleFailedItems(row.event)" :key="item.item_name">
                    <button
                      v-if="row.event.review_run_id"
                      type="button"
                      class="group/chip inline-flex items-center gap-0.5 rounded-full border border-rose-200/85 bg-rose-50/85 px-2.5 py-0.5 text-[0.72rem] font-medium text-rose-700 transition-colors hover:border-rose-300 hover:bg-rose-100"
                      :title="`点击定位到报告中的「${item.item_name}」`"
                      @click="$emit('open-run', { ...row.event, focusItemName: item.item_name })"
                    >
                      <span>{{ item.item_name }}</span>
                      <ArrowUpRight class="h-3 w-3 text-rose-400 transition-transform group-hover/chip:translate-x-0.5 group-hover/chip:-translate-y-0.5 group-hover/chip:text-rose-600" />
                    </button>
                    <span
                      v-else
                      class="rounded-full border border-rose-200/85 bg-rose-50/85 px-2.5 py-0.5 text-[0.72rem] font-medium text-rose-700"
                    >
                      {{ item.item_name }}
                    </span>
                  </template>
                  <button
                    v-if="hiddenFailedCount(row.event) > 0"
                    type="button"
                    class="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[0.72rem] font-medium text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900"
                    @click="toggleExpandFailed(row.event.event_id)"
                  >
                    +{{ hiddenFailedCount(row.event) }} 项展开
                  </button>
                  <button
                    v-else-if="isGlobal && row.event.failed_items.length > MAX_INLINE_FAILED && expandedFailedEvents.has(row.event.event_id)"
                    type="button"
                    class="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[0.72rem] font-medium text-slate-500 transition-colors hover:bg-slate-100"
                    @click="toggleExpandFailed(row.event.event_id)"
                  >
                    收起
                  </button>
                </div>

                <div v-if="!isGlobal && row.event.passed_items?.length" class="flex flex-wrap items-center gap-1.5">
                  <span class="inline-flex items-center gap-1 text-[0.72rem] font-semibold text-emerald-600">
                    <CheckCircle2 class="h-3.5 w-3.5" />
                    已通过 ({{ row.event.passed_items.length }})
                  </span>
                  <span
                    v-for="item in row.event.passed_items"
                    :key="item.item_name"
                    class="rounded-full border border-emerald-200/80 bg-emerald-50/80 px-2.5 py-0.5 text-[0.72rem] font-medium text-emerald-700"
                  >
                    {{ item.item_name }}
                  </span>
                </div>
              </div>
            </article>
          </div>
        </template>

        <!-- 虚拟列表下垫片 -->
        <div v-if="isGlobal" :style="{ height: `${bottomSpacer}px` }" aria-hidden="true" />

        <!-- 底部续页：自动触发失败后只保留手动重试，避免请求循环 -->
        <div
          v-if="hasMore || loadingMore || loadMoreError"
          class="flex flex-col items-center gap-2 pt-2"
        >
          <p v-if="loadMoreError" class="text-xs text-rose-600">{{ loadMoreError }}</p>
          <button
            type="button"
            class="btn h-9 px-4 text-xs"
            :disabled="loadingMore"
            @click="retryLoadMore"
          >
            <LoaderCircle v-if="loadingMore" :size="13" class="animate-spin" />
            <ChevronDown v-else :size="13" class="text-slate-500" />
            <span>{{ loadingMore ? '加载中…' : loadMoreError ? '重试加载' : '加载更早的事件' }}</span>
          </button>
          <p v-if="hasMore && !loadMoreError" class="text-[0.7rem] text-slate-400">已加载 {{ items.length }} / {{ total }} 条，滚动到底部自动继续</p>
        </div>
        <p v-else-if="items.length" class="pt-2 text-center text-[0.7rem] text-slate-400">
          {{ items.length >= total ? `已加载全部 ${total} 条事件` : `显示最近 ${items.length} / ${total} 条事件` }}
        </p>

        <!-- 续页哨兵：滚动接近视口底部时触发一次 -->
        <div ref="sentinel" class="h-px" aria-hidden="true" />
      </div>
    </AppCard>

    <div v-if="!loading && !isGlobal && !currentCards.length && !items.length" class="rounded-[var(--radius-card)] border border-dashed border-slate-200/90 bg-white/50 p-12 text-center">
      <div class="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
        <Milestone :size="24" />
      </div>
      <p class="mt-3 text-sm font-semibold text-slate-700">暂无交维进度事件</p>
      <p class="mt-1 text-xs text-slate-400">该系统尚未生成交维进度事件。</p>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import {
  Activity, AlertCircle, ArrowUpRight, Calendar, CheckCircle2, ChevronDown, ChevronRight,
  CircleCheck, CircleX, Clock3, Eye, FileArchive, FileBarChart, FileText, ListTree,
  LoaderCircle, Milestone, RotateCcw, RotateCw, Search, Sparkles, TriangleAlert, X,
} from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import IconChip from '../ui/IconChip.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import { fetchMilestoneEvent, fetchMilestones, fetchSystemMilestones, retryMilestoneSummary } from '../../api'
import {
  formatDate, formatFullDate, formatPercent, readError, readErrorInfo,
  reviewDomainLabel, reviewDomainOf, summaryMeta, toneClass,
} from '../../lib/format'

const props = defineProps({
  systemId: { type: Number, default: null },
  systemName: { type: String, default: '' },
  isGlobal: { type: Boolean, default: false },
  // 系统级视图的查看范围：all 表示各域最新事件，单域只看该域。
  reviewDomain: { type: String, default: 'all' },
  // 终端任务完成后由父组件递增，强制重新取数（system/域可能都没变）。
  refreshKey: { type: Number, default: 0 },
})

const emit = defineEmits(['open-run', 'quick-view-system'])

// 首屏一页 30 条；续页一律带服务端游标，不在客户端自行拼 offset。
const PAGE_SIZE = 30
const POLL_INTERVAL_MS = 5000
const MAX_POLLS = 24
const MAX_POLL_EVENTS = 30
const MAX_INLINE_FAILED = 6
// 虚拟列表超扫：可视区上下各多渲染约 640px，滚动时不至于露出空白。
const ROW_OVERSCAN_PX = 640
const ESTIMATED_EVENT_HEIGHT = 224

const items = ref([])
const total = ref(0)
const stats = ref(null)
const current = ref(null)
const currentByDomain = ref(null)
const summaryText = ref('')
const hasMore = ref(false)
const nextCursor = ref(null)

const loading = ref(false)
const loadingMore = ref(false)
const error = ref('')
const loadMoreError = ref('')
const retrying = ref(null)

const selectedStatus = ref('all')
const selectedDomain = ref('all')
const keyword = ref('')
const expandedFailedEvents = reactive(new Set())
// 基础事件的检查项明细按事件懒取，取过就合并回列表项。
const detailState = reactive({})

const domainFilters = [
  { label: '全材料域', value: 'all' },
  { label: 'B', value: 'B' },
  { label: 'M', value: 'M' },
  { label: 'S', value: 'S' },
  { label: 'OS纳管', value: 'S-OS' },
]

const statusFilters = [
  { label: '全部事件', value: 'all' },
  { label: '已通过', value: 'passed' },
  { label: '未通过', value: 'failed' },
]

const hasAnyFilter = computed(() => (
  props.isGlobal
  && (selectedStatus.value !== 'all' || selectedDomain.value !== 'all' || Boolean(keyword.value.trim()))
))

// ---- 顶部统计（服务端未筛选窗口）----

function computeGlobalStats(list, totalCount) {
  const passed = list.filter((e) => e.review_status === 'passed').length
  const failed = list.filter((e) => e.review_status === 'failed' || e.processing_status === 'failed').length
  const readySummaries = list.filter((e) => e.summary_status === 'ready' || Boolean(String(e.summary_text || '').trim())).length
  const pendingSummaries = list.filter((e) => e.summary_status === 'pending' || e.summary_status === 'generating').length
  const sysKeys = new Set(list.map((e) => e.system?.id || e.system?.system_name || e.system?.name).filter(Boolean))
  const reviewed = passed + failed
  const latest = list[0]?.event_at || null
  return {
    total: totalCount || list.length,
    passed,
    failed,
    systems: sysKeys.size,
    readySummaries,
    pendingSummaries,
    passRateText: reviewed ? formatPercent(passed / reviewed) : '',
    latestDate: latest ? formatDate(latest) : '',
    latestFullDate: latest ? formatFullDate(latest) : '',
    windowSize: 0,
  }
}

const globalSummary = computed(() => {
  const fallback = computeGlobalStats(items.value, total.value)
  const server = stats.value
  if (!server) return fallback
  const passed = Number(server.passed ?? fallback.passed)
  const failed = Number(server.failed ?? fallback.failed)
  const reviewed = passed + failed
  return {
    total: Number(server.total ?? fallback.total),
    passed,
    failed,
    systems: Number(server.systems ?? fallback.systems),
    readySummaries: Number(server.ready_summaries ?? fallback.readySummaries),
    pendingSummaries: Number(server.pending_summaries ?? fallback.pendingSummaries),
    passRateText: reviewed ? formatPercent(passed / reviewed) : '',
    latestDate: server.latest_at ? formatDate(server.latest_at) : '',
    latestFullDate: server.latest_at ? formatFullDate(server.latest_at) : '',
    windowSize: Number(server.window_size ?? 0),
  }
})

// ---- 日期分组 ----

// 按本地自然日分组，生成「今天 / 昨天 / MM月DD日」日期标题
const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

function dayKeyOf(date) {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

function dateGroupMeta(value) {
  if (!value) return { key: 'unknown', label: '未知日期', subLabel: '' }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return { key: 'unknown', label: '未知日期', subLabel: '' }
  const now = new Date()
  const todayKey = dayKeyOf(now)
  const yesterday = new Date(now)
  yesterday.setDate(now.getDate() - 1)
  const yesterdayKey = dayKeyOf(yesterday)

  const key = dayKeyOf(date)
  const md = `${date.getMonth() + 1}月${date.getDate()}日`
  const wd = WEEKDAYS[date.getDay()]

  if (key === todayKey) return { key, label: '今天', subLabel: `${md} ${wd}` }
  if (key === yesterdayKey) return { key, label: '昨天', subLabel: `${md} ${wd}` }
  if (date.getFullYear() === now.getFullYear()) return { key, label: md, subLabel: wd }
  return { key, label: `${date.getFullYear()}年${md}`, subLabel: wd }
}

// 扁平化「日期横标 + 事件卡片」行，虚拟列表按行测量高度；展开检查项后高度由依赖自适应。
const feedRows = computed(() => {
  const rows = []
  let dayRow = null
  let dayKey = ''
  for (const event of items.value) {
    const meta = dateGroupMeta(event.event_at)
    if (meta.key !== dayKey) {
      dayRow = { type: 'day', key: `day:${meta.key}`, meta, count: 0, first: rows.length === 0 }
      rows.push(dayRow)
      dayKey = meta.key
    }
    dayRow.count += 1
    rows.push({ type: 'event', key: `ev:${event.event_id}`, event })
  }
  return rows
})

// ---- 动态行高虚拟滚动 ----

const listRoot = ref(null)
const sentinel = ref(null)
// 已经测量到的行高（row.key → px）。不在视口内的行用估算值，测到后立即修正。
const heights = ref(new Map())
const viewport = ref({ top: 0, height: 0 })
const focusedKey = ref('')

const rowEls = new Map()
const rowRefFns = new Map()
let resizeObserver = null
let scrollTarget = null
let scrollFrame = 0
let flushFrame = 0
let pendingHeights = new Map()
// 续页只由用户手势触发：程序化滚动、高度重算或首屏重取不能自己接上一页，
// 否则一次失败的游标重取会在底部形成请求环。
let autoLoadArmed = false
// 失效游标已回到首屏时，先等用户再次明确操作（滚动/按钮），不在同一批事件里自动重试。
let cursorResetBlocked = false
let cursorResetAt = 0

function estimatedRowHeight(row) {
  if (row.type === 'day') return row.first ? 40 : 60
  return ESTIMATED_EVENT_HEIGHT
}

const rowOffsets = computed(() => {
  const rows = feedRows.value
  const measured = heights.value
  const offsets = new Array(rows.length + 1)
  let total = 0
  offsets[0] = 0
  for (let i = 0; i < rows.length; i += 1) {
    const row = rows[i]
    const height = measured.get(row.key)
    total += Number.isFinite(height) && height > 0 ? height : estimatedRowHeight(row)
    offsets[i + 1] = total
  }
  return offsets
})

function rowIndexAt(offsets, position) {
  let low = 0
  let high = offsets.length - 1
  while (low < high) {
    const mid = Math.ceil((low + high) / 2)
    if (offsets[mid] <= position) low = mid
    else high = mid - 1
  }
  return low
}

const rowRange = computed(() => {
  const rows = feedRows.value
  if (!rows.length) return { start: 0, end: 0 }
  // 系统内进度保留顺序滚动：事件量小，无需虚拟化。
  if (!props.isGlobal) return { start: 0, end: rows.length }
  const offsets = rowOffsets.value
  const { top, height } = viewport.value
  const topBound = Math.max(0, top - ROW_OVERSCAN_PX)
  const bottomBound = Math.max(topBound, top + Math.max(height, 0) + ROW_OVERSCAN_PX)
  const start = Math.min(rows.length - 1, rowIndexAt(offsets, topBound))
  const end = Math.min(rows.length, Math.max(start + 1, rowIndexAt(offsets, bottomBound) + 1))
  return { start, end }
})

const virtualLayout = computed(() => {
  const rows = feedRows.value
  const { start, end } = rowRange.value
  const offsets = rowOffsets.value
  const focusIndex = props.isGlobal && focusedKey.value ? rows.findIndex((row) => row.key === focusedKey.value) : -1
  const visible = rows.slice(start, end)
  let first = start
  let last = end
  // 保留焦点行，用一个垫片跨过它和视口之间的未渲染行。
  if (focusIndex >= 0 && focusIndex < start) {
    visible.unshift(rows[focusIndex], { type: 'spacer', key: 'focus-gap', height: offsets[start] - offsets[focusIndex + 1] })
    first = focusIndex
  } else if (focusIndex >= end) {
    visible.push({ type: 'spacer', key: 'focus-gap', height: offsets[focusIndex] - offsets[end] }, rows[focusIndex])
    last = focusIndex + 1
  }
  return { rows: visible, top: offsets[first], bottom: offsets[rows.length] - offsets[last] }
})

const renderedRows = computed(() => virtualLayout.value.rows)
const topSpacer = computed(() => virtualLayout.value.top)
const bottomSpacer = computed(() => virtualLayout.value.bottom)

function rowRef(key) {
  let fn = rowRefFns.get(key)
  if (!fn) {
    fn = (el) => bindRowElement(key, el)
    rowRefFns.set(key, fn)
  }
  return fn
}

function bindRowElement(key, el) {
  const previous = rowEls.get(key)
  if (!el) {
    if (previous && resizeObserver) resizeObserver.unobserve(previous)
    rowEls.delete(key)
    return
  }
  if (previous && previous !== el && resizeObserver) resizeObserver.unobserve(previous)
  rowEls.set(key, el)
  resizeObserver?.observe(el)
  queueRowHeight(key, el.getBoundingClientRect().height)
}

function queueRowHeight(key, height) {
  if (!key || !Number.isFinite(height) || height <= 0) return
  pendingHeights.set(key, Math.round(height * 100) / 100)
  if (flushFrame) return
  flushFrame = requestAnimationFrame(() => {
    flushFrame = 0
    if (!pendingHeights.size) return
    const next = new Map(heights.value)
    let changed = false
    for (const [rowKey, value] of pendingHeights) {
      if (Math.abs((next.get(rowKey) ?? -1) - value) > 0.5) {
        next.set(rowKey, value)
        changed = true
      }
    }
    pendingHeights = new Map()
    if (changed) {
      heights.value = next
      nextTick(() => updateViewport(true))
    }
  })
}

function measureViewport() {
  const root = listRoot.value
  if (!root) return
  const rect = root.getBoundingClientRect()
  if (scrollTarget && scrollTarget !== window) {
    const containerRect = scrollTarget.getBoundingClientRect()
    viewport.value = {
      top: containerRect.top - rect.top,
      height: scrollTarget.clientHeight || 0,
    }
  } else {
    viewport.value = { top: -rect.top, height: window.innerHeight || 0 }
  }
}

function updateViewport(checkAutoLoad = true) {
  measureViewport()
  if (checkAutoLoad) maybeAutoLoad()
}

function canLoadMoreNow() {
  return Boolean(hasMore.value && nextCursor.value !== null && nextCursor.value !== ''
    && !loading.value && !loadingMore.value)
}

function maybeAutoLoad() {
  if (!autoLoadArmed) return
  if (cursorResetBlocked) {
    // 游标失效后短暂锁住自动续页：避免服务端持续返回无效游标时在底部反复重取首屏。
    if (Date.now() - cursorResetAt < 4000) return
    cursorResetBlocked = false
  }
  if (!canLoadMoreNow() || loadMoreError.value) return
  const marker = sentinel.value
  if (!marker) return
  const threshold = scrollTarget && scrollTarget !== window
    ? scrollTarget.getBoundingClientRect().bottom
    : (window.innerHeight || 0)
  if (marker.getBoundingClientRect().top <= threshold + 320) void loadMore()
}

const SCROLL_KEYS = new Set(['ArrowDown', 'ArrowUp', 'PageDown', 'PageUp', 'Home', 'End', ' '])

// 只有真实的滚轮、触摸、指针拖动或滚动键操作才允许续页。
function onUserGesture(event) {
  if (event?.type === 'keydown' && !SCROLL_KEYS.has(event.key)) return
  autoLoadArmed = true
  maybeAutoLoad()
}

function onScroll() {
  if (scrollFrame) return
  scrollFrame = requestAnimationFrame(() => {
    scrollFrame = 0
    updateViewport()
  })
}

function findScrollContainer(el) {
  let node = el?.parentElement
  while (node && node !== document.body && node !== document.documentElement) {
    const style = window.getComputedStyle(node)
    // 页面主区域是 overflow-y-auto 的 main；即使当前内容还不高也要绑定它，
    // 不能等「已经溢出」后才认，否则首屏会误绑到不滚动的 window。
    if (/(auto|scroll|overlay)/.test(String(style.overflowY))) return node
    node = node.parentElement
  }
  return window
}

function bindScrollTarget() {
  if (scrollTarget) {
    const previous = scrollTarget
    if (previous === window) window.removeEventListener('scroll', onScroll)
    else previous.removeEventListener('scroll', onScroll)
    scrollTarget = null
  }
  if (!listRoot.value) return
  scrollTarget = findScrollContainer(listRoot.value)
  if (scrollTarget === window) window.addEventListener('scroll', onScroll, { passive: true })
  else scrollTarget.addEventListener('scroll', onScroll, { passive: true })
  nextTick(() => updateViewport())
}

function onFocusIn(event) {
  const row = event.target?.closest?.('[data-row-key]')
  if (row) focusedKey.value = row.dataset.rowKey || ''
}

function onFocusOut(event) {
  const next = event.relatedTarget
  if (next && listRoot.value?.contains(next)) return
  window.setTimeout(() => {
    if (!listRoot.value?.contains(document.activeElement)) focusedKey.value = ''
  }, 0)
}

// ---- 检查项明细（feed 基础事件按需取完整事件）----

function countOf(event, kind) {
  const list = event?.[`${kind}_items`]
  if (Array.isArray(list)) return list.length
  for (const key of [`${kind}_items_count`, `${kind}_count`]) {
    const value = Number(event?.[key])
    if (Number.isFinite(value) && value >= 0) return value
  }
  const nested = event?.counts?.[kind] ?? event?.counts?.[`${kind}_items`]
  const value = Number(nested)
  return Number.isFinite(value) && value >= 0 ? value : null
}

function canExpandDetails(event) {
  if (!event?.has_details || event.detail_loaded) return false
  if (!props.isGlobal) return true
  // 全局时间线只展示未通过项：已通过的事件不提供无意义的展开入口。
  const failed = countOf(event, 'failed')
  if (failed === 0) return false
  return failed !== null || event.review_status !== 'passed'
}

function expandLabel(event) {
  const failed = countOf(event, 'failed')
  const passed = countOf(event, 'passed')
  if (failed && passed) return `展开检查项（未通过 ${failed} / 通过 ${passed}）`
  if (failed) return `展开检查项（未通过 ${failed}）`
  if (passed) return `展开检查项（通过 ${passed}）`
  return '展开检查项'
}

function detailStateOf(event) {
  return detailState[event?.event_id] || null
}

function detailLoading(event) {
  return Boolean(detailStateOf(event)?.loading)
}

function detailError(event) {
  return detailStateOf(event)?.error || ''
}

const detailControllers = new Set()

function cancelDetailRequests() {
  for (const controller of detailControllers) controller.abort()
  detailControllers.clear()
  for (const id of Object.keys(detailState)) delete detailState[id]
}

async function loadEventDetail(event) {
  const id = event?.event_id
  if (!id || !canExpandDetails(event) || detailLoading(event)) return
  const controller = new AbortController()
  detailControllers.add(controller)
  detailState[id] = { loading: true, error: '' }
  try {
    const params = {}
    if (!props.isGlobal && props.systemId) params.system_id = props.systemId
    const data = await fetchMilestoneEvent(id, params, controller.signal)
    if (controller.signal.aborted) return
    const detail = data?.item?.event_id ? data.item : data?.event?.event_id ? data.event : data
    if (!detail?.event_id) throw new Error('服务端未返回该进度的完整事件。')
    const index = items.value.findIndex((item) => item.event_id === id)
    if (index >= 0) {
      const next = items.value.slice()
      next[index] = { ...next[index], ...detail, event_id: id, detail_loaded: true }
      items.value = next
    }
    // 系统模式的「当前进度」卡片也可能展示同一事件（不一定在当前分页里）。
    if (current.value?.event_id === id) {
      current.value = { ...current.value, ...detail, event_id: id, detail_loaded: true }
    }
    if (currentByDomain.value?.[detail.review_domain ?? '']?.event_id === id) {
      const domain = detail.review_domain
      currentByDomain.value = {
        ...currentByDomain.value,
        [domain]: { ...currentByDomain.value[domain], ...detail, event_id: id, detail_loaded: true },
      }
    }
    delete detailState[id]
  } catch (error) {
    if (!controller.signal.aborted) {
      detailState[id] = { loading: false, error: readError(error, '检查项加载失败，请重试。') }
    }
  } finally {
    detailControllers.delete(controller)
  }
}

// ---- 进度快照（系统模式当前进度）----

// 后端 summary_text 为分段文本；按空行切段，逐段渲染并保留段内换行。
function splitSummary(text) {
  return String(text || '')
    .split(/\n\s*\n/)
    .map((segment) => segment.trim())
    .filter(Boolean)
}

// 系统级 summary_text 每段以【域】起始。这里把域标记解析出来，由页面用 reviewDomainLabel
// 的文字标签（「B 域」「OS纳管」）标识所属域，而不是直接把【B】塞在正文里。
function parseDomainSegments(text) {
  return splitSummary(text)
    .map((segment) => {
      const matched = segment.match(/^【([^】]+)】\s*([\s\S]*)$/)
      if (!matched) return { domain: '', text: segment }
      return { domain: matched[1].trim(), text: matched[2].trim() }
    })
    .filter((segment) => segment.text)
}

// 该域这一段进度说明：优先取响应级分段文本中属于本域的那段，其次回落到事件自身的说明。
function segmentsFor(domain, event) {
  const marked = parseDomainSegments(summaryText.value).filter((segment) => segment.domain)
  if (domain && marked.length) {
    const own = marked.filter((segment) => reviewDomainOf(segment.domain) === reviewDomainOf(domain))
    if (own.length) return own.map((segment) => segment.text)
  }
  const own = parseDomainSegments(event?.summary_text).map((segment) => segment.text)
  if (own.length) return own
  return event?.error?.message ? [event.error.message] : []
}

// 系统级视图的当前进度：优先各域最新事件（current_by_domain），旧响应回落到单个 current。
const currentCards = computed(() => {
  const byDomain = currentByDomain.value
  if (byDomain && Object.keys(byDomain).length) {
    return Object.entries(byDomain).map(([domain, event]) => ({
      key: `domain:${domain}`,
      domain,
      title: reviewDomainLabel(domain),
      event,
      segments: segmentsFor(domain, event),
    }))
  }
  if (current.value) {
    return [{ key: 'current', domain: '', title: '', event: current.value, segments: segmentsFor('', current.value) }]
  }
  return []
})

// 只有一个材料域时不必再标一次域，保持与单域系统一致的简洁呈现。
const splitByDomain = computed(() => currentCards.value.length > 1)

// 时间线上并存多个材料域时，逐条事件标出所属域。
const multiDomain = computed(() => new Set(items.value.map((event) => event.review_domain).filter(Boolean)).size > 1)

function changeFilter(val) {
  if (selectedStatus.value === val) return
  selectedStatus.value = val
}

function resetAllFilters() {
  selectedDomain.value = 'all'
  keyword.value = ''
  selectedStatus.value = 'all'
}

function formatShortTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
}

function domainPillClass(domain) {
  const normalized = reviewDomainOf(domain)
  const map = {
    B: 'border-blue-200/75 bg-blue-50/85 text-blue-700',
    M: 'border-indigo-200/75 bg-indigo-50/85 text-indigo-700',
    S: 'border-violet-200/75 bg-violet-50/85 text-violet-700',
    'S-OS': 'border-sky-200/75 bg-sky-50/85 text-sky-700',
  }
  return map[normalized] || 'border-slate-200/80 bg-slate-100/90 text-slate-700'
}

function visibleFailedItems(event) {
  const list = event?.failed_items || []
  if (!props.isGlobal || list.length <= MAX_INLINE_FAILED || expandedFailedEvents.has(event.event_id)) {
    return list
  }
  return list.slice(0, MAX_INLINE_FAILED)
}

function hiddenFailedCount(event) {
  const list = event?.failed_items || []
  if (!props.isGlobal || list.length <= MAX_INLINE_FAILED || expandedFailedEvents.has(event.event_id)) {
    return 0
  }
  return list.length - MAX_INLINE_FAILED
}

function toggleExpandFailed(eventId) {
  if (expandedFailedEvents.has(eventId)) expandedFailedEvents.delete(eventId)
  else expandedFailedEvents.add(eventId)
}

// ---- 请求：首屏一页 + 游标续页 + 按 event_id 批量核对 ----

let loadSeq = 0
let pageController = null
let pollController = null
let pollTimer = null
let keywordTimer = null
let pollCount = 0
let pollOffset = 0
// 记住最近一次真正发出的筛选组合，避免重置筛选时重复请求。
let lastQueryKey = ''

function currentQueryKey() {
  return JSON.stringify([
    props.isGlobal ? 'global' : props.systemId,
    props.reviewDomain || 'all',
    selectedStatus.value,
    props.isGlobal ? selectedDomain.value : 'all',
    props.isGlobal ? keyword.value.trim() : '',
  ])
}

function feedParams(cursor = null, extra = {}) {
  const params = { view: 'feed', limit: PAGE_SIZE, ...extra }
  if (cursor !== null && cursor !== undefined && cursor !== '') params.cursor = cursor
  if (props.isGlobal) {
    if (selectedDomain.value !== 'all') params.review_domain = selectedDomain.value
    if (selectedStatus.value !== 'all') params.status = selectedStatus.value
    const q = keyword.value.trim()
    if (q) params.q = q
  } else if (props.reviewDomain) {
    params.review_domain = props.reviewDomain
  }
  return params
}

function requestFeed(cursor, signal) {
  const params = feedParams(cursor)
  if (props.isGlobal || !props.systemId) return fetchMilestones(params, signal)
  return fetchSystemMilestones(props.systemId, params, signal)
}

// 轮询只带 event_id（重复同名参数，最多 30 个），不带 cursor，筛选范围与当前列表一致。
function requestPoll(ids, signal) {
  const params = feedParams(null, { event_id: ids })
  if (props.isGlobal || !props.systemId) return fetchMilestones(params, signal)
  return fetchSystemMilestones(props.systemId, params, signal)
}

function applyFeed(data, { reset = false } = {}) {
  const incoming = Array.isArray(data?.items) ? data.items : []
  if (reset) {
    items.value = incoming
    total.value = Number(data?.total ?? incoming.length) || 0
    stats.value = data?.stats || null
  } else {
    const known = new Set(items.value.map((event) => event.event_id))
    const appended = incoming.filter((event) => event?.event_id && !known.has(event.event_id))
    items.value = [...items.value, ...appended]
    if (Number.isFinite(Number(data?.total))) total.value = Number(data.total)
    if (data?.stats) stats.value = data.stats
  }
  applyCurrentProgress(data, reset)
  nextCursor.value = data?.next_cursor ?? null
  hasMore.value = data?.has_more === true
    || (data?.has_more === undefined && Boolean(nextCursor.value))
  if (!hasMore.value || !nextCursor.value) hasMore.value = false
  loadMoreError.value = ''
}

function applyCurrentProgress(data, reset = false) {
  if (reset || data?.current !== undefined) {
    current.value = mergePolledEvent(reset ? null : current.value, data?.current ?? null)
  }
  if (reset || data?.current_by_domain !== undefined) {
    currentByDomain.value = data?.current_by_domain ? Object.fromEntries(
      Object.entries(data.current_by_domain).map(([domain, event]) => [
        domain, mergePolledEvent(reset ? null : currentByDomain.value?.[domain], event),
      ]),
    ) : null
  }
  if (reset || data?.summary_text !== undefined) summaryText.value = data?.summary_text || ''
}

async function reload({ cursorReset = false } = {}) {
  loadSeq += 1
  const seq = loadSeq
  pageController?.abort()
  clearTimeout(pollTimer)
  pollTimer = null
  pollController?.abort()
  pollController = null
  cancelDetailRequests()
  pollCount = 0
  pollOffset = 0
  loading.value = true
  loadingMore.value = false
  error.value = ''
  loadMoreError.value = ''
  autoLoadArmed = false
  cursorResetBlocked = cursorReset
  if (cursorReset) cursorResetAt = Date.now()
  lastQueryKey = currentQueryKey()
  const controller = new AbortController()
  pageController = controller
  try {
    const data = await requestFeed(null, controller.signal)
    if (seq !== loadSeq || controller.signal.aborted) return
    applyFeed(data, { reset: true })
    schedulePoll()
  } catch (err) {
    if (seq !== loadSeq || controller.signal.aborted) return
    error.value = readError(err, '里程碑加载失败。')
  } finally {
    if (seq === loadSeq) {
      loading.value = false
      nextTick(() => updateViewport())
    }
  }
}

async function loadMore() {
  if (!canLoadMoreNow()) return
  const seq = loadSeq
  const cursor = nextCursor.value
  const controller = new AbortController()
  pageController = controller
  loadingMore.value = true
  loadMoreError.value = ''
  autoLoadArmed = false
  try {
    const data = await requestFeed(cursor, controller.signal)
    if (seq !== loadSeq || controller.signal.aborted) return
    applyFeed(data, { reset: false })
    schedulePoll()
  } catch (err) {
    if (seq !== loadSeq || controller.signal.aborted) return
    // 游标失效（窗口或分页规则变化）直接回到首屏，不把它当成用户可见错误。
    if (readErrorInfo(err).status === 400 && cursor) {
      void reload({ cursorReset: true })
      return
    }
    loadMoreError.value = readError(err, '加载更多失败，请重试。')
  } finally {
    if (pageController === controller) pageController = null
    if (seq === loadSeq) {
      loadingMore.value = false
      nextTick(() => updateViewport(false))
    }
  }
}

function retryLoadMore() {
  loadMoreError.value = ''
  cursorResetBlocked = false
  autoLoadArmed = true
  void loadMore()
}

// ---- 状态轮询：同 event_id 的事件用服务端新记录替换，任务转轮次按 task_id 换记录 ----

function eventNeedsPoll(event) {
  if (!event) return false
  return event.summary_status === 'pending'
    || event.summary_status === 'generating'
    || event.processing_status === 'queued'
    || event.processing_status === 'running'
}

const hasPending = computed(() => (
  items.value.some(eventNeedsPoll)
  || currentCards.value.some((card) => eventNeedsPoll(card.event))
))

function pendingEventIds() {
  const ids = []
  const seen = new Set()
  const push = (event) => {
    if (!event?.event_id || seen.has(event.event_id) || !eventNeedsPoll(event)) return
    seen.add(event.event_id)
    ids.push(event.event_id)
  }
  currentCards.value.forEach((card) => push(card.event))
  const currentIds = ids.splice(0)
  items.value.forEach(push)
  const available = MAX_POLL_EVENTS - currentIds.length
  if (ids.length <= available) return [...currentIds, ...ids]
  const start = pollOffset % ids.length
  pollOffset = (start + available) % ids.length
  const page = ids.slice(start, start + available)
  return [...currentIds, ...page, ...ids.slice(0, available - page.length)]
}

function mergePolledEvent(previous, incoming) {
  if (!previous || !incoming || previous.event_id !== incoming.event_id) return incoming
  const next = { ...previous, ...incoming }
  // feed 只给基础事件：已经展开的检查项明细不能被轮询覆盖掉。
  for (const key of ['failed_items', 'passed_items', 'warning_items']) {
    if (!Array.isArray(incoming[key]) && Array.isArray(previous[key])) next[key] = previous[key]
  }
  if (previous.detail_loaded && !incoming.detail_loaded) next.detail_loaded = true
  return next
}

function mergePolled(data) {
  applyCurrentProgress(data)
  const incoming = Array.isArray(data?.items) ? data.items.filter((event) => event?.event_id) : []
  const removed = new Set(Array.isArray(data?.removed_event_ids) ? data.removed_event_ids.filter(Boolean) : [])
  if (!incoming.length && !removed.size) return

  const byTask = new Map()
  const byEvent = new Map()
  for (const event of items.value) {
    byEvent.set(event.event_id, event)
    if (event.task_id !== null && event.task_id !== undefined) byTask.set(String(event.task_id), event)
  }

  const replacements = new Map()
  const seen = new Set()
  for (const event of incoming) {
    if (seen.has(event.event_id)) continue
    seen.add(event.event_id)
    const direct = byEvent.get(event.event_id)
    if (direct) {
      replacements.set(direct.event_id, event)
      continue
    }
    // 换成 run ID 后，按新 ID 检查删除列表，保留已生成的轮次。
    const sameTask = event.task_id !== null && event.task_id !== undefined
      ? byTask.get(String(event.task_id))
      : null
    if (sameTask) replacements.set(sameTask.event_id, event)
  }

  let nextItems = items.value
  if (replacements.size) {
    nextItems = nextItems.map((event) => (
      replacements.has(event.event_id) ? mergePolledEvent(event, replacements.get(event.event_id)) : event
    ))
  }
  // 只删除服务端明确列出的旧事件；首屏没返回过的记录不因此丢失。
  // 已按 task_id 换成新 event_id 的记录不再匹配旧 ID，不会被误删。
  if (removed.size) nextItems = nextItems.filter((event) => !removed.has(event.event_id))
  if (nextItems !== items.value) {
    nextItems.sort((left, right) => eventTimeKey(right).localeCompare(eventTimeKey(left))
      || right.event_id.localeCompare(left.event_id))
    items.value = nextItems
  }
  syncCurrentProgress(incoming)
}

// 「当前进度」卡片不一定在当前分页里：用同一 event_id / task_id 的批量核对结果同步它。
function syncCurrentProgress(incoming) {
  const findMatch = (event) => {
    if (!event) return null
    return incoming.find((item) => (
      item.event_id === event.event_id
      || (item.task_id !== null && item.task_id !== undefined
        && event.task_id !== null && event.task_id !== undefined
        && String(item.task_id) === String(event.task_id))
    )) || null
  }
  if (current.value) {
    const hit = findMatch(current.value)
    if (hit) current.value = mergePolledEvent(current.value, hit)
  }
  if (currentByDomain.value) {
    const next = { ...currentByDomain.value }
    let changed = false
    for (const [domain, event] of Object.entries(next)) {
      const hit = findMatch(event)
      if (!hit) continue
      next[domain] = mergePolledEvent(event, hit)
      changed = true
    }
    if (changed) currentByDomain.value = next
  }
  // 轮询响应不带响应级 summary_text：用更新后的当前进度事件重建同一格式的域分段文本，
  // 避免卡片仍显示任务排队时的旧说明。
  if (currentByDomain.value && Object.keys(currentByDomain.value).length) {
    summaryText.value = Object.entries(currentByDomain.value).map(([domain, event]) => (
      `【${domain}】\n${event.summary_text || event.error?.message || event.processing_status}`
    )).join('\n\n')
  }
}

function eventTimeKey(event) {
  return (event.event_at || '').replace(/(:\d{2})Z$/, '$1.000000Z')
}

function schedulePoll() {
  clearTimeout(pollTimer)
  pollTimer = null
  if (pollController || pollCount >= MAX_POLLS || !hasPending.value) return
  pollTimer = window.setTimeout(() => { void runPoll() }, POLL_INTERVAL_MS)
}

async function runPoll() {
  pollTimer = null
  if (pollController || pollCount >= MAX_POLLS || !hasPending.value) return
  if (loading.value || loadingMore.value) {
    schedulePoll()
    return
  }
  const ids = pendingEventIds()
  if (!ids.length) return
  pollCount += 1
  const seq = loadSeq
  const controller = new AbortController()
  pollController = controller
  try {
    const data = await requestPoll(ids, controller.signal)
    if (seq !== loadSeq || controller.signal.aborted) return
    mergePolled(data)
  } catch (_error) {
    // 轮询失败不打断页面：下一轮再试，仍受 MAX_POLLS 限制。
  } finally {
    if (pollController === controller) pollController = null
  }
  if (seq === loadSeq) schedulePoll()
}

async function retry(event) {
  if (!event?.review_run_id || retrying.value) return
  retrying.value = event.review_run_id
  error.value = ''
  try {
    await retryMilestoneSummary(event.review_run_id)
    await reload()
  } catch (err) {
    error.value = readError(err, '重试进度说明失败。')
  } finally {
    retrying.value = null
  }
}

function eventTone(event) {
  if (event.processing_status === 'failed' || event.review_status === 'failed') return 'bad'
  if (event.processing_status === 'queued') return 'warn'
  if (event.processing_status === 'running') return 'info'
  if (event.review_status === 'passed') return 'ok'
  return 'primary'
}

function eventIcon(event) {
  if (event.processing_status === 'failed') return CircleX
  if (event.processing_status === 'queued') return Clock3
  if (event.processing_status === 'running') return LoaderCircle
  if (event.review_status === 'passed') return CircleCheck
  if (event.review_status === 'failed') return CircleX
  return FileText
}

// 筛选变化重置分页：取消旧请求并阻断晚回包（loadSeq），再取首屏。
watch(
  () => [props.systemId, props.isGlobal, props.reviewDomain],
  () => { void reload() },
  { immediate: true },
)

watch(() => props.refreshKey, () => { void reload() })

watch([selectedStatus, selectedDomain], () => {
  if (lastQueryKey === currentQueryKey()) return
  void reload()
})

watch(keyword, () => {
  clearTimeout(keywordTimer)
  keywordTimer = window.setTimeout(() => {
    keywordTimer = null
    if (lastQueryKey === currentQueryKey()) return
    void reload()
  }, 300)
})

watch(listRoot, () => { bindScrollTarget() })

// 列表行数变化后重新测量视口，决定是否继续续页。
watch(() => [feedRows.value.length, items.value.length], () => {
  nextTick(() => updateViewport())
})

onMounted(() => {
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const key = entry.target?.dataset?.rowKey
        if (!key) continue
        const height = entry.target.getBoundingClientRect().height
        queueRowHeight(key, height)
      }
    })
  }
  bindScrollTarget()
  window.addEventListener('resize', onScroll)
  window.addEventListener('wheel', onUserGesture, { passive: true })
  window.addEventListener('touchstart', onUserGesture, { passive: true })
  window.addEventListener('touchmove', onUserGesture, { passive: true })
  window.addEventListener('pointerdown', onUserGesture, { passive: true })
  window.addEventListener('keydown', onUserGesture)
})

onBeforeUnmount(() => {
  loadSeq += 1
  pageController?.abort()
  pollController?.abort()
  cancelDetailRequests()
  clearTimeout(pollTimer)
  clearTimeout(keywordTimer)
  pollTimer = null
  keywordTimer = null
  if (scrollFrame) cancelAnimationFrame(scrollFrame)
  if (flushFrame) cancelAnimationFrame(flushFrame)
  scrollFrame = 0
  flushFrame = 0
  if (resizeObserver) resizeObserver.disconnect()
  if (scrollTarget) {
    if (scrollTarget === window) window.removeEventListener('scroll', onScroll)
    else scrollTarget.removeEventListener('scroll', onScroll)
  }
  scrollTarget = null
  window.removeEventListener('resize', onScroll)
  window.removeEventListener('wheel', onUserGesture)
  window.removeEventListener('touchstart', onUserGesture)
  window.removeEventListener('touchmove', onUserGesture)
  window.removeEventListener('pointerdown', onUserGesture)
  window.removeEventListener('keydown', onUserGesture)
})
</script>
