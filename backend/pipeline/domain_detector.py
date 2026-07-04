"""
目录名标准化与 BM/S 域识别
"""
import re
from typing import Optional


def normalize_dirname(name: str) -> str:
    """
    剥离编号前缀（如 "1."、"01-"、"1-1." 等），返回核心名称。
    """
    # TODO: Day 1 下午实现
    raise NotImplementedError("normalize_dirname 尚未实现")


def detect_domain(extract_dir: str) -> dict:
    """
    扫描解压目录，判定 BM 域或 S 域。

    Args:
        extract_dir: 解压后的根目录路径

    Returns:
        {
            "domain": "BM" | "S",
            "system_name": "系统名称",
            "check_dirs": [{"name": "统一服务台", "path": "/abs/path"}, ...]
        }
    """
    # TODO: Day 1 下午实现
    raise NotImplementedError("detect_domain 尚未实现")
