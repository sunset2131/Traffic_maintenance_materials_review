<template>
  <aside
    class="side-nav fixed inset-y-0 left-0 z-50 flex h-screen shrink-0 flex-col border-r border-slate-200/70 bg-white/85 backdrop-blur-md transition-[width,transform] duration-200 ease-out lg:static lg:z-auto lg:translate-x-0"
    :class="[
      open ? 'translate-x-0' : '-translate-x-full',
      effectiveCollapsed && 'side-nav--collapsed',
    ]"
  >
    <!-- 顶部平台 Logo 与折叠控制 -->
    <div
      class="flex h-14 shrink-0 items-center border-b border-slate-200/60"
      :class="effectiveCollapsed ? 'justify-center px-2' : 'justify-between gap-2 px-3.5'"
    >
      <button
        type="button"
        class="group flex min-w-0 items-center gap-2.5 text-left transition-transform active:scale-[0.98]"
        :title="effectiveCollapsed ? '纳管材料预审平台 · 返回概览' : '返回概览'"
        @click="$emit('go-home')"
      >
        <span class="chip h-8.5 w-8.5 shrink-0 border border-blue-500/20 bg-blue-50/90 text-[color:var(--color-primary-dark)] shadow-2xs transition-colors group-hover:bg-blue-100/80">
          <ShieldCheck :size="18" />
        </span>
        <span v-show="!effectiveCollapsed" class="min-w-0">
          <span class="block truncate text-[14.5px] font-bold leading-tight tracking-tight text-slate-900">纳管材料预审平台</span>
          <span class="mt-0.5 block truncate text-[10.5px] font-medium text-slate-400">多域交维智能工作台</span>
        </span>
      </button>

      <button
        v-if="!effectiveCollapsed"
        type="button"
        class="hidden h-7.5 w-7.5 shrink-0 items-center justify-center rounded-lg text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700 lg:inline-flex"
        aria-label="收起侧边栏"
        title="收起侧边栏"
        @click="$emit('toggle-collapse')"
      >
        <PanelLeftClose :size="16" />
      </button>
    </div>

    <div class="side-nav-body min-h-0 flex-1 overflow-y-auto" :class="effectiveCollapsed && '!px-2 !py-3'">
      <div v-for="group in groups" :key="group.label" class="mb-5 last:mb-0" :class="effectiveCollapsed && '!mb-3'">
        <p
          v-if="!effectiveCollapsed"
          class="nav-group-title pb-2 font-semibold uppercase tracking-wider text-slate-400"
        >
          {{ group.label }}
        </p>
        <div v-else class="mx-2 mb-2 border-t border-slate-100 first:hidden" />

        <div class="flex flex-col gap-1">
          <button
            v-for="item in group.items"
            :key="item.key"
            type="button"
            :data-active="active === item.key"
            class="nav-item group relative"
            :class="effectiveCollapsed && '!justify-center !px-0'"
            :disabled="item.disabled"
            :title="effectiveCollapsed ? `${item.label}${item.count ? ` (${item.count})` : ''}` : undefined"
            :aria-label="effectiveCollapsed ? item.label : undefined"
            @click="$emit('select', item.key)"
          >
            <component :is="item.icon" :size="17" class="shrink-0 transition-transform group-hover:scale-105" />
            <span v-if="!effectiveCollapsed" class="min-w-0 flex-1 truncate text-left">{{ item.label }}</span>
            <span
              v-if="!effectiveCollapsed && item.count"
              class="nav-count num rounded-full border border-slate-200/60 bg-slate-100/80 px-2 py-0.5 font-semibold text-slate-500"
              :class="item.key === 'tasks' && item.count > 0 && '!border-blue-200/80 !bg-blue-50 !text-blue-600'"
            >
              {{ item.count }}
            </span>
            <span
              v-else-if="effectiveCollapsed && item.count > 0 && item.key === 'tasks'"
              class="absolute top-1.5 right-2 h-2 w-2 rounded-full bg-blue-500 ring-2 ring-white"
              aria-hidden="true"
            />
          </button>
        </div>
      </div>
    </div>

    <div class="shrink-0 border-t border-slate-200/60" :class="effectiveCollapsed ? 'p-2' : 'p-3'">
      <slot name="footer" :collapsed="effectiveCollapsed" />
      <button
        v-if="effectiveCollapsed"
        type="button"
        class="mt-1.5 hidden h-9 w-full items-center justify-center rounded-[var(--radius-ctl)] text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700 lg:inline-flex"
        aria-label="展开侧边栏"
        title="展开侧边栏"
        @click="$emit('toggle-collapse')"
      >
        <PanelLeftOpen :size="16" />
      </button>
    </div>
  </aside>

  <div v-if="open" class="fixed inset-0 z-40 bg-slate-900/20 backdrop-blur-xs lg:hidden" @click="$emit('close')" />
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { PanelLeftClose, PanelLeftOpen, ShieldCheck } from 'lucide-vue-next'

const props = defineProps({
  groups: { type: Array, default: () => [] },
  active: { type: String, default: '' },
  open: { type: Boolean, default: false },
  collapsed: { type: Boolean, default: false },
})

defineEmits(['select', 'close', 'go-home', 'toggle-collapse'])

// 折叠态仅在桌面端（lg: >= 1024px）生效，避免桌面收起后切到移动端抽屉变成无文字窄条且无法展开。
const isDesktop = ref(typeof window !== 'undefined' ? window.matchMedia('(min-width: 1024px)').matches : true)
let desktopQuery = null

function onDesktopChange(event) {
  isDesktop.value = event.matches
}

onMounted(() => {
  if (typeof window === 'undefined' || !window.matchMedia) return
  desktopQuery = window.matchMedia('(min-width: 1024px)')
  isDesktop.value = desktopQuery.matches
  desktopQuery.addEventListener?.('change', onDesktopChange)
})

onBeforeUnmount(() => {
  desktopQuery?.removeEventListener?.('change', onDesktopChange)
})

const effectiveCollapsed = computed(() => Boolean(props.collapsed && isDesktop.value))
</script>
