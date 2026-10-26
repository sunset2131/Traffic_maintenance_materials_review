<template>
  <span :class="['chip shadow-2xs', sizeClass, toneClass(tone)]">
    <component :is="icon" v-if="icon" :size="iconSize" :stroke-width="2" :class="spin && 'animate-spin'" />
    <slot v-else />
  </span>
</template>

<script setup>
import { computed } from 'vue'
import { toneClass } from '../../lib/format'

const props = defineProps({
  icon: { type: [Object, Function], default: null },
  tone: { type: String, default: 'primary' },
  size: { type: String, default: 'md' }, // sm | md | lg
  // 旋转必须落在内层 SVG 上：chip 根节点上的 animation 会被 .radar-running 覆盖，
  // 且整块底色一起旋转的观感也不对。
  spin: { type: Boolean, default: false },
})

const sizeClass = computed(() => ({
  sm: 'h-8 w-8',
  md: 'h-10 w-10',
  lg: 'h-12 w-12',
}[props.size] || 'h-10 w-10'))

const iconSize = computed(() => ({ sm: 15, md: 18, lg: 21 }[props.size] || 18))
</script>