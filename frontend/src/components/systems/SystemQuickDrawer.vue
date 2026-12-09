<template>
  <Teleport to="body">
    <Transition name="quick-drawer">
      <div
        v-if="open && system"
        class="fixed inset-0 z-[65] flex justify-end"
        role="dialog"
        aria-modal="true"
        :aria-label="`${systemTitle} 快速预览`"
      >
        <!-- 半透明遮罩 -->
        <div class="absolute inset-0 bg-slate-900/20 backdrop-blur-[1px]" @click="$emit('close')" />

        <!-- 右侧滑出面板 -->
        <aside class="quick-drawer-panel relative z-10 flex h-full w-full max-w-[560px] flex-col border-l border-slate-200/80 bg-white shadow-2xl">
          <!-- 头部 -->
          <header class="flex shrink-0 items-start justify-between gap-3 border-b border-slate-200/80 bg-slate-50/70 px-5 py-4">
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-2">
                <h2 class="truncate text-base font-bold text-slate-900">{{ systemTitle }}</h2>
                <StatusBadge :status="overallStatus(system)" />
              </div>
              <p class="mt-1 text-xs text-slate-500">
                {{ domainLabel(system) }} · {{ systemTypeLabel(system) }} · 已审核 {{ system.run_count || 0 }} 轮 · 最近 {{ formatDate(system.latest_review_at) }}
              </p>
            </div>

            <div class="flex shrink-0 items-center gap-1">
              <div
                v-if="systems.length > 1 && currentIndex >= 0"
                class="mr-1 inline-flex items-center rounded-lg border border-slate-200/80 bg-white p-0.5 text-xs text-slate-500"
              >
                <button
                  type="button"
                  class="flex h-7 w-7 items-center justify-center rounded-md transition-colors hover:bg-slate-100 hover:text-slate-900 disabled:opacity-35"
                  :disabled="currentIndex <= 0"
                  title="上一个系统 (←)"
                  aria-label="上一个系统"
                  @click="goRelative(-1)"
                >
                  <ChevronLeft class="h-4 w-4" />
                </button>
                <span class="num px-1.5 text-[0.7rem] font-medium text-slate-500">{{ currentIndex + 1 }}/{{ systems.length }}</span>
                <button
                  type="button"
                  class="flex h-7 w-7 items-center justify-center rounded-md transition-colors hover:bg-slate-100 hover:text-slate-900 disabled:opacity-35"
                  :disabled="currentIndex >= systems.length - 1"
                  title="下一个系统 (→)"
                  aria-label="下一个系统"
                  @click="goRelative(1)"
                >
                  <ChevronRight class="h-4 w-4" />
                </button>
              </div>
              <button
                type="button"
                class="flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-slate-200/70 hover:text-slate-700"
                aria-label="关闭快览"
                @click="$emit('close')"
              >
                <X class="h-4 w-4" />
              </button>
            </div>
          </header>

          <!-- 主体 -->
          <div class="min-h-0 flex-1 overflow-y-auto px-5 py-4">
            <div v-if="loading && !summary" class="space-y-3">
              <div class="grid grid-cols-3 gap-2.5">
                <div v-for="idx in 3" :key="idx" class="loading-pulse h-16 rounded-xl" />
              </div>
              <div class="loading-pulse h-20 rounded-xl" />
              <div v-for="idx in 4" :key="`item-${idx}`" class="loading-pulse h-20 rounded-xl" />
            </div>

            <div v-else-if="error" class="rounded-xl border border-rose-200 bg-rose-50/70 p-4 text-sm text-rose-700">
              <p>{{ error }}</p>
              <button type="button" class="btn mt-3 h-8 px-3 text-xs" @click="loadData">重新加载</button>
            </div>

            <div v-else class="flex flex-col gap-4">
              <!-- 核心指标摘要 -->
              <div class="grid grid-cols-3 gap-2.5">
                <div class="rounded-xl border border-slate-200/80 bg-slate-50/60 px-3 py-2.5">
                  <p class="text-[0.7rem] font-medium text-slate-400">整体均分</p>
                  <p class="num mt-1 text-xl font-bold text-slate-900">
                    {{ formatScore(summary?.average_score ?? overallScore(system)) }}
                    <span class="text-xs font-normal text-slate-400">分</span>
                  </p>
                </div>
                <div class="rounded-xl border border-slate-200/80 bg-slate-50/60 px-3 py-2.5">
                  <p class="text-[0.7rem] font-medium text-slate-400">通过项</p>
                  <p class="num mt-1 text-xl font-bold text-slate-900">
                    {{ summary?.passed ?? '—' }}
                    <span class="text-xs font-normal text-slate-400">/ {{ summary?.total ?? '—' }}</span>
                  </p>
                </div>
                <div class="rounded-xl border border-slate-200/80 bg-slate-50/60 px-3 py-2.5">
                  <p class="text-[0.7rem] font-medium text-slate-400">材料覆盖率</p>
                  <p class="num mt-1 text-xl font-bold text-slate-900">
                    {{ formatPercent(summary?.coverage_rate ?? system.overall_coverage_rate) }}
                  </p>
                </div>
              </div>

              <!-- 各材料域最新状态 -->
              <section v-if="domainRuns.length" class="space-y-2">
                <div class="flex items-center justify-between">
                  <h3 class="text-xs font-semibold uppercase tracking-wider text-slate-500">各材料域最新结论</h3>
                  <span class="text-[0.7rem] text-slate-400">点击直达对应轮次报告</span>
                </div>
                <div class="space-y-1.5">
                  <button
                    v-for="run in domainRuns"
                    :key="run.id"
                    type="button"
                    class="group flex w-full flex-wrap items-center justify-between gap-x-2 gap-y-1.5 rounded-xl border border-slate-200/80 bg-white px-3 py-2 text-left transition-all hover:border-blue-300/80 hover:bg-blue-50/30"
                    @click="$emit('open-detail', { system, runId: run.id, tab: 'report' })"
                  >
                    <div class="flex min-w-0 flex-wrap items-center gap-2">
                      <span class="badge bg-slate-100 text-slate-700">{{ materialDomainLabel(run) }}</span>
                      <span class="num whitespace-nowrap text-xs font-semibold text-slate-800">第 {{ run.run_no }} 轮</span>
                      <StatusBadge :status="run.status" />
                    </div>
                    <div class="ml-auto flex shrink-0 items-center gap-2.5 text-xs text-slate-500 max-[359px]:w-full max-[359px]:justify-end">
                      <span>均分 <strong class="num text-slate-800">{{ formatScore(run.average_score) }}</strong></span>
                      <span>{{ run.passed ?? 0 }}/{{ run.total ?? 0 }}</span>
                      <ChevronRight class="h-3.5 w-3.5 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-blue-600" />
                    </div>
                  </button>
                </div>
              </section>

              <!-- 检查项快速核查 -->
              <section class="space-y-2.5">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <div class="flex items-center gap-2">
                    <h3 class="text-xs font-semibold uppercase tracking-wider text-slate-500">最新检查项</h3>
                    <span v-if="itemsLoading" class="text-[0.7rem] text-slate-400">加载中…</span>
                  </div>
                  <div class="inline-flex rounded-lg border border-slate-200/80 bg-slate-50 p-0.5 text-xs">
                    <button
                      type="button"
                      class="rounded-md px-2.5 py-1 font-medium transition-colors"
                      :class="itemFilter === 'issues' ? 'bg-white text-blue-600 shadow-2xs' : 'text-slate-500 hover:text-slate-800'"
                      @click="itemFilter = 'issues'"
                    >
                      问题与预警 ({{ issueItems.length }})
                    </button>
                    <button
                      type="button"
                      class="rounded-md px-2.5 py-1 font-medium transition-colors"
                      :class="itemFilter === 'all' ? 'bg-white text-blue-600 shadow-2xs' : 'text-slate-500 hover:text-slate-800'"
                      @click="itemFilter = 'all'"
                    >
                      全部 ({{ items.length }})
                    </button>
                  </div>
                </div>

                <div
                  v-if="!displayedItems.length"
                  class="rounded-xl border border-dashed border-slate-200 bg-slate-50/50 px-4 py-8 text-center text-xs text-slate-500"
                >
                  {{ itemFilter === 'issues' ? '当前没有未通过或预警检查项，表现优秀！' : '暂无检查项记录。' }}
                </div>

                <ul v-else class="space-y-2">
                  <li
                    v-for="(item, idx) in displayedItems"
                    :key="item.id ?? `${item.run_id}-${idx}`"
                    class="rounded-xl border border-slate-200/75 bg-white p-3 transition-colors hover:border-slate-300"
                  >
                    <div class="flex items-start justify-between gap-2">
                      <div class="min-w-0 flex-1">
                        <div class="flex flex-wrap items-center gap-1.5">
                          <span
                            class="h-2 w-2 shrink-0 rounded-full"
                            :class="itemStatusTone(item)"
                          />
                          <p class="truncate text-sm font-semibold text-slate-800">{{ item.item_name }}</p>
                          <span
                            v-if="domainRuns.length > 1"
                            class="rounded bg-slate-100 px-1.5 py-0.5 text-[0.65rem] font-medium text-slate-500"
                          >
                            {{ materialDomainLabel(item) }}
                          </span>
                        </div>
                        <p v-if="item.reason" class="mt-1 line-clamp-2 text-xs leading-5 text-slate-500">
                          {{ item.reason }}
                        </p>
                      </div>
                      <span class="num shrink-0 text-sm font-bold text-slate-800">
                        {{ formatScore(item.score, 0) }}<span class="text-[0.7rem] font-normal text-slate-400"> 分</span>
                      </span>
                    </div>

                    <div class="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2">
                      <span class="text-[0.7rem] text-slate-400">
                        {{ itemStatusText(item) }}
                        <template v-if="item.run_no"> · 第 {{ item.run_no }} 轮</template>
                      </span>
                      <div class="flex items-center gap-1.5">
                        <button
                          v-if="hasFields(item)"
                          type="button"
                          class="btn h-7 px-2 text-[0.72rem]"
                          @click="$emit('open-fields', item)"
                        >
                          <TableProperties class="h-3.5 w-3.5 text-slate-500" />
                          <span>证据</span>
                        </button>
                        <button
                          v-if="item.review_item_id"
                          type="button"
                          class="btn h-7 px-2 text-[0.72rem]"
                          @click="$emit('open-item', item)"
                        >
                          <FileSearch class="h-3.5 w-3.5 text-slate-500" />
                          <span>源文件</span>
                        </button>
                      </div>
                    </div>
                  </li>
                </ul>
              </section>
            </div>
          </div>

          <!-- 底部操作栏 -->
          <footer class="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-slate-200/80 bg-slate-50/80 px-5 py-3">
            <div class="flex flex-wrap items-center gap-2">
              <button
                v-if="firstFailedRun"
                type="button"
                class="btn h-9 border-rose-200 bg-rose-50/80 px-3 text-xs font-semibold text-rose-600 hover:bg-rose-100/80"
                @click="$emit('open-detail', { system, runId: firstFailedRun.id, tab: 'rectification' })"
              >
                <ListTodo class="h-3.5 w-3.5" />
                <span>整改清单</span>
              </button>
              <button
                v-if="singleFailedDomain"
                type="button"
                class="btn h-9 px-3 text-xs"
                @click="$emit('recheck', { system, domain: singleFailedDomain })"
              >
                <RefreshCw class="h-3.5 w-3.5 text-slate-500" />
                <span>复审 {{ reviewDomainLabel(singleFailedDomain) }}</span>
              </button>
            </div>

            <button
              type="button"
              class="btn btn-primary h-9 px-4 text-xs"
              @click="$emit('open-detail', { system, tab: 'report' })"
            >
              <span>进入完整详情</span>
              <ArrowRight class="h-3.5 w-3.5" />
            </button>
          </footer>
        </aside>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ArrowRight, ChevronLeft, ChevronRight, FileSearch,
  ListTodo, RefreshCw, TableProperties, X,
} from 'lucide-vue-next'
import StatusBadge from '../ui/StatusBadge.vue'
import { fetchSystemReviewItems, fetchSystemReviewSummary } from '../../api'
import {
  domainLabel, formatDate, formatPercent, formatScore, materialDomainLabel,
  overallScore, overallStatus, readError, reviewDomainLabel, systemTypeLabel,
} from '../../lib/format'

const props = defineProps({
  open: { type: Boolean, default: false },
  system: { type: Object, default: null },
  systems: { type: Array, default: () => [] },
  suspended: { type: Boolean, default: false },
})

const emit = defineEmits(['close', 'select-system', 'open-detail', 'open-item', 'open-fields', 'recheck'])

const summary = ref(null)
const items = ref([])
const loading = ref(false)
const itemsLoading = ref(false)
const error = ref('')
const itemFilter = ref('issues')

let requestSeq = 0
let activeController = null

const systemTitle = computed(() => props.system?.display_name || props.system?.system_name || '系统快览')
const currentIndex = computed(() => {
  if (!props.system) return -1
  return props.systems.findIndex((item) => item.id === props.system.id)
})

const domainRuns = computed(() => summary.value?.domains || [])
const failedRuns = computed(() => domainRuns.value.filter((run) => run.status === 'failed'))
const firstFailedRun = computed(() => failedRuns.value[0] || null)
const singleFailedDomain = computed(() => {
  if (failedRuns.value.length !== 1) return ''
  return failedRuns.value[0].review_domain || failedRuns.value[0].domain || ''
})

function isPassed(item) {
  if (item?.review_status === 'failed') return false
  if (item?.review_status === 'passed' || item?.review_status === 'warning') return true
  return (item?.pass ?? item?.passed) === true
}

function isWarning(item) {
  return item?.review_status === 'warning' || item?.score_level === 'warning'
}

function isIssue(item) {
  return !isPassed(item) || isWarning(item)
}

const issueItems = computed(() => items.value.filter(isIssue))
const displayedItems = computed(() => (itemFilter.value === 'issues' ? issueItems.value : items.value))

function itemStatusTone(item) {
  if (!isPassed(item)) return 'bg-rose-500'
  if (isWarning(item)) return 'bg-amber-400'
  return 'bg-emerald-500'
}

function itemStatusText(item) {
  if (!isPassed(item)) return '未通过'
  if (isWarning(item)) return '预警通过'
  return '已通过'
}

function hasFields(item) {
  const fields = item?.fields
  return Boolean(fields && typeof fields === 'object' && !Array.isArray(fields) && Object.keys(fields).length > 0)
}

async function loadData() {
  if (!props.open || !props.system?.id) return
  const seq = ++requestSeq
  activeController?.abort()
  const controller = new AbortController()
  activeController = controller

  loading.value = true
  itemsLoading.value = true
  error.value = ''
  summary.value = null
  items.value = []

  try {
    const [summaryData, itemsData] = await Promise.all([
      fetchSystemReviewSummary(props.system.id, { review_domain: 'all' }, controller.signal),
      fetchSystemReviewItems(props.system.id, { review_domain: 'all', offset: 0, limit: 100 }, controller.signal),
    ])
    if (seq !== requestSeq) return
    summary.value = summaryData
    items.value = itemsData?.items || []
    // 有问题/预警项时默认聚焦问题，全通过时直接展示全部
    itemFilter.value = items.value.some(isIssue) ? 'issues' : 'all'
  } catch (err) {
    if (seq !== requestSeq || controller.signal.aborted) return
    error.value = readError(err, '系统快览数据加载失败。')
  } finally {
    if (seq === requestSeq) {
      loading.value = false
      itemsLoading.value = false
    }
  }
}

function goRelative(delta) {
  const nextIdx = currentIndex.value + delta
  if (nextIdx < 0 || nextIdx >= props.systems.length) return
  emit('select-system', props.systems[nextIdx])
}

function onKeydown(event) {
  if (!props.open || props.suspended) return
  const tag = event.target?.tagName?.toLowerCase()
  const inEditable = tag === 'input' || tag === 'textarea' || tag === 'select' || event.target?.isContentEditable
  if (event.key === 'Escape') {
    event.preventDefault()
    emit('close')
    return
  }
  if (inEditable) return
  if (event.key === 'ArrowLeft') {
    event.preventDefault()
    goRelative(-1)
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    goRelative(1)
  }
}

watch(
  () => [props.open, props.system?.id],
  ([isOpen, id]) => {
    if (isOpen && id) {
      loadData()
    } else {
      activeController?.abort()
    }
  },
  { immediate: true },
)

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  activeController?.abort()
})
</script>

<style scoped>
.quick-drawer-enter-active,
.quick-drawer-leave-active {
  transition: opacity 0.2s ease;
}
.quick-drawer-enter-active .quick-drawer-panel,
.quick-drawer-leave-active .quick-drawer-panel {
  transition: transform 0.24s cubic-bezier(0.22, 1, 0.36, 1);
}
.quick-drawer-enter-from,
.quick-drawer-leave-to {
  opacity: 0;
}
.quick-drawer-enter-from .quick-drawer-panel,
.quick-drawer-leave-to .quick-drawer-panel {
  transform: translateX(100%);
}
</style>
