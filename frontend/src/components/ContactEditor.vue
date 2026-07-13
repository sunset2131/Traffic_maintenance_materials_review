<template>
  <section :class="[embedded ? 'p-4 sm:p-5' : 'work-panel p-4 sm:p-5']">
    <div class="flex flex-col gap-3 border-b border-slate-200 pb-4 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h2 class="section-title">交维负责人</h2>
        <p class="muted mt-1">{{ activeCount }} 个启用</p>
      </div>
      <button
        type="button"
        class="h-9 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:text-slate-400"
        :disabled="loading"
        @click="addContact"
      >
        新增负责人
      </button>
    </div>

    <div class="mt-4 flex flex-col gap-3">
      <article
        v-for="(contact, index) in contacts"
        :key="contact.localId"
        class="border border-slate-200 bg-slate-50 p-3"
      >
        <div class="grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1fr)_auto_auto] lg:items-end">
          <label class="block min-w-0">
            <span class="text-xs font-semibold text-slate-500">姓名</span>
            <input
              class="mt-1 h-10 w-full border border-slate-200 bg-white px-3 text-sm text-slate-900 outline-none transition focus:border-teal-400"
              :disabled="loading"
              :value="contact.name"
              @input="updateContact(index, 'name', $event.target.value)"
            />
          </label>

          <label class="block min-w-0">
            <span class="text-xs font-semibold text-slate-500">邮箱</span>
            <input
              class="mt-1 h-10 w-full border border-slate-200 bg-white px-3 text-sm text-slate-900 outline-none transition focus:border-teal-400"
              :class="fieldError(index, 'email') ? 'border-red-300 focus:border-red-400' : ''"
              :disabled="loading"
              :value="contact.email"
              @input="updateContact(index, 'email', $event.target.value)"
            />
          </label>

          <label class="block min-w-0">
            <span class="text-xs font-semibold text-slate-500">角色</span>
            <input
              class="mt-1 h-10 w-full border border-slate-200 bg-white px-3 text-sm text-slate-900 outline-none transition focus:border-teal-400"
              :disabled="loading"
              :value="contact.role"
              @input="updateContact(index, 'role', $event.target.value)"
            />
          </label>

          <label class="block min-w-0">
            <span class="text-xs font-semibold text-slate-500">电话</span>
            <input
              class="mt-1 h-10 w-full border border-slate-200 bg-white px-3 text-sm text-slate-900 outline-none transition focus:border-teal-400"
              :disabled="loading"
              :value="contact.phone"
              @input="updateContact(index, 'phone', $event.target.value)"
            />
          </label>

          <label class="flex h-10 items-center gap-2 border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-600">
            <input
              type="checkbox"
              class="h-4 w-4 accent-teal-600"
              :checked="contact.enabled"
              :disabled="loading"
              @change="updateContact(index, 'enabled', $event.target.checked)"
            />
            启用
          </label>

          <button
            type="button"
            class="h-10 border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 transition hover:bg-slate-100 disabled:text-slate-400"
            :disabled="loading || contacts.length <= 1"
            @click="removeContact(index)"
          >
            删除
          </button>
        </div>
      </article>
    </div>

    <p v-if="validationMessage" class="mt-3 text-sm text-red-600">
      {{ validationMessage }}
    </p>

    <slot
      name="footer"
      :active-count="activeCount"
      :validate="validate"
    />
  </section>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({
  modelValue: {
    type: Array,
    default: () => [],
  },
  loading: {
    type: Boolean,
    default: false,
  },
  embedded: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['update:modelValue'])

let nextLocalId = 1
const validationMessage = ref('')
const fieldErrors = ref({})

const contacts = computed(() => ensureContacts(props.modelValue))
const activeCount = computed(() => contacts.value.filter((contact) => (
  contact.enabled && hasContactContent(contact)
)).length)

watch(
  () => props.modelValue,
  (value) => {
    if (!Array.isArray(value) || !value.length) {
      emit('update:modelValue', [createContact()])
    }
  },
  { immediate: true },
)

function addContact() {
  emitContacts([...contacts.value, createContact()])
}

function removeContact(index) {
  const next = contacts.value.filter((_contact, itemIndex) => itemIndex !== index)
  emitContacts(next.length ? next : [createContact()])
}

function updateContact(index, key, value) {
  const next = contacts.value.map((contact, itemIndex) => (
    itemIndex === index ? { ...contact, [key]: value } : contact
  ))
  validationMessage.value = ''
  fieldErrors.value = {}
  emitContacts(next)
}

function validate() {
  const normalized = normalizedContacts()
  const errors = {}
  if (!normalized.length) {
    validationMessage.value = '请至少填写一个负责人。'
    fieldErrors.value = errors
    return { valid: false, contacts: [] }
  }

  const enabledContacts = normalized.filter((contact) => contact.enabled)
  if (!enabledContacts.length) {
    validationMessage.value = '请至少启用一个负责人。'
    fieldErrors.value = errors
    return { valid: false, contacts: [] }
  }

  for (const contact of normalized) {
    if (!contact.email) {
      errors[contact.localId] = { email: '邮箱不能为空' }
    } else if (!isValidEmail(contact.email)) {
      errors[contact.localId] = { email: '邮箱格式不正确' }
    }
  }

  if (Object.keys(errors).length) {
    validationMessage.value = '请检查负责人邮箱。'
    fieldErrors.value = errors
    return { valid: false, contacts: [] }
  }

  validationMessage.value = ''
  fieldErrors.value = {}
  return {
    valid: true,
    contacts: normalized.map(({ localId, ...contact }) => contact),
  }
}

function normalizedContacts() {
  return contacts.value
    .map((contact) => ({
      ...contact,
      name: cleanText(contact.name),
      email: cleanText(contact.email).toLowerCase(),
      role: cleanText(contact.role),
      phone: cleanText(contact.phone),
      enabled: contact.enabled !== false,
    }))
    .filter((contact) => contact.name || contact.email || contact.role || contact.phone || contact.enabled)
}

function fieldError(index, key) {
  const contact = contacts.value[index]
  if (!contact) return ''
  return fieldErrors.value[contact.localId]?.[key] || ''
}

function emitContacts(value) {
  emit('update:modelValue', value.map(normalizeContact))
}

function ensureContacts(value) {
  if (!Array.isArray(value) || !value.length) return [createContact()]
  return value.map(normalizeContact)
}

function normalizeContact(value) {
  return {
    localId: value?.localId || nextLocalId++,
    name: value?.name || '',
    email: value?.email || '',
    role: value?.role || '',
    phone: value?.phone || '',
    enabled: value?.enabled !== false,
  }
}

function createContact() {
  return normalizeContact({})
}

function hasContactContent(contact) {
  return Boolean(
    cleanText(contact.name)
    || cleanText(contact.email)
    || cleanText(contact.role)
    || cleanText(contact.phone),
  )
}

function cleanText(value) {
  return String(value || '').trim()
}

function isValidEmail(value) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)
}

defineExpose({
  validate,
})
</script>
