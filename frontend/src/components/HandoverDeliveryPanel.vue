<template>
  <section class="work-panel p-4">
    <div><h3 class="section-title">发送</h3><p class="mt-1 text-xs text-slate-500">测试发送可选；正式发送需要整封复核和二次确认。</p></div>
    <div class="mt-4 grid gap-3 lg:grid-cols-2">
      <div class="border border-slate-200 p-3">
        <p class="text-sm font-semibold text-slate-800">测试发送</p>
        <input v-model.trim="testEmail" type="email" class="mt-2 h-9 w-full border border-slate-300 px-3 text-sm" placeholder="临时测试邮箱" :disabled="busy || !canTest">
        <button type="button" class="mt-2 h-9 w-full border border-slate-300 bg-white text-sm font-semibold text-slate-700 disabled:text-slate-300" :disabled="busy || !canTest || !testEmail" @click="$emit('test', testEmail)">发送测试邮件</button>
        <p class="mt-2 text-xs text-slate-500">当前修订测试：{{ latestTestText }}</p>
      </div>
      <div class="border border-slate-200 p-3">
        <p class="text-sm font-semibold text-slate-800">正式发送</p>
        <p class="mt-2 text-xs leading-5 text-slate-600">完整 To/Cc 将对所有收件人可见。系统只检查技术与安全条件，不检查正文业务完整性、正确性或与 AI 档案的一致性。</p>
        <button type="button" class="mt-3 h-9 w-full bg-red-600 text-sm font-semibold text-white disabled:bg-slate-300" :disabled="busy || !canFormal" @click="open = true">检查并确认发送</button>
      </div>
    </div>

    <div v-if="open" class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" @click.self="open = false">
      <section class="max-h-[90vh] w-full max-w-3xl overflow-auto bg-white p-5 shadow-xl">
        <div class="flex items-start justify-between gap-3"><div><h3 class="text-lg font-semibold text-slate-950">正式发送确认</h3><p class="mt-1 text-sm text-slate-500">审核轮次 #{{ draft.review_run_id }} · 修订 {{ draft.revision }}</p></div><button type="button" class="icon-button" title="关闭" @click="open = false"><X /></button></div>
        <div class="mt-4 grid gap-3 text-sm sm:grid-cols-2"><div class="metric"><span>From</span><strong>{{ sender.from || '由部署配置读取' }}</strong></div><div class="metric"><span>Reply-To</span><strong>{{ sender.replyTo || '由部署配置读取' }}</strong></div></div>
        <div class="mt-3 border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">To {{ to.length }} 人，Cc {{ cc.length }} 人。完整名单对所有收件人可见。</div>
        <div class="mt-3 max-h-24 overflow-auto border border-slate-200 p-3 text-xs text-slate-600"><p>To：{{ to.join(', ') || '无' }}</p><p class="mt-1">Cc：{{ cc.join(', ') || '无' }}</p></div>
        <h4 class="mt-4 text-sm font-semibold">{{ draft.subject }}</h4>
        <iframe class="mt-2 h-64 w-full border border-slate-200" sandbox="" :srcdoc="draft.html_body" title="最终邮件正文预览" />
        <div class="mt-3 text-xs text-slate-600"><p>附件 {{ draft.attachments.length }} 个，内嵌图片 {{ draft.inline_images.length }} 个。</p><p v-for="item in draft.attachments" :key="item.id" class="mt-1">{{ item.filename }} · {{ item.scan_status }}</p></div>
        <div class="mt-4 grid gap-2 sm:grid-cols-2"><input v-model.trim="operator.name" class="h-9 border border-slate-300 px-3 text-sm" placeholder="操作人姓名"><input v-model.trim="operator.email" type="email" class="h-9 border border-slate-300 px-3 text-sm" placeholder="操作人邮箱"><input v-model.trim="operator.employee_id" class="h-9 border border-slate-300 px-3 text-sm" placeholder="工号（可选）"><input v-model.trim="operator.department" class="h-9 border border-slate-300 px-3 text-sm" placeholder="部门（可选）"></div>
        <label class="mt-4 flex items-start gap-2 text-sm leading-6"><input v-model="confirmed" class="mt-1" type="checkbox"><span>我已检查邮件正文、收件人、抄送人和附件，并确认发送该邮件。</span></label>
        <div class="mt-4 flex justify-end gap-2"><button type="button" class="h-9 border border-slate-300 bg-white px-4 text-sm font-semibold" @click="open = false">取消</button><button type="button" class="h-9 bg-red-600 px-4 text-sm font-semibold text-white disabled:bg-slate-300" :disabled="busy || !confirmed || !operator.name || !operator.email" @click="submitFormal">确认正式发送</button></div>
      </section>
    </div>
  </section>
</template>
<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
const props = defineProps({ draft: { type: Object, required: true }, busy: Boolean, sender: { type: Object, default: () => ({}) } })
const emit = defineEmits(['test', 'formal'])
const testEmail = ref(''); const open = ref(false); const confirmed = ref(false)
const operator = reactive({ name: '', email: '', employee_id: '', department: '' })
const canTest = computed(() => props.draft.allowed_actions?.includes('test_send'))
const canFormal = computed(() => props.draft.allowed_actions?.includes('formal_send'))
const to = computed(() => props.draft.recipients.filter(item => item.type === 'to').map(item => item.email))
const cc = computed(() => props.draft.recipients.filter(item => item.type === 'cc').map(item => item.email))
const latestTestText = computed(() => props.draft.latest_test?.status === 'never_tested' ? '未测试（不阻断正式发送）' : `${props.draft.latest_test.status} · 修订 ${props.draft.latest_test.draft_revision}`)
watch(() => props.draft.revision, () => { open.value = false; confirmed.value = false })
function submitFormal() { emit('formal', { operator: { ...operator } }); open.value = false; confirmed.value = false }
</script>
<style scoped>.icon-button{display:flex;height:2rem;width:2rem;align-items:center;justify-content:center;border:1px solid #cbd5e1}.icon-button :deep(svg){height:1rem;width:1rem}.metric{display:flex;min-width:0;flex-direction:column;border:1px solid #e2e8f0;background:#f8fafc;padding:.75rem}.metric span{font-size:.75rem;color:#64748b}.metric strong{margin-top:.25rem;overflow-wrap:anywhere;font-size:.875rem}</style>
