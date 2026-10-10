<template>
  <div ref="root" class="relative" @keydown.esc.prevent.stop="open = false">
    <button type="button" class="btn h-8 px-2.5 text-xs" :disabled="disabled" aria-haspopup="menu" :aria-expanded="open" @click="toggle">
      <Download :size="14" />
      下载报告
      <ChevronDown :size="13" :class="open && 'rotate-180'" class="transition-transform" />
    </button>

    <div v-if="open" class="absolute right-0 z-30 mt-1 w-44 overflow-hidden rounded-[var(--radius-ctl)] border border-[color:var(--color-hair)] bg-white p-1 shadow-[var(--shadow-pop)]" role="menu">
      <button type="button" role="menuitem" class="flex h-9 w-full items-center gap-2 rounded-[8px] px-2.5 text-left text-sm text-[color:var(--color-ink-soft)] transition-colors hover:bg-[#f4f5f7] disabled:text-[color:var(--color-faint)]" :disabled="downloading.pdf" @click="choose('pdf')">
        <LoaderCircle v-if="downloading.pdf" :size="14" class="animate-spin" />
        <FileText v-else :size="14" />
        {{ downloading.pdf ? 'PDF 生成中…' : '下载 PDF' }}
      </button>
      <button type="button" role="menuitem" class="flex h-9 w-full items-center gap-2 rounded-[8px] px-2.5 text-left text-sm text-[color:var(--color-ink-soft)] transition-colors hover:bg-[#f4f5f7] disabled:text-[color:var(--color-faint)]" :disabled="downloading.xlsx" @click="choose('xlsx')">
        <LoaderCircle v-if="downloading.xlsx" :size="14" class="animate-spin" />
        <FileSpreadsheet v-else :size="14" />
        {{ downloading.xlsx ? 'XLSX 生成中…' : '下载 XLSX' }}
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