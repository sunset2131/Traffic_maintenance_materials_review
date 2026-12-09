<template>
  <Teleport to="body">
    <Transition name="drawer">
      <div
        v-if="open"
        class="fixed inset-0 z-[75] flex justify-end bg-slate-900/25 backdrop-blur-xs"
        @click.self="close"
        @keydown.esc="close"
      >
        <section
          ref="sheet"
          class="drawer-sheet flex h-full w-full max-w-[1040px] flex-col bg-white shadow-2xl"
          role="dialog"
          aria-modal="true"
          aria-label="正式台账修改历史"
          tabindex="-1"
          @keydown.esc="close"
        >
          <header class="flex items-start justify-between gap-4 border-b border-slate-200/70 bg-slate-50/60 px-5 py-4">
            <div class="min-w-0">
              <p class="text-xs font-semibold text-blue-600">正式台账</p>
              <h2 class="mt-1 text-lg font-bold text-slate-900">修改历史</h2>
              <p class="mt-1 text-xs leading-normal text-slate-500">
                正式台账修改历史，与当前查看的审核轮次无关。时间按北京时间展示。
              </p>
            </div>
            <button type="button" class="btn btn-soft h-8.5 w-8.5 shrink-0 p-0 text-slate-400 hover:text-slate-600" aria-label="关闭" @click="close">
              <X :size="18" />
            </button>
          </header>

          <!-- 常用筛选：材料域、清单、来源；其余收进更多筛选 -->
          <div class="shrink-0 border-b border-slate-200/60 bg-white px-5 py-3">
            <div class="flex flex-wrap items-end gap-2.5">
              <label class="flex min-w-[128px] flex-col gap-1 text-xs font-medium text-slate-500">
                材料域
                <select
                  v-model="domain"
                  class="h-9 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-2.5 text-sm text-slate-700 shadow-2xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-500"
                  :disabled="domainFixed"
                  :title="domainFixed ? `该系统只有${reviewDomainLabel(domain)}材料` : undefined"
                  @change="onDomainChange"
                >
                  <option v-for="option in domainOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
                </select>
              </label>
              <label v-if="domain !== 'all'" class="flex min-w-[170px] flex-1 flex-col gap-1 text-xs font-medium text-slate-500">
                清单
                <select v-model="tableCode" class="h-9 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-2.5 text-sm text-slate-700 shadow-2xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15" :disabled="catalogLoading" @change="onFilterChange">
                  <option value="">全部清单</option>
                  <option v-for="table in catalogTables" :key="table.table_code" :value="table.table_code">{{ table.table_name }}</option>
                </select>
              </label>
              <label class="flex min-w-[152px] flex-col gap-1 text-xs font-medium text-slate-500">
                来源
                <select v-model="sourcePreset" class="h-9 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-2.5 text-sm text-slate-700 shadow-2xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15" @change="onFilterChange">
                  <option v-for="option in SOURCE_PRESETS" :key="option.value" :value="option.value">{{ option.label }}</option>
                </select>
              </label>
              <button type="button" class="btn btn-soft h-9 px-3 text-xs" :aria-expanded="showMore" @click="showMore = !showMore">
                <SlidersHorizontal :size="13" />
                更多筛选
                <ChevronDown :size="13" :class="showMore && 'rotate-180'" />
              </button>
              <button type="button" class="btn btn-ghost h-9 px-3 text-xs text-slate-500" :disabled="loading" @click="resetAndLoad">
                重置
              </button>
            </div>

            <div v-if="showMore" class="mt-3 grid grid-cols-1 gap-2.5 border-t border-slate-100 pt-3 sm:grid-cols-2 lg:grid-cols-4">
              <label class="flex min-w-0 flex-col gap-1 text-xs font-medium text-slate-500">
                操作者
                <input
                  v-model="operator"
                  type="text"
                  maxlength="200"
                  placeholder="完整名称，精确匹配"
                  class="h-9 w-full min-w-0 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-2.5 text-sm text-slate-700 shadow-2xs outline-none placeholder:text-slate-400 focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15"
                  @input="onTextFilter"
                >
              </label>
              <label class="flex min-w-0 flex-col gap-1 text-xs font-medium text-slate-500">
                操作类型
                <select v-model="actionKind" class="h-9 w-full min-w-0 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-2.5 text-sm text-slate-700 shadow-2xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15" @change="onFilterChange">
                  <option v-for="option in ACTION_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
                </select>
              </label>
              <label class="flex min-w-0 flex-col gap-1 text-xs font-medium text-slate-500">
                开始日期
                <input v-model="dateFrom" type="date" :max="dateTo || undefined" class="h-9 w-full min-w-0 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-2.5 text-sm text-slate-700 shadow-2xs outline-none [color-scheme:light] focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15" @change="onFilterChange">
              </label>
              <label class="flex min-w-0 flex-col gap-1 text-xs font-medium text-slate-500">
                结束日期
                <input v-model="dateTo" type="date" :min="dateFrom || undefined" class="h-9 w-full min-w-0 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-2.5 text-sm text-slate-700 shadow-2xs outline-none [color-scheme:light] focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15" @change="onFilterChange">
              </label>
              <p class="text-[0.68rem] leading-4 text-slate-400 sm:col-span-2 lg:col-span-4">
                日期按北京时间自然日筛选；操作者为完整名称，精确匹配。
              </p>
            </div>

            <p v-if="domainFixed" class="mt-2 text-[0.68rem] text-slate-400">
              该系统只有 {{ reviewDomainLabel(domain) }}材料，材料域已固定。
            </p>
            <p v-else-if="domain === 'all'" class="mt-2 text-[0.68rem] text-slate-400">
              查看全部域时按清单筛选需先选择具体材料域。
            </p>
            <p v-if="catalogError" class="mt-2 text-xs text-rose-600">
              {{ catalogError }}
              <button type="button" class="ml-1 text-blue-600 hover:text-blue-800" @click="loadCatalog(domain)">重试</button>
            </p>
          </div>

          <div class="min-h-0 flex-1 overflow-y-auto px-5 py-4">
            <div v-if="loading" class="space-y-2.5">
              <div v-for="n in 4" :key="n" class="loading-pulse h-24 rounded-[var(--radius-ctl)]" />
            </div>

            <div v-else-if="error" class="rounded-[var(--radius-ctl)] border border-rose-200/80 bg-rose-50/70 p-4">
              <div class="flex items-start gap-2">
                <AlertCircle :size="16" class="mt-0.5 shrink-0 text-rose-500" />
                <div class="min-w-0">
                  <p class="text-sm text-rose-700">{{ error }}</p>
                  <p v-if="errorInfo?.status === 503" class="mt-1 text-xs text-rose-600">
                    正式台账历史需要 PostgreSQL，且数据库结构已升级。
                  </p>
                </div>
              </div>
              <button type="button" class="btn btn-soft mt-3 h-8 px-3 text-xs" @click="loadHistory">重试</button>
            </div>

            <div v-else-if="!groups.length" class="rounded-[var(--radius-card)] border border-dashed border-slate-200/90 bg-white/60 p-10 text-center">
              <div class="mx-auto flex h-11 w-11 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
                <History :size="20" />
              </div>
              <p class="mt-3 text-sm font-semibold text-slate-700">当前筛选下没有正式台账修改历史</p>
              <p class="mx-auto mt-1 max-w-md text-xs leading-5 text-slate-400">
                {{ sourcePreset === 'manual' ? '当前只看接口/直连写入，可切换到全部来源查看材料导入。' : '可调整材料域、来源或时间范围后重试。' }}
              </p>
              <button v-if="sourcePreset === 'manual'" type="button" class="btn btn-soft mt-3 h-8 px-3 text-xs" @click="showAllSources">
                查看全部来源
              </button>
            </div>

            <div v-else class="flex flex-col gap-3">
              <p class="text-[0.68rem] text-slate-400">
                本页字段变更 {{ rows.length }} 条，合并为 {{ groups.length }} 次操作{{ total > LIMIT ? '；同一操作可能跨页，仅合并本页' : '' }}。
              </p>
              <article
                v-for="group in groups"
                :key="group.key"
                class="rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white p-3.5 shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
              >
                <div class="flex flex-wrap items-start justify-between gap-2">
                  <div class="min-w-0">
                    <div class="flex flex-wrap items-center gap-1.5">
                      <span class="rounded-full border px-2 py-0.5 text-[0.68rem] font-medium" :class="sourceClass(group.first.source_type)">
                        {{ ledgerSourceLabel(group.first.source_type) }}
                      </span>
                      <span class="rounded-full border px-2 py-0.5 text-[0.68rem] font-medium" :class="actionClass(group.first.operation)">
                        {{ ledgerActionText(group.first.operation) }}
                      </span>
                      <span class="text-sm font-semibold text-slate-800">{{ group.first.table_name || group.first.table_code }}</span>
                      <span class="text-xs text-slate-500">记录 #{{ group.first.record_id }}</span>
                      <span v-if="domain === 'all'" class="rounded bg-slate-100 px-1.5 py-0.5 text-[0.68rem] text-slate-500">
                        {{ reviewDomainLabel(group.first.review_domain) }}
                      </span>
                    </div>
                    <p class="mt-1 text-[0.7rem] leading-4 text-slate-400">
                      <span class="num">{{ formatAuditTime(group.first.created_at) }}</span> 北京时间
                      <span class="px-1 text-slate-300">·</span>操作者 {{ group.first.operator }}
                      <span class="px-1 text-slate-300">·</span>本页 {{ group.rows.length }} 项字段变更
                      <span class="px-1 text-slate-300">·</span>v{{ group.first.version }}
                    </p>
                  </div>
                  <div class="flex shrink-0 flex-wrap items-center justify-end gap-1.5">
                    <button
                      v-if="group.rows.length > FIELD_PREVIEW"
                      type="button"
                      class="btn btn-soft h-7.5 px-2.5 text-xs text-blue-700"
                      @click="openFieldsModal(group)"
                    >
                      查看{{ ledgerActionText(group.first.operation) }} {{ group.rows.length }} 项
                    </button>
                    <button type="button" class="btn btn-soft h-7.5 px-2.5 text-xs" @click="openDetails(group)">
                      查看详情
                    </button>
                  </div>
                </div>

                <div class="mt-2.5 space-y-2">
                  <div
                    v-for="row in visibleRows(group)"
                    :key="row.id"
                    class="rounded-lg border border-slate-200/70 bg-slate-50/50 p-2.5"
                  >
                    <div class="flex flex-wrap items-center justify-between gap-1.5">
                      <p class="text-xs font-semibold text-slate-700">{{ row.field_label || row.field_code }}</p>
                      <span class="text-[0.65rem] text-slate-400">{{ row.field_code }}</span>
                    </div>
                    <div class="mt-1.5 grid grid-cols-1 gap-2 sm:grid-cols-2">
                      <div class="min-w-0 rounded-md border border-rose-100/80 bg-rose-50/50 px-2 py-1.5">
                        <p class="text-[0.62rem] font-semibold text-rose-400">变更前</p>
                        <p class="mt-0.5 whitespace-pre-wrap break-words text-xs leading-5 text-rose-700" :class="isValueClamped(row) && 'line-clamp-3'">
                          {{ displayValue(row.old_value, row, 'old') }}
                        </p>
                      </div>
                      <div class="min-w-0 rounded-md border border-emerald-100/80 bg-emerald-50/50 px-2 py-1.5">
                        <p class="flex items-center gap-1 text-[0.62rem] font-semibold text-emerald-500">
                          <ArrowRight :size="10" />
                          变更后
                        </p>
                        <p class="mt-0.5 whitespace-pre-wrap break-words text-xs leading-5 text-emerald-800" :class="isValueClamped(row) && 'line-clamp-3'">
                          {{ displayValue(row.new_value, row, 'new') }}
                        </p>
                      </div>
                    </div>
                    <button v-if="hasLongValue(row)" type="button" class="mt-1.5 text-[0.68rem] text-blue-600 hover:text-blue-800" @click="toggleValue(row.id)">
                      {{ valueOpen(row.id) ? '收起完整值' : '展开完整值' }}
                    </button>
                  </div>

                </div>

              </article>
            </div>
          </div>

          <footer class="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-slate-200/60 bg-white px-5 py-3 text-xs text-slate-500">
            <div class="min-w-0">
              <span>共 <strong class="num font-semibold text-slate-700">{{ total }}</strong> 条字段变更 · 第 <span class="num">{{ currentPage }}</span>/<span class="num">{{ pageCount }}</span> 页</span>
            </div>
            <div class="flex flex-wrap items-center justify-end gap-1.5">
              <button type="button" class="btn btn-soft h-8 px-2.5 text-xs" :disabled="loading || currentPage <= 1" @click="changePage(-1)">上一页</button>
              <div class="flex flex-wrap items-center gap-1">
                <template v-for="token in pageTokens" :key="token.key">
                  <span v-if="token.type === 'ellipsis'" class="px-0.5 text-slate-400">…</span>
                  <button
                    v-else
                    type="button"
                    class="btn h-8 min-w-[2rem] px-2 text-xs"
                    :class="token.value === currentPage ? 'btn-primary' : 'btn-soft'"
                    :disabled="loading"
                    :aria-current="token.value === currentPage ? 'page' : undefined"
                    @click="setPage(token.value)"
                  >
                    {{ token.value }}
                  </button>
                </template>
              </div>
              <button type="button" class="btn btn-soft h-8 px-2.5 text-xs" :disabled="loading || !hasNext" @click="changePage(1)">下一页</button>
              <div class="ml-1 flex items-center gap-1 text-xs text-slate-500">
                <span>跳至</span>
                <input
                  v-model="jumpPage"
                  type="number"
                  min="1"
                  :max="pageCount"
                  inputmode="numeric"
                  aria-label="跳转页码"
                  class="h-8 w-14 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-white px-2 text-center text-xs text-slate-700 shadow-2xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15"
                  :disabled="loading"
                  @keyup.enter="submitJump"
                >
                <span>页</span>
                <button type="button" class="btn btn-soft h-8 px-2 text-xs" :disabled="loading || !jumpPage" @click="submitJump">跳转</button>
              </div>
            </div>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>

  <!-- 详情在上层弹窗查看；点击遮罩、ESC 或关闭按钮都会退出 -->
  <AppModal v-model="detailOpen" title="修改历史详情" subtitle="正式台账修改历史，与当前查看的审核轮次无关。" width="lg">
    <template v-if="detailGroup">
      <div class="flex flex-wrap items-center gap-1.5">
        <span class="rounded-full border px-2 py-0.5 text-[0.68rem] font-medium" :class="sourceClass(detailGroup.first.source_type)">
          {{ ledgerSourceLabel(detailGroup.first.source_type) }}
        </span>
        <span class="rounded-full border px-2 py-0.5 text-[0.68rem] font-medium" :class="actionClass(detailGroup.first.operation)">
          {{ ledgerActionText(detailGroup.first.operation) }}
        </span>
        <span class="text-sm font-semibold text-slate-800">{{ detailGroup.first.table_name || detailGroup.first.table_code }}</span>
        <span class="text-xs text-slate-500">记录 #{{ detailGroup.first.record_id }}</span>
        <span v-if="domain === 'all'" class="rounded bg-slate-100 px-1.5 py-0.5 text-[0.68rem] text-slate-500">
          {{ reviewDomainLabel(detailGroup.first.review_domain) }}
        </span>
      </div>
      <p class="mt-1 text-xs text-slate-400">
        <span class="num">{{ formatAuditTime(detailGroup.first.created_at) }}</span> 北京时间
        <span class="px-1 text-slate-300">·</span>操作者 {{ detailGroup.first.operator }}
        <span class="px-1 text-slate-300">·</span>本页 {{ detailGroup.rows.length }} 项字段变更
      </p>

      <dl class="mt-4 grid grid-cols-1 gap-x-5 gap-y-3 text-sm sm:grid-cols-2">
        <div>
          <dt class="text-xs text-slate-400">操作时系统名称</dt>
          <dd class="mt-0.5 break-words text-slate-700">{{ detailGroup.first.system_name || '—' }}</dd>
        </div>
        <div>
          <dt class="text-xs text-slate-400">来源系统</dt>
          <dd class="mt-0.5 break-words text-slate-700">{{ detailGroup.first.source_system || '—' }}</dd>
        </div>
        <div>
          <dt class="text-xs text-slate-400">数据库角色</dt>
          <dd class="mt-0.5 break-words text-slate-700">{{ detailGroup.first.database_role || '—' }}</dd>
        </div>
        <div>
          <dt class="text-xs text-slate-400">记录版本</dt>
          <dd class="num mt-0.5 text-slate-700">v{{ detailGroup.first.version }}</dd>
        </div>
        <div>
          <dt class="text-xs text-slate-400">清单代码</dt>
          <dd class="mt-0.5 break-words text-slate-700">{{ detailGroup.first.table_code || '—' }}</dd>
        </div>
        <div>
          <dt class="text-xs text-slate-400">来源轮次 ID</dt>
          <dd class="num mt-0.5 text-slate-700">{{ detailGroup.first.source_run_id ?? '—' }}</dd>
        </div>
        <div>
          <dt class="text-xs text-slate-400">来源文件</dt>
          <dd class="mt-0.5 break-words text-slate-700">{{ detailGroup.first.source_file || '—' }}</dd>
        </div>
        <div>
          <dt class="text-xs text-slate-400">Sheet / 原行号</dt>
          <dd class="mt-0.5 break-words text-slate-700">
            {{ detailGroup.first.source_sheet || '—' }}<template v-if="detailGroup.first.source_row_number"> / 第 {{ detailGroup.first.source_row_number }} 行</template>
          </dd>
        </div>
        <div class="sm:col-span-2">
          <dt class="text-xs text-slate-400">修改原因</dt>
          <dd class="mt-0.5 whitespace-pre-wrap break-words text-slate-700">{{ detailGroup.first.reason || '—' }}</dd>
        </div>
        <div class="sm:col-span-2">
          <dt class="text-xs text-slate-400">请求编号</dt>
          <dd class="mt-0.5 flex items-start gap-2">
            <span class="min-w-0 break-all text-slate-700">{{ detailGroup.first.request_id || '—' }}</span>
            <button
              v-if="detailGroup.first.request_id"
              type="button"
              class="shrink-0 text-xs text-blue-600 hover:text-blue-800"
              @click="copyRequestId(detailGroup.first.request_id, detailGroup.key)"
            >
              {{ copiedKey === detailGroup.key ? '已复制' : '复制' }}
            </button>
          </dd>
        </div>
      </dl>
    </template>
    <template #footer>
      <button type="button" class="btn btn-soft h-8 px-3 text-xs" @click="detailOpen = false">关闭</button>
    </template>
  </AppModal>

  <!-- 单个操作超过 5 项字段时，卡片只预览前 5 项，其余仍在弹窗查看 -->
  <AppModal v-model="fieldsModalOpen" title="本页字段变更" :subtitle="fieldsModalSubtitle" width="xl">
    <template v-if="fieldsGroup">
      <div class="flex flex-wrap items-center gap-1.5">
        <span class="rounded-full border px-2 py-0.5 text-[0.68rem] font-medium" :class="sourceClass(fieldsGroup.first.source_type)">
          {{ ledgerSourceLabel(fieldsGroup.first.source_type) }}
        </span>
        <span class="rounded-full border px-2 py-0.5 text-[0.68rem] font-medium" :class="actionClass(fieldsGroup.first.operation)">
          {{ ledgerActionText(fieldsGroup.first.operation) }}
        </span>
        <span class="num text-xs text-slate-400">{{ formatAuditTime(fieldsGroup.first.created_at) }} 北京时间</span>
        <span v-if="domain === 'all'" class="rounded bg-slate-100 px-1.5 py-0.5 text-[0.68rem] text-slate-500">
          {{ reviewDomainLabel(fieldsGroup.first.review_domain) }}
        </span>
      </div>

      <div class="mt-4 space-y-2.5">
        <div
          v-for="row in fieldsGroup.rows"
          :key="row.id"
          class="rounded-lg border border-slate-200/70 bg-slate-50/50 p-3"
        >
          <div class="flex flex-wrap items-center justify-between gap-1.5">
            <p class="text-xs font-semibold text-slate-700">{{ row.field_label || row.field_code }}</p>
            <span class="text-[0.65rem] text-slate-400">{{ row.field_code }}</span>
          </div>
          <div class="mt-1.5 grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div class="min-w-0 rounded-md border border-rose-100/80 bg-rose-50/50 px-2.5 py-2">
              <p class="text-[0.62rem] font-semibold text-rose-400">变更前</p>
              <p class="mt-0.5 whitespace-pre-wrap break-words text-xs leading-5 text-rose-700">
                {{ displayValue(row.old_value, row, 'old') }}
              </p>
            </div>
            <div class="min-w-0 rounded-md border border-emerald-100/80 bg-emerald-50/50 px-2.5 py-2">
              <p class="flex items-center gap-1 text-[0.62rem] font-semibold text-emerald-500">
                <ArrowRight :size="10" />
                变更后
              </p>
              <p class="mt-0.5 whitespace-pre-wrap break-words text-xs leading-5 text-emerald-800">
                {{ displayValue(row.new_value, row, 'new') }}
              </p>
            </div>
          </div>
        </div>
      </div>
    </template>
    <template #footer>
      <button type="button" class="btn btn-soft h-8 px-3 text-xs" @click="fieldsModalOpen = false">关闭</button>
    </template>
  </AppModal>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { AlertCircle, ArrowRight, ChevronDown, History, SlidersHorizontal, X } from 'lucide-vue-next'
import AppModal from '../ui/AppModal.vue'
import { fetchAssetLedgerHistory, fetchAssetLedgerTableCatalog } from '../../api'
import {
  DOMAIN_SCOPE_OPTIONS,
  formatAuditTime,
  ledgerActionText,
  ledgerSourceLabel,
  readError,
  readErrorInfo,
  reviewDomainLabel,
  reviewDomainOf,
} from '../../lib/format'

const props = defineProps({
  open: { type: Boolean, default: false },
  systemId: { type: [Number, String], default: null },
  // 'all' 表示全部域；单域只作为打开时的默认筛选，用户仍可在抽屉内切换。
  reviewDomain: { type: String, default: 'all' },
  // 系统实际存在的材料域；只有一个时锁定材料域，避免出现没有数据的选择。
  reviewDomains: { type: Array, default: () => [] },
})

const emit = defineEmits(['close'])

const LIMIT = 100
const FIELD_PREVIEW = 2

// 默认只看接口/直连写入；材料导入通常量很大，放“全部来源”或单独切换。
const SOURCE_PRESETS = [
  { value: 'manual', label: '接口/直连写入', sourceTypes: ['api', 'direct'] },
  { value: 'all', label: '全部来源', sourceTypes: [] },
  { value: 'import', label: '材料导入', sourceTypes: ['import'] },
  { value: 'api', label: '接口写入', sourceTypes: ['api'] },
  { value: 'direct', label: '数据库直连', sourceTypes: ['direct'] },
]

const ACTION_OPTIONS = [
  { value: '', label: '全部动作' },
  { value: 'insert', label: '新增' },
  { value: 'update', label: '修改' },
  { value: 'inactivate', label: '失效' },
  { value: 'delete', label: '删除' },
]

const SOURCE_CLASSES = {
  import: 'border-amber-200/70 bg-amber-50 text-amber-700',
  api: 'border-blue-200/70 bg-blue-50 text-blue-700',
  direct: 'border-violet-200/70 bg-violet-50 text-violet-700',
}

const ACTION_CLASSES = {
  insert: 'border-emerald-200/70 bg-emerald-50 text-emerald-700',
  update: 'border-blue-200/70 bg-blue-50 text-blue-700',
  inactivate: 'border-amber-200/70 bg-amber-50 text-amber-700',
  delete: 'border-rose-200/70 bg-rose-50 text-rose-700',
}

const sheet = ref(null)
const domain = ref('all')
const tableCode = ref('')
const sourcePreset = ref('manual')
const operator = ref('')
const actionKind = ref('')
const dateFrom = ref('')
const dateTo = ref('')
const showMore = ref(false)

const rows = ref([])
const total = ref(0)
const offset = ref(0)
const jumpPage = ref('')
const loading = ref(false)
const error = ref('')
const errorInfo = ref(null)

const catalogByDomain = ref({})
const catalogLoading = ref(false)
const catalogError = ref('')

const expandedValues = ref(new Set())
const copiedKey = ref('')
const detailOpen = ref(false)
const detailGroup = ref(null)
const fieldsModalOpen = ref(false)
const fieldsGroup = ref(null)

let listController = null
let catalogController = null
let listVersion = 0
let catalogVersion = 0
let loadTimer = null
let copyTimer = null
let previousFocus = null

const availableDomains = computed(() => {
  const values = (props.reviewDomains || [])
    .map((value) => reviewDomainOf(value))
    .filter((value) => value && value !== 'all')
  return [...new Set(values)]
})

const domainFixed = computed(() => availableDomains.value.length === 1)

const domainOptions = computed(() => {
  if (domainFixed.value) return DOMAIN_SCOPE_OPTIONS.filter((option) => option.value === availableDomains.value[0])
  if (availableDomains.value.length > 1) {
    return DOMAIN_SCOPE_OPTIONS.filter((option) => option.value === 'all' || availableDomains.value.includes(option.value))
  }
  return DOMAIN_SCOPE_OPTIONS
})

const sourcePresetOption = computed(() => SOURCE_PRESETS.find((option) => option.value === sourcePreset.value) || SOURCE_PRESETS[0])
const effectiveSources = computed(() => sourcePresetOption.value.sourceTypes.length
  ? sourcePresetOption.value.sourceTypes
  : ['import', 'api', 'direct'])
const operations = computed(() => actionKind.value
  ? effectiveSources.value.map((source) => `${source}_${actionKind.value}`)
  : [])
const catalogTables = computed(() => catalogByDomain.value[domain.value] || [])

const fieldsModalSubtitle = computed(() => {
  const group = fieldsGroup.value
  if (!group) return ''
  const table = group.first.table_name || group.first.table_code || '—'
  return `${table} · 记录 #${group.first.record_id} · 本页 ${group.rows.length} 项字段变更`
})

const queryParams = computed(() => {
  const params = { offset: offset.value, limit: LIMIT }
  if (domain.value !== 'all') {
    params.review_domain = domain.value
    if (tableCode.value) params.table_code = tableCode.value
  }
  if (sourcePresetOption.value.sourceTypes.length) params.source_type = sourcePresetOption.value.sourceTypes
  if (operations.value.length) params.operation = operations.value
  const name = operator.value.trim()
  if (name) params.operator = name
  // 日期按北京时间自然日；直接拼微秒字符串，绝不经过 Date 序列化丢精度。
  if (dateFrom.value) params.from = `${dateFrom.value}T00:00:00.000000+08:00`
  if (dateTo.value) params.to = `${dateTo.value}T23:59:59.999999+08:00`
  return params
})

// 页内分组：request_id + 清单 + 记录 + 版本 + 操作，避免直连复用 request_id 时把更新/删除合并。
const groups = computed(() => {
  const map = new Map()
  rows.value.forEach((row) => {
    const key = [row.request_id, row.table_code, row.record_id, row.version, row.operation].join('\u0000')
    let group = map.get(key)
    if (!group) {
      group = { key, first: row, rows: [] }
      map.set(key, group)
    }
    group.rows.push(row)
  })
  const list = [...map.values()]
  // 组内按历史 id 升序，恢复触发器写入的字段顺序；组间保持后端 created_at DESC,id DESC。
  list.forEach((group) => group.rows.sort((a, b) => Number(a.id) - Number(b.id)))
  return list
})

const pageCount = computed(() => Math.max(1, Math.ceil(total.value / LIMIT)))
const currentPage = computed(() => Math.min(pageCount.value, Math.floor(offset.value / LIMIT) + 1))
const hasNext = computed(() => offset.value + LIMIT < total.value)

// 页码只保留首尾与当前页附近；中间用省略号，避免页数多时把底栏撑爆。
const pageTokens = computed(() => {
  const totalPages = pageCount.value
  if (totalPages <= 7) {
    return Array.from({ length: totalPages }, (_, index) => ({ type: 'page', value: index + 1, key: `page-${index + 1}` }))
  }
  const current = currentPage.value
  const pages = new Set([1, totalPages, current - 1, current, current + 1])
  if (current <= 3) [2, 3, 4].forEach((page) => pages.add(page))
  if (current >= totalPages - 2) [totalPages - 3, totalPages - 2, totalPages - 1].forEach((page) => pages.add(page))
  const sorted = [...pages]
    .filter((page) => page >= 1 && page <= totalPages)
    .sort((a, b) => a - b)
  const tokens = []
  sorted.forEach((page, index) => {
    if (index > 0 && page - sorted[index - 1] > 1) tokens.push({ type: 'ellipsis', key: `ellipsis-${page}` })
    tokens.push({ type: 'page', value: page, key: `page-${page}` })
  })
  return tokens
})

function defaultDomain() {
  if (domainFixed.value) return availableDomains.value[0]
  const value = reviewDomainOf(props.reviewDomain)
  return ['B', 'M', 'S', 'S-OS'].includes(value) ? value : 'all'
}

function resetFilters() {
  domain.value = defaultDomain()
  tableCode.value = ''
  sourcePreset.value = 'manual'
  operator.value = ''
  actionKind.value = ''
  dateFrom.value = ''
  dateTo.value = ''
  showMore.value = false
  offset.value = 0
  jumpPage.value = ''
  rows.value = []
  total.value = 0
  error.value = ''
  errorInfo.value = null
  catalogError.value = ''
  copiedKey.value = ''
  closePopups()
  clearExpanded()
  if (domain.value !== 'all') loadCatalog(domain.value)
}

function resetAndLoad() {
  resetFilters()
  loadHistory()
}

function clearExpanded() {
  expandedValues.value = new Set()
}

function onFilterChange() {
  offset.value = 0
  jumpPage.value = ''
  closePopups()
  clearExpanded()
  loadHistory()
}

function onTextFilter() {
  offset.value = 0
  jumpPage.value = ''
  closePopups()
  clearExpanded()
  scheduleLoad()
}

function onDomainChange() {
  tableCode.value = ''
  catalogError.value = ''
  // 切换域时中止旧目录请求；新域若已缓存则直接使用。
  catalogController?.abort()
  catalogLoading.value = false
  if (domain.value !== 'all') loadCatalog(domain.value)
  onFilterChange()
}

function showAllSources() {
  sourcePreset.value = 'all'
  onFilterChange()
}

function scheduleLoad(delay = 350) {
  clearTimeout(loadTimer)
  loadTimer = setTimeout(loadHistory, delay)
}

async function loadCatalog(value) {
  if (!value || value === 'all' || catalogByDomain.value[value]) return
  const current = ++catalogVersion
  catalogController?.abort()
  const controller = new AbortController()
  catalogController = controller
  catalogLoading.value = true
  catalogError.value = ''
  try {
    const result = await fetchAssetLedgerTableCatalog(value, controller.signal)
    if (current !== catalogVersion) return
    catalogByDomain.value = { ...catalogByDomain.value, [value]: result.tables || [] }
  } catch (err) {
    if (current !== catalogVersion || controller.signal.aborted) return
    catalogError.value = readError(err, '清单目录加载失败。')
  } finally {
    if (current === catalogVersion) catalogLoading.value = false
  }
}

async function loadHistory() {
  if (!props.open) return
  clearTimeout(loadTimer)
  loadTimer = null

  // 先作废旧请求，再做本地校验，避免旧响应在错误提示之后覆盖界面。
  const current = ++listVersion
  listController?.abort()
  const controller = new AbortController()
  listController = controller
  loading.value = true
  error.value = ''
  errorInfo.value = null

  if (!props.systemId) {
    rows.value = []
    total.value = 0
    error.value = '缺少系统标识，无法查询修改历史。'
    loading.value = false
    return
  }
  if (dateFrom.value && dateTo.value && dateFrom.value > dateTo.value) {
    rows.value = []
    total.value = 0
    error.value = '开始日期不能晚于结束日期。'
    loading.value = false
    return
  }

  try {
    const result = await fetchAssetLedgerHistory(props.systemId, queryParams.value, controller.signal)
    if (current !== listVersion) return
    rows.value = Array.isArray(result.items) ? result.items : []
    total.value = Number(result.total) || 0
    // 并发新增历史会让 offset 漂移；若当前页已越界，退回最后一页重新取。
    if (total.value > 0 && offset.value >= total.value) {
      offset.value = Math.max(0, (Math.ceil(total.value / LIMIT) - 1) * LIMIT)
      loadHistory()
      return
    }
  } catch (err) {
    if (current !== listVersion || controller.signal.aborted) return
    errorInfo.value = readErrorInfo(err, '读取正式台账修改历史失败。')
    error.value = Array.isArray(err?.response?.data?.detail)
      ? '筛选参数不合法，请检查日期范围或操作类型后重试。'
      : readError(err, '读取正式台账修改历史失败。')
    rows.value = []
    total.value = 0
  } finally {
    if (current === listVersion) loading.value = false
  }
}

function setPage(page) {
  if (loading.value) return
  const raw = Math.trunc(Number(page))
  if (!Number.isFinite(raw)) return
  const target = Math.min(pageCount.value, Math.max(1, raw))
  const next = (target - 1) * LIMIT
  jumpPage.value = ''
  if (next === offset.value) return
  closePopups()
  offset.value = next
  loadHistory()
}

function changePage(delta) {
  setPage(currentPage.value + delta)
}

function submitJump() {
  if (jumpPage.value === '' || jumpPage.value === null) return
  setPage(jumpPage.value)
}

function toggleSet(target, key) {
  const next = new Set(target.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  target.value = next
}

function openDetails(group) {
  closeFieldsModal()
  detailGroup.value = group
  detailOpen.value = true
}

function closeDetails() {
  detailOpen.value = false
  detailGroup.value = null
}

function openFieldsModal(group) {
  closeDetails()
  fieldsGroup.value = group
  fieldsModalOpen.value = true
}

function closeFieldsModal() {
  fieldsModalOpen.value = false
  fieldsGroup.value = null
}

function closePopups() {
  closeDetails()
  closeFieldsModal()
}

function toggleValue(id) {
  toggleSet(expandedValues, id)
}

function valueOpen(id) {
  return expandedValues.value.has(id)
}

function visibleRows(group) {
  return group.rows.slice(0, FIELD_PREVIEW)
}

function textOf(value) {
  if (value === null || value === undefined) return ''
  return String(value)
}

function hasLongValue(row) {
  return [row.old_value, row.new_value].some((value) => {
    const text = textOf(value)
    return text.length > 180 || text.split('\n').length > 4
  })
}

function isValueClamped(row) {
  return hasLongValue(row) && !valueOpen(row.id)
}

function displayValue(value, row, side) {
  if (value === null || value === undefined) {
    if (side === 'new' && String(row.operation || '').endsWith('_delete')) return '已删除'
    return '空'
  }
  return value === '' ? '空字符串' : value
}

function sourceClass(value) {
  return SOURCE_CLASSES[value] || 'border-slate-200 bg-slate-50 text-slate-600'
}

function actionClass(operation) {
  const kind = String(operation || '').split('_').pop()
  return ACTION_CLASSES[kind] || 'border-slate-200 bg-slate-50 text-slate-600'
}

async function copyRequestId(value, key) {
  if (!value) return
  try {
    await navigator.clipboard.writeText(value)
    copiedKey.value = key
    clearTimeout(copyTimer)
    copyTimer = setTimeout(() => {
      if (copiedKey.value === key) copiedKey.value = ''
    }, 2000)
  } catch {
    // 非安全上下文可能没有 Clipboard API；此处不阻断详情展示。
  }
}

function close() {
  emit('close')
}

function abortRequests() {
  listController?.abort()
  catalogController?.abort()
  listController = null
  catalogController = null
  clearTimeout(loadTimer)
  clearTimeout(copyTimer)
  loadTimer = null
  copyTimer = null
}

function restoreFocus() {
  const target = previousFocus
  previousFocus = null
  if (target && typeof target.focus === 'function' && document.contains(target)) {
    nextTick(() => target.focus())
  }
}

watch(detailOpen, (open) => {
  if (!open) detailGroup.value = null
})

watch(fieldsModalOpen, (open) => {
  if (!open) fieldsGroup.value = null
})

watch(
  () => props.open,
  (open) => {
    if (open) {
      previousFocus = document.activeElement
      resetFilters()
      nextTick(() => sheet.value?.focus())
      loadHistory()
    } else {
      closePopups()
      abortRequests()
      restoreFocus()
    }
  },
  { immediate: true },
)

watch(
  () => props.systemId,
  () => {
    if (!props.open) return
    resetFilters()
    loadHistory()
  },
)

onBeforeUnmount(() => {
  listVersion += 1
  closePopups()
  abortRequests()
})
</script>
