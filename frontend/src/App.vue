<template>
  <main class="min-h-screen">
    <div class="mx-auto flex w-full max-w-[1440px] flex-col gap-5 px-4 py-5 lg:px-6">
      <header class="motion-enter flex flex-col gap-4 border-b border-slate-200 pb-5 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <p class="text-xs font-semibold uppercase tracking-[0.22em] text-teal-700">AI handover review</p>
          <h1 class="mt-2 text-2xl font-semibold text-slate-950 sm:text-3xl">交维材料 AI 审核工作台</h1>
          <p class="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
            当前阶段聚焦自动化评分与完整性预审，后续可在同一工作台扩展复核、整改跟踪、通知和知识库归档。
          </p>
        </div>
        <div class="flex flex-wrap gap-2 text-xs text-slate-600">
          <span class="status-pill bg-emerald-50 text-emerald-700">MVP 第一阶段</span>
          <span class="status-pill bg-sky-50 text-sky-700">BM/S 域识别</span>
          <span class="status-pill bg-amber-50 text-amber-700">100 分制评分</span>
        </div>
      </header>

      <div class="grid gap-5 lg:grid-cols-[280px_minmax(0,1fr)]">
        <aside class="motion-enter work-panel h-fit p-4">
          <div class="flex items-center justify-between">
            <h2 class="section-title">功能空间</h2>
            <span class="text-xs font-medium text-slate-400">Roadmap</span>
          </div>
          <nav class="mt-4 flex flex-col gap-2">
            <button
              v-for="item in featureSlots"
              :key="item.name"
              type="button"
              :class="[
                'group flex min-h-14 items-start gap-3 border px-3 py-3 text-left transition',
                item.active
                  ? 'border-teal-200 bg-teal-50 text-teal-950'
                  : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50'
              ]"
            >
              <span
                :class="[
                  'mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded text-xs font-bold',
                  item.active ? 'bg-teal-600 text-white' : 'bg-slate-100 text-slate-500'
                ]"
              >
                {{ item.code }}
              </span>
              <span class="min-w-0">
                <span class="block text-sm font-semibold">{{ item.name }}</span>
                <span class="mt-1 block text-xs leading-5 text-slate-500">{{ item.desc }}</span>
              </span>
            </button>
          </nav>
        </aside>

        <section class="flex min-w-0 flex-col gap-5">
          <UploadZone
            class="motion-enter"
            :loading="loading"
            :error-message="errorMessage"
            @submit-file="handleUpload"
          />

          <ReviewResult
            class="motion-enter"
            :result="pipelineResult"
            :loading="loading"
            :file-name="currentFileName"
          />
        </section>
      </div>
    </div>
  </main>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { animate, stagger } from 'motion'
import UploadZone from './components/UploadZone.vue'
import ReviewResult from './components/ReviewResult.vue'
import { uploadPipelineZip } from './api'

const loading = ref(false)
const errorMessage = ref('')
const pipelineResult = ref(null)
const currentFileName = ref('')

const featureSlots = [
  {
    code: '01',
    name: '自动化评分与完整性预审',
    desc: '上传 ZIP 后生成 summary、score、扣分原因和整改建议。',
    active: true,
  },
  {
    code: '02',
    name: '交维文档复核',
    desc: '预留人工复核、差异标注和二次确认入口。',
  },
  {
    code: '03',
    name: '整改清单跟踪',
    desc: '承接 suggestions，后续形成责任人、状态和期限。',
  },
  {
    code: '04',
    name: '完成通知与状态更新',
    desc: '后续对接邮件通知和交维状态流转。',
  },
  {
    code: '05',
    name: 'FAQ 知识库归档',
    desc: '低优先级沉淀常见问题、材料口径和历史经验。',
  },
]

async function handleUpload(file) {
  loading.value = true
  errorMessage.value = ''
  pipelineResult.value = null
  currentFileName.value = file.name

  try {
    pipelineResult.value = await uploadPipelineZip(file)
  } catch (error) {
    const detail = error?.response?.data?.detail
    errorMessage.value = typeof detail === 'string'
      ? detail
      : detail?.detail || error.message || '上传或审核失败，请稍后重试。'
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  animate('.motion-enter', { opacity: [0, 1], y: [10, 0] }, { duration: 0.45, delay: stagger(0.08) })
})
</script>
