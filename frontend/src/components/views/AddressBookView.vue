<template>
  <div class="flex flex-col gap-5">
    <!-- 顶部说明卡片与操作 -->
    <AppCard body-class="p-0">
      <template #header>
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <h2 class="label text-slate-800">常驻通知联系人</h2>
            <span class="rounded-full bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-600 border border-blue-200/60">
              共 {{ total }} 人
            </span>
          </div>
          <p class="mt-0.5 text-xs text-slate-500">支持按姓名、邮箱、角色或电话检索与维护</p>
        </div>
      </template>

      <template #actions>
        <div class="flex flex-wrap items-center gap-2">
          <!-- 状态筛选 -->
          <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs">
            <button
              v-for="opt in statusOptions"
              :key="String(opt.value)"
              type="button"
              class="h-7.5 px-3 text-xs font-medium transition-colors rounded-[8px]"
              :class="selectedEnabled === opt.value ? 'bg-blue-600 text-white font-semibold shadow-xs' : 'text-slate-600 hover:bg-slate-100/80'"
              @click="changeFilter(opt.value)"
            >
              {{ opt.label }}
            </button>
          </div>

          <!-- 新增按钮 -->
          <button type="button" class="btn btn-primary h-8 px-3 text-xs" @click="openCreateModal">
            <UserPlus :size="14" /> 新增负责人
          </button>
        </div>
      </template>

      <!-- 搜索栏工具条 -->
      <div class="flex items-center justify-between gap-3 border-b border-slate-100 bg-slate-50/50 px-5 py-3">
        <div class="relative flex-1 max-w-md">
          <Search :size="15" class="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <input
            v-model="searchQuery"
            type="search"
            placeholder="搜索姓名、邮箱、角色或电话..."
            class="h-9 w-full rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white pl-9 pr-3 text-xs outline-none transition-colors placeholder:text-slate-400 focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15"
          >
        </div>

        <button type="button" class="btn h-8 px-2.5 text-xs text-slate-600" :disabled="loading" @click="loadData">
          <RefreshCw :size="13" :class="loading && 'animate-spin'" /> 刷新
        </button>
      </div>

      <!-- 加载中骨架屏 -->
      <div v-if="loading && !contacts.length" class="space-y-2 p-5">
        <div v-for="n in 5" :key="n" class="loading-pulse h-14 rounded-[var(--radius-ctl)] bg-[#f1f3f6]" />
      </div>

      <!-- 空状态 -->
      <div v-else-if="!contacts.length" class="p-8 text-center">
        <EmptyState
          :icon="BookUser"
          :title="searchQuery ? '没有找到符合条件的负责人' : '暂无负责人'"
          :hint="searchQuery ? '换个搜索关键词试试。' : '点击上方「新增负责人」按钮录入第一位常用联系人。'"
        >
          <button v-if="!searchQuery" type="button" class="btn btn-primary mt-2" @click="openCreateModal">
            <UserPlus :size="14" /> 新增负责人
          </button>
        </EmptyState>
      </div>

      <!-- 窄屏卡片：避免宽表格需要横向拖动 -->
      <div v-else>
        <div class="divide-y divide-slate-100 sm:hidden">
          <article v-for="item in contacts" :key="`mobile-${item.id}`" class="px-4 py-3.5">
            <div class="flex items-start gap-3">
              <div class="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-blue-200/50 bg-blue-50 text-xs font-bold text-blue-600">
                {{ (item.name || item.email || '?')[0].toUpperCase() }}
              </div>
              <div class="min-w-0 flex-1">
                <div class="flex items-start justify-between gap-2">
                  <p class="min-w-0 break-words text-sm font-semibold text-slate-900">{{ item.name || '（未设置姓名）' }}</p>
                  <button
                    type="button"
                    class="inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium transition-[background-color,color]"
                    :class="item.enabled
                      ? 'bg-emerald-50 text-emerald-700 shadow-[inset_0_0_0_1px_rgba(167,243,208,0.85)] hover:bg-emerald-100'
                      : 'bg-slate-100 text-slate-500 shadow-[inset_0_0_0_1px_rgba(226,232,240,0.9)] hover:bg-slate-200'"
                    :disabled="updatingStatusId === item.id"
                    title="点击切换启用状态"
                    @click="toggleEnabled(item)"
                  >
                    <span class="h-1.5 w-1.5 rounded-full" :class="item.enabled ? 'bg-emerald-500' : 'bg-slate-400'" />
                    {{ updatingStatusId === item.id ? '处理中' : (item.enabled ? '已启用' : '已停用') }}
                  </button>
                </div>
                <p class="mt-0.5 break-all font-mono text-xs text-slate-600">{{ item.email }}</p>
                <div class="mt-1.5 flex flex-wrap items-center gap-1.5">
                  <span v-if="item.role" class="rounded border border-slate-200/60 bg-slate-100 px-2 py-0.5 text-xs text-slate-700">
                    {{ item.role }}
                  </span>
                  <span class="text-xs text-slate-500">{{ item.phone || '—' }}</span>
                </div>
                <p class="mt-1 text-xs text-slate-400">更新于 {{ formatDate(item.updated_at || item.created_at) }}</p>
              </div>
            </div>
            <div class="mt-2.5 flex justify-end gap-1">
              <button type="button" class="btn btn-ghost h-8 px-2 text-xs text-blue-600 hover:text-blue-800" @click="openEditModal(item)">
                <Edit2 :size="13" class="mr-0.5" /> 编辑
              </button>
              <button type="button" class="btn btn-ghost h-8 px-2 text-xs text-slate-400 hover:text-rose-600" @click="openDeleteConfirm(item)">
                <Trash2 :size="13" class="mr-0.5" /> 删除
              </button>
            </div>
          </article>
        </div>

        <div class="hidden overflow-x-auto sm:block">
          <table class="w-full min-w-[860px] border-collapse text-left text-sm">
          <thead>
            <tr class="border-b border-slate-200/70 bg-slate-50/50 text-xs font-semibold text-slate-500">
              <th class="px-5 py-3 font-semibold">姓名</th>
              <th class="px-4 py-3 font-semibold">邮箱</th>
              <th class="px-4 py-3 font-semibold">角色</th>
              <th class="px-4 py-3 font-semibold">电话</th>
              <th class="w-28 px-4 py-3 text-center font-semibold">通知状态</th>
              <th class="px-4 py-3 font-semibold">更新时间</th>
              <th class="w-32 px-5 py-3 text-right font-semibold">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="item in contacts" :key="item.id" class="row-hover transition-colors">
              <td class="px-5 py-3.5">
                <div class="flex items-center gap-2.5">
                  <div class="flex h-8 w-8 items-center justify-center rounded-full bg-blue-50 text-xs font-bold text-blue-600 border border-blue-200/50">
                    {{ (item.name || item.email || '?')[0].toUpperCase() }}
                  </div>
                  <span class="font-semibold text-slate-900">{{ item.name || '（未设置姓名）' }}</span>
                </div>
              </td>
              <td class="px-4 py-3.5">
                <span class="font-mono text-xs text-slate-700 bg-slate-50 px-2 py-1 rounded border border-slate-200/60">{{ item.email }}</span>
              </td>
              <td class="px-4 py-3.5">
                <span v-if="item.role" class="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700 border border-slate-200/60">
                  {{ item.role }}
                </span>
                <span v-else class="text-xs text-slate-400">—</span>
              </td>
              <td class="px-4 py-3.5 text-xs text-slate-600">
                {{ item.phone || '—' }}
              </td>
              <td class="px-4 py-3.5 text-center">
                <button
                  type="button"
                  class="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium transition-[background-color,color]"
                  :class="item.enabled
                    ? 'bg-emerald-50 text-emerald-700 shadow-[inset_0_0_0_1px_rgba(167,243,208,0.85)] hover:bg-emerald-100'
                    : 'bg-slate-100 text-slate-500 shadow-[inset_0_0_0_1px_rgba(226,232,240,0.9)] hover:bg-slate-200'"
                  :disabled="updatingStatusId === item.id"
                  title="点击切换启用状态"
                  @click="toggleEnabled(item)"
                >
                  <span class="h-1.5 w-1.5 rounded-full" :class="item.enabled ? 'bg-emerald-500' : 'bg-slate-400'" />
                  {{ updatingStatusId === item.id ? '处理中' : (item.enabled ? '已启用' : '已停用') }}
                </button>
              </td>
              <td class="px-4 py-3.5 text-xs text-slate-400">
                {{ formatDate(item.updated_at || item.created_at) }}
              </td>
              <td class="px-5 py-3.5 text-right whitespace-nowrap">
                <button
                  type="button"
                  class="btn btn-ghost h-8 px-2 text-xs text-blue-600 hover:text-blue-800 mr-1"
                  @click="openEditModal(item)"
                >
                  <Edit2 :size="13" class="mr-0.5" /> 编辑
                </button>
                <button
                  type="button"
                  class="btn btn-ghost h-8 px-2 text-xs text-slate-400 hover:text-rose-600"
                  @click="openDeleteConfirm(item)"
                >
                  <Trash2 :size="13" class="mr-0.5" /> 删除
                </button>
              </td>
            </tr>
          </tbody>
        </table>
        </div>
      </div>
    </AppCard>

    <!-- 新增 / 编辑负责人弹窗 -->
    <AppModal
      v-model="modalOpen"
      width="md"
      :title="editingId ? '编辑负责人' : '新增负责人'"
      :subtitle="editingId ? '修改负责人的基本信息与启用状态。' : '录入常驻负责人，支持在系统详情或投递材料时一键引用。'"
    >
      <form class="flex flex-col gap-4" @submit.prevent="submitForm">
        <div>
          <label class="block text-xs font-semibold text-slate-700 mb-1">
            邮箱地址 <span class="text-rose-500">*</span>
          </label>
          <input
            v-model="form.email"
            type="email"
            placeholder="例如 ops@example.com"
            class="h-9 w-full rounded-[var(--radius-ctl)] border bg-white px-3 text-xs outline-none transition-colors"
            :class="formError && !form.email ? 'border-rose-400 ring-2 ring-rose-100' : 'border-slate-200/80 focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10'"
            required
            :disabled="submitting"
          >
          <p class="mt-1 text-[0.68rem] text-slate-400">邮箱在负责人列表中须唯一，审核结论与整改邮件将发送至该地址。</p>
        </div>

        <div>
          <label class="block text-xs font-semibold text-slate-700 mb-1">姓名</label>
          <input
            v-model="form.name"
            type="text"
            placeholder="负责人姓名"
            class="h-9 w-full rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-3 text-xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10"
            :disabled="submitting"
          >
        </div>

        <div>
          <label class="block text-xs font-semibold text-slate-700 mb-1">角色/职责</label>
          <input
            v-model="form.role"
            type="text"
            placeholder="如：运维保障 / 系统架构 / 研发负责人"
            class="h-9 w-full rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-3 text-xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10"
            :disabled="submitting"
          >
        </div>

        <div>
          <label class="block text-xs font-semibold text-slate-700 mb-1">联系电话</label>
          <input
            v-model="form.phone"
            type="tel"
            placeholder="手机号码或座机"
            class="h-9 w-full rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-3 text-xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10"
            :disabled="submitting"
          >
        </div>

        <div class="flex items-center gap-2 pt-1">
          <input
            id="modal-enabled-checkbox"
            v-model="form.enabled"
            type="checkbox"
            class="h-4 w-4 rounded accent-blue-600"
            :disabled="submitting"
          >
          <label for="modal-enabled-checkbox" class="text-xs font-medium text-slate-700 cursor-pointer">
            启用该负责人（停用后在表单快捷选择时默认不可见）
          </label>
        </div>

        <p v-if="formError" class="rounded-[var(--radius-ctl)] border border-rose-200 bg-rose-50/80 px-3 py-2 text-xs text-rose-700">
          {{ formError }}
        </p>
      </form>

      <template #footer>
        <button type="button" class="btn" :disabled="submitting" @click="modalOpen = false">取消</button>
        <button type="button" class="btn btn-primary" :disabled="submitting" @click="submitForm">
          {{ submitting ? '保存中…' : '确认保存' }}
        </button>
      </template>
    </AppModal>

    <!-- 删除确认弹窗 -->
    <AppModal
      v-model="deleteConfirmOpen"
      width="sm"
      title="确认删除负责人"
    >
      <div class="space-y-2 text-sm text-slate-600">
        <p>确认要将负责人 <strong class="text-slate-900 font-semibold">{{ targetDelete?.name || targetDelete?.email }}</strong> 从列表中删除吗？</p>
        <p class="text-xs text-slate-400 leading-normal">此操作仅移除该全局模板条目，不会影响已在具体系统中保存的关联记录。</p>
      </div>

      <template #footer>
        <button type="button" class="btn" :disabled="deleting" @click="deleteConfirmOpen = false">取消</button>
        <button type="button" class="btn btn-danger" :disabled="deleting" @click="confirmDelete">
          {{ deleting ? '删除中…' : '确认删除' }}
        </button>
      </template>
    </AppModal>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref, watch } from 'vue'
import { BookUser, Edit2, RefreshCw, Search, Trash2, UserPlus } from 'lucide-vue-next'
import AppCard from '../ui/AppCard.vue'
import AppModal from '../ui/AppModal.vue'
import EmptyState from '../ui/EmptyState.vue'
import {
  createAddressBookContact,
  deleteAddressBookContact,
  fetchAddressBookContacts,
  updateAddressBookContact,
} from '../../api'
import { formatDate, readError } from '../../lib/format'

const emit = defineEmits(['notify'])

const contacts = ref([])
const total = ref(0)
const loading = ref(false)
const searchQuery = ref('')
const selectedEnabled = ref('all') // 'all' | true | false

const updatingStatusId = ref(null)
const modalOpen = ref(false)
const editingId = ref(null)
const submitting = ref(false)
const formError = ref('')

const deleteConfirmOpen = ref(false)
const targetDelete = ref(null)
const deleting = ref(false)

const form = reactive({
  name: '',
  email: '',
  role: '',
  phone: '',
  enabled: true,
})

const statusOptions = [
  { label: '全部', value: 'all' },
  { label: '仅已启用', value: true },
  { label: '仅已停用', value: false },
]

function changeFilter(val) {
  selectedEnabled.value = val
  loadData()
}

let searchTimer = null
watch(searchQuery, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    loadData()
  }, 250)
})

async function loadData() {
  loading.value = true
  try {
    const params = {
      limit: 100,
      offset: 0,
    }
    if (searchQuery.value.trim()) {
      params.q = searchQuery.value.trim()
    }
    if (selectedEnabled.value !== 'all') {
      params.enabled = selectedEnabled.value
    }
    const res = await fetchAddressBookContacts(params)
    contacts.value = res.items || []
    total.value = res.total ?? contacts.value.length
  } catch (error) {
    emit('notify', {
      title: '负责人加载失败',
      message: readError(error, '网络错误，请稍后重试。'),
      tone: 'bad',
    })
  } finally {
    loading.value = false
  }
}

function openCreateModal() {
  editingId.value = null
  form.name = ''
  form.email = ''
  form.role = ''
  form.phone = ''
  form.enabled = true
  formError.value = ''
  modalOpen.value = true
}

function openEditModal(item) {
  editingId.value = item.id
  form.name = item.name || ''
  form.email = item.email || ''
  form.role = item.role || ''
  form.phone = item.phone || ''
  form.enabled = item.enabled !== false
  formError.value = ''
  modalOpen.value = true
}

async function submitForm() {
  formError.value = ''
  const email = form.email.trim().toLowerCase()
  if (!email) {
    formError.value = '请输入有效的邮箱地址。'
    return
  }
  submitting.value = true
  try {
    const payload = {
      name: form.name.trim(),
      email,
      role: form.role.trim(),
      phone: form.phone.trim(),
      enabled: Boolean(form.enabled),
    }

    if (editingId.value) {
      await updateAddressBookContact(editingId.value, payload)
      emit('notify', {
        title: '修改成功',
        message: `已更新负责人【${payload.name || payload.email}】信息。`,
        tone: 'ok',
      })
    } else {
      await createAddressBookContact(payload)
      emit('notify', {
        title: '添加成功',
        message: `已新增负责人【${payload.name || payload.email}】。`,
        tone: 'ok',
      })
    }
    modalOpen.value = false
    await loadData()
  } catch (error) {
    formError.value = readError(error, '操作失败，请检查输入或稍后重试。')
  } finally {
    submitting.value = false
  }
}

async function toggleEnabled(item) {
  updatingStatusId.value = item.id
  try {
    await updateAddressBookContact(item.id, {
      name: item.name,
      email: item.email,
      role: item.role,
      phone: item.phone,
      enabled: !item.enabled,
    })
    item.enabled = !item.enabled
    emit('notify', {
      title: '状态更新',
      message: `${item.name || item.email} 已设置为【${item.enabled ? '启用' : '停用'}】。`,
      tone: 'info',
    })
  } catch (error) {
    emit('notify', {
      title: '状态切换失败',
      message: readError(error, '无法修改状态，请重试。'),
      tone: 'bad',
    })
  } finally {
    updatingStatusId.value = null
  }
}

function openDeleteConfirm(item) {
  targetDelete.value = item
  deleteConfirmOpen.value = true
}

async function confirmDelete() {
  if (!targetDelete.value) return
  deleting.value = true
  try {
    await deleteAddressBookContact(targetDelete.value.id)
    deleteConfirmOpen.value = false
    emit('notify', {
      title: '已删除',
      message: `已删除负责人【${targetDelete.value.name || targetDelete.value.email}】。`,
      tone: 'ok',
    })
    targetDelete.value = null
    await loadData()
  } catch (error) {
    emit('notify', {
      title: '删除失败',
      message: readError(error, '无法删除该负责人，请重试。'),
      tone: 'bad',
    })
  } finally {
    deleting.value = false
  }
}

onMounted(() => {
  loadData()
})
</script>
