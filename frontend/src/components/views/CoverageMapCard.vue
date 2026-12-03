<template>
  <section class="cov-card" aria-labelledby="coverage-map-title">
    <header class="cov-card__head">
      <div class="flex min-w-0 items-start gap-3">
        <div class="cov-card__icon">
          <Link2 :size="16" />
        </div>
        <div class="min-w-0">
          <h2 id="coverage-map-title" class="text-[16px] font-bold leading-snug tracking-[-0.01em] text-[#0f172a]">
            报告材料覆盖联动映射
          </h2>
          <p class="mt-0.5 text-[12px] leading-relaxed text-[#64748b]">
            维护审核报告右侧「材料覆盖」文档与左侧「检查项」的点击定位关系，修改后立即在报告页生效（保存在本机浏览器）。
          </p>
        </div>
      </div>

      <div class="flex shrink-0 flex-wrap items-center gap-2">
        <span class="cov-pill" :class="customized ? 'cov-pill--blue' : 'cov-pill--ok'">
          <span class="size-1.5 rounded-full" :class="customized ? 'bg-blue-500' : 'bg-emerald-500'" />
          {{ savedFlash ? '已实时生效' : (customized ? '已自定义' : '默认映射') }}
        </span>
        <button
          type="button"
          class="cov-soft-btn"
          :disabled="!customized"
          @click="handleReset"
        >
          <RotateCcw :size="13" />
          <span>恢复默认映射</span>
        </button>
      </div>
    </header>

    <!-- 规则域切换 + 文档搜索 -->
    <div class="mb-4 flex flex-wrap items-center justify-between gap-2.5">
      <div class="inline-flex rounded-xl border border-slate-200/85 bg-slate-50/90 p-0.5" role="tablist" aria-label="选择材料域模板">
        <button
          v-for="tab in COVERAGE_DOMAIN_TABS"
          :key="tab.key"
          type="button"
          role="tab"
          :aria-selected="activeFamily === tab.key"
          class="inline-flex items-center gap-1.5 rounded-[9px] px-3 py-1.5 text-xs font-semibold transition-colors"
          :class="activeFamily === tab.key
            ? 'bg-white text-blue-700 shadow-xs'
            : 'text-slate-600 hover:text-slate-900'"
          @click="activeFamily = tab.key"
        >
          <span>{{ tab.label }}</span>
          <span class="num rounded-full bg-slate-100 px-1.5 py-0.2 text-[0.68rem] text-slate-500">
            {{ mappedCount(tab.key) }}/{{ COVERAGE_DOC_NAMES.length }}
          </span>
        </button>
      </div>

      <div class="relative w-48 sm:w-56">
        <Search :size="13" class="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-slate-400" />
        <input
          v-model="search"
          type="text"
          class="cov-search-input w-full pl-8 pr-7"
          placeholder="搜索覆盖文档名…"
          aria-label="搜索材料覆盖文档名"
        />
        <button
          v-if="search"
          type="button"
          class="absolute top-1/2 right-2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
          aria-label="清空搜索"
          @click="search = ''"
        >
          <X :size="12" />
        </button>
      </div>
    </div>

    <!-- 20 项覆盖文档映射表 -->
    <div v-if="!filteredDocs.length" class="rounded-xl border border-dashed border-slate-200 py-6 text-center text-xs text-slate-500">
      没有匹配的覆盖文档名称。
    </div>

    <div v-else class="grid grid-cols-1 gap-x-4 gap-y-3 md:grid-cols-2">
      <div
        v-for="docName in filteredDocs"
        :key="`${activeFamily}-${docName}`"
        class="flex flex-col gap-1.5 rounded-xl border border-slate-200/75 bg-slate-50/45 px-3 py-2.5 transition-colors hover:border-slate-300/80 hover:bg-white"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="truncate text-[13px] font-semibold text-slate-800" :title="docName">{{ docName }}</span>
          <span
            v-if="currentFamilyMap[docName]"
            class="shrink-0 rounded-full bg-blue-50 px-1.5 py-0.2 text-[0.66rem] font-medium text-blue-600"
          >
            已联动
          </span>
          <span v-else class="shrink-0 text-[0.66rem] text-slate-400">静态</span>
        </div>

        <SettingsSelect
          :model-value="currentFamilyMap[docName] || ''"
          size="sm"
          :options="selectOptions"
          @update:model-value="updateMapping(docName, $event)"
        />
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import { Link2, RotateCcw, Search, X } from 'lucide-vue-next'
import SettingsSelect from './SettingsSelect.vue'
import {
  COVERAGE_DOC_NAMES,
  COVERAGE_DOMAIN_TABS,
  DOMAIN_CHECK_ITEMS,
  getCoverageCheckMap,
  isCoverageMapCustomized,
  resetCoverageMapping,
  setCoverageMapping,
} from '../../lib/coverageMap'

const activeFamily = ref('BM')
const search = ref('')
const savedFlash = ref(false)
let flashTimer = null

const mapData = computed(() => getCoverageCheckMap())
const customized = computed(() => isCoverageMapCustomized())
const currentFamilyMap = computed(() => mapData.value[activeFamily.value] || {})

const selectOptions = computed(() => [
  { value: '', label: '不映射（仅静态展示）' },
  ...(DOMAIN_CHECK_ITEMS[activeFamily.value] || []).map((name) => ({
    value: name,
    label: name,
  })),
])

const filteredDocs = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return COVERAGE_DOC_NAMES
  return COVERAGE_DOC_NAMES.filter((doc) => {
    const mapped = currentFamilyMap.value[doc] || ''
    return doc.toLowerCase().includes(q) || mapped.toLowerCase().includes(q)
  })
})

function mappedCount(family) {
  const table = mapData.value[family] || {}
  return COVERAGE_DOC_NAMES.filter((doc) => Boolean(table[doc])).length
}

function triggerFlash() {
  savedFlash.value = true
  clearTimeout(flashTimer)
  flashTimer = setTimeout(() => { savedFlash.value = false }, 1800)
}

function updateMapping(docName, value) {
  setCoverageMapping(activeFamily.value, docName, value)
  triggerFlash()
}

function handleReset() {
  resetCoverageMapping()
  triggerFlash()
}

onBeforeUnmount(() => clearTimeout(flashTimer))
</script>

<style scoped>
.cov-card {
  border-radius: 16px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
  padding: 20px 22px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
}

.cov-card__head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 14px;
  margin-bottom: 16px;
  border-bottom: 1px solid #f1f5f9;
}

.cov-card__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 10px;
  flex-shrink: 0;
  background: #eff6ff;
  color: #2563eb;
  border: 1px solid #dbeafe;
}

.cov-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 26px;
  padding: 0 10px;
  border-radius: 9999px;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.cov-pill--ok {
  background: #ecfdf5;
  color: #047857;
  border: 1px solid #a7f3d0;
}

.cov-pill--blue {
  background: #eff6ff;
  color: #1d4ed8;
  border: 1px solid #bfdbfe;
}

.cov-soft-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  border-radius: 10px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
  font-size: 12px;
  font-weight: 600;
  color: #334155;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}

.cov-soft-btn:hover:not(:disabled) {
  background: #f8fafc;
  border-color: #cbd5e1;
  color: #0f172a;
}

.cov-soft-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.cov-search-input {
  height: 32px;
  border-radius: 9px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
  font-size: 12px;
  color: #0f172a;
  outline: none;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}

.cov-search-input:focus {
  border-color: #3b82f6;
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.12);
}
</style>
