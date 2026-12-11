"""Read-only, deterministic monitoring references derived from saved snapshots."""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from services.monitor_command_templates import build_command

GENERATOR_VERSION = "monitor-commands-v3"
EXECUTION_LABELS = {
    "local": "适用于本机", "remote": "适用于所有机器",
    "kubeconfig": "适用于所有机器（需配置集群访问权限）",
}
BUSINESS_IMPACTS = {
    "icmp_alive": "ICMP 不可达时，主机上的服务可能无法访问；也可能是网络或 ICMP 策略限制，需结合其他监控确认。",
    "process_exists": "目标进程不存在可能导致对应中间件或业务服务不可用；进程存在不等于服务功能正常。",
    "log_recently_updated": "日志超过设定时间未更新可能提示应用处理停滞或日志写入异常，但不能据此判定应用卡死；低频业务、日志切割、文件路径或权限问题也可能触发 ERROR。",
    "http_status": "接口不可达或返回非预期状态时，相关调用和系统集成可能失败；本项仅检查 GET 可达性。",
    "k8s_service_ready": "服务缺少就绪端点时，依赖该容器服务的请求可能无法正常处理。",
    "tcp_connect_latency_ms": "连接耗时升高可能拖慢对应连接或调用；是否告警需结合实际业务阈值。",
    "http_latency_ms": "接口响应耗时升高可能拖慢调用链或影响用户体验；是否告警需结合实际业务阈值。",
    "disk_total_bytes": "容量不足或规划偏差可能限制后续数据增长和扩容；总容量数值本身不表示故障。",
    "disk_free_bytes": "可用容量不足可能导致日志、文件或业务数据写入失败。",
    "disk_used_percent": "使用率过高可能影响数据写入和服务稳定性；告警阈值需由监控平台配置。",
}
CATEGORIES = (
    ("host", "主机"), ("disk", "磁盘"), ("database", "数据库"),
    ("middleware_business", "中间件/业务"), ("interface", "接口"), ("container", "容器"),
)
CHECK_NAMES = {
    "icmp_alive": "ICMP 存活", "tcp_connect_status": "端口连通状态",
    "tcp_connect_latency_ms": "端口连接耗时", "process_exists": "进程存在",
    "disk_total_bytes": "文件系统总容量", "disk_free_bytes": "文件系统可用容量",
    "disk_used_percent": "文件系统使用率", "http_status": "HTTP 状态",
    "http_latency_ms": "HTTP 响应耗时", "k8s_service_ready": "容器服务就绪",
    "log_recently_updated": "日志更新检测",
}
PLACEHOLDERS = {
    "host": "__FILL_HOST__", "port": "__FILL_PORT__", "url": "__FILL_URL__",
    "process_name": "__FILL_PROCESS_NAME__", "context": "__FILL_KUBECONFIG_CONTEXT__",
    "namespace": "__FILL_NAMESPACE__", "service_name": "__FILL_SERVICE_NAME__",
    "log_path": "__FILL_LOG_FILE__", "max_idle_minutes": "__FILL_MAX_IDLE_MINUTES__",
    "host_binding": None,
}
ASSET_IPS = ("VIP", "业务网IPV4", "承载网IP", "存储网IP")
DATABASE_IPS = ("VIP", "业务网IPV4", "承载网IP")
DEVICE_IPS = ("业务IP", "管理IP（如有）", "管理IP", "存储网IP", "MDNC IP", "MDCN IP")
HOST_SHEETS = {"物理主机清单": "主机名", "云主机清单": "名称", "数据库及特殊服务器": "名称"}


@dataclass(frozen=True)
class Field:
    value: object = None
    indexes: tuple[int, ...] = ()
    headers: tuple[object, ...] = ()
    reason: str | None = None

    @property
    def column(self):
        return self.indexes[0] if self.indexes else "missing"

    @property
    def name(self):
        return self.headers[0] if self.headers else ""


def _monitor_sheet_handler(kind, sheet):
    from services.asset_ledger import validation

    name = _normalize(sheet.get("name"))
    if kind == "assets":
        if validation.is_k8s_sheet_name(name):
            return _container_row
        if name in HOST_SHEETS:
            return _host_row
        return {"中间件清单": _middleware_row, "文件系统规划": _disk_row}.get(name)
    if kind == "devices":
        return {"交维设备清单": _host_row, "物理主机清单": _host_row, "云主机清单": _host_row,
                "文件系统规划": _disk_row}.get(name)
    if kind == "interfaces" and name == "接口信息":
        return _interface_row
    if kind == "k8s":
        headers = {_normalize(header) for header in sheet.get("headers") or []}
        if {_normalize(key) for key in ("集群名称", "命名空间", "服务名称")} <= headers:
            return _container_row
    return None


def monitor_sheet_candidate(kind, sheet):
    # Standalone K8s headers can be completed when sheets from several domains merge.
    return kind == "k8s" or _monitor_sheet_handler(kind, sheet) is not None


def generate_monitor_commands(extractions: dict) -> dict:
    from services.asset_ledger import validation

    categories = {key: {"key": key, "name": name, "items": []} for key, name in CATEGORIES}
    states = {}
    container_rows = {}
    for kind, workbook in extractions.get("workbooks", {}).items():
        states[kind] = {key: workbook.get(key) for key in ("status", "source_run_id", "source_file", "error")}
        if kind not in {"assets", "devices", "interfaces", "k8s"}:
            continue
        if workbook.get("status") not in {"ready", "inherited", "stale"}:
            continue
        for sheet_index, sheet in enumerate(workbook.get("sheets") or []):
            handler = _monitor_sheet_handler(kind, sheet)
            if handler is None:
                continue
            header_indexes = {}
            for index, header in enumerate(sheet.get("headers") or []):
                header_indexes.setdefault(_normalize(header), []).append(index)
            sheet = {**sheet, "header_indexes": header_indexes}
            for row in sheet.get("rows") or []:
                values = row.get("values") or []
                if handler is _container_row:
                    if validation.is_ignorable_k8s_matrix_row(sheet.get("headers", []), values):
                        continue
                elif _skip_row(values):
                    continue
                context = {"workbook": kind, "source_run_id": workbook.get("source_run_id"),
                           "extraction_status": workbook["status"], "sheet": sheet.get("name"),
                           "sheet_index": sheet_index, "row_number": row.get("row_number")}
                context["review_domain"] = row.get("source_review_domain") or extractions.get("review_domain")
                context["source_run_id"] = row.get("source_run_id") or workbook.get("source_run_id")
                context["extraction_status"] = row.get("source_extraction_status") or workbook["status"]
                if handler is _container_row:
                    bucket = container_rows.setdefault(context["review_domain"], {})
                    bucket.setdefault(kind, []).append((context, sheet, values))
                else:
                    handler(categories, context, sheet, values)
    warnings = []
    for domain, sources in container_rows.items():
        current = {kind: rows for kind, rows in sources.items() if any(ctx["extraction_status"] == "ready" for ctx, _, _ in rows)}
        chosen = current or sources
        if len(chosen) > 1:
            warnings.append({"code": "DUPLICATE_K8S_SOURCE", "review_domain": domain, "category": "container",
                             "message": "同一材料域存在两份容器记录，已跳过该域的容器监控命令。"})
            continue
        for context, sheet, values in next(iter(chosen.values())):
            _container_row(categories, context, sheet, values)
    result = {key: extractions[key] for key in ("system_id", "review_run_id", "run_no", "domain", "review_domain", "system_type", "review_domains", "business_domains", "system_types", "source_runs") if key in extractions} | {
        "generator_version": GENERATOR_VERSION, "workbook_states": states,
        "categories": list(categories.values()),
    }
    if warnings:
        result["warnings"] = warnings
    return result


def _host_row(categories, context, sheet, values):
    name = _normalize(sheet.get("name"))
    devices = context["workbook"] == "devices" and name == "交维设备清单"
    host_field = _field(sheet, values, HOST_SHEETS.get(name, "主机名")) if not devices else Field()
    login = _field(sheet, values, "登录端口", "登陆端口")
    port, port_reason = _validate(login, _port)
    address_names = DEVICE_IPS if devices else DATABASE_IPS if name == "数据库及特殊服务器" else (*ASSET_IPS, "管理IP")
    address_fields = _address_fields(sheet, values, address_names)
    addresses = [(field, *_validate(field, _ip)) for field in address_fields if _present(field.value) or field.reason]
    valid_ip = any(address is not None for _, address, _ in addresses)
    if not valid_ip:
        host, reason = _validate(host_field, _host)
        if host is not None:
            addresses = [(host_field, host, reason)]
        elif not addresses:
            addresses.append((host_field, host, reason))
    else:
        addresses = [entry for entry in addresses if entry[1] is not None or entry[2] is not None or _present(entry[0].value)]
    for address_field, host, reason in addresses:
        label = _label(host_field.value, _label(address_field.name, name))
        target = {"host": host} if host is not None else {}
        missing = [_missing("host", reason)] if host is None else []
        _add(categories, "host", context, label, "icmp_alive", target, [address_field, host_field], missing)
        _tcp_items(categories, "host", context, label + " 管理", target, port, port_reason,
                   [address_field, host_field, login], missing)
        if name == "数据库及特殊服务器":
            service_port = _field(sheet, values, "端口")
            service, service_reason = _validate(service_port, _port)
            _tcp_items(categories, "database", context, label + " 数据库服务", target, service, service_reason,
                       [address_field, host_field, service_port], missing)


def _middleware_row(categories, context, sheet, values):
    server_field = _field(sheet, values, "服务器")
    product_field = _field(sheet, values, "中间件名称")
    port_field = _field(sheet, values, "端口")
    host, host_reason = _binding_host(server_field)
    port, port_reason = _validate(port_field, _port)
    product, product_reason = _validate(product_field, _product)
    label = _label(product, "中间件/业务")
    target = {"host": host} if host is not None else {}
    missing = [_missing("host", host_reason)] if host is None else []
    _tcp_items(categories, "middleware_business", context, label, target, port, port_reason, [server_field, port_field], missing)
    mappings = _process_mapping(product) if product else {}
    shell_missing = {}
    parameters = {}
    for shell in ("bash", "powershell"):
        marker, mode = mappings.get(shell, (None, "executable"))
        parameters[shell] = {"process_name": marker or PLACEHOLDERS["process_name"], "mode": mode}
        shell_missing[shell] = [] if marker else [_missing("process_name", product_reason or "unsupported_mapping")]
    binding = [_missing("host_binding", host_reason)] if host is None else []
    warnings = [{"code": "PROCESS_INSTANCE_UNRESOLVED", "message": "仅检查组件进程存在，不区分同类进程的具体实例。"}]
    if not host:
        warnings.append({"code": "HOST_BINDING_UNRESOLVED", "message": "请在实际被监控主机本机执行，不能唯一绑定主机。"})
    _add(categories, "middleware_business", context, label, "process_exists", target,
         [server_field, product_field], binding, parameters, shell_missing, warnings)
    _log_item(categories, context, sheet, values, label, target, binding, server_field, product_field)


def _log_item(categories, context, sheet, values, label, target, binding, server_field, product_field):
    log_field = _field(sheet, values, "日志路径", "日志文件路径", "日志文件")
    path, reason = _validate(log_field, _log_file)
    target = dict(target)
    if path:
        target["log_path"] = path
    parameters, shell_missing = {}, {}
    for shell in ("bash", "powershell"):
        compatible = bool(path and (path.startswith("/") if shell == "bash" else re.match(r"^[A-Za-z]:[\\/]", path)))
        parameters[shell] = {"log_path": path if compatible else PLACEHOLDERS["log_path"],
                             "max_idle_minutes": PLACEHOLDERS["max_idle_minutes"]}
        shell_missing[shell] = [] if compatible else [_missing("log_path", "platform_mismatch" if path else reason)]
    warnings = [{"code": "LOG_ACTIVITY_NOT_HEALTH", "message": "仅检查指定文件的修改时间，不扫描日志正文，不证明应用卡死或业务正常。仅适合持续产生日志的场景；请考虑低频业务、日志切割及主机时钟偏差，并填写实际日志文件和合理阈值。"}]
    if binding:
        warnings.append({"code": "HOST_BINDING_UNRESOLVED", "message": "请在实际被监控主机本机执行，不能唯一绑定主机。"})
    _add(categories, "middleware_business", context, label, "log_recently_updated", target,
         [server_field, product_field, log_field], [*binding, _missing("max_idle_minutes", "missing")],
         parameters, shell_missing, warnings)


def _disk_row(categories, context, sheet, values):
    binding = _field(sheet, values, "主机名/主机组", "主机名", "主机组")
    mount_field = _field(sheet, values, "挂载点&目录")
    mount, mount_reason = _validate(mount_field, _path)
    host, host_reason = _validate(binding, _host)
    if binding.reason:
        host, host_reason = None, binding.reason
    elif any(_normalize(header) in {"主机名/主机组", "主机组"} for header in binding.headers):
        host, host_reason = None, "ambiguous"
    missing = [] if host else [_missing("host_binding", host_reason)]
    target = {"host": host} if host else {}
    if mount:
        target["mount_point"] = mount
    parameters, shell_missing = {}, {}
    for shell, linux in (("bash", True), ("powershell", False)):
        compatible = bool(mount and (mount.startswith("/") if linux else re.match(r"^[A-Za-z]:[\\/]", mount)))
        placeholder = "__FILL_LINUX_MOUNT_POINT__" if linux else "__FILL_WINDOWS_MOUNT_POINT__"
        parameters[shell] = {"mount_point": mount if compatible else placeholder}
        shell_missing[shell] = [] if compatible else [{"name": "mount_point", "placeholder": placeholder,
                                                       "reason": "platform_mismatch" if mount else mount_reason}]
    warnings = [] if host else [{"code": "HOST_BINDING_UNRESOLVED", "message": "主机名/主机组不能证明唯一执行主机，请手动绑定。"}]
    for check in ("disk_total_bytes", "disk_free_bytes", "disk_used_percent"):
        _add(categories, "disk", context, _label(mount, "文件系统"), check, target,
             [binding, mount_field], missing, parameters, shell_missing, warnings)


def _interface_row(categories, context, sheet, values):
    url_field = _field(sheet, values, "URL/地址")
    name_field = _field(sheet, values, "接口名称")
    method_field = _field(sheet, values, "请求方法")
    url, reason = _validate(url_field, _url)
    target = {"url": url} if url else {}
    missing = [] if url else [_missing("url", reason)]
    warnings = []
    if method_field.reason or str(method_field.value or "").strip().upper() not in {"", "GET"}:
        warnings.append({"code": "HTTP_METHOD_NOT_TESTED", "message": "只用 GET 检查可达性，不执行清单原方法或发送业务请求体。"})
    for check in ("http_status", "http_latency_ms"):
        _add(categories, "interface", context, _label(name_field.value, "接口"), check,
             target, [name_field, url_field, method_field], missing, warnings=warnings)


def _container_row(categories, context, sheet, values):
    enabled_field = _field(sheet, values, "是否启用")
    enabled = str(enabled_field.value).strip().casefold()
    if not enabled_field.reason and enabled in {"否", "停用", "禁用", "false", "0", "no"}:
        return
    namespace_field = _field(sheet, values, "命名空间")
    service_field = _field(sheet, values, "服务名称")
    cluster_field = _field(sheet, values, "集群名称")
    namespace, ns_reason = _validate(namespace_field, _namespace)
    service, service_reason = _validate(service_field, _service)
    missing = [_missing("context", "missing")]
    if not namespace:
        missing.append(_missing("namespace", ns_reason))
    if not service:
        missing.append(_missing("service_name", service_reason))
    target = {key: value for key, value in (("namespace", namespace), ("service_name", service)) if value}
    cluster, _ = _validate(cluster_field, _plain)
    if cluster:
        target["cluster_name"] = cluster
    warnings = []
    if enabled_field.reason or enabled not in {"是", "启用", "true", "1", "yes"}:
        warnings.append({"code": "SERVICE_ENABLEMENT_UNKNOWN", "message": "启用状态不明确，请确认后配置此模板。"})
    _add(categories, "container", context, _label(service, "容器服务"), "k8s_service_ready",
         target, [cluster_field, namespace_field, service_field, enabled_field], missing, warnings=warnings)


def _tcp_items(categories, category, context, label, target, port, reason, fields, missing):
    target = dict(target)
    if port is not None:
        target["port"] = port
    else:
        missing = [*missing, _missing("port", reason)]
    for check in ("tcp_connect_status", "tcp_connect_latency_ms"):
        _add(categories, category, context, label, check, target, fields, missing)


def _add(categories, category, context, label, check, target, fields, missing,
         parameters=None, shell_missing=None, warnings=None):
    source_fields = []
    for field in fields:
        source_fields.extend({"name": header, "column_index": index} for index, header in zip(field.indexes, field.headers))
    source = {**context, "fields": source_fields}
    commands = {}
    for shell in ("bash", "powershell"):
        values = dict(target) if parameters is None else dict(parameters[shell])
        mode = values.pop("mode", "executable")
        for key in ("host", "port", "url", "namespace", "service_name", "context"):
            values.setdefault(key, PLACEHOLDERS[key])
        values["selector"] = "kubernetes.io/service-name=" + str(values["service_name"])
        values = {key: str(value) for key, value in values.items()}
        text, dependencies = build_command(shell, check, values, mode)
        command_missing = _unique([*missing, *((shell_missing or {}).get(shell, []))])
        commands[shell] = {
            "execution": "kubeconfig" if category == "container" else "local" if check.startswith("disk_") or check in {"process_exists", "log_recently_updated"} else "remote",
            "readiness": "template" if command_missing else "ready", "missing_parameters": command_missing,
            "command": text, "dependencies": dependencies, "output": _output(check),
        }
        commands[shell]["execution_label"] = EXECUTION_LABELS[commands[shell]["execution"]]
    missing = _unique([entry for command in commands.values() for entry in command["missing_parameters"]])
    warnings = list(warnings or [])
    if context["extraction_status"] == "stale":
        warnings.append({"code": "STALE_SOURCE", "message": "新材料解析不可用，本项来自保留的历史快照。"})
    item_id = ":".join(str(part) for part in (context.get("review_domain"), context.get("source_run_id"), category, context["workbook"], context["sheet_index"],
                                             context["row_number"], check, *(field.column for field in fields)))
    output = _output(check)
    status_check = output["type"] == "status" and check != "log_recently_updated"
    ip = _ip(target.get("host"))
    if not ip and target.get("url"):
        ip = _ip(urlsplit(target["url"]).hostname)
    if check == "tcp_connect_status":
        purpose = {"host": "管理连接", "database": "数据库连接"}.get(category, "中间件/业务访问")
        impact = f"目标端口不可达可能导致对应{purpose}失败；仅表示 TCP 连通性。"
    else:
        impact = BUSINESS_IMPACTS[check]
    categories[category]["items"].append({
        "item_id": item_id, "title": label + " " + CHECK_NAMES[check], "check_type": check,
        "review_domain": context.get("review_domain"),
        "ip_list": [ip] if ip else [], "monitor_service_name": label + " " + CHECK_NAMES[check],
        "alarm_level": 5 if status_check else 4, "check_interval_seconds": 120 if status_check else 300,
        "expected_business_impact": impact,
        "target": target, "readiness": "template" if missing else "ready", "missing_parameters": missing,
        "warnings": warnings, "source": source, "commands": commands,
    })


def _field(sheet, values, *aliases):
    names = {_normalize(alias) for alias in aliases}
    indexes = tuple(sorted(index for name in names for index in sheet["header_indexes"].get(name, ())))
    return _field_at_indexes(sheet, values, indexes)


def _field_at_indexes(sheet, values, indexes):
    if not indexes:
        return Field(reason="missing")
    cells = [(index, values[index] if index < len(values) else None) for index in indexes]
    populated = [(index, cell) for index, cell in cells if _present(cell)]
    conflict = any(type(cell) is not type(populated[0][1]) or cell != populated[0][1] for _, cell in populated[1:])
    selected_index, value = populated[0] if populated else cells[0]
    used_indexes = indexes if conflict else (selected_index,)
    return Field(value, used_indexes, tuple(sheet["headers"][index] for index in used_indexes), "ambiguous" if conflict else None)


def _address_fields(sheet, values, names):
    normalized_names = {_normalize(name) for name in names}
    return [_field_at_indexes(sheet, values, tuple(indexes)) for name, indexes in sheet["header_indexes"].items()
            if name in normalized_names]


def _normalize(value):
    return re.sub(r"\s+", "", value).rstrip("*＊").casefold() if isinstance(value, str) else ""


def _present(value):
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


def _skip_row(values):
    if not any(_present(value) for value in values):
        return True
    first = values[0] if values else None
    if isinstance(first, str) and ("【示例】" in first or first.strip() in {"分类", "填写说明", "说明"} or first.strip().startswith("【说明】")):
        return True
    return False


def _validate(field, validator):
    if field.reason:
        return None, field.reason
    if not _present(field.value):
        return None, "missing"
    if isinstance(field.value, (bool, dict, list)):
        return None, "invalid"
    value = validator(field.value)
    if value is not None:
        return value, None
    if validator in {_host, _ip, _port} and isinstance(field.value, str):
        if re.search(r"[,;，；/|\n]|\s+\S+", field.value):
            return None, "ambiguous"
    return None, "invalid"


def _binding_host(field):
    host, reason = _validate(field, _host)
    if host and not _ip(host) and re.search(r"(?:host[ -]?group|主机组|集群|服务器组)", host, re.IGNORECASE):
        return None, "ambiguous"
    return host, reason


def _plain(value):
    if not isinstance(value, str) or any(ord(char) < 32 or ord(char) == 127 for char in value):
        return None
    return value.strip() or None


def _ip(value):
    text = _plain(value)
    if not text or "%" in text:
        return None
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        return None


def _host(value):
    address = _ip(value)
    if address:
        return address
    text = _plain(value)
    if not text or len(text) > 253 or re.fullmatch(r"[0-9.]+", text):
        return None
    candidate = text[:-1] if text.endswith(".") else text
    if candidate and all(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) for label in candidate.split(".")):
        return text
    return None


def _port(value):
    if isinstance(value, (int, float)):
        try:
            number = int(value)
        except (OverflowError, ValueError):
            return None
        return number if 1 <= number <= 65535 and value == number else None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value.strip()):
        number = int(value)
        return number if 1 <= number <= 65535 else None
    return None


def _url(value):
    text = _plain(value)
    if not text or any(char.isspace() for char in text) or "\\" in text:
        return None
    try:
        parsed = urlsplit(text)
        if parsed.scheme.casefold() in {"http", "https"} and _host(parsed.hostname) and (parsed.port is None or 1 <= parsed.port <= 65535):
            return text
    except ValueError:
        pass
    return None


def _path(value):
    text = _plain(value)
    return text if text and (text.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", text)) else None


def _log_file(value):
    text = _path(value)
    if not text or any(character in text for character in "*?[]"):
        return None
    return text if re.search(r"\.(?:log|out|err|txt)(?:\.[0-9-]+)?$", text, re.IGNORECASE) else None


def _namespace(value):
    text = _plain(value)
    return text if text and len(text) <= 63 and re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", text) else None


def _service(value):
    text = _plain(value)
    return text if text and len(text) <= 63 and re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", text) else None


def _product(value):
    text = _plain(value)
    return text if text and len(text) <= 255 else None


def _label(value, fallback):
    return _plain(value) or fallback


def _missing(name, reason):
    return {"name": name, "placeholder": PLACEHOLDERS[name], "reason": reason or "missing"}


def _unique(entries):
    result = []
    for entry in entries:
        if entry not in result:
            result.append(entry)
    return result


def _output(check):
    unit = "ms" if check.endswith("latency_ms") else "bytes" if check.endswith("bytes") else "percent" if check.endswith("percent") else None
    return {"type": "number", "unit": unit, "failure": "ERROR"} if unit else {"type": "status", "success": "OK", "failure": "ERROR"}


def _process_mapping(product):
    name = product.casefold()
    codis = re.fullmatch(r"codis(?:[ /-]+[0-9]+(?:[.][0-9]+)*)?[ /-]+(server|proxy|dashboard)", name)
    if codis:
        role = "codis-" + codis.group(1)
        return {"bash": (role, "executable"), "powershell": (role + ".exe", "executable")}
    executable = (
        (r"(?:nginx|openresty)(?:[ /-].*)?", "nginx|openresty", "nginx.exe|openresty.exe"),
        (r"redis(?:[ /-].*)?", "redis-server", "redis-server.exe"),
        (r"keepalive(?:d)?(?:[ /-].*)?", "keepalived", None),
        (r"(?:apache http server|httpd|apache2)(?:[ /-].*)?", "httpd|apache2", "httpd.exe"),
    )
    for pattern, bash_name, ps_name in executable:
        match = re.fullmatch(pattern, name)
        if match:
            return {shell: (marker, "executable") for shell, marker in (("bash", bash_name), ("powershell", ps_name)) if marker}
    java = (
        (r"(?:apache[- ]?)?tomcat(?:[ /-].*)?", "org.apache.catalina.startup.Bootstrap"),
        (r"(?:hadoop(?:[ /-]+[0-9]+(?:\.[0-9]+)*)?[ /-]+)?namenode(?:[ /-].*)?", "org.apache.hadoop.hdfs.server.namenode.NameNode"),
        (r"(?:hadoop(?:[ /-]+[0-9]+(?:\.[0-9]+)*)?[ /-]+)?datanode(?:[ /-].*)?", "org.apache.hadoop.hdfs.server.datanode.DataNode"),
        (r"(?:hadoop(?:[ /-]+[0-9]+(?:\.[0-9]+)*)?[ /-]+)?resourcemanager(?:[ /-].*)?", "org.apache.hadoop.yarn.server.resourcemanager.ResourceManager"),
        (r"(?:hadoop(?:[ /-]+[0-9]+(?:\.[0-9]+)*)?[ /-]+)?nodemanager(?:[ /-].*)?", "org.apache.hadoop.yarn.server.nodemanager.NodeManager"),
        (r"zookeeper[ /-]+(?:server|quorum)(?:[ /-].*)?", "org.apache.zookeeper.server.quorum.QuorumPeerMain"),
        (r"storm(?:[ /-]+[0-9]+(?:[.][0-9]+)*)?[ /-]+nimbus", "org.apache.storm.daemon.nimbus.Nimbus"),
        (r"storm(?:[ /-]+[0-9]+(?:[.][0-9]+)*)?[ /-]+supervisor", "org.apache.storm.daemon.supervisor.Supervisor"),
    )
    for pattern, marker in java:
        if re.fullmatch(pattern, name):
            return {shell: (marker, "java_class") for shell in ("bash", "powershell")}
    return {}
