<template>
  <header class="sticky top-0 z-40 border-b border-slate-200/60 bg-white/80 backdrop-blur-md transition-colors">
    <div class="mx-auto flex h-14 w-full max-w-[1600px] items-center gap-2 px-2.5 sm:px-3 lg:px-5">
      <!-- 移动端侧栏开关 -->
      <button type="button" class="btn btn-soft h-9 w-9 shrink-0 p-0 lg:hidden" aria-label="切换导航" @click="$emit('toggle-nav')">
        <Menu :size="19" />
      </button>

      <!-- 详情 / 设置页快捷返回 -->
      <button
        v-if="canGoBack"
        type="button"
        class="btn btn-soft h-8.5 shrink-0 gap-1 px-2.5 text-xs font-medium text-slate-600"
        title="返回上一页"
        @click="$emit('go-back')"
      >
        <ArrowLeft :size="14" />
        <span class="hidden sm:inline">返回</span>
      </button>

      <!-- 动态可点击面包屑 -->
      <nav class="flex min-w-0 items-center gap-1 overflow-hidden text-[13px] max-sm:flex-1 max-sm:text-xs" aria-label="当前位置">
        <template v-for="(crumb, idx) in breadcrumbs" :key="`${crumb.label}-${idx}`">
          <ChevronRight v-if="idx > 0" :size="13" class="shrink-0 text-slate-300 max-sm:hidden" aria-hidden="true" />
          <button
            v-if="crumb.clickable"
            type="button"
            class="truncate rounded-md px-1.5 py-1 font-medium text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900 max-sm:px-1"
            :class="idx < breadcrumbs.length - 1 && 'max-sm:hidden'"
            @click="$emit('crumb-click', crumb)"
          >
            {{ crumb.label }}
          </button>
          <span
            v-else
            class="truncate px-1 py-1 max-sm:px-1"
            :class="[idx === breadcrumbs.length - 1 ? 'font-semibold text-slate-800' : 'text-slate-400', idx < breadcrumbs.length - 1 && 'max-sm:hidden']"
            :title="crumb.label"
          >
            {{ crumb.label }}
          </span>
        </template>
      </nav>

      <!-- 右侧快捷工具条 -->
      <div class="ml-auto flex shrink-0 items-center gap-0.5 sm:gap-2">
        <!-- Ctrl+K 全局快捷检索入口 -->
        <button
          type="button"
          class="group flex h-9 items-center gap-2 rounded-[var(--radius-ctl)] border border-slate-200/85 bg-slate-50/75 px-2.5 text-xs text-slate-500 transition-all hover:border-blue-300 hover:bg-white hover:text-slate-700 hover:shadow-2xs md:w-52 lg:w-60"
          aria-label="打开全局搜索与快捷面板 (Ctrl+K)"
          title="全局搜索与快捷跳转 (Ctrl+K)"
          @click="$emit('open-palette')"
        >
          <Search :size="14" class="shrink-0 text-slate-400 group-hover:text-blue-500" />
          <span class="hidden min-w-0 flex-1 truncate text-left md:inline">搜索系统或快捷操作…</span>
          <kbd class="hidden shrink-0 rounded border border-slate-200/90 bg-white px-1.5 py-0.5 font-sans text-[10px] font-semibold text-slate-400 shadow-2xs md:inline-block">
            Ctrl K
          </kbd>
        </button>

        <div ref="templateWrap" class="relative max-[359px]:hidden">
          <button
            type="button"
            class="btn btn-soft h-9 px-2.5 text-xs xl:text-[13px]"
            aria-label="下载材料模板"
            :aria-expanded="templatesOpen"
            aria-haspopup="menu"
            @click="accountOpen = false; toggleTemplates()"
          >
            <Download :size="15" />
            <span class="hidden sm:inline">下载材料模板</span>
            <ChevronDown :size="13" class="hidden transition-transform sm:block" :class="templatesOpen && 'rotate-180'" />
          </button>

          <div
            v-if="templatesOpen"
            class="glass-panel fixed inset-x-3 top-14 z-50 mt-2 overflow-hidden rounded-[var(--radius-card)] border border-slate-200/80 shadow-[var(--shadow-pop)] sm:absolute sm:inset-x-auto sm:top-auto sm:right-0 sm:w-80"
            role="menu"
          >
            <p class="border-b border-slate-100 bg-slate-50/60 px-3.5 py-2 text-[0.68rem] font-semibold text-slate-500">
              下载纳管材料模板
            </p>
            <p v-if="templatesLoading" class="flex items-center gap-2 px-3.5 py-4 text-xs text-slate-500">
              <LoaderCircle :size="13" class="animate-spin text-blue-500" /> 正在加载模板…
            </p>
            <p v-else-if="templateError" class="flex items-center justify-between gap-2 px-3.5 py-3 text-xs text-rose-600">
              <span>{{ templateError }}</span>
              <button type="button" class="btn h-7 px-2 text-xs" @click="loadTemplates({ force: true })">重试</button>
            </p>
            <ul v-else-if="templates.length" class="max-h-80 divide-y divide-slate-100/80 overflow-y-auto">
              <li v-for="template in templates" :key="template.id">
                <button
                  type="button"
                  class="row row-hover w-full text-left"
                  :disabled="downloadingId === template.id"
                  role="menuitem"
                  @click="downloadTemplate(template)"
                >
                  <IconChip :icon="FileArchive" :tone="downloadingId === template.id ? 'info' : 'primary'" size="sm" />
                  <span class="min-w-0 flex-1">
                    <span class="block truncate text-sm font-semibold text-slate-800">{{ template.name }}</span>
                    <span class="mt-0.5 block truncate text-xs text-slate-500">{{ template.filename }}</span>
                  </span>
                  <LoaderCircle v-if="downloadingId === template.id" :size="14" class="shrink-0 animate-spin text-blue-500" />
                  <Download v-else :size="15" class="shrink-0 text-slate-300" />
                </button>
              </li>
            </ul>
            <p v-else class="px-3.5 py-6 text-center text-sm text-slate-500">暂无可下载模板。</p>
          </div>
        </div>

        <button type="button" class="btn btn-primary h-9 px-2.5 text-xs xl:px-3 xl:text-[13px]" aria-label="投递纳管材料" :disabled="loading" @click="$emit('upload')">
          <Plus :size="15" stroke-width="2.2" />
          <span class="hidden sm:inline">投递纳管材料</span>
        </button>

        <button type="button" class="btn btn-soft h-9 w-9 p-0" aria-label="刷新" title="刷新数据" :disabled="loading" @click="$emit('refresh')">
          <RefreshCw :size="16" :class="loading && 'animate-spin'" />
        </button>

        <div ref="accountWrap" class="relative" @keydown.esc="closeAccountFromKeyboard">
          <button
            ref="accountButton"
            type="button"
            class="btn btn-soft h-9 gap-1.5 px-2 text-xs font-medium text-slate-700 xl:px-2.5"
            :class="accountOpen && '!bg-blue-50/90 !text-blue-700'"
            :aria-label="`${username} 账号操作`"
            aria-haspopup="menu"
            :aria-expanded="accountOpen"
            aria-controls="account-actions"
            @click="templatesOpen = false; accountOpen = !accountOpen"
          >
            <UserRound :size="15" aria-hidden="true" />
            <span class="hidden max-w-20 truncate sm:inline">{{ username }}</span>
            <ChevronDown
              :size="13"
              class="hidden transition-transform duration-150 sm:block"
              :class="accountOpen && 'rotate-180'"
              aria-hidden="true"
            />
          </button>
          <div
            v-show="accountOpen"
            id="account-actions"
            role="menu"
            class="glass-panel absolute right-0 z-50 mt-2 w-44 overflow-hidden rounded-[14px] border border-slate-200/80 p-1.5 shadow-[var(--shadow-pop)]"
          >
            <div class="mb-1 flex items-center gap-2 border-b border-slate-100 px-2.5 pt-1 pb-2">
              <span class="h-2 w-2 shrink-0 rounded-full bg-emerald-500" aria-hidden="true" />
              <div class="min-w-0 flex-1">
                <p class="truncate text-xs font-semibold text-slate-800">{{ username }}</p>
                <p class="text-[11px] text-slate-400">管理员已登录</p>
              </div>
            </div>
            <button
              type="button"
              role="menuitem"
              class="flex h-9 w-full items-center gap-2 rounded-[8px] px-2.5 text-left text-[13px] font-medium text-slate-700 transition-colors hover:bg-blue-50/75 hover:text-blue-700"
              @click="accountAction('change-password')"
            >
              <KeyRound :size="14" class="shrink-0" aria-hidden="true" />
              <span>修改密码</span>
            </button>
            <button
              type="button"
              role="menuitem"
              class="flex h-9 w-full items-center gap-2 rounded-[8px] px-2.5 text-left text-[13px] font-medium text-rose-600 transition-colors hover:bg-rose-50/85 hover:text-rose-700"
              @click="accountAction('logout')"
            >
              <LogOut :size="14" class="shrink-0" aria-hidden="true" />
              <span>退出登录</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  </header>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import {
  ArrowLeft, ChevronDown, ChevronRight, Download, FileArchive, LoaderCircle,
  KeyRound, LogOut, Menu, Plus, RefreshCw, Search, UserRound,
} from 'lucide-vue-next'
import IconChip from '../ui/IconChip.vue'
import { useMaterialTemplates } from '../../composables/useMaterialTemplates'

defineProps({
  loading: { type: Boolean, default: false },
  username: { type: String, default: 'admin' },
  breadcrumbs: { type: Array, default: () => [{ label: '工作台' }] },
  canGoBack: { type: Boolean, default: false },
})

const emit = defineEmits([
  'upload', 'refresh', 'toggle-nav', 'go-back', 'crumb-click',
  'open-palette', 'notify', 'change-password', 'logout',
])

const accountWrap = ref(null)
const accountButton = ref(null)
const accountOpen = ref(false)

const templateWrap = ref(null)
const templatesOpen = ref(false)
const {
  templates,
  loading: templatesLoading,
  error: templateError,
  downloadingId,
  load: loadTemplates,
  download,
} = useMaterialTemplates()

async function toggleTemplates() {
  templatesOpen.value = !templatesOpen.value
  if (templatesOpen.value) {
    await loadTemplates()
  }
}

async function downloadTemplate(template) {
  const result = await download(template)
  if (result.ok) {
    templatesOpen.value = false
  } else if (result.message) {
    emit('notify', {
      title: '模板下载失败',
      message: result.message,
      tone: 'bad',
    })
  }
}

function onPointerDown(event) {
  if (templatesOpen.value && !templateWrap.value?.contains(event.target)) {
    templatesOpen.value = false
  }
  if (accountOpen.value && !accountWrap.value?.contains(event.target)) {
    accountOpen.value = false
  }
}

function closeAccountFromKeyboard() {
  if (!accountOpen.value) return
  accountOpen.value = false
  accountButton.value?.focus()
}

function accountAction(action) {
  closeAccountFromKeyboard()
  emit(action)
}

onMounted(() => document.addEventListener('pointerdown', onPointerDown))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onPointerDown))
</script>
