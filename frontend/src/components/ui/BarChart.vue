<template>
  <div class="w-full">
    <div class="flex gap-2">
      <!-- Y 轴刻度 -->
      <div class="flex h-52 w-7 shrink-0 flex-col justify-between pb-px text-right text-[0.62rem] leading-none text-[color:var(--color-faint)]">
        <span v-for="tick in ticks" :key="tick">{{ tick }}</span>
      </div>

      <!-- 绘图区 -->
      <div class="relative h-52 min-w-0 flex-1 border-b border-[color:var(--color-hair)]">
        <!-- 背景网格 -->
        <div
          v-for="tick in gridTicks"
          :key="`grid-${tick}`"
          class="pointer-events-none absolute inset-x-0 border-t border-[#f1f3f6]"
          :style="{ bottom: `${tick}%` }"
        />

        <!-- 80 分提示线 -->
        <div
          class="pointer-events-none absolute inset-x-0 border-t border-dashed border-[color:var(--color-warn)]"
          style="bottom: 80%"
        >
          <span class="absolute -top-3.5 right-0 rounded bg-white px-1 text-[0.62rem] font-semibold leading-none text-[color:var(--color-warn)]">
            80 分
          </span>
        </div>

        <!-- 柱组 -->
        <div class="relative flex h-full items-end gap-4">
          <div
            v-for="item in items"
            :key="item.label"
            class="group flex h-full min-w-0 flex-1 flex-col items-center justify-end"
          >
            <div class="relative flex h-full w-full items-end justify-center gap-2">
              <!-- 平均分 -->
              <div
                class="w-6 rounded-t-[4px] bg-[color:var(--color-primary)] transition-[height] duration-500 sm:w-7"
                :style="{ height: barHeight(item.average) }"
              />
              <!-- 最新一次 -->
              <div
                class="w-6 rounded-t-[4px] bg-[color:var(--color-violet)] transition-[height] duration-500 sm:w-7"
                :style="{ height: barHeight(item.latest) }"
              />

              <!-- 悬停提示 -->
              <div class="pointer-events-none absolute bottom-full left-1/2 z-10 mb-2 hidden -translate-x-1/2 whitespace-nowrap rounded-md bg-[color:var(--color-ink)] px-2.5 py-2 text-left text-[0.68rem] leading-tight text-white shadow-lg group-hover:block">
                <span class="block max-w-[200px] truncate font-semibold">{{ item.label }}</span>
                <span class="mt-1 block">平均值 <span class="num font-semibold">{{ item.averageText }}</span></span>
                <span class="mt-0.5 block">最新值 <span class="num font-semibold">{{ item.latestText }}</span></span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- X 轴：系统名称（与绘图区左对齐） -->
    <div class="mt-2 flex gap-4 pl-9">
      <div
        v-for="item in items"
        :key="item.label"
        class="min-w-0 flex-1 truncate text-center text-[0.68rem] text-[color:var(--color-muted)]"
        :title="item.label"
      >
        {{ item.label }}
      </div>
    </div>

    <div class="mt-3 flex items-center justify-center gap-5 text-xs text-[color:var(--color-muted)]">
      <span class="flex items-center gap-1.5"><span class="h-2.5 w-2.5 rounded-sm bg-[color:var(--color-primary)]"></span>平均值</span>
      <span class="flex items-center gap-1.5"><span class="h-2.5 w-2.5 rounded-sm bg-[color:var(--color-violet)]"></span>最新一次</span>
    </div>
  </div>
</template>

<script setup>
const props = defineProps({
  // [{ label, average, latest, averageText, latestText }]
  items: { type: Array, default: () => [] },
})

const TICKS = [100, 80, 60, 40, 20, 0]
const ticks = TICKS
// 网格线画在刻度之间，避免与 80 分提示线、坐标轴重叠。
const gridTicks = [20, 40, 60]

// 满量程固定 100 分，两段各自按实际分数等比变化。
function barHeight(value) {
  const score = Number(value)
  if (!Number.isFinite(score) || score <= 0) return '0px'
  return `${Math.min(100, score)}%`
}
</script>