<template>
  <Teleport to="body">
    <Transition :name="name">
      <div
        v-if="modelValue"
        class="fixed inset-0 z-[80] flex items-center justify-center overflow-y-auto bg-[#171a1f]/40 p-4"
        @click.self="close"
        @keydown.esc="close"
      >
        <section
          ref="panel"
          class="modal-card card flex max-h-[90vh] w-full flex-col overflow-hidden"
          :class="widthClass"
          role="dialog"
          aria-modal="true"
          :aria-label="title"
          tabindex="-1"
          @keydown.esc="close"
        >
          <header class="flex items-start justify-between gap-4 border-b border-[color:var(--color-hair)] px-5 py-4">
            <div class="min-w-0">
              <h2 class="text-base font-semibold text-[color:var(--color-ink)]">{{ title }}</h2>
              <p v-if="subtitle" class="mt-1 text-sm text-[color:var(--color-muted)]">{{ subtitle }}</p>
            </div>
            <button type="button" class="btn btn-ghost h-9 w-9 shrink-0 p-0" aria-label="关闭" @click="close">
              <X :size="18" />
            </button>
          </header>
          <div class="min-h-0 flex-1 overflow-y-auto p-5">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="flex flex-wrap items-center justify-end gap-2 border-t border-[color:var(--color-hair)] px-5 py-4">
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