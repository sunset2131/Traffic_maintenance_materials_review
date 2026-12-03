<template>
  <header class="sticky top-0 z-40 border-b border-slate-200/60 bg-white/75 backdrop-blur-md transition-colors">
    <div class="mx-auto flex h-14 w-full max-w-[1600px] items-center gap-2 px-3 lg:px-4 2xl:px-5">
      <button type="button" class="btn btn-soft h-9 w-9 p-0 lg:hidden" aria-label="切换导航" @click="$emit('toggle-nav')">
        <Menu :size="19" />
      </button>

      <button type="button" class="group flex min-w-0 items-center gap-2 whitespace-nowrap transition-transform active:scale-[0.98] sm:shrink-0" @click="$emit('go-home')">
        <span class="chip h-8.5 w-8.5 shrink-0 border border-blue-500/15 bg-blue-50/80 text-[color:var(--color-primary)] shadow-xs">
          <ShieldCheck :size="18" />
        </span>
        <span class="truncate text-[15px] font-bold tracking-tight text-slate-800">纳管材料预审平台</span>
      </button>

      <nav class="ml-1 hidden shrink-0 items-center gap-0.5 2xl:ml-2 lg:flex" aria-label="主导航">
        <button
          v-for="item in nav"
          :key="item.key"
          type="button"
          class="h-8.5 shrink-0 whitespace-nowrap rounded-[var(--radius-ctl)] px-1.5 text-[13px] font-medium transition-[background-color,color] xl:px-2 2xl:px-2.5 2xl:text-sm"
          :class="active === item.key
            ? 'bg-blue-50/90 text-blue-700 font-semibold shadow-[inset_0_0_0_1px_rgba(191,219,254,0.9)]'
            : 'text-slate-600 hover:bg-slate-100/70 hover:text-slate-900'"
          @click="$emit('navigate', item.key)"
        >
          {{ item.label }}
        </button>
      </nav>

      <div class="ml-auto flex shrink-0 items-center gap-1.5 2xl:gap-2">
        <div ref="searchWrap" class="relative hidden md:block">
          <label class="flex h-9 items-center gap-1.5 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-slate-50/70 px-2 transition-all duration-200 focus-within:border-blue-500 focus-within:bg-white focus-within:ring-2 focus-within:ring-blue-500/15 2xl:px-2.5">
            <Search :size="15" class="shrink-0 text-slate-400" />
            <input
              v-model="term"
              type="search"
              placeholder="搜索系统或域..."
              class="h-full w-18 bg-transparent text-xs outline-none transition-[width] duration-200 ease-out placeholder:text-slate-400 focus:w-28 xl:w-20 xl:text-[13px] xl:focus:w-32 2xl:w-32 2xl:text-sm 2xl:focus:w-48"
              @focus="searchOpen = true; templatesOpen = false; accountOpen = false"
              @input="searchOpen = true"
              @keydown.esc="closeResults"
              @keydown.enter.prevent="openFirst"
            >
          </label>

          <div
            v-if="searchOpen && term.trim()"
            class="glass-panel absolute right-0 z-50 mt-2 w-84 overflow-hidden rounded-[var(--radius-card)] border border-slate-200/80 shadow-[var(--shadow-pop)]"
          >
            <p class="border-b border-slate-100 bg-slate-50/60 px-3.5 py-2 text-[0.68rem] font-semibold text-slate-500">
              {{ matches.length ? `找到 ${matches.length} 个匹配系统` : '没有匹配的系统' }}
            </p>
            <ul v-if="matches.length" class="max-h-80 divide-y divide-slate-100/80 overflow-y-auto">
              <li v-for="system in matches" :key="system.id">
                <button type="button" class="row row-hover w-full text-left" @click="pick(system)">
                  <IconChip :icon="overallStatus(system) === 'passed' ? CircleCheck : TriangleAlert" :tone="overallStatus(system) === 'passed' ? 'ok' : 'bad'" size="sm" />
                  <span class="min-w-0 flex-1">
                    <span class="block truncate text-sm font-semibold text-slate-800">{{ system.display_name || system.system_name }}</span>
                    <span class="mt-0.5 block text-xs text-slate-500">{{ domainLabel(system) }} · {{ system.run_count || 0 }} 轮审核</span>
                  </span>
                  <span class="num shrink-0 text-sm font-semibold text-slate-700">{{ formatScore(overallScore(system)) }}分</span>
                </button>
              </li>
            </ul>
            <p v-else class="px-3 py-6 text-center text-sm text-slate-500">换个关键词试试。</p>
          </div>
        </div>

        <div ref="templateWrap" class="relative">
          <button
            type="button"
            class="btn btn-soft h-9 px-2 text-xs xl:px-2.5 xl:text-[13px]"
            aria-label="下载材料模板"
            :aria-expanded="templatesOpen"
            aria-haspopup="menu"
            @click="accountOpen = false; searchOpen = false; toggleTemplates()"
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

        <button type="button" class="btn h-9 px-2 text-xs xl:px-2.5 xl:text-[13px]" aria-label="投递纳管材料" :disabled="loading" @click="$emit('upload')">
          <Plus :size="15" stroke-width="2" />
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
            @click="templatesOpen = false; searchOpen = false; accountOpen = !accountOpen"
          >
            <UserRound :size="15" aria-hidden="true" />
            <span class="hidden max-w-20 truncate xl:inline">{{ username }}</span>
            <ChevronDown
              :size="13"
              class="hidden transition-transform duration-150 xl:block"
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
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ChevronDown, CircleCheck, Download, FileArchive, LoaderCircle,
  KeyRound, LogOut, Menu, Plus, RefreshCw, Search, ShieldCheck, TriangleAlert, UserRound,
} from 'lucide-vue-next'
import IconChip from '../ui/IconChip.vue'
import { useMaterialTemplates } from '../../composables/useMaterialTemplates'
import { domainLabel, ensureArray, formatScore, overallScore, overallStatus } from '../../lib/format'

const props = defineProps({
  active: { type: String, default: 'overview' },
  loading: { type: Boolean, default: false },
  query: { type: String, default: '' },
  nav: { type: Array, default: () => [] },
  systems: { type: Array, default: () => [] },
  username: { type: String, default: 'admin' },
})

const emit = defineEmits(['navigate', 'upload', 'refresh', 'toggle-nav', 'go-home', 'update:query', 'open-system', 'notify', 'change-password', 'logout'])

const accountWrap = ref(null)
const accountButton = ref(null)
const accountOpen = ref(false)

const searchWrap = ref(null)
const term = ref('')
const searchOpen = ref(false)

const templateWrap = ref(null)
const templatesOpen = ref(false)
const {
  templates,
  loading: templatesLoading,
  error: templateError,
  downloadingId,
  load: loadTemplates,
  download: downloadTemplateFile,
} = useMaterialTemplates()

const matches = computed(() => {
  const keyword = term.value.trim().toLowerCase()
  if (!keyword) return []
  return props.systems
    .filter((system) => {
      // 多域系统的域是集合，搜索词匹配集合里的任一域或后端拼好的 domain_label。
      const haystack = [
        system.display_name, system.system_name, system.domain_label,
        system.domain, ...ensureArray(system.review_domains),
      ].filter(Boolean).join(' ').toLowerCase()
      return haystack.includes(keyword)
    })
    .slice(0, 8)
})

watch(
  () => props.query,
  (value) => { if (!value) term.value = '' },
)

function pick(system) {
  emit('open-system', system)
  closeResults()
}

function openFirst() {
  if (matches.value.length) pick(matches.value[0])
}

function closeResults() {
  searchOpen.value = false
  term.value = ''
}

// 模板列表按需拉取一次，避免每次进入工作台都请求。
async function toggleTemplates() {
  templatesOpen.value = !templatesOpen.value
  if (templatesOpen.value) await loadTemplates()
}

async function downloadTemplate(template) {
  const result = await downloadTemplateFile(template)
  if (result.ok) {
    emit('notify', { title: '模板已开始下载', message: result.filename, tone: 'ok' })
    return
  }
  if (result.message) {
    emit('notify', {
      title: '模板下载失败',
      message: result.message,
      tone: 'bad',
      icon: TriangleAlert,
    })
  }
}

function onPointerDown(event) {
  if (searchOpen.value && !searchWrap.value?.contains(event.target)) {
    searchOpen.value = false
  }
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
