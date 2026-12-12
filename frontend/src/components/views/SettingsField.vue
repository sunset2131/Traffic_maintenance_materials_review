<template>
  <!-- 容器托管的只读字段：不渲染任何编辑控件，避免误入草稿或 .env 保存 -->
  <SettingsManagedField v-if="readOnly" :field="field" />

  <!-- 布尔开关：采用参考页 .settings-switch-row 浅灰圆角行样式 -->
  <div
    v-else-if="type === 'checkbox'"
    :id="`${inputId}-field`"
    tabindex="-1"
    class="settings-switch-row md:col-span-2"
    :class="[
      error && 'is-error',
      isDirty && !error && 'is-dirty',
      field.status === 'deprecated' && 'opacity-65',
    ]"
  >
    <div class="min-w-0 flex-1">
      <div class="flex flex-wrap items-center gap-1.5">
        <label :for="inputId" class="settings-field__label cursor-pointer">
          {{ field.label || field.key }}
        </label>
        <span class="source-tag" :class="sourceTagClass">{{ source }}</span>
        <span v-if="isDirty" class="source-tag source-tag--dirty">未保存</span>
        <span v-if="statusText" class="source-tag source-tag--warn">{{ statusText }}</span>
      </div>
      <p class="settings-field__hint mt-0.5">
        <code class="font-mono text-[11px] text-slate-400">{{ field.key }}</code>
        <template v-if="processSource"> · 现用值由部署环境控制，保存将更新 .env 备用值</template>
        <template v-if="restoring">
          · <span class="font-medium text-blue-600">保存时将恢复文件配置</span>
          <button :id="`${inputId}-undo`" type="button" class="settings-inline-link ml-1.5" :disabled="busy" @click="undo">撤销恢复</button>
        </template>
        <template v-else-if="canRestore">
          · <button type="button" class="settings-inline-link" :disabled="disabled" @click="restoreFile">清除设置覆盖</button>
        </template>
      </p>

      <!-- 非热生效或部署覆写时的当前/待生效对比 -->
      <dl v-if="!live || processSource" class="mt-2 grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
        <div class="settings-mini-tile">
          <dt class="text-[11px] text-slate-500">当前生效值</dt>
          <dd class="mt-0.5 font-semibold text-slate-800">{{ displayValue(field.value) }}</dd>
        </div>
        <div class="settings-mini-tile" :class="pending && 'is-pending'">
          <dt class="text-[11px]" :class="pending ? 'text-amber-700' : 'text-slate-500'">{{ processSource ? '文件备用值' : '待生效值' }}</dt>
          <dd class="mt-0.5 font-semibold" :class="pending ? 'text-amber-900' : 'text-slate-700'">{{ processSource ? standbyDisplay : nextDisplay }}</dd>
        </div>
      </dl>

      <p v-if="error" :id="errorId" class="mt-1.5 text-xs font-medium text-rose-600 [overflow-wrap:anywhere]">{{ error }}</p>
    </div>

    <label class="relative inline-flex shrink-0 items-center" :class="disabled || restoring ? 'cursor-not-allowed opacity-55' : 'cursor-pointer'">
      <input
        :id="inputId"
        type="checkbox"
        class="peer sr-only"
        :checked="editableValue"
        :aria-describedby="error ? errorId : undefined"
        :aria-invalid="Boolean(error)"
        :disabled="disabled || restoring"
        @change="update($event.target.checked)"
      >
      <span class="settings-switch-rail" :class="editableValue && 'is-checked'">
        <span class="settings-switch-knob" />
      </span>
    </label>
  </div>

  <!-- 常规字段（文本 / 数字 / 下拉选择 / 敏感凭证 / 多行）：无多余外框，直接平铺于 2 列网格 -->
  <div
    v-else
    :id="`${inputId}-field`"
    tabindex="-1"
    class="settings-field min-w-0"
    :class="[
      fullWidth && 'md:col-span-2',
      field.status === 'deprecated' && 'opacity-65',
    ]"
  >
    <!-- 顶部标签 + 来源胶囊（严格复刻参考页 Label + source-tag 同行排版） -->
    <div class="flex flex-wrap items-center gap-1.5">
      <label :for="inputId" class="settings-field__label [overflow-wrap:anywhere]">
        {{ field.label || field.key }}
      </label>
      <span class="source-tag" :class="sourceTagClass">{{ source }}</span>
      <span v-if="isDirty" class="source-tag source-tag--dirty">未保存</span>
      <span v-if="statusText" class="source-tag source-tag--warn">{{ statusText }}</span>
    </div>

    <!-- 敏感凭证输入框（直接内联输入 + 右侧显隐眼睛，无多余按钮） -->
    <template v-if="field.secret">
      <div class="relative flex items-center">
        <input
          :id="inputId"
          :type="showSecret ? 'text' : 'password'"
          autocomplete="new-password"
          spellcheck="false"
          class="settings-input settings-input--secret w-full"
          :class="[error && 'is-error', isDirty && !error && 'is-dirty']"
          :aria-describedby="error ? errorId : undefined"
          :aria-invalid="Boolean(error)"
          :disabled="disabled || restoring"
          :value="editableValue"
          :placeholder="locked ? '由部署环境维护，不能在此修改' : (field.secret_configured ? '已配置，留空表示不修改' : '未配置，输入新密钥或密码')"
          @input="onSecretInput($event.target.value)"
        >
        <button
          type="button"
          class="absolute right-2 inline-flex size-6 items-center justify-center rounded-md text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          :aria-label="showSecret ? '隐藏输入内容' : '显示输入内容'"
          :disabled="disabled || restoring"
          @click="showSecret = !showSecret"
        >
          <EyeOff v-if="showSecret" :size="14" />
          <Eye v-else :size="14" />
        </button>
      </div>
    </template>

    <!-- 下拉选项框（自定义弹层样式，支持预设枚举 & 可选自定义输入） -->
    <div v-else-if="selectConfig" class="space-y-1.5">
      <SettingsSelect
        :id="!customMode ? inputId : ''"
        :model-value="selectDisplayValue"
        :options="dropdownOptions"
        :numeric="type === 'number'"
        :error="Boolean(error)"
        :dirty="isDirty"
        :aria-describedby="error ? errorId : ''"
        :aria-invalid="Boolean(error)"
        :disabled="disabled || restoring"
        @change="onSelectChange"
      />

      <input
        v-if="customMode"
        :id="inputId"
        type="text"
        class="settings-input w-full"
        :class="[type === 'number' && 'num', error && 'is-error', isDirty && !error && 'is-dirty']"
        spellcheck="false"
        :inputmode="type === 'number' ? 'decimal' : undefined"
        :value="editableValue"
        :placeholder="selectConfig.customPlaceholder || '输入自定义值'"
        :aria-describedby="error ? errorId : undefined"
        :aria-invalid="Boolean(error)"
        :disabled="disabled || restoring"
        @input="update($event.target.value)"
      >
    </div>

    <!-- 多行列表 -->
    <textarea
      v-else-if="type === 'list'"
      :id="inputId"
      class="settings-input settings-textarea w-full resize-y font-mono text-[13px] leading-relaxed"
      :class="[error && 'is-error', isDirty && !error && 'is-dirty']"
      rows="2"
      spellcheck="false"
      :value="editableValue"
      :aria-describedby="error ? errorId : undefined"
      :aria-invalid="Boolean(error)"
      :disabled="disabled || restoring"
      placeholder="每行填写一项"
      @input="update($event.target.value)"
    />

    <!-- 单行文本 / URL / 路径 / 数字 -->
    <input
      v-else
      :id="inputId"
      type="text"
      class="settings-input w-full"
      :class="[
        type === 'number' && 'num',
        isWideText && 'font-mono text-[13px]',
        error && 'is-error',
        isDirty && !error && 'is-dirty',
      ]"
      spellcheck="false"
      :inputmode="type === 'number' ? 'decimal' : undefined"
      :value="editableValue"
      :aria-describedby="error ? errorId : undefined"
      :aria-invalid="Boolean(error)"
      :disabled="disabled || restoring"
      @input="update($event.target.value)"
    >

    <!-- 底部简洁提示行（env 键名 / 密钥提示 / 数值范围 / 清除覆盖蓝链） -->
    <p class="settings-field__hint flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
      <KeyRound v-if="field.secret" :size="11" class="shrink-0 text-slate-400" />
      <template v-if="field.secret">
        <span v-if="locked">由部署环境维护，页面不会回显。</span>
        <span v-else>{{ field.secret_configured ? '服务端已保存密钥，页面不会回显。' : '尚未保存密钥。' }}</span>
        <code class="font-mono text-[11px] text-slate-400">{{ field.key }}</code>
      </template>
      <template v-else>
        <code class="font-mono text-[11px] text-slate-400">{{ field.key }}</code>
        <span v-if="rangeHint" class="num">· {{ rangeHint }}</span>
      </template>
      <span v-if="locked && !field.secret">· 由部署环境锁定，不能在此修改</span>
      <span v-else-if="processSource">· 现用值由部署环境控制，保存将更新 .env 备用值</span>
      <template v-if="restoring">
        <span class="font-medium text-blue-600">· 保存时将恢复文件配置</span>
        <button :id="`${inputId}-undo`" type="button" class="settings-inline-link" :disabled="busy" @click="undo">撤销恢复</button>
      </template>
      <button v-else-if="canRestore" type="button" class="settings-inline-link" :disabled="disabled" @click="restoreFile">
        清除设置覆盖
      </button>
      <button v-else-if="field.secret && isDirty" type="button" class="settings-inline-link" :disabled="busy" @click="undo">
        清空输入
      </button>
    </p>

    <!-- 非热生效或部署覆写时的当前/待生效对比 -->
    <dl v-if="!live || processSource" class="mt-1 grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
      <div class="settings-mini-tile">
        <dt class="text-[11px] text-slate-500">当前生效值</dt>
        <dd class="mt-0.5 font-semibold text-slate-800 [overflow-wrap:anywhere]" :class="isWideText && 'font-mono text-[12px]'">
          {{ field.secret ? secretStatus : displayValue(field.value) }}
        </dd>
      </div>
      <div class="settings-mini-tile" :class="pending && 'is-pending'">
        <dt class="text-[11px]" :class="pending ? 'text-amber-700' : 'text-slate-500'">{{ processSource ? '文件备用值' : '待生效值' }}</dt>
        <dd class="mt-0.5 font-semibold [overflow-wrap:anywhere]" :class="[pending ? 'text-amber-900' : 'text-slate-700', isWideText && 'font-mono text-[12px]']">
          {{ processSource ? standbyDisplay : nextDisplay }}
        </dd>
      </div>
    </dl>

    <!-- 字段错误 -->
    <p v-if="error" :id="errorId" class="mt-0.5 text-xs font-medium text-rose-600 [overflow-wrap:anywhere]">
      {{ error }}
    </p>
  </div>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { Eye, EyeOff, KeyRound } from 'lucide-vue-next'
import SettingsManagedField from './SettingsManagedField.vue'
import SettingsSelect from './SettingsSelect.vue'
import {
  documentServiceFieldLocked, isDocumentServiceField, settingsFieldReadOnly, settingsFieldSelectConfig,
  settingsFieldStatusLabel, settingsFieldType, settingsFieldValue, settingsPending, settingsSourceLabel,
} from '../../composables/useSettings'

const CUSTOM_OPTION_VALUE = '__custom__'

const props = defineProps({
  field: { type: Object, required: true },
  draft: { type: Object, default: undefined },
  error: { type: String, default: '' },
  busy: { type: Boolean, default: false },
  forceLocked: { type: Boolean, default: undefined },
})
const emit = defineEmits(['change'])

const showSecret = ref(false)
const customMode = ref(false)

const PENDING_LABELS = {
  restart: '待重启生效',
  rebuild: '待重建生效',
  restart_and_rebuild: '待重启并重建',
}

const live = computed(() => props.field.apply_action === 'live')
const inputId = computed(() => `setting-${props.field.key}`)
const errorId = computed(() => `${inputId.value}-error`)
const readOnly = computed(() => settingsFieldReadOnly(props.field))
const locked = computed(() => props.forceLocked ?? documentServiceFieldLocked(props.field))
const type = computed(() => settingsFieldType(props.field))
const source = computed(() => locked.value ? '部署锁定' : settingsSourceLabel(props.field.source))
const selectConfig = computed(() => {
  if (props.field.secret || type.value === 'checkbox' || type.value === 'list') return null
  return settingsFieldSelectConfig(props.field)
})
const isWideText = computed(() => !selectConfig.value && /(?:^|_)(?:URL|PATH|DIR|MAP)(?:_|$)/.test(props.field.key) && type.value === 'text')
const fullWidth = computed(() =>
  Boolean(props.error)
  || isWideText.value
  || type.value === 'list'
  || props.field.key.endsWith('_BASE_URL')
  || props.field.key === 'DATABASE_URL'
  || props.field.key === 'VITE_API_PROXY_TARGET'
  || isDocumentServiceField(props.field),
)
const editableValue = computed(() => props.draft?.action === 'set' ? props.draft.value : settingsFieldValue(props.field))
const processSource = computed(() => source.value === '部署环境')
const disabled = computed(() => props.busy || locked.value || props.field.status === 'deprecated')
const canRestore = computed(() => (
  live.value && !locked.value && source.value === '页面设置' && props.field.status !== 'deprecated'
))
const restoring = computed(() => props.draft?.action === 'restore_file')
const secretStatus = computed(() => props.field.secret_configured ? '已配置' : '未配置')
const pending = computed(() => settingsPending(props.field))

const isDirty = computed(() => {
  if (!props.draft) return false
  if (props.draft.action === 'restore_file') return true
  if (props.field.secret) return Boolean(String(props.draft.value || '').trim())
  return props.draft.value !== settingsFieldValue(props.field)
})

const sourceTagClass = computed(() => {
  if (locked.value) return 'source-tag--locked'
  if (source.value === '页面设置') return 'source-tag--override'
  if (source.value === '部署环境') return 'source-tag--process'
  return 'source-tag--default'
})

const standbyDisplay = computed(() => {
  if (props.field.file_value_error) return '文件值无效'
  if (props.field.secret) return props.field.file_secret_configured ? '已配置' : '未配置'
  return props.field.file_value == null ? '—' : displayValue(props.field.file_value)
})

const statusText = computed(() => {
  if (pending.value) return PENDING_LABELS[props.field.apply_action]
  return settingsFieldStatusLabel(props.field)
})

const nextDisplay = computed(() => {
  if (!pending.value) return '—'
  if (props.field.secret) {
    if (props.field.next_secret_configured === true) return '下次生效时已配置'
    if (props.field.next_secret_configured === false) return '下次生效时未配置'
    return '凭证变更待生效'
  }
  return displayValue(props.field.next_value)
})

const hasPresetValue = (val) => {
  const cfg = selectConfig.value
  if (!cfg) return false
  return cfg.options.some((opt) => opt.value === String(val ?? ''))
}

const resolvedSelectOptions = computed(() => {
  const cfg = selectConfig.value
  if (!cfg) return []
  const currentStr = String(editableValue.value ?? '')
  if (!cfg.allowCustom && currentStr && !cfg.options.some((opt) => opt.value === currentStr)) {
    return [{ value: currentStr, label: `${currentStr}（当前值）` }, ...cfg.options]
  }
  return cfg.options
})

const dropdownOptions = computed(() => {
  const opts = resolvedSelectOptions.value
  if (!selectConfig.value?.allowCustom) return opts
  return [...opts, { value: CUSTOM_OPTION_VALUE, label: '自定义输入…' }]
})

const selectDisplayValue = computed(() => {
  if (!selectConfig.value) return ''
  const currentStr = String(editableValue.value ?? '')
  if (customMode.value) return CUSTOM_OPTION_VALUE
  if (hasPresetValue(currentStr)) return currentStr
  return selectConfig.value.allowCustom ? CUSTOM_OPTION_VALUE : currentStr
})

const rangeHint = computed(() => {
  if (type.value !== 'number') return ''
  const min = props.field.minimum
  const max = props.field.maximum
  if (typeof min === 'number' && typeof max === 'number') return `${min}–${max}`
  if (typeof min === 'number') return `≥ ${min}`
  if (typeof max === 'number') return `≤ ${max}`
  return ''
})

watch(
  [() => props.field.key, () => props.draft, editableValue],
  ([_key, draft, val], oldValues = []) => {
    const prevDraft = oldValues[1]
    const cfg = selectConfig.value
    if (!cfg || !cfg.allowCustom) {
      customMode.value = false
      return
    }
    const str = String(val ?? '')
    if (!hasPresetValue(str)) {
      customMode.value = true
    } else if (draft === undefined && prevDraft !== undefined) {
      customMode.value = false
    }
  },
  { immediate: true },
)

async function onSelectChange(selected) {
  if (selected === CUSTOM_OPTION_VALUE) {
    customMode.value = true
    await nextTick()
    const input = document.getElementById(inputId.value)
    input?.focus()
    input?.select?.()
    return
  }
  customMode.value = false
  update(selected)
}

function onSecretInput(value) {
  if (!value) {
    emit('change', undefined)
    return
  }
  update(value)
}

function displayValue(value) {
  if (value === true) return '启用'
  if (value === false) return '停用'
  if (value == null || value === '') return '空'
  return Array.isArray(value) ? value.join('、') : String(value)
}

function update(value) {
  emit('change', { action: 'set', value })
}

async function restoreFile() {
  showSecret.value = false
  emit('change', { action: 'restore_file' })
  await nextTick()
  document.getElementById(`${inputId.value}-undo`)?.focus()
}

async function undo() {
  showSecret.value = false
  emit('change', undefined)
  await nextTick()
  document.getElementById(inputId.value)?.focus()
}
</script>

<style scoped>
.settings-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.settings-field__label {
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.45;
  color: #334155;
}

.settings-field__hint {
  font-size: 12px;
  line-height: 1.55;
  color: #64748b;
}

.settings-inline-link {
  background: transparent;
  border: 0;
  padding: 0;
  font-size: 12px;
  font-weight: 500;
  color: #2563eb;
  text-decoration: underline;
  text-underline-offset: 2px;
}

.settings-inline-link:hover:not(:disabled) {
  color: #1d4ed8;
}

.settings-inline-link:disabled {
  opacity: 0.45;
}

.source-tag {
  display: inline-flex;
  align-items: center;
  height: 19px;
  padding: 0 7px;
  border-radius: 9999px;
  font-size: 11px;
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
}

.source-tag--override {
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #2563eb;
}

.source-tag--process {
  background: #f5f3ff;
  border: 1px solid #ddd6fe;
  color: #6d28d9;
}

.source-tag--default {
  background: #f8fafc;
  border: 1px solid rgba(226, 232, 240, 0.9);
  color: #64748b;
}

.source-tag--dirty {
  background: #eff6ff;
  border: 1px solid #93c5fd;
  color: #1d4ed8;
  font-weight: 600;
}

.source-tag--locked {
  background: #fffbeb;
  border: 1px solid #fde68a;
  color: #b45309;
}

.source-tag--warn {
  background: #fffbeb;
  border: 1px solid #fde68a;
  color: #b45309;
}

.settings-input {
  height: 36px;
  border: 1px solid rgba(226, 232, 240, 0.95);
  border-radius: 8px;
  background: #ffffff;
  padding: 0 11px;
  color: #0f172a;
  font-size: 13.5px;
  overflow-wrap: anywhere;
  transition: box-shadow 150ms ease, background-color 150ms ease;
}

.settings-input--secret {
  padding-right: 36px;
}

.settings-textarea {
  height: auto;
  min-height: 58px;
  padding: 7px 11px;
}

.settings-input::placeholder {
  color: #94a3b8;
}

.settings-input:hover:not(:disabled):not(:focus) {
  border-color: #cbd5e1;
}

.settings-input:focus {
  border-color: #2563eb;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
  outline: none;
}

.settings-input.is-dirty:not(:focus) {
  border-color: #93c5fd;
  background: #fcfdff;
}

.settings-input.is-error {
  border-color: #fda4af;
  background: #fffafb;
}

.settings-input:disabled {
  background: #f8fafc;
  border-color: rgba(226, 232, 240, 0.8);
  color: #94a3b8;
}

.settings-switch-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 11px 14px;
  border-radius: 12px;
  background: #f8fafc;
  border: 1px solid rgba(241, 245, 249, 0.95);
}

.settings-switch-row.is-dirty {
  background: #f8fbff;
  border-color: #bfdbfe;
}

.settings-switch-row.is-error {
  background: #fff5f6;
  border-color: #fecdd3;
}

.settings-switch-rail {
  position: relative;
  display: inline-flex;
  align-items: center;
  width: 34px;
  height: 20px;
  padding: 2px;
  border-radius: 9999px;
  background: rgba(15, 23, 42, 0.16);
  transition: background-color 150ms ease, box-shadow 150ms ease;
}

.settings-switch-rail.is-checked {
  background: #2563eb;
}

.peer:focus-visible + .settings-switch-rail {
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.22);
}

.settings-switch-knob {
  display: inline-block;
  width: 16px;
  height: 16px;
  border-radius: 9999px;
  background: #ffffff;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.2);
  transform: translateX(0);
  transition: transform 150ms ease;
}

.settings-switch-rail.is-checked .settings-switch-knob {
  transform: translateX(14px);
}

.settings-mini-tile {
  min-width: 0;
  border-radius: 10px;
  border: 1px solid rgba(241, 245, 249, 0.95);
  background: #f8fafc;
  padding: 8px 11px;
}

.settings-mini-tile.is-pending {
  border-color: #fde68a;
  background: #fffbeb;
}
</style>
