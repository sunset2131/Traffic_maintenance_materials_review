# 前端路由化（vue-router）设计与实施计划

日期：2026-10-13

## 目标与边界

为前端引入 `vue-router`，让页面位置进入浏览器历史，使返回/前进按钮、刷新、深链分享正常工作，并把 URL 变成系统、轮次、页签状态的唯一真相来源。

仅改前端结构与 `backend/frontend_server.py` 的静态回落；不改任何 API 契约、审核逻辑、评分标准、报告格式与数据库结构；不改后端业务代码。不改视觉设计，页签切换动画与卡片骨架等既有表现必须保持不变。路由采用 HTML5 history 模式；其发布必须与后端 SPA 回落、依赖锁文件及 localinstall 离线依赖更新作为一个完整变更验证，不能只部署前端源码。

## 现状与问题

- `frontend/src/main.js` 只有 `createApp(App).mount('#app')`，无路由。
- 全前端没有任何 `pushState` / `popstate` / `location.hash` 调用，**整个应用只占一个历史条目**。因此刷新会回到首页状态，而返回按钮直接退出应用（回到新标签页）。系统详情页点返回，本应回到系统登记簿，现在退出应用。
- 全部导航状态是内存 ref：`activeNav`、`activeTab`（`App.vue:337`、`App.vue:338`），以及 `useSystems()` 内的 `systemId` / `runId`（`composables/useSystems.js:17`、`:18`）。
- `App.vue` 单文件约 660 行，同时承担外壳、6 个顶层视图的 `v-if` 链（`App.vue:39`–`:104`）、系统详情子树（`App.vue:107`–`:217`）、3 个浮层（`App.vue:224`–`:244`）与全局 Toast。
- 系统详情内的页签是 `v-if` 链加 `<Transition :key="activeTab">`（`App.vue:177`），外层 `.card`（`App.vue:144`）同时包住页签栏与内容区。
- `backend/frontend_server.py:88` 用 `FrontendFiles(directory=dist_dir, html=True)` 挂载产物；Starlette 的 `html=True` 只在目录内查找 `404.html`，**不会回落到 `index.html`**。Vite dev server 自带 SPA 回落，所以该问题只在打包版暴露。

## 路由表

```
/                      → 重定向 /overview
/overview              概览            meta.nav = overview     meta.title = 概览
/systems               系统登记簿      meta.nav = systems      meta.title = 系统登记簿
/milestones            交维总进度      meta.nav = milestones   meta.title = 交维总进度
/tasks                 审核任务        meta.nav = tasks        meta.title = 审核任务
/contacts-book         负责人列表      meta.nav = contacts_book
/systems/:id           → 重定向 /systems/:id/report
/systems/:id/:tab      meta.nav = system
                       tab ∈ report | extracted | monitor | rectification | contacts | progress
                       查询参数 run=<runId>，缺省表示最新轮
/:pathMatch(.*)*       → 重定向 /overview
```

系统详情路由的 `tab` 使用显式枚举校验；非法 `tab` 以 `replace` 规范到相同系统的 `report` 页，不让非法地址留在历史记录中。`?run` 不参与路径匹配，仅作为查询参数。未知路径回到 `/overview`；系统 ID 是否有效须在系统登记簿加载成功后验证，不能仅凭 API 请求失败就认定系统不存在。

## 文件结构

| 文件 | 动作 | 说明 |
| --- | --- | --- |
| `frontend/package.json`、`frontend/package-lock.json` | 改 | 新增并锁定依赖 `vue-router@^4` |
| `frontend/src/main.js` | 改 | 挂载前 `app.use(router)` |
| `frontend/src/router/index.js` | 新增 | 全部路由定义、滚动与标题钩子 |
| `frontend/src/App.vue` | 改 | 瘦身为外壳：`SideNav` + `TopBar` + `<RouterView>` + 浮层 + Toast，目标约 150 行 |
| `frontend/src/pages/OverviewPage.vue` | 新增 | 搬 `App.vue:39`–`:58` |
| `frontend/src/pages/SystemsPage.vue` | 新增 | 搬 `App.vue:61`–`:73` |
| `frontend/src/pages/MilestonesPage.vue` | 新增 | 搬 `App.vue:76`–`:81` |
| `frontend/src/pages/TasksPage.vue` | 新增 | 搬 `App.vue:84`–`:97` |
| `frontend/src/pages/ContactsBookPage.vue` | 新增 | 搬 `App.vue:100`–`:104` |
| `frontend/src/pages/system/SystemLayout.vue` | 新增 | 搬 `App.vue:107`–`:210` 中除页签内容外的全部（`SystemHeader`、人工确认卡、`RoundStrip`、页签栏、`ReportMenu`、错误条、加载骨架、内层 `<RouterView>`） |
| `frontend/src/pages/system/ReportPage.vue` | 新增 | 搬 `App.vue:179`–`:186` |
| `frontend/src/pages/system/ExtractedPage.vue` | 新增 | 搬 `App.vue:187`–`:192` |
| `frontend/src/pages/system/MonitorPage.vue` | 新增 | 搬 `App.vue:193` |
| `frontend/src/pages/system/RectificationPage.vue` | 新增 | 搬 `App.vue:194` |
| `frontend/src/pages/system/ContactsPage.vue` | 新增 | 搬 `App.vue:195`–`:200` |
| `frontend/src/pages/system/ProgressPage.vue` | 新增 | 搬 `App.vue:201`–`:206` |
| `frontend/src/composables/useSystems.js` | 改 | 提升为模块级单例 |
| `frontend/src/composables/useRouteSync.js` | 新增 | 路由状态初始化及 URL → 选中状态同步；导航事件只通过 router 改 URL |
| `backend/frontend_server.py` | 改 | `index.html` 回落 |
| `localinstall/manifests/package.json`、`localinstall/manifests/package-lock.json`、离线 npm 缓存 | 改 | 同步 vue-router 依赖，使 localinstall 可在无网络环境重建前端 |

## 数据层提升

`useSystems()` 目前是普通工厂函数，`App.vue:314` 只调用一次，因此全站共用一份 `systemId` / `runId`。路由组件若各自调用，会得到互不相干的第二份状态。这是路由化的前置条件。

处理方式：把 `systems`、`runs`、`report`、`systemId`、`runId`、各 loading/error ref 以及 `reportRequest` 计数器挪到 `useSystems.js` 模块顶层，函数体只负责返回它们。ESM 模块本身是单例，各页面直接 `useSystems()` 即可共享同一份数据，对外 API 签名完全不变，改动约 10 行，且不影响现有调用方。

不引入 pinia：当前只有一个领域 store，模块级单例已足够，多一个依赖不划算。

## 状态与 URL 同步

URL 是 `systemId` / `runId` / `activeTab` / `activeNav` 的唯一导航真相来源；内存 ref 退化为 URL 的投影，只由 `useRouteSync` 写入，点击处理函数不再直接改这些状态，一律通过 router 导航。业务数据（系统、轮次及报告）仍由 `useSystems()` 管理，不把服务端数据本身塞进 URL。

`useRouteSync` 在 `App.vue` 中调用一次，按“先登记簿、再系统轮次、最后轮次参数”的顺序完成初始解析。系统登记簿加载状态必须区分成功、空列表和失败。监听 `[route.name, route.params.id, route.params.tab, route.query.run]`，行为：

- `activeNav` = `route.meta.nav`；系统详情页映射为 `system`。应用等待路由就绪及初始导航解析后才挂载，避免首屏短暂显示默认导航后跳转。
- `route.meta.nav === 'system'` 时：校验 ID 格式；在系统列表成功加载后确认系统存在，再调用 `selectSystem(id)`。列表加载失败时保留 URL、显示可重试错误；系统列表成功但 ID 不存在时，以 `replace` 回到 `/systems` 并提示系统不存在。HTTP 错误、超时等不得与“系统不存在”混为一谈。
- 先等待目标系统的轮次列表加载，再解析 `?run`。参数必须是有效正整数且属于当前系统的轮次；有效时调用 `selectRun(run)`。无 `run` 时选择最新轮次作为默认值。无效/已删除/属于其他系统的轮次以 `replace` 删除 `run` 参数并使用最新轮次；如果系统没有轮次则保持无选中轮次。
- 默认最新轮次不写入 `?run`，保持 `/systems/:id/:tab` 简洁；仅显式选择非最新轮次时写入 `?run=<id>`。从非最新轮次切换回最新轮次时删除该参数。
- 对同一系统的轮次列表刷新不得自行覆盖 URL 中有效的轮次选择；系统/轮次数据的异步加载须使用请求序号或取消机制，过期响应不得覆盖当前选择。快速切换系统时仅最后一次导航对应的结果生效。
- 非法 `tab` 由路由守卫以 `replace` 规范到 `report`，避免页面组件再维护一套 tab 回退状态。
- 同步过程需防重入：每次 `replace` 前先比较目标路径和当前路径；对异步同步流程记录导航令牌，旧流程返回时不得再改状态或导航。
- 保留 `useSystems.js:55` / `:79` 的等值短路与 `:82` 的 `keepPrevious` 优化——URL 驱动的重复调用靠短路挡掉，同一系统内换轮次仍然保留上一份报告、不闪骨架屏。

失效系统 ID（`/systems/99999/report`）在系统列表成功加载后确认不存在，提示并 `router.replace('/systems')`，不停留在空详情页。系统列表或系统详情请求失败时则保留深链并呈现错误/重试状态，不执行错误的“不存在”回退。

点击处理函数改造：

| 位置 | 现在 | 改为 |
| --- | --- | --- |
| `App.vue:410` `handleNav` | 改 `activeNav`，`system` 时强制 `activeTab='report'` | 按 `key` 查 `navGroups` / `topNavItems` 上新增的 `to` 字段 `router.push`；`system` 跳 `/systems/:id/report`，无选中系统则跳 `/systems` |
| `App.vue:419` `openSystem` | 改状态 + `selectSystem` | `router.push({ name: 'system', params: { id }, params 的 tab 用 report })`，数据由同步逻辑加载 |
| `App.vue:425` `openTab` | 改 `activeTab` | `router.push` 到 `/systems/:id/:tab`，保留当前 `?run` |
| `App.vue:431` `openMilestoneRun` | 三连改状态 + `await selectRun` | 一次 `router.push({ name: 'system', params: { id, tab: 'report' }, query: { run } })` |
| `App.vue:141` `RoundStrip @select` | `selectRun` | `router.push({ query: { run: id } })` |
| `App.vue:115` `SystemHeader @back` | `handleNav('systems')` | `router.push('/systems')` |
| `App.vue:400` `topNav` | `system → systems` 映射 | 保留（`SideNav` / `TopBar` 高亮仍需该映射） |
| `App.vue:633` `watch(systemId)` | 换系统回报告页、清浮层 | 迁入 `SystemLayout`：系统 id 变化时清 `evidenceItem`、取消人工确认。回报告页由路由本身保证，不再需要手动置 `activeTab` |

## 组件拆分细则

- 页签栏（`App.vue:146`–`:161`）、`ReportMenu`、错误条、加载骨架、外层 `.card` 全部留在 `SystemLayout`，内层 `<RouterView>` 只替换 `App.vue:179`–`:206` 的内容区。**页签栏不能跟着 `<RouterView>` 重挂载**，否则切页签会把整条页签栏一起重放动画。
- 页签切换动画：`SystemLayout` 内用 `<RouterView v-slot="{ Component, route }"><Transition name="fade-up" mode="out-in"><component :is="Component" :key="route.path" /></Transition></RouterView>`，保留现有 `fade-up` 与 `reportLoading && 'opacity-60 transition-opacity'` 的表现。
- 顶层页面切换动画：`App.vue` 的 `<RouterView>` 外层保留 `<Transition :name="transitionName" mode="out-in">`。`transitionName`（`App.vue:401`）的启发式可先原样保留，后续可选改为在 `router.afterEach` 比较 `history.state.position` 判断前进/后退方向。
- 子页面通过 `useSystems()` 直接取数据（单例已保证共享），不再由 `SystemLayout` 逐层传 `report` / `runId` / `runs`；`SystemLayout` 自身只需 `selectedSystem`、`runs`、`report`、`reportLoading` 与 `rectificationCount`。
- `rectificationCount`（`App.vue:403`）、`showToast`、`refreshAll`、`saveAlias`、`downloadReport`、`handleTaskTerminal`、`viewTaskReport`、`resubmitTask` 等跨页面逻辑：仅外壳与全局事件需要的留在 `App.vue`，其余就近下沉到对应页面。`handleUpload` 与投递浮层仍由 `App.vue` 持有（`TopBar` 与多个页面都会触发）。

## 浮层与历史

`uploadOpen`（投递）、`evidenceItem`（证据抽屉）、`fieldsItem`（字段弹窗）、`forcePassConfirming`（人工确认）保持为 ref，不建路由。若要「返回先关浮层」，在打开时用 `history.pushState` 追加一条浅历史，在 `popstate` 中关闭；此项独立于路由迁移，可作为第二阶段的可选增强，不阻塞主线。

## 后端 SPA 回落

`backend/frontend_server.py` 的 `FrontendFiles.get_response` 捕获父类的 `StarletteHTTPException` 404 后才尝试 SPA 回落。仅当请求为 GET/HEAD、`Accept` 含 `text/html`、路径不以 `/assets/` 开头且最后一段没有文件扩展名时返回 `index.html`；其他方法和请求原样返回 404。这样缺失的 JS/CSS/图片仍可暴露为真实 404。`index.html` 已有的 `Cache-Control: no-store` 逻辑不变；`/api/*` 在更早的路由中已被代理，不受影响。测试需覆盖静态命中、SPA 深链、缺失静态资源、非 HTML 请求及 API 代理。

## 实施阶段

采用同一功能分支内分层实施、整体验收发布。临时 hash 模式不会交付或作为正式部署阶段：它不能提前验证最终 HTML5 路径和服务器回落，且会制造额外 URL 迁移与部署状态。

1. 依赖与骨架：安装并锁定 `vue-router`；建 `router/index.js`（HTML5 history 模式）；`App.vue` 拆出 5 个顶层页面，保留外壳与浮层。
2. 系统详情子树：新增 `SystemLayout` 与 6 个页签页面，接上 `:id` / `:tab` / `?run`，核对切页签动画未变。
3. 数据层与同步：`useSystems` 提为单例，新增 `useRouteSync`，改造所有点击处理函数，实现 URL 初始化、`?run` 规范化、错误分类和异步请求竞态保护。
4. 浮层历史（可选）。
5. 后端与离线部署：加入限定条件的 `index.html` 回落；更新前端和 localinstall 的 package manifest、lockfile 与离线 npm 缓存，确认项目启动脚本可离线构建。
6. 整体验收：执行路由、错误路径、静态资源和构建版深链测试；路由懒加载与 `meta.title` 更新在不扩大风险的前提下完成。部署说明明确更新时需同步前后端构建产物/代码及 localinstall 依赖包，不得只覆盖 `frontend/src`。

## 验收与回归

手工验收清单：

- 概览 → 系统登记簿 → 系统详情 → 切页签 → 切轮次，逐步返回，每一步回到上一层，而不是退出应用。
- 在 `/systems/:id/report` 刷新，仍停在该系统该页签该轮次。
- 复制地址给未登录过的浏览器窗口打开，能直达对应系统、轮次与页签。
- 手改 URL 里的系统 id、轮次 id、页签值为非法值，均回落到合理位置并给出提示，不出现空白页或报错卡死。
- 模拟系统登记簿 API 失败时，深链保留并显示可重试错误；登记簿成功但系统不存在时才回登记簿。
- 轮次参数缺失、非数字、已删除、属于其他系统、最新轮次及无轮次系统，URL 与选中状态均按规则规范；默认最新轮次 URL 不含 `run`。
- 快速连续切换两个系统，确认较早请求不会覆盖最终系统、轮次或报告。
- 浏览器前进/后退覆盖顶层页面、系统、页签及轮次；导航状态与地址栏一致。
- 概览与系统详情之间来回切换，页签切换动画、加载骨架、报告编辑中不闪屏等既有表现不变。
- 同一系统内切轮次仍保留上一份报告（`keepPrevious` 未失效）。
- 交维总进度里点击里程碑事件，正确落到对应系统与轮次。
- dev（Vite）与打包版（`frontend_server`）两种运行方式都验证刷新与深链。
- 打包版确认不存在的 JS/CSS/图片仍返回 404，未知页面路径回落到前端入口，`/api/*` 仍由代理转发。
- 在无网络环境按 `project.bat` / localinstall 的实际方式构建并启动，确认新增依赖已进入可迁移的离线包。

## 风险

- 组件随路由重新挂载可能引发重复请求：`ExtractedView` 有摘要轮询（`setTimeout` 循环，`onBeforeUnmount` 清理），`MilestoneView` 进入即加载。需确认路由切换确实触发卸载、定时器被清掉；必要时对系统详情子树使用 `keep-alive`。
- `?run` 归一化的 `router.replace` 与监听存在循环风险，必须比较目标 URL 并对过期异步流程作废。
- 系统列表加载失败与系统不存在若混淆，会把可恢复网络故障变成错误导航；状态必须显式区分。
- 前端、后端回落和 localinstall 依赖若未一起部署，可能分别导致深链 404 或离线构建失败；须作为同一发布单元检查。
- `App.vue` 拆分过程中容易漏掉跨页面依赖（`refreshAll`、`registerReviewTask`、`handleTaskTerminal` 的导航副作用），需逐个对照 `App.vue:451`–`:575` 的现有函数清单。

## 自审

- 路由表覆盖现有全部 6 个顶层入口与 6 个页签，无功能缺失，无新增功能。
- URL 作为唯一真相来源，内存 ref 只读投影，避免双写不一致。
- 短路与 `keepPrevious` 优化明确保留，防止路由化把既有体验改差。
- 页签栏留在 layout，动画表现有明确的保持要求。
- 后端改动只处理静态 SPA 回落，不触及 API 与业务逻辑；HTML 方法、Accept、路径扩展名和 `/assets/*` 均有边界。
- 明确纳入 localinstall 清单、锁文件和离线缓存，确保 Windows 迁移部署的构建链可用。
- 采用单一正式 history 模式避免临时 hash 链接与最终路由并存；回滚通过同一发布单元恢复前后端及依赖包。

## 决策状态

本文档是拟议实施方案，不表示用户已批准实现。实施前需确认设计；确认后再形成实施计划。实现完成后是否需要提交并推送 GitHub，按当次指示执行。
