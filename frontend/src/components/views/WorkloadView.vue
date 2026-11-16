<template>
  <div class="flex flex-col gap-5">
    <AppCard body-class="p-0">
      <template #header>
        <div class="min-w-0">
          <div class="flex flex-wrap items-center gap-2">
            <h2 class="label text-slate-800">
              {{ activeTab === 'os' ? '维护工作汇总情况-100台内' : '应用程序纳管' }}
            </h2>
            <template v-if="activeTab === 'os'">
              <span class="rounded-full border border-blue-200/60 bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-600">
                主机数（X）：{{ HOST_COUNT }}
              </span>
              <span class="rounded-full border border-slate-200/80 bg-slate-100/80 px-2 py-0.5 text-xs font-semibold text-slate-700">
                合计：{{ TOTAL_WORKLOAD }} 年/人天
              </span>
            </template>
          </div>
          <p class="mt-0.5 text-xs text-slate-500">
            {{ activeTab === 'os' ? 'OS 纳管维护工作内容、频率、计算方法与预估工作量汇总' : '应用程序纳管维护工作内容及预估工作量' }}
          </p>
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
              <th class="w-36 border-r border-slate-200/70 px-4 py-2.5 text-xs font-semibold text-slate-700">
                主机数（X）
              </th>
              <th colspan="5" class="px-4 py-2.5 text-xs font-normal text-slate-400" />
            </tr>
            <tr class="border-b border-slate-200/70 bg-white">
              <td class="num border-r border-slate-200/70 px-4 py-2.5 text-sm font-bold text-slate-900">
                {{ HOST_COUNT }}
              </td>
              <td colspan="5" class="px-4 py-2.5" />
            </tr>
            <tr class="border-b border-slate-200/80 bg-slate-50/90 text-xs font-semibold text-slate-600">
              <th class="w-36 border-r border-slate-200/70 px-4 py-3 font-semibold">类别</th>
              <th class="w-36 border-r border-slate-200/70 px-4 py-3 font-semibold">工作内容名称</th>
              <th class="min-w-[320px] border-r border-slate-200/70 px-4 py-3 font-semibold">工作内容</th>
              <th class="w-28 border-r border-slate-200/70 px-4 py-3 text-center font-semibold">频率</th>
              <th class="w-72 border-r border-slate-200/70 px-4 py-3 font-semibold">计算方法</th>
              <th class="w-40 px-4 py-3 text-right font-semibold">预估工作量（年/人天）</th>
            </tr>
          </thead>

          <tbody class="divide-y divide-slate-200/70">
            <tr v-for="(row, index) in OS_WORKLOAD_ROWS" :key="`${row.name}-${index}`" class="row-hover transition-colors">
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
                {{ row.workload }}
              </td>
            </tr>
          </tbody>

          <tfoot>
            <tr class="border-t border-slate-200/80 bg-slate-50/80">
              <td colspan="5" class="border-r border-slate-200/70 px-4 py-3 text-xs font-semibold text-slate-700">
                合计：
              </td>
              <td class="num px-4 py-3 text-right text-sm font-bold text-blue-700">
                {{ TOTAL_WORKLOAD }}
              </td>
            </tr>
          </tfoot>
        </table>
      </div>

      <!-- 应用程序纳管空状态 -->
      <div v-else class="p-8 text-center">
        <EmptyState
          :icon="AppWindow"
          title="暂无数据"
          hint="应用程序纳管工作量数据暂未录入。"
        />
      </div>
    </AppCard>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { AppWindow, Server } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import EmptyState from '../ui/EmptyState.vue'

const HOST_COUNT = 60
const TOTAL_WORKLOAD = 565.2

const subTabs = [
  { key: 'os', label: 'OS纳管', icon: Server },
  { key: 'app', label: '应用程序纳管', icon: AppWindow },
]

const activeTab = ref('os')

// 静态还原《维护工作汇总情况-100台内》工作表内容与合并单元格结构
const OS_WORKLOAD_ROWS = [
  {
    category: '系统监控',
    categorySpan: 1,
    name: '资源监控',
    content: '实时监控服务器的 CPU、内存、磁盘 I/O、网络带宽等资源的使用情况，及时发现资源瓶颈和异常占用。',
    frequency: '1次/季度',
    formulaDesc: '按总主机25%计算，每台主机每次0.3人天',
    workload: 18,
  },
  {
    category: '性能优化',
    categorySpan: 1,
    name: '性能调优',
    content: '根据监控数据，对系统参数、内核参数等进行调整优化，以提升系统性能，如调整内存分配策略、优化磁盘调度算法等.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    workload: 24,
  },
  {
    category: '安全管理',
    categorySpan: 4,
    name: '用户与权限管理',
    content: '创建和管理系统用户账号，分配合理的权限，刪除无效用戶，确保系统的安全性和用户的正常访问.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    workload: 24,
  },
  {
    category: null,
    categorySpan: 0,
    name: '防火墙配置',
    content: '设置和管理防火墙规则，限制不必要的网络访问，防止外部攻击和数据泄露.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    workload: 24,
  },
  {
    category: null,
    categorySpan: 0,
    name: '安全审计',
    content: '根据审计要求，定期审查系统日志，检查是否存在异常登录、非法操作等安全事件，及时发现和处理安全隐患.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    workload: 24,
  },
  {
    category: null,
    categorySpan: 0,
    name: '安全漏洞修复',
    content: '1.统筹协调业务侧制定计划、方案；\n2.执行安全漏洞修复',
    frequency: '1次/月',
    formulaDesc: '每台主机每次0.4人天',
    workload: 288,
  },
  {
    category: '系统维护',
    categorySpan: 2,
    name: '系统备份与恢复',
    content: '制定备份策略，定期对系统数据和配置文件进行备份，并确保备份数据的完整性和可恢复性，以应对可能出现的灾难恢复场景.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    workload: 24,
  },
  {
    category: null,
    categorySpan: 0,
    name: '故障排查与修复',
    content: '及时响应和处理系统故障，通过查看日志、分析监控数据等方式，快速定位和解决问题，确保系统的稳定运行.',
    frequency: '4次/月',
    formulaDesc: '每月按总主机10%计算，每台主机每次0.2人天',
    workload: 57.6,
  },
  {
    category: '存储管理',
    categorySpan: 3,
    name: '磁盘管理',
    content: '对服务器的磁盘进行管理，包括磁盘分区、格式化、挂载等操作，合理分配磁盘空间，确保数据的存储需求.',
    frequency: '1次/年',
    formulaDesc: '每台主机每次0.1人天',
    workload: 6,
  },
  {
    category: null,
    categorySpan: 0,
    name: '存储资源分配',
    content: '根据业务需求，为不同的应用和用户分配存储资源，确保存储资源的合理利用.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    workload: 24,
  },
  {
    category: null,
    categorySpan: 0,
    name: '存储优化',
    content: '监控存储设备的使用情况，如磁盘空间、I/O 性能等，及时发现存储问题并进行优化，如调整存储策略、增加存储设备等.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    workload: 24,
  },
  {
    category: '自动化与脚本编写',
    categorySpan: 1,
    name: '脚本编写',
    content: '编写 Shell 脚本或使用自动化工具来实现系统管理任务的自动化，提高工作效率，减少人工操作失误.',
    frequency: '1次/月',
    formulaDesc: '每月按总主机5%计算，每个脚本0.5人天',
    workload: 18,
  },
  {
    category: '资源管理',
    categorySpan: 2,
    name: '资源申请',
    content: '评估资源不足的系统，预计未来资源使用量，预先启动资源申请流程',
    frequency: '1次/季度',
    formulaDesc: '按总主机10%计算，每台主机每次0.2人天',
    workload: 4.8,
  },
  {
    category: null,
    categorySpan: 0,
    name: '资源分配',
    content: '按需要分配硬件资源，回收利旧主机资源，合理分配现有资源',
    frequency: '1次/季度',
    formulaDesc: '按总主机5%计算，每台主机每次0.2人天',
    workload: 4.8,
  },
]
</script>
