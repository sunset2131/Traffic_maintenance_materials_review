"""
目录名标准化与 BM/S 域识别
"""
import logging
import os
import re

from config import BM_SIGNATURE_DIRS

logger = logging.getLogger(__name__)

# 目录名编号前缀模式：匹配 "1."、"01-"、"10."、"2-1." 等变体
_NUMBER_PREFIX_RE = re.compile(r"^\d+[\.\-]\s*")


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
    扫描解压目录，判定 BM 域或 S 域，获取检查项目录列表。

    处理两种情况：
    - 压缩包内直接是检查项目录（如 1.统一服务台/ 等）
    - 压缩包内有一个顶层包装目录（如 统一运维纳管文档_BM域_V2.0/）

    Args:
        extract_dir: archive_handler 返回的解压目录路径

    Returns:
        {
            "domain": "BM" | "S",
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

    # 标准化目录名并构建检查项列表
    check_dirs = []
    domain = "S"  # 默认 S 域

    for d in sorted(subdirs):
        full_path = os.path.join(check_root, d)
        normalized = normalize_dirname(d)

        check_dirs.append({
            "name": normalized,
            "path": full_path,
        })

        # 检查是否为 BM 域特有目录
        if normalized in BM_SIGNATURE_DIRS:
            domain = "BM"

    logger.info(
        f"域判定: {domain}，检查项目录: "
        f"{[cd['name'] for cd in check_dirs]}"
    )

    return {
        "domain": domain,
        "system_name": system_name,
        "check_dirs": check_dirs,
    }


def _extract_system_name(dirname: str) -> str:
    """
    从包装目录名中提取系统名称，去掉域标识后缀。

    Examples:
        "统一运维纳管文档_BM域_V2.0" → "统一运维纳管文档"
        "XX系统交维材料_S域"        → "XX系统交维材料"
    """
    # 去掉常见后缀
    suffixes = [
        r"_BM域.*", r"_S域.*",
        r"_bm域.*", r"_s域.*",
        r"_V\d", r"_v\d",
    ]
    for suffix in suffixes:
        dirname = re.sub(suffix, "", dirname)

    return dirname.strip("_")
