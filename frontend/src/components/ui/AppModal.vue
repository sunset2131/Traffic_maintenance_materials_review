<template>
  <Teleport to="body">
    <Transition :name="name">
      <div
        v-if="modelValue"
        class="fixed inset-0 flex items-center justify-center overflow-y-auto bg-slate-900/25 backdrop-blur-xs p-4"
        :class="layerClass"
        @click.self="close"
        @keydown.esc="close"
      >
        <section
          ref="panel"
          class="modal-card glass-panel flex max-h-[90vh] w-full flex-col overflow-hidden rounded-[var(--radius-card)] border border-white/80 shadow-[var(--shadow-pop)]"
          :class="widthClass"
          role="dialog"
          aria-modal="true"
          :aria-label="title"
          tabindex="-1"
          @keydown.esc="close"
        >
          <header class="flex items-start justify-between gap-4 border-b border-slate-200/70 bg-white/50 px-5 py-4">
            <div class="min-w-0">
              <h2 class="text-base font-semibold text-slate-900">{{ title }}</h2>
              <p v-if="subtitle" class="mt-1 text-xs text-slate-500 leading-normal">{{ subtitle }}</p>
            </div>
            <button type="button" class="btn btn-ghost h-8.5 w-8.5 shrink-0 p-0 text-slate-400 hover:text-slate-600" aria-label="关闭" @click="close">
              <X :size="18" />
            </button>
          </header>
          <div class="min-h-0 flex-1 overflow-y-auto p-5">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="flex flex-wrap items-center justify-end gap-2.5 border-t border-slate-200/70 bg-slate-50/50 px-5 py-3.5">
            <slot name="footer" />
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { nextTick, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  title: { type: String, default: '' },
  subtitle: { type: String, default: '' },
  width: { type: String, default: 'lg' }, // sm | md | lg | xl
  name: { type: String, default: 'modal' },
  // 叠放层级：同层弹窗靠 DOM 顺序决定谁在上面，需要盖住另一个弹窗时传更高的 z。
  layerClass: { type: String, default: 'z-[80]' },
})

const emit = defineEmits(['update:modelValue'])
const panel = ref(null)

const widthClass = {
  sm: 'max-w-md',
  md: 'max-w-xl',
  lg: 'max-w-3xl',
  xl: 'max-w-5xl',
}[props.width] || 'max-w-3xl'

function close() {
  emit('update:modelValue', false)
}

watch(
  () => props.modelValue,
  async (open) => {
    document.body.style.overflow = open ? 'hidden' : ''
    if (open) {
      await nextTick()
      panel.value?.focus()
    }
  },
)
</script>