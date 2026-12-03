"""Apply the ledger's row rules to workbooks selected for review."""
from services.asset_ledger import validation
from services.asset_ledger.registry import CURRENT_HEADERS, NEW_OS_TABLES, TABLES, WORKBOOK_TABLES
from services.material_workbooks import TEMPLATE_VERSION
from services.topology_image import TOPOLOGY_SHEET


def profile_sheet(workbook):
    return validation.find_sheet(workbook.get("comparison", []), "system_profile") or {}


def inferred_domain(workbook):
    profile = validation.inspect_table(profile_sheet(workbook), "system_profile")
    if profile["rows"] and not profile["violations"]:
        return validation.parse_business_domain(profile["rows"][0][1].get("business_domain"))
    return None


def workbook_kinds(family, name):
    if name == "资产配置管理" and family in {"BM", "S"}:
        return ("assets", "k8s")
    if (family, name) in {("BM", "统一服务台"), ("S", "系统故障处理服务")}:
        return ("interfaces",)
    if family == "OS":
        return {"交维设备清单": ("devices",), "后台账号": ("accounts",)}.get(name, ())
    return ()


MANDATORY_TABLES = {
    "assets": {"system_profile", "asset_overview", "database_server", "filesystem_plan", "user_plan", "middleware", "network_mapping"},
    "devices": {"system_profile", "asset_overview", "filesystem_plan", "user_plan"},
    "interfaces": {"interface"}, "accounts": {"os_host_account"}, "k8s": set(),
}

CURRENT_ORDINARY = {
    "physical_host": ("business_ipv4", "host_type", "cpu_cores", "memory_gb", "handover_status"),
    "cloud_host": ("business_ipv4", "host_type", "cpu_cores", "memory_gb", "handover_status"),
    "middleware": ("middleware_path", "listen_port", "version_text", "function_point"),
    "interface": ("interface_type", "interface_purpose", "url_or_address"),
    "os_host_account": ("home_path", "purpose"),
    "system_profile": ("usage_status", "environment"),
    "system_operations": ("department_owner", "vendor_contact", "handover_status"),
    "certificate": ("certificate_file_path", "expiry_date"),
    "database_source": ("data_source_config_path",),
    "k8s_service": ("enabled_status", "purpose"),
}

WORKBOOK_RULE_FIELDS = {
    "interfaces": {"接口清单", "接口信息", "接口名称", "接口类型", "接口用途", "URL地址", "接口提供方", "接口使用方", "请求方法", "输入参数", "输出参数", "方法名", "参数"},
}


def current_review_rule(rule, kinds):
    if not kinds:
        return rule
    if kinds[0] in {"assets", "devices", "accounts"}:
        fields = set(rule.get("required_fields", ())) | set(rule.get("critical_fields", ())) | set(rule.get("optional_fields", ()))
        criteria = ["以程序对新版工作簿的核验结果为准。不要对表内字段是否填写重复扣分，普通字段语义疑点只预警。"]
    else:
        fields = WORKBOOK_RULE_FIELDS["interfaces"]
        criteria = [entry for entry in rule.get("semantic_criteria", ()) if "接口重点材料" not in entry]
        if rule["domains"][0] == "BM":
            criteria.append("联系人按实际姓名及联系方式检查，格式提示和示例不算实际联系人。")
    filtered = dict(rule, semantic_criteria=criteria)
    for name in ("required_fields", "critical_fields", "optional_fields", "program_verified_fields", "semantic_critical_fields"):
        if name in rule:
            filtered[name] = [field for field in rule[name] if field not in fields]
    return filtered


def review_current_workbooks(kinds, workbooks, allowed_domains):
    issues, advisories, requirements, ordinary = [], [], set(), {}

    def add_issue(code, table, sheet, source, message, required):
        issues.append({"code": code, "table_code": table, "sheet": sheet, "row_number": None,
                       "source_file": source, "message": message, "requirement_ids": [required]})

    for kind in kinds:
        workbook = workbooks.get(kind, {})
        source = workbook.get("source_file")
        mandatory = MANDATORY_TABLES[kind]
        if kind != "k8s":
            requirements.add(kind)
        state = workbook.get("status", "missing")
        if state != "ready":
            if kind != "k8s" or state != "missing":
                requirements.add(kind)
                add_issue(workbook.get("error_code") or "WORKBOOK_MISSING", kind, None, source,
                          f"{source or kind}：{workbook.get('error_message') or '未提供必需工作簿。'}", kind)
            continue
        sheets = workbook.get("comparison", workbook.get("sheets", []))
        codes = NEW_OS_TABLES if kind == "devices" else WORKBOOK_TABLES[kind]
        host_available, host_has_issue = False, False
        for code in codes:
            sheet = validation.find_sheet(sheets, code)
            name = sheet["name"] if sheet else {"os_host_account": "后台账号", "k8s_service": "容器资产清单"}.get(code, TABLES[code]["sheet"])
            if sheet is None:
                if code in mandatory:
                    requirements.add(code)
                    add_issue("SHEET_MISSING", code, name, source, f"缺少必需工作表《{name}》。", code)
                continue
            checked = validation.inspect_table(sheet, code, allowed_domains=allowed_domains, current=True)
            if code in mandatory or checked["rows"] or checked["schema_mismatch"]:
                requirements.add(code)
            if checked["schema_mismatch"]:
                add_issue("HEADER_MISMATCH", code, name, source, f"《{name}》表头与新版模板不一致。", code)
                host_has_issue |= code in {"physical_host", "cloud_host"}
                continue
            if code in mandatory and not checked["rows"] and not checked["violations"]:
                add_issue("NO_EFFECTIVE_ROWS", code, name, source, f"《{name}》未提供有效记录。", code)
            bad_rows = {entry["row_number"] for entry in checked["violations"]}
            if code in {"physical_host", "cloud_host"}:
                host_available |= any(row["row_number"] not in bad_rows for row, _ in checked["rows"])
                host_has_issue |= bool(bad_rows)
            for entry in checked["violations"]:
                keys = entry["missing_field_codes"]
                if entry["rule_type"] in {"any_of", "unique"}:
                    identifiers = [f"{code}:{entry['rule_type']}"]
                else:
                    identifiers = [f"{code}:{key}" for key in keys]
                requirements.update(identifiers or [code])
                issues.append({**entry, "source_file": source, "requirement_ids": identifiers or [code]})
            if checked["rows"] or code == "system_profile":
                requirements.update(f"{code}:{key}" for key in validation.REQUIRED.get(code, ()))
                if code == "os_host_account":
                    requirements.add(f"{code}:unique")
                if code in validation.ANY_OF:
                    requirements.add(f"{code}:any_of")
                if code == "k8s_service" and any(any(validation.is_effective_value(values.get(key)) for key in validation.IMAGE_DETAILS) for _, values in checked["rows"]):
                    requirements.add(f"{code}:image_name")
            advisories.extend({**entry, "source_file": source} for entry in checked["advisories"])
            labels = {key: label for label, key in CURRENT_HEADERS[code]}
            for key in CURRENT_ORDINARY.get(code, ()):
                missing_rows = [row["row_number"] for row, fields in checked["rows"]
                                if row["row_number"] not in bad_rows
                                and not validation.is_effective_value(fields.get(key))
                                and not validation.is_explicitly_not_applicable(fields.get(key))]
                if missing_rows:
                    ordinary[f"{name}·{labels[key]}"] = {"source_file": source, "sheet": name, "rows": missing_rows[:50], "total": len(missing_rows)}
        if kind in {"assets", "devices"}:
            if host_available or not host_has_issue:
                requirements.add("host_group")
            if not host_available and not host_has_issue:
                add_issue("NO_EFFECTIVE_HOSTS", kind, None, source, "物理主机清单或云主机清单至少有一条有效记录。", "host_group")
        if kind == "assets":
            requirements.add("topology")
            topology = next((sheet for sheet in sheets if sheet.get("name") == TOPOLOGY_SHEET), {})
            if not topology.get("images") and not any(sheet.get("name") == TOPOLOGY_SHEET and sheet.get("images") for sheet in workbook.get("sheets", ())):
                add_issue("TOPOLOGY_REQUIRED", "assets", TOPOLOGY_SHEET, source, "请嵌入本系统实际拓扑图；模板示例图不计。", "topology")
            embedded = validation.find_sheet(sheets, "k8s_service")
            if embedded and validation.inspect_table(embedded, "k8s_service")["rows"]:
                requirements.add("k8s_source")
                add_issue("K8S_SOURCE_INVALID", "k8s_service", embedded["name"], source, "请将容器记录填写在独立容器资产清单，不要在资产表内登记。", "k8s_source")
    failed = {key for issue in issues for key in issue["requirement_ids"]}
    return {"template_version": TEMPLATE_VERSION, "status": "failed" if issues else "passed", **validation.summarize(issues),
            "advisories": advisories[:50], "required_total": len(requirements), "required_failed": len(failed),
            "ordinary_missing": ordinary}


def review_workbooks(rule, workbooks, allowed_domains, extracted, *, current=False):
    family = rule["domains"][0]
    name = rule["name"]
    if current:
        kinds = workbook_kinds(family, name)
        return (review_current_workbooks(kinds, workbooks, allowed_domains), set()) if kinds else (None, set())
    if name == "资产配置管理" and family in {"BM", "S"}:
        kinds = ("assets", "k8s")
    elif (family, name) in {("BM", "统一服务台"), ("S", "系统故障处理服务")}:
        kinds = ("interfaces",)
    elif (family, name) == ("OS", "交维设备清单"):
        kinds = ("devices",)
    else:
        return None, set()
    results, issues, advisories = {}, [], []
    container_sources = []
    for kind in kinds:
        workbook = workbooks.get(kind, {})
        if workbook.get("status") != "ready":
            if workbook.get("status") == "ambiguous":
                code = {"assets": "system_profile", "k8s": "k8s_service",
                        "interfaces": "interface", "devices": "os_device"}[kind]
                issues.append({"code": "WORKBOOK_AMBIGUOUS", "table_code": code, "sheet": None,
                               "row_number": None, "source_file": workbook.get("source_file"),
                               "message": "材料包内有多份匹配清单，请保留一份。"})
            continue
        sheets = workbook.get("comparison", workbook.get("sheets", []))
        codes = WORKBOOK_TABLES[kind] + (("k8s_service",) if kind == "assets" else ())
        for code in codes:
            if code in validation.UNCHANGED_TABLES:
                continue
            sheet = validation.find_sheet(sheets, code)
            if sheet is None and code != "system_profile":
                continue
            checked = validation.inspect_table(sheet or {}, code, allowed_domains=allowed_domains)
            if checked["rows"] or code not in results:
                results[code] = checked
            for entries, target in ((checked["violations"], issues), (checked["advisories"], advisories)):
                target.extend({**entry, "source_file": workbook["source_file"]} for entry in entries)
            if code == "k8s_service" and checked["rows"]:
                container_sources.append(kind)

    excluded = set()
    assets = workbooks.get("assets", {})
    if kinds[0] == "assets":
        source = assets.get("source_file")
        profile = results.get("system_profile", {})
        record = profile["rows"][0][1] if profile.get("rows") else {}
        bad = {code for entry in profile.get("violations", []) for code in entry["missing_field_codes"]}
        for field, code in (("系统名称", "system_name"), ("所属域", "business_domain")):
            value = record.get(code)
            found = validation.is_effective_value(value) and code not in bad
            extracted[field] = _entry(found, value if found else None, source, f"系统信息第 2 行：{field}")
        if validation.is_effective_value(record.get("system_level")):
            extracted["系统等级"] = _entry(True, record["system_level"], source, "系统信息第 2 行：系统等级")
        sheet = next((entry for entry in assets.get("sheets", []) if entry.get("name") == TOPOLOGY_SHEET), {})
        has_topology = bool(sheet.get("images"))
        extracted[TOPOLOGY_SHEET] = _entry(has_topology, "已嵌入系统拓扑图" if has_topology else None, source,
                                          "系统拓扑图工作表中存在有效的提交图片。" if has_topology else None)
        if assets.get("status") == "ready":
            _set_exemptions(rule, results, extracted, excluded, source, bool(container_sources))
        if len(container_sources) > 1:
            issues.insert(0, validation.duplicate_k8s_finding())
    return {"status": "failed" if issues else "passed", **validation.summarize(issues),
            "advisories": advisories[:50],
            "k8s_source": "conflict" if len(container_sources) > 1 else next(iter(container_sources), None)}, excluded


def _entry(found, value, source, evidence):
    return {"found": found, "value": value, "source": source, "evidence": evidence, "confidence": "high"}


def _set_exemptions(rule, results, extracted, excluded, source, has_container):
    def empty(code):
        return not results.get(code, {}).get("rows")

    labels = {field: codes for field, codes in validation.OPTIONAL_FIELD_SHEET_DEPS.items()
              if field in rule.get("optional_fields", [])}
    labels["中间件路径"] = ("middleware",)
    if has_container:
        labels["IP地址"] = ("physical_host", "cloud_host", "database_server", "asset_overview")
    cert = results.get("certificate", {})
    if cert.get("rows"):
        value = "存在实际证书记录（部分记录缺少必填字段）" if cert["violations"] else "存在实际证书记录"
        extracted["证书清单"] = _entry(True, value, source, "证书清单已填写实际记录。")
    else:
        extracted.pop("证书清单", None)
    for field, dependencies in labels.items():
        if all(map(empty, dependencies)) and extracted.get(field, {}).get("found") is not True:
            excluded.add(field)
            extracted[field] = _entry(False, "不适用", source, "对应资产清单暂无实际记录。")
