<template>
  <div class="cc-wrap">
    <div class="flex gap-2">
      <!-- Y 轴刻度 -->
      <div class="cc-ticks">
        <span v-for="tick in ticks" :key="tick">{{ tick }}</span>
      </div>

      <!-- 绘图区 -->
      <div class="relative min-w-0 flex-1">
        <!-- 80 分提示线 -->
        <div class="cc-ref" style="bottom: 80%">
          <span class="cc-ref-label">80 分</span>
        </div>

        <table class="charts-css column multiple show-5-secondary-axes show-primary-axis cc-chart">
          <caption class="cc-caption">各系统平均分与最新一次分数</caption>
          <tbody>
            <tr v-for="(item, index) in items" :key="item.label" class="cc-group">
              <th scope="row">{{ item.label }}</th>
              <td
                v-for="bar in barsOf(item)"
                :key="bar.key"
                class="cc-bar"
                :style="{ '--size': bar.size }"
              />

              <!-- 悬停提示：贴在柱子旁侧，淡入淡出 -->
              <span
                class="cc-tip"
                :class="index === items.length - 1 ? 'cc-tip-left' : 'cc-tip-right'"
                :style="{ top: `calc(100% - ${maxSizeOf(item)}%)` }"
              >
                <span class="cc-tip-name">{{ item.label }}</span>
                <span class="cc-tip-line">
                  <i class="cc-dot cc-dot-avg"></i>平均分
                  <span class="cc-tip-val">{{ item.averageText }}</span>
                </span>
                <span class="cc-tip-line">
                  <i class="cc-dot cc-dot-latest"></i>最新一次
                  <span class="cc-tip-val">{{ item.latestText }}</span>
                </span>
              </span>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- X 轴：系统名称 -->
    <div class="cc-xaxis">
      <span v-for="item in items" :key="item.label" class="cc-xlabel" :title="item.label">
        {{ item.label }}
      </span>
    </div>

    <div class="cc-legend">
      <span><i class="cc-dot cc-dot-avg"></i>平均分</span>
      <span><i class="cc-dot cc-dot-latest"></i>最新一次</span>
    </div>
  </div>
</template>

<script setup>
const props = defineProps({
  // [{ label, average, latest, averageText, latestText }]
  items: { type: Array, default: () => [] },
})

const ticks = [100, 80, 60, 40, 20, 0]

// 满量程固定 100 分，柱高按实际分数等比换算为 Charts.css 的 --size（0~1）。
function toSize(value) {
  const score = Number(value)
  if (!Number.isFinite(score) || score <= 0) return 0
  return Math.min(100, score) / 100
}

function barsOf(item) {
  return [
    { key: 'average', size: toSize(item.average) },
    { key: 'latest', size: toSize(item.latest) },
  ]
}

function maxSizeOf(item) {
  return Math.max(toSize(item.average), toSize(item.latest)) * 100
}
</script>

<style>
.cc-wrap {
  width: 100%;
}

/* Y 轴刻度：与绘图区等高，等距分布 */
.cc-ticks {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  flex-shrink: 0;
  width: 1.75rem;
  height: 15rem;
  padding-bottom: 1px;
  text-align: right;
  font-size: 0.62rem;
  line-height: 1;
  color: var(--color-faint);
}

.cc-caption {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
}

/* Charts.css 主题化：贴合控制台浅色基调 */
table.charts-css.cc-chart {
  height: 15rem;
  --color-1: #3b82f6;
  --color-2: #8b5cf6;
  --chart-bg-color: transparent;
  --secondary-axes-color: #f1f3f6;
  --secondary-axes-width: 1px;
  --primary-axis-color: #e2e6ec;
  --primary-axis-width: 1px;
}

table.charts-css.cc-chart tbody {
  aspect-ratio: auto;
  height: 100%;
}

table.charts-css.cc-chart tbody tr {
  justify-content: center;
}

table.charts-css.cc-chart tbody tr td {
  max-width: 3.5rem;
  border-radius: 5px 5px 0 0;
  transition: filter var(--dur) var(--ease);
}

table.charts-css.cc-chart tbody tr td:hover {
  filter: brightness(1.06);
}

/* 80 分参考线 */
.cc-ref {
  position: absolute;
  inset-inline: 0;
  border-top: 1px dashed var(--color-warn);
  pointer-events: none;
}

.cc-ref-label {
  position: absolute;
  top: -0.85rem;
  right: 0;
  padding: 0 0.25rem;
  border-radius: 4px;
  background: #fff;
  font-size: 0.62rem;
  font-weight: 600;
  line-height: 1;
  color: var(--color-warn);
}

/* 悬停提示：贴在柱子旁侧，淡入淡出 */
.cc-tip {
  position: absolute;
  z-index: 20;
  width: max-content;
  max-width: 12rem;
  padding: 0.5rem 0.65rem;
  border-radius: 10px;
  background: var(--color-ink);
  color: #fff;
  font-size: 0.7rem;
  line-height: 1.4;
  text-align: left;
  box-shadow: var(--shadow-pop);
  opacity: 0;
  transform: translateY(4px);
  transition: opacity 180ms var(--ease), transform 180ms var(--ease);
  pointer-events: none;
}

.cc-tip-right {
  left: calc(50% + 3.25rem);
}

.cc-tip-left {
  right: calc(50% + 3.25rem);
}

.cc-group:hover .cc-tip {
  opacity: 1;
  transform: translateY(0);
}

.cc-tip-name {
  display: block;
  max-width: 10rem;
  margin-bottom: 0.25rem;
  overflow: hidden;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cc-tip-line {
  display: flex;
  align-items: center;
  gap: 0.3rem;
  white-space: nowrap;
}

.cc-tip-val {
  margin-left: auto;
  padding-left: 0.75rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.cc-dot {
  display: inline-block;
  width: 0.625rem;
  height: 0.625rem;
  border-radius: 3px;
}

.cc-dot-avg {
  background: #3b82f6;
}

.cc-dot-latest {
  background: #8b5cf6;
}

.cc-xaxis {
  display: flex;
  margin-top: 0.5rem;
  padding-left: 2.25rem;
}

.cc-xlabel {
  flex: 1 1 0;
  min-width: 0;
  overflow: hidden;
  text-align: center;
  font-size: 0.68rem;
  color: var(--color-muted);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cc-legend {
  display: flex;
  justify-content: center;
  gap: 1.25rem;
  margin-top: 0.75rem;
  font-size: 0.75rem;
  color: var(--color-muted);
}

.cc-legend > span {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
}
</style>
