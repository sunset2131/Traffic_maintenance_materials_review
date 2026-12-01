<template>
  <div ref="rootEl" class="settings-dropdown" :class="size === 'sm' ? 'is-sm' : 'is-md'">
    <button
      :id="id || undefined"
      ref="triggerEl"
      type="button"
      role="combobox"
      aria-haspopup="listbox"
      :aria-expanded="open"
      :aria-controls="listboxId"
      :aria-describedby="ariaDescribedby || undefined"
      :aria-invalid="ariaInvalid || undefined"
      :disabled="disabled"
      class="settings-dropdown__trigger"
      :class="[
        open && 'is-open',
        dirty && !error && 'is-dirty',
        error && 'is-error',
        numeric && 'num',
      ]"
      @click="toggle"
      @keydown="onTriggerKeydown"
    >
      <span class="min-w-0 flex-1 truncate text-left">{{ selectedLabel }}</span>
      <ChevronDown
        :size="size === 'sm' ? 13 : 14"
        class="settings-dropdown__chevron"
        :class="open && 'is-rotated'"
      />
    </button>

    <div
      v-if="open"
      :id="listboxId"
      role="listbox"
      class="settings-dropdown__menu"
      :class="openUpward ? 'is-upward' : 'is-downward'"
    >
      <button
        v-for="(opt, idx) in options"
        :key="`opt-${opt.value}`"
        type="button"
        role="option"
        :aria-selected="String(opt.value) === String(modelValue)"
        :disabled="Boolean(opt.disabled)"
        class="settings-dropdown__option"
        :class="[
          String(opt.value) === String(modelValue) && 'is-selected',
          idx === activeIndex && 'is-highlighted',
          numeric && 'num',
        ]"
        @mouseenter="activeIndex = idx"
        @click="selectOption(opt)"
      >
        <span class="min-w-0 flex-1 truncate text-left">{{ opt.label }}</span>
        <Check
          v-if="String(opt.value) === String(modelValue)"
          :size="14"
          class="shrink-0 text-[#2563eb]"
        />
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { Check, ChevronDown } from 'lucide-vue-next'

const props = defineProps({
  id: { type: String, default: '' },
  modelValue: { type: [String, Number], default: '' },
  options: { type: Array, default: () => [] },
  disabled: { type: Boolean, default: false },
  size: { type: String, default: 'md' },
  dirty: { type: Boolean, default: false },
  error: { type: Boolean, default: false },
  numeric: { type: Boolean, default: false },
  ariaDescribedby: { type: String, default: '' },
  ariaInvalid: { type: Boolean, default: false },
  placeholder: { type: String, default: '请选择' },
})

const emit = defineEmits(['update:modelValue', 'change'])

const listboxId = `settings-listbox-${useId()}`
const rootEl = ref(null)
const triggerEl = ref(null)
const open = ref(false)
const openUpward = ref(false)
const activeIndex = ref(-1)

const selectedLabel = computed(() => {
  const target = String(props.modelValue ?? '')
  const matched = props.options.find((opt) => String(opt.value) === target)
  return matched ? matched.label : (target || props.placeholder)
})

watch(() => props.disabled, (isDisabled) => {
  if (isDisabled) open.value = false
})

function findSelectedIndex() {
  const target = String(props.modelValue ?? '')
  const idx = props.options.findIndex((opt) => String(opt.value) === target && !opt.disabled)
  if (idx >= 0) return idx
  return props.options.findIndex((opt) => !opt.disabled)
}

function updatePlacement() {
  const rect = triggerEl.value?.getBoundingClientRect()
  if (!rect) return
  const estimatedHeight = Math.min(props.options.length * 34 + 12, 248)
  const spaceBelow = window.innerHeight - rect.bottom
  const spaceAbove = rect.top
  openUpward.value = spaceBelow < estimatedHeight + 12 && spaceAbove > spaceBelow
}

function openMenu() {
  if (props.disabled) return
  updatePlacement()
  activeIndex.value = findSelectedIndex()
  open.value = true
}

function closeMenu(restoreFocus = false) {
  if (!open.value) return
  open.value = false
  if (restoreFocus) triggerEl.value?.focus()
}

function toggle() {
  if (open.value) closeMenu()
  else openMenu()
}

function selectOption(opt) {
  if (opt.disabled) return
  const value = String(opt.value)
  open.value = false
  if (value !== String(props.modelValue ?? '')) {
    emit('update:modelValue', value)
    emit('change', value)
  }
  triggerEl.value?.focus()
}

function moveHighlight(step) {
  const len = props.options.length
  if (!len) return
  let next = activeIndex.value
  for (let i = 0; i < len; i += 1) {
    next = (next + step + len) % len
    if (!props.options[next]?.disabled) {
      activeIndex.value = next
      return
    }
  }
}

function onTriggerKeydown(event) {
  if (props.disabled) return
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    if (!open.value) openMenu()
    else moveHighlight(1)
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    if (!open.value) openMenu()
    else moveHighlight(-1)
  } else if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    if (!open.value) openMenu()
    else if (activeIndex.value >= 0 && props.options[activeIndex.value]) {
      selectOption(props.options[activeIndex.value])
    }
  } else if (event.key === 'Escape' && open.value) {
    event.preventDefault()
    closeMenu(true)
  } else if (event.key === 'Tab' && open.value) {
    closeMenu(false)
  }
}

function onDocumentPointerDown(event) {
  if (!open.value) return
  if (rootEl.value && !rootEl.value.contains(event.target)) {
    open.value = false
  }
}

onMounted(() => {
  document.addEventListener('pointerdown', onDocumentPointerDown, true)
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onDocumentPointerDown, true)
})
</script>

<style scoped>
.settings-dropdown {
  position: relative;
  display: inline-block;
  width: 100%;
}

.settings-dropdown.is-sm {
  width: auto;
}

.settings-dropdown__trigger {
  display: inline-flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  border: 1px solid rgba(226, 232, 240, 0.95);
  border-radius: 8px;
  background: #ffffff;
  color: #0f172a;
  transition: border-color 140ms ease, box-shadow 140ms ease, background-color 140ms ease;
}

.settings-dropdown.is-md .settings-dropdown__trigger {
  height: 36px;
  padding: 0 10px 0 11px;
  font-size: 13.5px;
}

.settings-dropdown.is-sm .settings-dropdown__trigger {
  height: 32px;
  min-width: 126px;
  padding: 0 9px 0 11px;
  font-size: 12.5px;
  font-weight: 500;
  color: #334155;
}

.settings-dropdown__trigger:hover:not(:disabled):not(.is-open) {
  border-color: #cbd5e1;
}

.settings-dropdown__trigger:focus-visible,
.settings-dropdown__trigger.is-open {
  border-color: #2563eb;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
  outline: none;
}

.settings-dropdown__trigger.is-dirty:not(.is-open) {
  border-color: #93c5fd;
  background: #fcfdff;
}

.settings-dropdown__trigger.is-error {
  border-color: #fda4af;
  background: #fffafb;
}

.settings-dropdown__trigger:disabled {
  background: #f8fafc;
  border-color: rgba(226, 232, 240, 0.8);
  color: #94a3b8;
  cursor: not-allowed;
}

.settings-dropdown__chevron {
  flex-shrink: 0;
  color: #94a3b8;
  transition: transform 150ms ease, color 150ms ease;
}

.settings-dropdown__trigger.is-open .settings-dropdown__chevron {
  color: #2563eb;
}

.settings-dropdown__chevron.is-rotated {
  transform: rotate(180deg);
}

.settings-dropdown__menu {
  position: absolute;
  left: 0;
  min-width: 100%;
  max-height: 244px;
  overflow-y: auto;
  z-index: 60;
  padding: 4px;
  border-radius: 10px;
  border: 1px solid rgba(226, 232, 240, 0.95);
  background: #ffffff;
  box-shadow: 0 10px 28px -6px rgba(15, 23, 42, 0.12), 0 4px 10px -2px rgba(15, 23, 42, 0.05);
}

.settings-dropdown__menu.is-downward {
  top: calc(100% + 5px);
}

.settings-dropdown__menu.is-upward {
  bottom: calc(100% + 5px);
}

.settings-dropdown__option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 7px 10px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: #334155;
  font-size: 13px;
  line-height: 1.35;
  white-space: nowrap;
  transition: background-color 110ms ease, color 110ms ease;
}

.settings-dropdown.is-sm .settings-dropdown__option {
  padding: 6px 9px;
  font-size: 12.5px;
}

.settings-dropdown__option:hover:not(:disabled),
.settings-dropdown__option.is-highlighted:not(:disabled) {
  background: #f8fafc;
  color: #0f172a;
}

.settings-dropdown__option.is-selected {
  background: #eff6ff;
  color: #1d4ed8;
  font-weight: 600;
}

.settings-dropdown__option:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}
</style>
