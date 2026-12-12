<template>
  <div v-if="failure" class="m-4 rounded-lg bg-amber-50 p-4 text-sm text-amber-950" role="alert">
    <p>{{ failure }}</p>
    <button type="button" class="btn btn-soft mt-3 text-xs" @click="boot">重试打开阅读器</button>
  </div>
  <ReadingLoading v-else-if="!Reader" label="正在打开正文阅读器…" />
  <component :is="Reader" v-else :run-id="runId" :item-id="itemId" :row="row" @preview="emit('preview')" />
</template>

<script setup>
import { onBeforeUnmount, ref, shallowRef } from 'vue'
import ReadingLoading from './ReadingLoading.vue'

defineProps({ runId: [Number, String], itemId: [Number, String], row: Object })
const emit = defineEmits(['preview'])
// 阅读器按需加载：首次点开时给出与原生预览一致的等待提示；加载失败可原地重试。
const Reader = shallowRef(null)
const failure = ref('')
let attempt = 0

async function boot() {
  failure.value = ''
  const current = ++attempt
  try {
    const module = await import('./EvidenceMarkdown.vue')
    if (current === attempt) Reader.value = module.default
  } catch {
    if (current === attempt) failure.value = '正文阅读器加载失败，请检查网络后重试。'
  }
}
boot()
onBeforeUnmount(() => { attempt += 1 })
</script>
