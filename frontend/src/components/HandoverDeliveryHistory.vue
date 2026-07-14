<template>
  <section class="work-panel p-4">
    <div class="flex items-center justify-between"><div><h3 class="section-title">发送历史</h3><p class="mt-1 text-xs text-slate-500">历史详情完全来自冻结快照。</p></div><button type="button" class="icon-button" title="刷新历史" @click="$emit('refresh')"><RefreshCw /></button></div>
    <div v-if="!items.length" class="mt-3 border border-slate-200 bg-slate-50 p-6 text-center text-sm text-slate-500">暂无发送批次。</div>
    <div v-else class="mt-3 divide-y divide-slate-100 border border-slate-200">
      <button v-for="item in items" :key="item.id" type="button" class="grid w-full grid-cols-[90px_92px_minmax(0,1fr)] gap-3 px-3 py-3 text-left text-sm hover:bg-slate-50" @click="$emit('open', item.id)"><span class="font-semibold text-slate-800">{{ typeText(item.type) }}</span><span :class="statusClass(item.status)">{{ item.status }}</span><span class="text-right text-xs text-slate-500">修订 {{ item.draft_revision }} · {{ formatDate(item.requested_at) }}</span></button>
    </div>
    <div v-if="detail" class="mt-3 border border-slate-200 p-3"><div class="flex items-center justify-between"><h4 class="text-sm font-semibold">批次 #{{ detail.id }} · {{ detail.status }}</h4><span class="text-xs text-slate-500">{{ detail.type }}</span></div><div class="mt-2 max-h-48 overflow-auto text-xs"><p v-for="item in detail.recipients" :key="item.normalized_email" class="border-t border-slate-100 py-2">{{ item.email }} · {{ item.type.toUpperCase() }} · {{ item.result }}<span v-if="!item.is_envelope_recipient"> · 本批次未投递</span></p></div><div v-if="detail.status === 'partial' || detail.status === 'failed'" class="mt-3 flex flex-wrap gap-2"><button type="button" class="h-8 border border-slate-300 bg-white px-3 text-xs font-semibold" @click="$emit('retry', detail)">原样重试失败地址</button><button type="button" class="h-8 border border-teal-400 bg-teal-50 px-3 text-xs font-semibold text-teal-700" @click="$emit('resend', detail)">用当前修订补发</button></div><button v-if="detail.status === 'pending'" type="button" class="mt-3 h-8 bg-amber-600 px-3 text-xs font-semibold text-white" @click="$emit('resolve', detail)">人工对账</button></div>
  </section>
</template>
<script setup>
import { RefreshCw } from 'lucide-vue-next'
defineProps({ items: { type: Array, default: () => [] }, detail: Object })
defineEmits(['refresh', 'open', 'retry', 'resend', 'resolve'])
const typeText = value => ({ test: '测试', formal: '正式', retry_unchanged: '原样重试', resend_revised: '修订补发' }[value] || value)
const statusClass = value => ['rounded-full px-2 py-1 text-center text-xs font-semibold', value === 'sent' ? 'bg-teal-50 text-teal-700' : value === 'pending' ? 'bg-amber-50 text-amber-700' : value === 'partial' ? 'bg-sky-50 text-sky-700' : 'bg-red-50 text-red-700']
const formatDate = value => new Date(value).toLocaleString('zh-CN')
</script>
<style scoped>.icon-button{display:flex;height:2rem;width:2rem;align-items:center;justify-content:center;border:1px solid #cbd5e1}.icon-button :deep(svg){height:1rem;width:1rem}</style>
