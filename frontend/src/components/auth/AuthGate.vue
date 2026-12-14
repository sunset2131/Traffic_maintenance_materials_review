<template>
  <App
    v-if="state === 'authenticated'"
    :key="appKey"
    :username="displayName"
    :account="username"
    :upload-session-tag="uploadTag"
    @logout="signOut"
  />

  <main v-else class="auth-checking flex h-full overflow-y-auto px-4 py-8">
    <section
      class="m-auto w-full max-w-[420px] rounded-[20px] border border-white/90 bg-white/90 p-7 text-center shadow-[0_1px_2px_rgba(15,23,42,0.04),0_20px_44px_-20px_rgba(15,23,42,0.16)] backdrop-blur-md"
      aria-label="GOC 登录状态"
    >
      <div
        class="mx-auto mb-4 flex h-11 w-11 items-center justify-center rounded-2xl border shadow-xs"
        :class="hasProblem
          ? 'border-rose-200/70 bg-rose-50/90 text-rose-500'
          : 'border-blue-200/70 bg-blue-50/90 text-[color:var(--color-primary-dark)]'"
      >
        <AlertCircle v-if="hasProblem" :size="20" aria-hidden="true" />
        <ShieldCheck v-else :size="20" aria-hidden="true" />
      </div>

      <p class="text-[15px] font-bold tracking-tight text-slate-900">纳管材料预审平台</p>

      <p v-if="state === 'checking'" role="status" class="mt-3 inline-flex items-center justify-center gap-2 text-xs font-medium text-slate-500">
        <LoaderCircle :size="14" class="animate-spin text-blue-500" aria-hidden="true" />
        正在校验 GOC 登录状态…
      </p>

      <template v-else>
        <p class="mt-2 text-[13px] leading-5 text-slate-500">
          {{ statusHint }}
        </p>

        <p
          v-if="errorMessage"
          role="alert"
          class="mt-3 rounded-[var(--radius-ctl)] border border-rose-200/80 bg-rose-50/85 px-3.5 py-2.5 text-left text-xs leading-5 text-rose-700"
        >
          {{ errorMessage }}
        </p>

        <p
          v-else-if="notice"
          role="status"
          class="mt-3 rounded-[var(--radius-ctl)] border border-blue-200/80 bg-blue-50/85 px-3.5 py-2.5 text-left text-xs leading-5 text-blue-800"
        >
          {{ notice }}
        </p>

        <p v-if="entryBlocked" class="mt-3 text-xs leading-5 text-slate-500">
          请关闭本页后，从 GOC 菜单重新进入本平台。
        </p>
        <p v-else-if="state === UPLOAD_TAG_MISSING_STATE" class="mt-3 text-xs leading-5 text-slate-500">
          平台会话仍然有效，无需重新登录；请确认代理已恢复下发上传会话标记后，点击“重新检查登录状态”。
        </p>
        <p v-else class="mt-3 text-xs leading-5 text-slate-500">
          本平台不提供本地密码登录；账号与权限以 GOC 为准。请从 GOC 菜单进入本平台。
        </p>

        <button
          v-if="canRetry"
          type="button"
          class="btn btn-primary mt-4 h-10 w-full justify-center text-sm"
          :disabled="busy"
          @click="retryCheck"
        >
          <LoaderCircle v-if="busy" :size="14" class="animate-spin" aria-hidden="true" />
          <RefreshCw v-else :size="14" aria-hidden="true" />
          重新检查登录状态
        </button>
      </template>
    </section>
  </main>

  <Transition name="fade-up">
    <div
      v-if="state === 'authenticated' && transientError"
      role="alert"
      class="glass-panel fixed right-5 bottom-5 z-50 flex max-w-md items-center gap-3 rounded-2xl border border-rose-200/80 px-4 py-3 text-sm text-rose-800 shadow-[var(--shadow-pop)]"
    >
      <AlertCircle :size="17" class="shrink-0 text-rose-500" aria-hidden="true" />
      <span class="min-w-0 flex-1 leading-5">{{ transientError }}</span>
      <button
        type="button"
        class="btn btn-ghost h-7 w-7 shrink-0 p-0 text-slate-400 hover:text-slate-600"
        aria-label="关闭提示"
        @click="clearTransientError"
      >
        <X :size="15" aria-hidden="true" />
      </button>
    </div>
  </Transition>
</template>

<script setup>
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref } from 'vue'
import { AlertCircle, LoaderCircle, RefreshCw, ShieldCheck, X } from 'lucide-vue-next'
import {
  exchangeGocTokenWithTag, fetchAuthSessionWithTag, logoutPlatformSession, observeBusinessAuthFailure,
} from '../../api'
import { rescanEntryToken, takeEntryToken } from '../../auth/entryToken.js'
import {
  AUTH_SESSION_REFRESH_EVENT, BLOCKED_ENTRY_MESSAGE, ENTRY_CLEANUP_FAILED_MESSAGE, GOC_ENTRY_HINT, authErrorMessage,
  isCanceledRequest, normalizeSession,
} from '../../auth/authSession.js'
import { forgetUploadSession, normalizeUploadSessionTag, shouldResetUploadSession } from '../../lib/uploadSession.js'

const App = defineAsyncComponent(() => import('../../App.vue'))
const AUTH_EVENT_KEY = 'smc.auth.event.v1'
const SESSION_POLL_MS = 30000

const state = ref('checking')
const username = ref('')
const displayName = ref('')
const userId = ref(null)
const identityKey = ref('')
// 本次平台登录的上传标记：既用于核对 sessionStorage 里的上传记录，也作为工作台
// 同源上传请求的可选前置条件（X-Expected-Upload-Session），不是凭证。
const uploadTag = ref('')
const appKey = ref(0)
const errorMessage = ref('')
const notice = ref('')
const action = ref('')
const entryBlocked = ref(false)
const transientError = ref('')

let requestSeq = 0
let activeRequest = null
let timer = null
let transientTimer = null
let channel = null
let unobserve = null
let mounted = false

const busy = computed(() => Boolean(action.value))
const hasProblem = computed(() => state.value !== 'checking'
  && (Boolean(errorMessage.value) || state.value === 'error' || entryBlocked.value))
const canRetry = computed(() => !entryBlocked.value && state.value !== 'authenticated' && !busy.value)

// 已登录工作台会把登录门禁核验过的上传标记冻结在挂载点。代理没有下发标记时，
// 新上传不会带 X-Expected-Upload-Session 前置条件，所以宁可暂不挂载工作台：
// 这不是退出登录，也不是换登失败，后端会话仍然有效；只需重新查询会话等待代理修复。
const UPLOAD_TAG_MISSING_STATE = 'tag-missing'
const UPLOAD_TAG_MISSING_MESSAGE = '登录服务未返回有效的上传会话标记，请重试或联系管理员检查代理配置。'

// 只有合法的 32 位小写十六进制标记才能冻结进工作台；缺失或不合法一律按“未就绪”处理。
// 纯函数判定，测试可直接执行本段源码核对标记归一化与提示文案。
function gateUploadTag(sessionTag, normalize) {
  const tag = typeof normalize === 'function' ? normalize(sessionTag) : ''
  if (!tag) return { ok: false, tag: '', message: UPLOAD_TAG_MISSING_MESSAGE }
  return { ok: true, tag, message: '' }
}

function clearTransientError() {
  if (transientTimer !== null) {
    window.clearTimeout(transientTimer)
    transientTimer = null
  }
  transientError.value = ''
}

function setTransientError(message) {
  if (!message) return
  if (transientTimer !== null) window.clearTimeout(transientTimer)
  transientError.value = message
  transientTimer = window.setTimeout(() => {
    transientError.value = ''
    transientTimer = null
  }, 8000)
}

function beginRequest(kind) {
  activeRequest?.controller.abort()
  const request = { serial: ++requestSeq, kind, controller: new AbortController() }
  activeRequest = request
  return request
}

function isCurrent(request) {
  return mounted && request.serial === requestSeq && !request.controller.signal.aborted
}

function finishRequest(request) {
  if (request.serial !== requestSeq) return
  activeRequest = null
  if (action.value === request.kind) action.value = ''
}

function cancelActiveRequest() {
  requestSeq += 1
  activeRequest?.controller.abort()
  activeRequest = null
  action.value = ''
}

function clearIdentity({ discardUploads = false } = {}) {
  const hadIdentity = Boolean(identityKey.value) || state.value === 'authenticated'
  identityKey.value = ''
  username.value = ''
  displayName.value = ''
  userId.value = null
  uploadTag.value = ''
  if (hadIdentity) {
    appKey.value += 1
    // 上一个身份留下的待确认上传记录属于旧会话，不能带到新身份。
    if (discardUploads) forgetUploadSession()
  }
}

// 身份只来自后端会话响应。user_id/username 变化都视为换人，重挂整个 App，
// 避免上一个身份的系统、上传会话或抽屉数据留在页面上。
function applySession(session, sessionTag = '') {
  if (session.state !== 'authenticated') {
    const hadIdentity = Boolean(identityKey.value) || state.value === 'authenticated'
    clearIdentity({ discardUploads: hadIdentity })
    state.value = 'anonymous'
    errorMessage.value = ''
    return false
  }
  const tag = gateUploadTag(sessionTag, normalizeUploadSessionTag)
  if (!tag.ok) {
    // 已登录但标记缺失/不合法：先卸下工作台并清掉旧上传记录，绝不能用空标记挂载。
    // 旧记录无法证明属于哪次登录，代理恢复后也不能拿它恢复这一次上传。
    clearIdentity({ discardUploads: true })
    forgetUploadSession()
    state.value = UPLOAD_TAG_MISSING_STATE
    notice.value = ''
    errorMessage.value = tag.message
    return false
  }
  const nextTag = tag.tag
  const previousIdentity = identityKey.value
  const previousTag = uploadTag.value
  const identityChanged = state.value !== 'authenticated' || previousIdentity !== session.identityKey
  // 首次观察（页面刷新）previous 为空，不算变化；标记变化说明换了登录，旧记录必须丢弃。
  const tagReset = shouldResetUploadSession(previousTag, nextTag)
  const changed = identityChanged || tagReset
  if (changed) {
    if (tagReset || (previousIdentity && previousIdentity !== session.identityKey)) forgetUploadSession()
    appKey.value += 1
  }
  identityKey.value = session.identityKey
  username.value = session.username
  displayName.value = session.displayName
  userId.value = session.userId
  uploadTag.value = nextTag
  state.value = 'authenticated'
  errorMessage.value = ''
  return changed
}

function publishAuthChange(kind) {
  const message = { kind, at: Date.now() }
  try { channel?.postMessage(message) } catch { /* 频道不可用时靠 focus/轮询兜底 */ }
  try {
    // 不写 token、不写用户信息；只做一个一次性的跨标签唤醒。
    window.localStorage.setItem(AUTH_EVENT_KEY, `${kind}:${Date.now()}`)
    window.localStorage.removeItem(AUTH_EVENT_KEY)
  } catch { /* 隐私模式下不可用 */ }
}

const statusHint = computed(() => {
  if (state.value === UPLOAD_TAG_MISSING_STATE) return '登录已完成，但上传会话未就绪。'
  return state.value === 'error' ? '暂时无法确认登录状态。' : '当前未登录本平台。'
})

async function exchangeEntry(token, { blocked = false, blockedMessage = '' } = {}) {
  const request = beginRequest('exchange')
  // 只要本次是 GOC 菜单带 token 进来，就视为一次新的登录事件，丢弃本标签页旧的上传恢复记录。
  forgetUploadSession()
  entryBlocked.value = true
  action.value = 'exchange'
  state.value = 'checking'
  errorMessage.value = ''
  notice.value = ''
  try {
    const { session: payload, uploadSessionTag: tag } = await exchangeGocTokenWithTag(token, request.controller.signal)
    const session = normalizeSession(payload)
    if (!isCurrent(request)) return
    if (blocked || session.state !== 'authenticated') {
      entryBlocked.value = true
      clearIdentity({ discardUploads: true })
      state.value = 'error'
      errorMessage.value = blocked ? (blockedMessage || BLOCKED_ENTRY_MESSAGE) : `登录未完成，${GOC_ENTRY_HINT}`
      publishAuthChange('invalidated')
      return
    }
    entryBlocked.value = false
    applySession(session, tag)
    notice.value = ''
    // 缺标记时工作台没有挂载，不能向其它标签页广播“登录成功”。
    // 但换登确实已经成功（Cookie 已换），旧身份已在其它标签页失效：只做一次
    // 不含标记/用户信息的会话变更唤醒，让其立刻重查会话，而不是等轮询。
    if (state.value === UPLOAD_TAG_MISSING_STATE) {
      publishAuthChange('session-changed')
      return
    }
    publishAuthChange('login')
  } catch (error) {
    if (!isCurrent(request) || isCanceledRequest(error)) return
    // 新 token 换登失败（含 409 身份冲突）后绝不回退到旧会话/旧用户；必须重新从 GOC 菜单进入。
    entryBlocked.value = true
    clearIdentity({ discardUploads: true })
    state.value = 'error'
    errorMessage.value = blocked ? (blockedMessage || BLOCKED_ENTRY_MESSAGE) : authErrorMessage(error)
    // 后端在验票前已撤销旧会话：通知其他标签页立刻核对，别再用旧身份展示或恢复上传。
    publishAuthChange('invalidated')
  } finally {
    finishRequest(request)
  }
}

// 入口只要有凭证参数就一定进入换登/受阻流程，绝不回退到旧会话。
// 地址栏清理失败时 token 已被替换为空串：用空串请求后端撤销旧会话，并停在该受阻态。
function handleEntry(entry) {
  if (!entry?.present) return false
  const cleanupFailed = Boolean(entry.cleanupFailed)
  const blocked = cleanupFailed || entry.ambiguous || entry.empty
  void exchangeEntry(entry.token, {
    blocked,
    blockedMessage: cleanupFailed ? ENTRY_CLEANUP_FAILED_MESSAGE : BLOCKED_ENTRY_MESSAGE,
  })
  return true
}

async function runSessionCheck({ initial = false, wasChecking = false } = {}) {
  const request = beginRequest('session')
  try {
    const { session: payload, uploadSessionTag: tag } = await fetchAuthSessionWithTag(request.controller.signal)
    const session = normalizeSession(payload)
    if (!isCurrent(request)) return
    if (session.state === 'anonymous') {
      const wasAuthenticated = state.value === 'authenticated'
      applySession(session, '')
      if (wasAuthenticated) {
        notice.value = `登录已失效，${GOC_ENTRY_HINT}`
        publishAuthChange('expired')
      } else {
        notice.value = ''
      }
      return
    }
    applySession(session, tag)
    notice.value = ''
  } catch (error) {
    if (!isCurrent(request) || isCanceledRequest(error)) return
    if (error?.response?.status === 401) {
      const wasAuthenticated = state.value === 'authenticated'
      applySession({ state: 'anonymous' }, '')
      state.value = 'anonymous'
      notice.value = `登录已失效，${GOC_ENTRY_HINT}`
      if (wasAuthenticated) publishAuthChange('expired')
      return
    }
    if (/^Invalid session/.test(String(error?.message || ''))) {
      // 会话响应结构异常时按失败关闭：不把旧身份继续展示给用户。
      clearIdentity({ discardUploads: true })
      state.value = 'error'
      errorMessage.value = authErrorMessage(error)
      return
    }
    if (state.value === 'authenticated') {
      setTransientError(authErrorMessage(error))
      return
    }
    if (state.value === UPLOAD_TAG_MISSING_STATE) {
      // 标记缺失时后台查询失败只是还没恢复，不能把已登录用户说成匿名或已退出。
      return
    }
    if (initial || wasChecking) {
      state.value = 'error'
      errorMessage.value = authErrorMessage(error)
    } else {
      // 匿名页面的后台轮询失败不覆盖“请从 GOC 菜单进入”的稳定提示。
      state.value = 'anonymous'
      errorMessage.value = ''
    }
  } finally {
    finishRequest(request)
  }
}

function refreshSession({ force = false, initial = false } = {}) {
  if (!mounted || entryBlocked.value) return
  if (activeRequest?.kind === 'exchange' || activeRequest?.kind === 'logout') return
  if (!force && activeRequest?.kind === 'session') return
  const wasChecking = state.value === 'checking' || state.value === 'error'
  if (state.value === 'error') state.value = 'checking'
  errorMessage.value = ''
  return runSessionCheck({ initial, wasChecking })
}

function retryCheck() {
  if (busy.value || entryBlocked.value) return
  notice.value = ''
  state.value = 'checking'
  refreshSession({ force: true, initial: true })
}

async function signOut() {
  if (action.value) return
  const request = beginRequest('logout')
  action.value = 'logout'
  clearTransientError()
  try {
    const session = normalizeSession(await logoutPlatformSession(request.controller.signal))
    if (!isCurrent(request)) return
    if (session.state !== 'anonymous') {
      // 后端没给出匿名会话就说明会话可能仍然有效，不能对用户说已经退出。
      setTransientError('退出未完成，登录状态可能仍然有效，请稍后重试。')
      return
    }
    applySession(session, '')
    state.value = 'anonymous'
    notice.value = ''
    errorMessage.value = ''
    publishAuthChange('logout')
  } catch (error) {
    if (!isCurrent(request) || isCanceledRequest(error)) return
    if (error?.response?.status === 401) {
      // 只有明确的 401 才能认定平台会话已不存在，退出目标已经达成。
      applySession({ state: 'anonymous' }, '')
      state.value = 'anonymous'
      notice.value = ''
      errorMessage.value = ''
      publishAuthChange('logout')
      return
    }
    // 403 多半是来源校验未通过，会话可能仍然有效；其他失败也只是退出未完成，提示重试。
    setTransientError(authErrorMessage(error, { action: 'logout' }))
  } finally {
    finishRequest(request)
  }
}

function checkVisibleSession() {
  if (typeof document !== 'undefined' && document.hidden) return
  if (entryBlocked.value || action.value) return
  refreshSession()
}

function handleLocationChange() {
  const entry = rescanEntryToken()
  if (handleEntry(entry)) return
  checkVisibleSession()
}

function handlePageHide(event) {
  if (!event.persisted) return
  const interruptedExchange = activeRequest?.kind === 'exchange'
  cancelActiveRequest()
  clearTransientError()
  if (interruptedExchange) {
    // 换登被 BFCache 打断时不能丢下旧会话；宁可按失败处理，要求重新从 GOC 菜单进入。
    entryBlocked.value = true
    clearIdentity({ discardUploads: true })
    state.value = 'error'
    errorMessage.value = `登录未完成，${GOC_ENTRY_HINT}`
    notice.value = ''
    publishAuthChange('invalidated')
    return
  }
  if (state.value === 'authenticated') {
    // 只卸下工作台并等待 pageshow 重新校验；保留 identityKey 用于识别回来时是否已经换人。
    state.value = 'checking'
    errorMessage.value = ''
    notice.value = ''
  }
}

function handlePageShow(event) {
  if (!event.persisted) return
  const entry = rescanEntryToken()
  if (handleEntry(entry)) return
  if (entryBlocked.value) return
  if (state.value === 'error') state.value = 'checking'
  refreshSession({ force: true, initial: state.value === 'checking' })
}

function handleOtherTabAuthChange() {
  if (!mounted || entryBlocked.value || action.value === 'exchange' || action.value === 'logout') return
  refreshSession({ force: true })
}

function handleStorage(event) {
  if (event.key === AUTH_EVENT_KEY && event.newValue) handleOtherTabAuthChange()
}

onMounted(() => {
  mounted = true
  try {
    if (typeof BroadcastChannel === 'function') {
      channel = new BroadcastChannel('smc-auth')
      channel.onmessage = handleOtherTabAuthChange
    }
  } catch {
    channel = null
  }
  unobserve = observeBusinessAuthFailure(() => {
    if (entryBlocked.value || action.value) return
    refreshSession({ force: true })
  })
  window.addEventListener('storage', handleStorage)
  // 上传 409 UPLOAD_SESSION_CHANGED 复用的就是这条已有的会话监听。
  window.addEventListener(AUTH_SESSION_REFRESH_EVENT, handleOtherTabAuthChange)
  document.addEventListener('visibilitychange', checkVisibleSession)
  window.addEventListener('focus', checkVisibleSession)
  window.addEventListener('popstate', handleLocationChange)
  window.addEventListener('pagehide', handlePageHide)
  window.addEventListener('pageshow', handlePageShow)
  timer = window.setInterval(checkVisibleSession, SESSION_POLL_MS)

  const entry = takeEntryToken()
  if (!handleEntry(entry)) refreshSession({ force: true, initial: true })
})

onBeforeUnmount(() => {
  mounted = false
  cancelActiveRequest()
  clearTransientError()
  unobserve?.()
  if (timer !== null) window.clearInterval(timer)
  try { channel?.close() } catch { /* ignore */ }
  channel = null
  window.removeEventListener('storage', handleStorage)
  window.removeEventListener(AUTH_SESSION_REFRESH_EVENT, handleOtherTabAuthChange)
  document.removeEventListener('visibilitychange', checkVisibleSession)
  window.removeEventListener('focus', checkVisibleSession)
  window.removeEventListener('popstate', handleLocationChange)
  window.removeEventListener('pagehide', handlePageHide)
  window.removeEventListener('pageshow', handlePageShow)
})
</script>

<style scoped>
.auth-checking {
  background:
    radial-gradient(ellipse 68% 46% at 50% 0%, rgba(219, 234, 254, 0.72), transparent 72%),
    radial-gradient(circle at 88% 88%, rgba(237, 233, 254, 0.45), transparent 52%),
    var(--color-canvas);
}
</style>
