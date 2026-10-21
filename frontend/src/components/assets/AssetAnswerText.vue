<template>
  <p class="whitespace-pre-line break-words text-sm leading-6 text-slate-700">{{ displayed }}<span v-if="typing" class="ml-0.5 animate-pulse text-blue-500" aria-hidden="true">▍</span></p>
  <button v-if="typing" type="button" class="mt-1 text-xs text-slate-400 hover:text-blue-600" @click="finish">显示完整回答</button>
</template>

<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps({ text: { type: String, default: '' }, active: Boolean, status: String, animate: Boolean })
const displayed = ref(props.text)
const typing = ref(false)
let timer = null
function finish() {
  clearInterval(timer)
  timer = null
  typing.value = false
  displayed.value = props.text
}
watch([() => props.text, () => props.active, () => props.status], ([text, active, status], previous) => {
  finish()
  if (!text || active || !(previous?.[1] || (!previous?.length && props.animate)) || !['succeeded', 'needs_clarification'].includes(status) || globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
  displayed.value = ''
  typing.value = true
  const characters = Array.from(text)
  const chunk = Math.max(2, Math.ceil(characters.length / 60))
  let position = 0
  timer = setInterval(() => {
    position += chunk
    displayed.value = characters.slice(0, position).join('')
    if (position >= characters.length) finish()
  }, 25)
}, { immediate: true })
onBeforeUnmount(() => clearInterval(timer))
</script>
