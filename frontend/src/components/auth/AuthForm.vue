<template>
  <main
    class="auth-page h-full overflow-y-auto px-4 py-6 sm:py-10"
    @keydown.esc="onEscape"
  >
    <section
      class="auth-card m-auto w-full max-w-[404px] rounded-[20px] border border-white/90 bg-white/92 p-6 shadow-[0_1px_2px_rgba(15,23,42,0.04),0_22px_48px_-22px_rgba(15,23,42,0.18)] backdrop-blur-md sm:p-8"
      aria-labelledby="auth-title"
    >
      <!-- 顶部平台标识与模式徽章 -->
      <header class="mb-5 flex items-center justify-between gap-3 border-b border-slate-100 pb-4 sm:mb-6">
        <div class="flex min-w-0 items-center gap-2.5">
          <span class="chip h-9.5 w-9.5 border border-blue-200/70 bg-blue-50/90 text-[color:var(--color-primary-dark)] shadow-2xs">
            <ShieldCheck :size="19" aria-hidden="true" />
          </span>
          <div class="min-w-0">
            <p class="truncate text-[14.5px] font-bold tracking-tight text-slate-900">纳管材料预审平台</p>
            <p class="truncate text-[11px] text-slate-400">交维材料 AI 审核工作台</p>
          </div>
        </div>
        <span class="auth-mode-pill" :class="modePillClass">{{ modeBadge }}</span>
      </header>

      <div>
        <h1 id="auth-title" class="text-[20px] font-bold tracking-[-0.02em] text-slate-900">{{ title }}</h1>
        <p class="mt-1 text-[13px] leading-5 text-slate-500">{{ subtitle }}</p>
      </div>

      <!-- 状态提醒（改密成功 / 登录过期） -->
      <div
        v-if="notice"
        class="mt-4 flex items-start gap-2 rounded-[var(--radius-ctl)] border px-3 py-2.5 text-[13px] leading-5"
        :class="noticeTone === 'ok'
          ? 'border-emerald-200/80 bg-emerald-50/85 text-emerald-800'
          : 'border-blue-200/80 bg-blue-50/85 text-blue-800'"
        role="status"
      >
        <CheckCircle2 v-if="noticeTone === 'ok'" :size="16" class="mt-0.5 shrink-0 text-emerald-600" aria-hidden="true" />
        <Info v-else :size="16" class="mt-0.5 shrink-0 text-blue-600" aria-hidden="true" />
        <span class="min-w-0 flex-1">{{ notice }}</span>
      </div>

      <form class="mt-5 space-y-4" novalidate @submit.prevent="submit">
        <!-- 账号输入（仅登录态显示） -->
        <div v-if="mode === 'login'">
          <label for="auth-username" class="mb-1.5 block text-[13px] font-semibold text-slate-700">账号</label>
          <div class="relative flex items-center">
            <UserRound :size="16" class="pointer-events-none absolute left-3 text-slate-400" aria-hidden="true" />
            <input
              id="auth-username"
              ref="usernameInput"
              v-model="account"
              class="auth-input auth-input--with-icon"
              name="username"
              placeholder="请输入管理员账号"
              autocomplete="username"
              autocapitalize="none"
              spellcheck="false"
              :aria-invalid="fieldError?.key === 'username' || undefined"
              :aria-describedby="fieldError?.key === 'username' ? 'auth-field-error' : undefined"
              required
              :disabled="busy"
              @input="onFieldInput"
            >
          </div>
          <p v-if="fieldError?.key === 'username'" id="auth-field-error" class="mt-1.5 text-xs font-medium text-rose-600" role="alert">
            {{ fieldError.message }}
          </p>
        </div>
        <input v-else type="hidden" name="username" autocomplete="username" :value="props.username">

        <!-- 密码字段组 -->
        <div v-for="field in fields" :key="field.key">
          <label :for="`auth-${field.key}`" class="mb-1.5 block text-[13px] font-semibold text-slate-700">{{ field.label }}</label>
          <div class="relative flex items-center">
            <component
              :is="field.key === 'new_password' || field.key === 'confirm_password' ? KeyRound : Lock"
              :size="16"
              class="pointer-events-none absolute left-3 text-slate-400"
              aria-hidden="true"
            />
            <input
              :id="`auth-${field.key}`"
              :ref="(element) => { inputs[field.key] = element }"
              v-model="values[field.key]"
              class="auth-input auth-input--with-icon auth-input--password"
              :type="shown[field.key] ? 'text' : 'password'"
              :name="field.key"
              :placeholder="field.placeholder"
              :autocomplete="field.auto"
              :aria-invalid="fieldError?.key === field.key || undefined"
              :aria-describedby="fieldError?.key === field.key ? 'auth-field-error' : field.key === 'new_password' ? 'auth-password-hint' : undefined"
              autocapitalize="none"
              spellcheck="false"
              required
              :disabled="busy"
              @input="onFieldInput"
            >
            <button
              type="button"
              class="absolute right-1.5 inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700 disabled:pointer-events-none disabled:opacity-45"
              :aria-label="`${shown[field.key] ? '隐藏' : '显示'}${field.label}`"
              :disabled="busy"
              @click="shown[field.key] = !shown[field.key]"
            >
              <EyeOff v-if="shown[field.key]" :size="16" aria-hidden="true" />
              <Eye v-else :size="16" aria-hidden="true" />
            </button>
          </div>

          <p v-if="fieldError?.key === field.key" id="auth-field-error" class="mt-1.5 text-xs font-medium text-rose-600" role="alert">
            {{ fieldError.message }}
          </p>

          <!-- 新密码实时规则校验清单 -->
          <div
            v-else-if="field.key === 'new_password'"
            id="auth-password-hint"
            class="mt-2 rounded-xl border border-slate-100 bg-slate-50/75 px-3 py-2"
          >
            <ul class="flex flex-wrap gap-x-3 gap-y-1 text-[11.5px]">
              <li
                v-for="rule in passwordChecks"
                :key="rule.key"
                class="inline-flex items-center gap-1 transition-colors"
                :class="rule.ok ? 'font-medium text-emerald-600' : 'text-slate-500'"
              >
                <CheckCircle2 v-if="rule.ok" :size="12" class="shrink-0" aria-hidden="true" />
                <Circle v-else :size="12" class="shrink-0 text-slate-300" aria-hidden="true" />
                <span>{{ rule.label }}</span>
              </li>
            </ul>
          </div>

          <!-- 确认密码实时一致反馈 -->
          <p
            v-else-if="field.key === 'confirm_password' && values.confirm_password"
            class="mt-1.5 inline-flex items-center gap-1 text-xs font-medium"
            :class="confirmMatched ? 'text-emerald-600' : 'text-amber-600'"
          >
            <CheckCircle2 v-if="confirmMatched" :size="13" aria-hidden="true" />
            <AlertCircle v-else :size="13" aria-hidden="true" />
            <span>{{ confirmMatched ? '两次输入的新密码一致' : '两次输入的新密码尚未一致' }}</span>
          </p>
        </div>

        <!-- 服务端错误提示 -->
        <div
          v-if="error"
          class="flex items-start gap-2 rounded-[var(--radius-ctl)] border border-rose-200/80 bg-rose-50/90 px-3 py-2.5 text-[13px] leading-5 text-rose-700"
          role="alert"
        >
          <AlertCircle :size="16" class="mt-0.5 shrink-0 text-rose-500" aria-hidden="true" />
          <span class="min-w-0 flex-1">{{ error }}</span>
        </div>

        <div class="space-y-2.5 pt-1">
          <button type="submit" class="btn btn-primary h-11 w-full justify-center text-[14px]" :disabled="busy">
            <LoaderCircle v-if="busy" :size="16" class="animate-spin" aria-hidden="true" />
            <span>{{ busy ? '正在处理…' : submitLabel }}</span>
          </button>
          <button
            v-if="mode !== 'login'"
            type="button"
            class="btn btn-soft h-10 w-full justify-center text-[13px]"
            :disabled="busy"
            @click="emit(mode === 'initial' ? 'logout' : 'cancel')"
          >
            {{ mode === 'initial' ? '退出登录' : '返回工作台' }}
          </button>
        </div>
      </form>
    </section>
  </main>
</template>

<script setup>
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import {
  AlertCircle, CheckCircle2, Circle, Eye, EyeOff, Info, KeyRound, LoaderCircle, Lock, ShieldCheck, UserRound,
} from 'lucide-vue-next'

const props = defineProps({
  mode: { type: String, required: true },
  username: { type: String, default: 'admin' },
  busy: { type: Boolean, default: false },
  error: { type: String, default: '' },
  notice: { type: String, default: '' },
  noticeTone: { type: String, default: 'info' },
})
const emit = defineEmits(['submit', 'clear-error', 'cancel', 'logout'])

const account = ref(props.username || 'admin')
const usernameInput = ref(null)
const values = reactive({ password: '', current_password: '', new_password: '', confirm_password: '' })
const shown = reactive({})
const inputs = {}
const fieldError = ref(null)

const title = computed(() => ({
  login: '登录工作台',
  initial: '设置新密码',
  change: '修改管理员密码',
})[props.mode])

const subtitle = computed(() => ({
  login: '请使用平台管理员账号登录以管理审核与台账。',
  initial: '首次登录须修改初始或临时密码后，方可进入工作台。',
  change: `当前账号：${props.username}。保存成功后将退出所有设备并重新登录。`,
})[props.mode])

const modeBadge = computed(() => ({
  login: '安全认证',
  initial: '首次初始化',
  change: '账号安全',
})[props.mode])

const modePillClass = computed(() => ({
  login: 'is-blue',
  initial: 'is-amber',
  change: 'is-slate',
})[props.mode])

const submitLabel = computed(() => ({
  login: '登录',
  initial: '保存并进入工作台',
  change: '保存并重新登录',
})[props.mode])

const fields = computed(() => {
  if (props.mode === 'login') {
    return [{ key: 'password', label: '密码', auto: 'current-password', placeholder: '请输入登录密码' }]
  }
  const next = [
    { key: 'new_password', label: '新密码', auto: 'new-password', placeholder: '输入 8–128 位含大小写字母的新密码' },
    { key: 'confirm_password', label: '确认新密码', auto: 'new-password', placeholder: '再次输入新密码以确认' },
  ]
  if (props.mode === 'change') {
    next.unshift({ key: 'current_password', label: '当前密码', auto: 'current-password', placeholder: '请输入当前使用中的密码' })
  }
  return next
})

const passwordChecks = computed(() => {
  const pwd = values.new_password
  const len = Array.from(pwd).length
  const checks = [
    { key: 'len', label: '8–128 位字符', ok: len >= 8 && len <= 128 },
    { key: 'upper', label: '含大写字母', ok: /[A-Z]/.test(pwd) },
    { key: 'lower', label: '含小写字母', ok: /[a-z]/.test(pwd) },
  ]
  if (props.mode === 'change') {
    checks.push({ key: 'diff', label: '不同于当前密码', ok: Boolean(pwd) && pwd !== values.current_password })
  }
  return checks
})

const confirmMatched = computed(() => Boolean(values.confirm_password) && values.new_password === values.confirm_password)

function clearFieldError() {
  fieldError.value = null
}

function onFieldInput() {
  clearFieldError()
  if (props.error) emit('clear-error')
}

function showFieldError(key, message) {
  fieldError.value = { key, message }
  if (key === 'username') {
    usernameInput.value?.focus()
  } else {
    inputs[key]?.focus()
  }
}

function onEscape() {
  if (props.mode === 'change' && !props.busy) emit('cancel')
}

function submit() {
  if (props.busy) return
  clearFieldError()
  if (props.mode === 'login') {
    const trimmed = account.value.trim()
    if (!trimmed) return showFieldError('username', '请输入账号。')
    if (!values.password) return showFieldError('password', '请输入密码。')
    emit('submit', { username: trimmed, password: values.password })
    return
  }
  const { current_password, new_password, confirm_password } = values
  if (props.mode === 'change' && !current_password) {
    return showFieldError('current_password', '请输入当前密码。')
  }
  const length = Array.from(new_password).length
  if (length < 8 || length > 128) return showFieldError('new_password', '请输入 8–128 个字符。')
  if (!/[A-Z]/.test(new_password) || !/[a-z]/.test(new_password)) {
    return showFieldError('new_password', '请输入至少一个大写和一个小写英文字母。')
  }
  if (new_password === 'admin') return showFieldError('new_password', '新密码不能使用默认初始密码。')
  if (props.mode === 'change' && new_password === current_password) {
    return showFieldError('new_password', '新密码不能与当前密码相同。')
  }
  if (new_password !== confirm_password) return showFieldError('confirm_password', '两次输入的新密码不一致。')
  emit('submit', {
    ...(props.mode === 'change' ? { current_password } : {}),
    new_password,
    confirm_password,
  })
}

onMounted(() => {
  if (!window.matchMedia('(pointer: fine)').matches) return
  if (props.mode === 'login' && !account.value.trim()) {
    usernameInput.value?.focus()
    return
  }
  inputs[fields.value[0].key]?.focus()
})

watch(() => props.error, async (message) => {
  if (!message.startsWith('账号或密码错误') && !message.startsWith('当前密码不正确')) return
  const key = props.mode === 'login' ? 'password' : 'current_password'
  shown[key] = false
  await nextTick()
  inputs[key]?.select()
})
</script>

<style scoped>
.auth-page {
  display: flex;
  background:
    radial-gradient(ellipse 68% 46% at 50% 0%, rgba(219, 234, 254, 0.72), transparent 72%),
    radial-gradient(circle at 88% 88%, rgba(237, 233, 254, 0.45), transparent 52%),
    var(--color-canvas);
}

.auth-card {
  flex-shrink: 0;
}

.auth-mode-pill {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 9px;
  border-radius: 9999px;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
  flex-shrink: 0;
}

.auth-mode-pill.is-blue {
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #2563eb;
}

.auth-mode-pill.is-amber {
  background: #fffbeb;
  border: 1px solid #fde68a;
  color: #b45309;
}

.auth-mode-pill.is-slate {
  background: #f1f5f9;
  border: 1px solid #e2e8f0;
  color: #475569;
}

.auth-input {
  display: block;
  width: 100%;
  height: 2.75rem;
  border: 1px solid rgba(203, 213, 225, 0.9);
  border-radius: var(--radius-ctl);
  background: #ffffff;
  padding: 0 0.75rem;
  color: #0f172a;
  font-size: 1rem;
  transition: border-color 150ms ease, box-shadow 150ms ease, background-color 150ms ease;
}

@media (min-width: 640px) {
  .auth-input {
    font-size: 0.875rem;
  }
}

.auth-input--with-icon {
  padding-left: 2.35rem;
}

.auth-input--password {
  padding-right: 2.85rem;
}

.auth-input::placeholder {
  color: #94a3b8;
}

.auth-input:hover:not(:disabled):not(:focus) {
  border-color: #94a3b8;
}

.auth-input:focus {
  border-color: #2563eb;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.14);
  outline: none;
}

.auth-input:disabled {
  background: #f8fafc;
  border-color: rgba(226, 232, 240, 0.85);
  color: #94a3b8;
}

.auth-input[aria-invalid='true'] {
  border-color: var(--color-bad);
  background: #fffafb;
}

.auth-input[aria-invalid='true']:focus {
  box-shadow: 0 0 0 3px rgba(244, 63, 94, 0.14);
}
</style>
