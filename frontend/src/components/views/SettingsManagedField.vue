<template>
  <!-- 容器托管的只读字段：独立于输入、开关、恢复与备用值，不产生草稿或待生效状态 -->
  <div
    :id="`setting-${field.key}-field`"
    tabindex="-1"
    class="settings-managed-field"
    :class="field.status === 'deprecated' && 'opacity-65'"
    :data-managed-by="managedBy || 'other'"
  >
    <div class="flex min-w-0 flex-wrap items-center gap-1.5">
      <span class="settings-readonly-badge" title="只读字段">
        <Lock :size="11" />
        <span class="sr-only">只读</span>
      </span>
      <span class="settings-managed-field__label">{{ field.label || field.key }}</span>
      <span v-if="sourceLabel" class="settings-managed-tag">
        <span class="settings-managed-tag__prefix">来源</span>{{ sourceLabel }}
      </span>
      <span v-if="statusText" class="settings-managed-tag settings-managed-tag--warn">{{ statusText }}</span>
    </div>

    <p class="settings-managed-field__value" :class="{ 'is-muted': valueMuted, 'is-mono': valueMono }">
      {{ valueText }}
    </p>

    <p class="settings-managed-field__meta">
      <code class="font-mono text-[11px] text-slate-400 [overflow-wrap:anywhere]">{{ field.key }}</code>
      <span v-if="valueNote"> · {{ valueNote }}</span>
    </p>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Lock } from 'lucide-vue-next'
import {
  settingsFieldManagedBy, settingsFieldStatusLabel, settingsManagedByLabel,
} from '../../composables/useSettings'

const props = defineProps({ field: { type: Object, required: true } })

const managedBy = computed(() => settingsFieldManagedBy(props.field))
// source 描述后端配置解析结果，无法代表独立前端容器或构建产物。
const sourceLabel = computed(() => settingsManagedByLabel(managedBy.value))
const statusText = computed(() => settingsFieldStatusLabel(props.field))
const valueMono = computed(() => (
  !props.field.secret
  && managedBy.value !== 'frontend'
  && managedBy.value !== 'build'
  && /(?:^|_)(?:URL|PATH|DIR|HOST)(?:_|$)/.test(props.field.key)
))
const valueNote = computed(() => (props.field.secret ? '页面不回显内容' : ''))

// 只读项只按后端给出的 value 展示：前端容器字段不展示默认值，构建记录只认严格布尔。
const valueText = computed(() => {
  const field = props.field
  if (field.secret) return field.secret_configured === true ? '已配置' : '未配置'
  if (managedBy.value === 'frontend') return '请在前端容器查看'
  if (managedBy.value === 'build') {
    if (field.value === true) return '已启用'
    if (field.value === false) return '未启用'
    return '未知'
  }
  if (field.value === true) return '已启用'
  if (field.value === false) return '未启用'
  if (Array.isArray(field.value)) return field.value.length ? field.value.join('、') : '空值'
  if (field.value === '') return '空值'
  if (field.value == null) return '未记录'
  return String(field.value)
})

const valueMuted = computed(() => (
  (props.field.secret && props.field.secret_configured !== true)
  || managedBy.value === 'frontend'
  || (managedBy.value === 'build' && typeof props.field.value !== 'boolean')
  || (!props.field.secret && (props.field.value == null || props.field.value === ''))
))
</script>

<style scoped>
.settings-managed-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
  padding: 9px 11px;
  border-radius: 10px;
  border: 1px solid rgba(226, 232, 240, 0.95);
  background: #f8fafc;
  scroll-margin: 24px;
}

.settings-managed-field:focus {
  border-color: #bfdbfe;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.14);
  outline: none;
}

.settings-managed-field__label {
  min-width: 0;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.45;
  color: #334155;
  overflow-wrap: anywhere;
}

.settings-managed-field__value {
  font-size: 13px;
  font-weight: 600;
  line-height: 1.5;
  color: #0f172a;
  overflow-wrap: anywhere;
}

.settings-managed-field__value.is-muted {
  font-weight: 500;
  color: #64748b;
}

.settings-managed-field__value.is-mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
}

.settings-managed-field__meta {
  font-size: 11.5px;
  line-height: 1.5;
  color: #94a3b8;
  overflow-wrap: anywhere;
}

.settings-readonly-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  flex-shrink: 0;
  border-radius: 9999px;
  background: #f1f5f9;
  border: 1px solid rgba(226, 232, 240, 0.95);
  color: #64748b;
}

.settings-managed-tag {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  height: 19px;
  padding: 0 7px;
  border-radius: 9999px;
  border: 1px solid rgba(226, 232, 240, 0.9);
  background: #ffffff;
  font-size: 11px;
  font-weight: 500;
  line-height: 1;
  color: #64748b;
  white-space: nowrap;
}

.settings-managed-tag__prefix {
  color: #94a3b8;
}

.settings-managed-tag--warn {
  border-color: #fde68a;
  background: #fffbeb;
  color: #b45309;
}

@media (max-width: 767px) {
  .settings-managed-field {
    padding: 9px 10px;
  }
}
</style>
