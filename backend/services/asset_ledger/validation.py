"""Deterministic validation shared by workbook review and asset ledger writes."""
from __future__ import annotations

import re
import unicodedata
from ipaddress import ip_address

from .registry import CURRENT_HEADERS, HEADER_VARIANTS, TABLES, normalize_header

REQUIRED = {
    "system_profile": ("system_name", "business_domain"),
    "system_operations": ("operation_level",),
    "physical_host": ("host_name",),
    "cloud_host": ("host_name",),
    "database_server": ("server_name",),
    "k8s_service": ("cluster_name", "namespace_name", "service_name"),
    "network_mapping": ("ip_network",),
    "certificate": ("domain_name", "certificate_type", "deployed_component", "server_name"),
    "os_host_account": ("host_ip", "username"),
}
ANY_OF = {
    "asset_overview": ("host_name", "sequence_no"),
    "interface": ("interface_name", "sequence_no"),
    "filesystem_plan": ("host_or_group", "mount_path"),
    "user_plan": ("host_or_group", "account_name"),
    "middleware": ("middleware_name", "server_name"),
    "database_source": ("module_name", "server_name", "database_user"),
}
IMAGE_DETAILS = ("image_registry", "deployment_method", "replica_count", "image_version", "online_at")
K8S_SHEETS = ("容器资产清单", "容器K8S资产清单")
K8S_GROUP_TITLES = {"用户中心服务"}
SEQUENCE_TABLES = {"asset_overview", "interface", "certificate"}
UNCHANGED_TABLES = {"os_device", "os_host_account"}
PLACEHOLDER = re.compile(
    r"(?:无|暂无|不涉及|不适用|没有|空|n/?a|none|null|-+|—+|xx\.example\.com|"
    r"(?:x+|tbd|todo|待填写|待补充|待确认|待定|示例|example)(?:[._-].*)?)", re.I,
)
DOMAIN = re.compile(r"([BMS])(?:域(?:[\s\-_/·—–]*([\w()\-_/·]+))?)?", re.I)
OPTIONAL_FIELD_SHEET_DEPS = {
    "证书清单": ("certificate",),
    **dict.fromkeys(("中间件名称", "中间件版本", "中间件端口", "日志路径", "启停操作指引"), ("middleware",)),
    **dict.fromkeys(("主机交维情况", "映射IP"), ("physical_host", "cloud_host")),
    **dict.fromkeys(("主机登录端口", "设备配置"), ("physical_host", "cloud_host", "database_server")),
    "软件硬件配置": ("physical_host", "cloud_host", "database_server", "asset_overview"),
    **dict.fromkeys(("程序路径", "部署路径日志路径"), ("physical_host", "cloud_host", "database_server", "middleware")),
    "JDK版本硬件编号": ("middleware", "physical_host"),
    **dict.fromkeys(("账号信息", "资产账号信息"), ("user_plan",)),
    "服务器": ("middleware", "database_source", "certificate"),
    **dict.fromkeys(("端口", "主机名/程序名", "域名进程服务主机名", "资产类型"), ("physical_host", "cloud_host", "database_server", "middleware", "k8s_service")),
    "用途描述": ("asset_overview", "middleware", "filesystem_plan", "user_plan", "k8s_service"),
}


def _text(value):
    return "" if value is None or isinstance(value, dict) else unicodedata.normalize("NFKC", str(value)).strip()


def is_example_row(values):
    return any(isinstance(value, str) and ("【示例】" in value or "模板示例" in value) for value in values)


def is_effective_value(value):
    source = _text(value)
    return bool(source and not PLACEHOLDER.fullmatch(source) and not is_explicitly_not_applicable(source)
                and not is_example_row((source,)))


def is_explicitly_not_applicable(value):
    return _text(value).casefold() in {"不适用", "不涉及", "无此项", "n/a", "na", "not applicable"}


def business_identity(table_code, record):
    values = tuple(str(record[field]).strip().lower() if record.get(field) is not None else ""
                   for field in TABLES[table_code]["keys"])
    return values if all(values) else None


def duplicate_business_key_finding(table_code, sheet, row_number, first_row):
    return {**_finding("DUPLICATE_BUSINESS_KEY", table_code, sheet, row_number,
                       TABLES[table_code]["keys"], message=f"与第 {first_row} 行的业务标识重复。"),
            "rule_type": "unique", "first_row_number": first_row}


def parse_business_domain(value):
    source = _text(value)
    match = DOMAIN.fullmatch(source) if len(source) <= 64 else None
    if not match:
        return None
    suffix = match[2]
    if suffix and (not any(char.isalnum() for char in suffix) or not is_effective_value(suffix)):
        return None
    return match[1].upper()


def _normalized_header(value):
    return normalize_header(value).replace("(选填)", "")


def header_fields(table_code, headers, *, strict=True, current=False):
    fields = TABLES[table_code]["fields"]
    actual = [_normalized_header(value) for value in headers]
    while actual and not actual[-1]:
        actual.pop()
    if table_code == "k8s_service" and actual and actual[0] in {"分类", "环境状态"}:
        actual[0] = ""
    if current:
        expected = {_normalized_header(label): code for label, code in CURRENT_HEADERS[table_code]}
        if len(set(actual)) != len(actual) or set(actual) != expected.keys():
            return None
        return tuple((header, expected[header]) for header in actual)
    variants = HEADER_VARIANTS.get(table_code, (fields,))
    if table_code == "os_host_account":
        variants = (*variants, fields)
    for variant in variants:
        if tuple(actual) == tuple(_normalized_header(label) for label, _ in variant):
            return variant
    if strict:
        return None
    by_name = {_normalized_header(label): column for variant in (*variants, fields) for label, column in variant}
    return tuple((name, by_name.get(name)) for name in actual)


def map_row(fields, values):
    return {column: values[index] if index < len(values) else None
            for index, (_, column) in enumerate(fields) if column}


def is_ignorable_row(table_code, values, record, *, current=False):
    if is_example_row(values) or all(value is None or (isinstance(value, str) and not value.strip()) for value in values):
        return True
    if table_code in UNCHANGED_TABLES or any(isinstance(value, dict) for value in values):
        return False
    if not any(map(is_effective_value, values)):
        return True
    if table_code in SEQUENCE_TABLES and (not current or table_code == "certificate") and is_effective_value(record.get("sequence_no")):
        return not any(is_effective_value(value) for key, value in record.items() if key != "sequence_no")
    if table_code == "k8s_service":
        category, purpose = (_text(record.get(key)) for key in ("category", "purpose"))
        other_values = (value for key, value in record.items() if key not in {"category", "purpose"})
        return (
            (category == "分类" or not category and purpose in K8S_GROUP_TITLES)
            and not any(map(is_effective_value, other_values))
        )
    return False


def is_k8s_sheet_name(value):
    return normalize_header(value) in {normalize_header(name) for name in K8S_SHEETS}


def is_ignorable_k8s_matrix_row(headers, values):
    return is_ignorable_row("k8s_service", values, map_row(header_fields("k8s_service", headers, strict=False), values))


def _finding(code, table_code, sheet, row_number, fields=(), triggers=(), message=None):
    labels = {column: label for label, column in TABLES[table_code]["fields"]}
    names = [labels.get(field) or field for field in fields]
    if message is None:
        requirement = "至少填写一项：" if code in {"ANY_OF_FIELD_MISSING", "ANY_OF_RECOMMEND_ALL"} else "请填写："
        if code == "ANY_OF_RECOMMEND_ALL":
            requirement = "建议补齐："
        message = requirement + "、".join(names)
    location = f"《{sheet}》" if sheet else ""
    if row_number is not None:
        location += f"第 {row_number} 行"
    return {"code": code, "table_code": table_code, "sheet": sheet, "row_number": row_number,
            "rule_type": {"CONDITIONAL_REQUIRED_FIELD_MISSING": "conditional_required",
                          "ANY_OF_FIELD_MISSING": "any_of", "ANY_OF_RECOMMEND_ALL": "any_of"}.get(code, "required"),
            "missing_fields": names, "missing_field_codes": list(fields),
            "trigger_fields": [labels.get(field, field) for field in triggers],
            "message": f"{location} {message}".strip()}


def validate_record(table_code, record, *, sheet=None, row_number=None, allowed_domains=None, current=False):
    violations, advisories = [], []
    mandatory = () if table_code == "os_host_account" and not current else REQUIRED.get(table_code, ())
    missing = tuple(key for key in mandatory if not is_effective_value(record.get(key)))
    if missing:
        code = "WORKBOOK_REQUIRED_INFO_MISSING" if table_code == "system_profile" else "REQUIRED_FIELD_MISSING"
        violations.append(_finding(code, table_code, sheet, row_number, missing))
    if current and table_code == "os_host_account" and "host_ip" not in missing:
        try:
            address = ip_address(_text(record["host_ip"]))
            if address.is_unspecified or address.is_multicast or address.is_loopback:
                raise ValueError
        except ValueError:
            violations.append(_finding("HOST_IP_INVALID", table_code, sheet, row_number, ("host_ip",),
                                       message="请提供该账号实际关联的主机 IP。"))
    if table_code == "system_profile" and "business_domain" not in missing:
        domain = parse_business_domain(record.get("business_domain"))
        if domain is None or (allowed_domains is not None and domain not in allowed_domains):
            code = "BUSINESS_DOMAIN_INVALID" if domain is None else "BUSINESS_DOMAIN_MISMATCH"
            message = "所属域须填写 B、M、S 或对应细分类。" if domain is None else f"所属域须与材料域一致（允许：{'、'.join(allowed_domains)}）。"
            violations.append(_finding(code, table_code, sheet, row_number, ("business_domain",), message=message))
    if table_code == "k8s_service" and not is_effective_value(record.get("image_name")):
        triggers = tuple(key for key in IMAGE_DETAILS if is_effective_value(record.get(key)))
        if triggers:
            violations.append(_finding("CONDITIONAL_REQUIRED_FIELD_MISSING", table_code, sheet, row_number, ("image_name",), triggers))
    ids = ANY_OF.get(table_code, ())
    missing_ids = tuple(key for key in ids if not is_effective_value(record.get(key)))
    if missing_ids and missing_ids == ids:
        violations.append(_finding("ANY_OF_FIELD_MISSING", table_code, sheet, row_number, ids))
    elif missing_ids:
        advisories.append(_finding("ANY_OF_RECOMMEND_ALL", table_code, sheet, row_number, missing_ids))
    return violations, advisories


def summarize(violations):
    return {"summary": "；".join(item["message"] for item in violations[:3]),
            "total_violations": len(violations), "truncated": len(violations) > 50, "violations": violations[:50]}


def find_sheet(sheets, code):
    aliases = (K8S_SHEETS if code == "k8s_service" else ("主机账号清单", "后台账号") if code == "os_host_account"
               else (TABLES[code]["sheet"],))
    keys = {normalize_header(name) for name in aliases}
    return next((sheet for sheet in sheets if normalize_header(sheet.get("name")) in keys), None)


def table_section(sheet, table_code):
    headers, rows = sheet.get("headers") or [], sheet.get("rows") or []
    if table_code == "system_profile":
        rows = [row for row in rows if row.get("row_number") == 2]
    elif table_code == "system_operations":
        headers = next((row.get("values") for row in rows if row.get("row_number") == 4), [])
        rows = [row for row in rows if (row.get("row_number") or 0) >= 5]
    return headers, rows


def inspect_table(sheet, table_code, *, allowed_domains=None, strict=False, current=False):
    headers, rows = table_section(sheet, table_code)
    fields = header_fields(table_code, headers, strict=strict, current=current)
    label = sheet.get("name") or TABLES[table_code]["sheet"]
    if fields is None:
        return {"schema_mismatch": True, "rows": [], "violations": [], "advisories": []}
    mapped, violations, advisories = [], [], []
    account_rows = {}
    for row in rows:
        values = row.get("values") or []
        record = map_row(fields, values)
        if is_ignorable_row(table_code, values, record, current=current):
            continue
        mapped.append((row, record))
        if any(record) or table_code == "system_profile":
            problems, suggestions = validate_record(table_code, record, sheet=label, row_number=row.get("row_number"),
                                                     allowed_domains=allowed_domains, current=current)
            violations.extend(problems)
            advisories.extend(suggestions)
            if current and table_code == "os_host_account" and not problems:
                identity = business_identity(table_code, record)
                row_number = row.get("row_number")
                if identity in account_rows:
                    violations.append(duplicate_business_key_finding(table_code, label, row_number, account_rows[identity]))
                elif identity is not None:
                    account_rows[identity] = row_number
    if table_code == "system_profile" and not mapped:
        violations, _ = validate_record(table_code, {}, sheet=label, row_number=2, allowed_domains=allowed_domains)
    return {"schema_mismatch": False, "rows": mapped, "violations": violations, "advisories": advisories}


def duplicate_k8s_finding():
    return _finding("DUPLICATE_K8S_SOURCE", "k8s_service", None, None,
                    message="系统资产表与独立容器 K8S 资产表同时填写了容器记录，请只保留一份来源。")


def catalog_validation_rules(code):
    primary = code == "system_profile"
    return {
        "workbook_required": primary, "optional_when_empty": not primary,
        "required_fields": list(REQUIRED.get(code, ())),
        "any_of_groups": [{"fields": list(ANY_OF[code]), "recommend_all": True}] if code in ANY_OF else [],
        "conditional_required": [{"when_any_present": list(IMAGE_DETAILS), "require_fields": ["image_name"],
                                  "code": "CONDITIONAL_REQUIRED_FIELD_MISSING",
                                  "description": "填写镜像明细时还须填镜像名称"}] if code == "k8s_service" else [],
        "domain_constraints": {"field": "business_domain", "supported_domains": ["B", "M", "S"],
                               "allow_subcategories": True, "must_match_review_domain": True} if primary else None,
    }
