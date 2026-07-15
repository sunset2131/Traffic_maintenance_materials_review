<template>
  <section class="work-panel p-4">
    <div class="flex flex-wrap items-end justify-between gap-3">
      <div><h3 class="section-title">系统发送历史</h3><p class="mt-1 text-xs text-slate-500">跨全部审核轮次，详情完全来自冻结快照。</p></div>
      <div class="flex flex-wrap items-end gap-2">
        <label class="text-xs text-slate-600">类型<select v-model="typeFilter" class="mt-1 block h-9 border border-slate-300 bg-white px-2 text-sm" @change="applyFilters"><option value="">全部</option><option value="test">测试</option><option value="formal">正式</option><option value="retry_unchanged">历史原样重试</option><option value="resend_revised">历史修订补发</option></select></label>
        <label class="text-xs text-slate-600">状态<select v-model="statusFilter" class="mt-1 block h-9 border border-slate-300 bg-white px-2 text-sm" @change="applyFilters"><option value="">全部</option><option value="sent">成功</option><option value="partial">部分失败</option><option value="failed">失败</option><option value="pending">待对账</option></select></label>
        <button type="button" class="icon-button" title="刷新历史" @click="$emit('refresh')"><RefreshCw /></button>
      </div>
    </div>

    <div v-if="!items.length" class="mt-3 border border-slate-200 bg-slate-50 p-6 text-center text-sm text-slate-500">暂无发送批次。</div>
    <div v-else class="mt-3 overflow-x-auto border border-slate-200">
      <table class="w-full min-w-[780px] table-fixed text-left text-sm">
        <thead class="bg-slate-50 text-xs text-slate-500"><tr><th class="w-24 px-3 py-2">审核轮次</th><th class="w-24 px-3 py-2">类型</th><th class="w-24 px-3 py-2">状态</th><th class="w-20 px-3 py-2">修订</th><th class="px-3 py-2">主题</th><th class="w-24 px-3 py-2">To / Cc</th><th class="w-40 px-3 py-2">请求时间</th></tr></thead>
        <tbody class="divide-y divide-slate-100">
          <tr v-for="item in items" :key="item.id" class="cursor-pointer hover:bg-slate-50" tabindex="0" @click="$emit('open', item.id)" @keydown.enter="$emit('open', item.id)">
            <td class="px-3 py-3">第 {{ item.review_run_no ?? '-' }} 轮</td><td class="px-3 py-3 font-semibold">{{ typeText(item.type) }}</td><td class="px-3 py-3"><span :class="statusClass(item.status)">{{ statusText(item.status) }}</span></td><td class="px-3 py-3">{{ item.draft_revision }}</td><td class="truncate px-3 py-3" :title="item.subject">{{ item.subject }}</td><td class="px-3 py-3">{{ item.to_count }} / {{ item.cc_count }}</td><td class="px-3 py-3 text-xs text-slate-500">{{ formatDate(item.requested_at) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500"><span>共 {{ total }} 条 · 第 {{ page }} / {{ pageCount }} 页</span><div class="flex gap-2"><button type="button" class="page-button" :disabled="page <= 1" @click="$emit('page', page - 1)">上一页</button><button type="button" class="page-button" :disabled="page >= pageCount" @click="$emit('page', page + 1)">下一页</button></div></div>

    <div v-if="detail" class="mt-4 border-t border-slate-200 pt-4">
      <div class="flex flex-wrap items-start justify-between gap-3"><div><h4 class="break-words text-sm font-semibold">批次 #{{ detail.id }} · {{ typeText(detail.type) }}</h4><p class="mt-1 text-xs text-slate-500">第 {{ detail.review_run_no ?? '-' }} 轮 · 修订 {{ detail.draft_revision }} · {{ formatDate(detail.requested_at) }}</p></div><div class="text-right"><span :class="statusClass(detail.status)">{{ statusText(detail.status) }}</span><p v-if="detail.chain_state" class="mt-2 text-xs text-slate-500">链路：{{ chainText(detail.chain_state) }}<span v-if="detail.outstanding_recipient_count"> · 未成功 {{ detail.outstanding_recipient_count }}</span></p></div></div>
      <p v-if="detail.replacement_delivery_id" class="mt-3 border border-sky-200 bg-sky-50 p-2 text-xs text-sky-900">该链路已由完整重发批次 #{{ detail.replacement_delivery_id }} 结束。</p>
      <h5 class="mt-4 break-words text-sm font-semibold">{{ detail.subject }}</h5>
      <iframe class="mt-2 h-72 w-full border border-slate-200" sandbox="" :srcdoc="detail.html_body" title="历史邮件正文" />

      <div class="mt-4 grid gap-4 lg:grid-cols-2">
        <div><h5 class="text-xs font-semibold text-slate-700">完整 To/Cc 与投递结果</h5><div class="mt-2 max-h-64 overflow-auto border border-slate-200 px-3 text-xs"><p v-for="item in detail.recipients" :key="`${item.normalized_email}-${item.type}`" class="break-all border-t border-slate-100 py-2 first:border-t-0">{{ item.email }} · {{ item.type.toUpperCase() }} · {{ statusText(item.result) }}<span v-if="!item.is_envelope_recipient"> · 本批次未投递</span><span v-if="item.smtp_response_summary"> · {{ item.smtp_response_summary }}</span></p></div></div>
        <div><h5 class="text-xs font-semibold text-slate-700">冻结资源</h5><div class="mt-2 border border-slate-200 p-3 text-xs text-slate-600"><p>From：<span class="break-all">{{ detail.from }}</span></p><p class="mt-1">Reply-To：<span class="break-all">{{ detail.reply_to }}</span></p><p class="mt-2 font-semibold">附件 {{ detail.attachments?.length || 0 }} 个</p><p v-for="item in detail.attachments" :key="item.id" class="mt-1 break-all">{{ item.filename }} · {{ formatBytes(item.size_bytes) }} · {{ item.sha256 }}</p><p class="mt-2 font-semibold">内嵌图片 {{ detail.inline_images?.length || 0 }} 个</p><p v-for="item in detail.inline_images" :key="item.id" class="mt-1 break-all">{{ item.source_host }} · {{ formatBytes(item.size_bytes) }} · {{ item.sha256 }}</p></div></div>
      </div>

      <div v-if="detail.events?.length" class="mt-4"><h5 class="text-xs font-semibold text-slate-700">审计事件</h5><div class="mt-2 divide-y divide-slate-100 border border-slate-200 px-3 text-xs"><p v-for="event in detail.events" :key="event.id" class="break-words py-2">{{ eventText(event) }} · {{ formatDate(event.created_at) }}<span v-if="event.reason"> · {{ event.reason }}</span><span v-if="event.external_reference"> · {{ event.external_reference }}</span></p></div></div>
      <button v-if="detail.allowed_actions?.includes('resolve_pending')" type="button" class="mt-4 h-9 bg-amber-600 px-3 text-sm font-semibold text-white" @click="$emit('resolve', detail)">人工对账</button>
    </div>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'
import { RefreshCw } from 'lucide-vue-next'

const props = defineProps({ items: { type: Array, default: () => [] }, detail: Object, page: { type: Number, default: 1 }, pageSize: { type: Number, default: 50 }, total: { type: Number, default: 0 }, filters: { type: Object, default: () => ({}) } })
const emit = defineEmits(['refresh', 'open', 'resolve', 'filter', 'page'])
const typeFilter = ref(props.filters.type || '')
const statusFilter = ref(props.filters.status || '')
const pageCount = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))
const typeText = value => ({ test: '测试', formal: '正式', retry_unchanged: '历史原样重试', resend_revised: '历史修订补发' }[value] || value)
const statusText = value => ({ sent: '成功', partial: '部分失败', failed: '失败', pending: '待对账' }[value] || value)
const chainText = value => ({ complete: '完整', pending: '待对账', incomplete: '未完成', closed_by_full_resend: '已由完整重发结束' }[value] || value)
const statusClass = value => ['inline-block px-2 py-1 text-center text-xs font-semibold', value === 'sent' ? 'bg-teal-50 text-teal-700' : value === 'pending' ? 'bg-amber-50 text-amber-700' : value === 'partial' ? 'bg-sky-50 text-sky-700' : 'bg-red-50 text-red-700']

function applyFilters() {
  emit('filter', { type: typeFilter.value || null, status: statusFilter.value || null })
}
function formatDate(value) {
  if (!value) return '-'
  return new Date(value).toLocaleString('zh-CN')
}
function formatBytes(value) {
  if (!Number.isFinite(Number(value))) return '-'
  return Number(value) > 1048576 ? `${(Number(value) / 1048576).toFixed(1)} MB` : `${(Number(value) / 1024).toFixed(1)} KB`
}
function eventText(event) {
  if (event.type === 'closed_by_full_resend') return `旧链路由批次 #${event.related_delivery_id} 结束`
  if (event.type === 'pending_reconciled') return `人工对账：${statusText(event.after_status)}`
  return event.type
}
</script>

<style scoped>.icon-button{display:flex;height:2.25rem;width:2.25rem;align-items:center;justify-content:center;border:1px solid #cbd5e1}.icon-button :deep(svg){height:1rem;width:1rem}.page-button{height:2rem;border:1px solid #cbd5e1;background:white;padding:0 .75rem;font-weight:600;color:#475569}.page-button:disabled{color:#cbd5e1}</style>
