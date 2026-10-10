<template>
  <section class="card flex flex-col">
    <header
      v-if="title || $slots.header || $slots.actions"
      class="flex flex-wrap items-start justify-between gap-3 border-b border-[color:var(--color-hair)] px-5 py-3.5"
    >
      <slot name="header">
        <div class="min-w-0">
          <h2 class="label">{{ title }}</h2>
          <p v-if="subtitle" class="mt-0.5 text-xs text-[color:var(--color-muted)]">{{ subtitle }}</p>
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