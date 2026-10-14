<template>
  <aside
    class="fixed inset-y-0 left-0 z-50 flex h-screen w-[240px] shrink-0 flex-col border-r border-slate-200/70 bg-white/80 backdrop-blur-md transition-transform lg:static lg:z-auto lg:translate-x-0"
    :class="open ? 'translate-x-0' : '-translate-x-full'"
  >
    <div class="min-h-0 flex-1 overflow-y-auto px-3 py-5">
      <div v-for="group in groups" :key="group.label" class="mb-5 last:mb-0">
        <p class="px-3 pb-2 text-[0.68rem] font-semibold uppercase tracking-wider text-slate-400">
          {{ group.label }}
        </p>
        <div class="flex flex-col gap-1">
          <button
            v-for="item in group.items"
            :key="item.key"
            type="button"
            :data-active="active === item.key"
            class="nav-item group"
            :disabled="item.disabled"
            @click="$emit('select', item.key)"
          >
            <component :is="item.icon" :size="17" class="shrink-0 transition-transform group-hover:scale-105" />
            <span class="min-w-0 flex-1 truncate text-left">{{ item.label }}</span>
            <span v-if="item.count" class="num rounded-full border border-slate-200/60 bg-slate-100/80 px-2 py-0.5 text-[0.68rem] font-semibold text-slate-500">
              {{ item.count }}
            </span>
          </button>
        </div>
      </div>
    </div>

    <div class="shrink-0 border-t border-slate-200/60 p-3">
      <slot name="footer" />
    </div>
  </aside>

  <div v-if="open" class="fixed inset-0 z-40 bg-slate-900/20 backdrop-blur-xs lg:hidden" @click="$emit('close')" />
</template>

<script setup>
defineProps({
  groups: { type: Array, default: () => [] },
  active: { type: String, default: '' },
  open: { type: Boolean, default: false },
})

defineEmits(['select', 'close'])
</script>