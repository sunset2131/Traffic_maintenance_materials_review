<template>
  <div class="card flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-3.5 py-2.5 sm:px-4 sm:py-3">
    <div class="flex flex-wrap items-center gap-2.5">
      <!-- 可选范围多于一个时才出分段按钮；单域系统没有「全部域」可切 -->
      <template v-if="hasChoices">
        <span class="label shrink-0">查看范围</span>
        <div class="inline-flex overflow-hidden rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-0.5 shadow-2xs">
          <button
            v-for="option in options"
            :key="option.value"
            type="button"
            class="h-7.5 rounded-[8px] px-3 text-xs font-medium transition-[background-color,color]"
            :class="option.value === scope
              ? 'bg-blue-600 font-semibold text-white shadow-xs'
              : 'text-slate-600 hover:bg-slate-100/80'"
            @click="$emit('select', option.value)"
          >
            {{ option.label }}
          </button>
        </div>
      </template>

      <!-- 单轮快照看的是历史某一轮，范围选择器此时不生效，用一枚胶囊说明当前看的是哪一轮。 -->
      <span v-if="!aggregate" class="chip h-6 gap-1 px-2 text-[0.7rem]" :class="toneClass('info')">
        <History :size="12" />
        {{ roundLabel || '历史单轮快照' }}
      </span>
    </div>

    <div class="flex flex-wrap items-center gap-2">
      <span v-if="loading" class="text-xs text-[color:var(--color-muted)]">统计更新中…</span>
      <button v-if="!aggregate" type="button" class="btn btn-soft h-8 px-2.5 text-xs" @click="$emit('aggregate')">
        <Layers :size="14" />
        {{ hasChoices ? '回到全部域汇总' : '回到最新一轮汇总' }}
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { History, Layers } from 'lucide-vue-next'
import { toneClass } from '../../lib/format'

const props = defineProps({
  scope: { type: String, default: 'all' },
  // 只列系统实际存在的材料域（多于一个时才含「全部域」）。
  options: { type: Array, default: () => [] },
  aggregate: { type: Boolean, default: true },
  roundLabel: { type: String, default: '' },
  loading: { type: Boolean, default: false },
})

defineEmits(['select', 'aggregate'])

const hasChoices = computed(() => props.options.length > 1)
</script>
