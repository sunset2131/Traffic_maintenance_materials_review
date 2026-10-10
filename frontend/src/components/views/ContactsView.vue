<template>
  <AppCard body-class="p-0">
    <template #header>
      <div class="min-w-0">
        <h2 class="label">{{ title }}</h2>
      </div>
    </template>
    <template #actions>
      <button type="button" class="btn h-8 px-2.5 text-xs" :disabled="loading" @click="addRow">新增</button>
      <button v-if="saveContacts" type="button" class="btn btn-primary h-8 px-2.5 text-xs" :disabled="loading" @click="save">保存负责人</button>
    </template>

    <div v-if="loading && !rows.length" class="space-y-2 p-4">
      <div v-for="n in 2" :key="n" class="loading-pulse h-12 rounded-[var(--radius-ctl)] bg-[#f1f3f6]" />
    </div>

    <div v-else class="overflow-x-auto">
      <table class="w-full min-w-[760px] border-collapse text-left text-sm">
        <thead>
          <tr class="border-b border-[color:var(--color-hair)] text-xs font-semibold text-[color:var(--color-muted)]">
            <th class="px-5 py-2.5 font-semibold">姓名</th>
            <th class="px-4 py-2.5 font-semibold">邮箱</th>
            <th class="px-4 py-2.5 font-semibold">角色</th>
            <th class="px-4 py-2.5 font-semibold">电话</th>
            <th class="w-20 px-4 py-2.5 font-semibold">启用</th>
            <th class="w-24 px-4 py-2.5" />
          </tr>
        </thead>
        <tbody class="divide-hair">
          <tr v-for="(row, index) in rows" :key="row.localId">
            <td class="px-5 py-2.5"><input v-model="row.name" class="h-9 w-full rounded-[var(--radius-ctl)] border border-[color:var(--color-hair-strong)] bg-white px-2.5 outline-none focus:border-[color:var(--color-primary)]" :disabled="loading"></td>
            <td class="px-4 py-2.5">
              <input
                v-model="row.email"
                class="h-9 w-full rounded-[var(--radius-ctl)] border bg-white px-2.5 outline-none focus:border-[color:var(--color-primary)]"
                :class="row.error ? 'border-[color:var(--color-bad)]' : 'border-[color:var(--color-hair-strong)]'"
                :disabled="loading"
              >
            </td>
            <td class="px-4 py-2.5"><input v-model="row.role" class="h-9 w-full rounded-[var(--radius-ctl)] border border-[color:var(--color-hair-strong)] bg-white px-2.5 outline-none focus:border-[color:var(--color-primary)]" :disabled="loading"></td>
            <td class="px-4 py-2.5"><input v-model="row.phone" class="h-9 w-full rounded-[var(--radius-ctl)] border border-[color:var(--color-hair-strong)] bg-white px-2.5 outline-none focus:border-[color:var(--color-primary)]" :disabled="loading"></td>
            <td class="px-4 py-2.5 text-center"><input v-model="row.enabled" type="checkbox" class="h-4 w-4 accent-[color:var(--color-primary)]" :disabled="loading"></td>
            <td class="px-4 py-2.5 text-right">
              <button type="button" class="btn btn-ghost h-8 px-2 text-xs" :disabled="loading || rows.length <= 1" @click="removeRow(index)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <p v-if="message" class="border-t border-[color:var(--color-hair)] px-5 py-2.5 text-sm" :class="isError ? 'text-[color:var(--color-bad)]' : 'text-[color:var(--color-ok)]'">{{ message }}</p>
  </AppCard>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import AppCard from '../ui/AppCard.vue'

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

const activeCount = computed(() => rows.value.filter((row) => row.enabled && hasContent(row)).length)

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

defineExpose({ validate })
</script>