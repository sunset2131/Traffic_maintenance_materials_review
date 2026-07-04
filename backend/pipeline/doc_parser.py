"""
六种格式文档解析器（.docx / .doc / .xlsx / .xls / .pdf / .txt）
统一输出结构：{"file_name": str, "path": str, "content": str}
"""
from typing import Optional


def parse_file(file_path: str) -> Optional[dict]:
    """
    根据文件扩展名选择解析器，解析单个文件。

    Returns:
        {"file_name": "xxx", "path": "相对路径", "content": "解析后文本"}
        解析失败返回 None
    """
    # TODO: Day 2-3 实现
    raise NotImplementedError("parse_file 尚未实现")


def parse_directory(dir_path: str) -> list[dict]:
    """
    递归解析目录下所有支持的文件。

    Args:
        dir_path: 检查项目录路径

    Returns:
        [{"file_name": "xxx", "path": "相对路径", "content": "解析后文本"}, ...]
    """
    # TODO: Day 2-3 实现
    raise NotImplementedError("parse_directory 尚未实现")
