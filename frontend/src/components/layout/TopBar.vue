<template>
  <header class="sticky top-0 z-40 border-b border-[color:var(--color-hair)] bg-white/85 backdrop-blur">
    <div class="mx-auto flex h-14 w-full max-w-[1600px] items-center gap-4 px-4 lg:px-7">
      <button type="button" class="btn btn-soft h-9 w-9 p-0 lg:hidden" aria-label="切换导航" @click="$emit('toggle-nav')">
        <Menu :size="19" />
      </button>

      <button type="button" class="flex items-center gap-2.5" @click="$emit('go-home')">
        <span class="chip h-8 w-8 bg-[color:var(--color-primary-soft)] text-[color:var(--color-primary)]">
          <ShieldCheck :size="17" />
        </span>
        <span class="text-[15px] font-bold tracking-tight text-[color:var(--color-ink)]">交维审核台</span>
      </button>

      <nav class="ml-4 hidden items-center gap-1 lg:flex" aria-label="主导航">
        <button
          v-for="item in nav"
          :key="item.key"
          type="button"
          class="h-9 rounded-[var(--radius-ctl)] px-3 text-sm font-medium transition-colors"
          :class="active === item.key
            ? 'bg-[color:var(--color-primary-soft)] text-[color:var(--color-primary-dark)]'
            : 'text-[color:var(--color-muted)] hover:bg-[#f2f4f7] hover:text-[color:var(--color-ink)]'"
          @click="$emit('navigate', item.key)"
        >
          {{ item.label }}
        </button>
      </nav>

      <div class="ml-auto flex items-center gap-2">
        <div ref="searchWrap" class="relative hidden md:block">
          <label class="flex h-9 items-center gap-2 rounded-[var(--radius-ctl)] border border-[color:var(--color-hair-strong)] bg-[#f8f9fb] px-3 focus-within:border-[color:var(--color-primary)]">
            <Search :size="15" class="shrink-0 text-[color:var(--color-faint)]" />
            <input
              v-model="term"
              type="search"
              placeholder="搜索系统"
              class="h-full w-40 bg-transparent text-sm outline-none placeholder:text-[color:var(--color-faint)] xl:w-56"
              @keydown.esc="closeResults"
              @keydown.enter.prevent="openFirst"
            >
          </label>

          <div
            v-if="term.trim()"
            class="absolute right-0 z-50 mt-1.5 w-80 overflow-hidden rounded-[var(--radius-card)] border border-[color:var(--color-hair)] bg-white shadow-[var(--shadow-pop)]"
          >
            <p class="border-b border-[color:var(--color-hair)] px-3 py-2 text-[0.68rem] font-semibold text-[color:var(--color-muted)]">
              {{ matches.length ? `找到 ${matches.length} 个系统` : '没有匹配的系统' }}
            </p>
            <ul v-if="matches.length" class="max-h-80 overflow-y-auto">
              <li v-for="system in matches" :key="system.id">
                <button type="button" class="row row-hover w-full text-left" @click="pick(system)">
                  <IconChip :icon="system.latest_status === 'passed' ? CircleCheck : TriangleAlert" :tone="system.latest_status === 'passed' ? 'ok' : 'bad'" size="sm" />
                  <span class="min-w-0 flex-1">
                    <span class="block truncate text-sm font-semibold text-[color:var(--color-ink)]">{{ system.display_name || system.system_name }}</span>
                    <span class="mt-0.5 block text-xs text-[color:var(--color-muted)]">{{ system.domain || '—' }} 域 · {{ system.run_count || 0 }} 轮</span>
                  </span>
                  <span class="num shrink-0 text-sm font-semibold text-[color:var(--color-ink-soft)]">{{ formatScore(system.latest_score) }}</span>
                </button>
              </li>
            </ul>
            <p v-else class="px-3 py-6 text-center text-sm text-[color:var(--color-muted)]">换个关键词试试。</p>
          </div>
        </div>

        <button type="button" class="btn h-9 px-3" :disabled="loading" @click="$emit('upload')">
          <Plus :size="16" />
          <span class="hidden sm:inline">新增系统纳管材料</span>
        </button>

        <button type="button" class="btn btn-soft h-9 w-9 p-0" aria-label="刷新" title="刷新" :disabled="loading" @click="$emit('refresh')">
          <RefreshCw :size="17" :class="loading && 'animate-spin'" />
        </button>
      </div>
    </div>
  </header>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { CircleCheck, Menu, Plus, RefreshCw, Search, ShieldCheck, TriangleAlert } from 'lucide-vue-next'
import IconChip from '../ui/IconChip.vue'
import { formatScore } from '../../lib/format'

const props = defineProps({
  active: { type: String, default: 'overview' },
  loading: { type: Boolean, default: false },
  query: { type: String, default: '' },
  nav: { type: Array, default: () => [] },
  systems: { type: Array, default: () => [] },
})

const emit = defineEmits(['navigate', 'upload', 'refresh', 'toggle-nav', 'go-home', 'update:query', 'open-system'])

const searchWrap = ref(null)
const term = ref('')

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
  term.value = ''
}

function onPointerDown(event) {
  if (!searchWrap.value?.contains(event.target)) {
    /* 点击外部仅收起结果，保留输入内容 */
  }
}

onMounted(() => document.addEventListener('pointerdown', onPointerDown))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onPointerDown))
</script>