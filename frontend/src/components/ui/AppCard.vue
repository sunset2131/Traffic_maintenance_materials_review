<template>
  <section class="card flex flex-col overflow-hidden">
    <header
      v-if="title || $slots.header || $slots.actions"
      class="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200/60 bg-white/40 px-4 py-3 sm:px-5 sm:py-3.5"
    >
      <slot name="header">
        <div class="min-w-0">
          <h2 class="label text-slate-800">{{ title }}</h2>
          <p v-if="subtitle" class="mt-0.5 text-xs text-slate-500">{{ subtitle }}</p>
        </div>
      </slot>
      <div v-if="$slots.actions" class="flex flex-wrap items-center gap-2">
        <slot name="actions" />
      </div>
    </header>
    <div :class="bodyClass">
      <slot />
    </div>
  </section>
</template>

<script setup>
const props = defineProps({
  title: { type: String, default: '' },
  subtitle: { type: String, default: '' },
  bodyClass: { type: String, default: 'p-5' },
})
</script>