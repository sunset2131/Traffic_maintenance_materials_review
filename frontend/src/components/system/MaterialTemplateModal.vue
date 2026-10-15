<template>
  <AppModal
    :model-value="modelValue"
    width="md"
    layer-class="z-[90]"
    title="下载纳管材料模板"
    subtitle="模板由服务器实际文件提供，按审核域选择对应模板。"
    @update:model-value="close"
  >
    <p v-if="loading" class="flex items-center gap-2 px-1 py-6 text-xs text-slate-500">
      <LoaderCircle :size="14" class="animate-spin text-blue-500" /> 正在加载模板…
    </p>

    <p
      v-else-if="error"
      class="flex items-center justify-between gap-3 rounded-[var(--radius-ctl)] border border-rose-200 bg-rose-50/80 px-3.5 py-3 text-xs text-rose-700"
    >
      <span>{{ error }}</span>
      <button type="button" class="btn h-7 shrink-0 px-2 text-xs" @click="load({ force: true })">重试</button>
    </p>

    <template v-else-if="templates.length">
      <p
        v-if="showContainerHint"
        class="mb-2.5 rounded-[var(--radius-ctl)] border border-amber-200/70 bg-amber-50/70 px-3.5 py-2.5 text-xs leading-5 text-amber-800"
      >
        {{ CONTAINER_TEMPLATE_HINT }}
      </p>
      <ul class="divide-y divide-slate-100/80 overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white/70">
        <li v-for="template in templates" :key="template.id">
          <button
            type="button"
            class="row row-hover w-full text-left"
            :disabled="downloadingId === template.id"
            @click="downloadTemplate(template)"
          >
            <IconChip :icon="FileArchive" :tone="downloadingId === template.id ? 'info' : 'primary'" size="sm" />
            <span class="min-w-0 flex-1">
              <span class="block truncate text-sm font-semibold text-slate-800">{{ template.name }}</span>
              <span class="mt-0.5 block truncate text-xs text-slate-500">{{ template.filename }}</span>
            </span>
            <LoaderCircle v-if="downloadingId === template.id" :size="14" class="shrink-0 animate-spin text-blue-500" />
            <Download v-else :size="15" class="shrink-0 text-slate-300" />
          </button>
        </li>
      </ul>
    </template>

    <p v-else class="rounded-[var(--radius-ctl)] bg-slate-50/70 px-4 py-8 text-center text-sm text-slate-400">
      暂无可下载模板。
    </p>

    <template #footer>
      <button type="button" class="btn" @click="close">关闭</button>
    </template>
  </AppModal>
</template>

<script setup>
import { computed, watch } from 'vue'
import { Download, FileArchive, LoaderCircle } from 'lucide-vue-next'
import AppModal from '../ui/AppModal.vue'
import IconChip from '../ui/IconChip.vue'
import { CONTAINER_TEMPLATE_HINT, hasContainerTemplate, useMaterialTemplates } from '../../composables/useMaterialTemplates'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue', 'notify'])

const { templates, loading, error, downloadingId, load, download } = useMaterialTemplates()

// 只有服务端确实提供容器模板时才提示按域选择，避免没有该类模板的部署出现误导文案。
const showContainerHint = computed(() => hasContainerTemplate(templates.value))

// 每次打开都拉一次，避免服务端调整模板文件后弹窗还停在旧列表上。
watch(() => props.modelValue, (open) => {
  if (open) load({ force: true })
})

async function downloadTemplate(template) {
  const result = await download(template)
  if (result.ok) {
    emit('notify', { title: '模板已开始下载', message: result.filename, tone: 'ok' })
    return
  }
  if (result.message) {
    emit('notify', { title: '模板下载失败', message: result.message, tone: 'bad' })
  }
}

function close() {
  emit('update:modelValue', false)
}
</script>
