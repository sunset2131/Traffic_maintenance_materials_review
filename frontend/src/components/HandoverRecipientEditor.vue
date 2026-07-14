<template>
  <section class="work-panel p-4">
    <div class="flex items-center justify-between gap-3"><div><h3 class="section-title">收件人</h3><p class="mt-1 text-xs text-slate-500">完整 To/Cc 会写入邮件头并对所有收件人可见。</p></div><button type="button" class="icon-button" title="新增地址" :disabled="disabled" @click="add"><Plus /></button></div>
    <div class="mt-3 space-y-2">
      <div v-for="(item, index) in local" :key="item.key" class="grid grid-cols-[92px_minmax(0,1fr)_34px] gap-2">
        <select v-model="item.type" class="h-9 border border-slate-300 bg-white px-2 text-sm" :disabled="disabled"><option value="to">To 收件人</option><option value="cc">Cc 抄送</option></select>
        <input v-model.trim="item.email" type="email" class="h-9 min-w-0 border border-slate-300 px-3 text-sm" placeholder="name@example.com" :disabled="disabled">
        <button type="button" class="icon-button" title="移除地址" :disabled="disabled" @click="local.splice(index, 1)"><Trash2 /></button>
      </div>
    </div>
    <div class="mt-3 flex justify-end"><button type="button" class="h-9 bg-slate-900 px-4 text-sm font-semibold text-white disabled:bg-slate-300" :disabled="disabled || busy" @click="save">{{ busy ? '保存中...' : '保存完整名单' }}</button></div>
  </section>
</template>
<script setup>
import { ref, watch } from 'vue'
import { Plus, Trash2 } from 'lucide-vue-next'
import { createUuid } from '../utils/uuid.js'
const props = defineProps({ recipients: { type: Array, default: () => [] }, disabled: Boolean, busy: Boolean })
const emit = defineEmits(['save'])
const local = ref([])
watch(() => props.recipients, value => { local.value = (value || []).map((item, i) => ({ key: `${item.id || i}-${item.email}`, email: item.email, type: item.type })) }, { immediate: true, deep: true })
function add() { local.value.push({ key: createUuid(), email: '', type: 'to' }) }
function save() { emit('save', local.value.filter(item => item.email).map(({ email, type }) => ({ email, type }))) }
</script>
<style scoped>.icon-button{display:flex;height:2.25rem;width:2.25rem;align-items:center;justify-content:center;border:1px solid #cbd5e1;background:white;color:#475569}.icon-button:disabled{color:#cbd5e1}.icon-button :deep(svg){height:1rem;width:1rem}</style>
