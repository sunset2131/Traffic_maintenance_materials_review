<template>
  <div class="flex min-w-0 flex-col gap-5">
    <div class="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <StatCard
        title="在管系统"
        caption="累计登记台账"
        :value="stats.systems"
        unit="个"
        :icon="Layers"
        tone="primary"
        hint="按登记的系统身份归集"
        clickable
        action-hint="全部台账"
        @click="$emit('drill-systems', {})"
      />
      <StatCard
        title="已通过"
        caption="整体审核通过"
        :value="stats.passed"
        unit="个"
        :icon="CircleCheck"
        tone="ok"
        :badge="stats.passRateText"
        badge-tone="ok"
        :hint="`通过率 ${stats.passRateText}`"
        clickable
        action-hint="筛选通过"
        @click="$emit('drill-systems', { status: 'passed' })"
      />
      <StatCard
        title="待整改"
        caption="整体审核未通过"
        :value="stats.failed"
        unit="个"
        :icon="TriangleAlert"
        tone="bad"
        :badge="stats.failed ? '需复审' : '全部通过'"
        :badge-tone="stats.failed ? 'bad' : 'ok'"
        hint="可发起定向复审或人工确认"
        clickable
        action-hint="筛选待整改"
        @click="$emit('drill-systems', { status: 'failed' })"
      />
      <StatCard
        title="平均分"
        caption="各系统整体均分"
        :value="stats.avgScore"
        :icon="Gauge"
        tone="violet"
        hint="满分 100"
        clickable
        action-hint="低分优先"
        @click="$emit('drill-systems', { sortBy: 'score', sortDir: 'asc' })"
      />
    </div>

    <!-- 两列等高：左列「审核任务 + 最新结论」，右列「最近系统」与之等高；
         xl 及以上固定高度，列表超出后内部滚动，避免任意一侧突出。 -->
    <div class="grid min-w-0 grid-cols-1 gap-5 xl:h-[600px] xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
      <div class="flex min-h-0 min-w-0 flex-col gap-5">
        <AppCard title="审核任务" subtitle="排队与最近完成" class="min-h-0 flex-1" body-class="min-h-0 max-h-[480px] flex-1 overflow-y-auto p-0 xl:max-h-none">
          <template #actions>
            <button type="button" class="btn h-8 px-2.5 text-xs" @click="$emit('go', 'tasks')">查看全部</button>
          </template>
          <TaskMiniList
            :active-tasks="activeTasks"
            :recent-tasks="recentTasks"
            :error="tasksError"
            :loading="tasksLoading"
            @view-report="$emit('view-task-report', $event)"
            @refresh="$emit('refresh-tasks')"
          />
        </AppCard>

        <AppCard title="最新结论" class="shrink-0" :subtitle="latestSystem ? latestSystem.display_name || latestSystem.system_name : '尚未选择系统'">
          <div v-if="systemsLoading && !latestSystem" class="space-y-3">
            <div class="loading-pulse h-10 rounded-[var(--radius-ctl)]" />
            <div class="loading-pulse h-10 rounded-[var(--radius-ctl)]" />
          </div>
          <div v-else-if="!latestSystem" class="py-6">
            <EmptyState :icon="ClipboardCheck" title="暂无审核结论" hint="上传材料完成审核后在此展示最新综合结论。" />
          </div>
          <div v-else class="flex flex-col gap-3">
            <div class="flex items-center gap-4 rounded-xl border border-slate-100 bg-white/70 p-3 shadow-2xs">
              <IconChip :icon="overallStatus(latestSystem) === 'passed' ? CircleCheck : TriangleAlert" :tone="overallStatus(latestSystem) === 'passed' ? 'ok' : 'bad'" size="lg" />
              <div class="min-w-0 flex-1">
                <p class="text-base font-bold" :class="overallStatus(latestSystem) === 'passed' ? 'text-emerald-600' : 'text-rose-500'">
                  {{ overallStatus(latestSystem) === 'passed' ? '整体审核已通过' : '整体审核未通过' }}
                </p>
                <p class="mt-0.5 text-xs text-slate-500">{{ domainLabel(latestSystem) }} · 均分 {{ formatScore(overallScore(latestSystem)) }} 分 · 累计 {{ latestSystem.run_count || 1 }} 轮</p>
              </div>
              <button
                type="button"
                class="btn h-8 shrink-0 px-2.5 text-xs"
                @click="$emit('quick-view', latestSystem, recentSystems)"
              >
                <Eye class="h-3.5 w-3.5 text-slate-500" />
                <span>快览</span>
              </button>
            </div>
            <button
              type="button"
              class="group flex w-full items-center justify-between rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white/80 px-4 py-2.5 text-left transition-all duration-150 hover:border-slate-300 hover:bg-white hover:shadow-xs"
              @click="$emit('open-system', latestSystem)"
            >
              <span class="text-sm font-semibold text-slate-800">查看该系统审核报告详情</span>
              <ArrowRight class="h-4 w-4 text-slate-400 transition-transform duration-150 group-hover:translate-x-1 group-hover:text-blue-600" />
            </button>
          </div>
        </AppCard>
      </div>

      <AppCard title="最近系统" subtitle="按最近审核时间排序" class="min-h-0 min-w-0" body-class="min-h-0 max-h-[480px] flex-1 overflow-y-auto p-0 xl:max-h-none">
        <template #actions>
          <button type="button" class="btn h-8 px-2.5 text-xs" @click="$emit('go', 'systems')">查看全部</button>
        </template>
        <SkeletonList v-if="systemsLoading && !systems.length" :rows="5" height="3.5rem" />
        <div v-else-if="!systems.length" class="px-5 py-10">
          <EmptyState :icon="Layers" title="还没有系统" hint="投递第一份交维材料 ZIP，即可建立台账。" />
        </div>
        <ul v-else class="divide-hair">
          <li v-for="system in recentSystems" :key="system.id" class="group/row flex items-center gap-1 pr-3 transition-colors hover:bg-slate-50/80">
            <button type="button" class="row min-w-0 flex-1 flex-wrap text-left" @click="$emit('open-system', system)">
              <IconChip :icon="overallStatus(system) === 'passed' ? CircleCheck : TriangleAlert" :tone="overallStatus(system) === 'passed' ? 'ok' : 'bad'" size="sm" />
              <span class="min-w-0 flex-1">
                <span class="flex items-center gap-2">
                  <span class="truncate text-sm font-semibold text-[color:var(--color-ink)]">{{ system.display_name || system.system_name }}</span>
                  <span class="badge bg-[#f1f3f6] text-[color:var(--color-muted)]">{{ domainLabel(system) }}</span>
                </span>
                <span class="mt-0.5 block truncate text-xs text-[color:var(--color-muted)]">
                  已审核 {{ system.run_count || 0 }} 轮 · 最近一轮 {{ formatDate(system.latest_review_at) }}
                </span>
              </span>
              <span class="flex shrink-0 flex-col items-end gap-1 max-sm:w-full max-sm:flex-row max-sm:items-center max-sm:justify-between max-sm:pl-12">
                <StatusBadge :status="overallStatus(system)" />
                <span class="whitespace-nowrap text-[0.68rem] text-[color:var(--color-muted)]">
                  整体均分 <span class="num font-semibold text-[color:var(--color-ink-soft)]">{{ formatScore(overallScore(system)) }}</span>
                </span>
              </span>
            </button>
            <button
              type="button"
              class="btn h-7 shrink-0 px-2 text-[0.72rem] text-slate-600 opacity-85 hover:text-blue-700 group-hover/row:opacity-100"
              title="右侧快览该系统检查摘要"
              @click.stop="$emit('quick-view', system, recentSystems)"
            >
              <Eye class="h-3.5 w-3.5" />
              <span>快览</span>
            </button>
          </li>
        </ul>
      </AppCard>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { ArrowRight, CircleCheck, ClipboardCheck, Eye, Gauge, Layers, TriangleAlert } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import StatCard from '../ui/StatCard.vue'
import IconChip from '../ui/IconChip.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import EmptyState from '../ui/EmptyState.vue'
import SkeletonList from '../ui/SkeletonList.vue'
import TaskMiniList from '../tasks/TaskMiniList.vue'
import { domainLabel, formatDate, formatPercent, formatScore, overallScore, overallStatus } from '../../lib/format'

const props = defineProps({
  systems: { type: Array, default: () => [] },
  activeTasks: { type: Array, default: () => [] },
  recentTasks: { type: Array, default: () => [] },
  tasksError: { type: String, default: '' },
  tasksLoading: { type: Boolean, default: false },
  systemsLoading: { type: Boolean, default: false },
})

defineEmits(['go', 'open-system', 'view-task-report', 'refresh-tasks', 'drill-systems', 'quick-view'])

const latestSystem = computed(() => props.systems[0] || null)
// 列表完整交给卡片内部滚动，不再截断。
const recentSystems = computed(() => props.systems)

const stats = computed(() => {
  // 每个系统一条：状态与均分都用整体口径（overall_* 回落到最新单轮），不按系统上的旧字段重复计域。
  const systems = props.systems
  const passed = systems.filter((item) => overallStatus(item) === 'passed').length
  const failed = systems.filter((item) => overallStatus(item) === 'failed').length
  const scored = systems
    .filter((item) => Number.isFinite(Number(overallScore(item))))
    .slice(0, 8)
    .reverse()
  const avg = scored.length ? scored.reduce((sum, item) => sum + Number(overallScore(item)), 0) / scored.length : null
  return {
    systems: systems.length,
    passed,
    failed,
    avgScore: formatScore(avg),
    passRateText: systems.length ? formatPercent(passed / systems.length) : '—',
  }
})
</script>
