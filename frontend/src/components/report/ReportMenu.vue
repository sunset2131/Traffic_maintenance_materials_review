<template>
  <div ref="root" class="relative" @keydown.esc.prevent.stop="open = false">
    <button type="button" class="btn h-8 px-2.5 text-xs max-sm:w-8 max-sm:px-0" :disabled="disabled" aria-haspopup="menu" aria-label="下载报告" :aria-expanded="open" @click="toggle">
      <Download :size="14" />
      <span class="hidden sm:inline">下载报告</span>
      <ChevronDown :size="13" :class="open && 'rotate-180'" class="hidden transition-transform sm:block" />
    </button>

    <div v-if="open" class="glass-panel absolute right-0 z-30 mt-1.5 w-44 overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 p-1 shadow-[var(--shadow-pop)]" role="menu">
      <button type="button" role="menuitem" class="flex h-9 w-full items-center gap-2 rounded-[8px] px-2.5 text-left text-xs font-medium text-slate-700 transition-colors hover:bg-slate-100/80 disabled:text-slate-400" :disabled="downloading.pdf" @click="choose('pdf')">
        <LoaderCircle v-if="downloading.pdf" :size="14" class="animate-spin text-blue-600" />
        <FileText v-else :size="14" class="text-rose-500" />
        {{ downloading.pdf ? 'PDF 生成中…' : '导出 PDF 报告' }}
      </button>
      <button type="button" role="menuitem" class="flex h-9 w-full items-center gap-2 rounded-[8px] px-2.5 text-left text-xs font-medium text-slate-700 transition-colors hover:bg-slate-100/80 disabled:text-slate-400" :disabled="downloading.xlsx" @click="choose('xlsx')">
        <LoaderCircle v-if="downloading.xlsx" :size="14" class="animate-spin text-blue-600" />
        <FileSpreadsheet v-else :size="14" class="text-emerald-600" />
        {{ downloading.xlsx ? 'XLSX 生成中…' : '导出 XLSX 报告' }}
      </button>
    </div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChevronDown, Download, FileSpreadsheet, FileText, LoaderCircle } from 'lucide-vue-next'

const props = defineProps({
  disabled: { type: Boolean, default: false },
  downloading: { type: Object, default: () => ({ pdf: false, xlsx: false }) },
  contextKey: { type: [String, Number], default: '' },
})

const emit = defineEmits(['download'])
const root = ref(null)
const open = ref(false)

function toggle() {
  if (props.disabled) return
  open.value = !open.value
}

function choose(format) {
  open.value = false
  emit('download', format)
}

function onPointerDown(event) {
  if (!root.value?.contains(event.target)) open.value = false
}

watch(() => [props.disabled, props.contextKey], () => { open.value = false })

onMounted(() => document.addEventListener('pointerdown', onPointerDown))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onPointerDown))
</script>