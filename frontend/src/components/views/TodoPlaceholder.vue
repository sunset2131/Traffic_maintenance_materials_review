<template>
  <div class="card flex flex-col items-center justify-center gap-3 px-6 py-16 text-center">
    <span class="chip h-12 w-12 bg-[color:var(--color-primary-soft)] text-[color:var(--color-primary)]">
      <component :is="icon" :size="22" />
    </span>
    <p class="text-base font-semibold text-[color:var(--color-ink)]">{{ title }} · 待实现</p>
    <p class="max-w-md text-sm leading-6 text-[color:var(--color-muted)]">{{ hint }}</p>
  </div>
</template>

<script setup>
defineProps({
  title: { type: String, required: true },
  hint: { type: String, default: '该功能尚在建设中，敬请期待。' },
  icon: { type: [Object, Function], default: null },
})
</script>
