# 资产表格必填与导入校验规则完善设计方案

日期：2026-12-01

状态：用户已授权修订后实施，运行环境统一为 PostgreSQL。

## 实施前修订

- 审核与提取共用工作簿定位。标准路径优先，同目录唯一受支持旧名兼容，多个候选报歧义。审核报告、轮次和台账统一使用解析后的材料域。显式选择优先，未选择且识别为 BM 时用有效的系统信息域判别 B/M，历史 BM 允许按原始轮次兼容。
- 过滤官方模板已知的容器分组标题。其他只填用途的行保留并校验。过期、继承或结构异常的来源保留旧台账，当前有效数据优先于继承数据。
- 不适用项从评分缺项和语义阻断中排除。域切换在删除旧域前验证目标快照和台账，校验失败时回滚整次切换。
- 基准资产表与容器变体分别适配，保留旧中间件表和独立容器表的识别。模板内填写说明应与支持的 B/M/S 域、拓扑图及双源规则一致。
- PostgreSQL 是服务唯一运行数据库。旧库迁移工具和历史文件用于一次性导入或备份，运行时要求 PostgreSQL 连接及当前 Alembic revision。回滚需要将代码和数据库恢复到匹配版本。

---

## 1. 背景与目标

### 1.1 背景与意图
2026-12-01 资产模板更新后，业务侧明确了新的资产导入与填报规则：
- 整份资产工作簿必填的是「系统信息」第 2 行的**系统名称**和**所属域**（支持 B 域、M 域、S 域及对应细分类）；**系统等级可以留空**；未涉及的资产清单可以不填。
- 填写指定工作表时，每条记录必须填全必填字段（其中容器资产清单在填写镜像明细时还须填镜像名称；证书清单填报时每条记录须填域名、证书类型、部署组件、服务器）。
- 6 类明细清单每行至少填一项标识字段，并建议填齐同组字段以便区分记录与后续重导匹配。
- 新版 `5.1/8.1 系统资产表.xlsx` 已将「容器资产清单」内嵌为工作表（并移除「中间件清单」Sheet），与现行 ZIP 中的独立 `5.2/8.2 容器K8S资产表.xlsx` 处于共存过渡期。

当前代码库存在四类核心缺口：
1. **台账同步层（`asset_ledger/sync.py`）** 仅校验表头/行宽/凭证列/重复业务键，缺少整簿级必填门控与全部行级必填/条件必填/至少填一项校验，也没有行级错误明细落库。
2. **解析层（`workbook_extraction_service.py`）** 未对资产表内嵌的「容器资产清单」按双行表头解析，且 `_parse_k8s_sheet` 会静默丢弃缺「服务名称」的半填行。
3. **审核层（`rules.json` + `orchestrator.py`）** 与新规则存在直接冲突：`系统等级` 仍在 `critical_fields` 中（留空即一票否决）；证书清单仍写着“不逐字段检查完整性”且空表易触发普通项扣分；新版无中间件表或纯容器系统可能被 `中间件路径`/`IP地址` 误杀。
4. **检索投影与 API（`projection.py`、`asset_ledger_router.py`）** 把 `system_operations`、`interface` 视为 B/M/S 必需表（导致未涉及清单时索引常亮 `partial`），且台账 HTTP `POST/PATCH` 未复用行级必填校验。

### 1.2 目标（Goals）
- 建立**单一事实来源（SSOT）**的确定性资产表格校验模块，使**台账同步、台账 API、材料审核流水线**遵循完全一致的必填/条件必填/至少填一项/域合法性规则。
- 彻底消除 `rules.json` 与新规则的冲突（系统等级可留空、未涉及清单可不填、证书清单填报强制四字段、容器双形态无缝兼容）。
- 提供精确到「工作表 + 行号 + 缺失字段」的机器可读与人类可读错误反馈，保护历史台账不被坏表误下线。

### 1.3 非目标（Non-goals）
- 不引入 AI 判断表格必填结构（所有表级/行级必填与域合法性均为 100% 确定性程序校验）。
- 不修改 16 张正式台账表的 `keys` 与 PostgreSQL `asset.business_key()`，不重写历史台账记录或历史审核快照。
- 不改动 `S-OS` 专属表（`os_device`、`os_host_account`）的既有审核与导入规则。
- 不改动前端复杂交互界面（后端契约增量兼容现有前端 `CheckItem.vue`、`RectificationView.vue`、`ExtractedView.vue`）。
- 不在本阶段自动执行生产/本地业务数据库迁移。

### 1.4 反目标（Anti-goals：出现即视为失败）
- 新规则的硬性必填 / 条件必填 / 至少填一项 / 所属域校验在台账同步、HTTP API、审核流水线三层出现口径分裂（例如“台账同步因新规则拒收而审核程序校验放行”，或反之），同时不得因导入最小底线削弱交维业务质量审核（见 D13 两层门控分层）。
- 某张表含 1 条缺字段脏行时，通过“跳过坏行”把上一轮原本有效的台账记录误置为 `inactive`。
- 官方标准模板中的空白表、`【示例】` 行、纯占位行、填“无”行、K8S 分组小标题行（含 `8.2/5.2` 官方模板 R3）被误判为违规行。
- 改写 `asset.business_key()` 导致存量台账 `record_key` 变化、变更历史断裂。

---

## 2. 备选架构方案对比（Approaches）

| 方案 | 核心思路 | 权衡分析 | 结论 |
|---|---|---|---|
| **方案 A：仅在台账导入层（`sync.py`）增加校验** | 不改 `rules.json` 与 `orchestrator.py`，只在 PostgreSQL 异步同步时校验必填并拦截入库。 | 改动量最小，但审核与导入彻底分裂：`系统等级` 留空仍卡审核、证书缺字段却审核通过、用户看不到精确行号整改建议。 | **否决** |
| **方案 B：在工作簿解析层（`parse_workbook`）直接强拦截失败** | 解析 XLSX 时只要有行缺必填字段，直接抛出 `WorkbookExtractionError` 将快照标记为 `failed`。 | 入口统一，但快照变 `failed` 后前端「信息提取」无法查看原表、历史快照失真、复审无法比对原文件，破坏既有不可变快照定位。 | **否决** |
| **方案 C：单核纯函数 SSOT（`validation.py`）+ 四层差异化处置** | 新建无 DB/AI 依赖的纯函数模块 `services/asset_ledger/validation.py`；解析层忠实保留原始数据，台账同步/HTTP API/审核流水线三层共用同一套校验规则并按职责阻断或反馈。 | 口径 100% 统一、零 AI 幻觉绕过、单测极易覆盖、快照保持忠实、支持 SQLite 审核与 PostgreSQL 台账双环境。 | **采纳（`/grill-me` 拍板）** |

---

## 3. `/grill-me` 自问自答拍板摘要（Decision Register）

以下 19 项关键设计决策均已通过独立 `/grill-me` 子代理完成 6 轮自问自答拍板（其中 `D1–D12` 覆盖主架构与规则边界，`D13–D19` 针对独立构建者审查发现的 7 项 P0–P3 冲突与边界状态完成收口）：

| 编号 | 决策主题 | 已拍板结论 |
|---|---|---|
| **D1** | 规则引擎定位（SSOT） | 抽离纯函数模块 `backend/services/asset_ledger/validation.py`；解析层忠实保存快照不因必填违规标 `failed`，同步/API/审核三层共享校验。 |
| **D2** | 整簿必填门控粒度 | 仅以 `assets` 工作簿（`8.1/5.1`）为单位做整簿前置校验（`系统信息` 第 2 行 `系统名称` + 合法 `所属域`）；失败则拒收该簿全部子表（含内嵌容器表）并保护历史台账，独立工作簿（接口/独立 K8S/OS）不连坐。 |
| **D3** | `所属域` 合法性与一致校验 | 支持单字母 `B/M/S` 及 `B域`/`M域`/`S域` + 可选合法细分类；拒绝 `BM域`、`P域`、占位符及无域前缀词；显式审核域/同步/API 场景强校解析主域匹配允许主域集合（见 D14）；库内保留去空白原文。 |
| **D4** | `rules.json` 冲突调整 | BM/S「资产配置管理」彻底移出 `系统等级`（零扣分零预警）；保留 `中间件路径`/`IP地址` 及管理类 `critical_fields`，但无实际中间件行时程序免检 `中间件路径`、纯容器无主机时豁免 `IP地址`；明文声明未涉及清单可不填。 |
| **D5** | 证书清单新旧规则对齐 | 废除“不逐字段检查完整性”；空表/未涉及按 `found=False, value="不适用"` 零扣分放行；非序号列含任一真实非占位值即判定为数据行，强制校验 `域名/证书类型/部署组件/服务器` 四项均有效。 |
| **D6** | 审核流水线融合方式 | BM/S「资产配置管理」`program_verified_fields` 扩展为 `["系统拓扑图","系统名称","所属域"]`；行级硬性违规作为 `verified_by="program", blocking=True` 注入 `critical_semantic_findings` 一票否决，并附机器可读 `workbook_validation`；同组未填齐仅出软性 `suggestions`。 |
| **D7** | 容器清单双来源仲裁 | `assets` 内嵌 `容器资产清单` 与独立 `8.2/5.2` 的 `容器K8S资产清单` 均按双行表头解析并映射至 `k8s_service`；同包双源实行“单侧有数择优、双侧有数判 `DUPLICATE_K8S_SOURCE` 冲突”；打通 `asset_index` 与 `monitor_command_service`。 |
| **D8** | 镜像明细条件必填与分组行过滤 | 镜像明细触发列锁定为 `image_registry`/`deployment_method`/`replica_count`/`image_version`/`online_at`（数值 `0` 视为有效），任一有效则须填 `image_name`；`_parse_k8s_sheet` 改用 5 步非数据行过滤（兼容官方模板 R3/R10 分组小标题），停止按 `服务名称` 为空静默吞行。 |
| **D9** | 台账单表拒收与错误持久化 | 单表先全量校验后写库，任一行违规即整表原子回滚保护历史 `active` 记录；新增实例状态 `validation_failed` 与 Alembic 迁移 `20261202_01` 新增 `error_detail_json TEXT`（上限 50 条样本），API 增量返回 `error_detail`。 |
| **D10** | 业务键与目录契约 | 16 张表 `keys` 与 PostgreSQL `asset.business_key()` 保持不变，沿用 `business`/`source_row` 双质量键；`REGISTRY_VERSION` 升至 `5`，`table-catalog` 增量返回 `sheet_aliases` 与 `validation_rules`。 |
| **D11** | 未涉及清单与检索投影 | B/M/S `projection.py` 必需表收敛为 `{"system_profile"}`（S-OS 保持 `{"os_device","os_host_account"}`）；`system_operations` 第 4 行起全空置 `absent`；缺 Sheet 不清旧数据，合法空表全量置 0。 |
| **D12** | 台账 API 与 S-OS 共用表 | `POST`/`PATCH`（行锁读取合并后）调用 `validate_record` 校验返回 `422 ASSET_RECORD_VALIDATION_FAILED`；`/inactivate` 豁免校验；DB 不加硬 `CHECK`；`S-OS` 共用三表对齐新规则，专属表保持原状。 |
| **D13** | **[P0]** 两层门控分层 & 未涉及子表 `optional_fields` 免扣分 | 明确区分**导入最小底线**（极简资产表、仅序号接口行均可入库且 `assets_status="ready"`）与**交维质量审核**（保留 `使用状态/环境/转维情况/主管部门科室/厂商负责人联系方式` 及接口 `名称/类型/用途/URL` 等业务关键项）；在 `orchestrator.py` 通过确定性映射 `OPTIONAL_FIELD_SHEET_DEPS` 对未涉及子表的未提取 `optional_fields` 自动置 `{"found": False, "value": "不适用"}` 触发 `_explicitly_not_applicable`（零扣分零预警、不覆盖 `found=True`、不豁免系统级通用字段）。 |
| **D14** | **[P0]** `review_domain` 透传与无显式域 M 域保护 | `_run_check_items`/`_review_one_item` 新增可选关键字参数 `review_domain` 与 `allowed_business_domains`（向后兼容既有 3 参调用）；`orchestrator.run()` 在 `requested_domain is not None` 时传单一主域，在 `requested_domain is None` 且探测为 `BM` 时传 `("B", "M")`；修复 `recheck_service.py:97` 在 `latest_run` 域明确时透传 `requested_domain`（历史 `review_domain=None, domain="BM"` 保持 `None` 走 `("B", "M")` 宽容）。 |
| **D15** | **[P1]** `k8s_service` 双来源 3 类极端边界状态 | ① `assets` 整簿前置失败时：双侧均有实质行优先判 `DUPLICATE_K8S_SOURCE`，仅独立 `8.2/5.2` 有实质行则独立表正常同步，其余置 `validation_failed`/`absent`；② `assets` 为 `inherited`/`stale`/`failed` 且独立 `k8s=None` 时：按快照是否含容器表或历史来源归属分别置 `stale`/`failed` 或 `absent`（均保历史）；③ 内嵌容器表头损坏时回退保留原表，空损坏表+有效独立表采纳独立表，否则显式报 `schema_mismatch`（`HEADER_MISMATCH`）。 |
| **D16** | **[P1]** 审核层文件匹配回退与非标/结构错容错 | 审核层定位 `.xlsx` 采用「`TEMPLATES` 精确优先 + 同目录唯一（`len == 1`）安全前缀正则回退」（兼容官方 `1.1 交维设备清单-2.xlsx` 与历史 `8.1系统资产清单.xlsx`）；审核层只执行业务必填校验，表头不匹配 `HEADER_VARIANTS` 时按 `normalize_header` 宽松映射，缺目标列（如 `test_os_review.py` `["字段","值"]`）安全跳过；技术结构错留给 `sync.py` 与 `parse_errors`。 |
| **D17** | **[P2]** 证书规则收口、防伪冲突与三态抽取 | 保留 `_certificate_review_rule` 签名但更新文案与新四必填规则对齐；`ai_decision.py:433` 对 `verified_by == "program"` 豁免 `conflicting_semantic_findings`；证书表三态：合规 `found=True`、空/未涉及 `found=False, value="不适用"`、有真实行但缺必填 `found=True, value="存在实际证书记录（部分记录缺少必填字段）"`（防叠加 `-1` 可选扣分）。 |
| **D18** | **[P2]** `monitor_command_service` 多域按域容器仲裁 | 在 `review_domain="all"` 合并视图与单域视图下，均按 `source_review_domain` 分桶执行容器双源仲裁（复用 `validation.py` 非数据行过滤）；同域双侧均有实质行时仅跳过该冲突域容器命令生成，并在响应顶层有告警时附带 `warnings`（无冲突时不改既有键集合）。 |
| **D19** | **[P3]** `/table-catalog` `validation_rules` 精确 Schema | 每个 `tables[]` 条目增量新增 `sheet_aliases: string[]` 与固定 6 键 `validation_rules` 对象（`workbook_required`、`optional_when_empty`、`required_fields`、`any_of_groups`、`conditional_required`、`domain_constraints`），全部采用 `field_code` 并由 `validation.py` 动态序列化。 |

---

## 4. 核心校验规则契约（`backend/services/asset_ledger/validation.py`）

### 4.1 整簿必填门控与 `所属域` 解析规则

仅适用于 `assets` 工作簿（`8.1/5.1 系统资产表.xlsx`）：
1. 必须存在 `系统信息` 工作表且第 1 行表头匹配 `system_profile` 允许的变体之一。
2. 必须存在第 2 行（`row_number == 2`）且不得为示例行/空行/占位行。
3. 第 2 行必须同时满足：
   - `system_name`（`系统名称`）：经 `is_effective_value()` 判定为有效非占位值。
   - `business_domain`（`所属域`）：经 `parse_business_domain(raw)` 解析得到主域 `"B" | "M" | "S"`。
   - 域一致性校验 `validate_business_domain(raw, *, expected_domain=None, allowed_domains=None)`：优先以 `allowed_domains` 集合校验（未传时退化为 `(expected_domain,)`）。在台账同步、HTTP API 及显式指定 `requested_domain` 的审核场景下为单元素集合 `(business_domain(review_domain),)`；在未显式指定域且目录识别为 `BM` 规则族的审核/历史复审场景下为 `("B", "M")`（见 D14）。
4. `system_level`（`系统等级`）允许留空，不做必填校验。

**`parse_business_domain(raw)` 规范化与匹配规则**：
1. NFKC 规范化并去除首尾空白（如全角 `Ｂ域大数据` → `B域大数据`）。
2. 若为空或命中占位/示例词（`【示例】`、`模板示例`、`TBD`、`待填写`、`待补充`、`xxx`、`示例`、`example`、`无`、`不涉及`、`不适用`、`N/A` 等）→ 返回 `None`。
3. 正则匹配（忽略大小写，总长 ≤ 64）：
   - 单字母简写：`^(B|M|S)$` → 返回对应大写主域；
   - 域及细分类：`^(B|M|S)域(?:[\s\-_/·—–]*([\u4e00-\u9fffA-Za-z0-9()（）\-_/·]+))?$` → 若存在后缀，校验后缀本身非纯符号且非占位词，通过则返回对应大写主域。
4. 边界用例对照：

| 输入值 | `parse_business_domain` 结果 | `expected_domain="B"` 时结论 |
|---|---|---|
| `"B域"` / `"B"` / `"B域大数据"` / `"B域其他"` / `"B域-渠道类"` | `"B"` | 通过 |
| `"M域OA类"` / `"M域ERP类"` / `"M域"` | `"M"` | 阻断：`BUSINESS_DOMAIN_MISMATCH` |
| `"S域"` / `"S域核心网"` / `"S"` | `"S"` | 阻断：`BUSINESS_DOMAIN_MISMATCH` |
| `"BM域"` / `"P域"` / `"大数据"` / `"Business"` / `"【示例】B域"` / `"TBD"` / `""` | `None` | 阻断：`BUSINESS_DOMAIN_INVALID`（空值为 `WORKBOOK_REQUIRED_INFO_MISSING`） |

### 4.2 完整 16 表行级校验规则矩阵

`TABLE_VALIDATION_RULES` 在 `validation.py` 中以结构化常量定义（供导入、API、审核、`table-catalog` 四处读取）：

| `table_code` | 工作表 / 区域 | 适用域 | 规则类别 | 必填 / 标识字段（`field_code` / 中文表头） | 补充规则 |
|---|---|---|---|---|---|
| `system_profile` | `系统信息` 第 2 行 | B/M/S | 整簿必填 | `system_name`（系统名称）、`business_domain`（所属域） | 校验 `business_domain` 合法且主域匹配；`system_level` 允许留空 |
| `system_operations` | `系统信息 · 责任信息`（第 5 行起） | B/M/S | 每条必填 | `operation_level`（层级） | 未涉及可不填 |
| `physical_host` | `物理主机清单` | B/M/S | 每条必填 | `host_name`（主机名） | 未涉及可不填 |
| `cloud_host` | `云主机清单` | B/M/S | 每条必填 | `host_name`（名称） | 未涉及可不填 |
| `database_server` | `数据库及特殊服务器` | B/M/S | 每条必填 | `server_name`（名称） | 未涉及可不填 |
| `k8s_service` | `容器资产清单` / `容器K8S资产清单` | B/M/S | 每条必填 + 条件必填 | 必填：`cluster_name`（集群名称）、`namespace_name`（命名空间）、`service_name`（服务名称）；条件必填：`image_name`（镜像名称） | 当 `image_registry` / `deployment_method` / `replica_count` / `image_version` / `online_at` 任一有效填写时，`image_name` 必填；未涉及可不填 |
| `network_mapping` | `网络映射关系` | B/M/S, S-OS | 每条必填 | `ip_network`（IP网段） | 未涉及可不填 |
| `certificate` | `证书清单` | B/M/S | 每条必填 | `domain_name`（域名）、`certificate_type`（证书类型）、`deployed_component`（部署组件）、`server_name`（服务器） | 未涉及可不填；填写即强制四项均非空非占位 |
| `asset_overview` | `设备清单总览` | B/M/S | 至少填一项 | `host_name`（主机名）、`sequence_no`（序号） | 任一有效即通过；未填齐时输出温和建议 |
| `interface` | `接口信息` | B/M/S | 至少填一项 | `interface_name`（接口名称）、`sequence_no`（序号） | 同上 |
| `filesystem_plan` | `文件系统规划` | B/M/S, S-OS | 至少填一项 | `host_or_group`（主机名/主机组）、`mount_path`（挂载点&目录） | 同上 |
| `user_plan` | `用户规划` | B/M/S, S-OS | 至少填一项 | `host_or_group`（主机名/主机组）、`account_name`（帐号名） | 同上 |
| `middleware` | `中间件清单` | B/M/S | 至少填一项 | `middleware_name`（中间件名称）、`server_name`（服务器） | 同上 |
| `database_source` | `数据库源清单` | B/M/S | 至少填一项 | `module_name`（模块名）、`server_name`（服务器）、`database_user`（数据库用户） | 同上 |
| `os_device` | `交维设备清单` | S-OS | 保持原状 | 无新增行级导入规则 | — |
| `os_host_account` | `主机账号清单` | S-OS | 保持原状 | 无新增行级导入规则 | — |

### 4.3 统一有效值判定与非数据行过滤顺序

所有工作表在执行行级校验前，必须先经统一过滤器 `is_ignorable_row(table_code, raw_values, business_dict)` 过滤非数据行：

1. **有效值函数 `is_effective_value(value) -> bool`**：
   - `None` 或 `isinstance(value, dict)`（无缓存公式在 `sync.py` 中先单独报错 `FORMULA_WITHOUT_CACHED_VALUE`）→ `False`。
   - 转为字符串后 NFKC 规范化并 `.strip()`；注意数值 `0` / `0.0` 转字符串为 `"0"`，**为有效值**。
   - 空字符串 → `False`。
   - 匹配空声明/占位正则（忽略大小写）→ `False`：
     - 空声明：`^(?:无|暂无|不涉及|不适用|没有|空|n/?a|none|null|-+|—+)$`
     - 纯占位：`^(?:x{2,}|tbd|todo|待填写|待补充|待确认|待定|示例|example)(?:[._-].*)?$`
     - 含模板标记：含 `【示例】` 或 `模板示例`。
   - 其余均判定为 `True`。

2. **非数据行过滤顺序（按序短路）**：
   - **步骤 ① 全空行**：所有单元格均为 `None` 或纯空白 → 跳过。
   - **步骤 ② 示例行**：任意单元格字符串包含 `【示例】` 或 `模板示例` → 跳过。
   - **步骤 ③ 纯空声明/纯占位行**：所有非空单元格均不满足 `is_effective_value`（例如整行仅写“无”、“不涉及”、“TBD”）→ 跳过。
   - **步骤 ④ 含序号列的工作表纯序号/纯占位行**（`asset_overview`、`interface`、`certificate`）：若仅 `sequence_no`（序号列）非空而其余所有业务列均为 `None`/空白/占位（如模板预填了序号 `1, 2, 3` 但未填内容）→ 跳过；**注意**：对于 `asset_overview` 和 `interface`，若仅填了 `序号` 且同时填了任意其他业务列（如用途/URL），则不跳过，且因 `序号` 已满足“至少填一项”而放行；对于 `certificate`，只要除 `序号` 外的任意业务列（含 `备注`）存在 1 个真实非占位值，即保留为数据行并强校四必填列！
   - **步骤 ⑤ 容器表分组小标题行**（`k8s_service`）：
     - 特征 5a：`category` 列（Col 0）规范化等于 `"分类"` 且核心部署列（`cluster_name`, `namespace_name`, `service_name`, `mapped_port`, `image_name`, `image_registry`, `deployment_method`, `replica_count`, `image_version`, `online_at`）全无有效值 → 跳过；
     - 特征 5b（兼容现行官方 `8.2/5.2` 模板 R3 如 `用户中心服务`）：除 `category` 和 `purpose`（`功能用途`）外，其余 17 列全部为空 → 跳过。

> **关键防误吞保证**：凡未命中上述 5 步过滤的行均为**实质数据行**，随后对其执行必填 / 条件必填 / 至少填一项检查；必填字段的值同样须通过 `is_effective_value()`（不得以 `"无"` 或 `"TBD"` 绕过必填）。

### 4.4 容器资产清单双来源仲裁契约

对于 B/M/S 域的 `k8s_service`，同一次审核可能存在两个潜在来源：
- **来源 1（内嵌）**：`8.1/5.1 系统资产表.xlsx` 中 Sheet 名规范化匹配 `容器资产清单` 或 `容器K8S资产清单` 的工作表。
- **来源 2（独立）**：`8.2/5.2 容器K8S资产表.xlsx` 中 Sheet 名规范化匹配 `容器K8S资产清单` 或 `容器资产清单` 的工作表。

**仲裁决策表（含 D15 极端边界状态）**：

| `assets` 快照与内嵌容器 Sheet 状态 | 独立 `8.2/5.2` K8S 快照状态 | 最终选用来源与处理结论 |
|---|---|---|
| `assets` 正常且内嵌含 ≥1 条实质数据行（含违规行） | 不存在 / 仅空表或示例行 | **采用内嵌表**（受 `assets` 整簿前置门控管辖） |
| `assets` 正常且无内嵌或仅空表/示例行 | `ready` 且含 ≥1 条实质数据行（含违规行） | **采用独立文件**（不受 `assets` 整簿门控连坐） |
| `assets` 正常且内嵌含 ≥1 条实质数据行 | `ready` 且含 ≥1 条实质数据行 | **冲突阻断**：`DUPLICATE_K8S_SOURCE`（台账拒收 `k8s_service` 保留旧记录；审核阻断并同时汇报两表各自违规行） |
| **`assets` 整簿前置校验失败**，且内嵌含 ≥1 条实质数据行 | `ready` 且含 ≥1 条实质数据行 | **`DUPLICATE_K8S_SOURCE` 优先**（`k8s_service` 置 `validation_failed`，保留历史记录，避免单方面写入独立表导致双源分裂） |
| **`assets` 整簿前置校验失败**，且内嵌无实质行（空/示例/不存在） | `ready` 且含 ≥1 条实质数据行 | **采用独立文件正常同步**（独立 K8S 文件不受 `assets` 整簿前置连坐） |
| **`assets` 整簿前置校验失败** | 不存在 / 无实质行 | 若 `assets` 含内嵌容器 Sheet → 随前置失败置 `validation_failed`（保留历史）；否则置 `absent`（保留历史） |
| **内嵌容器表头损坏**（`_parse_k8s_sheet` 返回 `None`，回退保留原表）且**无实质行** | `ready` 且含 ≥1 条实质数据行 | **采用独立文件正常同步** |
| **内嵌容器表头损坏**且含实质行，或独立文件不存在/无实质行 | 任意（未命中上条） | **显式报 `schema_mismatch`（`HEADER_MISMATCH`）**拒收 `k8s_service`，保留历史记录 |
| `assets` 正常且内嵌为合法空表 | 不存在（`missing`）或合法空表 | 同步为空集合（`ready`, `row_count=0`） |
| `assets` 正常且内嵌为合法空表 | `failed` / `stale` / `schema_mismatch` | **保护错误态**：沿用独立文件的失败/过期状态，不得用空内嵌表覆盖清空旧台账 |
| **`assets` 为 `inherited` / `stale`** | 不存在（`None`） | 若 `assets` 快照含容器 Sheet 或历史 `k8s_service` 实例来源于 `assets` → 置 **`stale`**（`error_code = assets.error_code or "SOURCE_NOT_CURRENT"`，保留历史）；否则（纯非容器系统）置 **`absent`** |
| **`assets` 为 `failed` / `ambiguous`** | 不存在（`None`） | 若历史 `k8s_service` 实例来源于 `assets` → 置 **`failed`**（透传 `assets.error_code`，保留历史）；否则置 **`absent`** |
| `assets` 正常且无内嵌容器 Sheet | 不存在（`missing`） | `absent`（不建空记录，不清空旧台账） |

### 4.5 统一错误码与 `error_detail_json` 契约

| 错误码 | 适用层级 | 语义 |
|---|---|---|
| `WORKBOOK_REQUIRED_INFO_MISSING` | 整簿前置 | `系统信息` 第 2 行缺失，或 `系统名称` / `所属域` 为空或占位 |
| `BUSINESS_DOMAIN_INVALID` | 整簿前置 / API | `所属域` 不属于 B域、M域、S域及对应细分类 |
| `BUSINESS_DOMAIN_MISMATCH` | 整簿前置 / API | `所属域` 解析出的主域与当前 `review_domain` 不一致 |
| `REQUIRED_FIELD_MISSING` | 行级（必填表） | 某实质数据行缺失一项或多项必填字段 |
| `CONDITIONAL_REQUIRED_FIELD_MISSING` | 行级（容器表） | 填写了镜像明细列但未填 `镜像名称` |
| `ANY_OF_FIELD_MISSING` | 行级（至少填一项表） | 某实质数据行在同组标识字段中一项都未填写 |
| `DUPLICATE_K8S_SOURCE` | 跨文件仲裁 | 同轮提交中资产表内嵌容器表与独立 K8S 文件同时包含实质数据行 |
| `ASSET_RECORD_VALIDATION_FAILED` | HTTP API (`422`) | 单行 `POST`/`PATCH` 违反上述任意规则（`violations` 内含上述细项码） |

`error_detail_json` 结构（上限保留前 50 条违规样本，确保单列体积有界）：
```json
{
  "summary": "共 2 行不符合导入规则：第 5 行缺少镜像名称；第 8 行缺少服务名称",
  "total_violations": 2,
  "truncated": false,
  "violations": [
    {
      "row_number": 5,
      "sheet": "容器资产清单",
      "table_code": "k8s_service",
      "rule_type": "conditional_required",
      "code": "CONDITIONAL_REQUIRED_FIELD_MISSING",
      "missing_fields": ["镜像名称"],
      "missing_field_codes": ["image_name"],
      "trigger_fields": ["镜像仓库", "镜像版本"],
      "message": "第 5 行已填写镜像明细（镜像仓库、镜像版本），必须填写镜像名称。"
    }
  ]
}
```

---

## 5. 各模块详细改造设计

### 5.1 解析快照层（`backend/services/workbook_extraction_service.py`）
1. **双行表头容器表统一解析与损坏表头显性保留（D7/D15）**：
   - 在 `parse_workbook(..., kind="assets")` 遍历 `formulas.worksheets` 时，若 `normalize_header(sheet.title)` 命中 `{"容器资产清单", "容器k8s资产清单"}`，改调 `_parse_k8s_sheet(sheet.title, matrix)`；结果正常写入 `sheets`、`comparison` 及 `summary`（参与资产概述生成）。
   - **损坏表头回退（D15）**：当 `kind="assets"` 且 `_parse_k8s_sheet` 返回 `None`（未能找到含 `集群名称` 与 `服务名称` 的表头行）时，**不得静默丢弃该工作表**，必须回退保留原始 `table = {"name": sheet.title, "headers": matrix[0] if matrix else [], "rows": ...}` 进入 `sheets` 与 `comparison`，使 `sync.py` 能准确识别 `HEADER_MISMATCH` 而非误判 `absent`。
2. **修复 `_parse_k8s_sheet` 静默吞行问题（D8）**：
   - 移除 `if service_index >= len(values) or not str(values[service_index]).strip(): continue` 的硬跳过逻辑。
   - 改为调用 `validation.is_ignorable_k8s_matrix_row(headers, values)`（实现 4.3 步骤 ①~⑤），确保官方模板的 `【示例】` 行、`分类` 行及 R3 分组小标题行继续过滤，而漏填 `服务名称` 或 `集群名称` 的真实半填行得以完整保留到快照并进入下游校验。
   - 保持 `parse_workbook` **不因业务必填违规抛异常**，快照依然以 `status="ready"` 落盘以保留原表展示。

### 5.2 台账注册表、同步层与数据库迁移
1. **`backend/services/asset_ledger/registry.py`**：
   - `REGISTRY_VERSION` 从 `4` 升至 `5`。
   - `TABLES["k8s_service"]` 新增 `"sheets": ("容器K8S资产清单", "容器资产清单")` 与 `"workbook": "assets_or_k8s"`，保留 `"sheet": "容器K8S资产清单"` 作主展示名；同步在 `WORKBOOK_TABLES` 外由 `sync.py` 统一编排 `k8s_service` 避免重复同步。
   - 16 张表的 `keys` 保持 100% 不变。
2. **`backend/migrations/versions/20261202_01_asset_validation_details.py`（新建）**：
   - `revision = "20261202_01"`, `down_revision = "20261201_01"`。
   - 幂等检查 `asset.asset_ledger_workbook_instances` 是否已有 `error_detail_json` 列，缺失时新增 `sa.Column("error_detail_json", sa.Text(), nullable=True)`。
   - `downgrade()` 沿用项目规范抛出 `RuntimeError`（须使用已验证备份恢复）。
3. **`backend/services/asset_ledger/sync.py`**：
   - **整簿前置门控**：在同步 `assets` 所属表（含使用内嵌来源的 `k8s_service`）前，调用 `validation.validate_assets_workbook_preflight(snapshot, expected_domain=business_domain(category))`。
     - 仅当 `snapshot` 存在且 `status == "ready"` 且 `source_run_id == run.id` 且路径匹配时触发整簿门控（若 `snapshot` 缺失/过期/失败，保持既有 `absent`/`stale`/`failed` 语义，不清空历史）。
     - 前置门控失败时，对所有源自 `assets` 的子表直接调用 `_set_instance(..., status="validation_failed", error_code=..., error_detail=...)`，**跳过写表与 `inactive`**。
   - **`system_operations` 空白区兼容**：在 `_sync_system_info` 中，若第 4 行及以下全部为空，直接返回 `absent`（不再报 `HEADER_MISMATCH`）。
   - **单表行级全量预校验**：在 `_sync_rows` 中，先解析所有非忽略行（同步保留行号与映射后的 `business` 字典），调用 `validation.validate_table_rows(table_code, mapped_rows, expected_domain=...)`；只要存在任一违规，抛出带结构化详情的 `LedgerValidationError(code, table_code, detail)`，由外层捕获并以 `status="validation_failed"` 写入 `asset_ledger_workbook_instances`（`begin_nested` 自动回滚，零污染既有台账）。
   - **`k8s_service` 双源仲裁**：在 `sync_run` 中专门解析 `k8s_service` 的内嵌来源与独立 `k8s` 来源，严格执行 4.4 节仲裁决策表。
   - **`run_sync_job` 状态判定**：`has_errors` 集合扩展为 `{"schema_mismatch", "validation_failed", "failed", "stale"}`。
4. **`backend/services/asset_ledger/projection.py`**：
   - B/M/S 域必需表集合收敛为 `{"system_profile"}`；S-OS 保持 `{"os_device", "os_host_account"}`。
   - 任一表状态在 `{"failed", "schema_mismatch", "validation_failed", "stale"}` 或 `truncated=True` 时，`assets_status` 置 `"partial"`。

### 5.3 台账 HTTP API 层（`backend/asset_ledger_router.py`）
1. **`GET /api/asset-ledger/table-catalog`（D10/D19）**：
   - 保留原有全部字段不变，每个 `tables[]` 条目增量新增：
     - `sheet_aliases: string[]`（该表可识别的工作表名列表，如 `k8s_service` 为 `["容器资产清单", "容器K8S资产清单"]`，其余为 `[item["sheet"]]`）
     - `validation_rules: object`（固定 6 键结构，由 `validation.catalog_validation_rules(code)` 动态生成，所有字段名均采用 `field_code`）：
       - `workbook_required: boolean`（仅 `system_profile` 为 `true`）
       - `optional_when_empty: boolean`（`system_profile` 为 `false`，其余为 `true`）
       - `required_fields: string[]`
       - `any_of_groups: Array<{fields: string[], recommend_all: boolean}>`
       - `conditional_required: Array<{when_any_present: string[], require_fields: string[], code: string, description: string}>`
       - `domain_constraints: {field: string, supported_domains: string[], allow_subcategories: boolean, must_match_review_domain: boolean} | null`（仅 `system_profile` 非 `null`）
   - 典型返回示例：
     ```json
     // system_profile
     "validation_rules": {
       "workbook_required": true,
       "optional_when_empty": false,
       "required_fields": ["system_name", "business_domain"],
       "any_of_groups": [],
       "conditional_required": [],
       "domain_constraints": {
         "field": "business_domain",
         "supported_domains": ["B", "M", "S"],
         "allow_subcategories": true,
         "must_match_review_domain": true
       }
     }
     // k8s_service (sheet_aliases: ["容器资产清单", "容器K8S资产清单"])
     "validation_rules": {
       "workbook_required": false,
       "optional_when_empty": true,
       "required_fields": ["cluster_name", "namespace_name", "service_name"],
       "any_of_groups": [],
       "conditional_required": [
         {
           "when_any_present": ["image_registry", "deployment_method", "replica_count", "image_version", "online_at"],
           "require_fields": ["image_name"],
           "code": "CONDITIONAL_REQUIRED_FIELD_MISSING",
           "description": "填写镜像明细时还须填镜像名称"
         }
       ],
       "domain_constraints": null
     }
     // middleware
     "validation_rules": {
       "workbook_required": false,
       "optional_when_empty": true,
       "required_fields": [],
       "any_of_groups": [{"fields": ["middleware_name", "server_name"], "recommend_all": true}],
       "conditional_required": [],
       "domain_constraints": null
     }
     ```
2. **`GET /api/asset-ledger/systems/{system_id}/domains/{review_domain}/tables` 与 `/sync-status/...`**：
   - 增量返回 `error_detail`（由 `error_detail_json` 反序列化，缺省为 `null`），其余字段名与类型完全不变。
3. **`POST .../records` 与 `PATCH .../records/{record_id}`**：
   - `POST`：组装目标行（对 `system_profile` 自动注入 `system_name` 显示名），调用 `validation.validate_record(code, target_row, expected_domain=business_domain(category))`。
   - `PATCH`：在域锁事务内先 `SELECT * FROM {table} WHERE id=:id AND system_id=:system AND review_domain=:domain FOR UPDATE` 读取旧行并校验版本，将旧行业务列与 `payload.changes` 合并后调用 `validate_record`。
   - 校验失败抛出 `HTTP 422`，`detail={"code": "ASSET_RECORD_VALIDATION_FAILED", "message": ..., "violations": [...]}`。
4. **`POST .../records/{record_id}/inactivate`**：豁免业务字段校验。

### 5.4 审核流水线与规则配置层（`rules.json`、`orchestrator.py`、`recheck_service.py`、`ai_decision.py`）
1. **`backend/rules.json`（D4/D13）**：
   - BM 域与 S 域「资产配置管理」：
     - 将 `"系统等级"` 从 `critical_fields`、`optional_fields`、`required_fields` 中完全移除（保留 `global_synonyms["系统等级"]`）。
     - 保留交维业务质量 `critical_fields`（`资产清单`、`系统拓扑图`、`使用状态`、`环境`、`转维情况`、`主管部门科室`、`厂商负责人联系方式`、`IP地址`、`中间件路径`），并在两层门控分工下由程序处理条件免检（见下文第 2 条）。
     - `program_verified_fields` 扩展为 `["系统拓扑图", "系统名称", "所属域"]`。
     - 更新 `semantic_criteria`：
       - 保留既有测试（`test_review_pipeline_concurrency.py`、`test_certificate_assets.py`）断言的关键短语：`8.2/5.2 容器K8S资产表.xlsx`、`文件不存在时不得作为缺项或扣分理由`、`文件存在时必须检查其实际容器部署记录`、`不是实际部署证据`、`兼容新旧`、`新增列缺失`、`旧版表头可继续使用`。
       - 补充说明：兼容嵌入在 `8.1/5.1 系统资产表.xlsx` 中的《容器资产清单》工作表，双来源不得同时填写实质数据；每条容器记录须填写集群名称、命名空间、服务名称，填写镜像明细时还须填镜像名称。
       - 明确说明：系统等级可以留空，留空不扣分不预警；未涉及的资产清单可以不填；整份工作簿必填系统信息第 2 行的系统名称和所属域（B/M/S 域及细分类，且须与审核域一致）。
       - 更新证书清单说明：证书清单未涉及时可不填（不扣分不预警）；填写时每条记录均须填写域名、证书类型、部署组件、服务器。
       - 明确 6 张至少填一项标识表及其余必填表要求。
2. **`backend/pipeline/orchestrator.py` 与 `backend/services/recheck_service.py`（D6/D13/D14/D16/D17）**：
   - **`review_domain` 与 `allowed_business_domains` 透传（D14）**：
     - `_run_check_items` 与 `_review_one_item` 增量增加带默认值的可选关键字参数 `review_domain: str | None = None, allowed_business_domains: tuple[str, ...] | None = None`（零破坏现有 3 位置参数单测与 mock）。
     - 在 `orchestrator.run(...)` 中按 `requested_domain is not None` 计算 `allowed_business_domains`：显式指定时为 `(business_domain(review_domain),)`；未显式指定且探测规则族为 `BM` 时为 `("B", "M")`；未显式指定且探测规则族为 `S`/`OS` 时为 `("S",)`。
     - 修复 `backend/services/recheck_service.py:97`：若 `latest_run.review_domain` 明确存在，或 `latest_run.domain in {"B", "M", "S", "OS", "S-OS"}`，解析 `explicit_domain = stored_review_domain(latest_run.review_domain, latest_run.domain)` 并按 `pipeline_runner` 签名兼容性透传 `requested_domain=explicit_domain`；若为历史 `review_domain=None, domain="BM"` 旧轮次，保持 `requested_domain=None` 以走 `("B", "M")` 宽容集。
   - **审核层文件定位与非标/结构错容错（D16）**：
     - 定位检查项目录下目标 `.xlsx`（忽略 `~$` 锁文件）：优先按 `TEMPLATES` 去空白大小写不敏感精确匹配；精确无命中且回退候选**唯一（`len == 1`）**时采纳安全前缀正则：
       - BM/S `assets`：`^8\.1.*系统资产(?:表|清单).*\.xlsx$` / `^5\.1.*系统资产(?:表|清单).*\.xlsx$`
       - BM/S `k8s`：`^8\.2.*容器.*k8s.*\.xlsx$` / `^5\.2.*容器.*k8s.*\.xlsx$`
       - BM/S `interfaces`：`^1\.2.*接口列表.*\.xlsx$` / `^2\.4.*接口列表.*\.xlsx$`
       - OS `devices`：`^1\.1.*交维设备清单.*\.xlsx$`（命中官方 `1.1 交维设备清单-2.xlsx`）
     - 审核层程序校验仅聚焦业务必填规则：表头优先按 `HEADER_VARIANTS` 匹配，不匹配时降级按 `normalize_header` 宽松映射已知业务列；若该规则依赖的目标列全不存在（如 `test_os_review.py` 的 `["字段","值"]`），安全跳过该表。技术结构错（`ROW_WIDTH_MISMATCH`/`FORMULA_WITHOUT_CACHED_VALUE`/`DUPLICATE_BUSINESS_KEY`）留给 `sync.py` 把关；未缓存公式单元格在审核层视作空值不崩溃；`WorkbookExtractionError` 记录日志并跳过本次程序校验，交由现有 `material_index.parse_errors` 处理。
   - **工作簿程序化校验器 `_validate_check_item_workbooks(...)`**：
     - 在 `资产配置管理`（BM/S）中解析 `8.1/5.1`（及可选 `8.2/5.2`）并调用 `validation.py`：
       - 将 `系统名称`、`所属域` 程序校验结果写入 `extracted`（匹配 `program_verified_fields`，缺失/非法/跨主域置 `found=False` 并附精确 `evidence`）。
       - **证书清单三态契约（D17）**：更新 `_certificate_review_rule(rule)` 保留签名但替换为新四必填规则文案；`_set_certificate_sheet_presence` 输出三态——合规有实质行 → `found=True, value="存在实际证书记录"`；空表/未涉及/纯示例/纯占位 → `found=False, value="不适用"`（触发 `_explicitly_not_applicable`，零扣分零预警）；有实质行但缺四必填项 → `found=True, value="存在实际证书记录（部分记录缺少必填字段）"`（防叠加 `-1` 普通项缺失扣分，由 `program_findings` 单独阻断）。
       - **关键项条件免检（D4）**：无 `中间件清单` Sheet 或该 Sheet 无实质行时，若 `中间件路径` 未提取到，自动补写 `found=True, value="不涉及（未登记实际中间件记录）", confidence="high"`；物理主机/云主机/数据库及特殊服务器均无实质行且存在有效容器记录时，若 `IP地址` 未提取到，自动补写 `found=True, value="不涉及（纯容器部署，未登记主机清单）", confidence="high"`。
       - **未涉及子表 `optional_fields` 自动免扣分（D13）**：在 `orchestrator.py` 定义确定性映射 `OPTIONAL_FIELD_SHEET_DEPS`；当某 `optional_field` 依赖的**全部**子表均无实质数据行且 `extracted.get(field, {}).get("found") is not True` 时，自动设为 `{"found": False, "value": "不适用", "evidence": "对应资产子表未涉及/无实际记录"}`（触发 `ai_decision.py:424` `_explicitly_not_applicable`，零扣分零预警；绝不覆盖 `found=True`；不豁免系统级字段 `前台访问地址/域名`、`控制台信息`、`备注`）：
         - `certificate` → `证书清单`
         - `middleware` → `中间件名称`、`中间件版本`、`中间件端口`、`日志路径`、`启停操作指引`
         - `physical_host`/`cloud_host` → `主机交维情况`、`映射IP`
         - `physical_host`/`cloud_host`/`database_server` → `主机登录端口`、`设备配置`
         - `physical_host`/`cloud_host`/`database_server`/`asset_overview` → `软件硬件配置`
         - `physical_host`/`cloud_host`/`database_server`/`middleware` → `程序路径`、`部署路径日志路径`
         - `middleware`/`physical_host` → `JDK版本硬件编号`
         - `user_plan` → `账号信息`、`资产账号信息`
         - `middleware`/`database_source`/`certificate` → `服务器`
         - `physical_host`/`cloud_host`/`database_server`/`middleware`/`k8s_service` → `端口`、`主机名/程序名`、`域名进程服务主机名`、`资产类型`
         - `asset_overview`/`middleware`/`filesystem_plan`/`user_plan`/`k8s_service` → `用途描述`
     - 在 `统一服务台`（BM）与 `系统故障处理服务`（S）中，校验接口表的 `接口信息` 行级规则（`接口名称`、`序号` 至少填一项）。
     - 在 `交维设备清单`（S-OS）中，校验交维设备清单中共用三表（`文件系统规划`、`用户规划`、`网络映射关系`）的行级规则。
     - 将硬性违规聚合成 `program_findings` 传给 `make_decision(...)`，并在 `decision` 上附加 `decision["workbook_validation"]` 与置顶精准整改建议（`suggestions`）；同组未填齐仅向 `suggestions` 末尾追加温和建议。
3. **`backend/pipeline/ai_decision.py`（D6/D17）**：
   - `make_decision(...)` 新增可选参数 `program_findings: list[dict] | None = None`（默认 `None`，向后兼容所有既有调用与单测）。
   - 在 `_build_decision` 与 `_fallback_decision` 中，将 `program_findings` 直接并入 `semantic_findings`（绕过文本子串裁剪校验，保留 `blocking=True, certainty="confirmed", verified_by="program"`），即使 AI 降级也确保硬性表格规则不失守。
   - 在 `_finalize_decision`（`ai_decision.py:433`）计算 `conflicting_semantic_findings` 时，增加条件 `finding.get("verified_by") != "program"`，豁免程序验证发现避免伪冲突 `review_warnings`（D17）。
   - 保持 `program_fields` 屏蔽同义词补全与 AI 语义补全，防止 AI 将非法的 `系统名称`/`所属域` 错误补成 `found=True`。

### 5.5 下游检索与监控命令适配（D7/D18）
- **`backend/services/asset_index.py`**：`KINDS` 字典新增 `"容器资产清单": "container"`、`"容器K8S资产清单": "container"`，确保降级走快照构建索引时也能正确归类内嵌容器表。
- **`backend/services/monitor_command_service.py`（D18）**：
  - 在 `kind == "assets"` 分支补充匹配容器 Sheet 名并交由 `_container_row` 处理。
  - **按域独立分桶仲裁**：读取 `assets` 内嵌容器 Sheet 与 `k8s` 容器 Sheet 行时，按 `domain_key = row.get("source_review_domain") or extractions.get("review_domain") or "__default__"` 分桶，复用 `validation.py` 非数据行过滤判定实质行：
    - 单侧有实质行 → 仅消费该侧生成容器监控命令；
    - 同域双侧均有实质行（`DUPLICATE_K8S_SOURCE`）→ 跳过该冲突域的容器命令生成（不干扰 `review_domain="all"` 合并视图中其他正常域），并在返回体顶层**仅当存在冲突告警时**增量附带 `warnings: [{"code": "DUPLICATE_K8S_SOURCE", "review_domain": domain_key, "category": "container", "message": "..."}]`（无冲突时保持既有返回键集合不变）。

---

## 6. 兼容性、安全与运维边界

1. **存量台账与升级安全**：
   - 新增迁移 `20261202_01_asset_validation_details.py` 仅新增一个可空列 `error_detail_json`，不锁表重写数据，不加表级 `CHECK`/`NOT NULL`，不会因存量脏行导致 `manage_database.py upgrade` 失败。
   - **升级顺序依赖**：必须先执行既有 `20261201_01` 与本次 `20261202_01` 迁移（先停服并 `pg_dump` 备份，再运行 `manage_database.py upgrade`）。
2. **PostgreSQL 运行与历史 SQLite 归档**：
   - 后端要求 PostgreSQL 连接和当前 Alembic revision。历史 SQLite 导入独立运行，旧文件只作为来源或备份。纯规则测试可脱离数据库运行。
3. **测试回归对齐**：
   - 需同步更新 `test_asset_ledger.py`（`REGISTRY_VERSION == 5`、`make_run` 夹具补齐合法 `系统信息` 第 2 行、保留 `_is_certificate_example` 兼容包装）、`test_certificate_assets.py`（断言对齐新证书四必填与空表不适用口径），并确保 `test_review_pipeline_concurrency.py`、`test_os_review.py`、`test_recheck_service.py`、`test_monitor_command_service.py` 全绿。
4. **文档同步**：
   - 更新 `docs/asset-ledger-integration.md`（新增 `validation_failed` 状态、`error_detail`、`sheet_aliases`、`validation_rules` Schema、错误码列表及 `REGISTRY_VERSION=5`）与 `README.md` 相关条目。

---

## 7. 留给实施者的裁量空间（Left to the Builder）

- `validation.py` 内部数据类（`dataclass`）命名、辅助正则组织方式与单表人类可读摘要句式的微调。
- `orchestrator.py` 在实现 D16 文件定位（精确匹配优先 + 唯一前缀回退）和表头宽松映射 helper 时的具体函数拆分。
- 单元测试文件拆分方式（新建 `backend/tests/test_asset_workbook_validation.py` 集中覆盖 16 表规则，并在现有集成测试文件中补充回归用例）。

---

## 8. 验收标准（Acceptance Criteria）

1. **整簿必填与域一致性**：`系统信息` 第 2 行缺 `系统名称`、`所属域`、填非法域（如 `BM域`/`P域`/`TBD`）或主域与允许域冲突（如显式 B 域填 `M域OA类`）时，台账同步拒收该 `assets` 工作簿全部子表且不破坏已有 `active` 记录；审核「资产配置管理」必判 `failed` 并指明原因；未显式指定域且探测为 `BM`（含历史 `review_domain=None, domain="BM"` 复审）时允许 B 域与 M 域不误杀。
2. **系统等级留空 & 未涉及清单（两层门控验收）**：
   - **导入与投影层**：`系统等级` 留空且仅填写 `系统信息` 第 2 行的极简资产表，台账同步成功（`system_profile` 为 `ready`，未涉及清单置 `absent` 或 `ready` 0 行，检索 `assets_status` 为 `ready`）。
   - **审核层**：`系统等级` 留空不触发缺失/扣分/预警；未涉及资产子表所绑定的 `optional_fields` 及无中间件时的 `中间件路径`、纯容器时的 `IP地址` 自动免检/置 `不适用`（零扣分零预警），同时仍保留交维质量审核对拓扑图与运行状态/责任人等核心管理项的核查。
3. **全部 6 类必填表 + 条件必填**：责任信息缺 `层级`、物理主机缺 `主机名`、云主机/数据库缺 `名称`、容器表缺 `集群名称`/`命名空间`/`服务名称` 或填镜像明细却缺 `镜像名称`（含 `replica_count=0` 场景）、网络映射缺 `IP网段`、证书清单有真实行却缺 `域名`/`证书类型`/`部署组件`/`服务器` 任一项时，导入整表原子拒收（`validation_failed` + 精确 `error_detail`）且审核阻断并列出工作表、行号、缺失字段（且证书违规不叠加 `-1` 可选扣分、不产生伪冲突告警）。
4. **全部 6 类至少填一项表（两层门控验收）**：设备清单总览、接口信息、文件系统规划、用户规划、中间件清单、数据库源清单每行全缺标识时，导入与审核程序校验均阻断（`ANY_OF_FIELD_MISSING`）；仅填其中一项时，导入层成功入库（降级 `source_row` 键）且审核程序必填校验通过并在 `suggestions` 给出补齐同组字段的温和建议（接口检查项的交维业务质量审核仍按原规则核对接口名称/类型/用途/URL）。
5. **容器双来源、边界状态与官方模板零误报**：仓库 `resources/material-templates/` 下全部现有 BM/S/容器/OS ZIP（含 `1.1 交维设备清单-2.xlsx`）与最新 `5.1/8.1 系统资产表.xlsx` 模板文件经提取与校验均不产生示例行或分组小标题行（含 R3）的误报；同包双容器表同时有实质数据时稳定触发 `DUPLICATE_K8S_SOURCE`（含 `assets` 前置失败并存、`monitor_command_service` 多域合并按域分桶隔离冲突）；内嵌容器表头损坏时显性报 `HEADER_MISMATCH`。
6. **API、目录契约与 S-OS**：`/table-catalog` 按 D19 固定 6 键 Schema 返回 `sheet_aliases` 与 `validation_rules`；台账 `POST`/`PATCH` 违反上述规则返回 `422 ASSET_RECORD_VALIDATION_FAILED`，`/inactivate` 仍可下线历史脏行；`S-OS` 共用三表遵循同一行级规则，且非标夹具（如 `test_os_review.py`）零误杀。
