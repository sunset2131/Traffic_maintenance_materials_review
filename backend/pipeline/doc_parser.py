"""
六种格式文档解析器（.docx / .doc / .xlsx / .xls / .pdf / .txt）
统一输出结构：{"file_name": str, "path": str, "content": str}
"""
import logging
import os

import chardet

# backend 在 sys.path 上（pipeline 为顶层包），故用绝对导入，
# 与 orchestrator 的 `from config import ...` 风格一致。
from utils.text_utils import clean_text

logger = logging.getLogger(__name__)

# 支持的文件扩展名（小写，含点）
SUPPORTED_EXTS = {".txt", ".docx", ".doc", ".xlsx", ".xls", ".pdf"}

# 扩展名 → 解析器 分发表
_PARSERS = {
    ".txt": "_parse_txt",
    ".docx": "_parse_docx",
    ".doc": "_parse_doc",
    ".xlsx": "_parse_xlsx",
    ".xls": "_parse_xls",
    ".pdf": "_parse_pdf",
}


def _parse_txt(file_path: str) -> str:
    """解析 .txt 文本文件（chardet 编码检测）。

    流程：二进制 rb 读取 → chardet.detect 取 encoding
         （检测失败回退 utf-8，再回退 gbk）→ decode(encoding, errors="replace")
         → 返回原始文本。clean_text 由 parse_file 统一调用。
    """
    with open(file_path, "rb") as f:
        raw = f.read()

    # chardet 检测编码
    encoding = None
    try:
        result = chardet.detect(raw)
        if result and result.get("encoding"):
            encoding = result["encoding"]
    except Exception as e:
        logger.debug(f"chardet 检测失败: {file_path} — {e}")

    # 编码回退链：chardet 结果 → utf-8 → gbk（去重保序）
    candidates = []
    for enc in (encoding, "utf-8", "gbk"):
        if enc and enc not in candidates:
            candidates.append(enc)

    # 逐个尝试：errors="replace" 保证不抛 UnicodeDecodeError，
    # 仅当编码名本身无效（LookupError）时跳到下一个候选。
    for enc in candidates:
        try:
            return raw.decode(enc, errors="replace")
        except LookupError:
            continue

    # 理论不可达（utf-8 必在候选中且有效）；兜底以防万一
    return raw.decode("utf-8", errors="replace")


def _parse_docx(file_path: str) -> str:
    """解析 .docx Word 文档（python-docx，正文 + 表格）。

    流程：Document 加载 → 遍历 doc.paragraphs 取 p.text（strip 后过滤空行）→
         遍历 doc.tables，每行单元格 \t 拼、行间 \n、表间空行。
         正文段落后接表格。返回原始文本，clean_text 由 parse_file 统一调用。
    """
    from docx import Document

    doc = Document(file_path)

    parts = []

    # 正文段落（过滤空行）
    for p in doc.paragraphs:
        text = p.text.strip() if p.text else ""
        if text:
            parts.append(text)

    # 表格：每行单元格 \t 拼、行间 \n、表间（及正文与首表间）空行
    for table in doc.tables:
        if parts:
            parts.append("")  # 表前空行，分隔正文/上一张表
        for row in table.rows:
            cells = [cell.text.strip() if cell.text else "" for cell in row.cells]
            parts.append("\t".join(cells))

    return "\n".join(parts)


def _parse_doc(file_path: str) -> str:
    """解析 .doc 旧格式 Word 文档（纯标准库启发式，Step 7 实现）"""
    return ""


def _parse_xlsx(file_path: str) -> str:
    """解析 .xlsx Excel 文件（openpyxl，保留表头，Step 4 实现）"""
    return ""


def _parse_xls(file_path: str) -> str:
    """解析 .xls 旧格式 Excel 文件（xlrd 2.0，Step 5 实现）"""
    return ""


def _parse_pdf(file_path: str) -> str:
    """解析 .pdf 文件（pdfplumber，Step 6 实现）"""
    return ""


def parse_file(file_path: str) -> dict | None:
    """
    根据文件扩展名选择解析器，解析单个文件。

    流程：按小写扩展名查 _PARSERS 表 → 调对应 _parse_xxx →
         clean_text 清洗 → 组装 dict；异常或内容为空返回 None。

    Returns:
        {"file_name": "xxx", "path": "路径", "content": "解析后文本"}
        解析失败或内容为空返回 None。
        注：path 字段在 parse_directory 中会被转成相对检查项目录的相对路径。
    """
    ext = os.path.splitext(file_path)[1].lower()
    parser_name = _PARSERS.get(ext)
    if parser_name is None:
        logger.debug(f"不支持的文件类型，跳过: {file_path}")
        return None

    try:
        parser = globals()[parser_name]
        raw_text = parser(file_path)
        content = clean_text(raw_text)
        if not content:
            return None
        return {
            "file_name": os.path.basename(file_path),
            "path": file_path,
            "content": content,
        }
    except Exception as e:
        logger.warning(f"解析文件失败: {file_path} — {e}")
        return None


def parse_directory(dir_path: str) -> list[dict]:
    """
    递归解析目录下所有支持的文件。

    Args:
        dir_path: 检查项目录路径

    Returns:
        [{"file_name": "xxx", "path": "相对路径", "content": "解析后文本"}, ...]
    """
    # TODO: Step 8 实现
    raise NotImplementedError("parse_directory 尚未实现")
