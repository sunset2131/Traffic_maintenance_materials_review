# 资产问答 AI 页面功能开关设计

## 目的与范围

在「系统设置 → 资产问答 AI」中提供一个**即时生效**的功能开关，控制前端页面是否展示「资产检索」（资产检索与有据问答工作台）入口与页面：

- **开启时**：左侧边栏、顶部导航栏正常展示「资产检索」入口，可正常进入并使用资产检索与有据问答工作台。
- **关闭时**：左侧边栏与顶部导航栏立即隐藏「资产检索」入口，禁止导航到该视图；若当前正停留在「资产检索」页，自动切回「概览」。
- **非目标**：不影响系统详情页内的「信息提取」台账；不改造后端 `AssetRuntime` 线程的动态启停机制。

## 方案对比与选型

- **方案 A（已选定）**：在「资产问答 AI · 运行时设置」新增即时生效开关 `ASSET_QA_PAGE_ENABLED`（默认 `true`），保留 `.env` 中需重启的 `ASSET_QA_ENABLED` 负责后端索引引擎。前端实际可见性为 `ASSET_QA_ENABLED && ASSET_QA_PAGE_ENABLED`，保存设置后无需重启后端即可实时显隐。
  - 优点：零停机即时切换、改动收敛、与现有 `runtime_settings` 热更新/审计历史体系完全一致。
  - 权衡：资产问答 AI 分组内存在两个开关（运行时页面显示开关 + `.env` 后端引擎总开关）。
- **方案 B（未采用）**：将 `ASSET_QA_ENABLED` 改造为单一运行时总开关并动态启停 `AssetRuntime` 与专用数据库连接池。改动范围与并发边界风险明显高于当前需求。

## 具体设计

### 1. 后端配置与公开特性接口

- [backend/config.py](file:///d:/All/xinju/AI/1-Regulatory_review/backend/config.py)：新增 `ASSET_QA_PAGE_ENABLED = _bool_from_env("ASSET_QA_PAGE_ENABLED", True)`。
- [backend/services/runtime_settings/catalog.py](file:///d:/All/xinju/AI/1-Regulatory_review/backend/services/runtime_settings/catalog.py)：在 `asset_qa` 运行时分组顶部注册 `("ASSET_QA_PAGE_ENABLED", "页面显示资产检索与问答功能", True)`（`action="live"`），使其显示在「资产问答 AI · 运行时设置」卡片首位并支持页面修改、清除覆盖与修改历史审计。
- [.env.example](file:///d:/All/xinju/AI/1-Regulatory_review/.env.example)：补充 `ASSET_QA_PAGE_ENABLED=true` 说明。
- [backend/main.py](file:///d:/All/xinju/AI/1-Regulatory_review/backend/main.py)：新增只读接口 `GET /api/features`（`Cache-Control: no-store`），返回：
  ```json
  {
    "asset_qa_enabled": true,
    "asset_qa_page_enabled": true,
    "asset_qa_visible": true
  }
  ```
  其中 `asset_qa_visible = bool(ASSET_QA_ENABLED) and bool(setting("ASSET_QA_PAGE_ENABLED"))`。独立于 `/api/settings` 之外，避免普通前端页面初始化受设置端点的访问控制约束。

### 2. 前端显隐控制与实时联动

- [frontend/src/api/index.js](file:///d:/All/xinju/AI/1-Regulatory_review/frontend/src/api/index.js)：新增 `fetchAppFeatures(signal)` 请求 `GET /api/features`。
- [frontend/src/App.vue](file:///d:/All/xinju/AI/1-Regulatory_review/frontend/src/App.vue)：
  - 新增响应式状态 `assetQaVisible`（初始 `false`，首屏与系统列表并行拉取 `/api/features`，避免关闭状态下闪现入口；若接口异常则维持上次已知值）。
  - `navGroups`（左侧边栏）与 `topNavItems`（顶部导航栏，改为 `computed`）仅在 `assetQaVisible` 为 `true` 时包含 `assets`（「资产检索」）。
  - 路由与视图守卫：`navigateTo`、`handleLocationChange`（浏览器前进/后退）以及 `watch(assetQaVisible)` 在开关关闭时阻止进入 `assets` 或将其回退至 `overview`；模板条件改为 `v-else-if="activeNav === 'assets' && assetQaVisible"`。
  - 在 `refreshAll()` 以及收到 `SettingsView` 发出的设置更新事件时同步刷新 `assetQaVisible`。
- [frontend/src/components/views/SettingsView.vue](file:///d:/All/xinju/AI/1-Regulatory_review/frontend/src/components/views/SettingsView.vue)：
  - 当设置保存成功或重载 `.env` 完成后，向父组件发出 `settings-updated` 事件（携带当前 `asset_qa` 开关状态或触发父组件即时刷新），使左侧栏与顶栏入口在点击「保存」的瞬间立即隐藏或恢复。
  - 左侧二级导航 `asset_qa` 的状态绿点同步按 `ASSET_QA_ENABLED && ASSET_QA_PAGE_ENABLED` 计算。

### 3. 验证方式

- 后端单元测试：补充 `ASSET_QA_PAGE_ENABLED` 在 `runtime_settings` 生效及 `GET /api/features` 随开关即时切换的测试，并跑通 `test_runtime_settings.py`。
- 前端构建校验：执行前端生产构建及 `create_frontend_app()` 产物完整性检查。
