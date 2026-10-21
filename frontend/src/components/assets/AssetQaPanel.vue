<template>
  <!-- 整屏工作台：直接铺满可用高度，滚动只发生在对话列表与历史列表内部 -->
  <AppCard
    class="min-h-0 flex-1"
    body-class="grid min-h-0 flex-1 grid-rows-[auto_minmax(0,1fr)] lg:grid-cols-[220px_minmax(0,1fr)] lg:grid-rows-1"
  >
    <template #header>
      <div class="min-w-0">
        <h2 class="label truncate text-slate-800">{{ session?.title || '新对话' }}</h2>
      </div>
    </template>
    <template #actions>
      <button type="button" class="btn h-8 shrink-0 px-2.5 text-xs" :disabled="submitting || deleting" @click="newChat">
        <Plus :size="13" /> 新建对话
      </button>
    </template>

    <aside class="flex min-h-0 min-w-0 flex-col border-b border-slate-200/60 bg-slate-50/40 p-3 lg:border-b-0 lg:border-r">
      <p class="mb-2 px-2 text-xs font-medium text-slate-400">历史对话</p>
      <div class="flex max-h-36 min-h-0 gap-1 overflow-auto lg:max-h-none lg:flex-1 lg:flex-col">
        <div v-for="entry in conversations" :key="entry.conversation_id"
          class="flex shrink-0 items-center rounded-[var(--radius-ctl)] transition-colors lg:shrink"
          :class="session?.conversation_id === entry.conversation_id
            ? 'bg-blue-50 font-semibold text-blue-600 shadow-[inset_0_0_0_1px_rgba(191,219,254,0.85)]'
            : 'text-slate-600 hover:bg-slate-100'"
          >
          <button type="button" class="min-w-0 flex-1 px-3 py-2 text-left text-sm" :disabled="submitting || deleting" @click="openChat(entry)">
            <span class="block max-w-40 truncate">{{ entry.title || '新对话' }}</span>
            <span v-if="entry.active_question_id" class="text-[0.65rem] font-normal text-blue-500">处理中</span>
          </button>
          <button type="button" class="mr-1 rounded p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600" aria-label="删除共享对话" :disabled="submitting || deleting" @click="deleteTarget = entry"><Trash2 :size="13" /></button>
        </div>
      </div>
      <p v-if="!conversations.length" class="px-2 text-xs text-slate-400">暂无对话</p>
      <button v-if="conversations.length < conversationTotal" type="button" class="mt-2 text-xs text-blue-600" :disabled="listLoading" @click="refreshConversations(true)">加载更多对话</button>
      <button v-if="listError" type="button" class="mt-2 text-left text-xs text-rose-600" :disabled="listLoading" @click="refreshConversations()">{{ listError }} · 重试</button>
    </aside>

    <div class="flex min-h-0 min-w-0 flex-col">
      <div ref="listRef" class="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto overflow-x-hidden px-5 py-5">
        <p v-if="disabledCode" class="rounded-[var(--radius-ctl)] border border-amber-200/70 bg-amber-50/60 px-3 py-2 text-sm text-amber-800">{{ assetErrorText(disabledCode) }}</p>
        <button v-if="messages.length < historyTotal" type="button" class="text-xs text-blue-600" :disabled="historyLoading" @click="loadHistory(true)">加载更早的消息</button>
        <p v-if="historyLoading" class="text-center text-xs text-slate-400">正在读取对话…</p>
        <div v-if="!messages.length && !historyLoading" class="my-auto">
          <EmptyState :icon="MessageSquareText" title="想了解哪台主机或哪个系统？" hint="可以一次问多个问题，也可以接着上一条回答继续问。">
            <div class="flex flex-wrap justify-center gap-2">
              <button v-for="sample in samples" :key="sample" type="button" class="btn h-8 rounded-full px-3 text-xs" @click="draft = sample">{{ sample }}</button>
            </div>
          </EmptyState>
        </div>
        <article v-for="message in messages" :key="message.key" class="flex min-w-0 flex-col gap-3">
          <div class="flex min-w-0 justify-end">
            <p class="max-w-[90%] whitespace-pre-line break-words rounded-[var(--radius-ctl)] border border-blue-100/80 bg-blue-50/70 px-3.5 py-2.5 text-sm leading-6 text-slate-700">{{ message.question || '历史问题' }}</p>
          </div>
          <AssetAnswerCard :message="message" :token="session?.access_token || ''" :systems="systems" @confirm="confirmCandidate" @cancel="cancel" @retry="retryMessage" />
          <button v-if="message.historyRetry" type="button" class="text-left text-xs text-blue-600" @click="loadHistory()">重试读取对话</button>
        </article>
      </div>
      <footer class="shrink-0 border-t border-slate-200/60 bg-white px-5 py-3.5">
        <textarea v-model="draft" rows="2" maxlength="2000" aria-label="向资产检索提问"
          class="w-full resize-none rounded-[var(--radius-ctl)] border border-slate-200/80 bg-slate-50/70 px-3 py-2.5 text-sm leading-6 transition-colors outline-none placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:ring-2 focus:ring-blue-500/15"
          placeholder="输入 IP 或系统名称，例如：这台主机有哪些中间件、用户，主管是谁？"
          :disabled="Boolean(disabledCode)" @keydown.enter.exact.prevent="send" />
        <div class="mt-2 flex items-center gap-2">
          <span class="text-[0.68rem] text-slate-400">Enter 发送，Shift+Enter 换行</span>
          <span class="flex-1" />
          <button v-if="busy" type="button" class="btn btn-soft h-9 px-3 text-xs" @click="cancel(activeMessage)">停止回答</button>
          <button type="button" class="btn btn-primary h-9 px-4 text-sm" :disabled="!canSend" @click="send"><Send :size="14" /> {{ submitting ? '提交中…' : '发送' }}</button>
        </div>
        <p v-if="formError" class="mt-2 text-xs text-rose-600">{{ formError }}</p>
        <button v-if="session && !canReadHistory" type="button" class="mt-2 text-xs text-blue-600" :disabled="historyLoading" @click="loadHistory()">重试读取对话</button>
      </footer>
    </div>
  </AppCard>
  <AppModal :model-value="Boolean(deleteTarget)" title="删除共享对话" width="sm" @update:model-value="(open) => { if (!open && !deleting) deleteTarget = null }">
    <p class="text-sm leading-6 text-slate-600">确定删除“{{ deleteTarget?.title || '新对话' }}”？所有使用者都将无法再查看此对话，且无法撤销。系统材料和审核记录不受影响。</p>
    <p v-if="formError" class="mt-3 text-xs text-rose-600">{{ formError }}</p>
    <template #footer>
      <button type="button" class="btn h-8 text-xs" :disabled="deleting" @click="deleteTarget = null">取消</button>
      <button type="button" class="btn h-8 text-xs text-rose-600" :disabled="deleting" @click="confirmDelete">{{ deleting ? '删除中…' : '确认删除' }}</button>
    </template>
  </AppModal>
</template>

<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { MessageSquareText, Plus, Send, Trash2 } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import AppModal from '../ui/AppModal.vue'
import EmptyState from '../ui/EmptyState.vue'
import AssetAnswerCard from './AssetAnswerCard.vue'
import { useAssetQa } from '../../composables/useAssetQa'
import { assetErrorText } from '../../lib/format'

defineProps({ systems: { type: Array, default: () => [] } })
const { conversations, conversationTotal, listLoading, listError, deleting, refreshConversations, removeConversation, session, messages, submitting, historyLoading, historyTotal, canReadHistory, busy, activeMessage, formError, disabledCode, ask, cancel, confirmCandidate, resetConversation, selectConversation, loadHistory, restore } = useAssetQa()
const draft = ref('')
const deleteTarget = ref(null)
async function confirmDelete() {
  if (deleteTarget.value && await removeConversation(deleteTarget.value)) deleteTarget.value = null
}
const listRef = ref(null)
const samples = ['10.252.10.11 有哪些中间件和用户？', '这个系统有哪些主机？', '这个系统的交维进度怎么样？']
const canSend = computed(() => Boolean(draft.value.trim()) && !busy.value && !submitting.value && !deleting.value && !historyLoading.value && canReadHistory.value && !disabledCode.value)
function newChat() { resetConversation(); draft.value = '' }
// 失败/过期的问题只回填到输入框，由用户确认后再发，避免重复提交产生新轮次。
function retryMessage(message) { if (message?.question) draft.value = message.question }
async function openChat(entry) {
  draft.value = ''
  await selectConversation(entry)
  await scrollToBottom()
}
async function send() {
  if (!canSend.value) return
  const original = draft.value.trim()
  const message = await ask(original)
  if (message && draft.value.trim() === original) draft.value = ''
}
// 只滚动对话区，不触发整页滚动；打开历史对话与发出问题后都定位到最新一条。
async function scrollToBottom(behavior = 'auto') {
  await nextTick()
  const list = listRef.value
  if (list) list.scrollTo({ top: list.scrollHeight, behavior })
}
watch(submitting, async (value) => {
  if (!value) await scrollToBottom('smooth')
})
onMounted(async () => {
  await restore()
  await scrollToBottom()
})
</script>
