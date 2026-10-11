"""Isolated entity extraction branch with full-text rules and chunked AI enrichment."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from urllib.parse import parse_qsl, unquote_plus, urlencode, urlsplit, urlunsplit

from config import (
    AI_API_KEY,
    AI_MAX_RETRIES,
    ENTITY_EXTRACTION_CHUNK_SIZE,
    ENTITY_EXTRACTION_CONCURRENCY,
    ENTITY_EXTRACTION_MAX_CHUNKS,
)

from .ai_client import create_chat_completion
from .material_index import MaterialIndex, build_material_index
from .material_security import SECRET_FIELD_RE, scrub_material_text

logger = logging.getLogger(__name__)

SUPPORTED_SUFFIXES = {".docx", ".doc", ".xlsx", ".xls", ".pdf", ".txt"}
METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")
METHOD_RE = re.compile(r"\b(" + "|".join(METHODS) + r")\b", re.IGNORECASE)
URL_RE = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)
IPV4_CANDIDATE_RE = re.compile(r"(?<![\w:.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
IP_LITERAL_CANDIDATE_RE = re.compile(r"(?<![\w:.])(?:[0-9A-Fa-f:.]{3,})(?![\w:.])")
DOTTED_HOST_RE = re.compile(
    r"(?<![@\w])(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+"
    r"[a-zA-Z]{2,63}(?![\w@])"
)
HOST_LABEL_RE = re.compile(
    r"(?:主机名|服务器名|节点名|hostname|host)\s*[:：=]\s*([a-zA-Z0-9][a-zA-Z0-9._-]{1,253})",
    re.IGNORECASE,
)
HOST_CONTEXT_RE = re.compile(r"(?:主机|服务器|节点|hostname|\bhost\b)", re.IGNORECASE)
NETWORK_CONTEXT_RE = re.compile(
    r"(?:\b(?:ip|ipv4|ipv6|host|hostname|server|node|address|port|gateway|netmask|subnet|dns|url)\b"
    r"|IP(?:v[46])?(?=\s|地址|信息|[:：=]|$)|URL(?=\s|地址|信息|[:：=]|$)"
    r"|地址|主机|服务器|节点|端口|网关|掩码|子网|域名|防火墙|路由)",
    re.IGNORECASE,
)
SECTION_NUMBER_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")
ACCOUNT_RE = re.compile(
    r"(?:用户名|账号|账户|user(?:name)?)\s*[:：=]\s*([A-Za-z0-9_.@-]{2,64})",
    re.IGNORECASE,
)
PERSONNEL_CONTEXT_RE = re.compile(
    r"(?:维护人员|维护工程师|维护人|联系人|负责人|开发人员|开发工程师|使用人|经办人|责任人|值班人员|所属厂商|厂商人员)",
    re.IGNORECASE,
)
PORT_RE = re.compile(r"(?:端口|port|listen|监听)\s*[:：=]?\s*(\d{1,5})", re.IGNORECASE)
ATTRIBUTE_LABELS = (
    "操作系统", "permissions", "permission", "environment", "consumer", "provider",
    "parameters", "parameter", "services", "service", "purpose", "角色", "权限",
    "环境", "系统", "服务", "用途", "参数", "提供方", "调用方", "role", "system", "os",
)
ATTRIBUTE_LABEL_PATTERN = "|".join(re.escape(label) for label in ATTRIBUTE_LABELS)
FIELD_RE = re.compile(
    rf"(?P<label>{ATTRIBUTE_LABEL_PATTERN})\s*[:：=]\s*(?P<value>.*?)(?=(?:\s+[\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z0-9_ /-]{{0,15}}\s*[:：=])|[,，;；\t]|$)",
    re.IGNORECASE,
)
PLACEHOLDER_VALUES = {"", "-", "--", "n/a", "na", "null", "none", "未知", "无", "待填写", "tbd", "xxx"}
ARTIFACT_SUFFIXES = (
    ".conf", ".out", ".log", ".sh", ".service", ".jar", ".war",
    ".class", ".gz", ".tar", ".txt", ".xml", ".properties", ".yml",
    ".yaml", ".json", ".sql", ".ini", ".pid",
)
CODE_PREFIXES = ("com.", "org.", "java.", "javax.", "sun.")
PROGRAM_FIELDS = ("version", "install_path", "config_path", "ports", "service_name", "runtime", "host", "system", "environment")
PROGRAM_LABELS = {
    "version": ("版本", "version"), "install_path": ("安装路径", "安装目录", "install_path"),
    "config_path": ("配置路径", "配置文件", "config_path"), "service_name": ("服务名", "服务名称", "service"),
    "runtime": ("运行方式", "运行环境", "runtime"), "host": ("主机", "服务器", "host"),
    "system": ("系统", "system"), "environment": ("环境", "environment"),
}


def extract_entity_information(root_dir: str, enabled: bool = True, material_index: MaterialIndex | None = None) -> dict:
    """Scan the complete extracted ZIP directory and return report payload."""
    result = _empty_result()
    partial = False
    try:
        index = material_index or build_material_index(root_dir)
        docs = index.docs
        blocks = index.blocks
        candidate_files = _candidate_files(root_dir)
        if not candidate_files:
            result["status"] = "empty"
            return result
        parse_errors = [block for block in blocks if block.get("parse_error")]
        if parse_errors:
            partial = True
            result["warnings"].extend(
                f"文件 {block.get('path') or block.get('file_name')} 结构化解析失败。"
                for block in parse_errors
            )

        usable_blocks = [{**block, "source_location": {**(block.get("source_location") or {}), "block_id": block.get("block_id")}} for block in index.entity_blocks()]
        parsed_paths = {
            str(doc.get("path") or doc.get("file_name") or "").replace("\\", "/")
            for doc in docs
        }
        structured_paths = {
            str(block.get("path") or block.get("file_name") or "").replace("\\", "/")
            for block in blocks
        }
        failed_paths = sorted(candidate_files - parsed_paths - structured_paths)
        if failed_paths:
            result["warnings"].extend(f"文件 {path} 未能提取可读文本。" for path in failed_paths)
            partial = True
        if not docs and not usable_blocks:
            result["status"] = "failed" if parse_errors else "empty"
            if not result["warnings"]:
                result["warnings"].append("没有可读取的材料文本。")
            return result

        accumulator = _Accumulator()
        for block in usable_blocks:
            accumulator.scan_document(block, _source_blocks([block]))

        ai_chunks, input_warnings, chunks_truncated = _build_ai_chunks(usable_blocks)
        result["warnings"].extend(input_warnings)
        if chunks_truncated:
            partial = True

        if enabled and ai_chunks and AI_API_KEY:
            result["ai_called"] = True
            ai_results = _extract_ai_chunks(ai_chunks)
            for chunk, payload, error in ai_results:
                if error:
                    block_refs = [
                        f"{block.get('path') or block.get('file_name')}#{block.get('block_id') or index + 1}"
                        for index, block in enumerate(chunk.get("blocks", []))
                    ]
                    block_label = "、".join(block_refs[:3]) or f"分块 {chunk['chunk_id']}"
                    logger.warning("实体提取 AI 分块失败 %s: %s", block_label, error)
                    result["warnings"].append(f"AI 材料块 {block_label} 提取失败，已保留其他结果。")
                    partial = True
                    continue
                accumulator.merge_ai(payload, _source_blocks(chunk["blocks"]))
        elif enabled and not AI_API_KEY:
            result["warnings"].append("未配置 AI 凭据，仅使用程序扫描结果。")
        elif not enabled:
            result["warnings"].append("实体提取 AI 已禁用，仅使用程序扫描结果。")

        payload = sanitize_extracted_information(accumulator.finalize())
        result["warnings"].extend(payload.pop("warnings", []))
        result.update(payload)
        result["warnings"].extend(index.warnings)
        partial = partial or bool(index.warnings)
        if result["status"] != "failed":
            result["status"] = "partial" if partial else "complete"
        result["warnings"] = _unique(result["warnings"])
        return result
    except Exception:
        logger.exception("实体提取支路异常")
        result["status"] = "failed"
        result["warnings"].append("实体提取支路发生异常。")
        return result


def _empty_result() -> dict:
    return {
        "status": "empty",
        "source_scope": "current_upload",
        "ai_called": False,
        "hosts": [],
        "interfaces": [],
        "accounts": [],
        "programs": [],
        "warnings": [],
    }


def _candidate_files(root_dir: str) -> set[str]:
    result = set()
    for current, _dirs, files in os.walk(root_dir):
        for name in files:
            if os.path.splitext(name)[1].lower() in SUPPORTED_SUFFIXES:
                result.add(os.path.relpath(os.path.join(current, name), root_dir).replace("\\", "/"))
    return result


def _source_blocks(blocks: list[dict]) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {}
    for block in blocks:
        path = str(block.get("path") or block.get("file_name") or "").replace("\\", "/")
        if path:
            for key in {path, os.path.basename(path)}:
                bucket = result.setdefault(key, [])
                if block not in bucket:
                    bucket.append(block)
    return result


def _find_source_location(line: str, source: str, source_blocks: dict[str, list[dict]], candidate: str = "") -> dict:
    candidates = source_blocks.get(source) or source_blocks.get(os.path.basename(source)) or []
    for block in candidates:
        if _text_contains(str(block.get("content") or ""), line):
            location = block.get("source_location")
            normalized = _normalize_location(location) if isinstance(location, dict) else {}
            matched_columns = [
                cell.get("column") for cell in block.get("source_columns", [])
                if candidate and _text_contains(str(cell.get("value") or ""), candidate)
            ]
            if len(matched_columns) == 1:
                normalized["column"] = matched_columns[0]
            return normalized
    return {}


def _location_sort_key(location: dict | None) -> tuple:
    location = location if isinstance(location, dict) else {}
    return (
        str(location.get("sheet") or ""),
        location.get("page") or 0,
        location.get("row") or 0,
        location.get("line") or 0,
        location.get("paragraph") or 0,
        location.get("table") or 0,
    )


def _build_ai_chunks(blocks: list[dict]) -> tuple[list[dict], list[str], bool]:
    chunks: list[dict] = []
    warnings = []
    current: list[dict] = []
    current_size = 0
    current_path = ""

    def flush() -> None:
        nonlocal current, current_size, current_path
        if not current:
            return
        chunks.append({
            "chunk_id": len(chunks) + 1,
            "blocks": current,
            "text": "\n\n".join(_format_block(block) for block in current),
        })
        current = []
        current_size = 0
        current_path = ""

    for block in sorted(blocks, key=lambda item: (
        str(item.get("path") or item.get("file_name") or ""),
        _location_sort_key(item.get("source_location")),
        str(item.get("block_id") or ""),
    )):
        path = str(block.get("path") or block.get("file_name") or "").replace("\\", "/")
        content, findings = _scrub_entity_secrets(str(block.get("content") or ""))
        content = _sanitize_urls_in_text(content)
        if findings:
            warnings.append(f"已清洗文件 {path} 中的疑似敏感凭据。")
        if not content.strip():
            continue
        safe_block = dict(block)
        safe_block["content"] = content
        formatted = _format_block(safe_block)
        if current and path != current_path:
            flush()
        if current and current_size + len(formatted) + 2 > ENTITY_EXTRACTION_CHUNK_SIZE:
            flush()
        if len(formatted) > ENTITY_EXTRACTION_CHUNK_SIZE:
            content_limit = max(1, ENTITY_EXTRACTION_CHUNK_SIZE - len(formatted) + len(content))
            for offset in range(0, len(content), content_limit):
                part = dict(safe_block)
                part["content"] = content[offset : offset + content_limit]
                part["block_id"] = f"{block.get('block_id', 'block')}-part-{offset // content_limit + 1}"
                if current:
                    flush()
                current = [part]
                current_size = len(_format_block(part))
                flush()
            continue
        current.append(safe_block)
        current_size += len(formatted) + 2
        current_path = path
    flush()

    truncated = len(chunks) > ENTITY_EXTRACTION_MAX_CHUNKS
    if truncated:
        skipped = [block for chunk in chunks[ENTITY_EXTRACTION_MAX_CHUNKS:] for block in chunk["blocks"]]
        locations = "、".join(f"{block.get('path')}#{block.get('block_id')}" for block in skipped[:8])
        warnings.append(
            f"材料分块数超过上限 {ENTITY_EXTRACTION_MAX_CHUNKS}，仅处理前 {ENTITY_EXTRACTION_MAX_CHUNKS} 块；规则扫描仍已处理全部材料。未进行 AI 深提的 {len(skipped)} 个内容块：{locations}。"
        )
        chunks = chunks[:ENTITY_EXTRACTION_MAX_CHUNKS]
    return chunks, warnings, truncated


def _format_block(block: dict) -> str:
    path = str(block.get("path") or block.get("file_name") or "").replace("\\", "/")
    location = block.get("source_location") if isinstance(block.get("source_location"), dict) else {}
    location_text = ", ".join(
        f"{key}={value}" for key, value in location.items() if value not in (None, "") and key != "block_id"
    )
    suffix = f" [{location_text}]" if location_text else ""
    block_id = str(block.get("block_id") or "")
    block_suffix = f" block_id={block_id}" if block_id else ""
    categories = ",".join(block.get("categories", []))
    return f"--- {path}{suffix}{block_suffix} categories={categories} ---\n{block.get('content', '')}"


def _extract_ai_chunks(chunks: list[dict]) -> list[tuple[dict, dict, Exception | None]]:
    workers = max(1, min(ENTITY_EXTRACTION_CONCURRENCY, len(chunks)))
    results: list[tuple[dict, dict, Exception | None] | None] = [None] * len(chunks)

    def run_one(index: int, chunk: dict):
        last_error: Exception | None = None
        for _attempt in range(max(1, AI_MAX_RETRIES)):
            try:
                return index, _call_ai(chunk["text"]), None
            except Exception as exc:
                last_error = exc
        return index, {}, last_error

    if workers == 1:
        completed = [run_one(index, chunk) for index, chunk in enumerate(chunks)]
    else:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="entity-extract") as pool:
            futures = [pool.submit(run_one, index, chunk) for index, chunk in enumerate(chunks)]
            completed = [future.result() for future in as_completed(futures)]
    for index, payload, error in completed:
        results[index] = (chunks[index], payload, error)
    return [item for item in results if item is not None]


def _call_ai(text: str) -> dict:
    prompt = """你是交维材料实体提取器。只根据给定材料返回 JSON，不要解释。
只提取 hosts、interfaces、accounts、programs 四个数组。每条记录必须包含 source_file、source_block_id、source_column、evidence 和 confidence；source_block_id 必须逐字采用来源标题中的 block_id，source_column 是材料标题中 1 起始的列号，没有明确列时为 null，evidence 必须是对应块中的原文片段。
一个材料块或表格行代表一个局部上下文，不得把不同的行、段落或无关实体拼成一条记录。表格字段只能取自对应表头的单元格；账号只能从明确的账号/用户名字段提取；接口方法只能来自该行明确的请求方法字段或紧邻接口的文字。多个主机名或多个 IP 出现在同一块但没有明确对应关系时，分别输出，不要按顺序配对，不要把多个值合并成一台主机。属性只能关联到材料明确指向的唯一实体；无法确认时留空。字段没有证据时使用空字符串或空数组。不要创建材料没有出现的实体或关系，不要输出密码、Token、Cookie、私钥或访问密钥。
confidence 只能是 high、medium、low。
格式：{"hosts":[{"hostname":"","ips":[],"ports":[],"system":"","os":"","environment":"","services":[],"source_file":"","source_block_id":"","source_column":null,"evidence":"","confidence":"medium"}],"interfaces":[{"url":"","method":"","name":"","parameters":[],"purpose":"","provider":"","consumer":"","source_file":"","source_block_id":"","source_column":null,"evidence":"","confidence":"medium"}],"accounts":[{"username":"","system":"","host":"","role":"","permissions":[],"purpose":"","source_file":"","source_block_id":"","source_column":null,"evidence":"","confidence":"medium"}]}"""
    prompt += '\n仅从相应类别块提取：asset_host->hosts，interface->interfaces，account->accounts，program->programs。普通 URL 的域名不能当主机；仅明确主机字段或资产语义可作为主机。programs 字段为 name, version, install_path, config_path, ports, service_name, runtime, host, system, environment, attributes。必须有原文证据及 source_file、source_block_id、evidence、confidence。不要推测路径用途。'
    prompt += '\n输出 JSON 还必须包含 "programs": [{"name":"","version":"","install_path":"","config_path":"","ports":[],"service_name":"","runtime":"","host":"","system":"","environment":"","attributes":{},"source_file":"","source_block_id":"","source_column":null,"evidence":"","confidence":"medium"}]，没有程序时返回空数组。'
    response = create_chat_completion(
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": f"【材料】\n{text}"},
        ],
        json_object=True,
    )
    raw = response.choices[0].message.content or "{}"
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("AI 返回不是 JSON 对象")
    return payload


class _Accumulator:
    def __init__(self):
        self.hosts: list[dict] = []
        self.interfaces: dict[tuple[str, str], dict] = {}
        self.accounts: dict[tuple[str, str, str], dict] = {}
        self.programs: dict[tuple[str, str], dict] = {}
        self._host_lookup: dict[str, dict] = {}
        self.warnings: list[str] = []

    def scan_document(self, doc: dict, location_blocks: dict[str, list[dict]] | None = None) -> None:
        source = str(doc.get("path") or doc.get("file_name") or "").replace("\\", "/")
        content, findings = _scrub_entity_secrets(str(doc.get("content") or ""))
        source_blocks = (location_blocks or {}).get(source) or (location_blocks or {}).get(os.path.basename(source)) or []
        blocks_by_line: dict[str, list[dict]] = {}
        structured_lines = set()
        for block in source_blocks:
            if "program" in block.get("categories", []) and block.get("source_columns"):
                self._scan_program_table(block)
            block_content = str(block.get("content") or "")
            for block_line in block_content.splitlines():
                key = _line_key(block_line)
                if key:
                    blocks_by_line.setdefault(key, []).append(block)
            if block.get("source_columns") and self._scan_structured_block(block):
                structured_lines.update(_line_key(block_line) for block_line in block_content.splitlines() if _line_key(block_line))
        lines = content.splitlines() or ([content] if content else [])

        def find_location(line: str, candidate: str = "") -> dict:
            matches = blocks_by_line.get(_line_key(line), [])
            if matches:
                block = matches[0]
                location = _normalize_location(block.get("source_location") or {})
                matched_columns = [
                    cell.get("column") for cell in block.get("source_columns", [])
                    if candidate and _text_contains(str(cell.get("value") or ""), candidate)
                ]
                if len(matched_columns) == 1:
                    location["column"] = matched_columns[0]
                return location
            return _find_source_location(line, source, location_blocks or {}, candidate)

        for line_number, line in enumerate(lines, start=1):
            if not line.strip() or line.strip().startswith("==="):
                continue
            if _line_key(line) in structured_lines:
                continue
            evidence = _clean_evidence(line)
            if not evidence:
                continue
            categories = set(doc.get("categories", {"asset_host", "interface", "account", "program"}))
            if "program" in categories:
                self._scan_program_line(line, source, evidence, find_location(line))
            location = find_location(line)
            if not location:
                location = {"line": line_number}
            ips = _extract_ips(line) if "asset_host" in categories else []
            urls = _extract_urls(line)
            hostname_candidates = _extract_hostname_candidates(line, urls, ips) if "asset_host" in categories else []
            cells = line.split("\t")
            attributes = _extract_attributes(line, [], [])
            entities = [(value, "ip") for value in ips]
            entities.extend(hostname_candidates)
            for ip in ips:
                host = self._get_host(ip, "ip")
                item_location = find_location(line, ip) or location
                if len(entities) == 1:
                    self._apply_host_attributes(host, attributes, source, evidence, item_location, "rule", "high")
                else:
                    self._add_record_evidence(host, source, evidence, item_location, "rule", "high")
            for hostname, method in hostname_candidates:
                host = self._get_host(hostname, method)
                item_location = find_location(line, hostname) or location
                if len(entities) == 1:
                    self._apply_host_attributes(host, attributes, source, evidence, item_location, "rule", "high")
                else:
                    self._add_record_evidence(host, source, evidence, item_location, "rule", "high")
            if len(ips) == 1 and len(hostname_candidates) == 1 and hostname_candidates[0][1] == "explicit_label":
                ip_host = self._get_host(ips[0], "ip")
                hostname_host = self._get_host(hostname_candidates[0][0], hostname_candidates[0][1])
                self._merge_hosts(ip_host, hostname_host)
                self._apply_host_attributes(ip_host, attributes, source, evidence, location, "rule", "high")
            for url in urls if "interface" in categories else []:
                method_match = METHOD_RE.search(line)
                method = method_match.group(1).upper() if method_match else ""
                item_location = find_location(line, url) or location
                url_attributes = attributes if len(urls) == 1 and len(entities) <= 1 else {}
                self._add_interface(url, method, source, evidence, location=item_location, extraction_method="rule", confidence="high", attributes=url_attributes)
            account_match = ACCOUNT_RE.search(line) if "account" in categories else None
            if account_match:
                username = _safe_value(account_match.group(1))
                if username:
                    host = ips[0] if len(ips) == 1 and not hostname_candidates else (hostname_candidates[0][0] if len(hostname_candidates) == 1 and not ips else "")
                    system = _extract_label(line, ("系统", "system"))
                    item_location = find_location(line, username) or location
                    account_attributes = attributes if len(entities) <= 1 else {}
                    self._add_account(username, system, host, source, evidence, location=item_location, extraction_method="rule", confidence="high", attributes=account_attributes)
        if findings:
            # The caller adds a general warning; keeping redacted evidence is safe.
            pass

    def _scan_structured_block(self, block: dict) -> bool:
        """Extract one table row using explicit column semantics."""
        columns = [cell for cell in block.get("source_columns", []) if isinstance(cell, dict)]
        groups: dict[str, list[dict]] = {}
        for cell in columns:
            kind = _structured_field_kind(cell.get("header"))
            if kind:
                groups.setdefault(kind, []).append(cell)
        if not groups:
            return False
        headers = [str(value or "").strip() for value in block.get("source_headers", [])]
        values = [str(cell.get("value") or "").strip() for cell in columns]
        if headers and values and values == [value for value in headers if value]:
            return True
        source = str(block.get("path") or block.get("file_name") or "").replace("\\", "/")
        evidence = _clean_evidence(block.get("content"))
        if not evidence:
            return True
        location = _normalize_location(block.get("source_location") or {})
        confidence = "high"
        host_cells = [*groups.get("host", []), *groups.get("host_ip", [])]
        ip_cells = [*groups.get("ip", []), *groups.get("host_ip", [])]
        categories = set(block.get("categories", {"asset_host", "interface", "account", "program"}))
        if "asset_host" not in categories:
            host_cells, ip_cells = [], []
        ip_values = list(dict.fromkeys(value for cell in ip_cells for value in _extract_ips(str(cell.get("value") or ""))))
        urls = list(dict.fromkeys(value for cell in groups.get("url", []) for value in _extract_urls(str(cell.get("value") or "")))) if "interface" in categories else []
        host_entities = []
        for cell in host_cells:
            for raw_value in _split_cell_values(cell.get("value")):
                value = _normalize_hostname(raw_value)
                if value and not _is_artifact_name(value) and value not in host_entities:
                    host_entities.append(value)
        target_hosts = [self._get_host(value, "table_column") for value in host_entities]
        target_ips = [self._get_host(value, "table_column") for value in ip_values]
        all_targets = [host for host in [*target_hosts, *target_ips] if host]
        if len(host_entities) == 1 and len(ip_values) == 1:
            target = self._merge_hosts(target_hosts[0], target_ips[0])
        elif len(all_targets) == 1:
            target = all_targets[0]
        else:
            target = None
        attributes = _structured_attributes(groups)
        if target:
            self._apply_host_attributes(target, attributes, source, evidence, location, "rule", confidence)
        else:
            for candidate in all_targets:
                self._add_record_evidence(candidate, source, evidence, location, "rule", confidence)

        method_values = [_safe_value(cell.get("value")).upper() for cell in groups.get("method", [])]
        method = next((value for value in method_values if value in METHODS), "")
        for url in urls:
            self._add_interface(url, method, source, evidence, location=location, extraction_method="rule", confidence=confidence, attributes=_structured_interface_attributes(groups))

        for cell in groups.get("account", []) if "account" in categories else []:
            username = _safe_value(cell.get("value"))
            if (
                not username
                or _is_artifact_name(username)
                or _looks_like_person_name(username)
                or PERSONNEL_CONTEXT_RE.search(str(cell.get("header") or ""))
            ):
                continue
            system_values = _structured_values(groups, "system")
            account_host = host_entities[0] if len(host_entities) == 1 and len(ip_values) == 0 else (ip_values[0] if len(ip_values) == 1 and len(host_entities) == 0 else "")
            account_system = system_values[0] if len(system_values) == 1 else ""
            account_location = {**location, "column": cell.get("column")} if cell.get("column") else location
            self._add_account(username, account_system, account_host, source, evidence, location=account_location, extraction_method="rule", confidence=confidence, attributes=_structured_account_attributes(groups))
        return True

    def merge_ai(self, payload: dict, source_blocks: dict[str, list[dict]]) -> None:
        for item in _list_items(payload.get("hosts")):
            source_block, evidence = _ai_source(item, source_blocks)
            if not source_block or ("categories" in source_block and "asset_host" not in source_block["categories"]):
                continue
            source = str(source_block.get("path") or source_block.get("file_name") or "")
            location = source_block.get("source_location") or {}
            attributes = {key: item.get(key) for key in ("system", "os", "environment", "services", "ports")}
            hostname = _safe_value(item.get("hostname") or item.get("host"))
            if hostname and _is_artifact_name(hostname):
                hostname = ""
            ip_values = item.get("ips") or item.get("ip") or []
            if isinstance(ip_values, str):
                ip_values = [ip_values]
            ips = list(dict.fromkeys(_normalize_ip(value) for value in ip_values))
            ips = [value for value in ips if value]
            explicit_host = hostname.casefold() in {value.casefold() for value in HOST_LABEL_RE.findall(str(source_block.get("content") or ""))} or any(_structured_field_kind(cell.get("header")) in {"host", "host_ip"} for cell in source_block.get("source_columns", []))
            if hostname and (not explicit_host or not _ai_value_supported(source_block, "host", hostname, evidence)):
                hostname = ""
            ips = [value for value in ips if _ai_value_supported(source_block, "ip", value, evidence)]
            attributes = _ai_evidenced_attributes(attributes, source_block, evidence)
            entities = []
            if hostname:
                entities.append((hostname, "host"))
            entities.extend((value, "ip") for value in ips)
            if not entities:
                continue
            explicitly_paired = (
                len(entities) == 2
                and bool(hostname)
                and len(ips) == 1
                and _explicit_host_ip_relation(source_block, hostname, ips[0], evidence)
            )
            if explicitly_paired:
                host = self._merge_hosts(self._get_host(hostname, "ai"), self._get_host(ips[0], "ai"))
                if host is not None:
                    self._apply_host_attributes(host, attributes, source, evidence, location, "ai", _confidence(item.get("confidence")))
            else:
                for identifier, kind in entities:
                    host = self._get_host(identifier, "ai")
                    if host is None:
                        logger.debug("跳过无法规范化的 AI 主机标识: %r", identifier)
                        continue
                    if len(entities) == 1:
                        self._apply_host_attributes(host, attributes, source, evidence, location, "ai", _confidence(item.get("confidence")))
                    else:
                        self._add_record_evidence(host, source, evidence, location, "ai", _confidence(item.get("confidence")))

        for item in _list_items(payload.get("interfaces")):
            source_block, evidence = _ai_source(item, source_blocks)
            url = _normalize_url(item.get("url"))
            if not source_block or not url or ("categories" in source_block and "interface" not in source_block["categories"]):
                continue
            source = str(source_block.get("path") or source_block.get("file_name") or "")
            method = _safe_value(item.get("method")).upper()
            attrs = {key: item.get(key) for key in ("parameters", "purpose", "provider", "consumer")}
            if not _ai_value_supported(source_block, "url", url, evidence):
                continue
            if method and not _ai_value_supported(source_block, "method", method, evidence):
                method = ""
            attrs = _ai_evidenced_attributes(attrs, source_block, evidence)
            name = _safe_value(item.get("name"))
            if name and not _ai_value_supported(source_block, "url_name", name, evidence):
                name = ""
            self._add_interface(url, method, source, evidence, name, source_block.get("source_location") or {}, "ai", _confidence(item.get("confidence")), attrs)

        for item in _list_items(payload.get("accounts")):
            source_block, evidence = _ai_source(item, source_blocks)
            username = _safe_value(item.get("username") or item.get("user"))
            if not source_block or not username or ("categories" in source_block and "account" not in source_block["categories"]):
                continue
            source = str(source_block.get("path") or source_block.get("file_name") or "")
            attrs = {key: item.get(key) for key in ("role", "permissions", "purpose")}
            if not _ai_account_supported(source_block, username, evidence, item.get("source_column")):
                continue
            system = _safe_value(item.get("system"))
            host_value = _safe_value(item.get("host") or item.get("ip"))
            if system and not _ai_value_supported(source_block, "system", system, evidence):
                system = ""
            if host_value and not _ai_value_supported(source_block, "host", host_value, evidence):
                host_value = ""
            attrs = _ai_evidenced_attributes(attrs, source_block, evidence)
            self._add_account(
                username,
                system,
                host_value,
                source,
                evidence,
                location=source_block.get("source_location") or {},
                extraction_method="ai",
                confidence=_confidence(item.get("confidence")),
                attributes=attrs,
            )

        for item in _list_items(payload.get("programs")):
            source_block, evidence = _ai_source(item, source_blocks)
            name = _safe_value(item.get("name"))
            if not source_block or not name or not _value_supported_by_evidence(name, evidence):
                continue
            if "categories" in source_block and "program" not in source_block["categories"]:
                continue
            if source_block.get("source_columns") and not any(str(cell.get("header") or "").strip().lower() in {"程序名称", "软件名称", "程序名", "软件名", "program", "software", "软件", "程序"} and _text_contains(str(cell.get("value") or ""), name) for cell in source_block["source_columns"]):
                continue
            attrs = _program_evidenced_attributes({key: item.get(key) for key in PROGRAM_FIELDS}, source_block, evidence)
            attrs["ports"] = _extract_port_values(attrs.get("ports", []))
            extra = item.get("attributes")
            if isinstance(extra, dict):
                attrs["attributes"] = {key: _safe_value(value) for key, value in extra.items() if not SECRET_FIELD_RE.search(str(key)) and _safe_value(value) and _value_supported_by_evidence(value, evidence)}
            self._add_program(name, attrs, source_block, evidence, "ai", _confidence(item.get("confidence")))

    def _get_host(self, identifier: str, method: str = "") -> dict | None:
        identifier = _normalize_ip(identifier) or _normalize_hostname(identifier)
        if not identifier:
            return None
        host = self._host_lookup.get(identifier)
        if host is not None:
            _add_field(host, "extraction_methods", method)
            return host
        host = {
            "ips": [],
            "hostnames": [],
            "system": "",
            "ports": [],
            "os": "",
            "environment": "",
            "services": [],
            "sources": [],
            "evidence": [],
            "source_evidence": [],
            "conflicts": [],
            "extraction_methods": [],
        }
        if _normalize_ip(identifier):
            host["ips"].append(identifier)
        else:
            host["hostnames"].append(identifier)
        self.hosts.append(host)
        self._host_lookup[identifier] = host
        _add_field(host, "extraction_methods", method)
        return host

    def _merge_hosts(self, left: dict | None, right: dict | None) -> dict | None:
        if left is None:
            return right
        if right is None or left is right:
            return left
        for value in right.get("ips", []):
            _add_field(left, "ips", value)
            self._host_lookup[value] = left
        for value in right.get("hostnames", []):
            _add_field(left, "hostnames", value)
            self._host_lookup[value] = left
        for key in ("system", "os", "environment"):
            self._merge_attribute(left, key, right.get(key, ""), key, right.get("sources", []))
        for key in ("ports", "services", "sources", "evidence", "source_evidence", "conflicts", "extraction_methods"):
            for value in right.get(key, []):
                _add_field(left, key, value)
        if right in self.hosts:
            self.hosts.remove(right)
        return left

    def _add_interface(self, url: str, method: str, source: str, evidence: str, name: str = "", location: dict | None = None, extraction_method: str = "rule", confidence: str = "high", attributes: dict | None = None) -> None:
        key = (url, method)
        record = self.interfaces.setdefault(
            key,
            {"url": url, "method": method, "name": "", "parameters": [], "purpose": "", "provider": "", "consumer": "", "sources": [], "evidence": [], "source_evidence": [], "conflicts": []},
        )
        self._merge_attribute(record, "name", name, "name", [source])
        for attr, value in (attributes or {}).items():
            self._merge_attribute(record, attr, value, attr, [source])
        self._add_record_evidence(record, source, evidence, location or {}, extraction_method, confidence)

    def _merge_attribute(self, record: dict, key: str, value, field_name: str, sources: list[str]) -> None:
        values = _safe_values(value)
        if key == "ports":
            values = _extract_port_values(values)
        if not values:
            return
        current = record.get(key)
        is_collection = key in {"ports", "services", "parameters", "permissions"}
        if is_collection:
            merged = list(current) if isinstance(current, list) else ([current] if current else [])
            for value in values:
                if value not in merged:
                    merged.append(value)
            record[key] = merged
            return
        merged_values = list(current) if isinstance(current, list) else ([current] if current else [])
        for value in values:
            if value not in merged_values:
                merged_values.append(value)
        if len(merged_values) == 1:
            record[key] = merged_values[0]
        elif merged_values:
            record[key] = merged_values
            conflicts = record.setdefault("conflicts", [])
            conflict = next((item for item in conflicts if item.get("field") == field_name), None)
            if conflict is None:
                conflict = {"field": field_name, "values": [], "sources": []}
                conflicts.append(conflict)
            conflict["values"] = merged_values
            conflict["sources"] = _unique([*conflict.get("sources", []), *record.get("sources", []), *sources])
            self.warnings.append(f"实体属性冲突：{field_name}")

    def _apply_host_attributes(self, host: dict | None, attributes: dict, source: str, evidence: str, location: dict, extraction_method: str, confidence: str) -> None:
        if host is None:
            return
        for field in ("system", "os", "environment", "ports", "services"):
            self._merge_attribute(host, field, attributes.get(field), field, [source])
        self._add_record_evidence(host, source, evidence, location, extraction_method, confidence)

    def _add_record_evidence(self, record: dict, source: str, evidence: str, location: dict, extraction_method: str, confidence: str) -> None:
        _add_field(record, "sources", source)
        _add_field(record, "evidence", evidence)
        entry = {
            "source_file": source,
            "location": _normalize_location(location),
            "evidence": evidence,
            "extraction_method": extraction_method,
            "confidence": _confidence(confidence),
        }
        if entry not in record.setdefault("source_evidence", []):
            record["source_evidence"].append(entry)
        provenance = record.setdefault("field_provenance", {})
        field_values = [(field, value) for field, value in record.items() if field != "attributes"]
        field_values.extend((f"attributes.{field}", value) for field, value in record.get("attributes", {}).items())
        for field, value in field_values:
            if field in {"sources", "evidence", "source_evidence", "conflicts", "field_provenance", "extraction_methods", "id", "confidence"}:
                continue
            for alternative in value if isinstance(value, list) else [value]:
                if not _value_supported_by_evidence(alternative, evidence):
                    continue
                alternatives = provenance.setdefault(field, [])
                matched = next((item for item in alternatives if item.get("value") == alternative), None)
                if matched is None:
                    matched = {"value": alternative, "sources": [], "source_evidence": []}
                    alternatives.append(matched)
                _add_field(matched, "sources", source)
                if entry not in matched["source_evidence"]:
                    matched["source_evidence"].append(dict(entry))
        for conflict in record.get("conflicts", []):
            conflict["alternatives"] = deepcopy(provenance.get(conflict.get("field"), []))

    def _add_account(self, username: str, system: str, host: str, source: str, evidence: str, location: dict | None = None, extraction_method: str = "rule", confidence: str = "high", attributes: dict | None = None) -> None:
        host_ip = _normalize_ip(host)
        host_name = _normalize_hostname(host)
        host = host_ip or ("" if _is_artifact_name(host_name) else host_name) or ""
        system = _safe_value(system)
        key = (_normalize_text(system), _normalize_text(host), _normalize_text(username))
        if not system and not host:
            key = ("source:" + source, "", _normalize_text(username))
        record = self.accounts.get(key)
        if record is None and (system or host):
            compatible = [
                candidate for candidate in self.accounts.values()
                if _normalize_text(candidate.get("username")) == _normalize_text(username)
                and (not candidate.get("system") or not system or _normalize_text(candidate["system"]) == _normalize_text(system))
                and (not candidate.get("host") or not host or _normalize_text(candidate["host"]) == _normalize_text(host))
                and (
                    (candidate.get("system") and system and _normalize_text(candidate["system"]) == _normalize_text(system))
                    or (candidate.get("host") and host and _normalize_text(candidate["host"]) == _normalize_text(host))
                    or (not candidate.get("system") and not candidate.get("host") and source in candidate.get("sources", []))
                )
            ]
            if len(compatible) == 1:
                record = compatible[0]
                if not record.get("system"):
                    record["system"] = system
                if not record.get("host"):
                    record["host"] = host
        if record is None:
            record = {"username": username, "system": system, "host": host, "role": "", "permissions": [], "purpose": "", "sources": [], "evidence": [], "source_evidence": [], "conflicts": []}
            self.accounts[key] = record
        for attr, value in (attributes or {}).items():
            self._merge_attribute(record, attr, value, attr, [source])
        self._add_record_evidence(record, source, evidence, location or {}, extraction_method, confidence)

    def finalize(self) -> dict:
        hosts = []
        for host in self.hosts:
            host = dict(host)
            host["ips"] = sorted(set(host.get("ips", [])))
            host["hostnames"] = sorted(set(host.get("hostnames", [])))
            host["sources"] = sorted(set(host.get("sources", [])))
            host["evidence"] = _unique(host.get("evidence", []))
            host["source_evidence"] = _unique_dicts(host.get("source_evidence", []))
            host["confidence"] = _aggregate_confidence(host["source_evidence"])
            host["extraction_methods"] = sorted(set(host.get("extraction_methods", [])))
            if not host["ips"] and not host["hostnames"]:
                continue
            host["id"] = _make_id("host", host["ips"] + host["hostnames"])
            hosts.append(host)
        host_lookup = {}
        for host in hosts:
            for value in host["ips"] + host["hostnames"]:
                host_lookup[value] = host["id"]

        interfaces = []
        for record in self.interfaces.values():
            item = dict(record)
            item["sources"] = sorted(set(item.get("sources", [])))
            item["evidence"] = _unique(item.get("evidence", []))
            item["source_evidence"] = _unique_dicts(item.get("source_evidence", []))
            item["confidence"] = _aggregate_confidence(item["source_evidence"])
            host_values = _url_host_values(item["url"])
            target = next((host_lookup.get(value) for value in host_values if host_lookup.get(value)), None)
            if target:
                item["host_id"] = target
                item["association_method"] = "rule"
            item["id"] = _make_id("interface", [item["url"], item["method"]])
            interfaces.append(item)

        accounts = []
        for record in self.accounts.values():
            item = dict(record)
            item["sources"] = sorted(set(item.get("sources", [])))
            item["evidence"] = _unique(item.get("evidence", []))
            item["source_evidence"] = _unique_dicts(item.get("source_evidence", []))
            item["confidence"] = _aggregate_confidence(item["source_evidence"])
            host_value = _normalize_ip(item.get("host")) or _normalize_hostname(item.get("host"))
            if host_value and host_lookup.get(host_value):
                item["host_id"] = host_lookup[host_value]
                item["association_method"] = "explicit"
            item["id"] = _make_id("account", [item.get("system"), item.get("host"), item["username"], *item["sources"]])
            accounts.append(item)

        programs = []
        for program_key, record in self.programs.items():
            item = dict(record)
            item["sources"] = sorted(set(item.get("sources", [])))
            item["evidence"] = _unique(item.get("evidence", []))
            item["source_evidence"] = _unique_dicts(item.get("source_evidence", []))
            item["confidence"] = _aggregate_confidence(item["source_evidence"])
            item["id"] = _make_id("program", [*program_key])
            host_value = _normalize_ip(item.get("host")) or _normalize_hostname(item.get("host"))
            if host_value and host_lookup.get(host_value):
                item["host_id"] = host_lookup[host_value]
                item["association_method"] = "explicit"
            programs.append(item)

        return {
            "hosts": hosts,
            "interfaces": interfaces,
            "accounts": accounts,
            "programs": programs,
            "warnings": _unique(self.warnings),
        }

    def _scan_program_line(self, line: str, source: str, evidence: str, location: dict) -> None:
        names = re.findall(r"(?i)(?<![\w.-])(nginx|keepalived|keepalive|redis|tomcat|apache|haproxy|mysql|postgresql)(?![\w-])", line)
        explicit_name = _program_label(line, ("程序名称", "软件名称", "程序名", "program", "software"))
        if explicit_name:
            names.append(explicit_name)
        if len(set(name.casefold() for name in names)) != 1:
            return
        attrs = {field: _program_label(line, labels) for field, labels in PROGRAM_LABELS.items()}
        attrs["ports"] = _extract_port_values(PORT_RE.findall(line))
        attrs = _evidenced_attributes(attrs, evidence)
        if not attrs:
            return
        self._add_program(names[0], attrs, {"path": source, "source_location": location}, evidence, "rule", "high")

    def _scan_program_table(self, block: dict) -> bool:
        columns = block.get("source_columns", [])
        name_columns = [cell for cell in columns if str(cell.get("header") or "").strip().lower() in {"程序名称", "软件名称", "程序名", "软件名", "program", "software", "软件", "程序"}]
        if len(name_columns) != 1:
            return False
        name = _safe_value(name_columns[0].get("value"))
        if not name:
            return False
        attrs = {}
        for cell in columns:
            header = str(cell.get("header") or "").strip().lower()
            for field, labels in PROGRAM_LABELS.items():
                if header in labels:
                    attrs[field] = _safe_value(cell.get("value"))
            if header in {"端口", "监听端口", "port", "ports"}:
                attrs["ports"] = _extract_port_values(cell.get("value"))
        evidence = _clean_evidence(block.get("content"))
        self._add_program(name, _evidenced_attributes(attrs, evidence), block, evidence, "rule", "high")
        return True

    def _add_program(self, name: str, attrs: dict, block: dict, evidence: str, method: str, confidence: str) -> None:
        source = str(block.get("path") or block.get("file_name") or "")
        identity = [_normalize_text(attrs.get(field)) for field in ("host", "system", "environment", "install_path")]
        scope = "|".join(identity) if any(identity) else f"{source}#{block.get('block_id') or block.get('source_location')}"
        key = (_normalize_text(name), scope)
        record = self.programs.setdefault(key, {"name": name, **{field: ([] if field == "ports" else "") for field in PROGRAM_FIELDS}, "attributes": {}, "sources": [], "evidence": [], "source_evidence": [], "conflicts": []})
        for field, value in attrs.items():
            if field == "attributes":
                for attribute, attribute_value in value.items():
                    self._merge_attribute(record["attributes"], attribute, attribute_value, f"attributes.{attribute}", [source])
                for conflict in record["attributes"].pop("conflicts", []):
                    existing = next((item for item in record["conflicts"] if item.get("field") == conflict.get("field")), None)
                    if existing is None:
                        record["conflicts"].append(conflict)
                    else:
                        existing.update(conflict)
            else:
                self._merge_attribute(record, field, value, field, [source])
        self._add_record_evidence(record, source, evidence, block.get("source_location") or {}, method, confidence)


def _extract_ips(text: str) -> list[str]:
    values = []
    for match in IPV4_CANDIDATE_RE.finditer(text):
        token = match.group(0)
        if _is_probable_section_number(text, match.start(), match.end(), token):
            continue
        normalized = _normalize_ip(token)
        if normalized and normalized not in values:
            values.append(normalized)
    for match in IP_LITERAL_CANDIDATE_RE.finditer(text):
        token = match.group(0)
        if "." in token:
            continue
        normalized = _normalize_ip(token.strip("[](),;"))
        if normalized and normalized not in values:
            values.append(normalized)
    return values


def _extract_attributes(line: str, cells: list[str], headers: list[str]) -> dict:
    attributes: dict = {}
    ports = _extract_port_values(PORT_RE.findall(line))
    if ports:
        attributes["ports"] = ports
    for match in FIELD_RE.finditer(line):
        label = match.group("label").strip().lower()
        value = _safe_value(match.group("value"))
        if not value:
            continue
        if any(token in label for token in ("服务", "service")):
            attributes.setdefault("services", []).append(value)
        elif any(token in label for token in ("操作系统", "os")):
            attributes["os"] = value
        elif any(token in label for token in ("环境", "environment")):
            attributes["environment"] = value
        elif any(token in label for token in ("角色", "role")):
            attributes["role"] = value
        elif any(token in label for token in ("权限", "permission")):
            attributes["permissions"] = [value]
        elif any(token in label for token in ("用途", "purpose")):
            attributes["purpose"] = value
        elif any(token in label for token in ("参数", "parameter")):
            attributes["parameters"] = [value]
        elif any(token in label for token in ("提供方", "provider")):
            attributes["provider"] = value
        elif any(token in label for token in ("调用方", "consumer")):
            attributes["consumer"] = value
        elif any(token in label for token in ("系统", "system")):
            attributes["system"] = value
    for index, header in enumerate(headers or []):
        if index >= len(cells):
            continue
        value = _safe_value(cells[index])
        normalized = _normalize_text(header)
        if not value or not normalized:
            continue
        if any(token in normalized for token in ("端口", "port")):
            attributes.setdefault("ports", []).extend(_extract_port_values(value))
        elif any(token in normalized for token in ("操作系统", "os")):
            attributes["os"] = value
        elif any(token in normalized for token in ("环境", "environment")):
            attributes["environment"] = value
        elif any(token in normalized for token in ("服务", "service")):
            attributes.setdefault("services", []).append(value)
        elif any(token in normalized for token in ("系统", "system")):
            attributes["system"] = value
        elif any(token in normalized for token in ("角色", "role")):
            attributes["role"] = value
        elif any(token in normalized for token in ("权限", "permission")):
            attributes["permissions"] = [value]
        elif any(token in normalized for token in ("用途", "purpose")):
            attributes["purpose"] = value
        elif any(token in normalized for token in ("参数", "parameter")):
            attributes["parameters"] = [value]
        elif any(token in normalized for token in ("提供方", "provider")):
            attributes["provider"] = value
        elif any(token in normalized for token in ("调用方", "consumer")):
            attributes["consumer"] = value
    return attributes


def _extract_port_values(value) -> list[int]:
    raw_values = value if isinstance(value, list) else [value]
    ports: list[int] = []
    for raw in raw_values:
        matches = PORT_RE.findall(str(raw)) or re.findall(r"(?<!\d)(\d{1,5})(?!\d)", str(raw))
        for match in matches:
            try:
                port = int(match)
            except (TypeError, ValueError):
                continue
            if 1 <= port <= 65535 and port not in ports:
                ports.append(port)
    return ports


def _is_probable_section_number(text: str, start: int, end: int, token: str) -> bool:
    """Reject dotted document headings such as ``2.2.1.1 功能介绍``."""
    if not SECTION_NUMBER_RE.fullmatch(token):
        return False

    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end < 0:
        line_end = len(text)
    prefix = text[line_start:start].strip(" \t\ufeff")
    suffix = text[end:line_end]

    if prefix or not re.match(r"^[ \t]+", suffix):
        return False
    title = suffix.strip()
    if not title or NETWORK_CONTEXT_RE.search(title):
        return False
    return bool(re.search(r"[A-Za-z\u4e00-\u9fff]", title))


def _extract_urls(text: str) -> list[str]:
    result = []
    for raw in URL_RE.findall(text):
        value = _normalize_url(raw.rstrip(".,;:)]}，。；：）】"))
        if value and value not in result:
            result.append(value)
    return result


def _extract_hostname_candidates(
    text: str,
    urls: list[str],
    ips: list[str] | None = None,
) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []

    def add(value, method: str, reject_artifacts: bool = True) -> None:
        normalized = _normalize_hostname(value)
        if not normalized or _normalize_ip(normalized):
            return
        if reject_artifacts and _is_artifact_name(normalized):
            return
        item = (normalized, method)
        if item not in result and not any(existing[0] == normalized for existing in result):
            result.append(item)

    for match in HOST_LABEL_RE.findall(text):
        add(match, "explicit_label")
    if ips and HOST_CONTEXT_RE.search(text):
        for match in DOTTED_HOST_RE.findall(text):
            add(match, "ip_context")
    return result


def _extract_hostnames(text: str, urls: list[str]) -> list[str]:
    """Compatibility wrapper for callers that only need trusted names."""
    return [name for name, _method in _extract_hostname_candidates(text, urls, _extract_ips(text))]


def _hostname_header_columns(cells: list[str]) -> set[int]:
    accepted = {"主机", "主机名", "主机名称", "服务器名", "服务器名称", "节点名", "hostname", "host"}
    result = set()
    for index, cell in enumerate(cells):
        normalized = re.sub(r"[\s:：()（）]", "", str(cell or "").strip().lower())
        if normalized in accepted:
            result.add(index)
    return result


def _structured_field_kind(header) -> str:
    value = re.sub(r"[\s:：()（）_\-]", "", str(header or "").strip().lower())
    if not value:
        return ""
    account_headers = {"用户名", "用户账号", "账号", "账户", "账号名称", "账户名称", "登录名", "登录账号", "操作账号", "系统账号", "应用账号", "username", "useraccount", "loginname", "user"}
    if value in account_headers or (value.endswith(("用户名", "账号", "账户")) and not any(token in value for token in ("密码", "角色", "类型", "说明", "用途", "权限", "用户组"))):
        return "account"
    if any(token in value for token in ("请求方法", "请求方式", "method", "调用方式")):
        return "method"
    if any(token in value for token in ("接口地址", "接口url", "url", "endpoint", "访问地址", "请求地址", "控制台地址")):
        return "url"
    if value in {"主机/ip", "主机ip", "host/ip", "hostip", "服务器ip", "ip/域名", "ip域名", "ip/主机名", "ip主机名", "主机地址"}:
        return "host_ip"
    if value == "ip" or "ip地址" in value or value in {"ipv4", "ipv6", "ipaddress", "addressip"}:
        return "ip"
    if any(token in value for token in ("主机名", "主机名称", "服务器名", "服务器名称", "节点名", "hostname", "host name", "servername", "nodename")):
        return "host"
    if value in {"主机", "服务器", "节点", "host", "server", "node", "主机ip/域名", "涉及主机", "主机ip/域名"}:
        return "host"
    if any(token in value for token in ("操作系统", "os", "系统版本")):
        return "os"
    if any(token in value for token in ("所属系统", "系统名称", "应用系统", "system", "系统")):
        return "system"
    if any(token in value for token in ("运行环境", "部署环境", "environment", "环境")):
        return "environment"
    if any(token in value for token in ("端口", "port")):
        return "ports"
    if any(token in value for token in ("服务名称", "services", "service", "服务")):
        return "services"
    if any(token in value for token in ("角色", "role")):
        return "role"
    if any(token in value for token in ("权限", "permission")):
        return "permissions"
    if any(token in value for token in ("用途", "purpose")):
        return "purpose"
    if any(token in value for token in ("参数", "parameter")):
        return "parameters"
    if any(token in value for token in ("提供方", "provider")):
        return "provider"
    if any(token in value for token in ("调用方", "consumer")):
        return "consumer"
    return ""


def _structured_values(groups: dict[str, list[dict]], kind: str) -> list[str]:
    result = []
    for cell in groups.get(kind, []):
        for raw_value in _split_cell_values(cell.get("value")):
            value = _safe_value(raw_value)
            if value and value not in result:
                result.append(value)
    return result


def _split_cell_values(value) -> list[str]:
    return [item.strip() for item in re.split(r"[\r\n]+", str(value or "")) if item.strip()]


def _structured_attributes(groups: dict[str, list[dict]]) -> dict:
    attributes = {}
    for kind, field in (("system", "system"), ("os", "os"), ("environment", "environment")):
        values = _structured_values(groups, kind)
        if len(values) == 1:
            attributes[field] = values[0]
    ports = _extract_port_values(_structured_values(groups, "ports"))
    services = _structured_values(groups, "services")
    if ports:
        attributes["ports"] = ports
    if services:
        attributes["services"] = services
    return attributes


def _structured_interface_attributes(groups: dict[str, list[dict]]) -> dict:
    result = {}
    for kind in ("parameters", "purpose", "provider", "consumer"):
        values = _structured_values(groups, kind)
        if kind == "parameters" and values:
            result[kind] = values
        elif len(values) == 1:
            result[kind] = values[0]
    return result


def _structured_account_attributes(groups: dict[str, list[dict]]) -> dict:
    result = {}
    for kind in ("role", "permissions", "purpose"):
        values = _structured_values(groups, kind)
        if kind == "permissions" and values:
            result[kind] = values
        elif len(values) == 1:
            result[kind] = values[0]
    return result


def _looks_like_attribute_header(cells: list[str]) -> bool:
    normalized = [re.sub(r"[\s:：()（）]", "", str(cell or "").strip().lower()) for cell in cells]
    accepted = {
        "主机", "主机名", "主机名称", "服务器", "服务器名", "服务器名称", "hostname", "host",
        "ip", "ip地址", "url", "url地址", "地址", "端口", "port", "method", "方法", "请求方法",
        "system", "系统", "操作系统", "os", "环境", "运行环境", "服务", "服务名称", "username",
        "用户名", "账号", "账户", "role", "角色", "权限", "permissions", "参数", "parameters",
        "用途", "purpose", "provider", "提供方", "consumer", "调用方",
    }
    matches = {cell for cell in normalized if cell in accepted}
    return len(matches) >= 2 and bool(matches & {"主机", "主机名", "服务器", "hostname", "host", "ip", "ip地址", "url", "url地址", "username", "用户名", "账号", "账户"})


def _is_artifact_name(value: str) -> bool:
    normalized = str(value or "").strip().strip(".").lower()
    if not normalized:
        return True
    if normalized.startswith(CODE_PREFIXES) or normalized.endswith(ARTIFACT_SUFFIXES):
        return True
    labels = re.split(r"[._-]", normalized)
    placeholder_labels = {"xx", "xxx", "xxxx", "yyyy", "mm", "dd"}
    if any(label in placeholder_labels for label in labels):
        return True
    return bool(re.search(r"(?:^|[._-])20xx(?:$|[._-])", normalized))


def sanitize_extracted_information(value: dict | None) -> dict:
    """Remove placeholder hostnames from new and legacy report payloads."""
    if not isinstance(value, dict):
        return value or {}

    result = _sanitize_entity_tree(deepcopy(value))
    result.setdefault("programs", [])
    hosts = result.get("hosts")
    if not isinstance(hosts, list):
        return result

    cleaned_hosts = []
    host_id_map = {}
    removed_host_ids = set()
    removed_count = 0
    for raw_host in hosts:
        if not isinstance(raw_host, dict):
            continue
        host = raw_host
        old_id = host.get("id")
        original_hostnames = list(host.get("hostnames", [])) if isinstance(host.get("hostnames"), list) else []
        hostnames = [
            name for name in original_hostnames
            if not _is_artifact_name(str(name or ""))
        ]
        removed_count += len(original_hostnames) - len(hostnames)
        host["hostnames"] = hostnames
        _sanitize_record_evidence(host)
        ips = host.get("ips") if isinstance(host.get("ips"), list) else []
        if not ips and not hostnames:
            if old_id:
                removed_host_ids.add(old_id)
            continue
        if old_id and hostnames != original_hostnames:
            new_id = _make_id("host", ips + hostnames)
            host_id_map[old_id] = new_id
            host["id"] = new_id
        cleaned_hosts.append(host)

    result["hosts"] = cleaned_hosts
    for collection_name in ("interfaces", "accounts", "programs"):
        collection = result.get(collection_name)
        if not isinstance(collection, list):
            continue
        cleaned_records = []
        for item in collection:
            if not isinstance(item, dict):
                continue
            _sanitize_record_evidence(item)
            if collection_name == "interfaces":
                raw_url = str(item.get("url") or "")
                item["url"] = _normalize_url(raw_url) or _scrub_entity_secrets(raw_url)[0]
            if collection_name == "programs":
                _sanitize_record_evidence(item)
                attributes = item.get("attributes")
                item["attributes"] = {
                    key: value for key, value in (attributes if isinstance(attributes, dict) else {}).items()
                    if not SECRET_FIELD_RE.search(str(key))
                }
            host_id = item.get("host_id")
            if host_id in removed_host_ids:
                item.pop("host_id", None)
                item.pop("association_method", None)
            elif host_id in host_id_map:
                item["host_id"] = host_id_map[host_id]
            cleaned_records.append(item)
        result[collection_name] = cleaned_records

    if removed_count:
        warnings = result.setdefault("warnings", [])
        warning = "已过滤历史占位主机名，未计入主机结果。"
        if warning not in warnings:
            warnings.append(warning)
    return result


def _sanitize_record_evidence(record: dict) -> None:
    raw_evidence = record.get("evidence")
    if isinstance(raw_evidence, list):
        record["evidence"] = _unique([_clean_evidence(value) for value in raw_evidence if value])
    raw_sources = record.get("source_evidence")
    if isinstance(raw_sources, list):
        cleaned = []
        for entry in raw_sources:
            if not isinstance(entry, dict):
                continue
            item = dict(entry)
            item["evidence"] = _clean_evidence(item.get("evidence"))
            if item["evidence"]:
                cleaned.append(item)
        record["source_evidence"] = _unique_dicts(cleaned)


def sanitize_report_extracted_information(report: dict | None) -> dict:
    """Return a report copy with only its extracted-information branch cleaned."""
    if not isinstance(report, dict):
        return report or {}
    result = deepcopy(report)
    if "extracted_information" in result:
        result["extracted_information"] = sanitize_extracted_information(
            result.get("extracted_information")
        )
    return result


def _url_host_values(url: str) -> list[str]:
    host = urlsplit(url).hostname or ""
    normalized = _normalize_ip(host) or _normalize_hostname(host)
    return [normalized] if normalized else []


def _normalize_ip(value) -> str:
    raw = str(value or "").strip().strip("[]")
    try:
        return str(ipaddress.ip_address(raw))
    except ValueError:
        return ""


def _normalize_hostname(value) -> str:
    raw = str(value or "").strip().strip(".").lower()
    if not raw or _normalize_ip(raw) or raw.isdigit() or " " in raw or "@" in raw:
        return ""
    valid_label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    return raw if re.fullmatch(valid_label + r"(?:\." + valid_label + r")*", raw) else ""


def _normalize_url(value) -> str:
    raw = str(value or "").strip().rstrip(".,;:)]}，。；：）】、")
    if not raw.lower().startswith(("http://", "https://")):
        return ""
    if "ip+port" in raw.lower():
        return ""
    try:
        parsed = urlsplit(raw)
        hostname = (parsed.hostname or "").lower()
        if parsed.username or parsed.password or not hostname or not (_normalize_ip(hostname) or _normalize_hostname(hostname)):
            return ""
        if "[敏感凭据已移除]" in parsed.netloc or "[敏感凭据已移除]" in parsed.path:
            return ""
        port = parsed.port
        netloc = hostname
        if ":" in hostname and not hostname.startswith("["):
            netloc = f"[{hostname}]"
        if port and not ((parsed.scheme.lower() == "http" and port == 80) or (parsed.scheme.lower() == "https" and port == 443)):
            netloc += f":{port}"
        safe_query = []
        for key, query_value in parse_qsl(parsed.query, keep_blank_values=True):
            if re.search(r"(?:password|passwd|pwd|token|secret|cookie|credential|api[_-]?key|access[_-]?key|private[_-]?key|authorization)", key, re.I):
                continue
            if "[敏感凭据已移除]" in query_value:
                continue
            if _scrub_entity_secrets(unquote_plus(query_value))[1]:
                continue
            safe_query.append((key, query_value))
        return urlunsplit((parsed.scheme.lower(), netloc, parsed.path or "/", urlencode(safe_query), ""))
    except ValueError:
        return ""


def _placeholder_url_host(hostname: str) -> bool:
    normalized = str(hostname or "").lower().strip(".")
    if normalized in {"ip", "ip+port", "host", "hostname", "server", "example", "example.com"}:
        return True
    return bool(re.fullmatch(r"(?:x{2,}|\*+)(?:\.(?:x{2,}|\*+)){1,}", normalized))


def _normalize_text(value) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _safe_value(value) -> str:
    value = str(value or "").strip()
    value, _findings = _scrub_entity_secrets(value)
    if "[敏感凭据已移除]" in value:
        return ""
    return "" if value.lower() in PLACEHOLDER_VALUES else value


def _clean_evidence(value: str) -> str:
    return _redact_entity_text(value).strip()[:500]


def _redact_entity_text(value: str | None) -> str:
    redacted, _findings = _scrub_entity_secrets(value)
    return _sanitize_urls_in_text(redacted)


def _scrub_entity_secrets(value: str | None) -> tuple[str, list[dict]]:
    return scrub_material_text(value)


def _sanitize_urls_in_text(value: str) -> str:
    def replace(match):
        raw = match.group(0).rstrip(".,;:)]}，。；：）】、")
        safe = _normalize_url(raw)
        if safe:
            return safe + match.group(0)[len(raw):]
        try:
            parsed = urlsplit(raw)
            decoded_query = unquote_plus(parsed.query)
            if parsed.username or parsed.password or _scrub_entity_secrets(decoded_query)[1]:
                return "[含敏感凭据的链接已移除]"
        except ValueError:
            pass
        return match.group(0)
    return URL_RE.sub(replace, str(value or ""))


def _extract_label(line: str, labels: tuple[str, ...]) -> str:
    for label in labels:
        match = re.search(re.escape(label) + r"\s*[:：=]\s*([^,，;；\t]+)", line, re.IGNORECASE)
        if match:
            return _safe_value(match.group(1))
    return ""


def _program_label(line: str, labels: tuple[str, ...]) -> str:
    for label in labels:
        match = re.search(r"(?<![\w])" + re.escape(label) + r"\s*[:：=]\s*(.*?)(?=\s+[\w\u4e00-\u9fff]+\s*[:：=]|[,，;；\t]|$)", line, re.I)
        if match:
            return _safe_value(match.group(1))
    return ""


def _sanitize_entity_tree(value):
    if isinstance(value, dict):
        return {key: _sanitize_entity_tree(item) for key, item in value.items() if not SECRET_FIELD_RE.search(str(key))}
    if isinstance(value, list):
        return [_sanitize_entity_tree(item) for item in value]
    if isinstance(value, str):
        return _redact_entity_text(value)
    return value


def _add_field(record: dict, key: str, value) -> None:
    if value in (None, ""):
        return
    if isinstance(record.get(key), list):
        if value not in record[key]:
            record[key].append(value)
    else:
        record[key] = value


def _list_items(value) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _ai_source(item: dict, source_blocks: dict[str, list[dict]]) -> tuple[dict | None, str]:
    raw_source = str(item.get("source_file") or item.get("source") or "").replace("\\", "/")
    evidence = _clean_evidence(item.get("evidence"))
    if not raw_source or not evidence:
        return None, ""
    candidates = source_blocks.get(raw_source) or source_blocks.get(os.path.basename(raw_source)) or []
    block_id = str(item.get("source_block_id") or "")
    if block_id:
        candidates = [block for block in candidates if str(block.get("block_id") or "") == block_id]
    matches = []
    for block in candidates:
        content = _redact_entity_text(str(block.get("content") or ""))
        if _text_contains(content, evidence):
            matches.append(block)
    if len(matches) == 1:
        block = matches[0]
        raw_column = item.get("source_column")
        try:
            column = int(raw_column) if raw_column is not None else None
        except (TypeError, ValueError):
            column = None
        valid_columns = {cell.get("column") for cell in block.get("source_columns", []) if isinstance(cell, dict)}
        if column in valid_columns:
            block = dict(block)
            block["source_location"] = {**(block.get("source_location") or {}), "column": column}
        return block, evidence
    return None, ""


def _text_contains(content: str, needle: str) -> bool:
    normalize = lambda value: re.sub(r"\s+", " ", str(value or "").strip())
    return bool(needle and normalize(needle) in normalize(content))


def _line_key(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


def _safe_values(value) -> list[str | int]:
    if isinstance(value, (list, tuple, set)):
        values = value
    else:
        values = [value]
    result = []
    for item in values:
        if isinstance(item, bool) or item is None:
            continue
        if isinstance(item, (int, float)):
            text = str(int(item)) if float(item).is_integer() else str(item)
        else:
            text = _safe_value(item)
        if text:
            result.append(text)
    return result


def _value_supported_by_evidence(value, evidence: str) -> bool:
    if value in (None, ""):
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return re.search(rf"(?<!\d){int(value)}(?!\d)", evidence or "") is not None
    return _text_contains(evidence, str(value))


def _evidenced_attributes(attributes: dict, evidence: str) -> dict:
    result = {}
    for key, value in attributes.items():
        values = _safe_values(value)
        matched = [item for item in values if _value_supported_by_evidence(item, evidence)]
        if not matched:
            continue
        result[key] = matched if isinstance(value, (list, tuple, set)) else matched[0]
    return result


def _ai_evidenced_attributes(attributes: dict, source_block: dict, evidence: str) -> dict:
    result = {}
    for key, value in attributes.items():
        values = _safe_values(value)
        matched = [item for item in values if _ai_value_supported(source_block, key, item, evidence)]
        if matched:
            result[key] = matched if isinstance(value, (list, tuple, set)) else matched[0]
    return result


def _program_evidenced_attributes(attributes: dict, source_block: dict, evidence: str) -> dict:
    result = _evidenced_attributes(attributes, evidence)
    columns = source_block.get("source_columns") or []
    if not columns:
        return result
    supported = {}
    for field, value in result.items():
        labels = PROGRAM_LABELS.get(field, ("端口", "监听端口", "port", "ports") if field == "ports" else ())
        matched = [candidate for candidate in _safe_values(value) if any(str(cell.get("header") or "").strip().lower() in labels and _value_supported_by_evidence(candidate, str(cell.get("value") or "")) for cell in columns)]
        if matched:
            supported[field] = matched if isinstance(value, list) else matched[0]
    return supported


def _ai_value_supported(source_block: dict, field: str, value, evidence: str) -> bool:
    if not _value_supported_by_evidence(value, evidence):
        return False
    columns = [cell for cell in source_block.get("source_columns", []) if isinstance(cell, dict)]
    if not columns:
        return True
    expected = {
        "host": {"host", "host_ip", "ip"}, "ip": {"ip", "host_ip"},
        "url": {"url"}, "method": {"method"}, "account": {"account"},
        "system": {"system"}, "os": {"os"}, "environment": {"environment"},
        "ports": {"ports"}, "services": {"services"}, "role": {"role"},
        "permissions": {"permissions"}, "purpose": {"purpose"},
        "parameters": {"parameters"}, "provider": {"provider"}, "consumer": {"consumer"},
        "url_name": {"url", "purpose", "services"},
    }.get(field)
    if not expected:
        return True
    return any(
        _structured_field_kind(cell.get("header")) in expected
        and _text_contains(str(cell.get("value") or ""), str(value))
        for cell in columns
    )


def _ai_account_supported(source_block: dict, username: str, evidence: str, source_column=None) -> bool:
    """Require an explicit account field before accepting an AI account."""
    columns = [cell for cell in source_block.get("source_columns", []) if isinstance(cell, dict)]
    if columns:
        if _looks_like_person_name(username):
            return False
        matching = [
            cell for cell in columns
            if _text_contains(str(cell.get("value") or ""), username)
            and (source_column is None or str(cell.get("column")) == str(source_column))
        ]
        if len(matching) != 1:
            return False
        header = str(matching[0].get("header") or "")
        if PERSONNEL_CONTEXT_RE.search(header) or _structured_field_kind(header) != "account":
            return False
        return _ai_value_supported(source_block, "account", username, evidence)
    if not _value_supported_by_evidence(username, evidence):
        return False
    explicit = ACCOUNT_RE.search(evidence)
    if explicit and _normalize_text(explicit.group(1)) == _normalize_text(username):
        return True
    if PERSONNEL_CONTEXT_RE.search(evidence):
        return False
    return False


def _looks_like_person_name(value: str) -> bool:
    normalized = str(value or "").strip()
    return bool(re.fullmatch(r"[\u4e00-\u9fff]{2,4}", normalized))


def _explicit_host_ip_relation(source_block: dict, hostname: str, ip: str, evidence: str) -> bool:
    columns = [cell for cell in source_block.get("source_columns", []) if isinstance(cell, dict)]
    if columns:
        hosts = [cell for cell in columns if _structured_field_kind(cell.get("header")) in {"host", "host_ip"} and _text_contains(str(cell.get("value") or ""), hostname)]
        ips = [cell for cell in columns if _structured_field_kind(cell.get("header")) in {"ip", "host_ip"} and _text_contains(str(cell.get("value") or ""), ip)]
        return len(hosts) == 1 and len(ips) == 1
    return bool(re.search(rf"(?:{re.escape(hostname)}[^\n,，;；]*{re.escape(ip)}|{re.escape(ip)}[^\n,，;；]*{re.escape(hostname)})", evidence, re.I))


def _normalize_location(location: dict | None) -> dict:
    if not isinstance(location, dict):
        return {}
    allowed = ("sheet", "page", "row", "column", "line", "paragraph", "table", "section", "part", "block_id")
    return {key: location.get(key) for key in allowed if location.get(key) not in (None, "")}


def _unique_dicts(values: list[dict]) -> list[dict]:
    result = []
    seen = set()
    for value in values:
        if not isinstance(value, dict):
            continue
        marker = json.dumps(value, ensure_ascii=False, sort_keys=True)
        if marker not in seen:
            seen.add(marker)
            result.append(value)
    return result


def _confidence(value) -> str:
    normalized = str(value or "").strip().lower()
    return normalized if normalized in {"high", "medium", "low"} else "medium"


def _aggregate_confidence(source_evidence: list[dict]) -> str:
    values = [_confidence(item.get("confidence")) for item in source_evidence if isinstance(item, dict)]
    if not values:
        return "medium"
    if "low" in values:
        return "low"
    if "medium" in values:
        return "medium"
    return "high"


def _unique(values: list) -> list:
    result = []
    seen = set()
    for value in values:
        value = str(value or "").strip()
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _make_id(kind: str, values: list) -> str:
    canonical = "|".join(sorted(_normalize_text(value) for value in values if str(value or "").strip()))
    digest = hashlib.sha256(f"{kind}|{canonical}".encode("utf-8")).hexdigest()[:16]
    return f"{kind}:{digest}"
