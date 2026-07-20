"""Small, isolated entity extraction branch for review reports.

The branch is deliberately conservative: regular expressions scan every parsed
file, while a single optional AI request only fills non-critical attributes.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
import re
from copy import deepcopy
from urllib.parse import urlsplit, urlunsplit

from openai import OpenAI

from config import AI_API_KEY, AI_BASE_URL, AI_MODEL, AI_TIMEOUT
from services.handover_security import scrub_secret

from .doc_parser import parse_directory

logger = logging.getLogger(__name__)

ENTITY_INPUT_LIMIT = 8000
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
PLACEHOLDER_VALUES = {"", "-", "--", "n/a", "na", "null", "none", "未知", "无", "待填写", "tbd", "xxx"}
ARTIFACT_SUFFIXES = (
    ".conf", ".out", ".log", ".sh", ".service", ".jar", ".war",
    ".class", ".gz", ".tar", ".txt", ".xml", ".properties", ".yml",
    ".yaml", ".json", ".sql", ".ini", ".pid",
)
CODE_PREFIXES = ("com.", "org.", "java.", "javax.", "sun.")


def extract_entity_information(root_dir: str, enabled: bool = True) -> dict:
    """Scan the complete extracted ZIP directory and return report payload."""
    result = _empty_result()
    partial = False
    try:
        docs = parse_directory(root_dir)
        candidate_files = _candidate_files(root_dir)
        if not candidate_files:
            result["status"] = "empty"
            return result
        if not docs:
            result["status"] = "failed"
            result["warnings"].append("所有可读取文件均解析失败。")
            return result

        parsed_paths = {str(doc.get("path") or doc.get("file_name") or "") for doc in docs}
        if len(parsed_paths) < len(candidate_files):
            result["warnings"].append("部分文件解析失败，实体结果可能不完整。")
            partial = True

        accumulator = _Accumulator()
        for doc in sorted(docs, key=lambda item: str(item.get("path") or item.get("file_name") or "")):
            accumulator.scan_document(doc)

        ai_input, was_truncated, input_warnings = _build_ai_input(docs)
        result["warnings"].extend(input_warnings)
        if was_truncated:
            result["warnings"].append("AI 输入超过 8000 个字符，非核心字段可能漏提。")
            partial = True

        if enabled and ai_input and AI_API_KEY:
            result["ai_called"] = True
            try:
                ai_payload = _call_ai(ai_input)
                accumulator.merge_ai(ai_payload, _known_sources(docs))
            except Exception as exc:  # the branch must never break scoring
                logger.warning("实体提取 AI 调用失败: %s", exc)
                result["warnings"].append("实体提取 AI 调用失败，已保留程序扫描结果。")
                partial = True
        elif enabled and not AI_API_KEY:
            result["warnings"].append("未配置 AI 凭据，仅使用程序扫描结果。")
        elif not enabled:
            result["warnings"].append("实体提取 AI 已禁用，仅使用程序扫描结果。")

        payload = sanitize_extracted_information(accumulator.finalize())
        result["warnings"].extend(payload.pop("warnings", []))
        result.update(payload)
        if result["status"] != "failed":
            result["status"] = "partial" if partial else "complete"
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
        "warnings": [],
    }


def _candidate_files(root_dir: str) -> set[str]:
    result = set()
    for current, _dirs, files in os.walk(root_dir):
        for name in files:
            if os.path.splitext(name)[1].lower() in SUPPORTED_SUFFIXES:
                result.add(os.path.relpath(os.path.join(current, name), root_dir).replace("\\", "/"))
    return result


def _known_sources(docs: list[dict]) -> dict[str, str]:
    known = {}
    for doc in docs:
        path = str(doc.get("path") or doc.get("file_name") or "").replace("\\", "/")
        name = str(doc.get("file_name") or os.path.basename(path))
        if path:
            known[path] = path
            known.setdefault(name, path)
    return known


def _build_ai_input(docs: list[dict]) -> tuple[str, bool, list[str]]:
    chunks = []
    warnings = []
    for doc in sorted(docs, key=lambda item: str(item.get("path") or item.get("file_name") or "")):
        path = str(doc.get("path") or doc.get("file_name") or "").replace("\\", "/")
        content, findings = scrub_secret(str(doc.get("content") or ""))
        if findings:
            warnings.append(f"已清洗文件 {path} 中的疑似敏感凭据。")
        if content.strip():
            chunks.append(f"--- {path} ---\n{content}")
    joined = "\n\n".join(chunks)
    return joined[:ENTITY_INPUT_LIMIT], len(joined) > ENTITY_INPUT_LIMIT, warnings


def _call_ai(text: str) -> dict:
    prompt = """你是交维材料实体提取器。只根据给定材料返回 JSON，不要解释。
只提取 hosts、interfaces、accounts 三个数组。每条记录必须包含 source_file 和 evidence，且 evidence 必须是材料原文片段。
不要创建材料没有出现的实体，不要输出密码、Token、Cookie、私钥或访问密钥。
格式：{"hosts":[{"hostname":"","ip":"","system":"","source_file":"","evidence":""}],"interfaces":[{"url":"","method":"","name":"","source_file":"","evidence":""}],"accounts":[{"username":"","system":"","host":"","source_file":"","evidence":""}]}"""
    client = OpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL, timeout=AI_TIMEOUT)
    response = client.chat.completions.create(
        model=AI_MODEL,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": f"【材料】\n{text}"},
        ],
        temperature=0,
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
        self._host_lookup: dict[str, dict] = {}
        self.warnings: list[str] = []

    def scan_document(self, doc: dict) -> None:
        source = str(doc.get("path") or doc.get("file_name") or "").replace("\\", "/")
        content, findings = scrub_secret(str(doc.get("content") or ""))
        lines = content.splitlines() or ([content] if content else [])
        hostname_columns: set[int] = set()
        for line in lines:
            if not line.strip() or line.strip().startswith("==="):
                hostname_columns = set()
                continue
            evidence = _clean_evidence(line)
            if not evidence:
                continue
            ips = _extract_ips(line)
            urls = _extract_urls(line)
            hostname_candidates = _extract_hostname_candidates(line, urls, ips)
            cells = line.split("\t")
            detected_columns = _hostname_header_columns(cells)
            if detected_columns:
                hostname_columns = detected_columns
            elif hostname_columns:
                for column in hostname_columns:
                    if column >= len(cells):
                        continue
                    hostname = _normalize_hostname(cells[column])
                    if hostname and not _is_artifact_name(hostname):
                        hostname_candidates.append((hostname, "table_column"))
            for ip in ips:
                host = self._get_host(ip, "ip")
                _add_host_evidence(host, source, evidence)
            for hostname, method in hostname_candidates:
                host = self._get_host(hostname, method)
                _add_host_evidence(host, source, evidence)
            if ips:
                ip_host = self._get_host(ips[0], "ip")
                for hostname, method in hostname_candidates:
                    if method in {"explicit_label", "ip_context", "table_column"}:
                        self._merge_hosts(ip_host, self._get_host(hostname, method))
            for url in urls:
                method_match = METHOD_RE.search(line)
                method = method_match.group(1).upper() if method_match else ""
                self._add_interface(url, method, source, evidence)
            account_match = ACCOUNT_RE.search(line)
            if account_match:
                username = _safe_value(account_match.group(1))
                if username:
                    host = ips[0] if ips else (hostname_candidates[0][0] if hostname_candidates else "")
                    system = _extract_label(line, ("系统", "system"))
                    self._add_account(username, system, host, source, evidence)
        if findings:
            # The caller adds a general warning; keeping redacted evidence is safe.
            pass

    def merge_ai(self, payload: dict, known_sources: dict[str, str]) -> None:
        for item in _list_items(payload.get("hosts")):
            source, evidence = _ai_source(item, known_sources)
            if not source or not evidence:
                continue
            hostname = _safe_value(item.get("hostname") or item.get("host"))
            if hostname and _is_artifact_name(hostname):
                hostname = ""
            ip_values = item.get("ips") or item.get("ip") or []
            if isinstance(ip_values, str):
                ip_values = [ip_values]
            ips = [_normalize_ip(value) for value in ip_values]
            ips = [value for value in ips if value]
            host = self._get_host(hostname or (ips[0] if ips else ""), "ai")
            if host is None:
                continue
            for ip in ips:
                self._merge_hosts(host, self._get_host(ip, "ai"))
            if hostname:
                host = self._get_host(hostname, "ai")
            _add_field(host, "hostnames", hostname)
            self._merge_attribute(host, "system", item.get("system"), "主机系统属性冲突")
            _add_host_evidence(host, source, evidence)

        for item in _list_items(payload.get("interfaces")):
            source, evidence = _ai_source(item, known_sources)
            url = _normalize_url(item.get("url"))
            if not source or not evidence or not url:
                continue
            method = _safe_value(item.get("method")).upper()
            self._add_interface(url, method, source, evidence, _safe_value(item.get("name")))

        for item in _list_items(payload.get("accounts")):
            source, evidence = _ai_source(item, known_sources)
            username = _safe_value(item.get("username") or item.get("user"))
            if not source or not evidence or not username:
                continue
            self._add_account(
                username,
                _safe_value(item.get("system")),
                _safe_value(item.get("host") or item.get("ip")),
                source,
                evidence,
            )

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
            "sources": [],
            "evidence": [],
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
        self._merge_attribute(left, "system", right.get("system", ""), "主机系统属性冲突")
        for key in ("sources", "evidence", "extraction_methods"):
            for value in right.get(key, []):
                _add_field(left, key, value)
        if right in self.hosts:
            self.hosts.remove(right)
        return left

    def _add_interface(self, url: str, method: str, source: str, evidence: str, name: str = "") -> None:
        key = (url, method)
        record = self.interfaces.setdefault(
            key,
            {"url": url, "method": method, "name": "", "sources": [], "evidence": []},
        )
        self._merge_attribute(record, "name", name, "接口名称属性冲突")
        _add_field(record, "sources", source)
        _add_field(record, "evidence", evidence)

    def _merge_attribute(self, record: dict, key: str, value, warning: str) -> None:
        value = _safe_value(value)
        if not value:
            return
        current = record.get(key)
        if not current:
            record[key] = value
        elif isinstance(current, list):
            if value not in current:
                current.append(value)
                self.warnings.append(warning)
        elif current != value:
            record[key] = [current, value]
            self.warnings.append(warning)

    def _add_account(self, username: str, system: str, host: str, source: str, evidence: str) -> None:
        host_ip = _normalize_ip(host)
        host_name = _normalize_hostname(host)
        host = host_ip or ("" if _is_artifact_name(host_name) else host_name) or ""
        system = _safe_value(system)
        key = (_normalize_text(system), _normalize_text(host), _normalize_text(username))
        if not system and not host:
            key = ("source:" + source, "", _normalize_text(username))
        record = self.accounts.setdefault(
            key,
            {"username": username, "system": system, "host": host, "sources": [], "evidence": []},
        )
        _add_field(record, "sources", source)
        _add_field(record, "evidence", evidence)

    def finalize(self) -> dict:
        hosts = []
        for host in self.hosts:
            host = dict(host)
            host["ips"] = sorted(set(host.get("ips", [])))
            host["hostnames"] = sorted(set(host.get("hostnames", [])))
            host["sources"] = sorted(set(host.get("sources", [])))
            host["evidence"] = _unique(host.get("evidence", []))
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
            host_value = _normalize_ip(item.get("host")) or _normalize_hostname(item.get("host"))
            if host_value and host_lookup.get(host_value):
                item["host_id"] = host_lookup[host_value]
                item["association_method"] = "explicit"
            item["id"] = _make_id("account", [item.get("system"), item.get("host"), item["username"], *item["sources"]])
            accounts.append(item)

        return {
            "hosts": hosts,
            "interfaces": interfaces,
            "accounts": accounts,
            "warnings": _unique(self.warnings),
        }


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

    for url in urls:
        host = urlsplit(url).hostname
        add(host, "url")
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

    result = deepcopy(value)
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
    for collection_name in ("interfaces", "accounts"):
        collection = result.get(collection_name)
        if not isinstance(collection, list):
            continue
        for item in collection:
            if not isinstance(item, dict):
                continue
            host_id = item.get("host_id")
            if host_id in removed_host_ids:
                item.pop("host_id", None)
                item.pop("association_method", None)
            elif host_id in host_id_map:
                item["host_id"] = host_id_map[host_id]

    if removed_count:
        warnings = result.setdefault("warnings", [])
        warning = "已过滤历史占位主机名，未计入主机结果。"
        if warning not in warnings:
            warnings.append(warning)
    return result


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
    raw = str(value or "").strip().rstrip(".,;:)]}，。；：）】")
    if not raw.lower().startswith(("http://", "https://")):
        return ""
    try:
        parsed = urlsplit(raw)
        hostname = (parsed.hostname or "").lower()
        if not hostname:
            return ""
        port = parsed.port
        netloc = hostname
        if ":" in hostname and not hostname.startswith("["):
            netloc = f"[{hostname}]"
        if port and not ((parsed.scheme.lower() == "http" and port == 80) or (parsed.scheme.lower() == "https" and port == 443)):
            netloc += f":{port}"
        return urlunsplit((parsed.scheme.lower(), netloc, parsed.path or "/", parsed.query, ""))
    except ValueError:
        return ""


def _normalize_text(value) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _safe_value(value) -> str:
    value = str(value or "").strip()
    value, _findings = scrub_secret(value)
    if "[敏感凭据已移除]" in value:
        return ""
    return "" if value.lower() in PLACEHOLDER_VALUES else value


def _clean_evidence(value: str) -> str:
    value, _findings = scrub_secret(value)
    return value.strip()[:500]


def _extract_label(line: str, labels: tuple[str, ...]) -> str:
    for label in labels:
        match = re.search(re.escape(label) + r"\s*[:：=]\s*([^,，;；\t]+)", line, re.IGNORECASE)
        if match:
            return _safe_value(match.group(1))
    return ""


def _add_host_evidence(host: dict | None, source: str, evidence: str) -> None:
    if host is None:
        return
    _add_field(host, "sources", source)
    _add_field(host, "evidence", evidence)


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


def _ai_source(item: dict, known_sources: dict[str, str]) -> tuple[str, str]:
    raw_source = str(item.get("source_file") or item.get("source") or "").replace("\\", "/")
    source = known_sources.get(raw_source) or known_sources.get(os.path.basename(raw_source), "")
    evidence = _clean_evidence(item.get("evidence"))
    return source, evidence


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
