<template>
  <div class="flex flex-col gap-5">
    <p v-if="error" class="card border border-rose-200 bg-rose-50/80 px-5 py-3 text-sm text-rose-700">
      {{ error }}
    </p>

    <!-- 全局模式顶部紧凑概览统计条（固定 4 栏，不随筛选跳动高度） -->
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

    <!-- 交维进度时间线 -->
    <AppCard v-if="items.length || isGlobal" body-class="p-5 sm:p-6">
      <template #header>
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <h2 class="label text-slate-800">{{ isGlobal ? '全量事件时间线' : '系统纳管时间线' }}</h2>
            <span class="num rounded-full border border-blue-200/60 bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-600">
              {{ hasAnyFilter ? `匹配 ${filteredItems.length} / 共 ${total || items.length} 条` : `共 ${total || items.length} 条` }}
            </span>
          </div>
          <p class="mt-0.5 text-xs text-slate-500">
            按日期归档展示材料提交、自动审核判定与 AI 进度洞察<template v-if="truncated">（已加载最近 {{ items.length }} 条）</template>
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

      <div v-if="!filteredItems.length && !loading" class="rounded-[var(--radius-card)] border border-dashed border-slate-200/90 bg-slate-50/40 p-12 text-center">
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

      <!-- 按日期分组的精致垂直时间线 -->
      <div v-else-if="groupedTimeline.length" class="space-y-8">
        <section v-for="group in groupedTimeline" :key="group.key">
          <!-- 日期分组横标 -->
          <div class="mb-4 flex items-center gap-3">
            <span class="inline-flex items-center gap-1.5 rounded-full border border-slate-200/85 bg-slate-50 px-3 py-1 text-xs font-semibold text-slate-700 shadow-2xs">
              <Calendar class="h-3.5 w-3.5 text-blue-500" />
              <span>{{ group.label }}</span>
              <span v-if="group.subLabel" class="font-normal text-slate-400">{{ group.subLabel }}</span>
            </span>
            <div class="h-px flex-1 bg-gradient-to-r from-slate-200/80 via-slate-200/40 to-transparent" />
            <span class="num text-[0.72rem] font-medium text-slate-400">{{ group.events.length }} 条动态</span>
          </div>

          <ol class="relative ml-3.5 space-y-4 border-l-2 border-slate-200/75 pl-6">
            <li v-for="event in group.events" :key="event.event_id" class="group relative">
              <!-- 时间线节点圆点 -->
              <span
                class="absolute -left-[37px] top-4 flex h-7 w-7 items-center justify-center rounded-full border-2 border-white shadow-xs transition-transform duration-150 group-hover:scale-110"
                :class="toneClass(eventTone(event))"
              >
                <component :is="eventIcon(event)" :size="14" :class="event.processing_status === 'running' && 'animate-spin'" />
              </span>

              <!-- 单个事件卡片 -->
              <article class="rounded-2xl border border-slate-200/75 bg-white p-4 shadow-2xs transition-all duration-150 hover:border-slate-300/90 hover:shadow-sm">
                <!-- 顶行：系统身份 + 状态 + 时间与操作 -->
                <div class="flex flex-wrap items-start justify-between gap-3">
                  <div class="min-w-0 flex-1 space-y-1.5">
                    <div class="flex flex-wrap items-center gap-2">
                      <!-- 系统名称（全局模式点击快览） -->
                      <button
                        v-if="event.system && isGlobal"
                        type="button"
                        class="group/sys inline-flex max-w-full items-center gap-1.5 rounded-lg bg-slate-100/90 px-2.5 py-1 text-[13.5px] font-bold text-slate-900 transition-colors hover:bg-blue-50 hover:text-blue-700"
                        title="点击侧滑快览该系统"
                        @click="$emit('quick-view-system', event.system)"
                      >
                        <span class="truncate">{{ event.system.name || event.system.system_name }}</span>
                        <Eye class="h-3.5 w-3.5 shrink-0 text-slate-400 transition-colors group-hover/sys:text-blue-600" />
                      </button>
                      <span
                        v-else-if="event.system"
                        class="inline-flex items-center rounded-lg bg-slate-100/80 px-2.5 py-0.5 text-xs font-semibold text-slate-700"
                      >
                        {{ event.system.name || event.system.system_name }}
                      </span>

                      <!-- 材料域胶囊 -->
                      <span
                        v-if="(multiDomain || isGlobal) && event.review_domain"
                        class="rounded-md border px-2 py-0.5 text-[0.72rem] font-semibold"
                        :class="domainPillClass(event.review_domain)"
                      >
                        {{ reviewDomainLabel(event.review_domain) }}
                      </span>

                      <!-- 轮次号 -->
                      <span v-if="event.run_no" class="num rounded-md border border-slate-200/70 bg-slate-50 px-2 py-0.5 text-[0.72rem] font-semibold text-slate-600">
                        第 {{ event.run_no }} 轮
                      </span>

                      <!-- 状态徽章 -->
                      <StatusBadge v-if="event.processing_status && event.processing_status !== 'succeeded'" :value="event.processing_status" />
                      <StatusBadge v-if="event.review_status" :value="event.review_status" />
                      <span
                        v-if="event.summary_status && event.summary_status !== 'ready'"
                        class="badge"
                        :class="toneClass(summaryMeta(event.summary_status).tone)"
                      >
                        {{ summaryMeta(event.summary_status).text }}
                      </span>
                    </div>

                    <!-- 第二行：材料包文件名 + 精确时间 -->
                    <div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
                      <span class="inline-flex min-w-0 items-center gap-1.5" :title="event.source_file_name || '材料提交'">
                        <FileArchive class="h-3.5 w-3.5 shrink-0 text-slate-400" />
                        <span class="truncate font-medium text-slate-600">{{ event.source_file_name || '材料提交' }}</span>
                      </span>
                      <span class="text-slate-300">·</span>
                      <time
                        class="num inline-flex shrink-0 items-center gap-1 text-slate-400"
                        :title="formatFullDate(event.event_at)"
                      >
                        <Clock3 class="h-3 w-3" />
                        {{ formatShortTime(event.event_at) }}
                      </time>
                    </div>
                  </div>

                  <!-- 右侧操作按钮 -->
                  <div class="flex shrink-0 items-center gap-1.5">
                    <button
                      v-if="event.summary_status === 'failed'"
                      type="button"
                      class="btn h-8 px-2.5 text-xs text-rose-600 hover:border-rose-200 hover:bg-rose-50"
                      :disabled="retrying === event.review_run_id"
                      @click="retry(event)"
                    >
                      <RotateCw :size="12" :class="retrying === event.review_run_id && 'animate-spin'" />
                      <span>重试说明</span>
                    </button>
                    <button
                      v-if="event.review_run_id"
                      type="button"
                      class="btn h-8 px-3 text-xs font-medium"
                      @click="$emit('open-run', event)"
                    >
                      <span>查看报告</span>
                      <ChevronRight class="h-3.5 w-3.5 text-slate-400" />
                    </button>
                  </div>
                </div>

                <!-- AI 进度洞察 / 错误信息块 -->
                <div
                  v-if="splitSummary(event.summary_text).length"
                  class="mt-3 rounded-xl border border-slate-200/65 bg-slate-50/75 px-3.5 py-2.5"
                >
                  <div class="mb-1 flex items-center gap-1.5 text-[0.7rem] font-semibold text-violet-600">
                    <Sparkles class="h-3 w-3" />
                    <span>AI 进度洞察</span>
                  </div>
                  <div class="space-y-1.5">
                    <p
                      v-for="(segment, index) in splitSummary(event.summary_text)"
                      :key="index"
                      class="whitespace-pre-line text-[13.5px] leading-6 text-slate-600"
                    >
                      {{ segment }}
                    </p>
                  </div>
                </div>
                <div
                  v-else-if="event.error"
                  class="mt-3 flex items-start gap-2 rounded-xl border border-rose-200/80 bg-rose-50/70 px-3.5 py-2.5 text-xs leading-5 text-rose-700"
                >
                  <AlertCircle class="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-500" />
                  <p class="min-w-0 break-words">{{ event.error.message }}</p>
                </div>

                <!-- 底部检查项标签区（支持超出折叠，避免单条卡片过长） -->
                <div
                  v-if="event.failed_items?.length || (!isGlobal && event.passed_items?.length)"
                  class="mt-3 space-y-2 border-t border-slate-100 pt-3"
                >
                  <div v-if="event.failed_items?.length" class="flex flex-wrap items-center gap-1.5">
                    <span class="inline-flex items-center gap-1 text-[0.72rem] font-semibold text-rose-600">
                      <AlertCircle class="h-3.5 w-3.5" />
                      未通过 ({{ event.failed_items.length }})
                    </span>
                    <template v-for="item in visibleFailedItems(event)" :key="item.item_name">
                      <button
                        v-if="event.review_run_id"
                        type="button"
                        class="group/chip inline-flex items-center gap-0.5 rounded-full border border-rose-200/85 bg-rose-50/85 px-2.5 py-0.5 text-[0.72rem] font-medium text-rose-700 transition-colors hover:border-rose-300 hover:bg-rose-100"
                        :title="`点击定位到报告中的「${item.item_name}」`"
                        @click="$emit('open-run', { ...event, focusItemName: item.item_name })"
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
                      v-if="hiddenFailedCount(event) > 0"
                      type="button"
                      class="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[0.72rem] font-medium text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900"
                      @click="toggleExpandFailed(event.event_id)"
                    >
                      +{{ hiddenFailedCount(event) }} 项展开
                    </button>
                    <button
                      v-else-if="isGlobal && event.failed_items.length > MAX_INLINE_FAILED && expandedFailedEvents.has(event.event_id)"
                      type="button"
                      class="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[0.72rem] font-medium text-slate-500 transition-colors hover:bg-slate-100"
                      @click="toggleExpandFailed(event.event_id)"
                    >
                      收起
                    </button>
                  </div>

                  <div v-if="!isGlobal && event.passed_items?.length" class="flex flex-wrap items-center gap-1.5">
                    <span class="inline-flex items-center gap-1 text-[0.72rem] font-semibold text-emerald-600">
                      <CheckCircle2 class="h-3.5 w-3.5" />
                      已通过 ({{ event.passed_items.length }})
                    </span>
                    <span
                      v-for="item in event.passed_items"
                      :key="item.item_name"
                      class="rounded-full border border-emerald-200/80 bg-emerald-50/80 px-2.5 py-0.5 text-[0.72rem] font-medium text-emerald-700"
                    >
                      {{ item.item_name }}
                    </span>
                  </div>
                </div>
              </article>
            </li>
          </ol>
        </section>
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
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import {
  Activity, AlertCircle, ArrowUpRight, Calendar, CheckCircle2, ChevronRight,
  CircleCheck, CircleX, Clock3, Eye, FileArchive, FileBarChart, FileText,
  LoaderCircle, Milestone, RotateCcw, RotateCw, Search, Sparkles, TriangleAlert, X,
} from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import IconChip from '../ui/IconChip.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import { fetchMilestones, fetchSystemMilestones, retryMilestoneSummary } from '../../api'
import {
  formatDate, formatFullDate, formatPercent, readError,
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

const items = ref([])
const total = ref(0)
const current = ref(null)
const currentByDomain = ref(null)
const summaryText = ref('')
const loading = ref(false)
const error = ref('')
const retrying = ref(null)
const selectedStatus = ref('all')
const selectedDomain = ref('all')
const keyword = ref('')
const expandedFailedEvents = reactive(new Set())

// 保留最近一次「全部事件」快照统计，避免筛选单状态后顶部数字失真归零。
const cachedGlobalStats = ref(null)

const MAX_INLINE_FAILED = 6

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

const filteredItems = computed(() => {
  if (!props.isGlobal) return items.value
  const q = keyword.value.trim().toLowerCase()
  return items.value.filter((event) => {
    if (selectedDomain.value !== 'all' && reviewDomainOf(event.review_domain) !== selectedDomain.value) {
      return false
    }
    if (!q) return true
    const haystack = [
      event.system?.name,
      event.system?.system_name,
      event.source_file_name,
      event.summary_text,
      ...(event.failed_items || []).map((item) => item.item_name),
    ].filter(Boolean).join(' ').toLowerCase()
    return haystack.includes(q)
  })
})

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
  }
}

const globalSummary = computed(() => {
  if (selectedStatus.value === 'all') {
    return computeGlobalStats(items.value, total.value)
  }
  return cachedGlobalStats.value || computeGlobalStats(items.value, total.value)
})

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

const groupedTimeline = computed(() => {
  const groups = []
  const byKey = new Map()
  for (const event of filteredItems.value) {
    const meta = dateGroupMeta(event.event_at)
    let group = byKey.get(meta.key)
    if (!group) {
      group = { ...meta, events: [] }
      byKey.set(meta.key, group)
      groups.push(group)
    }
    group.events.push(event)
  }
  return groups
})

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

function resetAllFilters() {
  selectedDomain.value = 'all'
  keyword.value = ''
  if (selectedStatus.value !== 'all') {
    selectedStatus.value = 'all'
    load()
  }
}

let pollTimer = null
let loadController = null
let pollCount = 0
const MAX_POLLS = 24
const PAGE_SIZE = 100
const MAX_PAGES = 10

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

// 事件记录超过翻页上限时如实说明只展示了最近多少条。
const truncated = computed(() => total.value > items.value.length)

// 时间线上并存多个材料域时，逐条事件标出所属域。
const multiDomain = computed(() => new Set(items.value.map((event) => event.review_domain).filter(Boolean)).size > 1)

const hasPendingSummary = computed(() =>
  items.value.some((event) => event.summary_status === 'pending' || event.summary_status === 'generating')
  || currentCards.value.some((card) => card.event?.summary_status === 'pending' || card.event?.summary_status === 'generating'),
)

function changeFilter(val) {
  if (selectedStatus.value === val) return
  selectedStatus.value = val
  load()
}

// 后端每页上限 100；最多翻 10 页，避免极端历史把这一次查询拖得太久。
function pageParams(offset) {
  const params = { limit: PAGE_SIZE, offset, review_domain: props.reviewDomain || 'all' }
  if (selectedStatus.value === 'passed') params.status = 'passed'
  if (selectedStatus.value === 'failed') params.status = 'failed'
  return params
}

function requestPage(offset, signal) {
  if (props.isGlobal || !props.systemId) return fetchMilestones(pageParams(offset), signal)
  return fetchSystemMilestones(props.systemId, pageParams(offset), signal)
}

// 轮询只取最新一页：同 event_id 的记录用新数据替换，新出现的事件补在最前面，顺序保持时间倒序。
function mergeLatest(list, incoming) {
  const known = new Map(list.map((event) => [event.event_id, event]))
  const ids = new Set(incoming.map((event) => event.event_id))
  return [...incoming.map((event) => known.get(event.event_id) || event), ...list.filter((event) => !ids.has(event.event_id))]
}

async function load(resetPoll = true) {
  clearTimeout(pollTimer)
  loadController?.abort()
  const controller = new AbortController()
  loadController = controller
  if (resetPoll) pollCount = 0
  loading.value = true
  error.value = ''
  try {
    // 事件记录要放全：首屏把整段历史翻完（逐页累积，翻到哪页断了也保留已取到的记录）；
    // 轮询只刷新最新一页，用于跟进正在生成的进度说明。
    const maxPages = resetPoll ? MAX_PAGES : 1
    const collected = []
    let latest = null
    for (let page = 0; page < maxPages; page += 1) {
      const data = await requestPage(page * PAGE_SIZE, controller.signal)
      if (controller.signal.aborted) return
      latest = data
      const pageItems = data.items || []
      collected.push(...pageItems)
      total.value = Number(data.total) || collected.length
      items.value = resetPoll ? [...collected] : mergeLatest(items.value, collected)
      if (!pageItems.length || collected.length >= total.value) break
    }
    if (!latest) return
    if (props.isGlobal || !props.systemId) {
      current.value = null
      currentByDomain.value = null
      summaryText.value = ''
      if (selectedStatus.value === 'all') {
        cachedGlobalStats.value = computeGlobalStats(items.value, total.value)
      }
    } else {
      current.value = latest.current || null
      currentByDomain.value = latest.current_by_domain || null
      summaryText.value = latest.summary_text || ''
    }
    schedulePoll()
  } catch (err) {
    if (!controller.signal.aborted) error.value = readError(err, '里程碑加载失败。')
  } finally {
    if (loadController === controller) loading.value = false
  }
}

function schedulePoll() {
  clearTimeout(pollTimer)
  if (hasPendingSummary.value && pollCount < MAX_POLLS) {
    pollCount += 1
    pollTimer = setTimeout(() => { load(false) }, 5000)
  }
}

async function retry(event) {
  if (!event?.review_run_id || retrying.value) return
  retrying.value = event.review_run_id
  error.value = ''
  try {
    await retryMilestoneSummary(event.review_run_id)
    await load()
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

watch(
  () => [props.systemId, props.isGlobal, props.reviewDomain, props.refreshKey],
  () => { load() },
  { immediate: true },
)

onBeforeUnmount(() => {
  clearTimeout(pollTimer)
  loadController?.abort()
})
</script>
