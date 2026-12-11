<template>
  <AppModal
    :model-value="modelValue"
    width="xl"
    :title="title"
    :subtitle="subtitle"
    @update:model-value="closeModal"
  >
    <div class="flex flex-col gap-3.5">
      <!-- 待确认置顶：先给出要决定的事、已收到的 ZIP 与跳过旧格式的后果，再列完整相对路径。 -->
      <section
        ref="confirmationRef"
        v-if="confirmation"
        class="overflow-hidden rounded-[var(--radius-card)] border border-amber-200/80 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
        aria-labelledby="upload-confirmation-heading"
        :aria-busy="confirmationBusy"
      >
        <header class="flex flex-wrap items-start justify-between gap-x-3 gap-y-2 border-b border-amber-200/60 bg-amber-50/60 px-4 py-3">
          <div class="flex min-w-0 items-start gap-2.5">
            <span class="chip h-9 w-9 bg-amber-100/80 text-amber-700 ring-1 ring-amber-200/60">
              <FileWarning :size="17" />
            </span>
            <div class="min-w-0">
              <h3 id="upload-confirmation-heading" class="text-sm leading-5 font-semibold text-amber-900">{{ confirmationHeading }}</h3>
              <p class="mt-0.5 text-xs leading-5 text-amber-800/80">{{ confirmationLead }}</p>
            </div>
          </div>
          <!-- 处理中/待确认共用一枚状态徽章，确认与取消的短暂反馈不额外占一行。 -->
          <span
            class="badge shrink-0 border transition-colors"
            :class="confirmationBusy ? 'border-blue-200 bg-blue-50 text-blue-700' : 'border-amber-200 bg-white text-amber-700'"
            aria-live="polite"
          >
            <LoaderCircle v-if="confirmationBusy" :size="11" class="animate-spin" />
            {{ confirmation.confirming ? '正在创建审核任务…' : confirmation.discarding ? '正在释放压缩包…' : confirmation.canContinue ? '待确认' : '需重新上传' }}
          </span>
        </header>

        <div class="space-y-3 px-4 py-3.5">
          <!-- 已收到的 ZIP：文件名按完整内容换行，长中文名不截断。 -->
          <div class="flex items-start gap-2.5 rounded-[var(--radius-ctl)] border border-slate-200/80 bg-slate-50/70 px-3 py-2.5">
            <FileArchive :size="15" class="mt-0.5 shrink-0 text-slate-400" />
            <div class="min-w-0 flex-1">
              <p class="text-[11px] font-medium text-slate-500">已收到的压缩包</p>
              <p class="mt-0.5 text-xs leading-5 font-semibold break-all text-slate-800">{{ confirmation.fileName }}</p>
              <p class="mt-0.5 text-[11px] leading-4 text-slate-500">{{ formatBytes(confirmation.fileSize) }} · 已暂存</p>
            </div>
          </div>

          <!-- 路径清单：目录用浅色、文件名用深色，完整相对路径整行换行，同名不同目录可逐项对照。 -->
          <div v-if="legacyPathRows.length" class="overflow-hidden rounded-[var(--radius-ctl)] border border-amber-200/70">
            <div class="flex items-center justify-between gap-2 border-b border-amber-200/60 bg-amber-50/50 px-3 py-1.5">
              <span class="text-[11px] font-semibold text-amber-900/80">相对路径（目录 / 文件名）</span>
              <span class="num text-[11px] font-semibold text-amber-700">共 {{ legacyPathRows.length }} 个</span>
            </div>
            <ul class="max-h-52 divide-y divide-slate-100 overflow-y-auto bg-white" tabindex="0" aria-label="旧版 Office 文件相对路径">
              <li v-for="row in legacyPathRows" :key="row.key" class="flex items-start gap-2 px-3 py-2">
                <FileText :size="12" class="mt-1 shrink-0 text-amber-500" />
                <p class="min-w-0 flex-1 font-mono text-xs leading-5 break-all" :title="row.dir + row.name">
                  <span v-if="row.dir" class="text-slate-500">{{ row.dir }}</span><span class="font-semibold text-slate-800">{{ row.name }}</span>
                </p>
              </li>
            </ul>
          </div>

          <p
            v-if="confirmation.error"
            ref="confirmationErrorRef"
            role="alert"
            class="flex items-start gap-2 rounded-[var(--radius-ctl)] border border-rose-200 bg-rose-50/80 px-3 py-2.5 text-xs leading-5 font-medium text-rose-700"
          >
            <TriangleAlert :size="13" class="mt-0.5 shrink-0" />
            <span class="min-w-0 break-words">{{ confirmation.error }}</span>
          </p>

          <div class="space-y-1 text-[11px] leading-5 text-slate-500">
            <p class="flex items-start gap-1.5">
              <Info :size="12" class="mt-1 shrink-0 text-slate-400" />
              <span>修改后重新上传会释放当前压缩包，保留系统与审核类别设置，可直接重新选包。</span>
            </p>
            <p v-if="mode === 'new' && confirmation.restored && confirmation.canContinue" class="flex items-start gap-1.5">
              <span class="mt-2 h-1 w-1 shrink-0 rounded-full bg-slate-300" aria-hidden="true" />
              <span>继续预审沿用本次上传时填写的负责人。</span>
            </p>
          </div>
        </div>
      </section>

      <!-- 系统身份：只在新投递时决定；同名时归入已有系统即成为它的新一轮。 -->
      <section v-if="mode === 'new'" class="rounded-[var(--radius-card)] border border-slate-200/70 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <h3 class="label">系统身份</h3>
          <span class="text-xs text-[color:var(--color-muted)]">同名系统可归入，成为它的新一轮</span>
        </div>

        <label for="upload-system-name" class="mt-2.5 block text-xs font-medium text-slate-500">系统名称</label>
        <div class="relative mt-1.5">
          <input
            id="upload-system-name"
            v-model="systemName"
            type="text"
            maxlength="200"
            placeholder="请输入系统名称"
            class="h-10 w-full rounded-[var(--radius-ctl)] border bg-white pr-9 pl-3 text-sm text-slate-800 outline-none transition-[border-color,box-shadow] placeholder:text-slate-400 focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15 disabled:bg-slate-50"
            :class="nameError ? 'border-rose-300 focus:border-rose-400 focus:ring-rose-500/15' : 'border-slate-200'"
            :disabled="formLocked"
          >
          <LoaderCircle v-if="checkingName" :size="15" class="absolute top-1/2 right-3 -translate-y-1/2 animate-spin text-slate-400" aria-label="正在检查同名系统" />
        </div>
        <p class="mt-1.5 text-xs text-[color:var(--color-muted)]">按填写的名称登记；压缩包目录中的名称不会覆盖它。</p>
        <p v-if="nameError" class="mt-1.5 text-xs text-rose-600">{{ nameError }}</p>

        <div v-if="candidates.length" class="mt-3 rounded-[var(--radius-ctl)] border border-amber-200/70 bg-amber-50/60 p-3">
          <p class="flex items-center gap-1.5 text-xs font-semibold text-amber-800">
            <TriangleAlert :size="13" class="shrink-0" />
            已存在同名系统
          </p>
          <p class="mt-1 text-xs leading-5 text-amber-700/90">选择归入已有系统作为新一轮，或修改上方名称后新建。</p>
          <div class="mt-2.5 flex flex-col gap-1.5">
            <button
              v-for="candidate in candidates"
              :key="candidate.id"
              type="button"
              class="flex w-full items-start gap-2.5 rounded-[var(--radius-ctl)] border bg-white px-3 py-2 text-left transition-[border-color,background-color,box-shadow]"
              :class="selectedCandidate?.id === candidate.id
                ? 'border-blue-400 shadow-[0_0_0_1px_rgba(59,130,246,0.35)]'
                : 'border-amber-200/70 hover:border-amber-300 hover:bg-amber-50/40'"
              :disabled="formLocked"
              @click="toggleCandidate(candidate)"
            >
              <span
                class="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border transition-colors"
                :class="selectedCandidate?.id === candidate.id ? 'border-blue-500 bg-blue-500 text-white' : 'border-slate-300 bg-white'"
              >
                <Check v-if="selectedCandidate?.id === candidate.id" :size="10" :stroke-width="3.5" />
              </span>
              <span class="min-w-0">
                <span class="block truncate text-xs font-semibold text-slate-800">归入「{{ candidate.display_name || candidate.system_name }}」</span>
                <span class="mt-0.5 block truncate text-xs text-slate-500">{{ candidateSubtitle(candidate) }}</span>
              </span>
            </button>
          </div>
          <p v-if="selectedCandidate" class="mt-2 text-xs leading-5 text-amber-800/90">
            将作为该系统的新一轮完整审核，保留负责人与历史；下方审核类别决定本轮材料的规则。
          </p>
        </div>
      </section>

      <!-- 审核类别决定检查项、目录匹配与清单路径，必须与材料一致；已有系统按「该域是否已有轮次」区分新增与更新。 -->
      <section class="rounded-[var(--radius-card)] border border-slate-200/70 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <h3 class="label">{{ mode === 'recheck' ? '复审材料域' : '材料审核类别' }}</h3>
          <span v-if="targetSystem" class="text-xs text-[color:var(--color-muted)]">已登记材料域：{{ registeredDomains }}</span>
          <span v-else class="text-xs text-[color:var(--color-muted)]">必选，决定审核规则与清单路径</span>
        </div>
        <div class="mt-2.5 grid grid-cols-1 gap-1.5 sm:grid-cols-2 xl:grid-cols-4">
          <button
            v-for="option in domainOptions"
            :key="option.value"
            type="button"
            class="relative flex flex-col items-start rounded-[var(--radius-ctl)] border px-3 py-2.5 pr-7 text-left transition-[border-color,background-color,box-shadow]"
            :class="domain === option.value
              ? 'border-blue-400 bg-blue-50/60 shadow-[0_0_0_1px_rgba(59,130,246,0.35)]'
              : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/70'"
            :disabled="formLocked || !domainSelectable(option.value)"
            @click="domain = option.value"
          >
            <span class="text-xs font-semibold" :class="domain === option.value ? 'text-blue-800' : 'text-slate-700'">{{ option.label }}</span>
            <span class="mt-1 text-[0.68rem] leading-4" :class="domain === option.value ? 'text-blue-600/90' : 'text-slate-400'">{{ option.affiliation }}</span>
            <!-- 该域有没有轮次决定了这次是新增还是更新，也决定复审能不能选它 -->
            <span v-if="domainAction(option.value)" class="mt-1.5 inline-flex w-fit items-center rounded-full border px-1.5 py-0.5 text-[0.62rem] font-semibold" :class="domainActionClass(option.value)">
              {{ domainAction(option.value) }}
            </span>
            <CircleCheck v-if="domain === option.value" :size="14" class="absolute top-2.5 right-2.5 shrink-0 text-blue-600" />
          </button>
        </div>
        <p class="mt-2.5 text-xs leading-5 text-slate-500">{{ domainHint }}</p>
      </section>

      <!-- 目标域不存在时才需要选择操作方式：保留现有域新增，或用目标域替换一个现有域。 -->
      <section
        v-if="showMaterialAction"
        class="rounded-[var(--radius-card)] border border-slate-200/70 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]"
      >
        <div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <h3 class="label">操作方式</h3>
          <span class="text-xs text-[color:var(--color-muted)]">{{ domainCategoryLabel(domain) }} 尚无可审核历史</span>
        </div>

        <div class="mt-2.5 grid grid-cols-1 gap-1.5 sm:grid-cols-2">
          <button
            type="button"
            class="relative flex flex-col items-start rounded-[var(--radius-ctl)] border px-3 py-2.5 pr-7 text-left transition-[border-color,background-color,box-shadow]"
            :class="materialAction === 'add_domain'
              ? 'border-blue-400 bg-blue-50/60 shadow-[0_0_0_1px_rgba(59,130,246,0.35)]'
              : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/70'"
            :disabled="formLocked"
            @click="setMaterialAction('add_domain')"
          >
            <span class="text-xs font-semibold" :class="materialAction === 'add_domain' ? 'text-blue-800' : 'text-slate-700'">新增域材料</span>
            <span class="mt-1 text-[0.68rem] leading-4" :class="materialAction === 'add_domain' ? 'text-blue-600/90' : 'text-slate-400'">
              保留 {{ registeredDomainValues.length ? registeredDomains : '现有材料域' }}，新增 {{ domainCategoryLabel(domain) }}
            </span>
            <CircleCheck v-if="materialAction === 'add_domain'" :size="14" class="absolute top-2.5 right-2.5 shrink-0 text-blue-600" />
          </button>

          <button
            v-if="canSwitch"
            type="button"
            class="relative flex flex-col items-start rounded-[var(--radius-ctl)] border px-3 py-2.5 pr-7 text-left transition-[border-color,background-color,box-shadow]"
            :class="materialAction === 'switch_domain'
              ? 'border-rose-400 bg-rose-50/60 shadow-[0_0_0_1px_rgba(244,63,94,0.3)]'
              : 'border-slate-200 bg-white hover:border-rose-200 hover:bg-rose-50/40'"
            :disabled="formLocked"
            @click="setMaterialAction('switch_domain')"
          >
            <span class="text-xs font-semibold" :class="materialAction === 'switch_domain' ? 'text-rose-800' : 'text-slate-700'">切换域</span>
            <span class="mt-1 text-[0.68rem] leading-4" :class="materialAction === 'switch_domain' ? 'text-rose-600/90' : 'text-slate-400'">
              用 {{ domainCategoryLabel(domain) }} 替换一个现有域，并删除被替换域的历史
            </span>
            <CircleCheck v-if="materialAction === 'switch_domain'" :size="14" class="absolute top-2.5 right-2.5 shrink-0 text-rose-600" />
          </button>
        </div>

        <div v-if="isSwitch" class="mt-3 rounded-[var(--radius-ctl)] border border-rose-200/80 bg-rose-50/70 p-3">
          <p class="text-xs font-semibold text-rose-800">选择被替换的源域</p>
          <div class="mt-2 grid grid-cols-1 gap-1.5 sm:grid-cols-2">
            <button
              v-for="source in switchSourceOptions"
              :key="source"
              type="button"
              class="relative flex flex-col items-start rounded-[var(--radius-ctl)] border bg-white px-3 py-2 pr-7 text-left transition-[border-color,background-color,box-shadow]"
              :class="sourceDomain === source
                ? 'border-rose-400 shadow-[0_0_0_1px_rgba(244,63,94,0.3)]'
                : 'border-rose-200/70 hover:border-rose-300 hover:bg-rose-50/40'"
              :disabled="formLocked"
              @click="chooseSource(source)"
            >
              <span class="text-xs font-semibold text-slate-800">{{ domainCategoryLabel(source) }}</span>
              <span class="mt-0.5 block text-[0.68rem] text-slate-500">
                最新轮次 #{{ targetSystem?.latest_runs_by_domain?.[source] || '—' }}
              </span>
              <CircleCheck v-if="sourceDomain === source" :size="14" class="absolute top-2.5 right-2.5 shrink-0 text-rose-600" />
            </button>
          </div>

          <p class="mt-2.5 text-xs leading-5 text-rose-700">
            切换成功后，源域的审核历史、提取数据、资产台账和本地邮件记录将被删除；其他材料域、系统名称、负责人和资产修改历史保留。已发送的邮件不能撤回。
          </p>
          <label class="mt-2.5 flex items-start gap-2 text-xs leading-5 font-medium text-rose-800">
            <input v-model="switchAcknowledged" type="checkbox" class="mt-1 h-3.5 w-3.5 shrink-0 accent-rose-600" :disabled="formLocked">
            <span>我已知晓切换成功后源域历史将被删除，且不能恢复。</span>
          </label>
        </div>

        <p v-if="!canSwitch" class="mt-2.5 text-xs leading-5 text-slate-500">
          该系统没有其他已登记的材料域，只能新增，不能切换。
        </p>
      </section>

      <!-- 中性提示：待确认会话取消/释放后的下一步引导，紧贴重新选包的位置。 -->
      <p v-if="notice" class="flex items-start gap-2 rounded-[var(--radius-ctl)] border border-blue-200 bg-blue-50/80 px-3.5 py-2.5 text-sm leading-5 font-medium text-blue-800" role="status">
        <Info :size="15" class="mt-0.5 shrink-0" />
        <span class="min-w-0">{{ notice }}</span>
      </p>

      <!-- 材料文件：待确认时由上方决定卡接管，避免看起来还能继续挑选文件。 -->
      <section v-if="!confirmation" class="rounded-[var(--radius-card)] border border-slate-200/70 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <h3 class="label">材料压缩包</h3>
          <span class="text-xs text-[color:var(--color-muted)]">仅支持 .zip，单包不超过 200 MiB</span>
        </div>
        <div
          class="mt-2.5 flex min-h-32 flex-col items-center justify-center rounded-[var(--radius-ctl)] border-2 border-dashed px-4 py-6 text-center transition-[background-color,border-color]"
          :class="dragActive
            ? 'border-blue-500 bg-blue-50/60'
            : 'border-slate-200 bg-slate-50/60 hover:border-slate-300 hover:bg-slate-50'"
          @dragenter.prevent="dragActive = true"
          @dragover.prevent="dragActive = true"
          @dragleave.prevent="dragActive = false"
          @drop.prevent="onDrop"
        >
          <span class="chip h-12 w-12 border border-blue-500/20 bg-blue-500/10 text-blue-600 shadow-xs">
            <UploadCloud :size="24" />
          </span>
          <!-- 长中文名整段换行，窄屏不撑破拖拽区。 -->
          <p class="mt-3 max-w-full text-sm font-semibold break-all text-slate-800" :title="file?.name">{{ file?.name || '拖入 ZIP，或点击选择文件' }}</p>
          <p class="mt-1 text-xs text-[color:var(--color-muted)]">{{ file ? formatBytes(file.size) : '内含 Word/Excel/PDF 架构、接口与运维材料' }}</p>
          <div class="mt-3.5 flex flex-wrap justify-center gap-2">
            <button type="button" class="btn h-8.5 px-3.5" :disabled="formLocked" @click="input?.click()">
              {{ file ? '更换文件' : '选择文件' }}
            </button>
          </div>
          <input ref="input" type="file" accept=".zip" class="hidden" @change="onPick">
        </div>
      </section>

      <p v-if="!confirmation && mode === 'new' && !selectedCandidate" class="px-1 text-xs text-[color:var(--color-muted)]">
        负责人将接收审核结论及整改通知，可从列表选择或存入常用联系人。
      </p>

      <ContactsView
        v-if="mode === 'new' && !selectedCandidate && !confirmation?.restored"
        ref="contactsRef"
        title="首批负责人"
        :items="contacts"
        :loading="formLocked"
      />

      <p v-if="localError || errorMessage" class="flex items-start gap-2 rounded-[var(--radius-ctl)] border border-rose-200 bg-rose-50/80 px-3.5 py-2.5 text-sm leading-5 font-medium text-rose-700">
        <TriangleAlert :size="15" class="mt-0.5 shrink-0" />
        <span>{{ localError || errorMessage }}</span>
      </p>

      <!-- 上传进度：文件名、阶段说明、已上传/总大小与百分比；100% 只代表文件已发送，仍在等待校验入队。 -->
      <div v-if="loading && uploadFileName" class="rounded-[var(--radius-card)] border border-blue-200 bg-blue-50/70 px-4 py-3">
        <div class="flex items-center justify-between gap-3 text-xs font-semibold text-blue-900">
          <span class="min-w-0 truncate" :title="uploadFileName">{{ uploadFileName }}</span>
          <span class="num shrink-0">{{ progress }}%</span>
        </div>
        <div class="mt-2 h-2 overflow-hidden rounded-full bg-blue-100">
          <div class="h-full rounded-full bg-blue-600 transition-[width]" :style="{ width: `${progress}%` }" />
        </div>
        <p class="mt-1.5 flex items-center justify-between gap-3 text-xs text-blue-800/80">
          <span class="min-w-0 truncate">{{ uploadStatus || '正在上传材料…' }}</span>
          <span class="shrink-0 num">{{ formatBytes(uploadedBytes) }} / {{ formatBytes(uploadFileSize) }}</span>
        </p>
      </div>
    </div>

    <template #footer>
      <!-- 窄屏：次要操作两列并排、主操作整行居下；待确认不可继续时重新上传就是主操作。 -->
      <div class="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:items-center sm:justify-end sm:gap-2.5">
        <div class="grid gap-2 sm:flex sm:items-center sm:gap-2.5" :class="footerStacked ? 'grid-cols-1' : 'grid-cols-1 min-[360px]:grid-cols-2'">
          <button v-if="recoveryRequired && !loading && !confirmation" type="button" class="btn w-full sm:w-auto" :disabled="preparing" @click="emit('cancel-previous')">取消上次上传</button>
          <button v-if="loading" type="button" class="btn w-full sm:w-auto" @click="emit('cancel-upload')">取消上传</button>
          <button type="button" class="btn w-full sm:w-auto" @click="closeModal">{{ loading ? '后台上传' : confirmation ? '稍后处理' : '取消' }}</button>
          <!-- 待确认：可继续时它是次操作；不可继续时它是唯一出路，换成主操作样式。 -->
          <button
            v-if="confirmation"
            type="button"
            class="btn w-full sm:w-auto"
            :class="confirmation.canContinue ? '' : 'btn-primary'"
            :disabled="confirmationBusy"
            @click="emit('discard-upload')"
          >
            <LoaderCircle v-if="confirmation.discarding" :size="13" class="animate-spin" />
            {{ confirmation.discarding ? '正在取消…' : '修改后重新上传' }}
          </button>
        </div>

        <button
          v-if="confirmation && confirmation.canContinue"
          type="button"
          class="btn btn-primary w-full sm:w-auto"
          :disabled="confirmationBusy"
          @click="emit('confirm-upload')"
        >
          <LoaderCircle v-if="confirmation.confirming" :size="13" class="animate-spin" />
          {{ confirmation.confirming ? '正在确认…' : '继续预审' }}
        </button>
        <button v-else-if="!confirmation" type="button" class="btn btn-primary w-full sm:w-auto" :disabled="!file || loading || preparing || checkingName || !switchReady" @click="submit">
          <LoaderCircle v-if="preparing || loading" :size="13" class="animate-spin" />
          {{ preparing ? '正在准备上传…' : loading ? '上传中…' : submitLabel }}
        </button>
      </div>
    </template>
  </AppModal>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { Check, CircleCheck, FileArchive, FileText, FileWarning, Info, LoaderCircle, TriangleAlert, UploadCloud } from 'lucide-vue-next'
import AppModal from '../ui/AppModal.vue'
import ContactsView from '../views/ContactsView.vue'
import { DOMAIN_OPTIONS, domainLabel, formatBytes as formatSize, readError, domainCategoryLabel, reviewDomainOf } from '../../lib/format'
import { fetchSystemNameConflicts } from '../../api'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  mode: { type: String, default: 'new' }, // new | full | recheck
  loading: { type: Boolean, default: false },
  preparing: { type: Boolean, default: false },
  recoveryRequired: { type: Boolean, default: false },
  errorMessage: { type: String, default: '' },
  progress: { type: Number, default: 0 },
  uploadedBytes: { type: Number, default: 0 },
  uploadStatus: { type: String, default: '' },
  uploadFileName: { type: String, default: '' },
  uploadFileSize: { type: Number, default: 0 },
  // 服务端暂存的待确认会话：旧格式文件清单与确认/取消动作状态；确认或取消前不可重新选包。
  confirmation: { type: Object, default: null },
  // 待确认会话释放后的中性提示（如已取消，请重新选择压缩包）。
  notice: { type: String, default: '' },
  system: { type: Object, default: null },
  // 上次中断/失败的上传记住了目标域与操作意图，重新打开时带回来，避免用户重选。
  initialDomain: { type: String, default: '' },
  initialSystemName: { type: String, default: '' },
  initialDomainAction: { type: String, default: '' },
  initialSourceDomain: { type: String, default: '' },
})

const emit = defineEmits(['update:modelValue', 'submit-file', 'cancel-upload', 'cancel-previous', 'confirm-upload', 'discard-upload'])

const input = ref(null)
const confirmationRef = ref(null)
const confirmationErrorRef = ref(null)
const file = ref(null)
const localError = ref('')
const dragActive = ref(false)
const contactsRef = ref(null)
const contacts = ref([])
const domain = ref('')
// 目标域不存在时的两种意图：保留现有域新增，或用目标域替换一个现有域。
const materialAction = ref('')
const sourceDomain = ref('')
const switchAcknowledged = ref(false)
const domainOptions = DOMAIN_OPTIONS
const systemName = ref('')
const candidates = ref([])
const selectedCandidate = ref(null)
const checkingName = ref(false)
const nameError = ref('')
let nameTimer = null
let nameController = null
let nameVersion = 0
const targetSystem = computed(() => props.mode === 'new' ? selectedCandidate.value : props.system)
const formLocked = computed(() => props.loading || props.preparing || Boolean(props.confirmation))

// 待确认会话的确认/取消进行中：按钮防重入，头部徽章同步给出短暂反馈。
const confirmationBusy = computed(() => Boolean(props.confirmation?.confirming || props.confirmation?.discarding))
// 不可继续时只剩一个动作：窄屏就不再并排两列，免得把主操作压成半宽。
const footerStacked = computed(() => Boolean(props.confirmation) && !props.confirmation.canContinue)

// ZIP 内相对路径拆成目录与文件名：目录保持完整、文件名加重，长路径换行不截断。
function splitRelativePath(value) {
  const path = String(value || '')
  const index = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'))
  if (index < 0) return { dir: '', name: path }
  return { dir: path.slice(0, index + 1), name: path.slice(index + 1) }
}

const legacyPathRows = computed(() => (props.confirmation?.legacyOfficeFiles || [])
  .map((path, index) => ({ key: `${index}:${path}`, ...splitRelativePath(path) })))

const confirmationHeading = computed(() => {
  if (!props.confirmation) return ''
  if (!props.confirmation.canContinue) return '需要修改压缩包'
  const count = legacyPathRows.value.length
  return count ? `发现 ${count} 个旧版 Office 文件` : '确认预审范围'
})

const confirmationLead = computed(() => {
  if (!props.confirmation) return ''
  return props.confirmation.canContinue
    ? '继续预审会跳过下列文件，用其余材料创建审核任务。原压缩包保留归档。'
    : '跳过下列旧版文件后，压缩包内没有可预审的材料。'
})

const title = computed(() => ({
  new: '投递新系统材料',
  full: '重新完整审核',
  recheck: '提交整改材料复审',
}[props.mode] || '投递材料'))

const subtitle = computed(() => {
  const name = props.system?.display_name || props.system?.system_name || '当前系统'
  if (props.confirmation) return props.mode === 'new' ? '' : name
  if (props.mode === 'new') return '填写系统名称并选择审核类别；同名时可归入已有系统成为新一轮，或修改名称后新建。'
  if (props.mode === 'recheck') return `${name}：只复审所选材料域上一轮未通过项，已通过项沿用该域上一轮结果。`
  return `${name}：重跑所选材料域的一次完整审核，结果另存为该域的新轮次。`
})

// 选中同名系统后，本次实际就是「已有系统的完整审核」。
const effectiveMode = computed(() => (selectedCandidate.value ? 'full' : props.mode))

// 该系统已登记的材料域（域只增不换），用来对照上面选中的类别。
const registeredDomains = computed(() => {
  const domains = targetSystem.value?.review_domains
  return Array.isArray(domains) && domains.length ? domains.map(domainCategoryLabel).join('、') : '暂无'
})

// 该材料域是否已有轮次：由后端给的域→最新轮次映射判断，也是提交时取基准的依据。
function domainHasRuns(value) {
  return Boolean(targetSystem.value?.latest_runs_by_domain?.[value])
}

// 系统当前登记的具体材料域；切换的源域只能从这里选，不能是「全部域」。
const registeredDomainValues = computed(() => {
  const domains = targetSystem.value?.review_domains
  return Array.isArray(domains) ? domains.filter((value) => value && value !== 'all') : []
})

const domainExists = computed(() => Boolean(domain.value && domainHasRuns(domain.value)))

const switchSourceOptions = computed(() => registeredDomainValues.value.filter((value) => value !== domain.value && domainHasRuns(value)))

// 目标域必须尚不存在，且系统里至少还有一个可替换的源域。
const canSwitch = computed(() => effectiveMode.value === 'full'
  && Boolean(targetSystem.value)
  && Boolean(domain.value)
  && !domainExists.value
  && switchSourceOptions.value.length > 0)

const showMaterialAction = computed(() => effectiveMode.value === 'full'
  && Boolean(targetSystem.value)
  && Boolean(domain.value)
  && !domainExists.value)

const isSwitch = computed(() => materialAction.value === 'switch_domain')
const switchReady = computed(() => !isSwitch.value
  || (Boolean(sourceDomain.value) && switchAcknowledged.value))

// 同名候选行的副标题：域与类型用集合字段展示，多域时补上材料域个数。
function candidateSubtitle(candidate) {
  const count = Array.isArray(candidate.review_domains) ? candidate.review_domains.length : 0
  const domains = count > 1 ? ` · ${count} 个材料域` : ''
  return `${domainLabel(candidate)}${domains} · 最新第 ${candidate.latest_run_no || 0} 轮`
}

// 复审必须有基准，所以没有轮次的域不能选。
function domainSelectable(value) {
  return effectiveMode.value !== 'recheck' || domainHasRuns(value)
}

function domainAction(value) {
  if (!targetSystem.value) return ''
  if (effectiveMode.value === 'recheck') return domainHasRuns(value) ? '可复审' : '无轮次，不可复审'
  if (domainHasRuns(value)) return '更新已有域'
  return registeredDomainValues.value.some((item) => item !== value) ? '可新增或切换' : '新增材料域'
}

function domainActionClass(value) {
  if (!domainSelectable(value)) return 'border-slate-200 bg-slate-50 text-slate-400'
  return domainHasRuns(value)
    ? 'border-slate-200 bg-slate-50 text-slate-500'
    : 'border-sky-200/70 bg-sky-50 text-sky-700'
}

const submitLabel = computed(() => {
  const mode = effectiveMode.value
  if (mode === 'recheck') {
    return domain.value ? `开始复审 ${domainCategoryLabel(domain.value)}` : '开始复审'
  }
  if (isSwitch.value) {
    return sourceDomain.value
      ? `切换 ${domainCategoryLabel(sourceDomain.value)} → ${domainCategoryLabel(domain.value)} 并上传`
      : '切换域并上传'
  }
  if (mode === 'full' && domain.value) {
    return domainHasRuns(domain.value)
      ? `更新 ${domainCategoryLabel(domain.value)}（重新完整审核）`
      : `新增 ${domainCategoryLabel(domain.value)} 材料`
  }
  return { new: '开始完整审核', full: '重新完整审核', recheck: '开始复审' }[mode] || '提交'
})

const domainHint = computed(() => {
  const option = domainOptions.find((item) => item.value === domain.value)
  if (!option) return '请选择材料对应的审核域；选错会被判定为材料类型不匹配，不会生成新的审核轮次。'
  if (effectiveMode.value === 'recheck') {
    return domainHasRuns(domain.value)
      ? `只复审 ${domainCategoryLabel(domain.value)} 上一轮未通过项，已通过项沿用该域上一轮结果；其他材料域的历史不受影响。`
      : `该系统还没有 ${domainCategoryLabel(domain.value)} 的审核轮次，无法复审；请先上传该类别完整材料执行一次完整审核。`
  }
  if (targetSystem.value && domain.value) {
    if (domainHasRuns(domain.value)) {
      return `本次为 ${domainCategoryLabel(domain.value)} 的更新：需上传该材料域的完整材料，报告保存后追加为该域新的轮次，其他材料域的历史不受影响。目标域已有审核历史，只能更新，不能切换；如需替换现有域，请选择一个还不存在的目标域。${option.hint}`
    }
    if (canSwitch.value) {
      return `${domainCategoryLabel(domain.value)} 目前没有审核历史：可以保留现有材料域并新增，也可以选择一个现有域切换为 ${domainCategoryLabel(domain.value)}。切换会删除被替换源域的历史，其他域不受影响。${option.hint}`
    }
    return `本次为新增材料域：${domainCategoryLabel(domain.value)} 目前没有审核历史，需上传该类别完整材料；报告保存后该系统同时拥有多个材料域。${option.hint}`
  }
  return option.hint
})

watch(
  () => props.modelValue,
  (open) => {
    if (!open) {
      nameVersion += 1
      clearTimeout(nameTimer)
      nameController?.abort()
      checkingName.value = false
      return
    }
    if (!props.loading && !props.confirmation) resetForm()
  },
)

function prefersReducedMotion() {
  return Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches)
}

watch(() => props.confirmation, async (value, previous) => {
  const entered = value?.id && value.id !== previous?.id
  if (entered && value.restored) resetForm()
  if (!value && previous) {
    file.value = null
    if (input.value) input.value.value = ''
    syncMaterialAction()
    if (props.mode === 'new' && systemName.value.trim()) checkName()
  }
  if (entered) {
    await nextTick()
    confirmationRef.value?.scrollIntoView({ block: 'start', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
  }
})

// 确认/取消失败时把原因带回视野：按钮只会短暂变成处理中，错误提示留在决定卡里。
watch(() => props.confirmation?.error, async (error, previous) => {
  if (!error || error === previous) return
  await nextTick()
  confirmationErrorRef.value?.scrollIntoView({ block: 'nearest', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
})

function resetForm() {
  file.value = null
  localError.value = ''
  dragActive.value = false
  contacts.value = props.mode === 'new' ? [blankContact()] : []
  const unchangedName = systemName.value === props.initialSystemName
  systemName.value = props.initialSystemName
  candidates.value = []
  selectedCandidate.value = null
  nameError.value = ''
  materialAction.value = ''
  sourceDomain.value = ''
  switchAcknowledged.value = false
  const preferred = reviewDomainOf(props.initialDomain || (props.mode !== 'new' ? props.system?.review_domain || props.system?.domain : ''))
  domain.value = preferred
  if (!props.confirmation && props.mode === 'recheck' && !domainHasRuns(preferred)) {
    domain.value = domainOptions.find((option) => domainHasRuns(option.value))?.value || ''
  }
  applyInitialAction()
  syncMaterialAction()
  if (unchangedName && !props.confirmation && props.mode === 'new' && systemName.value.trim()) checkName()
}

watch(systemName, () => {
  selectedCandidate.value = null
  candidates.value = []
  nameError.value = ''
  nameVersion += 1
  clearTimeout(nameTimer)
  nameController?.abort()
  checkingName.value = false
  if (!props.confirmation && props.mode === 'new' && systemName.value.trim()) {
    checkingName.value = true
    nameTimer = setTimeout(checkName, 350)
  }
})

// 选中的目标域或归入的系统变化后，重新判断本次是更新、新增还是切换。
watch([domain, targetSystem, effectiveMode], () => {
  if (props.loading) return
  syncMaterialAction()
})

async function checkName() {
  clearTimeout(nameTimer)
  nameController?.abort()
  const version = ++nameVersion
  const name = systemName.value.trim()
  if (!name || !props.modelValue) return false
  const controller = new AbortController()
  nameController = controller
  checkingName.value = true
  nameError.value = ''
  try {
    const result = await fetchSystemNameConflicts(name, controller.signal)
    if (version !== nameVersion) return false
    candidates.value = result.items || []
    selectedCandidate.value = candidates.value.find((item) => item.id === selectedCandidate.value?.id) || null
    return true
  } catch (error) {
    if (version === nameVersion && !controller.signal.aborted) nameError.value = readError(error, '同名系统查询失败，请重试。')
    return false
  } finally {
    if (version === nameVersion) checkingName.value = false
  }
}

onBeforeUnmount(() => {
  clearTimeout(nameTimer)
  nameController?.abort()
})

// 服务端单包上限（backend/config.py 的 REVIEW_MAX_UPLOAD_BYTES 默认值）。
const MAX_UPLOAD_BYTES = 200 * 1024 * 1024

function blankContact() {
  return { name: '', email: '', role: '', phone: '', enabled: true }
}

// 再点一次已选中的同名系统即取消选择，回到「新建」分支，避免选中后无法反悔。
function toggleCandidate(candidate) {
  selectedCandidate.value = selectedCandidate.value?.id === candidate.id ? null : candidate
}

function setMaterialAction(value) {
  if (value === 'switch_domain' && !canSwitch.value) return
  materialAction.value = value
  if (value !== 'switch_domain') {
    sourceDomain.value = ''
    switchAcknowledged.value = false
  }
}

function chooseSource(value) {
  if (!switchSourceOptions.value.includes(value)) return
  sourceDomain.value = value
}

// 目标域或目标系统变化后，把操作意图收敛到当前允许的选项：
// 已有域只能更新；不存在的域默认新增，只有显式选择且仍有可替换源域时才保留切换。
function syncMaterialAction() {
  if (effectiveMode.value !== 'full' || !targetSystem.value || !domain.value) {
    materialAction.value = ''
    sourceDomain.value = ''
    switchAcknowledged.value = false
    return
  }
  if (domainHasRuns(domain.value)) {
    materialAction.value = 'update_domain'
    sourceDomain.value = ''
    switchAcknowledged.value = false
    return
  }
  if (materialAction.value !== 'switch_domain') materialAction.value = 'add_domain'
  if (materialAction.value === 'switch_domain' && !canSwitch.value) {
    materialAction.value = 'add_domain'
    switchAcknowledged.value = false
  }
  if (materialAction.value !== 'switch_domain') {
    sourceDomain.value = ''
    switchAcknowledged.value = false
  } else if (sourceDomain.value && !switchSourceOptions.value.includes(sourceDomain.value)) {
    sourceDomain.value = ''
    switchAcknowledged.value = false
  }
}

// 恢复上次上传或失败任务时带回原来的意图；目标域已变化就退回安全默认值。
function applyInitialAction() {
  if (effectiveMode.value !== 'full' || !targetSystem.value || !domain.value) return
  if (props.initialDomainAction === 'switch_domain' && !domainHasRuns(domain.value)) {
    materialAction.value = 'switch_domain'
    if (props.initialSourceDomain && switchSourceOptions.value.includes(props.initialSourceDomain)) {
      sourceDomain.value = props.initialSourceDomain
    }
  } else if (props.initialDomainAction === 'add_domain' && !domainHasRuns(domain.value)) {
    materialAction.value = 'add_domain'
  } else if (props.initialDomainAction === 'update_domain' && domainHasRuns(domain.value)) {
    materialAction.value = 'update_domain'
  }
}

function accept(value) {
  if (formLocked.value) return
  localError.value = ''
  if (!value) return
  if (!value.name.toLowerCase().endsWith('.zip')) {
    localError.value = '仅支持 .zip 格式的压缩包。'
    file.value = null
    return
  }
  if (value.size <= 0) {
    localError.value = '文件为空，请重新选择。'
    file.value = null
    return
  }
  // 与后端 config.py 的 REVIEW_MAX_UPLOAD_BYTES 默认值一致（200 MiB）：
  // 超限直接拦下，省掉一次 200 MiB 白传和 413；服务端仍会强制校验。
  if (value.size > MAX_UPLOAD_BYTES) {
    localError.value = `压缩包 ${formatSize(value.size)} 超过 200 MiB 上限，请拆分或压缩后重新选择。`
    file.value = null
    return
  }
  file.value = value
}

function onPick(event) {
  accept(event.target.files?.[0])
}

function onDrop(event) {
  dragActive.value = false
  accept(event.dataTransfer.files?.[0])
}

async function submit() {
  if (!file.value || formLocked.value) return
  localError.value = ''
  if (props.mode === 'new') {
    if (!systemName.value.trim()) {
      localError.value = '请填写系统名称。'
      return
    }
    const selectedId = selectedCandidate.value?.id
    if (!await checkName()) return
    if (selectedId && !selectedCandidate.value) {
      localError.value = '已有系统的名称或状态已更新，请重新确认目标系统。'
      return
    }
    if (candidates.value.length && !selectedCandidate.value) {
      localError.value = '请选择归入已有系统，或修改名称后新建。'
      return
    }
  }
  if (!domain.value) {
    localError.value = '请选择材料对应的审核类别。'
    return
  }
  if (effectiveMode.value === 'recheck' && !domainHasRuns(domain.value)) {
    localError.value = `该系统还没有 ${domainCategoryLabel(domain.value)} 的审核轮次，无法复审，请先执行一次完整审核。`
    return
  }
  // 只有已有系统的完整审核需要显式操作意图：更新、新增，或切换并替换源域。
  let domainAction = ''
  let submittedSourceDomain = ''
  if (effectiveMode.value === 'full' && targetSystem.value) {
    if (domainHasRuns(domain.value)) {
      domainAction = 'update_domain'
    } else if (canSwitch.value && materialAction.value === 'switch_domain') {
      if (!sourceDomain.value) {
        localError.value = '请选择被替换的源域。'
        return
      }
      if (sourceDomain.value === domain.value || !switchSourceOptions.value.includes(sourceDomain.value)) {
        localError.value = '源域已变化，请重新选择被替换的源域。'
        return
      }
      if (!switchAcknowledged.value) {
        localError.value = '请先确认已了解切换会删除源域历史。'
        return
      }
      domainAction = 'switch_domain'
      submittedSourceDomain = sourceDomain.value
    } else {
      domainAction = 'add_domain'
    }
  }
  let contactPayload = []
  if (props.mode === 'new' && !selectedCandidate.value) {
    const result = contactsRef.value?.validate()
    if (result && !result.ok) {
      localError.value = result.message
      return
    }
    contactPayload = result?.contacts || []
    contacts.value = contactPayload
  }
  emit('submit-file', {
    file: file.value,
    mode: effectiveMode.value,
    system: targetSystem.value,
    systemName: props.mode === 'new' && !selectedCandidate.value ? systemName.value.trim() : '',
    contacts: contactPayload,
    // 复审也带上域：提交时会用该域的最新轮次做基准，两者必然一致。
    domain: domain.value,
    domainAction,
    sourceDomain: submittedSourceDomain,
  })
}

function closeModal() {
  emit('update:modelValue', false)
}

function formatBytes(value) {
  return Number(value) > 0 ? formatSize(value) : '0 B'
}
</script>
