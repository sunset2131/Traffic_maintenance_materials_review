<template>
  <AppModal
    :model-value="modelValue"
    width="lg"
    title="从负责人列表选择"
    subtitle="选择常用负责人，快捷导入到当前系统通知列表中。"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <div class="flex flex-col gap-4">
      <!-- 搜索与状态 -->
      <div class="flex items-center gap-3">
        <div class="relative flex-1">
          <Search :size="15" class="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <input
            v-model="query"
            type="search"
            placeholder="按姓名、邮箱、角色或电话搜索..."
            class="h-9 w-full rounded-[var(--radius-ctl)] border border-slate-200/80 bg-slate-50/70 pl-9 pr-3 text-xs outline-none transition-colors placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:ring-2 focus:ring-blue-500/15"
            @keydown.enter.prevent="loadContacts"
          >
        </div>
        <button type="button" class="btn h-9 px-3 text-xs" :disabled="loading" @click="loadContacts">
          <RefreshCw :size="13" :class="loading && 'animate-spin'" />
          刷新
        </button>
      </div>

      <!-- 加载中 -->
      <div v-if="loading && !contacts.length" class="space-y-2 py-4">
        <div v-for="n in 3" :key="n" class="loading-pulse h-12 rounded-[var(--radius-ctl)]" />
      </div>

      <!-- 空态 -->
      <div v-else-if="!contacts.length" class="py-8 text-center">
        <p class="text-sm font-semibold text-slate-700">没有匹配的负责人</p>
        <p class="mt-1 text-xs text-slate-400">请检查搜索词，或前往主菜单「负责人列表」录入常用联系人。</p>
      </div>

      <!-- 负责人选择列表 -->
      <div v-else class="max-h-[380px] overflow-y-auto rounded-[var(--radius-ctl)] border border-slate-200/70">
        <table class="w-full border-collapse text-left text-xs">
          <thead>
            <tr class="sticky top-0 z-10 border-b border-slate-200/80 bg-slate-50/95 font-semibold text-slate-500 backdrop-blur-xs">
              <th class="w-10 px-3 py-2.5 text-center">
                <input
                  type="checkbox"
                  class="h-4 w-4 rounded accent-blue-600"
                  :checked="isAllSelectableChecked"
                  :disabled="selectableContacts.length === 0"
                  @change="toggleSelectAll"
                >
              </th>
              <th class="px-3 py-2.5">姓名</th>
              <th class="px-3 py-2.5">邮箱</th>
              <th class="px-3 py-2.5">角色</th>
              <th class="px-3 py-2.5">电话</th>
              <th class="w-24 px-3 py-2.5 text-right">状态</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr
              v-for="item in contacts"
              :key="item.id"
              class="transition-colors hover:bg-slate-50/70 cursor-pointer"
              :class="isAlreadyInForm(item.email) ? 'bg-slate-50/40 text-slate-400' : ''"
              @click="toggleItem(item)"
            >
              <td class="px-3 py-2.5 text-center" @click.stop>
                <input
                  type="checkbox"
                  class="h-4 w-4 rounded accent-blue-600"
                  :checked="selectedIds.has(item.id)"
                  :disabled="isAlreadyInForm(item.email)"
                  @change="toggleItem(item)"
                >
              </td>
              <td class="px-3 py-2.5 font-medium text-slate-800">
                {{ item.name || '—' }}
              </td>
              <td class="px-3 py-2.5 font-mono text-slate-600">
                {{ item.email }}
              </td>
              <td class="px-3 py-2.5 text-slate-600">
                <span v-if="item.role" class="rounded bg-slate-100 px-1.5 py-0.5 text-[0.68rem] text-slate-600 border border-slate-200/60">{{ item.role }}</span>
                <span v-else class="text-slate-400">—</span>
              </td>
              <td class="px-3 py-2.5 text-slate-500">
                {{ item.phone || '—' }}
              </td>
              <td class="px-3 py-2.5 text-right">
                <span v-if="isAlreadyInForm(item.email)" class="text-[0.68rem] font-medium text-amber-600 bg-amber-50 border border-amber-200/60 rounded px-1.5 py-0.5">
                  已在表单
                </span>
                <span v-else class="text-[0.68rem] font-medium text-emerald-600 bg-emerald-50 border border-emerald-200/60 rounded px-1.5 py-0.5">
                  可选
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <template #footer>
      <div class="flex flex-1 items-center justify-between text-xs text-slate-500">
        <span>已勾选 <strong class="text-blue-600 font-semibold">{{ selectedCount }}</strong> 位联系人</span>
        <div class="flex gap-2">
          <button type="button" class="btn" @click="$emit('update:modelValue', false)">取消</button>
          <button
            type="button"
            class="btn btn-primary"
            :disabled="selectedCount === 0"
            @click="confirmSelection"
          >
            导入选中的负责人 ({{ selectedCount }})
          </button>
        </div>
      </div>
    </template>
  </AppModal>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { RefreshCw, Search } from 'lucide-vue-next'
import AppModal from '../ui/AppModal.vue'
import { fetchAddressBookContacts } from '../../api'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  existingEmails: { type: Array, default: () => [] },
})

const emit = defineEmits(['update:modelValue', 'select'])

const query = ref('')
const loading = ref(false)
const contacts = ref([])
const selectedIds = ref(new Set())

const normalizedExisting = computed(() =>
  new Set(props.existingEmails.map((e) => String(e || '').trim().toLowerCase()).filter(Boolean)),
)

const selectableContacts = computed(() =>
  contacts.value.filter((item) => !isAlreadyInForm(item.email)),
)

const isAllSelectableChecked = computed(() =>
  selectableContacts.value.length > 0 &&
  selectableContacts.value.every((item) => selectedIds.value.has(item.id)),
)

const selectedCount = computed(() => selectedIds.value.size)

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      selectedIds.value = new Set()
      query.value = ''
      loadContacts()
    }
  },
)

// 延时搜索防抖
let searchTimer = null
watch(query, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    loadContacts()
  }, 250)
})

function isAlreadyInForm(email) {
  return normalizedExisting.value.has(String(email || '').trim().toLowerCase())
}

async function loadContacts() {
  loading.value = true
  try {
    const res = await fetchAddressBookContacts({
      enabled: true,
      q: query.value.trim() || undefined,
      limit: 100,
    })
    contacts.value = res.items || []
  } catch (error) {
    console.error('加载负责人列表失败', error)
    contacts.value = []
  } finally {
    loading.value = false
  }
}

function toggleItem(item) {
  if (isAlreadyInForm(item.email)) return
  const next = new Set(selectedIds.value)
  if (next.has(item.id)) {
    next.delete(item.id)
  } else {
    next.add(item.id)
  }
  selectedIds.value = next
}

function toggleSelectAll() {
  if (isAllSelectableChecked.value) {
    selectedIds.value = new Set()
  } else {
    const next = new Set(selectedIds.value)
    selectableContacts.value.forEach((item) => next.add(item.id))
    selectedIds.value = next
  }
}

function confirmSelection() {
  const chosen = contacts.value
    .filter((item) => selectedIds.value.has(item.id))
    .map((item) => ({
      name: item.name || '',
      email: item.email || '',
      role: item.role || '',
      phone: item.phone || '',
      enabled: item.enabled !== false,
    }))

  emit('select', chosen)
  emit('update:modelValue', false)
}
</script>
