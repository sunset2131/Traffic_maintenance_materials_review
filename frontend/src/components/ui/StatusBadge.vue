<template>
  <span :class="['badge inline-flex items-center gap-1.5', fixed ? 'w-[4.85rem] justify-center px-0' : '', toneClass(tone)]">
    <component :is="icon" v-if="icon" :size="12" :stroke-width="2.4" :class="spin && 'animate-spin'" />
    <span>{{ text }}</span>
  </span>
</template>

<script setup>
import { computed } from 'vue'
import { CircleAlert, CircleCheck, CircleX, Clock3, LoaderCircle } from 'lucide-vue-next'
import { levelMeta, priorityMeta, statusMeta, toneClass } from '../../lib/format'

const props = defineProps({
  status: { type: String, default: '' },
  kind: { type: String, default: '' }, // level | priority
  value: { type: String, default: '' },
  fixed: { type: Boolean, default: false },
})

const meta = computed(() => {
  if (props.kind === 'level') return levelMeta(props.value)
  if (props.kind === 'priority') return priorityMeta(props.value)
  return statusMeta(props.value || props.status)
})

const tone = computed(() => meta.value.tone)
const text = computed(() => meta.value.text)

const icon = computed(() => {
  const key = props.value || props.status
  if (key === 'passed' || key === 'succeeded') return CircleCheck
  if (key === 'failed') return CircleX
  if (key === 'needs_review') return CircleAlert
  if (key === 'running' || key === 'reviewing') return LoaderCircle
  if (key === 'queued') return Clock3
  return null
})

const spin = computed(() => ['running', 'reviewing'].includes(props.value || props.status))
</script>
