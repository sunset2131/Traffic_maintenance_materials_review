"""
ZIP 解压与临时文件过滤
"""
import os
import shutil
import tempfile
import zipfile

from config import IGNORE_FILE_PREFIXES, IGNORE_FILE_NAMES


def extract_and_filter(zip_bytes: bytes) -> str:
    """
    解压 ZIP 文件，过滤临时文件和系统文件。

    Args:
        zip_bytes: ZIP 文件的字节内容

    Returns:
        解压后的根目录路径（临时目录）
    """
    # TODO: Day 1 下午实现
    raise NotImplementedError("extract_and_filter 尚未实现")
