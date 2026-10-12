<template>
  <AppModal
    :model-value="modelValue"
    width="xl"
    :title="title"
    :subtitle="subtitle"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <div class="flex flex-col gap-4">
      <div
        class="flex min-h-36 flex-col items-center justify-center rounded-[var(--radius-card)] border-2 border-dashed px-4 py-6 text-center transition-all"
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
          <button type="button" class="btn h-8.5 px-3.5" @click="input?.click()">选择文件</button>
          <button type="button" class="btn btn-primary h-8.5 px-4" :disabled="!file || loading" @click="submit">
            {{ loading ? '提交中…' : submitLabel }}
          </button>
        </div>
        <input ref="input" type="file" accept=".zip" class="hidden" @change="onPick">
      </div>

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
    </div>

    <template #footer>
      <button type="button" class="btn" :disabled="loading" @click="$emit('update:modelValue', false)">取消</button>
      <button type="button" class="btn btn-primary" :disabled="!file || loading" @click="submit">
        {{ loading ? '提交中…' : submitLabel }}
      </button>
    </template>
  </AppModal>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { UploadCloud } from 'lucide-vue-next'
import AppModal from '../ui/AppModal.vue'
import IconChip from '../ui/IconChip.vue'
import ContactsView from '../views/ContactsView.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  mode: { type: String, default: 'new' }, // new | full | recheck
  loading: { type: Boolean, default: false },
  errorMessage: { type: String, default: '' },
  system: { type: Object, default: null },
})

const emit = defineEmits(['update:modelValue', 'submit-file'])

const input = ref(null)
const file = ref(null)
const localError = ref('')
const dragActive = ref(false)
const contactsRef = ref(null)
const contacts = ref([])

const title = computed(() => ({
  new: '投递新系统材料',
  full: '重新完整审核',
  recheck: '提交整改材料复审',
}[props.mode] || '投递材料'))

const subtitle = computed(() => {
  if (props.mode === 'new') return '系统会自动识别名称与域，建立新台账并执行完整审核。'
  const name = props.system?.display_name || props.system?.system_name || '当前系统'
  if (props.mode === 'recheck') return `${name}：只复审上一轮未通过项，已通过项沿用上一轮结果。`
  return `${name}：重跑一次完整审核，结果另存为新轮次。`
})

const submitLabel = computed(() => ({
  new: '开始完整审核', full: '重新完整审核', recheck: '开始复审',
}[props.mode] || '提交'))

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      file.value = null
      localError.value = ''
      dragActive.value = false
      contacts.value = props.mode === 'new' ? [blankContact()] : []
    }
  },
)

function blankContact() {
  return { name: '', email: '', role: '', phone: '', enabled: true }
}

function accept(value) {
  localError.value = ''
  if (!value) return
  if (!value.name.toLowerCase().endsWith('.zip')) {
    localError.value = '仅支持 .zip 格式的压缩包。'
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
  if (!file.value || props.loading) return
  let contactPayload = []
  if (props.mode === 'new') {
    const result = contactsRef.value?.validate()
    if (result && !result.ok) {
      localError.value = result.message
      return
    }
    contactPayload = result?.contacts || []
  }
  emit('submit-file', { file: file.value, mode: props.mode, contacts: contactPayload })
}
</script>