<template>
  <section class="work-panel p-4">
    <div class="flex flex-wrap items-center justify-between gap-3"><div><h3 class="section-title">附件</h3><p class="mt-1 text-xs text-slate-500">{{ formatBytes(totalBytes) }} / 20 MB，unscanned 不透明附件允许发送。</p></div><button type="button" class="h-8 border border-slate-300 bg-white px-3 text-xs font-semibold text-slate-700 disabled:text-slate-300" :disabled="disabled || busy" @click="$emit('attach-pdf')"><FileText class="mr-1 inline h-4 w-4" />附加审核 PDF</button></div>
    <label class="mt-3 flex min-h-16 cursor-pointer items-center justify-center border border-dashed border-slate-300 bg-slate-50 px-4 text-sm text-slate-600">
      <span><Paperclip class="mr-1 inline h-4 w-4" />选择人工附件</span><input class="sr-only" type="file" :disabled="disabled || busy" @change="selectFile">
    </label>
    <div v-if="attachments.length" class="mt-3 divide-y divide-slate-100 border border-slate-200">
      <div v-for="item in attachments" :key="item.id" class="flex items-center justify-between gap-3 px-3 py-2">
        <div class="min-w-0"><a :href="`/api/handover-email-drafts/${draftId}/attachments/${item.id}/preview`" target="_blank" class="block truncate text-sm font-medium text-slate-800 hover:text-teal-700">{{ item.filename }}</a><p class="mt-1 text-xs text-slate-500">{{ formatBytes(item.size_bytes) }} · {{ item.sha256.slice(0, 12) }} · <span :class="item.scan_status === 'scanned' ? 'text-teal-700' : 'text-amber-700'">{{ item.scan_status }}</span></p></div>
        <button type="button" class="icon-button" title="移除附件" :disabled="disabled || busy" @click="$emit('remove', item.id)"><Trash2 /></button>
      </div>
    </div>
  </section>
</template>
<script setup>
import { FileText, Paperclip, Trash2 } from 'lucide-vue-next'
defineProps({ draftId: Number, attachments: { type: Array, default: () => [] }, totalBytes: Number, disabled: Boolean, busy: Boolean })
const emit = defineEmits(['upload', 'attach-pdf', 'remove'])
const formatBytes = value => value >= 1048576 ? `${(value / 1048576).toFixed(1)} MB` : `${(value / 1024).toFixed(1)} KB`
function selectFile(event) { const file = event.target.files[0]; if (file) emit('upload', file); event.target.value = '' }
</script>
<style scoped>.icon-button{display:flex;height:2rem;width:2rem;align-items:center;justify-content:center;border:1px solid #cbd5e1;background:white;color:#475569}.icon-button :deep(svg){height:1rem;width:1rem}</style>
