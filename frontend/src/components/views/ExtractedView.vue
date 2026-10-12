<template>
  <div class="flex flex-col gap-4">
    <!-- 顶部概览与切换器 -->
    <AppCard body-class="p-0">
      <template #header>
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <h2 class="label text-slate-800">材料提取信息台账</h2>
            <span class="rounded-full bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-600 border border-blue-200/60">
              共 {{ sheetList.length }} 个表格
            </span>
          </div>
        </div>
      </template>

      <template #actions>
        <div class="flex items-center gap-2">
          <!-- 快捷搜索 -->
          <div class="relative w-56 sm:w-64">
            <Search :size="14" class="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              v-model="searchQuery"
              type="search"
              placeholder="搜索当前表格内容..."
              class="h-8 w-full rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white pl-8 pr-2.5 text-xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15"
            >
          </div>
        </div>
      </template>

      <!-- Sheet 页签选择栏（自动换行排列） -->
      <div class="flex flex-wrap items-center gap-1.5 border-t border-slate-100 bg-slate-50/60 p-3">
        <button
          v-for="(item, idx) in sheetList"
          :key="item.source + '-' + item.sheet"
          type="button"
          class="flex items-center gap-1.5 rounded-[var(--radius-ctl)] px-3 py-1.5 text-xs font-medium transition-all"
          :class="activeIdx === idx
            ? 'bg-blue-600 text-white font-semibold shadow-xs'
            : 'bg-white/90 text-slate-600 border border-slate-200/80 hover:bg-white hover:text-slate-900 shadow-2xs'"
          @click="activeIdx = idx"
        >
          <FileSpreadsheet :size="13" :class="activeIdx === idx ? 'text-white' : 'text-blue-500'" />
          <span>{{ item.sheet }}</span>
          <span
            class="rounded-full px-1.5 py-0.2 text-[0.68rem]"
            :class="activeIdx === idx ? 'bg-white/20 text-white' : 'bg-slate-100 text-slate-500'"
          >
            {{ item.rows.length }}
          </span>
        </button>
      </div>

      <!-- 当前选中 Sheet 基础信息栏 -->
      <div class="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 bg-white px-5 py-2.5 text-xs text-slate-500">
        <div class="flex items-center gap-2">
          <span class="rounded bg-slate-100 px-2 py-0.5 font-medium text-slate-700 border border-slate-200/60">
            来源：{{ currentSheet.source }}
          </span>
          <span class="font-semibold text-slate-800">{{ currentSheet.sheet }}</span>
          <span>· 共 {{ currentSheet.rows.length }} 条记录，{{ currentSheet.headers.length }} 个字段列</span>
        </div>

        <div v-if="searchQuery" class="text-xs text-slate-500">
          筛选出 <strong class="text-blue-600 font-semibold">{{ filteredRows.length }}</strong> 条符合条件
        </div>
      </div>

      <!-- 表格内容 -->
      <div class="max-h-[640px] overflow-auto">
        <table class="w-full border-collapse text-left text-xs">
          <thead>
            <tr class="sticky top-0 z-10 border-b border-slate-200/80 bg-slate-50/95 font-semibold text-slate-600 backdrop-blur-xs">
              <th class="w-12 px-3 py-2.5 text-center font-mono text-[0.7rem] text-slate-400">#</th>
              <th
                v-for="header in currentSheet.headers"
                :key="header"
                class="px-3.5 py-2.5 font-semibold whitespace-nowrap"
              >
                {{ header }}
              </th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr
              v-for="(row, rIdx) in filteredRows"
              :key="rIdx"
              class="row-hover transition-colors"
            >
              <td class="px-3 py-2.5 text-center font-mono text-[0.7rem] text-slate-400">
                {{ rIdx + 1 }}
              </td>
              <td
                v-for="header in currentSheet.headers"
                :key="header"
                class="px-3.5 py-2.5 text-slate-700 leading-normal"
                :class="isCodeLike(header) ? 'font-mono text-[0.75rem]' : ''"
              >
                <div v-if="row[header]" class="max-w-[420px] whitespace-pre-wrap break-words">
                  {{ row[header] }}
                </div>
                <span v-else class="text-slate-300">—</span>
              </td>
            </tr>
          </tbody>
        </table>

        <!-- 无搜索匹配 -->
        <div v-if="filteredRows.length === 0" class="py-12 text-center">
          <p class="text-sm font-semibold text-slate-600">未找到匹配记录</p>
          <p class="mt-1 text-xs text-slate-400">请尝试清除或更改搜索关键字</p>
        </div>
      </div>
    </AppCard>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { FileSpreadsheet, Search } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import sheetsData from '../../data/extracted_data.json'

const sheetList = ref((sheetsData || []).filter((item) => !item.sheet.includes('填写说明')))
const activeIdx = ref(0)
const searchQuery = ref('')

const currentSheet = computed(() => sheetList.value[activeIdx.value] || { headers: [], rows: [] })

const filteredRows = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  if (!q) return currentSheet.value.rows || []
  return (currentSheet.value.rows || []).filter((row) =>
    Object.values(row).some((val) => String(val || '').toLowerCase().includes(q)),
  )
})

function isCodeLike(header) {
  return /IP|URL|地址|端口|UUID|MDCN|ID|CPU|内存|磁盘|版本/i.test(header)
}
</script>
