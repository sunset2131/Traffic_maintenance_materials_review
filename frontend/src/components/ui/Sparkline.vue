<template>
  <div ref="rootEl" class="relative h-full w-full">
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" class="absolute inset-0 h-full w-full overflow-visible" aria-hidden="true">
      <defs>
        <linearGradient :id="gradientId" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" :stop-color="color" stop-opacity="0.16" />
          <stop offset="1" :stop-color="color" stop-opacity="0" />
        </linearGradient>
      </defs>
      <path v-if="areaPath" :d="areaPath" :fill="`url(#${gradientId})`" />
      <path
        v-if="linePath"
        :d="linePath"
        fill="none"
        :stroke="color"
        stroke-width="2"
        vector-effect="non-scaling-stroke"
        stroke-linecap="round"
        stroke-linejoin="round"
        class="spark-line"
        :class="{ 'spark-play': ready }"
        :style="{ '--spark-len': dashLength }"
      />
    </svg>

    <button
      v-for="(point, index) in points"
      :key="index"
      type="button"
      class="group absolute h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 bg-white transition-transform duration-150 hover:scale-125 focus:scale-125"
      :style="{ left: point.x + '%', top: point.y + '%', borderColor: color }"
      :aria-label="`${point.label}，${point.date ? point.date + '，' : ''}${point.display}`"
    >
      <span
        class="pointer-events-none absolute bottom-full z-20 mb-2.5 hidden w-max max-w-[200px] rounded-xl border border-slate-200/90 bg-white/95 px-3 py-2 text-left text-[0.72rem] leading-snug text-slate-800 shadow-[0_10px_25px_-4px_rgba(15,23,42,0.1),0_4px_8px_-2px_rgba(15,23,42,0.05)] backdrop-blur-md group-hover:block group-focus-visible:block"
        :class="tooltipClass(index)"
      >
        <span class="block truncate font-semibold text-slate-900">{{ point.label }}</span>
        <span v-if="point.date" class="mt-0.5 block text-[0.65rem] text-slate-400">{{ point.date }}</span>
        <span class="mt-1 flex items-center justify-between gap-3 border-t border-slate-100 pt-1 font-semibold text-blue-600">
          <span class="text-slate-500 font-normal">平均分</span>
          <span class="num font-bold">{{ point.display }}</span>
        </span>
      </span>
    </button>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  // [{ label, value, display, date }]
  points: { type: Array, default: () => [] },
  color: { type: String, default: 'var(--color-primary)' },
  min: { type: Number, default: null },
  max: { type: Number, default: null },
})

const gradientId = `spark-${Math.random().toString(36).slice(2, 9)}`
const rootEl = ref(null)
const boxWidth = ref(0)
const ready = ref(false)

// 线长按容器实际像素宽度估算，保证 dasharray 足够覆盖整条折线，避免中途断线。
const dashLength = computed(() => `${Math.max(240, Math.ceil(boxWidth.value * 2))}`)

let observer = null

function measure() {
  const el = rootEl.value
  if (!el) return
  boxWidth.value = el.clientWidth || 0
}

onMounted(() => {
  measure()
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(measure)
    if (rootEl.value) observer.observe(rootEl.value)
  } else {
    window.addEventListener('resize', measure)
  }
  // 下一帧再播放绘制动画，确保路径已按最终尺寸渲染。
  requestAnimationFrame(() => { ready.value = true })
})

onBeforeUnmount(() => {
  observer?.disconnect()
  window.removeEventListener('resize', measure)
})

const points = computed(() => {
  const rows = props.points.filter((p) => Number.isFinite(Number(p.value)))
  if (!rows.length) return []
  const values = rows.map((p) => Number(p.value))
  const lo = props.min ?? Math.min(...values)
  const hi = props.max ?? Math.max(...values)
  const span = hi - lo || 1
  const count = rows.length
  return rows.map((row, index) => ({
    label: row.label || '',
    date: row.date || '',
    display: row.display ?? String(row.value),
    x: count > 1 ? (index / (count - 1)) * 100 : 50,
    y: 8 + (1 - (Number(row.value) - lo) / span) * 84,
  }))
})

function buildPath(list, close) {
  if (!list.length) return ''
  const head = `M ${list[0].x.toFixed(2)} ${list[0].y.toFixed(2)}`
  const rest = list.slice(1).map((p) => `L ${p.x.toFixed(2)} ${p.y.toFixed(2)}`).join(' ')
  if (!close) return `${head} ${rest}`
  const first = list[0]
  const last = list[list.length - 1]
  return `${head} ${rest} L ${last.x.toFixed(2)} 100 L ${first.x.toFixed(2)} 100 Z`
}

const linePath = computed(() => (points.value.length >= 2 ? buildPath(points.value, false) : ''))
const areaPath = computed(() => (points.value.length >= 2 ? buildPath(points.value, true) : ''))

// 首尾点的提示框向内对齐，避免超出卡片被裁切。
function tooltipClass(index) {
  if (index === 0) return 'left-0'
  if (index === points.value.length - 1) return 'right-0'
  return 'left-1/2 -translate-x-1/2'
}
</script>