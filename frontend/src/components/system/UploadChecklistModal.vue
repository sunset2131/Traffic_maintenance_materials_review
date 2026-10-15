<template>
  <AppModal
    :model-value="modelValue"
    width="lg"
    layer-class="z-[90]"
    :title="title"
    :subtitle="subtitle"
    @update:model-value="close"
  >
    <ul class="flex flex-col gap-2.5">
      <li
        v-for="(item, index) in items"
        :key="item.title"
        class="flex gap-3 rounded-[var(--radius-ctl)] border border-slate-200/70 bg-white px-3.5 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
      >
        <span class="num mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-blue-500/10 text-[0.7rem] font-semibold text-blue-600">
          {{ index + 1 }}
        </span>
        <div class="min-w-0">
          <p class="text-sm font-semibold text-slate-800">{{ item.title }}</p>
          <p class="mt-0.5 text-xs leading-5 text-slate-500">{{ item.detail }}</p>
        </div>
      </li>
    </ul>

    <p class="mt-3 rounded-[var(--radius-ctl)] border border-slate-200/70 bg-slate-50/60 px-3.5 py-2.5 text-xs leading-5 text-slate-500">
      {{ note }}
    </p>

    <template #footer>
      <button type="button" class="btn" @click="$emit('open-templates')">
        <Download :size="14" />
        下载材料模板
      </button>
      <button type="button" class="btn" @click="close">再检查一下</button>
      <button type="button" class="btn btn-primary" @click="$emit('confirm')">{{ confirmLabel }}</button>
    </template>
  </AppModal>
</template>

<script setup>
import { computed } from 'vue'
import { Download } from 'lucide-vue-next'
import AppModal from '../ui/AppModal.vue'
import { reviewDomainLabel } from '../../lib/format'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  domain: { type: String, default: '' },
  // 系统当前审核类别：与 domain 同时给出且不同即为「类别切换提交前确认」，文案会说明切换后果。
  fromDomain: { type: String, default: '' },
})

const emit = defineEmits(['update:modelValue', 'confirm', 'open-templates'])

const isSwitch = computed(() => Boolean(props.domain && props.fromDomain && props.domain !== props.fromDomain))

const title = computed(() => (isSwitch.value ? '切换审核类别前确认材料' : '投递前确认材料'))

const subtitle = computed(() => {
  if (isSwitch.value) {
    return `即将从 ${reviewDomainLabel(props.fromDomain)} 切换为 ${reviewDomainLabel(props.domain)}：本次需上传对应类别的完整材料并执行完整审核，报告保存后系统当前类别才改变。`
  }
  if (props.domain) return `以下三项与 ${reviewDomainLabel(props.domain)} 类别材料模板保持一致，审核才能正确识别材料目录和标准清单。`
  return '以下三项与所选审核类别的材料模板保持一致，审核才能正确识别材料目录和标准清单。'
})

const confirmLabel = computed(() => (isSwitch.value ? `确认并上传 ${reviewDomainLabel(props.domain)} 类别完整材料` : '确认无误，去上传'))

const note = computed(() => (isSwitch.value
  ? '三项都确认无误后开始上传。上传过程中可以随时取消，材料整理好之后重新投递即可。'
  : '三项都确认无误后再选择 ZIP 投递。上传过程中可以随时取消，材料整理好之后重新投递即可。'))

// 各域模板的解压目录与标准清单不同，文案按域区分，避免 OS 域材料看到资产表/接口表/K8s。
const DIRECTORY_EXAMPLES = {
  B: '（1.统一服务台 ... 10.后台账号管理）',
  M: '（1.统一服务台 ... 10.后台账号管理）',
  S: '（1.监控服务 ... 6.后台账号管理）',
  'S-OS': '（1.交维设备清单 ... 11.后台账号）',
}

const WORKBOOK_LABELS = {
  B: '资产表、接口表、K8s 清单（选填）',
  M: '资产表、接口表、K8s 清单（选填）',
  S: '资产表、接口表、K8s 清单（选填）',
  'S-OS': '交维设备清单、主机账号清单',
}

// 与材料模板对齐的三项自检要求；不一致会直接影响目录识别与标准清单解析。
const items = computed(() => {
  const domain = props.domain
  const example = DIRECTORY_EXAMPLES[domain] || ''
  return [
    {
      title: '材料目录名称未改动',
      detail: `压缩包解压后的目录名${example}与模板保持一致，没有改名，也没有加日期、版本号等后缀。`,
    },
    {
      title: `${WORKBOOK_LABELS[domain] || '标准清单'}已填写完成`,
      detail: domain
        ? '按模板填写完整，非必要不要留空表或空白行列，否则容易被判定为材料缺失。'
        : '按所选类别对应的模板填写完整：B/M/S 为应用系统材料（B/M 共用模板，S 使用 S 模板），S域OS纳管使用 OS 纳管材料。非必要不要留空表或空白行列，否则容易被判定为材料缺失。',
    },
    {
      title: '文件保留默认文件名',
      detail: '各表沿用模板给定的默认文件名，不要重命名、另存或加“（1）”这类副本后缀。',
    },
  ]
})

function close() {
  emit('update:modelValue', false)
}
</script>
