<template>
  <div class="bg-slate-50/60 px-5 py-5">
    <p v-if="restricted" class="py-8 text-center text-sm text-slate-500">当前已启用材料脱敏，拓扑原图不可预览。</p>
    <p v-else-if="entries.length === 0" class="py-8 text-center text-sm text-slate-500">该范围暂无可预览的系统拓扑图。</p>
    <div v-else class="flex flex-col gap-4">
      <figure v-for="entry in entries" :key="`${entry.source_run_id}:${entry.id}`" class="rounded-xl border border-slate-200 bg-white p-3">
        <figcaption v-if="entry.source_review_domain || entry.source_run_id" class="mb-2 text-xs text-slate-500">
          {{ [entry.source_review_domain && reviewDomainLabel(entry.source_review_domain), entry.source_run_id && sourceRound(entry.source_run_id)].filter(Boolean).join(' · ') }}
        </figcaption>
        <button
          v-if="entry.url"
          type="button"
          class="flex w-full cursor-zoom-in justify-center rounded-lg bg-slate-50 focus-visible:outline-2 focus-visible:outline-blue-500"
          aria-label="放大系统拓扑图"
          @click="openImage(entry)"
        >
          <img :src="entry.url" alt="系统拓扑图" class="max-h-[440px] max-w-full object-contain" />
        </button>
        <p v-else-if="entry.error" class="py-5 text-center text-sm text-rose-700">{{ entry.error }}</p>
        <p v-else class="py-5 text-center text-sm text-slate-500" role="status">正在读取拓扑图…</p>
      </figure>
    </div>
    <dialog
      ref="dialog"
      aria-label="系统拓扑图放大预览"
      class="m-auto max-h-[94vh] max-w-[96vw] overflow-hidden rounded-xl border border-slate-200 bg-white p-0 shadow-xl backdrop:bg-slate-950/60"
      @click.self="closeImage"
      @close="selected = null"
    >
      <div v-if="selected">
        <div class="flex items-center justify-between gap-6 border-b border-slate-200 px-4 py-2">
          <h3 class="text-sm font-semibold text-slate-800">系统拓扑图</h3>
          <button type="button" class="btn btn-ghost h-8 w-8 p-0" aria-label="关闭拓扑图" @click="closeImage">
            <X :size="18" />
          </button>
        </div>
        <div class="max-h-[82vh] max-w-[94vw] overflow-auto p-3">
          <img :src="selected.url" alt="系统拓扑图放大预览" class="max-w-none object-contain" />
        </div>
      </div>
    </dialog>
  </div>
</template>

<script setup>
import { ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { fetchTopologyImage } from '../../api'
import { readBlobError, reviewDomainLabel } from '../../lib/format'

const props = defineProps({
  systemId: { type: [Number, String], default: null },
  images: { type: Array, required: true },
  restricted: { type: Boolean, default: false },
  sourceRound: { type: Function, required: true },
})

const entries = ref([])
const dialog = ref(null)
const selected = ref(null)

function openImage(entry) {
  selected.value = entry
  dialog.value?.showModal()
}

function closeImage() {
  dialog.value?.close()
  selected.value = null
}

watch(() => [props.systemId, props.images, props.restricted], async ([systemId, images, restricted], _, onCleanup) => {
  closeImage()
  entries.value = restricted || !systemId ? [] : images.map(image => ({ ...image, url: '', error: '' }))
  const controller = new AbortController()
  const urls = []
  onCleanup(() => {
    controller.abort()
    urls.forEach(url => URL.revokeObjectURL(url))
  })
  for (const entry of entries.value) {
    try {
      const blob = await fetchTopologyImage(systemId, entry.source_run_id, entry.id, controller.signal)
      if (controller.signal.aborted) return
      entry.url = URL.createObjectURL(blob)
      urls.push(entry.url)
    } catch (error) {
      if (controller.signal.aborted) return
      entry.error = await readBlobError(error, '无法读取拓扑图。')
    }
  }
}, { immediate: true })
</script>
