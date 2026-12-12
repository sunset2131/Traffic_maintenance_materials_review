<template>
  <div class="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 p-6 text-center" role="status" aria-live="polite" aria-atomic="true">
    <LoaderCircle class="text-blue-600 motion-safe:animate-spin" :size="22" aria-hidden="true" />
    <span class="text-sm text-slate-500">{{ label }}</span>
  </div>
</template>

<script setup>
import { LoaderCircle } from 'lucide-vue-next'

defineProps({ label: { type: String, required: true } })
</script>
