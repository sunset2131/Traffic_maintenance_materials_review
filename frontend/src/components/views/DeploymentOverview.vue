<template>
  <div class="space-y-3.5">
    <!-- 部署形态：由后端顶层 deployment_mode 自动识别，缺失时保持旧接口说明 -->
    <section class="deployment-card" aria-labelledby="settings-deployment-mode-title">
      <header class="deployment-card__head">
        <div class="flex min-w-0 items-start gap-3">
          <div class="deployment-card__icon">
            <ServerCog :size="16" />
          </div>
          <div class="min-w-0">
            <h2 id="settings-deployment-mode-title" class="text-[16px] font-bold leading-snug tracking-[-0.01em] text-[#0f172a]">
              {{ mode ? '部署方式' : '部署与生效方式' }}
            </h2>
            <p class="mt-0.5 text-[12px] leading-relaxed text-[#64748b]">
              {{ mode ? '后端标识当前部署形态，决定哪些参数由容器或镜像维护。' : '后端未返回部署标识，按旧接口展示可编辑字段。' }}
            </p>
          </div>
        </div>
        <span
          class="deployment-pill"
          :class="mode ? 'deployment-pill--mode' : 'deployment-pill--muted'"
        >
          {{ modeLabel || '未标识部署方式' }}
        </span>
      </header>

      <div class="space-y-2 text-[12.5px] leading-relaxed text-[#475569]">
        <template v-if="mode === 'compose'">
          <p>
            使用项目自带的 Compose 编排后端、前端与文档服务。网页只写入后端容器的
            <code class="deployment-code">/app/settings/.env</code>，未被容器环境变量覆盖的后端参数在重启后生效；
            容器注入的字段为只读，构建开关需要重新构建镜像。
          </p>
          <p>
            切换数据库或目录前先完成迁移和挂载；回滚时先停服，再从
            <code class="deployment-code">.env.settings-backup</code> 恢复配置。
          </p>
        </template>
        <template v-else-if="mode === 'container'">
          <p>
            后端运行在容器中。网页可编辑的部署参数会写入后端配置文件，请确认该文件已持久化。
            容器启动时注入的字段为只读，修改启动参数后需重新创建容器。
          </p>
          <p>
            切换数据库或目录前先完成迁移和挂载；回滚时先停服，再从
            <code class="deployment-code">.env.settings-backup</code> 恢复配置。
          </p>
        </template>
        <template v-else-if="mode === 'native'">
          <p>
            当前为原生进程部署，网页将部署参数写入
            <code class="deployment-code">.env</code>。系统环境变量优先，其他参数在重启对应服务后生效。
            构建开关需要重新构建前端。
          </p>
          <p>
            切换数据库或目录前先完成迁移；回滚时先停服，再从
            <code class="deployment-code">.env.settings-backup</code> 恢复配置。
          </p>
        </template>
        <p v-else class="deployment-legacy-note">
          使用项目自带的 Compose 时，这里只写入后端容器的
          <code class="deployment-code">/app/settings/.env</code>。
          未被环境变量覆盖的后端参数在重启后生效。前端监听、代理及环境变量请在部署端修改并重建对应容器，构建开关需重新构建镜像。
          切换数据库或目录前请先完成迁移和挂载。回滚时先停服，再从
          <code class="deployment-code">.env.settings-backup</code> 恢复配置。
        </p>
      </div>
    </section>

    <!-- 容器托管参数：只读、不计入草稿与待生效，修改方式按维护位置分组说明 -->
    <section
      v-if="fields.length"
      class="deployment-card"
      aria-labelledby="settings-managed-title"
    >
      <header class="deployment-card__head">
        <div class="flex min-w-0 items-start gap-3">
          <div class="deployment-card__icon">
            <Boxes :size="16" />
          </div>
          <div class="min-w-0">
            <h2 id="settings-managed-title" class="text-[16px] font-bold leading-snug tracking-[-0.01em] text-[#0f172a]">
              容器托管参数
            </h2>
            <p class="mt-0.5 text-[12px] leading-relaxed text-[#64748b]">
              这些参数只能在部署端修改。请根据每组说明更新对应容器或镜像。
            </p>
          </div>
        </div>
        <span class="deployment-pill deployment-pill--muted">{{ fields.length }} 项只读</span>
      </header>

      <div
        v-for="managed in managedGroups"
        :key="managed.key || 'other'"
        class="deployment-managed-group"
        :data-managed-by="managed.key || 'other'"
      >
        <div class="flex min-w-0 flex-wrap items-center gap-1.5">
          <component :is="managed.icon" :size="14" class="shrink-0 text-slate-500" />
          <h3 class="text-[13.5px] font-semibold text-[#334155]">{{ managed.label }}</h3>
          <span class="deployment-count">{{ managed.fields.length }}</span>
        </div>
        <p class="mt-1 text-[12px] leading-relaxed text-[#64748b]">{{ managed.description }}</p>
        <div class="mt-2.5 grid grid-cols-1 gap-2.5 md:grid-cols-2">
          <SettingsManagedField
            v-for="field in managed.fields"
            :key="field.key"
            :field="field"
          />
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Boxes, Container, Hammer, Monitor, ServerCog } from 'lucide-vue-next'
import SettingsManagedField from './SettingsManagedField.vue'
import {
  SETTINGS_DEPLOYMENT_MODES, settingsFieldManagedBy,
  settingsManagedByLabel,
} from '../../composables/useSettings'

const props = defineProps({
  mode: { type: String, default: '' },
  fields: { type: Array, default: () => [] },
})

const MANAGED_ORDER = ['environment', 'frontend', 'build', '']
const MANAGED_ICONS = { environment: Container, frontend: Monitor, build: Hammer }

const modeLabel = computed(() => SETTINGS_DEPLOYMENT_MODES[props.mode]?.label || '')

const managedGroups = computed(() => {
  const buckets = new Map(MANAGED_ORDER.map((key) => [key, []]))
  for (const field of props.fields) {
    const key = settingsFieldManagedBy(field)
    if (!buckets.has(key)) buckets.set(key, [])
    buckets.get(key).push(field)
  }
  return [...buckets.entries()]
    .filter(([, fields]) => fields.length > 0)
    .map(([key, fields]) => ({
      key,
      fields,
      label: key ? settingsManagedByLabel(key) : '部署托管',
      icon: MANAGED_ICONS[key] || Boxes,
      description: managedDescription(key),
    }))
})

function managedDescription(key) {
  if (key === 'environment') {
    if (props.mode === 'compose') {
      return '由 Compose 在启动时注入。修改部署使用的 --env-file（如 review.env）或编排文件后，重新创建后端容器。'
    }
    if (props.mode === 'native') {
      return '由后端进程的环境变量注入。修改启动脚本或系统环境变量后重启后端，页面不会写入这些值。'
    }
    return '由容器启动时的环境变量注入。修改编排或启动参数后重建对应容器，页面不会写入这些值。'
  }
  if (key === 'frontend') {
    return '前端容器不读取后端设置卷，本页也不展示默认值。请在前端容器或其编排中查看和修改，改后重建前端容器。'
  }
  if (key === 'build') {
    return '此处显示后端镜像中的构建记录，无法确认时显示未知。修改构建参数后，请同步重建并更新前后端镜像。'
  }
  return '由部署端维护，页面只读。修改后按实际部署方式重建或重启对应环境。'
}
</script>

<style scoped>
.deployment-card {
  min-width: 0;
  border-radius: 16px;
  padding: 18px 20px;
  background: rgba(255, 255, 255, 0.78);
  border: 1px solid rgba(226, 232, 240, 0.85);
}

.deployment-card__head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 13px;
  margin-bottom: 15px;
  border-bottom: 1px solid rgba(241, 245, 249, 0.95);
}

.deployment-card__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex-shrink: 0;
  border-radius: 8px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  color: #2563eb;
}

.deployment-pill {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 9px;
  border-radius: 9999px;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
}

.deployment-pill--mode {
  background: #eff6ff;
  color: #2563eb;
}

.deployment-pill--muted {
  background: #f1f5f9;
  color: #64748b;
}

.deployment-code {
  border-radius: 4px;
  background: #f1f5f9;
  padding: 1px 4px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px;
  color: #334155;
  overflow-wrap: anywhere;
}

.deployment-legacy-note {
  padding: 9px 12px;
  border-radius: 8px;
  border: 1px dashed rgba(226, 232, 240, 0.95);
  background: rgba(248, 250, 252, 0.6);
  font-size: 12px;
  line-height: 1.55;
  color: #64748b;
}

.deployment-managed-group {
  min-width: 0;
}

.deployment-managed-group + .deployment-managed-group {
  margin-top: 14px;
  padding-top: 13px;
  border-top: 1px dashed rgba(226, 232, 240, 0.9);
}

.deployment-count {
  display: inline-flex;
  align-items: center;
  height: 18px;
  min-width: 20px;
  justify-content: center;
  padding: 0 6px;
  border-radius: 9999px;
  background: #f1f5f9;
  font-size: 11px;
  font-weight: 600;
  color: #64748b;
}

@media (max-width: 767px) {
  .deployment-card {
    padding: 14px 14px;
  }
}
</style>
