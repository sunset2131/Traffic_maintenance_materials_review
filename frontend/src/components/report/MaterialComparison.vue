<template>
  <section class="min-h-0 flex-1 overflow-auto bg-white" aria-label="复审材料对比" :aria-busy="loading">
    <p v-if="loading" class="p-6 text-sm text-slate-500" role="status">正在核对复审与基准材料…</p>
    <div v-else-if="failure" class="m-4 rounded-lg bg-amber-50 p-4 text-sm text-amber-950" role="alert">
      <p>{{ failure }}</p>
      <button v-if="retry" type="button" class="btn btn-soft mt-3 text-xs" :disabled="wait > 0" @click="load">
        {{ wait > 0 ? wait + ' 秒后可重试' : '重试对比' }}
      </button>
    </div>
    <template v-else-if="result">
      <div class="border-b border-slate-200 px-4 py-4">
        <p class="font-semibold text-slate-900">{{ messages[result.status] }}</p>
        <p class="mt-2 text-xs leading-5 text-slate-600">
          本轮为第 {{ result.current_run_no }} 轮，复审基准为第 {{ result.base_run_no }} 轮。
          <template v-if="result.previous_run_no">基准材料来自第 {{ result.previous_run_no }} 轮。</template>
          {{ notes[result.status] }}
        </p>
        <template v-if="result.before">
          <div class="mt-3 flex flex-wrap gap-2">
            <button type="button" class="btn btn-soft text-xs" @click="download('before', result.previous_run_no)">下载基准 Markdown</button>
            <button type="button" class="btn btn-soft text-xs" @click="download('after', result.current_run_no)">下载本轮 Markdown</button>
          </div>
          <p class="mt-3 text-xs leading-5 text-slate-500">仅比较生成的 Markdown。请结合原件核对图表、签章和整改情况。</p>
          <p v-if="result.before.warnings.length || result.after.warnings.length" class="mt-1 text-xs text-amber-800">部分内容可能未能提取。</p>
        </template>
      </div>
      <div v-if="result.status === 'changed'" class="p-3 text-xs">
        <p class="mb-3 leading-5 text-slate-600">左列为基准行号，右列为本轮行号。− 表示删去，+ 表示新增。仅显示变更附近的正文。</p>
        <p v-if="result.coarse" class="mb-2 text-amber-800">变化范围较大，按整段展示，段内可能包含未变化的行。</p>
        <p v-if="result.limited" class="mb-2 text-amber-800">内容较长，已省略部分差异。请下载两份副本核对。</p>
        <div v-for="([a, b, line], index) in result.lines" :key="index" class="grid grid-cols-[3rem_3rem_1rem_minmax(0,1fr)] py-1 font-mono leading-5"
          :class="a == null ? 'bg-emerald-50 text-emerald-950' : b == null ? 'bg-rose-50 text-rose-950' : 'text-slate-600'">
          <span class="pr-2 text-right opacity-70">{{ a }}</span><span class="pr-2 text-right opacity-70">{{ b }}</span>
          <span>{{ a == null ? '+' : b == null ? '−' : '' }}</span>
          <span class="whitespace-pre-wrap [overflow-wrap:anywhere]">{{ line }}</span>
        </div>
      </div>
    </template>
  </section>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { fetchEvidenceComparison } from '../../api'
import { readErrorInfo, saveBlob } from '../../lib/format'
import { downloadName } from '../../lib/evidenceMarkdown'

const props = defineProps({ runId: [Number, String], itemId: [Number, String], row: Object })
const messages = {
  inherited: '沿用基准材料', identical: '重复提交，文件内容一致', no_baseline: '基准缺少同路径材料',
  same_text: '文件有变化，阅读正文相同', changed: '内容变化待核',
}
const notes = {
  inherited: '本轮未提交同路径文件。若文件改名或移动，请另行核对。',
  no_baseline: '可能是新增、改名或移动，请核对原件。',
}
const result = shallowRef(null)
const loading = ref(false)
const failure = ref('')
const retry = ref(false)
const wait = ref(0)
const controller = new AbortController()
let timer
async function load() {
  if (loading.value || wait.value) return
  loading.value = true
  failure.value = ''
  retry.value = false
  const { runId, itemId, row } = props
  try {
    const data = await fetchEvidenceComparison(runId, itemId, row.id, controller.signal)
    if (controller.signal.aborted) return
    if (String(data?.run_id) !== String(runId) || String(data?.item_id) !== String(itemId)
        || data?.evidence_id !== row.id || !data.evidence_run_id || data.evidence_run_id !== row.evidence_run_id
        || !Object.hasOwn(messages, data.status)) {
      failure.value = '无法核对对比结果与证据来源，请刷新报告。'
      return
    }
    result.value = data
  } catch (error) {
    if (controller.signal.aborted) return
    const info = readErrorInfo(error, '暂时无法对比材料。')
    failure.value = [info.code ? info.message : '暂时无法对比材料。', info.code, info.requestId].filter(Boolean).join(' · ')
    retry.value = info.status === 429 || (info.status === 503 && info.code !== 'service_configuration_error')
      || info.status === 504 || error.code === 'ERR_NETWORK' || error.code === 'ECONNABORTED'
    if (retry.value && info.retryAfter) {
      wait.value = Math.ceil(info.retryAfter)
      timer = setInterval(() => { if (--wait.value <= 0) clearInterval(timer) }, 1000)
    }
  } finally {
    loading.value = false
  }
}
function download(side, round) {
  const doc = result.value[side]
  saveBlob(new Blob([doc.markdown], { type: 'text/markdown;charset=utf-8' }), '第' + round + '轮-' + downloadName(doc.file_name))
}
onMounted(load)
onBeforeUnmount(() => {
  controller.abort()
  clearInterval(timer)
  result.value = null
})
</script>
