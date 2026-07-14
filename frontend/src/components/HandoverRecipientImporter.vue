<template>
  <section class="work-panel p-4">
    <div class="flex flex-wrap items-center justify-between gap-3"><div><h3 class="section-title">XLSX 全量导入</h3><p class="mt-1 text-xs text-slate-500">应用后 Excel 将原子替换当前全部收件人和抄送人。</p></div><button type="button" class="h-8 border border-slate-300 bg-white px-3 text-xs font-semibold text-slate-700" @click="$emit('download-template')">下载模板</button></div>
    <label class="mt-3 flex min-h-20 cursor-pointer items-center justify-center border border-dashed border-slate-300 bg-slate-50 px-4 text-sm text-slate-600">
      <span>{{ file?.name || '选择 .xlsx 文件预览' }}</span><input class="sr-only" type="file" accept=".xlsx" :disabled="disabled" @change="file = $event.target.files[0]">
    </label>
    <button type="button" class="mt-2 h-9 w-full border border-slate-300 bg-white text-sm font-semibold text-slate-700 disabled:text-slate-300" :disabled="disabled || !file || busy" @click="$emit('preview', file)">解析预览</button>
    <div v-if="preview" class="mt-3 border border-slate-200 p-3 text-xs">
      <div class="grid gap-2 sm:grid-cols-3"><p>新增 {{ preview.diff?.added?.length || 0 }}</p><p>删除 {{ preview.diff?.removed?.length || 0 }}</p><p>类型变化 {{ preview.diff?.type_changed?.length || 0 }}</p></div>
      <div v-if="preview.errors?.length" class="mt-3 bg-red-50 p-2 text-red-700"><p v-for="error in preview.errors" :key="`${error.row}-${error.reason}`">第 {{ error.row }} 行：{{ error.reason }}（{{ error.values?.join(' / ') }}）</p></div>
      <div v-if="preview.warnings?.length" class="mt-3 bg-amber-50 p-2 text-amber-700"><p v-for="warning in preview.warnings" :key="warning.email">{{ warning.message }}</p></div>
      <button v-if="preview.can_apply" type="button" class="mt-3 h-9 w-full bg-teal-600 text-sm font-semibold text-white disabled:bg-slate-300" :disabled="busy" @click="$emit('apply', preview.preview_token)">确认替换全部名单</button>
    </div>
  </section>
</template>
<script setup>
import { ref } from 'vue'
defineProps({ preview: Object, disabled: Boolean, busy: Boolean })
defineEmits(['preview', 'apply', 'download-template'])
const file = ref(null)
</script>
