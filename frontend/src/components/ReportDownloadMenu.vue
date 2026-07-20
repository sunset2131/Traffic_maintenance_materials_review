<template>
  <div ref="rootRef" class="relative" @keydown.esc.prevent.stop="closeMenu">
    <button
      type="button"
      class="flex h-9 items-center gap-2 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:text-slate-400"
      :disabled="disabled"
      aria-haspopup="menu"
      :aria-expanded="menuOpen"
      @click="toggleMenu"
    >
      <Download class="h-4 w-4" />
      <span>下载报告</span>
      <ChevronDown :class="['h-4 w-4 transition', menuOpen ? 'rotate-180' : '']" />
    </button>

    <div
      v-if="menuOpen"
      class="absolute right-0 z-30 mt-1 w-44 border border-slate-200 bg-white p-1 shadow-lg"
      role="menu"
      aria-label="报告格式"
    >
      <button
        ref="firstItemRef"
        type="button"
        role="menuitem"
        class="flex h-10 w-full items-center gap-2 px-3 text-left text-sm text-slate-700 transition hover:bg-slate-100 disabled:text-slate-400"
        :disabled="isDownloading('pdf')"
        @click="selectFormat('pdf')"
      >
        <LoaderCircle v-if="isDownloading('pdf')" class="h-4 w-4 animate-spin" />
        <FileText v-else class="h-4 w-4" />
        <span>{{ isDownloading('pdf') ? 'PDF 下载中...' : '下载 PDF' }}</span>
      </button>
      <button
        type="button"
        role="menuitem"
        class="flex h-10 w-full items-center gap-2 px-3 text-left text-sm text-slate-700 transition hover:bg-slate-100 disabled:text-slate-400"
        :disabled="isDownloading('xlsx')"
        @click="selectFormat('xlsx')"
      >
        <LoaderCircle v-if="isDownloading('xlsx')" class="h-4 w-4 animate-spin" />
        <FileSpreadsheet v-else class="h-4 w-4" />
        <span>{{ isDownloading('xlsx') ? 'XLSX 下载中...' : '下载 XLSX' }}</span>
      </button>
    </div>
  </div>
</template>

<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChevronDown, Download, FileSpreadsheet, FileText, LoaderCircle } from 'lucide-vue-next'

const props = defineProps({
  disabled: {
    type: Boolean,
    default: false,
  },
  downloadingFormats: {
    type: Object,
    default: () => ({ pdf: false, xlsx: false }),
  },
  contextKey: {
    type: [String, Number],
    default: '',
  },
})

const emit = defineEmits(['download'])
const rootRef = ref(null)
const firstItemRef = ref(null)
const menuOpen = ref(false)

function isDownloading(format) {
  return props.downloadingFormats?.[format] === true
}

async function toggleMenu() {
  if (props.disabled) return
  menuOpen.value = !menuOpen.value
  if (menuOpen.value) {
    await nextTick()
    firstItemRef.value?.focus()
  }
}

function closeMenu() {
  menuOpen.value = false
}

function selectFormat(format) {
  if (isDownloading(format)) return
  closeMenu()
  emit('download', format)
}

function handlePointerDown(event) {
  if (!rootRef.value?.contains(event.target)) closeMenu()
}

watch(() => [props.disabled, props.contextKey], closeMenu)

onMounted(() => document.addEventListener('pointerdown', handlePointerDown))
onBeforeUnmount(() => document.removeEventListener('pointerdown', handlePointerDown))
</script>
