# 资产表格必填与导入校验规则完善实施方案

> **关联设计方案**：[2026-12-01-asset-workbook-validation-rules-design.md](../specs/2026-12-01-asset-workbook-validation-rules-design.md)
>
> **状态**：用户已授权实施。优先执行关联设计中的「实施前修订」。
> **实施范围**：仅后端校验引擎、解析快照、台账同步/迁移/API、审核流水线/规则配置、下游检索与监控命令适配、全量自动化测试与文档同步。不修改现有前端交互组件，不在开发阶段私自升级本地/生产业务数据库。

---

## 1. 实施总览与阶段依赖

```
Phase 1: 纯函数校验引擎 SSOT（validation.py + 16 表规则单测）
    │
    ▼
Phase 2: 解析层、注册表与数据库迁移（workbook_extraction_service.py + registry.py + 20261202_01）
    │
    ├──► Phase 3: 台账同步、检索投影与 HTTP API（sync.py + projection.py + asset_ledger_router.py）
    │
    └──► Phase 4: 审核流水线、规则配置与下游消费（rules.json + orchestrator.py + recheck_service.py + ai_decision.py + asset_index.py + monitor_command_service.py）
              │
              ▼
Phase 5: 回归测试对齐、实库验证、模板全量巡检与文档更新
```

### 涉及文件清单

| 类型 | 文件路径 | 核心改动 |
|---|---|---|
| **新建** | `backend/services/asset_ledger/validation.py` | 纯 Python 零 DB/AI 依赖校验引擎（SSOT，实现 `D1–D3, D5, D8, D14, D19`） |
| **新建** | `backend/migrations/versions/20261202_01_asset_validation_details.py` | Alembic 迁移：`down_revision="20261201_01"`，为 `asset.asset_ledger_workbook_instances` 新增可空 `error_detail_json TEXT`（`D9`） |
| **新建** | `backend/tests/test_asset_workbook_validation.py` | 覆盖全部 16 表规则、域解析、5 步非数据行过滤、K8S 双源与条件必填、官方模板零误报的独立单测 |
| **修改** | `backend/services/workbook_extraction_service.py` | `kind="assets"` 识别内嵌 `容器资产清单`/`容器K8S资产清单` 并走 `_parse_k8s_sheet`（损坏表头回退保留原表）；`_parse_k8s_sheet` 改用 5 步过滤不再按 `服务名称` 为空吞行（`D7, D8, D15`） |
| **修改** | `backend/services/asset_ledger/registry.py` | `REGISTRY_VERSION` 升至 `5`；`TABLES["k8s_service"]` 增加 `sheets=("容器K8S资产清单", "容器资产清单")`、`workbook="assets_or_k8s"`；16 表 `keys` 保持不变（`D7, D10`） |
| **修改** | `backend/services/asset_ledger/sync.py` | 新增 `assets` 整簿前置门控、单表全量预校验+原子拒收 `validation_failed`+`error_detail_json`、`k8s_service` 双源仲裁状态机、`system_operations` 空白区置 `absent`、`run_sync_job` 识别 `validation_failed`（`D2, D7, D9, D11, D15`） |
| **修改** | `backend/services/asset_ledger/projection.py` | B/M/S `required` 收敛为 `{"system_profile"}`；错误态集合加入 `"validation_failed"`（`D9, D11`） |
| **修改** | `backend/asset_ledger_router.py` | `/table-catalog` 增量返回 `sheet_aliases` 与固定 6 键 `validation_rules`；`/tables` 与 `/sync-status` 增量返回 `error_detail`；`POST`/`PATCH`（`FOR UPDATE` 合并）增加 `422 ASSET_RECORD_VALIDATION_FAILED` 校验，`/inactivate` 豁免（`D9, D12, D19`） |
| **修改** | `backend/rules.json` | BM/S「资产配置管理」移出 `系统等级`、`program_verified_fields` 扩展为 `["系统拓扑图","系统名称","所属域"]`、更新 `semantic_criteria`（保留全部既有测试断言短语）（`D4, D6, D13`） |
| **修改** | `backend/pipeline/orchestrator.py` | 透传 `review_domain`/`allowed_business_domains`；新增 `_validate_check_item_workbooks`（含 D16 文件定位与表头宽松映射）；实现证书三态、`_certificate_review_rule` 更新、条件免检（`中间件路径`/`IP地址`）及 `OPTIONAL_FIELD_SHEET_DEPS` 自动置 `"不适用"`；输出 `program_findings` 与 `workbook_validation`（`D4, D5, D6, D13, D14, D16, D17`） |
| **修改** | `backend/services/recheck_service.py` | 修复第 97 行 `pipeline_runner` 调用：域明确时按签名兼容透传 `requested_domain`，历史 `review_domain=None, domain="BM"` 保持 `None` 走 `("B","M")` 宽容（`D14`） |
| **修改** | `backend/pipeline/ai_decision.py` | `make_decision` 新增可选参数 `program_findings` 并注入 `_build_decision`/`_fallback_decision`；`_finalize_decision:433` 豁免 `verified_by == "program"` 防伪冲突告警（`D6, D17`） |
| **修改** | `backend/services/asset_index.py` | `KINDS` 新增 `"容器资产清单": "container"`、`"容器K8S资产清单": "container"`（`D7`） |
| **修改** | `backend/services/monitor_command_service.py` | `kind == "assets"` 支持容器 Sheet；按 `source_review_domain` 分桶执行双源仲裁，冲突域跳过容器命令并输出顶层 `warnings`（`D7, D18`） |
| **修改** | `backend/tests/test_asset_ledger.py`、`test_certificate_assets.py`、`test_workbook_extraction.py`、`test_monitor_command_service.py`、`test_review_pipeline_concurrency.py`、`test_os_review.py`、`test_review_tasks.py` | 对齐 `REGISTRY_VERSION=5`、新证书口径，并补充全链路单测与 PostgreSQL 集成测试 |
| **修改** | `docs/asset-ledger-integration.md`、`README.md` | 同步状态枚举、错误码、`error_detail`、`validation_rules` Schema 与迁移步骤 |

> **工作区保护提示**：当前工作区已存在用户未提交的 `20261201_01_updated_asset_template_fields.py`、`topology_image.py` 及前端 `WorkloadView.vue`/`workload.js`/`App.vue` 改动，实施过程中**严禁回滚或覆盖这些既有未提交变更**。

---

## 2. 分阶段详细实施步骤

### Phase 1：纯函数校验引擎 SSOT（`backend/services/asset_ledger/validation.py`）

**目标**：建立无 SQLAlchemy、无 FastAPI、无 OpenAI 依赖的确定性校验核心，供解析、同步、API、审核、监控命令五处共用。

#### Task 1.1：创建 `backend/services/asset_ledger/validation.py`
1. **常量与数据结构定义**：
   - `MAX_STORED_VIOLATIONS = 50`
   - `SUPPORTED_BUSINESS_DOMAINS = ("B", "M", "S")`
   - `K8S_SHEET_ALIASES = ("容器K8S资产清单", "容器资产清单")` 与规范化集合 `K8S_SHEET_ALIAS_SET = {normalize_header(name) for name in K8S_SHEET_ALIASES}`
   - `IMAGE_DETAIL_FIELDS = ("image_registry", "deployment_method", "replica_count", "image_version", "online_at")`
   - `SEQUENCE_ONLY_TABLES = {"asset_overview", "interface", "certificate"}`
   - `K8S_CORE_DEPLOYMENT_FIELDS = ("cluster_name", "namespace_name", "service_name", "mapped_port", "image_name", *IMAGE_DETAIL_FIELDS)`
   - 定义 `TABLE_VALIDATION_RULES: dict[str, dict]`（覆盖全部 16 张 `TABLES`）：
     - `system_profile`：`workbook_required=True, optional_when_empty=False, required_fields=("system_name", "business_domain"), any_of_groups=(), conditional_required=(), domain_constraints={"field": "business_domain", "supported_domains": ["B", "M", "S"], "allow_subcategories": True, "must_match_review_domain": True}`
     - 6 张单表每条必填：
       - `system_operations`：`required_fields=("operation_level",)`
       - `physical_host`：`required_fields=("host_name",)`
       - `cloud_host`：`required_fields=("host_name",)`
       - `database_server`：`required_fields=("server_name",)`
       - `network_mapping`：`required_fields=("ip_network",)`
       - `certificate`：`required_fields=("domain_name", "certificate_type", "deployed_component", "server_name")`
     - 容器表必填 + 条件必填：
       - `k8s_service`：`required_fields=("cluster_name", "namespace_name", "service_name")`, `conditional_required=({"when_any_present": list(IMAGE_DETAIL_FIELDS), "require_fields": ["image_name"], "code": "CONDITIONAL_REQUIRED_FIELD_MISSING", "description": "填写镜像明细时还须填镜像名称"},)`
     - 6 张每行至少填一项标识：
       - `asset_overview`：`any_of_groups=({"fields": ["host_name", "sequence_no"], "recommend_all": True},)`
       - `interface`：`any_of_groups=({"fields": ["interface_name", "sequence_no"], "recommend_all": True},)`
       - `filesystem_plan`：`any_of_groups=({"fields": ["host_or_group", "mount_path"], "recommend_all": True},)`
       - `user_plan`：`any_of_groups=({"fields": ["host_or_group", "account_name"], "recommend_all": True},)`
       - `middleware`：`any_of_groups=({"fields": ["middleware_name", "server_name"], "recommend_all": True},)`
       - `database_source`：`any_of_groups=({"fields": ["module_name", "server_name", "database_user"], "recommend_all": True},)`
     - S-OS 专属表（保持原状）：
       - `os_device`、`os_host_account`：全部规则列表为空，`workbook_required=False, optional_when_empty=True, domain_constraints=None`。
2. **有效值与非数据行过滤（实现 4.3 节 5 步顺序）**：
   - `is_effective_value(value) -> bool`：
     - `None` 或 `isinstance(value, (dict, list))` 返回 `False`；
     - `bool` 之外的数值（含 `0`、`0.0`）转为字符串 `"0"` 返回 `True`；
     - NFKC + `.strip()` 后为空返回 `False`；
     - 命中示例标记（`"【示例】"` / `"模板示例"`）、空声明正则 `^(?:无|暂无|不涉及|不适用|没有|空|n/?a|none|null|-+|—+)$`（不区分大小写）、纯占位正则 `^(?:x{2,}|tbd|todo|待填写|待补充|待确认|待定|示例|example)(?:[._-].*)?$`（不区分大小写，兼容 `"xx.example.com"`）返回 `False`；其余返回 `True`。
   - `is_example_row(values) -> bool`：任意单元格字符串包含 `"【示例】"` 或 `"模板示例"`。
   - `is_ignorable_row(table_code, raw_values, business_dict=None) -> bool`：严格按步骤 ① 全空 → ② 示例行 → ③ 全非空单元格均不满足 `is_effective_value` → ④ `SEQUENCE_ONLY_TABLES`（仅 `sequence_no` / Col 0 非空，其余业务列无任何有效值）→ ⑤ `k8s_service` 分组小标题行（5a：`category` 规范化等于 `"分类"` 且核心部署列全无有效值；5b：除 `category` 与 `purpose` 外其余 17 列全部为空/空白）短路判定。
   - `is_ignorable_k8s_matrix_row(headers, values) -> bool`：面向 `_parse_k8s_sheet` 与 `monitor_command_service` 的矩阵行便捷包装（按 `normalize_header` 将 `headers` 映射到 `k8s_service` 业务键后复用 `is_ignorable_row("k8s_service", values, business)`）。
   - `is_k8s_sheet_name(name) -> bool`：`normalize_header(name) in K8S_SHEET_ALIAS_SET`。
3. **所属域解析与校验（实现 D3 + D14）**：
   - `parse_business_domain(raw) -> Literal["B", "M", "S"] | None`：NFKC + strip，长度 > 64 或不满足 `is_effective_value` 返回 `None`；匹配 `^(B|M|S)$` 或 `^(B|M|S)域(?:[\s\-_/·—–]*([\u4e00-\u9fffA-Za-z0-9()（）\-_/·]+))?$`（忽略大小写）；若含细分类后缀，校验后缀非纯符号且通过 `is_effective_value`；返回大写 `"B"|"M"|"S"`。
   - `validate_business_domain(raw, *, expected_domain=None, allowed_domains=None) -> dict`：
     - 返回 `{"valid": bool, "parsed_domain": str | None, "code": str | None, "message": str | None}`；
     - 缺失/空占位 → `code="WORKBOOK_REQUIRED_INFO_MISSING"`；
     - `parse_business_domain` 为 `None` → `code="BUSINESS_DOMAIN_INVALID"`；
     - 目标允许域集合 `target_domains = tuple(allowed_domains) if allowed_domains is not None else ((expected_domain,) if expected_domain else None)`；若存在且 `parsed_domain not in target_domains` → `code="BUSINESS_DOMAIN_MISMATCH"`。
4. **单行、单表、整簿校验与目录序列化 API**：
   - `validate_record(table_code, record, *, row_number=None, sheet=None, expected_domain=None, allowed_domains=None, strict_domain=True) -> tuple[list[dict], list[dict]]`：
     - 返回 `(violations, advisories)`；
     - 依次校验 `required_fields`（`REQUIRED_FIELD_MISSING`，其中 `system_profile` 使用 `WORKBOOK_REQUIRED_INFO_MISSING` + `validate_business_domain`）、`conditional_required`（`CONDITIONAL_REQUIRED_FIELD_MISSING`）、`any_of_groups`（全缺报 `ANY_OF_FIELD_MISSING`；部分填写生成温和 `advisory` 建议填齐同组字段）；
     - 所有字段中文标签从 `TABLES[table_code]["fields"]` 查表获取。
   - `validate_table_rows(table_code, mapped_rows, *, sheet=None, expected_domain=None, allowed_domains=None) -> dict`：
     - `mapped_rows` 为 `list[tuple[int, dict]]`（`(row_number, business_dict)`）；
     - 聚合全部 `violations` 与 `advisories`，返回统一结果对象：`{"ok": bool, "error_code": str | None, "error_detail": dict | None, "violations": list[dict], "advisories": list[dict], "row_count": int}`；
     - `build_error_detail(violations, summary_prefix=None) -> dict` 按 4.5 节契约截断至 `MAX_STORED_VIOLATIONS = 50`，附 `summary`、`total_violations`、`truncated`、`violations`。
   - `validate_assets_workbook_preflight(sheets_or_comparison, *, expected_domain=None, allowed_domains=None, strict_headers=True) -> dict`：
     - 查找 `系统信息` 表，校验第 1 行表头（`strict_headers=True` 时走 `HEADER_VARIANTS["system_profile"]`，审核层宽松模式允许按列名映射）、存在第 2 行且非示例/占位、第 2 行 `system_name` 有效 + `business_domain` 通过 `validate_business_domain`；
     - 返回 `{"ok": bool, "error_code": str | None, "error_detail": dict | None, "system_name": str | None, "business_domain": str | None, "parsed_domain": str | None, "system_level": str | None, "sheet_name": str | None}`（顺带提取 `system_level` 供审核层按需写入 `extracted` 保全 `handover_profile` 预填能力）。
   - `catalog_validation_rules(table_code) -> dict` 与 `table_sheet_aliases(table_code) -> list[str]`：严格输出 D19 固定 6 键 JSON 结构。

#### Task 1.2：编写 `backend/tests/test_asset_workbook_validation.py`（Phase 1 首批单测）
- 覆盖：`parse_business_domain` 与 `validate_business_domain` 全部正反例（含全角 `Ｂ域大数据`、`BM域`、`P域`、`allowed_domains=("B","M")`）；
- 覆盖：`is_effective_value`（含 `0`、`0.0`、空声明、纯占位、`xx.example.com`）与 5 步 `is_ignorable_row`（含 `certificate` 仅填备注行不被跳过、`asset_overview`/`interface` 纯序号行跳过、填序号+用途保留、`k8s_service` R3 仅 Col 10 `功能用途` 有值跳过、`分类` 行跳过）；
- 覆盖：全部 16 张表的 `validate_record` / `validate_table_rows` 正反例、条件必填 `replica_count=0` 触发 `image_name` 必填、50 条截断逻辑、`/table-catalog` 6 键 Schema 序列化。

**Phase 1 验证命令**：
```powershell
python -m unittest backend/tests/test_asset_workbook_validation.py -v
```

---

### Phase 2：解析快照层、注册表升级与 Alembic 迁移

**目标**：打通 `8.1/5.1` 内嵌 `容器资产清单` 的双行表头解析、修复 `_parse_k8s_sheet` 静默吞行、升级 `REGISTRY_VERSION=5` 并新增 `error_detail_json` 迁移脚本。

#### Task 2.1：更新 `backend/services/workbook_extraction_service.py`
1. 在 `parse_workbook(..., kind=...)`（约第 165–200 行）：
   - 对 `kind == "assets"`，若 `validation.is_k8s_sheet_name(sheet.title)`：
     - 调用 `table = _parse_k8s_sheet(sheet.title, matrix)`；
     - **若 `table is not None`**：写入 `sheets.append(table)`、`comparison.append(table)`，同时将非示例行加入 `summary`（参与系统资产概述生成），然后 `continue`；
     - **若 `table is None`（D15 损坏表头回退）**：不 `continue` 丢弃，继续走常规原始表构建逻辑（保留 `headers = matrix[0] if matrix else []` 与非空 `rows` 进入 `sheets` 和 `comparison`），让下游 `sync.py` 明确识别 `HEADER_MISMATCH`。
2. 重构 `_parse_k8s_sheet(name: str, matrix: list[list]) -> dict | None`（约第 822–839 行）：
   - 放宽表头行定位的空白/NFKC 容差：使用 `normalize_header` 查找同时包含 `"服务名称"` 和 `"集群名称"` 的行 `header_index`。
   - 对齐列宽：按常规表口径裁剪尾部全 `None` 列，避免空尾列影响表头匹配，同时保留含非空值的额外列以维持 `ROW_WIDTH_MISMATCH` 检查。
   - **删除**原第 834–835 行按 `服务名称` 为空跳过行的代码；改为调用 `validation.is_ignorable_k8s_matrix_row(headers, values)` 过滤空行、`【示例】` 行、纯占位行、`分类` 行及 R3 分组小标题行，**保留所有实质数据行与半填违规行**。

#### Task 2.2：更新 `backend/services/asset_ledger/registry.py`
1. `REGISTRY_VERSION = 4` → `REGISTRY_VERSION = 5`。
2. `TABLES["k8s_service"]` 调整为：
   - `"workbook": "assets_or_k8s"`
   - `"sheet": "容器K8S资产清单"`（保留主展示名不变）
   - `"sheets": ("容器K8S资产清单", "容器资产清单")`（新增别名元组）
3. `WORKBOOK_TABLES`：
   - 保持 `"assets"`、`"interfaces"`、`"devices"`、`"accounts"` 列表清晰；由于 `k8s_service` 在 B/M/S 域需双源联合仲裁，从 `WORKBOOK_TABLES["k8s"]` 改由 `sync.py` 专门调度（或保留 `WORKBOOK_TABLES["k8s"] = ("k8s_service",)` 供只读元数据兼容，在 `sync.py` 主循环跳过 `k8s_service` 并在循环末统一调用 `_sync_k8s_dual_source(...)`——推荐后者，零破坏任何外部引用 `WORKBOOK_TABLES` 的代码）。
4. 保持全部 16 张表的 `keys` 与 `db_columns` 100% 不变。

#### Task 2.3：新建 Alembic 迁移 `backend/migrations/versions/20261202_01_asset_validation_details.py`
1. 头部元数据：
   ```python
   revision = "20261202_01"
   down_revision = "20261201_01"
   branch_labels = None
   depends_on = None
   ```
2. `upgrade()`（仅 PostgreSQL 执行，SQLite 空操作，与 `20261201_01` 风格完全一致）：
   - 查询 `information_schema.columns` 检查 `table_schema='asset' AND table_name='asset_ledger_workbook_instances' AND column_name='error_detail_json'`；
   - 不存在时执行 `op.add_column("asset_ledger_workbook_instances", sa.Column("error_detail_json", sa.Text(), nullable=True), schema="asset")`。
3. `downgrade()`：抛出 `RuntimeError("Downgrade is unsupported; restore from a verified backup.")`。

**Phase 2 验证命令**：
```powershell
python -c "import sys; sys.path.insert(0, 'backend'); from db.schema import migration_config; from alembic.script import ScriptDirectory; assert ScriptDirectory.from_config(migration_config()).get_heads() == ['20261202_01']"
python -m unittest backend/tests/test_workbook_extraction.py -v
```

---

### Phase 3：台账同步引擎、检索投影与 HTTP API

**目标**：落地整簿前置门控、单表原子拒收、双源容器全边界状态机、未涉及清单投影收敛以及 HTTP 写接口 `422` 校验。

#### Task 3.1：重构 `backend/services/asset_ledger/sync.py`
1. **新增校验异常与实例落库增强**：
   - 新增 `class LedgerValidationError(LedgerSyncError)`，携带 `detail: dict`（序列化写入 `error_detail_json`）。
   - 扩展 `_set_instance(..., error_detail: dict | None = None)`：
     - `INSERT ... ON CONFLICT DO UPDATE` 同步写入 `error_detail_json`（当 `status == "ready"` 或无错误明细时清为 `NULL`，`validation_failed` 时写入 `_canonical_json(error_detail)`）；
     - 返回字典增量包含 `"error_detail": error_detail`。
   - 保留 `_is_certificate_example(values)` 作为委托 `validation.is_ignorable_row("certificate", values)` 的薄包装函数（兼容 `test_asset_ledger.py:24` 既有导入）。
2. **`assets` 整簿前置门控（D2/D3）**：
   - 在 `sync_run()` 针对 `B/M/S` 域且 `assets` 快照处于 `status == "ready" and source_run_id == run.id` 且 `_path_matches(run, assets_snapshot, "assets")` 时，提前执行一次：
     `assets_preflight = validation.validate_assets_workbook_preflight(_json(assets_snapshot.comparison_json, []), expected_domain=business_domain(category), strict_headers=True)`。
   - 若 `not assets_preflight["ok"]`：
     - 对所有源自 `assets` 的子表（`WORKBOOK_TABLES["assets"]`）直接写入 `_set_instance(..., status="validation_failed", snapshot=assets_snapshot, sheet_name="系统信息", rows=[], error_code=assets_preflight["error_code"], error_detail=assets_preflight["error_detail"])`，**绝不触发任何写表或 `inactive`**；
     - `k8s_service` 交给 `_sync_k8s_dual_source` 结合 `assets_preflight` 按 D15 决策表独立裁决。
3. **`_sync_system_info` 空白责任区兼容（D11）**：
   - 当 `table_code == "system_operations"` 时，检查第 4 行及以下（`row_number >= 4`）是否全部无非空单元格；若全空直接返回 `_set_instance(..., "absent", snapshot, None, [], None)`，不再误报 `HEADER_MISMATCH`。
   - 保留既有表头在第 4 行的校验逻辑（若第 4 行起有内容但表头非 `层级`，仍报 `HEADER_MISMATCH`）。
4. **`_sync_rows` 行级全量预校验与原子拒收（D5/D8/D9）**：
   - 解析阶段：
     - 保留对额外非空列（`ROW_WIDTH_MISMATCH`）、敏感凭据列（`CREDENTIAL_FIELD_FORBIDDEN`）和未缓存公式（`FORMULA_WITHOUT_CACHED_VALUE`）的严格报错；
     - 先构造 `business` 字典，再统一调用 `validation.is_ignorable_row(table_code, values, business)` 过滤非数据行；
     - 收集所有实质数据行 `mapped_rows = [(row_number, business), ...]`；
     - **在执行任何 `INSERT`/`UPDATE`/`inactive` 之前**，调用 `validation.validate_table_rows(table_code, mapped_rows, sheet=sheet_name, expected_domain=business_domain(category))`；
     - 若 `not val["ok"]`，抛出 `LedgerValidationError(val["error_code"], table_code, val["error_detail"])`，由 `sync_run()` 外层 `except LedgerValidationError` 捕获（`db.begin_nested()` 自动回滚），写入 `_set_instance(..., status="validation_failed", ..., error_code=error.code, error_detail=error.detail)`，完好保留历史 `active` 记录。
     - 通过后再按既有逻辑计算 `asset.business_key()`、查 `DUPLICATE_BUSINESS_KEY` 并落库 + 对本次未出现的旧键置 `inactive`。
5. **`_sync_k8s_dual_source(db, system, run, category, assets_snapshot, k8s_snapshot, assets_preflight)`（D7/D15）**：
   - 严格按设计方案 4.4 节完整决策表处理 13 种组合：
     - 先分别解析 `assets` 内嵌容器 Sheet（按 `validation.is_k8s_sheet_name` 匹配，区分：无 Sheet / 正常解析无实质行 / 正常解析有实质行 / 损坏表头无实质行 / 损坏表头有实质行）和独立 `k8s` 快照状态（`None` / `ready` 有无实质行 / `stale`/`inherited`/`failed`/`schema_mismatch`）；
     - 查询历史 `asset_ledger_workbook_instances` 中 `k8s_service` 的 `source_file` 判断其历史上是否来自 `assets`（用于 D15 边界 ②：`assets` 为 `inherited`/`stale`/`failed` 且 `k8s` 为 `None` 时精确区分 `stale`/`failed` vs `absent`）；
     - 执行 D15 边界 ①（`assets` 前置失败 + 双源有数优先报 `DUPLICATE_K8S_SOURCE`，仅独立表有数放行独立表）、边界 ②、边界 ③（损坏表头回退处理），并对选中来源走 `_sync_sheet_rows`（含行级与条件必填校验）。
6. **`run_sync_job` 错误状态集合（D9）**：
   - 第 89 行 `has_errors` 判定扩展为 `{"schema_mismatch", "validation_failed", "failed", "stale"}`。

#### Task 3.2：更新 `backend/services/asset_ledger/projection.py`
1. 第 47 行 `required` 集合修改为：
   - 当 `index.review_domain == "S-OS"`：`{"os_device", "os_host_account"}`；
   - 其余（`B`/`M`/`S`）：`{"system_profile"}`（实现 D11，未填可选清单不再使检索索引常亮 `partial`）。
2. 第 49 行错误态集合扩展加入 `"validation_failed"`（`any(state_map.get(code) in {None, "absent", "failed", "schema_mismatch", "validation_failed", "stale"} for code in required) or any(row.status in {"failed", "schema_mismatch", "validation_failed", "stale"} for row in instances)`）。

#### Task 3.3：更新 `backend/asset_ledger_router.py`
1. `GET /api/asset-ledger/table-catalog`（D19）：
   - 每个 `tables[]` 条目增量新增：
     - `"sheet_aliases": table_sheet_aliases(code)`
     - `"validation_rules": catalog_validation_rules(code)`
2. `GET /api/asset-ledger/systems/{system_id}/domains/{review_domain}/tables`（同步影响 `/sync-status`）（D9）：
   - 每个 `items[]` 条目增量新增 `"error_detail": _loads_optional_json(state.get("error_detail_json"))`（列为空或未序列化为 dict 时返回 `None`）。
3. `_write(...)` 新增记录与更新记录校验（D12）：
   - 仅在 `operation in {"insert", "update"}` 执行校验；`operation == "inactivate"` 显式豁免。
   - 对 `insert`：
     - `target_row = {column: None for _, column in item["fields"]}` 并合并 `payload.changes`；
     - 若 `code == "system_profile"`：用 `system.system_alias or system.system_name` 构建待校验行，沿用数据库触发器。
   - 对 `update`：
     - 在 `lock_domain` 事务内先执行 `SELECT * FROM {table} WHERE id=:id AND system_id=:system AND review_domain=:domain FOR UPDATE`；
     - 若不存在或 `existing["version"] != payload.expected_version`，仍按既有契约返回 `409 ASSET_VERSION_CONFLICT`；
     - 将 `existing` 业务列与 `payload.changes` 合并得到完整 `target_row`。
   - 调用 `violations, _ = validation.validate_record(code, target_row, expected_domain=business_domain(category))`：
     - 若 `violations` 非空，抛出 `HTTPException(422, detail={"code": "ASSET_RECORD_VALIDATION_FAILED", "message": validation.summarize_violations(violations), "violations": violations})`。

**Phase 3 验证命令**（需连接隔离 PostgreSQL 测试实例或先跑无 DB 单测）：
```powershell
python -m unittest backend/tests/test_asset_ledger.py -v
```

---

### Phase 4：审核流水线、规则配置与下游消费适配

**目标**：消除 `rules.json` 与新规则的冲突、贯通 `review_domain` 透传、实现程序化工作簿校验与两层门控免检，并打通 `asset_index` 与 `monitor_command_service`。

#### Task 4.1：更新 `backend/rules.json`（D4/D6/D13）
针对 `domains` 含 `"BM"` 与含 `"S"` 的两条 `name == "资产配置管理"` 检查项：
1. **字段列表调整**：
   - 从 `critical_fields`、`optional_fields`、`required_fields` 中完全移除 `"系统等级"`（`global_synonyms["系统等级"]` 保留）。
   - `program_verified_fields` 从 `["系统拓扑图"]` 扩展为 `["系统拓扑图", "系统名称", "所属域"]`。
   - 保留 `中间件路径`、`IP地址`、`资产清单`、`系统拓扑图`、`使用状态`、`环境`、`转维情况`、`主管部门科室`、`厂商负责人联系方式` 在 `critical_fields`（保障交维业务质量审核与 `test_asset_ledger.py:91-104` 全绿）。
   - 保留 `证书清单`、`主机交维情况`、`映射IP` 在 `optional_fields`。
2. **`semantic_criteria` 更新**：
   - **完整保留**既有单测所断言的关键短语：`8.2/5.2 容器K8S资产表.xlsx`、`文件不存在时不得作为缺项或扣分理由`、`文件存在时必须检查其实际容器部署记录`、`不是实际部署证据`、`兼容新旧`、`新增列缺失`、`旧版表头可继续使用`。
   - 补充新规则条款：
     - 整份工作簿必填「系统信息」第 2 行的 `系统名称` 和 `所属域`（B域、M域、S域及细分类，且须与审核域一致）；`系统等级` 可以留空（留空不扣分不预警）；未涉及的资产清单可以不填。
     - 兼容嵌入在 `8.1/5.1 系统资产表.xlsx` 的「容器资产清单」工作表，双来源不得同时填写实质数据；每条容器记录须填写集群名称、命名空间、服务名称，填写镜像明细时还须填镜像名称。
     - 证书清单未涉及时可不填（不扣分不预警）；填写实际记录时每条须填域名、证书类型、部署组件、服务器。
     - 责任信息、物理主机、云主机/数据库及特殊服务器、网络映射及 6 张至少填一项标识表的填报规范。
   - 更新原第 4 条（“重点核对系统名称、所属域、系统等级...”），移除其中的“系统等级”要求。

#### Task 4.2：更新 `backend/pipeline/ai_decision.py`（D6/D17）
1. `make_decision(...)` 签名新增可选参数 `program_findings: list[dict] | None = None`（默认 `None`）。
2. 将 `program_findings` 规范化为标准 finding 列表（补齐 `verified_by="program"`, `blocking=True`, `certainty="confirmed"`）并透传给 `_build_decision(...)` 和 `_fallback_decision(...)`。
3. 在 `_build_decision(...)` 中，将规范化的 `program_findings` 直接并入 `_verified_semantic_findings(...)` 的结果（**绕过**原文子串验证裁剪与文本截断，避免超长工作簿截断导致程序发现被丢弃）；在 `_fallback_decision(...)` 中同样将 `program_findings` 传入 `_finalize_decision(..., semantic_findings=normalized_program_findings)`，确保 AI 服务不可用降级时硬性表格违规仍 100% 阻断。
4. 在 `_finalize_decision(...)`（第 433 行）的 `conflicting_semantic_findings` 过滤中新增 `and finding.get("verified_by") != "program"`（D17），彻底避免程序阻断提示触发伪冲突 `review_warnings`。

#### Task 4.3：更新 `backend/services/recheck_service.py`（D14）
1. 在 `recheck_failed_items`（第 97 行）：
   - 判定基准轮次域是否明确：`has_explicit_domain = bool(latest_run.review_domain) or (latest_run.domain in {"B", "M", "S", "OS", "S-OS"})`；
   - 若 `has_explicit_domain` 为 `True`，计算 `explicit_domain = stored_review_domain(latest_run.review_domain, latest_run.domain)`，使用 `inspect.signature(pipeline_runner)` 检查是否接受 `requested_domain` 或 `**kwargs`，支持时传递 `requested_domain=explicit_domain`；
   - 若 `latest_run.review_domain is None and latest_run.domain == "BM"`（历史旧数据），不传 `requested_domain`，交由 `orchestrator.run` 放行 `("B", "M")`。

#### Task 4.4：更新 `backend/pipeline/orchestrator.py`（D4/D5/D6/D13/D14/D16/D17）
1. **`review_domain` 与 `allowed_business_domains` 透传（D14）**：
   - 在 `run(...)` 中计算：
     ```python
     if requested_domain is not None:
         allowed_business_domains = (business_domain(review_domain),)
     elif domain == "BM":
         allowed_business_domains = ("B", "M")
     else:
         allowed_business_domains = ("S",)
     ```
   - `_run_check_items` 与 `_review_one_item` 仅新增默认值为 `None` 的可选关键字参数 `review_domain: str | None = None, allowed_business_domains: tuple[str, ...] | None = None`。
2. **文件定位与非标表容错 helper（D16）**：
   - `_locate_review_workbook(directory: str, rule_domain: str, kind: str) -> Path | None`：
     - 遍历检查项目录下 `.xlsx`（忽略 `~$` 前缀）；
     - 优先按 `TEMPLATES[rule_domain][kind]` 去空白大小写不敏感精确匹配；
     - 无精确命中时按 D16 安全前缀正则回退，**仅当候选数 `len == 1` 时返回**（支持 `1.1 交维设备清单-2.xlsx` 与 `8.1系统资产清单.xlsx`）。
   - `_map_sheet_rows_lenient(table_code, headers, rows)`：
     - 优先按 `HEADER_VARIANTS` 匹配；不匹配时按 `normalize_header` 对 `TABLES[table_code]["fields"]` 宽松映射；
     - 若该表规则依赖的目标列全部未命中（如 `test_os_review.py` 的 `["字段","值"]`），返回 `None` 表示安全跳过该表。
   - 调用 `parse_workbook` 时包裹 `try ... except (WorkbookExtractionError, OSError, zipfile.BadZipFile, ValueError)`，记日志并跳过，交由既有 `material_index.parse_errors` 处理；遇到未缓存公式单元格（`isinstance(raw, dict)`）在审核层视作 `None` 不崩溃。
3. **证书规则函数与三态契约（D17）**：
   - 保留 `_certificate_review_rule(rule: dict) -> dict` 函数名与签名，将追加文案更新为新四必填与空表不适用口径（同时保留 `"普通项"` 与 `"示例"` 关键词，与 `rules.json` 一致）。
   - 更新 `_set_certificate_sheet_presence(fields, docs, *, cert_validation=None)`：
     - 优先使用工作簿程序校验结果 `cert_validation`（无工作簿校验结果时仍保持对 `docs` 的单测兼容，但空表/无真实记录统一置 `value="不适用"`）；
     - 三态输出：
       1. 合规有实质行：`found=True, value="存在实际证书记录"`；
       2. 空表/未涉及/纯示例/纯占位：`found=False, value="不适用"`；
       3. 有实质行但缺四必填项：`found=True, value="存在实际证书记录（部分记录缺少必填字段）"`（不叠加 `-1` 可选扣分）。
4. **资产工作簿程序化校验器 `_validate_check_item_workbooks(...)`（D4/D6/D13/D16）**：
   - 定义 `OPTIONAL_FIELD_SHEET_DEPS: dict[str, tuple[str, ...]]`（精确按设计方案 5.4 节第 2 条 11 组映射）。
   - **BM/S `资产配置管理`**：
     - 解析并校验 `assets`（`8.1/5.1`）整簿前置门控（`系统信息` 第 2 行 `系统名称`、`所属域`）：
       - 覆盖 `extracted["系统名称"]`、`extracted["所属域"]`（匹配 `program_verified_fields`，有效则 `found=True` + 精准 `source`/`evidence`，缺失/非法/跨主域则 `found=False` + 具体错误原因）；
       - 若 `preflight["system_level"]` 有效，可选写入 `extracted["系统等级"]`（含完整 `source`/`evidence`）以保全 `handover_profile` 预填能力；留空时不写入任何条目。
     - 逐表校验 `assets` 下所有非跳过业务子表（含内嵌容器表）以及可选独立 `k8s`（`8.2/5.2`）：
       - 执行双源容器仲裁，双侧同时有实质行生成 `DUPLICATE_K8S_SOURCE` 阻断发现，并同时汇报两表各自违规行；
       - 记录每个子表的 `substantive_row_count` 供免检使用。
     - **条件免检（D4）**：
       - 若 `middleware` 实质行数为 0 且 `extracted.get("中间件路径", {}).get("found") is not True` → 自动补写 `found=True, value="不涉及（未登记实际中间件记录）", source=..., evidence=..., confidence="high"`；
       - 若 `physical_host`/`cloud_host`/`database_server` 实质行数均为 0 且存在有效 `k8s_service` 实质行且 `extracted.get("IP地址", {}).get("found") is not True` → 自动补写 `found=True, value="不涉及（纯容器部署，未登记主机清单）", source=..., evidence=..., confidence="high"`。
     - **未涉及子表 `optional_fields` 自动免扣分（D13）**：
       - 遍历 `OPTIONAL_FIELD_SHEET_DEPS`：当 `field in rule.get("optional_fields", [])` 且所依赖的全部 `table_codes` 实质行数均为 0 且 `extracted.get(field, {}).get("found") is not True` 时，设为 `{"found": False, "value": "不适用", "source": ..., "evidence": "对应资产子表未涉及/无实际记录", "confidence": "high"}`。
   - **BM `统一服务台` / S `系统故障处理服务`**：定位 `interfaces` 工作簿校验 `interface` 表（`接口名称`、`序号` 至少填一项）。
   - **S-OS `交维设备清单`**：定位 `devices` 工作簿（含 `1.1 交维设备清单-2.xlsx`）校验共用三表（`filesystem_plan`、`user_plan`、`network_mapping`），按表头宽松映射处理非标表。
   - **聚合输出**：
     - 硬性违规转 `program_findings`（按表聚合或按条输出，每条 `blocking=True, certainty="confirmed", verified_by="program"`，清楚列明工作表、行号、缺失字段）传入 `make_decision(..., program_findings=program_findings)`；
     - 在 `decision` 上附加 `decision["workbook_validation"]`（包含 `status`、`violations`、`advisories`、`k8s_source`），并将硬性违规整改建议置顶、同组标识未填齐温和建议追加至 `suggestions` 末尾。

#### Task 4.5：更新下游消费模块（D7/D18）
1. **`backend/services/asset_index.py`**：`KINDS` 新增 `"容器资产清单": "container"`、`"容器K8S资产清单": "container"`。
2. **`backend/services/monitor_command_service.py`**：
   - 将容器行收集拆分为独立分桶仲裁阶段：
     - 同时扫描 `workbooks["assets"]` 中满足 `validation.is_k8s_sheet_name(sheet["name"])` 的 Sheet 与 `workbooks["k8s"]` 中含 `("集群名称", "命名空间", "服务名称")` 的 Sheet；
     - 对每个 `row` 使用 `validation.is_ignorable_k8s_matrix_row(headers, values)` 过滤非数据行，并按 `domain_key = row.get("source_review_domain") or extractions.get("review_domain") or "__default__"` 归入 `assets_rows[domain_key]` 与 `k8s_rows[domain_key]`；
     - 逐 `domain_key` 仲裁：仅一侧非空时将该侧行交 `_container_row`；两侧均非空时跳过该域容器命令生成，向 `top_warnings` 追加 `{"code": "DUPLICATE_K8S_SOURCE", "review_domain": domain_key, "category": "container", "message": "同一材料域同时在系统资产表和容器K8S资产表中填写了容器记录，已跳过冲突域的容器监控命令生成，请仅保留一份来源。"}`；
   - 仅当 `top_warnings` 非空时在返回体附带 `"warnings": top_warnings`（无冲突时返回键集合与既有版本完全一致）。

**Phase 4 验证命令**：
```powershell
python -m unittest backend/tests/test_certificate_assets.py backend/tests/test_monitor_command_service.py backend/tests/test_review_pipeline_concurrency.py backend/tests/test_os_review.py backend/tests/test_review_tasks.py backend/tests/test_asset_semantics.py backend/tests/test_review_semantic_severity.py -v
```

---

### Phase 5：回归测试补全、官方模板巡检与文档更新

**目标**：验证所有新旧测试全绿、隔离 PostgreSQL 迁移与写入全绿、全仓库官方模板零误报，并同步对接文档。

#### Task 5.1：补充与对齐自动化测试
1. **`backend/tests/test_asset_workbook_validation.py`**（补充集成场景）：
   - 全仓库官方模板巡检用例：遍历 `resources/material-templates/` 下全部 `5.1/8.1 *.xlsx` 与全部 5 个 `.zip`（BM/S/容器/OS，含 `1.1 交维设备清单-2.xlsx`），断言解析、非数据行过滤与行级校验**零误报**（官方空模板的 `系统信息` 示例行/空行行为显式断言）；
   - `orchestrator` 审核端到端用例（Mock AI）：
     - 缺 `系统名称` / 非法 `所属域` / 跨主域 → `failed` 且 `critical_semantic_findings` 含程序发现；
     - 极简资产表（`系统等级` 留空、未涉及子表为空）→ 无 `系统等级` 扣分、未涉及子表 `optional_fields` 置 `"不适用"` 零扣分、无中间件免检 `中间件路径`；
     - 纯容器系统（内嵌 `容器资产清单`）→ 免检 `IP地址`、`中间件路径`，缺 `镜像名称`（`replica_count=0`）阻断；
     - 证书清单三态（空表零扣分 / 合规通过 / 缺四必填阻断且不叠加 `-1` 扣分、无 `review_warnings` 伪冲突）；
     - 6 张至少填一项表（全缺阻断 / 仅填一项审核程序校验通过并出温和 `suggestions`）；
     - 未显式指定域且探测为 `BM`（含 `recheck_service.recheck_failed_items` 历史 `review_domain=None, domain="BM"` 与显式 `M` 域复审）不误杀 M 域包；
     - `ai_decision` AI 降级（`_fallback_decision`）时 `program_findings` 仍阻断；
     - S-OS 含 `1.1 交维设备清单-2.xlsx` 校验共用三表，同时 `test_os_review.py` `["字段","值"]` 安全跳过。
2. **`backend/tests/test_asset_ledger.py`**（SQLite + 隔离 PostgreSQL 实库测试）：
   - 更新 `REGISTRY_VERSION == 5` 断言；更新 `make_run` 夹具补齐合法 `系统信息` 第 2 行；
   - 新增测试用例：
     - `assets` 整簿前置失败（缺系统名/非法域/跨主域）拒收 `assets` 全部子表且**保留历史 `active` 行**，同轮 `interfaces` 与独立 `k8s` 正常同步不连坐；
     - 单表含 1 条违规行时整表原子回滚置 `validation_failed`，写入 `error_detail_json`，保留历史 `active` 行；
     - `k8s_service` 全部双源仲裁分支（仅内嵌 / 仅独立 / 双源冲突 `DUPLICATE_K8S_SOURCE` / `assets` 前置失败并存 / `assets` `inherited`&`stale` / 内嵌表头损坏）；
     - `system_operations` 空白区置 `absent`；极简资产表同步后 `projection.py` 计算 `assets_status == "ready"`；
     - `/table-catalog` 校验 `sheet_aliases` 与固定 6 键 `validation_rules`；`/tables` 与 `/sync-status` 校验 `error_detail`；
     - `POST`/`PATCH` 违反各表规则返回 `422 ASSET_RECORD_VALIDATION_FAILED`，`/inactivate` 仍可正常失效存量脏行。
3. **`backend/tests/test_certificate_assets.py`**：
   - 更新第 23 行断言：空表/示例行 `found=False` 且 `value="不适用"`；
   - 更新第 39 行断言：对齐新版 `_certificate_review_rule` 文案；新增四必填违规用例。
4. **`backend/tests/test_workbook_extraction.py`**：
   - 新增内嵌 `容器资产清单` 解析用例、缺 `服务名称` 半填行不被吞用例、官方模板 R3 分组行继续过滤用例、损坏表头回退保留原表用例。
5. **`backend/tests/test_monitor_command_service.py`**：
   - 新增 `assets` 内嵌容器表生成 `kubectl` 命令用例、`review_domain="all"` 多域混合（B 域内嵌 + S 域独立）互不干扰用例、同域双源冲突跳过冲突域并附顶层 `warnings` 用例。

#### Task 5.2：更新项目文档
1. **`docs/asset-ledger-integration.md`**：
   - 更新 `registry_version` 说明至 `5`；
   - 记录实例新状态 `validation_failed`、接口新增字段 `error_detail`、`sheet_aliases`、`validation_rules` 固定 6 键 Schema、全部 8 个新增错误码及 API `422 ASSET_RECORD_VALIDATION_FAILED` 契约。
2. **`README.md`**：
   - 在资产表格规则 / 台账同步说明处补充 2026-12-01 资产表必填与双来源容器表要点。

#### Task 5.3：最终全量验证清单
在代码实现完成后，按以下顺序运行完整验证并留存实测结果：
```powershell
# 1. Alembic 单头校验
python -c "import sys; sys.path.insert(0, 'backend'); from db.schema import migration_config; from alembic.script import ScriptDirectory; assert ScriptDirectory.from_config(migration_config()).get_heads() == ['20261202_01']"

# 2. 核心与回归测试（纯逻辑和隔离测试夹具）
$env:PYTHONPATH = "backend;backend/tests"
python -m unittest backend/tests/test_asset_workbook_validation.py backend/tests/test_workbook_extraction.py backend/tests/test_certificate_assets.py backend/tests/test_monitor_command_service.py backend/tests/test_review_pipeline_concurrency.py backend/tests/test_os_review.py backend/tests/test_review_tasks.py backend/tests/test_asset_semantics.py backend/tests/test_review_semantic_severity.py backend/tests/test_handover_prefill.py -v

# 3. 隔离 PostgreSQL 实库迁移 + 台账同步/投影/API 测试（若环境配置了 POSTGRES_TEST_ADMIN_URL）
$env:POSTGRES_TEST_ADMIN_URL = "<isolated-pg-admin-url>"
python -m unittest backend/tests/test_asset_ledger.py backend/tests/test_database_migration_cli.py -v
```

---

## 3. 上线与数据库升级指引（实施完成后执行）

> **注意**：当前本地/服务器 PostgreSQL 若停留在 `20261106_01`，上线本次改动时将依次应用 `20261201_01` 与 `20261202_01` 两个迁移版本。

1. 停止正在运行的后端服务进程。
2. 对 PostgreSQL 执行完整 `pg_dump` 逻辑备份并校验备份文件可用。
3. 执行数据库结构升级：
   ```powershell
   python backend/scripts/manage_database.py upgrade
   ```
4. 校验当前版本到达 `20261202_01` 且 `asset.asset_ledger_workbook_instances` 已包含 `error_detail_json` 列。
5. 重启服务并抽检：
   - `GET /api/asset-ledger/table-catalog?domain=B` 返回 `registry_version: 5` 与 `validation_rules`；
   - 上传 1 份合法极简资产包与 1 份含违规行资产包，确认审核报告与后台台账状态完全一致。

---

## 4. 风险与回滚预案

| 风险点 | 缓解措施 | 回滚策略 |
|---|---|---|
| 存量数据与数据库版本 | 迁移只增加可空错误详情列，失效操作保留兼容。 | 回退代码时恢复经过验证的升级前 PostgreSQL 备份，确认 revision 与代码匹配后启动。 |
| 审核层误杀历史非标表或 M 域复审包 | D14 引入 `allowed_business_domains`（未显式指定域的 BM 包与历史 `BM` 复审放行 `B`/`M`）；D16 对表头宽松映射且缺目标列安全跳过。 | 按需调整 `validation.py` 正则或 `orchestrator.py` 的前缀回退白名单，无需改库。 |
| 同包双容器表迁移期用户误同时填写两表 | 明确报 `DUPLICATE_K8S_SOURCE` 并同时指出两表各自违规行，台账保留历史有效记录不误清空，监控命令仅跳过冲突域并附告警。 | 用户清空任一侧容器表后重新上传即可恢复同步。 |
