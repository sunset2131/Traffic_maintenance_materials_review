<template>
  <div class="flex flex-col gap-4">
    <section class="work-panel p-4 sm:p-5">
      <div class="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-4">
        <div><div class="flex items-center gap-2"><h2 class="text-lg font-semibold text-slate-950">确认交维邮件</h2><span v-if="draft" :class="statusPill">{{ draft.status === 'sent' ? '已发送过' : '编辑中' }}</span></div><p class="mt-1 text-sm text-slate-500">审核轮次 #{{ runId }} · {{ draft ? `邮件修订 ${draft.revision}` : '尚未创建邮件' }}</p></div>
      </div>
      <HandoverProfileStatus class="mt-4" :profile="profile" :busy="busy === 'profile'" @generate="generateProfile" />
      <div v-if="!draft && profile && profile.status !== 'generating'" class="mt-4 flex flex-wrap gap-2"><button v-if="['ready','partial'].includes(profile.status)" type="button" class="primary-button" :disabled="busy" @click="createDraft('ai')">使用 AI 档案创建草稿</button><button type="button" class="quiet-button" :disabled="busy" @click="createDraft('template_only')">跳过 AI，创建人工草稿</button></div>
      <div v-if="message" :class="messageClass" class="mt-4 px-3 py-2 text-sm">{{ message }}</div>
    </section>

    <template v-if="draft">
      <div class="work-panel overflow-hidden"><div class="flex overflow-x-auto border-b border-slate-200 bg-slate-50"><button v-for="item in tabs" :key="item.value" type="button" :class="tabClass(item.value)" @click="tab = item.value"><component :is="item.icon" class="h-4 w-4" />{{ item.label }}</button></div></div>
      <template v-if="tab === 'compose'">
        <section class="work-panel p-4"><label class="text-xs font-semibold text-slate-600">主题</label><input v-model="subject" class="mt-2 h-10 w-full border border-slate-300 px-3 text-sm font-semibold" :disabled="locked" @input="markDirty"></section>
        <HandoverRichEditor v-model="htmlBody" :disabled="locked" @update:model-value="markDirty" @request-image="addRemoteImage" />
        <div class="flex flex-wrap items-center justify-between gap-3"><p class="text-sm text-slate-500">{{ saveStateText }}</p><div class="flex gap-2"><button v-if="conflictState" class="quiet-button" type="button" @click="copyLocalHtml">复制本地 HTML</button><button v-if="conflictState" class="quiet-button" type="button" @click="reloadDraft">重新加载</button><button class="primary-button" type="button" :disabled="locked || !dirty || saveBusy || conflictState" @click="flushSave">{{ saveBusy ? '保存中...' : '保存' }}</button></div></div>
        <HandoverAiSources :profile="draft.profile || profile" :prefill-policy="draft.prefill_policy" />
      </template>
      <template v-else-if="tab === 'recipients'">
        <HandoverRecipientEditor :recipients="draft.recipients" :disabled="locked || !draft.allowed_actions.includes('edit')" :busy="Boolean(busy)" @save="saveRecipients" />
        <HandoverRecipientImporter :preview="importPreview" :disabled="locked" :busy="Boolean(busy)" @preview="previewImport" @apply="applyImport" @download-template="downloadTemplate" />
      </template>
      <template v-else-if="tab === 'attachments'">
        <HandoverAttachmentPanel :draft-id="draft.id" :attachments="draft.attachments" :total-bytes="draft.content_total_bytes" :disabled="locked" :busy="Boolean(busy)" @upload="uploadAttachment" @attach-pdf="addPdf" @remove="removeAttachment" />
        <section class="work-panel p-4"><h3 class="section-title">远程图片冻结</h3><p class="mt-1 text-xs text-slate-500">HTTPS 图片保存后会冻结为受控资源，正式发送时以 CID 内嵌。</p><button class="quiet-button mt-3" type="button" :disabled="locked || Boolean(busy)" @click="addRemoteImage">导入远程图片</button><p v-for="image in draft.inline_images" :key="image.id" class="mt-2 break-all text-xs text-slate-500">{{ image.source_host }} · {{ formatBytes(image.size_bytes) }}</p></section>
      </template>
      <template v-else-if="tab === 'delivery'">
        <HandoverDeliveryPanel :draft="deliveryDraft" :busy="Boolean(busy)" :sender="{ from: draft.sender?.from, replyTo: draft.sender?.reply_to }" @test="testSend" @formal="formalSend" />
        <HandoverDeliveryHistory :items="deliveries" :detail="deliveryDetail" :page="historyPage" :page-size="historyPageSize" :total="historyTotal" :filters="historyFilters" @refresh="loadDeliveries" @open="openDelivery" @filter="filterDeliveries" @page="changeHistoryPage" @resolve="resolvePending" />
      </template>
    </template>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { History, Mail, Paperclip, Send } from 'lucide-vue-next'
import HandoverProfileStatus from './HandoverProfileStatus.vue'
import HandoverRichEditor from './HandoverRichEditor.vue'
import HandoverAiSources from './HandoverAiSources.vue'
import HandoverRecipientEditor from './HandoverRecipientEditor.vue'
import HandoverRecipientImporter from './HandoverRecipientImporter.vue'
import HandoverAttachmentPanel from './HandoverAttachmentPanel.vue'
import HandoverDeliveryPanel from './HandoverDeliveryPanel.vue'
import HandoverDeliveryHistory from './HandoverDeliveryHistory.vue'
import { createUuid } from '../utils/uuid.js'
import {
  applyRecipientImport, attachReviewPdf, createHandoverDraft,
  deleteHandoverAttachment, downloadRecipientTemplate, fetchHandoverDelivery, fetchSystemHandoverDeliveries,
  fetchHandoverDraft, fetchHandoverProfile, generateHandoverProfile, importInlineImage,
  previewRecipientImport, resolveHandoverPending, saveHandoverDraft, saveHandoverRecipients,
  sendHandoverFormal, sendHandoverTest,
  uploadHandoverAttachment,
} from '../api/index.js'

const props = defineProps({ runId: { type: Number, required: true }, systemId: { type: Number, required: true } })
const profile = ref(null); const draft = ref(null); const busy = ref(''); const message = ref(''); const isError = ref(false)
const subject = ref(''); const htmlBody = ref(''); const dirty = ref(false); const saveBusy = ref(false); const conflictState = ref(false)
const tab = ref('compose'); const importPreview = ref(null); const deliveries = ref([]); const deliveryDetail = ref(null)
const historyPage = ref(1); const historyPageSize = ref(50); const historyTotal = ref(0); const historyFilters = ref({ type: null, status: null })
let timer; let saveQueue = Promise.resolve(); let hydrating = false
let changeVersion = 0
const tabs = [{ value: 'compose', label: '正文', icon: Mail }, { value: 'recipients', label: '收件人', icon: Send }, { value: 'attachments', label: '附件与图片', icon: Paperclip }, { value: 'delivery', label: '发送与历史', icon: History }]
const locked = computed(() => !draft.value?.allowed_actions?.includes('edit'))
const statusPill = computed(() => ['status-pill', draft.value?.status === 'sent' ? 'bg-teal-50 text-teal-700' : 'bg-slate-100 text-slate-700'])
const messageClass = computed(() => isError.value ? 'bg-red-50 text-red-700' : 'bg-teal-50 text-teal-700')
const saveStateText = computed(() => conflictState.value ? '版本冲突：本地内容未覆盖服务端。' : saveBusy.value ? '正在保存...' : dirty.value ? '有未保存更改' : `已保存修订 ${draft.value?.revision || '-'}`)
const deliveryDraft = computed(() => {
  if (!draft.value || (!dirty.value && !saveBusy.value && !conflictState.value)) return draft.value
  return { ...draft.value, allowed_actions: (draft.value.allowed_actions || []).filter(action => !['test_send', 'formal_send'].includes(action)) }
})
const tabClass = value => ['flex h-11 shrink-0 items-center gap-1.5 border-b-2 px-4 text-sm font-semibold', tab.value === value ? 'border-teal-600 text-teal-700' : 'border-transparent text-slate-500']

watch(() => [props.runId, props.systemId], () => initialize())
onMounted(() => { initialize(); window.addEventListener('beforeunload', beforeUnload) })
onBeforeUnmount(() => { clearTimeout(timer); window.removeEventListener('beforeunload', beforeUnload) })
defineExpose({ ensureSaved })

async function initialize() {
  reset(); busy.value = 'load'
  try {
    profile.value = await fetchHandoverProfile(props.runId)
    if (profile.value.status === 'not_requested') await generateProfile(false)
    if (['ready', 'partial'].includes(profile.value.status)) await createDraft('ai')
  } catch (error) { showError(error, '确认交维邮件加载失败。') } finally { busy.value = '' }
}
function reset() { profile.value = null; draft.value = null; deliveries.value = []; deliveryDetail.value = null; historyPage.value = 1; historyTotal.value = 0; dirty.value = false; conflictState.value = false; message.value = ''; clearTimeout(timer) }
async function generateProfile(retry = false) { busy.value = 'profile'; try { profile.value = await generateHandoverProfile(props.runId, retry) } catch (error) { showError(error, 'AI 信息档案生成失败。') } finally { busy.value = '' } }
async function createDraft(mode) { busy.value = 'draft'; try { hydrate(await createHandoverDraft(props.runId, { creation_mode: mode, template_version: 'v1' })); await loadDeliveries() } catch (error) { showError(error, '草稿创建失败。') } finally { busy.value = '' } }
function hydrate(value) { hydrating = true; draft.value = value; subject.value = value.subject; htmlBody.value = value.html_body; dirty.value = false; conflictState.value = false; queueMicrotask(() => { hydrating = false }) }
function markDirty() { if (hydrating || locked.value) return; changeVersion += 1; dirty.value = true; clearTimeout(timer); timer = setTimeout(() => flushSave(), 1000) }
function flushSave() {
  if (!dirty.value || saveBusy.value || conflictState.value || locked.value) return saveQueue
  clearTimeout(timer); const revision = draft.value.revision; const capturedVersion = changeVersion; const payload = { expected_revision: revision, subject: subject.value, html_body: htmlBody.value }; saveBusy.value = true
  saveQueue = saveQueue.then(async () => { try { const saved = await saveHandoverDraft(draft.value.id, payload); if (changeVersion === capturedVersion) hydrate(saved); else { draft.value = saved; dirty.value = true } if (saved.sanitization_summary?.length) showMessage('服务端已移除不安全 HTML；再次保存表示接受净化结果。') } catch (error) { if (error.response?.status === 409) conflictState.value = true; showError(error, '草稿保存失败。') } finally { saveBusy.value = false; if (dirty.value && !conflictState.value) timer = setTimeout(() => flushSave(), 0) } })
  return saveQueue
}
async function ensureSaved() { while (dirty.value && !conflictState.value) { await flushSave(); await saveQueue } return !dirty.value && !conflictState.value }
async function reloadDraft() { hydrate(await fetchHandoverDraft(draft.value.id)) }
async function copyLocalHtml() { await navigator.clipboard.writeText(htmlBody.value); showMessage('本地 HTML 已复制。') }
async function saveRecipients(items) { await runBusy('recipients', () => saveHandoverRecipients(draft.value.id, { expected_revision: draft.value.revision, recipients: items }), true) }
async function previewImport(file) { busy.value = 'import'; try { importPreview.value = await previewRecipientImport(draft.value.id, draft.value.revision, file) } catch (error) { showError(error, 'XLSX 预览失败。') } finally { busy.value = '' } }
async function applyImport(token) { await runBusy('import', () => applyRecipientImport(draft.value.id, { expected_revision: draft.value.revision, preview_token: token }), true); importPreview.value = null }
async function downloadTemplate() { const blob = await downloadRecipientTemplate(); downloadBlob(blob, 'handover-recipients.xlsx') }
async function uploadAttachment(file) { await runBusy('attachment', () => uploadHandoverAttachment(draft.value.id, draft.value.revision, file), true) }
async function addPdf() { await runBusy('attachment', () => attachReviewPdf(draft.value.id, draft.value.revision), true) }
async function removeAttachment(id) { await runBusy('attachment', () => deleteHandoverAttachment(draft.value.id, id, draft.value.revision), true) }
async function addRemoteImage() { const url = window.prompt('HTTPS 图片地址'); if (!url) return; const result = await runBusy('image', () => importInlineImage(draft.value.id, { expected_revision: draft.value.revision, url }), true); if (result?.imported_image_url) { htmlBody.value += `<p><img src="${result.imported_image_url}" alt=""></p>`; markDirty() } }
async function testSend(email) { if (!await ensureSaved()) return; const result = await runBusy('send', () => sendHandoverTest(draft.value.id, { expected_revision: draft.value.revision, idempotency_key: createUuid(), test_recipients: [email] }), false); if (result) await reloadAfterDelivery(result.id) }
async function formalSend({ expectedLatestFormalId }) { if (!await ensureSaved()) return; const result = await runBusy('send', () => sendHandoverFormal(draft.value.id, { expected_revision: draft.value.revision, expected_latest_formal_id: expectedLatestFormalId, idempotency_key: createUuid(), confirmed: true, confirmation_text: '我已检查邮件正文、收件人、抄送人和附件，并确认发送该邮件。' }), false); if (result) await reloadAfterDelivery(result.id) }
async function loadDeliveries() { const data = await fetchSystemHandoverDeliveries(props.systemId, { page: historyPage.value, page_size: historyPageSize.value, type: historyFilters.value.type || undefined, status: historyFilters.value.status || undefined }); deliveries.value = data.items || []; historyTotal.value = data.total || 0 }
async function openDelivery(id) { deliveryDetail.value = await fetchHandoverDelivery(id) }
async function resolvePending(item) { const resolution = window.prompt('输入 sent 或 failed'); if (!['sent', 'failed'].includes(resolution)) return; const reason = window.prompt('请输入外部邮件记录核对原因'); if (!reason) return; const result = await runBusy('send', () => resolveHandoverPending(item.id, { resolution, reason, external_reference: window.prompt('外部日志或工单引用（可选）') || null, confirmed: true, confirmation_text: '我已核对外部邮件记录，并确认本次发送处理结论。' }), false); if (result) await reloadAfterDelivery(result.id) }
async function filterDeliveries(filters) { historyFilters.value = filters; historyPage.value = 1; await loadDeliveries() }
async function changeHistoryPage(page) { historyPage.value = page; await loadDeliveries() }
async function reloadAfterDelivery(deliveryId) { hydrate(await fetchHandoverDraft(draft.value.id)); historyPage.value = 1; await loadDeliveries(); if (deliveryId) await openDelivery(deliveryId) }
async function runBusy(name, action, shouldHydrate) { busy.value = name; try { const result = await action(); if (shouldHydrate) hydrate(result); return result } catch (error) { showError(error, '操作失败。'); return null } finally { busy.value = '' } }
function showError(error, fallback) { isError.value = true; const detail = error?.response?.data?.detail; message.value = detail?.message || (typeof detail === 'string' ? detail : fallback) }
function showMessage(value) { isError.value = false; message.value = value }
function downloadBlob(blob, name) { const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = name; link.click(); URL.revokeObjectURL(url) }
const formatBytes = value => value > 1048576 ? `${(value / 1048576).toFixed(1)} MB` : `${(value / 1024).toFixed(1)} KB`
function beforeUnload(event) { if (!dirty.value) return; event.preventDefault(); event.returnValue = '' }
</script>

<style scoped>.primary-button{height:2.25rem;background:#0f766e;padding:0 1rem;font-size:.875rem;font-weight:600;color:white}.primary-button:disabled{background:#cbd5e1}.quiet-button{height:2.25rem;border:1px solid #cbd5e1;background:white;padding:0 .75rem;font-size:.875rem;font-weight:600;color:#475569}</style>
