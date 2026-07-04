"""
文本清洗与截断工具
"""
import re

from config import MAX_TEXT_LENGTH


def clean_text(text: str) -> str:
    """
    清洗文本：
    - 去除不可见控制字符（保留换行符和制表符）
    - 统一换行符为 \n
    - 合并连续空行（最多保留一个空行）
    """
    if not text:
        return ""

    # 去除不可见控制字符（0x00-0x1F），但保留 \n（0x0A）和 \t（0x09）
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", text)

    # 统一换行符：\r\n → \n，\r → \n
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # 合并连续空行：3 个以上换行 → 2 个换行（即一个空行）
    text = re.sub(r"\n{3,}", "\n\n", text)

    # 去除首尾空白
    text = text.strip()

    return text


def truncate_text(text: str, max_length: int = MAX_TEXT_LENGTH) -> tuple[str, bool]:
    """
    截断文本到指定长度（按字符数计算）。

    Args:
        text: 原始文本
        max_length: 最大字符数上限

    Returns:
        (truncated_text, was_truncated): 截断后的文本和是否发生了截断
    """
    if len(text) <= max_length:
        return text, False

    # 在 max_length 处截断，并在末尾添加截断标记
    truncated = text[:max_length] + "\n\n[文本过长，已截断，超出部分未参与审核]"
    return truncated, True
