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
              <span class="num rounded-full border border-slate-200/80 bg-slate-100/80 px-2 py-0.5 text-xs font-semibold text-slate-700">
                合计：{{ formatWorkload(osData.total) }} 年/人天
              </span>
            </template>
            <template v-else>
              <span class="num rounded-full border border-blue-200/60 bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-600">
                中间件总数：{{ formatWorkload(mwData.totalCount) }} 个/套
              </span>
              <span class="num rounded-full border border-slate-200/80 bg-slate-100/80 px-2 py-0.5 text-xs font-semibold text-slate-700">
                合计：{{ formatWorkload(mwData.totals.summary) }} 人天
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

      <!-- OS纳管表格 -->
      <div v-if="activeTab === 'os'" class="overflow-x-auto">
        <table class="w-full min-w-[960px] border-collapse text-left text-sm">
          <thead>
            <tr class="border-b border-slate-200/70 bg-slate-50/60">
              <th class="w-40 border-r border-slate-200/70 px-4 py-2.5 text-xs font-semibold text-slate-700">
                <label for="os-host-count-input" class="cursor-pointer">主机数（X）</label>
              </th>
              <th colspan="5" class="px-4 py-2.5 text-xs font-normal text-slate-400">
                输入自定义主机数，表格内各工作项及合计将按公式实时重算
              </th>
            </tr>
            <tr class="border-b border-slate-200/70 bg-white">
              <td class="border-r border-slate-200/70 px-4 py-2">
                <div class="flex items-center gap-1.5">
                  <input
                    id="os-host-count-input"
                    v-model="osHostCount"
                    type="number"
                    min="0"
                    step="1"
                    class="num h-8 w-24 rounded-[var(--radius-ctl)] border border-slate-300/90 bg-white px-2.5 text-sm font-bold text-slate-900 outline-none transition-colors focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15"
                  >
                  <span class="text-xs text-slate-400">台</span>
                </div>
              </td>
              <td colspan="5" class="px-4 py-2">
                <div class="flex items-center justify-between gap-2">
                  <span class="text-xs text-slate-500">
                    默认值：<span class="num font-medium text-slate-700">{{ DEFAULT_OS_HOST_COUNT }}</span> 台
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
              <th class="w-40 px-4 py-3 text-right font-semibold">预估工作量（年/人天）</th>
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
              <td class="num px-4 py-3 text-right font-semibold text-slate-900">
                {{ formatWorkload(row.workload) }}
              </td>
            </tr>
          </tbody>

          <tfoot>
            <tr class="border-t border-slate-200/80 bg-slate-50/80">
              <td colspan="5" class="border-r border-slate-200/70 px-4 py-3 text-xs font-semibold text-slate-700">
                合计：
              </td>
              <td class="num px-4 py-3 text-right text-sm font-bold text-blue-700">
                {{ formatWorkload(osData.total) }}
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
                <h3 class="text-xs font-semibold text-slate-800">基准参数（A/B/C 级中间件数量）</h3>
                <span class="num rounded-md border border-slate-200/80 bg-white px-2 py-0.5 text-[0.7rem] font-medium text-slate-600">
                  固定系统系数：A级 G={{ formatFactor(MIDDLEWARE_GRADE_FACTORS.factorA) }} · B级 G={{ formatFactor(MIDDLEWARE_GRADE_FACTORS.factorB) }} · C级 G={{ formatFactor(MIDDLEWARE_GRADE_FACTORS.factorC) }}
                </span>
              </div>
              <p class="mt-0.5 text-[0.72rem] text-slate-500">
                自定义各等级中间件数量、每月工程数量与系统数量，下方明细及合计自动重算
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

          <div class="mt-3 grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
            <label
              v-for="field in MIDDLEWARE_PARAM_FIELDS"
              :key="field.key"
              class="flex flex-col gap-1 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-3 py-2 shadow-2xs transition-colors focus-within:border-blue-500 focus-within:ring-2 focus-within:ring-blue-500/15"
            >
              <span class="truncate text-[0.72rem] font-medium text-slate-500" :title="field.label">
                {{ field.label }}
              </span>
              <input
                v-model="mwParams[field.key]"
                type="number"
                min="0"
                :step="field.step"
                class="num w-full bg-transparent text-sm font-bold text-slate-900 outline-none"
              >
            </label>

            <div class="flex flex-col justify-center gap-0.5 rounded-[var(--radius-ctl)] border border-blue-200/80 bg-blue-50/60 px-3.5 py-2">
              <span class="text-[0.72rem] font-medium text-blue-700/80">工作量测算合计（人天）</span>
              <span class="num text-base font-bold text-blue-700">
                {{ formatWorkload(mwData.totals.summary) }}
              </span>
            </div>
          </div>
        </div>

        <!-- 中间件明细表 -->
        <div class="overflow-x-auto">
          <table class="w-full min-w-[1220px] border-collapse text-left text-sm">
            <thead>
              <tr class="border-b border-slate-200/80 bg-slate-50/90 text-xs font-semibold text-slate-600">
                <th class="w-36 border-r border-slate-200/70 px-3.5 py-3 font-semibold">类别</th>
                <th class="w-36 border-r border-slate-200/70 px-3.5 py-3 font-semibold">工作内容名称</th>
                <th class="min-w-[260px] border-r border-slate-200/70 px-3.5 py-3 font-semibold">工作内容</th>
                <th class="w-24 border-r border-slate-200/70 px-3.5 py-3 text-center font-semibold">频率</th>
                <th class="min-w-[240px] border-r border-slate-200/70 px-3.5 py-3 font-semibold">计算方法</th>
                <th class="num w-28 border-r border-slate-200/70 px-3 py-3 text-right font-semibold">
                  A级(G={{ formatFactor(MIDDLEWARE_GRADE_FACTORS.factorA) }})
                </th>
                <th class="num w-28 border-r border-slate-200/70 px-3 py-3 text-right font-semibold">
                  B级(G={{ formatFactor(MIDDLEWARE_GRADE_FACTORS.factorB) }})
                </th>
                <th class="num w-28 border-r border-slate-200/70 px-3 py-3 text-right font-semibold">
                  C级(G={{ formatFactor(MIDDLEWARE_GRADE_FACTORS.factorC) }})
                </th>
                <th class="w-28 border-r border-slate-200/70 px-3 py-3 text-right font-semibold">汇总（人天）</th>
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
                </td>
                <td class="num border-r border-slate-200/70 px-3 py-3 text-right text-xs text-slate-700">
                  {{ formatWorkload(row.gradeA) }}
                </td>
                <td class="num border-r border-slate-200/70 px-3 py-3 text-right text-xs text-slate-700">
                  {{ formatWorkload(row.gradeB) }}
                </td>
                <td class="num border-r border-slate-200/70 px-3 py-3 text-right text-xs text-slate-700">
                  {{ formatWorkload(row.gradeC) }}
                </td>
                <td class="num border-r border-slate-200/70 px-3 py-3 text-right text-xs font-semibold text-slate-900">
                  {{ formatWorkload(row.summary) }}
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
                <td class="num border-r border-slate-200/70 px-3 py-3 text-right text-xs font-semibold text-slate-800">
                  {{ formatWorkload(mwData.totals.gradeA) }}
                </td>
                <td class="num border-r border-slate-200/70 px-3 py-3 text-right text-xs font-semibold text-slate-800">
                  {{ formatWorkload(mwData.totals.gradeB) }}
                </td>
                <td class="num border-r border-slate-200/70 px-3 py-3 text-right text-xs font-semibold text-slate-800">
                  {{ formatWorkload(mwData.totals.gradeC) }}
                </td>
                <td class="num border-r border-slate-200/70 px-3 py-3 text-right text-sm font-bold text-blue-700">
                  {{ formatWorkload(mwData.totals.summary) }}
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
import { computed, reactive, ref } from 'vue'
import { Layers, RotateCcw, Server } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import {
  DEFAULT_MIDDLEWARE_PARAMS,
  DEFAULT_OS_HOST_COUNT,
  MIDDLEWARE_GRADE_FACTORS,
  MIDDLEWARE_PARAM_FIELDS,
  calculateMiddlewareWorkload,
  calculateOsWorkload,
  formatFactor,
  formatWorkload,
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
    subtitle: '中间件维护工作内容、分等级工作量与基准参数测算，修改参数后实时重算',
  },
}

const activeTab = ref('os')
const currentHeader = computed(() => HEADER_META[activeTab.value] || HEADER_META.os)

// OS 纳管自定义参数
const osHostCount = ref(DEFAULT_OS_HOST_COUNT)
const osData = computed(() => calculateOsWorkload(osHostCount.value))
const osModified = computed(() => toSafeNumber(osHostCount.value) !== DEFAULT_OS_HOST_COUNT || osHostCount.value === '')

function resetOsParams() {
  osHostCount.value = DEFAULT_OS_HOST_COUNT
}

// 中间件纳管自定义基准参数（A/B/C 系统系数 G 固定不可编辑）
const mwParams = reactive({ ...DEFAULT_MIDDLEWARE_PARAMS })
const mwData = computed(() => calculateMiddlewareWorkload(mwParams))
const mwModified = computed(() => MIDDLEWARE_PARAM_FIELDS.some(
  (field) => toSafeNumber(mwParams[field.key]) !== DEFAULT_MIDDLEWARE_PARAMS[field.key] || mwParams[field.key] === '',
))

function resetMwParams() {
  Object.assign(mwParams, DEFAULT_MIDDLEWARE_PARAMS)
}
</script>
