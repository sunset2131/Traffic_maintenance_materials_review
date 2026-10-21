<template>
  <section v-if="events.length" class="mt-3 overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/70 bg-slate-50/60">
    <button type="button" class="flex w-full items-center gap-2 px-3 py-2 text-left text-xs text-slate-500" :aria-expanded="expanded" @click="expanded = !expanded">
      <LoaderCircle v-if="active" :size="13" class="animate-spin text-blue-500" />
      <ChevronDown v-else :size="13" :class="expanded ? '' : '-rotate-90'" />
      <span>{{ active ? '查询过程' : '处理记录 · 查看查询过程' }}</span>
      <span class="ml-auto tabular-nums">{{ elapsedText }}</span>
    </button>
    <div v-if="expanded" ref="viewport" class="max-h-36 overflow-y-auto border-t border-slate-100 px-3 py-2" role="log" aria-label="查询过程" aria-live="polite" @scroll="onScroll">
      <ol class="space-y-1.5 text-xs leading-5 text-slate-500">
        <li v-for="event in events" :key="event.seq" class="flex gap-2">
          <span class="shrink-0 tabular-nums text-slate-400">{{ (event.elapsed_ms / 1000).toFixed(1) }}s</span>
          <span class="whitespace-pre-line break-words">{{ event.message }}</span>
        </li>
      </ol>
      <p class="mt-2 text-[0.65rem] text-slate-400">仅展示实际处理步骤，不是模型内部思考。</p>
    </div>
  </section>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { ChevronDown, LoaderCircle } from 'lucide-vue-next'

const props = defineProps({ progress: { type: Object, default: null }, active: Boolean })
const events = computed(() => props.progress?.events || [])
const elapsedText = computed(() => `${((props.progress?.elapsed_ms || 0) / 1000).toFixed(1)}s`)
const expanded = ref(props.active)
const viewport = ref(null)
let follow = true
function onScroll() {
  const element = viewport.value
  if (element) follow = element.scrollHeight - element.scrollTop - element.clientHeight < 32
}
watch(() => props.active, (active) => { expanded.value = active; follow = true })
watch([() => events.value.length, expanded], async () => {
  if (!expanded.value || !follow) return
  await nextTick()
  const element = viewport.value
  if (element) element.scrollTop = element.scrollHeight
})
</script>
