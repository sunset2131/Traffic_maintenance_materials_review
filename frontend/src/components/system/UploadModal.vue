<template>
  <AppModal
    :model-value="modelValue"
    width="xl"
    :title="title"
    :subtitle="subtitle"
    @update:model-value="closeModal"
  >
    <div class="flex flex-col gap-4">
      <div
        class="flex min-h-36 flex-col items-center justify-center rounded-[var(--radius-card)] border-2 border-dashed px-4 py-6 text-center transition-[background-color,box-shadow]"
        :class="dragActive
          ? 'border-blue-500 bg-blue-50/60 shadow-sm'
          : 'border-slate-200/90 bg-slate-50/50 hover:bg-white hover:border-slate-300'"
        @dragenter.prevent="dragActive = true"
        @dragover.prevent="dragActive = true"
        @dragleave.prevent="dragActive = false"
        @drop.prevent="onDrop"
      >
        <span class="chip h-12 w-12 border border-blue-500/20 bg-blue-500/10 text-blue-600 shadow-xs">
          <UploadCloud :size="24" />
        </span>
        <p class="mt-3 text-sm font-semibold text-slate-800">{{ file ? file.name : '拖入 ZIP，或点击选择文件' }}</p>
        <p class="mt-1 text-xs text-slate-400">仅支持 .zip 压缩包（内含 Word/Excel/PDF 架构、接口与运维材料）</p>
        <div class="mt-3.5 flex flex-wrap justify-center gap-2">
          <button type="button" class="btn h-8.5 px-3.5" :disabled="loading" @click="input?.click()">
            {{ file ? '更换文件' : '选择文件' }}
          </button>
        </div>
        <input ref="input" type="file" accept=".zip" class="hidden" @change="onPick">
      </div>

      <!-- 审核域决定检查项、目录匹配与清单路径，必须与材料一致；已有系统选择不同域即为域切换。 -->
      <div v-if="mode !== 'recheck'" class="rounded-[var(--radius-ctl)] border border-slate-200/80 bg-slate-50/50 px-3.5 py-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <p class="text-xs font-semibold text-slate-700">材料审核域</p>
          <span class="text-xs text-slate-400">
            {{ mode === 'new' ? '必选，决定审核规则与清单路径' : `当前 ${system?.domain || '—'} 域，选择其他域即为切换` }}
          </span>
        </div>
        <div class="mt-2 flex w-full overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs">
          <button
            v-for="option in domainOptions"
            :key="option.value"
            type="button"
            class="h-8 flex-1 rounded-[8px] text-xs font-medium transition-[background-color,color]"
            :class="domain === option.value ? 'bg-blue-600 text-white font-semibold shadow-xs' : 'text-slate-600 hover:bg-slate-100/80'"
            :disabled="loading"
            @click="domain = option.value"
          >
            {{ option.label }}
          </button>
        </div>
        <p class="mt-2 text-xs leading-5 text-slate-500">{{ domainHint }}</p>
      </div>

      <p v-else class="rounded-[var(--radius-ctl)] border border-slate-200/80 bg-slate-50/50 px-3.5 py-3 text-xs leading-5 text-slate-500">
        复审沿用系统当前域 <span class="font-semibold text-slate-700">{{ system?.domain || '—' }} 域</span>，只会复审上一轮未通过项；切换审核域需要上传新域的完整材料并执行重新完整审核。
      </p>

      <div v-if="mode === 'new'" class="px-1 flex items-center justify-between">
        <span class="text-xs text-slate-500">负责人将接收审核结论及整改通知，可从列表选择或存入常用联系人</span>
      </div>

      <ContactsView
        v-if="mode === 'new'"
        ref="contactsRef"
        title="首批负责人"
        :items="contacts"
        :loading="loading"
      />

      <p v-if="localError || errorMessage" class="rounded-[var(--radius-ctl)] border border-rose-200 bg-rose-50/80 px-3 py-2 text-sm text-rose-700">
        {{ localError || errorMessage }}
      </p>

      <!-- 上传进度：文件名、阶段说明、已上传/总大小与百分比；100% 只代表文件已发送，仍在等待校验入队。 -->
      <div v-if="loading && uploadFileName" class="rounded-[var(--radius-ctl)] border border-blue-200 bg-blue-50/70 px-3.5 py-3">
        <div class="flex items-center justify-between gap-3 text-xs font-semibold text-blue-900">
          <span class="min-w-0 truncate" :title="uploadFileName">{{ uploadFileName }}</span>
          <span class="num shrink-0">{{ progress }}%</span>
        </div>
        <div class="mt-2 h-2 overflow-hidden rounded-full bg-blue-100">
          <div class="h-full rounded-full bg-blue-600 transition-[width]" :style="{ width: `${progress}%` }" />
        </div>
        <p class="mt-1.5 flex items-center justify-between gap-3 text-xs text-blue-800/80">
          <span class="min-w-0 truncate">{{ uploadStatus || '正在上传材料…' }}</span>
          <span class="shrink-0 num">{{ formatBytes(uploadedBytes) }} / {{ formatBytes(uploadFileSize) }}</span>
        </p>
      </div>
    </div>

    <template #footer>
      <button v-if="recoveryRequired && !loading" type="button" class="btn" :disabled="preparing" @click="emit('cancel-previous')">取消上次上传</button>
      <button v-if="loading" type="button" class="btn" @click="emit('cancel-upload')">取消上传</button>
      <button type="button" class="btn" @click="closeModal">{{ loading ? '后台上传' : '取消' }}</button>
      <button type="button" class="btn btn-primary" :disabled="!file || loading || preparing" @click="submit">
        {{ preparing ? '正在检查上次上传…' : loading ? '上传中…' : submitLabel }}
      </button>
    </template>
  </AppModal>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { UploadCloud } from 'lucide-vue-next'
import AppModal from '../ui/AppModal.vue'
import ContactsView from '../views/ContactsView.vue'
import { DOMAIN_OPTIONS, formatBytes as formatSize } from '../../lib/format'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  mode: { type: String, default: 'new' }, // new | full | recheck
  loading: { type: Boolean, default: false },
  preparing: { type: Boolean, default: false },
  recoveryRequired: { type: Boolean, default: false },
  errorMessage: { type: String, default: '' },
  progress: { type: Number, default: 0 },
  uploadedBytes: { type: Number, default: 0 },
  uploadStatus: { type: String, default: '' },
  uploadFileName: { type: String, default: '' },
  uploadFileSize: { type: Number, default: 0 },
  system: { type: Object, default: null },
  // 上次中断/失败的上传记住了目标域，重新打开时带回来，避免用户重选。
  initialDomain: { type: String, default: '' },
})

const emit = defineEmits(['update:modelValue', 'submit-file', 'cancel-upload', 'cancel-previous'])

const input = ref(null)
const file = ref(null)
const localError = ref('')
const dragActive = ref(false)
const contactsRef = ref(null)
const contacts = ref([])
const domain = ref('')
const domainOptions = DOMAIN_OPTIONS

const title = computed(() => ({
  new: '投递新系统材料',
  full: '重新完整审核',
  recheck: '提交整改材料复审',
}[props.mode] || '投递材料'))

const subtitle = computed(() => {
  if (props.mode === 'new') return '按材料选择审核域；系统名称仍从压缩包目录识别，通过后建立新台账并执行完整审核。'
  const name = props.system?.display_name || props.system?.system_name || '当前系统'
  if (props.mode === 'recheck') return `${name}：只复审上一轮未通过项，已通过项沿用上一轮结果。`
  return `${name}：重跑一次完整审核，结果另存为新轮次。`
})

// 已有系统选了自己当前之外的域：必须上传新域完整材料，报告保存后系统当前域才会变。
const isSwitching = computed(() => props.mode === 'full' && Boolean(domain.value) && Boolean(props.system?.domain) && domain.value !== props.system.domain)

const submitLabel = computed(() => {
  if (isSwitching.value) return `切换为 ${domain.value} 域并完整审核`
  return {
    new: '开始完整审核', full: '重新完整审核', recheck: '开始复审',
  }[props.mode] || '提交'
})

const domainHint = computed(() => {
  const option = domainOptions.find((item) => item.value === domain.value)
  if (!option) return '请选择材料对应的审核域；选错会被判定为材料类型不匹配，不会生成新的审核轮次。'
  if (isSwitching.value) {
    return `本次为域切换（${props.system.domain} → ${domain.value}）：需上传 ${domain.value} 域的完整材料并执行完整审核。系统名称、负责人与历史轮次保持不变。${option.hint}`
  }
  return option.hint
})

watch(
  () => props.modelValue,
  (open) => {
    if (open && !props.loading) {
      file.value = null
      localError.value = ''
      dragActive.value = false
      contacts.value = props.mode === 'new' ? [blankContact()] : []
      // 新投递没有可继承的域，必须显式选择；已有系统默认沿用当前域。
      domain.value = props.initialDomain || (props.mode === 'new' ? '' : (props.system?.domain || ''))
    }
  },
)

function blankContact() {
  return { name: '', email: '', role: '', phone: '', enabled: true }
}

function accept(value) {
  if (props.loading) return
  localError.value = ''
  if (!value) return
  if (!value.name.toLowerCase().endsWith('.zip')) {
    localError.value = '仅支持 .zip 格式的压缩包。'
    file.value = null
    return
  }
  if (value.size <= 0) {
    localError.value = '文件为空，请重新选择。'
    file.value = null
    return
  }
  file.value = value
}

function onPick(event) {
  accept(event.target.files?.[0])
}

function onDrop(event) {
  dragActive.value = false
  accept(event.dataTransfer.files?.[0])
}

function submit() {
  if (!file.value || props.loading || props.preparing) return
  if (props.mode !== 'recheck' && !domain.value) {
    localError.value = '请选择材料对应的审核域。'
    return
  }
  let contactPayload = []
  if (props.mode === 'new') {
    const result = contactsRef.value?.validate()
    if (result && !result.ok) {
      localError.value = result.message
      return
    }
    contactPayload = result?.contacts || []
  }
  // 复审不接受域参数：服务端按系统当前域复审，跨域必须走完整审核。
  emit('submit-file', {
    file: file.value,
    mode: props.mode,
    contacts: contactPayload,
    domain: props.mode === 'recheck' ? '' : domain.value,
  })
}

function closeModal() {
  emit('update:modelValue', false)
}

function formatBytes(value) {
  return Number(value) > 0 ? formatSize(value) : '0 B'
}
</script>
