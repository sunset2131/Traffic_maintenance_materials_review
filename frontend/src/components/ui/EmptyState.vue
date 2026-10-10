<template>
  <div class="flex flex-col items-center justify-center gap-3 rounded-[var(--radius-card)] border border-dashed border-[color:var(--color-hair-strong)] bg-white/60 px-6 py-10 text-center">
    <IconChip :icon="icon" tone="neutral" size="lg" />
    <div>
      <p class="text-sm font-semibold text-[color:var(--color-ink)]">{{ title }}</p>
      <p v-if="hint" class="mx-auto mt-1 max-w-md text-xs leading-5 text-[color:var(--color-muted)]">{{ hint }}</p>
    </div>
    <slot />
  </div>
</template>

<script setup>
import IconChip from './IconChip.vue'

defineProps({
  icon: { type: [Object, Function], default: null },
  title: { type: String, default: '暂无数据' },
  hint: { type: String, default: '' },
})
</script>