<template>
  <AppCard body-class="p-0">
    <template #header>
      <div class="min-w-0">
        <h2 class="label">原始数据</h2>
        <p class="mt-0.5 text-xs text-[color:var(--color-muted)]">查看本轮审核的原始与合并报告</p>
      </div>
    </template>
    <template #actions>
      <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-[color:var(--color-hair-strong)]">
        <button
          v-for="option in modes"
          :key="option.value"
          type="button"
          class="h-8 px-3 text-xs font-semibold transition-colors"
          :class="mode === option.value ? 'bg-[color:var(--color-ink)] text-white' : 'bg-white text-[color:var(--color-muted)] hover:bg-[#f4f5f7]'"
          @click="mode = option.value"
        >
          {{ option.label }}
        </button>
      </div>
      <button type="button" class="btn h-8 px-2.5 text-xs" @click="copy"><Copy :size="13" /> 复制</button>
      <button type="button" class="btn h-8 px-2.5 text-xs" @click="download"><Download :size="13" /> 下载</button>
    </template>

    <div class="p-5">
      <div v-if="loading" class="loading-pulse h-64 rounded-[var(--radius-ctl)] bg-[#f1f3f6]" />
      <p v-else-if="!payload" class="rounded-[var(--radius-ctl)] bg-[#f8f9fb] px-4 py-10 text-center text-sm text-[color:var(--color-muted)]">暂无原始 JSON。</p>
      <pre v-else class="max-h-[680px] overflow-auto rounded-[var(--radius-ctl)] bg-[#171a1f] p-4 text-xs leading-5 text-[#c9d3de]">{{ text }}</pre>
    </div>
  </AppCard>
</template>

<script setup>
import { computed, ref } from 'vue'
import { Copy, Download } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'

const props = defineProps({
  payload: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})

const modes = [
  { label: 'raw', value: 'raw' },
  { label: 'merged', value: 'merged' },
]
const mode = ref('raw')

const text = computed(() => {
  if (!props.payload) return ''
  const data = mode.value === 'raw' ? props.payload.raw_report : props.payload.merged_report
  return JSON.stringify(data || {}, null, 2)
})

function copy() {
  if (!text.value) return
  navigator.clipboard?.writeText(text.value).catch(() => {})
}

function download() {
  if (!text.value) return
  const blob = new Blob([text.value], { type: 'application/json;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `review-run-${props.payload?.run_id ?? 'report'}-${mode.value}.json`
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}
</script>