<template>
  <header class="sticky top-0 z-40 border-b border-slate-200/60 bg-white/75 backdrop-blur-md transition-colors">
    <div class="mx-auto flex h-14 w-full max-w-[1600px] items-center gap-4 px-4 lg:px-7">
      <button type="button" class="btn btn-soft h-9 w-9 p-0 lg:hidden" aria-label="切换导航" @click="$emit('toggle-nav')">
        <Menu :size="19" />
      </button>

      <button type="button" class="group flex items-center gap-2.5 transition-transform active:scale-[0.98]" @click="$emit('go-home')">
        <span class="chip h-8.5 w-8.5 border border-blue-500/15 bg-blue-50/80 text-[color:var(--color-primary)] shadow-xs">
          <ShieldCheck :size="18" />
        </span>
        <span class="text-[15px] font-bold tracking-tight text-slate-800">交维审核台</span>
      </button>

      <nav class="ml-4 hidden items-center gap-1 lg:flex" aria-label="主导航">
        <button
          v-for="item in nav"
          :key="item.key"
          type="button"
          class="h-9 rounded-[var(--radius-ctl)] px-3 text-sm font-medium transition-[background-color,color]"
          :class="active === item.key
            ? 'bg-blue-50/90 text-blue-700 font-semibold shadow-[inset_0_0_0_1px_rgba(191,219,254,0.9)]'
            : 'text-slate-600 hover:bg-slate-100/70 hover:text-slate-900'"
          @click="$emit('navigate', item.key)"
        >
          {{ item.label }}
        </button>
      </nav>

      <div class="ml-auto flex items-center gap-2.5">
        <div ref="searchWrap" class="relative hidden md:block">
          <label class="flex h-9 items-center gap-2 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-slate-50/70 px-3 transition-colors focus-within:border-blue-500 focus-within:bg-white focus-within:ring-2 focus-within:ring-blue-500/15">
            <Search :size="15" class="shrink-0 text-slate-400" />
            <input
              v-model="term"
              type="search"
              placeholder="搜索系统名称或域..."
              class="h-full w-40 bg-transparent text-sm outline-none placeholder:text-slate-400 xl:w-56"
              @focus="searchOpen = true"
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
                  <IconChip :icon="system.latest_status === 'passed' ? CircleCheck : TriangleAlert" :tone="system.latest_status === 'passed' ? 'ok' : 'bad'" size="sm" />
                  <span class="min-w-0 flex-1">
                    <span class="block truncate text-sm font-semibold text-slate-800">{{ system.display_name || system.system_name }}</span>
                    <span class="mt-0.5 block text-xs text-slate-500">{{ system.domain || '—' }} 域 · {{ system.run_count || 0 }} 轮审核</span>
                  </span>
                  <span class="num shrink-0 text-sm font-semibold text-slate-700">{{ formatScore(system.latest_score) }}分</span>
                </button>
              </li>
            </ul>
            <p v-else class="px-3 py-6 text-center text-sm text-slate-500">换个关键词试试。</p>
          </div>
        </div>

        <div ref="templateWrap" class="relative">
          <button
            type="button"
            class="btn btn-soft h-9 px-3"
            :aria-expanded="templatesOpen"
            aria-haspopup="menu"
            @click="toggleTemplates"
          >
            <Download :size="15" />
            <span class="hidden sm:inline">下载材料模板</span>
            <ChevronDown :size="13" class="transition-transform" :class="templatesOpen && 'rotate-180'" />
          </button>

          <div
            v-if="templatesOpen"
            class="glass-panel absolute right-0 z-50 mt-2 w-80 overflow-hidden rounded-[var(--radius-card)] border border-slate-200/80 shadow-[var(--shadow-pop)]"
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
              <button type="button" class="btn h-7 px-2 text-xs" @click="loadTemplates">重试</button>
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

        <button type="button" class="btn h-9 px-3" :disabled="loading" @click="$emit('upload')">
          <Plus :size="15" stroke-width="2" />
          <span class="hidden sm:inline">投递纳管材料</span>
        </button>

        <button type="button" class="btn btn-soft h-9 w-9 p-0" aria-label="刷新" title="刷新数据" :disabled="loading" @click="$emit('refresh')">
          <RefreshCw :size="16" :class="loading && 'animate-spin'" />
        </button>
      </div>
    </div>
  </header>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ChevronDown, CircleCheck, Download, FileArchive, LoaderCircle,
  Menu, Plus, RefreshCw, Search, ShieldCheck, TriangleAlert,
} from 'lucide-vue-next'
import IconChip from '../ui/IconChip.vue'
import { downloadMaterialTemplate, fetchMaterialTemplates } from '../../api'
import { formatScore, readBlobError, readError } from '../../lib/format'

const props = defineProps({
  active: { type: String, default: 'overview' },
  loading: { type: Boolean, default: false },
  query: { type: String, default: '' },
  nav: { type: Array, default: () => [] },
  systems: { type: Array, default: () => [] },
})

const emit = defineEmits(['navigate', 'upload', 'refresh', 'toggle-nav', 'go-home', 'update:query', 'open-system', 'notify'])

const searchWrap = ref(null)
const term = ref('')
const searchOpen = ref(false)

const templateWrap = ref(null)
const templatesOpen = ref(false)
const templates = ref([])
const templatesLoading = ref(false)
const templateError = ref('')
const downloadingId = ref(null)

const matches = computed(() => {
  const keyword = term.value.trim().toLowerCase()
  if (!keyword) return []
  return props.systems
    .filter((system) => {
      const haystack = [system.display_name, system.system_name, system.domain].filter(Boolean).join(' ').toLowerCase()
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
  if (templatesOpen.value && !templates.value.length && !templatesLoading.value) {
    await loadTemplates()
  }
}

async function loadTemplates() {
  templatesLoading.value = true
  templateError.value = ''
  try {
    templates.value = await fetchMaterialTemplates()
  } catch (error) {
    templateError.value = readError(error, '模板列表加载失败。')
  } finally {
    templatesLoading.value = false
  }
}

async function downloadTemplate(template) {
  if (downloadingId.value) return
  downloadingId.value = template.id
  try {
    const { blob, filename } = await downloadMaterialTemplate(template.id)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
    emit('notify', { title: '模板已开始下载', message: filename, tone: 'ok' })
  } catch (error) {
    emit('notify', {
      title: '模板下载失败',
      message: await readBlobError(error, '模板下载失败，请稍后重试。'),
      tone: 'bad',
      icon: TriangleAlert,
    })
  } finally {
    downloadingId.value = null
  }
}

function onPointerDown(event) {
  if (searchOpen.value && !searchWrap.value?.contains(event.target)) {
    searchOpen.value = false
  }
  if (templatesOpen.value && !templateWrap.value?.contains(event.target)) {
    templatesOpen.value = false
  }
}

onMounted(() => document.addEventListener('pointerdown', onPointerDown))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onPointerDown))
</script>
