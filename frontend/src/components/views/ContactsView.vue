<template>
  <AppCard body-class="p-0">
    <template #header>
      <div class="min-w-0">
        <h2 class="label">{{ title }}</h2>
      </div>
    </template>
    <template #actions>
      <button
        type="button"
        class="btn btn-soft h-8 px-2.5 text-xs text-blue-700 hover:text-blue-800"
        :disabled="loading"
        @click="pickerOpen = true"
      >
        <BookUser :size="13" class="mr-1 text-blue-600" />
        从负责人列表选择
      </button>
      <button type="button" class="btn h-8 px-2.5 text-xs" :disabled="loading" @click="addRow">新增</button>
      <button v-if="saveContacts" type="button" class="btn btn-primary h-8 px-2.5 text-xs" :disabled="loading" @click="save">保存负责人</button>
    </template>

    <div v-if="loading && !rows.length" class="space-y-2 p-4">
      <div v-for="n in 2" :key="n" class="loading-pulse h-12 rounded-[var(--radius-ctl)] bg-[#f1f3f6]" />
    </div>

    <div v-else>
      <!-- 窄屏用堆叠卡片编辑，避免在宽表格里左右拖动输入框 -->
      <div class="divide-y divide-slate-100 sm:hidden">
        <div v-for="(row, index) in rows" :key="`mobile-${row.localId}`" class="space-y-3 px-4 py-3.5">
          <div class="flex items-center justify-between gap-2">
            <p class="text-xs font-semibold text-slate-500">负责人 {{ index + 1 }}</p>
            <label class="inline-flex items-center gap-2 text-xs font-medium text-slate-600">
              <input v-model="row.enabled" type="checkbox" class="h-4 w-4 rounded accent-blue-600" :disabled="loading">
              启用
            </label>
          </div>
          <label class="block">
            <span class="mb-1 block text-xs font-medium text-slate-500">姓名</span>
            <input v-model="row.name" placeholder="负责人姓名" class="field h-9 w-full px-3 text-sm" :disabled="loading">
          </label>
          <label class="block">
            <span class="mb-1 block text-xs font-medium text-slate-500">邮箱</span>
            <input
              v-model="row.email"
              type="email"
              placeholder="name@example.com"
              class="field h-9 w-full px-3 text-sm"
              :class="row.error ? 'border-rose-300 ring-2 ring-rose-100' : ''"
              :disabled="loading"
            >
          </label>
          <div class="grid grid-cols-1 gap-3">
            <label class="block">
              <span class="mb-1 block text-xs font-medium text-slate-500">角色</span>
              <input v-model="row.role" placeholder="如：运维/架构" class="field h-9 w-full px-3 text-sm" :disabled="loading">
            </label>
            <label class="block">
              <span class="mb-1 block text-xs font-medium text-slate-500">电话</span>
              <input v-model="row.phone" type="tel" placeholder="联系电话" class="field h-9 w-full px-3 text-sm" :disabled="loading">
            </label>
          </div>
          <div class="flex flex-wrap justify-end gap-2">
            <button
              type="button"
              class="btn btn-ghost h-8 px-2 text-xs text-blue-600 hover:text-blue-800"
              :disabled="loading || savingToBook === row.localId"
              @click="saveRowToAddressBook(row)"
            >
              <BookmarkPlus :size="13" class="mr-0.5" />
              {{ savingToBook === row.localId ? '保存中…' : '存入列表' }}
            </button>
            <button type="button" class="btn btn-ghost h-8 px-2 text-xs text-slate-400 hover:text-rose-600" :disabled="loading || rows.length <= 1" @click="removeRow(index)">删除</button>
          </div>
        </div>
      </div>

      <div class="hidden overflow-x-auto sm:block">
        <table class="w-full min-w-[760px] border-collapse text-left text-sm">
        <thead>
          <tr class="border-b border-slate-200/70 bg-slate-50/50 text-xs font-semibold text-slate-500">
            <th class="px-5 py-2.5 font-semibold">姓名</th>
            <th class="px-4 py-2.5 font-semibold">邮箱</th>
            <th class="px-4 py-2.5 font-semibold">角色</th>
            <th class="px-4 py-2.5 font-semibold">电话</th>
            <th class="w-20 px-4 py-2.5 font-semibold text-center">启用</th>
            <th class="w-36 px-4 py-2.5 text-right font-semibold">操作</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-slate-100">
          <tr v-for="(row, index) in rows" :key="row.localId" class="hover:bg-slate-50/50 transition-colors">
            <td class="px-5 py-2.5">
              <input v-model="row.name" placeholder="负责人姓名" class="h-9 w-full rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white/90 px-3 text-xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" :disabled="loading">
            </td>
            <td class="px-4 py-2.5">
              <input
                v-model="row.email"
                placeholder="name@example.com"
                class="h-9 w-full rounded-[var(--radius-ctl)] border bg-white/90 px-3 text-xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10"
                :class="row.error ? 'border-rose-300 ring-2 ring-rose-100' : 'border-slate-200/80'"
                :disabled="loading"
              >
            </td>
            <td class="px-4 py-2.5">
              <input v-model="row.role" placeholder="如：运维/架构" class="h-9 w-full rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white/90 px-3 text-xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" :disabled="loading">
            </td>
            <td class="px-4 py-2.5">
              <input v-model="row.phone" placeholder="联系电话" class="h-9 w-full rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white/90 px-3 text-xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10" :disabled="loading">
            </td>
            <td class="px-4 py-2.5 text-center">
              <input v-model="row.enabled" type="checkbox" class="h-4 w-4 rounded accent-blue-600" :disabled="loading">
            </td>
            <td class="px-4 py-2.5 text-right whitespace-nowrap">
              <button
                type="button"
                class="btn btn-ghost h-8 px-2 text-xs text-blue-600 hover:text-blue-800 mr-1"
                :disabled="loading || savingToBook === row.localId"
                title="保存该负责人到全局负责人列表"
                @click="saveRowToAddressBook(row)"
              >
                <BookmarkPlus :size="13" class="mr-0.5" />
                {{ savingToBook === row.localId ? '保存中…' : '存入列表' }}
              </button>
              <button type="button" class="btn btn-ghost h-8 px-2 text-xs text-slate-400 hover:text-rose-600" :disabled="loading || rows.length <= 1" @click="removeRow(index)">删除</button>
            </td>
          </tr>
        </tbody>
        </table>
      </div>
    </div>

    <p v-if="message" class="border-t border-[color:var(--color-hair)] px-5 py-2.5 text-sm" :class="isError ? 'text-[color:var(--color-bad)]' : 'text-[color:var(--color-ok)]'">{{ message }}</p>

    <ContactPickerModal
      v-model="pickerOpen"
      :existing-emails="existingEmails"
      @select="handlePickerSelect"
    />
  </AppCard>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { BookmarkPlus, BookUser } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import ContactPickerModal from '../system/ContactPickerModal.vue'
import { createAddressBookContact } from '../../api'
import { readError } from '../../lib/format'

const props = defineProps({
  items: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  title: { type: String, default: '系统负责人' },
  // 可选：提供后显示保存按钮与错误提示。
  saveContacts: { type: Function, default: null },
})

let seq = 1
const rows = ref([])
const message = ref('')
const isError = ref(false)
const pickerOpen = ref(false)
const savingToBook = ref(null)

const activeCount = computed(() => rows.value.filter((row) => row.enabled && hasContent(row)).length)
const existingEmails = computed(() => rows.value.map((r) => r.email).filter(Boolean))

watch(
  () => props.items,
  (items) => {
    rows.value = items.length ? items.map(normalize) : [blank()]
    message.value = ''
    isError.value = false
  },
  { immediate: true },
)

function blank() {
  return { localId: seq++, name: '', email: '', role: '', phone: '', enabled: true, error: false }
}

function normalize(item) {
  return {
    localId: seq++,
    name: item.name || '', email: item.email || '', role: item.role || '', phone: item.phone || '',
    enabled: item.enabled !== false, error: false,
  }
}

function hasContent(row) {
  return Boolean(String(row.name || '').trim() || String(row.email || '').trim() || String(row.role || '').trim() || String(row.phone || '').trim())
}

function isEmail(value) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)
}

function addRow() {
  rows.value = [...rows.value, blank()]
}

function removeRow(index) {
  const next = rows.value.filter((_row, i) => i !== index)
  rows.value = next.length ? next : [blank()]
}

function validate() {
  const cleaned = rows.value
    .map((row) => ({
      name: String(row.name || '').trim(),
      email: String(row.email || '').trim().toLowerCase(),
      role: String(row.role || '').trim(),
      phone: String(row.phone || '').trim(),
      enabled: row.enabled !== false,
    }))
    .filter((row) => row.name || row.email || row.role || row.phone)

  if (cleaned.length && !cleaned.some((row) => row.enabled)) {
    return { ok: false, message: '请至少启用一位负责人。' }
  }
  let invalid = false
  rows.value = rows.value.map((row) => {
    const email = String(row.email || '').trim().toLowerCase()
    const bad = Boolean(email) && !isEmail(email)
    if (bad) invalid = true
    return { ...row, error: bad }
  })
  if (invalid) return { ok: false, message: '请检查负责人邮箱格式。' }
  return { ok: true, contacts: cleaned }
}

async function save() {
  if (props.loading || !props.saveContacts) return
  message.value = ''
  isError.value = false
  const result = validate()
  if (!result.ok) {
    isError.value = true
    message.value = result.message
    return
  }
  try {
    await props.saveContacts(result.contacts)
    isError.value = false
    message.value = '负责人已保存。'
  } catch (error) {
    isError.value = true
    message.value = error?.message || '负责人保存失败。'
  }
}

function handlePickerSelect(chosen) {
  if (!chosen || !chosen.length) return
  // 清除初始无内容的空白行
  const currentRows = rows.value.filter((r) => hasContent(r))
  const existingSet = new Set(currentRows.map((r) => String(r.email || '').trim().toLowerCase()))

  let importedCount = 0
  for (const item of chosen) {
    const emailNorm = String(item.email || '').trim().toLowerCase()
    if (!existingSet.has(emailNorm)) {
      currentRows.push({
        localId: seq++,
        name: item.name || '',
        email: item.email || '',
        role: item.role || '',
        phone: item.phone || '',
        enabled: item.enabled !== false,
        error: false,
      })
      existingSet.add(emailNorm)
      importedCount++
    }
  }

  rows.value = currentRows.length ? currentRows : [blank()]
  message.value = `已从列表导入 ${importedCount} 位负责人。`
  isError.value = false
}

async function saveRowToAddressBook(row) {
  const email = String(row.email || '').trim().toLowerCase()
  if (!email || !isEmail(email)) {
    row.error = true
    message.value = '存入列表前请先输入有效的邮箱地址。'
    isError.value = true
    return
  }
  row.error = false
  savingToBook.value = row.localId
  message.value = ''
  try {
    await createAddressBookContact({
      name: String(row.name || '').trim(),
      email,
      role: String(row.role || '').trim(),
      phone: String(row.phone || '').trim(),
      enabled: row.enabled !== false,
    })
    message.value = `已将【${row.name || email}】保存至全局负责人列表。`
    isError.value = false
  } catch (error) {
    const errorMsg = readError(error, '保存至负责人列表失败。')
    message.value = errorMsg
    isError.value = true
  } finally {
    savingToBook.value = null
  }
}

defineExpose({ validate })
</script>