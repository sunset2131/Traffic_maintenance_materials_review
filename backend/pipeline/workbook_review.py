"""Apply the ledger's row rules to workbooks selected for review."""
from services.asset_ledger import validation
from services.asset_ledger.registry import WORKBOOK_TABLES
from services.topology_image import TOPOLOGY_SHEET


def profile_sheet(workbook):
    return validation.find_sheet(workbook.get("comparison", []), "system_profile") or {}


def inferred_domain(workbook):
    profile = validation.inspect_table(profile_sheet(workbook), "system_profile")
    if profile["rows"] and not profile["violations"]:
        return validation.parse_business_domain(profile["rows"][0][1].get("business_domain"))
    return None


def review_workbooks(rule, workbooks, allowed_domains, extracted):
    family = rule["domains"][0]
    name = rule["name"]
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
