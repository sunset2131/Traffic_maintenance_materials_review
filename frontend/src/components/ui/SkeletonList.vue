<template>
  <div class="space-y-2 p-4" aria-hidden="true">
    <div
      v-for="n in rows"
      :key="n"
      class="loading-pulse rounded-[var(--radius-ctl)] bg-[#f1f3f6]"
      :style="{ height }"
    />
  </div>
</template>

<script setup>
defineProps({
  rows: { type: Number, default: 4 },
  height: { type: String, default: '3rem' },
})
</script>
