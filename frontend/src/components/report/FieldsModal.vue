<template>
  <AppModal :model-value="open" width="md" title="检查项证据与提取字段" :subtitle="subtitle" @update:model-value="close">
    <div v-if="!entries.length" class="rounded-[var(--radius-ctl)] bg-slate-50/70 px-4 py-10 text-center text-sm text-slate-400">
      该检查项没有提取到明确字段。
    </div>
    <ul v-else class="overflow-hidden rounded-xl border border-slate-200/80 bg-white/70 divide-y divide-slate-100">
      <li v-for="field in entries" :key="field.name" class="px-4 py-3 hover:bg-slate-50/50 transition-colors">
        <div class="flex items-center justify-between gap-3">
          <span class="min-w-0 break-words text-sm font-semibold text-slate-800">{{ field.name }}</span>
          <span
            class="shrink-0 text-xs font-semibold px-2 py-0.5 rounded-full"
            :class="field.found ? 'bg-emerald-50 text-emerald-700 border border-emerald-200/60' : 'bg-rose-50 text-rose-700 border border-rose-200/60'"
          >
            {{ field.found ? '已命中' : '缺失' }}
          </span>
        </div>
        <p v-if="field.found" class="mt-1 break-words text-xs leading-5 text-slate-500">
          <span class="font-medium text-slate-700">提取值：</span>{{ field.value }}
        </p>
      </li>
    </ul>
  </AppModal>
</template>

<script setup>
import { computed } from 'vue'
import AppModal from '../ui/AppModal.vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  item: { type: Object, default: null },
})

const emit = defineEmits(['close'])

const subtitle = computed(() => props.item?.item_name || '未命名检查项')

const entries = computed(() => {
  const fields = props.item?.fields || {}
  if (!fields || typeof fields !== 'object' || Array.isArray(fields)) return []
  return Object.entries(fields).map(([name, raw]) => {
    const entry = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : { found: Boolean(raw), value: raw }
    const text = (value) => (value === undefined || value === null ? '—' : String(value).trim() || '—')
    return { name: text(name), found: entry.found === true, value: text(entry.value) }
  })
})

function close() {
  emit('close')
}
</script>
