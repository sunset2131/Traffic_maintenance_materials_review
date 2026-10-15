<template>
  <AppModal
    :model-value="modelValue"
    width="lg"
    title="投递前确认材料"
    subtitle="以下三项与材料模板保持一致，审核才能正确识别材料目录和三张标准表。"
    @update:model-value="close"
  >
    <ul class="flex flex-col gap-2.5">
      <li
        v-for="(item, index) in items"
        :key="item.title"
        class="flex gap-3 rounded-[var(--radius-ctl)] border border-slate-200/70 bg-slate-50/50 px-3.5 py-3"
      >
        <span class="num mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-blue-500/10 text-[0.7rem] font-semibold text-blue-600">
          {{ index + 1 }}
        </span>
        <div class="min-w-0">
          <p class="text-sm font-semibold text-slate-800">{{ item.title }}</p>
          <p class="mt-0.5 text-xs leading-5 text-slate-500">{{ item.detail }}</p>
        </div>
      </li>
    </ul>

    <p class="mt-3 rounded-[var(--radius-ctl)] border border-slate-200/70 bg-white/60 px-3.5 py-2.5 text-xs leading-5 text-slate-500">
      三项都确认无误后再选择 ZIP 投递。上传过程中可以随时取消，材料整理好之后重新投递即可。
    </p>

    <!-- 从官方模板开始填写，目录名与文件名就不需要再改。 -->
    <div class="mt-3 rounded-[var(--radius-ctl)] border border-slate-200/70 bg-slate-50/50 px-3.5 py-3">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="min-w-0">
          <p class="text-sm font-semibold text-slate-800">还没有模板？</p>
          <p class="mt-0.5 text-xs leading-5 text-slate-500">直接下载对应域的纳管材料模板，按默认目录和文件名填写最省事。</p>
        </div>
        <button type="button" class="btn h-8 shrink-0 px-3 text-xs" @click="toggleTemplates">
          <Download :size="14" />
          {{ templatesOpen ? '收起模板' : '下载材料模板' }}
        </button>
      </div>

      <p v-if="templatesOpen && templatesLoading" class="mt-2.5 flex items-center gap-2 text-xs text-slate-500">
        <LoaderCircle :size="13" class="animate-spin text-blue-500" /> 正在加载模板…
      </p>
      <p v-else-if="templatesOpen && templateError" class="mt-2.5 flex items-center justify-between gap-2 text-xs text-rose-600">
        <span>{{ templateError }}</span>
        <button type="button" class="btn h-7 px-2 text-xs" @click="reloadTemplates">重试</button>
      </p>
      <ul
        v-else-if="templatesOpen && templates.length"
        class="mt-2.5 divide-y divide-slate-100/80 overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/70 bg-white/70"
      >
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
      <p v-else-if="templatesOpen" class="mt-2.5 text-xs text-slate-500">暂无可下载模板。</p>
    </div>

    <template #footer>
      <button type="button" class="btn" @click="close">再检查一下</button>
      <button type="button" class="btn btn-primary" @click="$emit('confirm')">确认无误，去上传</button>
    </template>
  </AppModal>
</template>

<script setup>
import { ref, watch } from 'vue'
import { Download, FileArchive, LoaderCircle } from 'lucide-vue-next'
import AppModal from '../ui/AppModal.vue'
import IconChip from '../ui/IconChip.vue'
import { useMaterialTemplates } from '../../composables/useMaterialTemplates'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue', 'confirm', 'notify'])

const templatesOpen = ref(false)
const {
  templates,
  loading: templatesLoading,
  error: templateError,
  downloadingId,
  load: loadTemplates,
  download: downloadTemplateFile,
} = useMaterialTemplates()

// 每次重新打开都先收起模板列表，保持确认弹窗本身的简洁。
watch(() => props.modelValue, (open) => {
  if (open) templatesOpen.value = false
})

async function toggleTemplates() {
  templatesOpen.value = !templatesOpen.value
  if (templatesOpen.value) await loadTemplates()
}

function reloadTemplates() {
  loadTemplates({ force: true })
}

async function downloadTemplate(template) {
  const result = await downloadTemplateFile(template)
  if (result.ok) {
    emit('notify', { title: '模板已开始下载', message: result.filename, tone: 'ok' })
    return
  }
  if (result.message) {
    emit('notify', { title: '模板下载失败', message: result.message, tone: 'bad' })
  }
}

// 与材料模板对齐的三项自检要求；不一致会直接影响目录识别与标准表解析。
const items = [
  {
    title: '材料目录名称未改动',
    detail: '压缩包解压后的目录名（1.统一服务台 ... 10.后台账号管理）与模板保持一致，没有改名，也没有加日期、版本号等后缀。',
  },
  {
    title: '资产表、接口表、K8s 清单（选填）已填写完成',
    detail: '按模板填写完整，非必要不要留空表或空白行列，否则容易被判定为材料缺失。',
  },
  {
    title: '文件保留默认文件名',
    detail: '各表沿用模板给定的默认文件名，不要重命名、另存或加“（1）”这类副本后缀。',
  },
]

function close() {
  emit('update:modelValue', false)
}
</script>
