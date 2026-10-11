<template>
  <AppModal :model-value="open" width="md" title="证据" :subtitle="subtitle" @update:model-value="close">
    <div v-if="!entries.length" class="rounded-[var(--radius-ctl)] bg-[#f8f9fb] px-4 py-10 text-center text-sm text-[color:var(--color-muted)]">
      该检查项没有提取到字段。
    </div>
    <ul v-else class="divide-hair overflow-hidden rounded-[var(--radius-ctl)] border border-[color:var(--color-hair)]">
      <li v-for="field in entries" :key="field.name" class="px-3.5 py-3">
        <div class="flex items-center justify-between gap-3">
          <span class="min-w-0 break-words text-sm font-semibold text-[color:var(--color-ink-soft)]">{{ field.name }}</span>
          <span class="shrink-0 text-xs font-semibold" :class="field.found ? 'text-[color:var(--color-ok)]' : 'text-[color:var(--color-bad)]'">
            {{ field.found ? '已发现' : '未发现' }}
          </span>
        </div>
        <p v-if="field.found" class="mt-1 break-words text-xs leading-5 text-[color:var(--color-muted)]">
          <span class="font-medium text-[color:var(--color-ink-soft)]">值：</span>{{ field.value }}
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
