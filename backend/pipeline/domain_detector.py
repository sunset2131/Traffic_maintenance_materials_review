"""
目录名标准化与审核域识别
"""
import logging
import os
import re
from pathlib import Path

from config import BM_SIGNATURE_DIRS
from services.domain_catalog import business_domain, normalize_review_domain, rule_family
from services.material_workbooks import account_filename

logger = logging.getLogger(__name__)

# 目录名编号前缀模式：匹配 "1."、"01-"、"10."、"2-1." 等变体
_NUMBER_PREFIX_RE = re.compile(r"^\d+[\.\-]\s*")


class DomainStructureError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def normalize_dirname(name: str) -> str:
    """
    剥离编号前缀，返回核心名称。

    Examples:
        "1.统一服务台"         → "统一服务台"
        "01-巡检服务"          → "巡检服务"
        "10.后台账号管理"      → "后台账号管理"
        "统一服务台"           → "统一服务台"（无前缀，原样返回）
    """
    return _NUMBER_PREFIX_RE.sub("", name).strip()


def detect_domain(extract_dir: str) -> dict:
    """
    扫描解压目录，判定 BM、S 或 OS 域，获取检查项目录列表。

    处理两种情况：
    - 压缩包内直接是检查项目录（如 1.统一服务台/ 等）
    - 压缩包内有一个顶层包装目录（如 统一运维纳管文档_BM域_V2.0/）

    Args:
        extract_dir: archive_handler 返回的解压目录路径

    Returns:
        {
            "domain": "BM" | "S" | "OS",
            "system_name": "XX系统",
            "check_dirs": [
                {"name": "统一服务台", "path": "/abs/path/to/1.统一服务台"},
                ...
            ]
        }
    """
    # 获取一级子目录
    try:
        entries = os.listdir(extract_dir)
    except OSError:
        logger.error(f"无法读取解压目录: {extract_dir}")
        return {"domain": "未知", "system_name": "未知", "check_dirs": []}

    subdirs = [
        d for d in entries
        if os.path.isdir(os.path.join(extract_dir, d))
    ]

    if not subdirs:
        logger.warning("解压目录下无子目录")
        return {"domain": "未知", "system_name": "未知", "check_dirs": []}

    # 判断是否存在包装目录（单一顶层目录，且其名称不匹配编号前缀）
    check_root = extract_dir
    system_name = "未知系统"
    wrapper_name = ""

    if len(subdirs) == 1 and not _NUMBER_PREFIX_RE.match(subdirs[0]):
        # 包装目录模式：进入内部
        wrapper_name = subdirs[0]
        check_root = os.path.join(extract_dir, wrapper_name)
        system_name = _extract_system_name(wrapper_name)
        # 重新读取内部子目录
        inner_entries = os.listdir(check_root)
        subdirs = [
            d for d in inner_entries
            if os.path.isdir(os.path.join(check_root, d))
        ]
        logger.info(f"检测到包装目录: {wrapper_name}，系统名称: {system_name}")
    else:
        # 无包装目录，尝试从目录名推断系统名称
        logger.info("无包装目录，直接扫描检查项目录")
        system_name = _infer_system_name_from_tree(extract_dir)

    # 标准化目录名并构建检查项列表
    check_dirs = []
    domain = "S"
    is_os = bool(re.search(r"(?:^|[_\- ])OS(?:操作系统)?(?:[_\- ]|$)", wrapper_name, re.IGNORECASE))
    normalized_names = {normalize_dirname(name) for name in subdirs}
    os_signatures = {"交维设备清单", "安全评估", "主机镜像配置", "高可用演练", "故障记录", "监控交接", "备份策略", "集成方案", "网络策略审核", "日志保留", "后台账号"}
    if is_os or os_signatures & normalized_names:
        domain = "OS"

    for d in sorted(subdirs):
        full_path = os.path.join(check_root, d)
        normalized = normalize_dirname(d)

        check_dirs.append({
            "name": normalized,
            "path": full_path,
        })

        # 检查是否为 BM 域特有目录
        if domain != "OS" and normalized in BM_SIGNATURE_DIRS:
            domain = "BM"

    logger.info(
        f"域判定: {domain}，检查项目录: "
        f"{[cd['name'] for cd in check_dirs]}"
    )

    return {
        "domain": domain,
        "review_domain": {"BM": "B", "OS": "S-OS"}.get(domain, domain),
        "system_name": system_name,
        "check_dirs": check_dirs,
    }


def validate_requested_domain(extract_dir: str, requested_domain: str) -> dict:
    """Validate explicit domain against exclusive template workbook paths."""
    try:
        review_domain = normalize_review_domain(requested_domain)
    except ValueError as exc:
        raise DomainStructureError("REVIEW_DOMAIN_INVALID", str(exc)) from exc
    domain = rule_family(review_domain)
    detected = detect_domain(extract_dir)
    if not detected["check_dirs"]:
        raise DomainStructureError("REVIEW_MATERIAL_STRUCTURE_INVALID", "压缩包中未找到可审核的材料目录。")

    paths = []
    top_dirs = [name for name in os.listdir(extract_dir) if os.path.isdir(os.path.join(extract_dir, name))]
    wrapper = top_dirs[0] if len(top_dirs) == 1 and not _NUMBER_PREFIX_RE.match(top_dirs[0]) else None
    for root, _, files in os.walk(extract_dir):
        for filename in files:
            relative = Path(root, filename).relative_to(extract_dir).as_posix()
            parts = relative.split("/")
            if wrapper and parts[0] == wrapper:
                parts = parts[1:]
            if len(parts) > 2:
                continue
            paths.append("/".join(re.sub(r"^(\d+[.\-])\s*", r"\1", part).casefold() for part in parts))

    evidence = {
        "BM": any(re.search(r"(?:^|/)8\.1\s*.*系统资产(?:表|清单)\.xlsx$", path) for path in paths),
        "S": any(re.search(r"(?:^|/)5\.1\s*.*系统资产表\.xlsx$", path) or re.search(r"(?:^|/)2\.4\s*(?:与其他系统的接口列表|接口信息)\.xlsx$", path) for path in paths),
        "OS": any(re.search(r"(?:^|/)1\.1\s*.*交维设备清单(?:-2)?\.xlsx$", path)
                  or path.startswith("11.后台账号/") and account_filename(path) for path in paths),
    }
    matched_domains = [name for name, matched in evidence.items() if matched]
    if len(matched_domains) > 1:
        raise DomainStructureError("REVIEW_DOMAIN_AMBIGUOUS", "压缩包同时包含多个域的专属清单，请仅上传一个域的完整材料。")
    detected_domain = detected["domain"]
    if detected_domain in {"BM", "OS"} and detected_domain != domain:
        raise DomainStructureError(
            "REVIEW_DOMAIN_MISMATCH",
            f"所选审核类别为 {review_domain}，但材料目录结构明确属于 {detected_domain} 规则族，请选择匹配的类别或上传对应材料。",
        )
    conflicting = [name for name in matched_domains if name != domain]
    if conflicting:
        found = "/".join(conflicting)
        raise DomainStructureError(
            "REVIEW_DOMAIN_MISMATCH",
            f"所选审核类别为 {review_domain}，但材料包含 {found} 规则族专属清单，请选择匹配的类别或上传对应材料。",
        )
    detected["domain"] = business_domain(review_domain)
    detected["review_domain"] = review_domain
    detected["business_domain"] = business_domain(review_domain)
    return detected


def _extract_system_name(dirname: str) -> str:
    """
    从包装目录名中提取系统名称，去掉域标识后缀。

    Examples:
        "统一运维纳管文档_BM域_V2.0" → "统一运维纳管文档"
        "XX系统交维材料_S域"        → "XX系统交维材料"
    """
    # 去掉常见后缀
    suffixes = [
        r"_BM域.*", r"_S域.*", r"_OS操作系统.*", r"_OS.*",
        r"_bm域.*", r"_s域.*", r"_os操作系统.*", r"_os.*",
        r"_V\d", r"_v\d",
    ]
    for suffix in suffixes:
        dirname = re.sub(suffix, "", dirname)

    return dirname.strip("_")


def _infer_system_name_from_tree(root_dir: str) -> str:
    """
    从解压后的目录/文件名中推断系统名称。

    无包装目录时，材料通常直接包含检查项目录，但文件名会带系统名：
      "OPENAPI系统-服务清单.xlsx" → "OPENAPI系统"
      "XX系统-后台账号.xls"       → "XX系统"

    若存在一个非检查项包装目录名，也优先尝试从该目录名提取。
    """
    candidates = []

    try:
        top_entries = os.listdir(root_dir)
    except OSError:
        return "未知系统"

    # 先看顶层非编号目录名，兼容“系统名/1.统一服务台/...”这类轻包装结构。
    for name in top_entries:
        full_path = os.path.join(root_dir, name)
        if os.path.isdir(full_path) and not _NUMBER_PREFIX_RE.match(name):
            extracted = _extract_system_name(name)
            if extracted and extracted != name:
                candidates.append(extracted)
            candidates.extend(_extract_system_name_candidates(name))

    # 再扫描一批文件/目录名。文件名通常最可靠，且成本很低。
    for current_root, dirs, files in os.walk(root_dir):
        rel_parts = os.path.relpath(current_root, root_dir).split(os.sep)
        if len(rel_parts) > 3:
            dirs[:] = []
            continue
        for name in list(dirs) + list(files):
            candidates.extend(_extract_system_name_candidates(name))

    best = _pick_best_system_name(candidates)
    return best or "未知系统"


def _extract_system_name_candidates(name: str) -> list[str]:
    """从单个目录名/文件名提取可能的“XXX系统”候选。"""
    stem = os.path.splitext(os.path.basename(name))[0]
    stem = normalize_dirname(stem)

    # 去掉常见文件编号前缀，如 "1.1 OPENAPI系统-服务清单"。
    stem = re.sub(r"^\d+(?:\.\d+)*[\.\-\s]*", "", stem).strip()

    patterns = [
        # 最常见：OPENAPI系统-服务清单、XX系统_后台账号
        r"([A-Za-z0-9_\-\u4e00-\u9fff]{2,80}?系统)(?=[\-_－—\s]|$)",
        # 兼容“广东移动OPENAPI平台系统性能测试方案”
        r"([A-Za-z0-9_\-\u4e00-\u9fff]{2,80}?平台系统)(?=[\-_－—\s]|$)",
    ]
    candidates = []
    for pattern in patterns:
        for match in re.finditer(pattern, stem):
            candidate = _clean_system_name(match.group(1))
            if candidate:
                candidates.append(candidate)
    return candidates


def _clean_system_name(name: str) -> str:
    """清洗系统名候选，去掉明显不是系统名主体的修饰。"""
    name = str(name or "").strip(" _-－—")
    if not name or len(name) < 3:
        return ""
    # 避免把模板目录名识别成系统名。
    blocked = ["统一运维纳管文档"]
    if any(word in name for word in blocked):
        return ""
    return name


def _pick_best_system_name(candidates: list[str]) -> str:
    """选择出现频率最高、长度较短的系统名候选。"""
    counts = {}
    for candidate in candidates:
        if not candidate:
            continue
        counts[candidate] = counts.get(candidate, 0) + 1
    if not counts:
        return ""
    return sorted(counts.items(), key=lambda item: (-item[1], len(item[0]), item[0]))[0][0]
