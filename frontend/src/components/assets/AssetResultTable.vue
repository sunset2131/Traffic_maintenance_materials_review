<template>
  <div ref="wrapRef" class="asset-result-grid-wrap min-w-0">
    <vxe-table
      :key="gridKey"
      class="asset-result-grid"
      :data="vxeRows"
      :max-height="gridMaxHeight"
      :size="gridSize"
      border="inner"
      fit
      auto-resize
      stripe
      show-overflow="title"
      show-header-overflow="title"
      :row-config="{ isHover: true, keyField: '__row_key' }"
      :column-config="{ resizable: true }"
    >
      <vxe-column
        v-for="(column, columnIndex) in columns"
        :key="`${columnIndex}-${column.key || ''}`"
        :field="`c${columnIndex}`"
        :title="String(column.label || column.key || '')"
        :min-width="columnWidth(column)"
      >
        <template #default="{ row }">
          <span v-if="isCommandColumn(column.label)" class="flex min-w-0 items-center gap-1.5 pr-4">
            <code
              class="min-w-0 flex-1 truncate font-mono text-[0.72rem]"
              :title="cellText(row[`c${columnIndex}`])"
            >{{ cellText(row[`c${columnIndex}`]) }}</code>
            <button
              type="button"
              class="shrink-0 text-slate-400 transition-colors hover:text-slate-600"
              title="复制原文（不会执行）"
              @click="copyCell(row, column, columnIndex)"
            >
              <Copy :size="12" />
            </button>
            <span v-if="copiedKey === cellKey(row, column, columnIndex)" class="shrink-0 text-[0.68rem] text-emerald-600">已复制</span>
          </span>
          <span v-else class="block truncate" :title="cellText(row[`c${columnIndex}`])">{{ cellText(row[`c${columnIndex}`]) }}</span>
        </template>
      </vxe-column>

      <template #empty>
        <div class="py-6 text-center text-xs text-slate-400">无记录</div>
      </template>
    </vxe-table>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Copy } from 'lucide-vue-next'
import VxeTable from 'vxe-table/es/table/index.js'
import VxeColumn from 'vxe-table/es/column/index.js'
// 语言包与完整 CSS 由共享模块安装；提取台账和资产检索表格复用同一份。
import '../../lib/vxe'

const props = defineProps({
  table: { type: Object, required: true },
  rows: { type: Array, default: () => [] },
})

// 与提取台账相同的三档宽度，按表格容器宽度而不是窗口宽度切换。
const WIDTH_PRESETS = {
  compact: { command: 180, key: 136, short: 88, address: 132 },
  medium: { command: 200, key: 144, short: 94, address: 142 },
  regular: { command: 220, key: 150, short: 100, address: 150 },
}

const wrapRef = ref(null)
const gridWidth = ref(0)
const gridMaxHeight = ref(680)
let gridObserver = null

const columns = computed(() => (Array.isArray(props.table?.columns) ? props.table.columns : []))
// 资产检索的结果列是后端动态给的，vxe 需要稳定的 field，因此摊平成 c{idx}。
// 行对象保留 __source，复制命令时仍取原始值，而不是展示用的「—」。
const vxeRows = computed(() => {
  const cols = columns.value
  return (Array.isArray(props.rows) ? props.rows : []).map((source, rowIndex) => {
    const row = {
      __row_key: `${props.table?.id || 'table'}:${rowIndex}`,
      __source: source,
    }
    cols.forEach((column, columnIndex) => {
      row[`c${columnIndex}`] = source?.[column.key]
    })
    return row
  })
})

const gridDensity = computed(() => {
  if (!gridWidth.value) return 'regular'
  if (gridWidth.value < 760) return 'compact'
  if (gridWidth.value < 1040) return 'medium'
  return 'regular'
})
const gridSize = computed(() => (gridDensity.value === 'compact' ? 'mini' : 'small'))
const gridWidths = computed(() => WIDTH_PRESETS[gridDensity.value])
// 跨断点时重挂表格，避免 vxe 保留上一档列宽。
const gridKey = computed(() => [
  props.table?.id || 'table',
  gridDensity.value,
  columns.value.map((column, index) => `${index}-${column.key || ''}`).join('|'),
].join(':'))

const copiedKey = ref('')
let copyTimer = null

function updateGridMaxHeight() {
  const next = Math.max(400, Math.min(680, window.innerHeight - 300))
  if (next !== gridMaxHeight.value) gridMaxHeight.value = next
}

function bindGridObserver() {
  gridObserver?.disconnect()
  gridWidth.value = Math.round(wrapRef.value?.clientWidth || 0)
  if (!wrapRef.value || typeof ResizeObserver === 'undefined') return
  gridObserver = new ResizeObserver((entries) => {
    const width = Math.round(entries[0]?.contentRect?.width || 0)
    if (width && width !== gridWidth.value) gridWidth.value = width
  })
  gridObserver.observe(wrapRef.value)
}

function cellText(value) {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'object') {
    try { return JSON.stringify(value) } catch (_error) { return '—' }
  }
  return String(value)
}

function isCommandColumn(label) {
  return /命令/.test(String(label || ''))
}

function columnWidth(column) {
  const label = String(column?.label || '')
  // 命令列优先拿宽度，保证复制按钮不会被挤到横向滚动区外。
  if (isCommandColumn(label)) return gridWidths.value.command
  if (/材料域|端口|数量|序号|状态|类型/.test(label)) return gridWidths.value.short
  if (/IP|地址|URL|链接/i.test(label)) return gridWidths.value.address
  if (/系统|名称|主机|负责人|来源|文件|路径|程序/.test(label)) return gridWidths.value.key
  return gridWidths.value.short
}

function cellKey(row, column, columnIndex) {
  return `${row.__row_key}:${column.key || columnIndex}`
}

async function copyCell(row, column, columnIndex) {
  const source = row.__source || {}
  const value = Object.prototype.hasOwnProperty.call(source, column.key)
    ? source[column.key]
    : row[`c${columnIndex}`]
  const text = value === null || value === undefined ? '' : String(value)
  if (!text) return
  const key = cellKey(row, column, columnIndex)
  try {
    await navigator.clipboard.writeText(text)
    copiedKey.value = key
    clearTimeout(copyTimer)
    copyTimer = setTimeout(() => { if (copiedKey.value === key) copiedKey.value = '' }, 1600)
  } catch (_error) {
    copiedKey.value = ''
  }
}

onMounted(() => {
  bindGridObserver()
  updateGridMaxHeight()
  window.addEventListener('resize', updateGridMaxHeight)
})

onBeforeUnmount(() => {
  gridObserver?.disconnect()
  window.removeEventListener('resize', updateGridMaxHeight)
  clearTimeout(copyTimer)
})
</script>
