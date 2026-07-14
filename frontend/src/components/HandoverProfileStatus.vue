<template>
  <section class="border border-slate-200 bg-slate-50 p-3">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="flex items-center gap-2">
        <DatabaseZap class="h-4 w-4 text-teal-700" />
        <div><p class="text-sm font-semibold text-slate-900">AI 信息档案</p><p class="text-xs text-slate-500">{{ message }}</p></div>
      </div>
      <button v-if="canGenerate" type="button" class="h-8 bg-teal-600 px-3 text-xs font-semibold text-white disabled:bg-slate-300" :disabled="busy" @click="$emit('generate', profile?.status !== 'not_requested')">
        {{ busy ? '生成中...' : profile?.status === 'not_requested' ? '生成档案' : '重试生成' }}
      </button>
    </div>
  </section>
</template>
<script setup>
import { computed } from 'vue'
import { DatabaseZap } from 'lucide-vue-next'
const props = defineProps({ profile: Object, busy: Boolean })
defineEmits(['generate'])
const canGenerate = computed(() => ['not_requested', 'partial', 'failed'].includes(props.profile?.status))
const message = computed(() => ({ not_requested: '首次进入时按需生成，不改变审核结果。', generating: '正在归并审核证据，请勿重复提交。', ready: `档案 v${props.profile?.generation_no || 1} 已就绪。`, partial: '部分字段缺失或冲突，可继续人工起草。', failed: '生成失败，可重试或跳过 AI。' }[props.profile?.status] || '正在读取档案状态。'))
</script>
