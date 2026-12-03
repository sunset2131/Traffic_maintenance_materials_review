<template>
  <App
    v-if="state === 'authenticated'"
    v-show="!changingPassword"
    :username="username"
    @change-password="openPasswordChange"
    @logout="signOut"
  />
  <AuthForm
    v-if="formMode"
    :key="formMode"
    :mode="formMode"
    :username="username"
    :busy="Boolean(action)"
    :error="formError"
    :notice="notice"
    :notice-tone="noticeTone"
    @submit="submitForm"
    @clear-error="clearFormError"
    @cancel="closePasswordChange"
    @logout="signOut"
  />
  <main v-else-if="state === 'checking'" class="auth-checking flex h-full overflow-y-auto px-4 py-8">
    <section
      class="m-auto w-full max-w-[380px] rounded-[20px] border border-white/90 bg-white/90 p-7 text-center shadow-[0_1px_2px_rgba(15,23,42,0.04),0_20px_44px_-20px_rgba(15,23,42,0.16)] backdrop-blur-md"
      aria-label="登录状态校验"
    >
      <div class="mx-auto mb-4 flex h-11 w-11 items-center justify-center rounded-2xl border border-blue-200/70 bg-blue-50/90 text-[color:var(--color-primary-dark)] shadow-xs">
        <AlertCircle v-if="checkError" :size="20" class="text-rose-500" aria-hidden="true" />
        <ShieldCheck v-else :size="20" aria-hidden="true" />
      </div>
      <p class="text-[15px] font-bold tracking-tight text-slate-900">纳管材料预审平台</p>

      <template v-if="checkError">
        <p role="alert" class="mt-3 rounded-[var(--radius-ctl)] border border-rose-200/80 bg-rose-50/85 px-3.5 py-2.5 text-left text-xs leading-5 text-rose-700">
          {{ checkError }}
        </p>
        <button type="button" class="btn btn-primary mt-4 h-10 w-full justify-center text-sm" @click="refreshSession(true)">
          <RefreshCw :size="14" aria-hidden="true" />
          重新检查连接
        </button>
      </template>

      <p v-else role="status" class="mt-3 inline-flex items-center justify-center gap-2 text-xs font-medium text-slate-500">
        <LoaderCircle :size="14" class="animate-spin text-blue-500" aria-hidden="true" />
        正在校验登录状态…
      </p>
    </section>
  </main>

  <Transition name="fade-up">
    <div
      v-if="state === 'authenticated' && !changingPassword && formError"
      role="alert"
      class="glass-panel fixed right-5 bottom-5 z-50 flex max-w-md items-center gap-3 rounded-2xl border border-rose-200/80 px-4 py-3 text-sm text-rose-800 shadow-[var(--shadow-pop)]"
    >
      <AlertCircle :size="17" class="shrink-0 text-rose-500" aria-hidden="true" />
      <span class="min-w-0 flex-1 leading-5">{{ formError }}</span>
      <button
        type="button"
        class="btn btn-ghost h-7 w-7 shrink-0 p-0 text-slate-400 hover:text-slate-600"
        aria-label="关闭提示"
        @click="clearFormError"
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
  changeAdminPassword, fetchAuthSession, loginAdmin, logoutAdmin, observeBusinessAuthFailure,
} from '../../api'
import AuthForm from './AuthForm.vue'

const App = defineAsyncComponent(() => import('../../App.vue'))
const states = ['anonymous', 'password_change_required', 'authenticated']
const state = ref('checking')
const username = ref('admin')
const changingPassword = ref(false)
const formError = ref('')
const checkError = ref('')
const notice = ref('')
const noticeTone = ref('info')
const action = ref('')
let check = null
let timer = null
let errorToastTimer = null
let unobserve = null
let stateBeforeCache = null

const formMode = computed(() => {
  if (state.value === 'anonymous') return 'login'
  if (state.value === 'password_change_required') return 'initial'
  if (state.value === 'authenticated' && changingPassword.value) return 'change'
  return ''
})

function clearErrorToastTimer() {
  if (errorToastTimer !== null) {
    window.clearTimeout(errorToastTimer)
    errorToastTimer = null
  }
}

function clearFormError() {
  clearErrorToastTimer()
  formError.value = ''
}

function setTransientAuthError(message) {
  clearErrorToastTimer()
  formError.value = message
  if (state.value === 'authenticated' && !changingPassword.value && message) {
    errorToastTimer = window.setTimeout(() => {
      formError.value = ''
      errorToastTimer = null
    }, 6000)
  }
}

function applySession(session, { previous = state.value, expiredNotice = true, customNotice = '', customTone = 'info' } = {}) {
  if (!states.includes(session?.state)) throw new Error('Invalid session response')
  if (session.state !== previous) {
    changingPassword.value = false
    clearFormError()
    if (customNotice) {
      notice.value = customNotice
      noticeTone.value = customTone
    } else if (
      expiredNotice
      && session.state === 'anonymous'
      && (previous === 'authenticated' || previous === 'password_change_required')
    ) {
      notice.value = '登录已过期，请重新登录。'
      noticeTone.value = 'info'
    } else {
      notice.value = ''
      noticeTone.value = 'info'
    }
  } else if (customNotice) {
    notice.value = customNotice
    noticeTone.value = customTone
  }
  state.value = session.state
  username.value = session.username || 'admin'
  checkError.value = ''
}

function stopCheck() {
  check?.controller.abort()
  check = null
}

function refreshSession(strict = false) {
  if (action.value) return
  if (check) {
    check.strict ||= strict
    return
  }
  const request = { controller: new AbortController(), strict }
  check = request
  checkError.value = ''
  fetchAuthSession(request.controller.signal).then((session) => {
    if (check !== request) return
    applySession(session, { previous: stateBeforeCache ?? state.value })
    stateBeforeCache = null
  }).catch((error) => {
    if (check !== request || (!request.strict && state.value !== 'checking')) return
    stateBeforeCache ??= state.value
    state.value = 'checking'
    checkError.value = error.response?.data?.detail?.code === 'AUTH_HTTPS_REQUIRED'
      ? '请使用 HTTPS 地址访问平台。首次登录请从服务器本机打开。'
      : '暂时无法确认登录状态，请检查网络后重试。'
  }).finally(() => {
    if (check === request) check = null
  })
}

function recheckBusinessSession() {
  refreshSession(true)
}

function checkVisibleSession() {
  if (!document.hidden && state.value !== 'anonymous') refreshSession()
}

function handlePageHide(event) {
  if (!event.persisted) return
  stopCheck()
  stateBeforeCache = state.value
  state.value = 'checking'
  changingPassword.value = false
  clearFormError()
}

function handlePageShow(event) {
  if (event.persisted) refreshSession(true)
}

function openPasswordChange() {
  if (action.value) return
  clearFormError()
  notice.value = ''
  changingPassword.value = true
}

function closePasswordChange() {
  if (action.value) return
  changingPassword.value = false
  clearFormError()
}

function authError(error, mode) {
  const status = error.response?.status
  const detail = error.response?.data?.detail
  const code = detail?.code
  if (code === 'AUTH_CURRENT_PASSWORD_INVALID') return '当前密码不正确。'
  if (code === 'AUTH_BOOTSTRAP_LOCAL_ONLY') return '请在服务器本机登录并修改初始或临时密码。'
  if (status === 429) return '操作过于频繁，请稍后重试。'
  if (mode === 'login' && status === 401) return '账号或密码错误。'
  if (status === 401) return '登录已过期，请重新登录。'
  if (status === 403) return '当前入口无法执行此操作，请确认使用 HTTPS 和平台页面。'
  if (code === 'AUTH_PASSWORD_REUSED') return '新密码须与初始密码和当前密码不同。'
  if (code === 'AUTH_PASSWORD_LENGTH' || code === 'AUTH_PASSWORD_CASE') return detail.message
  if (status === 400 || status === 422) return mode === 'login' ? '请检查账号和密码。' : '请检查新密码与确认输入。'
  if (status === 503) return '登录服务暂不可用，请联系服务器管理员。'
  return mode === 'logout' ? '退出失败，请检查网络后重试。' : '操作暂未完成，请检查网络后重试。'
}

async function submitForm(payload) {
  const mode = formMode.value
  if (!mode || action.value) return
  stopCheck()
  action.value = mode
  clearFormError()
  notice.value = ''
  let checkAfterError = false
  try {
    const session = mode === 'login' ? await loginAdmin(payload) : await changeAdminPassword(payload)
    applySession(session, {
      expiredNotice: false,
      customNotice: mode === 'change' ? '密码已修改，请使用新密码登录。' : '',
      customTone: mode === 'change' ? 'ok' : 'info',
    })
  } catch (error) {
    formError.value = authError(error, mode)
    checkAfterError = mode !== 'login' && [401, 403].includes(error.response?.status)
  } finally {
    action.value = ''
    if (checkAfterError) refreshSession(true)
  }
}

async function signOut() {
  if (action.value) return
  stopCheck()
  action.value = 'logout'
  clearFormError()
  let checkAfterError = false
  try {
    applySession(await logoutAdmin(), { expiredNotice: false })
  } catch (error) {
    setTransientAuthError(authError(error, 'logout'))
    checkAfterError = true
  } finally {
    action.value = ''
    if (checkAfterError) refreshSession(true)
  }
}

onMounted(() => {
  unobserve = observeBusinessAuthFailure(recheckBusinessSession)
  document.addEventListener('visibilitychange', checkVisibleSession)
  window.addEventListener('focus', checkVisibleSession)
  window.addEventListener('popstate', checkVisibleSession)
  window.addEventListener('pagehide', handlePageHide)
  window.addEventListener('pageshow', handlePageShow)
  timer = window.setInterval(checkVisibleSession, 30000)
  refreshSession(true)
})

onBeforeUnmount(() => {
  stopCheck()
  clearErrorToastTimer()
  unobserve?.()
  window.clearInterval(timer)
  document.removeEventListener('visibilitychange', checkVisibleSession)
  window.removeEventListener('focus', checkVisibleSession)
  window.removeEventListener('popstate', checkVisibleSession)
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
