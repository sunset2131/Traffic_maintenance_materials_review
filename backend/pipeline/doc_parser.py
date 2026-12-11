"""
六种格式文档解析器（.docx / .doc / .xlsx / .xls / .pdf / .txt）
统一输出结构：{"file_name": str, "path": str, "content": str, "file_time": dict, "file_time_candidates": list, "content_time": dict, "content_time_candidates": list, "content_time_ai_review": dict}

外部依赖：.doc 优先本机 Word 转换，失败后回退 antiword；.docx/.xls/.xlsx
保持原生解析优先，失败或质量可疑时使用对应 Office 转换。
转换结果仅在当前解析任务内复用，任务结束清理，不修改源文件。
"""
import logging
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import zipfile
import unicodedata
import time
from contextvars import ContextVar
from functools import lru_cache
from datetime import datetime
from pathlib import Path, PurePosixPath

import chardet

# backend 在 sys.path 上（pipeline 为顶层包），故用绝对导入，
# 与 orchestrator 的 `from config import ...` 风格一致。
from utils.text_utils import clean_text
from utils.time_utils import empty_time_entry, extract_document_time_info, make_time_entry
from config import REVIEW_FILE_TIMEOUT, document_service_settings, setting, settings_scope, settings_values
from services import document_service_client
from services.runtime_settings.document_tools import resolve_document_tools
from .office_converter import _detect_source_suffix, convert_office_file, office_conversion_session

logger = logging.getLogger(__name__)
_bundle_cache = ContextVar("parser_bundle_cache", default=None)


def _word_document(file_path):
    from docx import Document
    def load_document():
        with zipfile.ZipFile(file_path) as source:
            media = [entry for entry in source.infolist() if entry.filename.startswith("word/media/")]
            if not media:
                return Document(file_path)
            content = io.BytesIO()
            with zipfile.ZipFile(content, "w", compression=zipfile.ZIP_STORED) as target:
                for entry in source.infolist():
                    target.writestr(entry.filename, b"" if entry.filename.startswith("word/media/") else source.read(entry))
        content.seek(0)
        return Document(content)
    cache = _bundle_cache.get()
    if cache is None:
        return load_document()
    key = ("word", file_path)
    if key not in cache:
        cache[key] = load_document()
    return cache[key]


def _table_text_rows(table):
    cache = _bundle_cache.get()
    key = ("table", table._tbl)
    if cache is not None and key in cache:
        return cache[key]
    rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
    if cache is not None:
        cache[key] = rows
    return rows

# 支持的文件扩展名（小写，含点）
SUPPORTED_EXTS = {".txt", ".docx", ".doc", ".xlsx", ".xls", ".pdf"}
ZIP_METADATA_FILE = ".review_zip_metadata.json"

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

    doc = _word_document(file_path)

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
        for cells in _table_text_rows(table):
            parts.append("\t".join(cells))

    return "\n".join(parts)


@office_conversion_session()
def _parse_doc(file_path: str) -> str | None:
    """优先 Word 转 DOCX 后解析；转换失败或文本损坏时回退 antiword。"""
    office_text = _parse_doc_with_office(file_path)
    if _is_usable_text(office_text, ".doc"):
        return office_text
    if office_text:
        logger.warning("Word 转换结果质量不足，回退 antiword: %s", file_path)
    return _parse_doc_with_antiword(file_path)


def _parse_doc_with_antiword(file_path: str) -> str | None:
    """Use antiword as the compatibility fallback for legacy .doc files."""
    tools = resolve_document_tools()
    if not tools.antiword:
        logger.warning(
            "antiword 未找到，.doc 解析失败: %s。请设置 ANTIWORD_PATH 或将 antiword 加入 PATH",
            file_path,
        )
        return None

    try:
        result = subprocess.run(
            [tools.antiword, "-m", tools.antiword_map, file_path],
            capture_output=True, timeout=tools.timeout,
            env=_antiword_env(),
        )
        if result.returncode != 0:
            logger.warning(
                f"antiword 解析失败 rc={result.returncode}: {file_path} — "
                f"{result.stderr.decode('utf-8', 'replace')[:200]}"
            )
            return None
        text = result.stdout.decode("utf-8", errors="replace")
        if not _is_usable_text(text, ".doc"):
            logger.warning("antiword 文本质量异常，跳过: %s", file_path)
            return None
        return text
    except subprocess.TimeoutExpired:
        logger.warning(f"antiword 超时: {file_path}")
        return None
    except Exception as e:
        logger.warning(f"antiword 异常: {file_path} — {e}")
        return None

    # ============================================================
    # 以下为原纯标准库启发式方案（已注释保留，不作为默认回退）
    # 启用方法：删除上方 antiword 逻辑，取消下方注释。
    # 已知局限：把整个 OLE 文件（含图片二进制流）当 UTF-16LE 解码，
    # 大文件产生海量"伪汉字"噪声（4.1.doc 8.4MB → 75万字符，可读仅18%）。
    # ============================================================
    # # 连续段：CJK汉字 + CJK标点 + 全角符号 + ASCII可见 + 换行
    # SEGMENT_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef\u0020-\u007e\r\n]+")
    # # 书签 _Toc123456
    # BOOKMARK_RE = re.compile(r"_Toc\d+")
    # # 域代码行：行首关键字 + 空白或行尾（含文档属性/变量/日期域）
    # FIELD_RE = re.compile(
    #     r"^(TOC|HYPERLINK|PAGEREF|MERGEFIELD|EMBED|SYMBOL|INCLUDEPICTURE|"
    #     r"INCLUDETEXT|NOTEREF|STYLEREF|AUTOTEXT|BARCODE|REF|SET|ASK|XE|TA|"
    #     r"TC|RD|EQ|SEQ|LINK|IMPORT|PRIVATE|DOCPROPERTY|DOCVARIABLE|"
    #     r"PRINTDATE|SAVEDATE|CREATEDATE|MODDATE)(\s|$)"
    # )
    # # 域代码开关行：行首 \字母（如 \o \h \z \u \* \#）
    # SWITCH_RE = re.compile(r"^\\[a-zA-Z*#]")
    #
    # with open(file_path, "rb") as f:
    #     raw = f.read()
    # decoded = raw.decode("utf-16-le", errors="ignore")
    # segments = SEGMENT_RE.findall(decoded)
    # parts = []
    # for seg in segments:
    #     if len(seg) <= 1:
    #         continue
    #     for line in seg.split("\n"):
    #         line = line.strip()
    #         if not line:
    #             continue
    #         # 去书签 _Toc\d+
    #         line = BOOKMARK_RE.sub("", line).strip()
    #         if not line:
    #             continue
    #         # 过滤域代码行
    #         if FIELD_RE.match(line):
    #             continue
    #         # 过滤开关行
    #         if SWITCH_RE.match(line):
    #             continue
    #         parts.append(line)
    # text = "\n".join(parts)
    # if len(text) < 20:
    #     logger.warning(f".doc 有效文本不足 20 字符，跳过: {file_path} (len={len(text)})")
    #     return None
    # return text


def _parse_doc_with_office(file_path: str) -> str | None:
    converted = _convert_office_file(file_path, "word")
    if not converted:
        return None
    try:
        return clean_text(_parse_docx(converted))
    except Exception as exc:
        logger.warning("Word 转换后的 DOCX 解析失败: %s — %s", file_path, exc)
        return None


def _parse_office_fallback_text(file_path: str, ext: str) -> str | None:
    kind = "word" if ext in {".doc", ".docx"} else "excel"
    converted = _convert_office_file(file_path, kind)
    if not converted:
        return None
    try:
        return clean_text(_parse_docx(converted) if kind == "word" else _parse_xlsx(converted))
    except Exception as exc:
        logger.warning("Office 回退文本解析失败: %s — %s", file_path, exc)
        return None


def _is_usable_text(text: str | None, ext: str) -> bool:
    value = str(text or "")
    if not value.strip():
        return False
    replacement_ratio = value.count("�") / max(len(value), 1)
    if replacement_ratio > 0.01:
        return False
    controls = sum(unicodedata.category(char) in {"Cc", "Cs", "Co", "Cn"} and char not in "\t\n\r" for char in value)
    if controls / len(value) > 0.02:
        return False
    return any(char.isalnum() for char in value)


def _needs_office_fallback(text: str | None, ext: str) -> bool:
    return not _is_usable_text(text, ext) or len(str(text or "").strip()) < 20


def _convert_office_file(file_path: str, kind: str) -> str | None:
    converted, error = convert_office_file(file_path, kind)
    if error:
        logger.info("本机 Office 不可用，保留解析回退: %s — %s", file_path, error)
    return converted


def _antiword_env() -> dict:
    """为 antiword 准备环境变量；Windows 上部分构建需要 HOME。"""
    env = os.environ.copy()
    if not env.get("HOME") and env.get("USERPROFILE"):
        env["HOME"] = env["USERPROFILE"]
    return env


def _parse_xlsx(file_path: str) -> str:
    """解析 .xlsx Excel 文件（openpyxl，保留表头）。

    流程：load_workbook(read_only=True, data_only=True) →
         逐 sheet：首行作表头保留；所有行单元格 str(value) or ""，
         \t 拼行、\n 拼行；sheet 间用 === sheet名 === 分隔。
         返回原始文本，clean_text 由 parse_file 统一调用。

    注：read_only 模式的 Workbook 不支持 with 语句（部分 openpyxl 版本），
        故用 try/finally + wb.close() 保证资源释放。
    """
    from openpyxl import load_workbook

    parts = []
    wb = load_workbook(file_path, read_only=True, data_only=True)
    try:
        for idx, sheet in enumerate(wb.worksheets):
            if idx > 0:
                parts.append("=== {} ===".format(sheet.title))
            for row in sheet.iter_rows(values_only=True):
                cells = [str(cell) if cell is not None else "" for cell in row]
                parts.append("\t".join(cells))
    finally:
        wb.close()

    return "\n".join(parts)


def _parse_xls(file_path: str) -> str:
    """解析 .xls 旧格式 Excel 文件（xlrd 2.0）。

    流程：xlrd.open_workbook(path) → 遍历 book.sheets() →
         sheet.row_values(i) 用 \t 拼、行间 \n、sheet 间用 === sheet名 === 分隔。
         不用 formatting_info（xlrd 2.0 已移除，且仅支持 .xls 不支持 .xlsx）。
         返回原始文本，clean_text 由 parse_file 统一调用。
    """
    import xlrd

    book = xlrd.open_workbook(file_path)
    parts = []
    for idx, sheet in enumerate(book.sheets()):
        if idx > 0:
            parts.append("=== {} ===".format(sheet.name))
        for i in range(sheet.nrows):
            row = sheet.row_values(i)
            cells = [str(cell) if cell is not None else "" for cell in row]
            parts.append("\t".join(cells))

    return "\n".join(parts)


def _parse_pdf(file_path: str) -> str:
    """解析 .pdf 文件（pdfplumber）。

    流程：with pdfplumber.open(path) as pdf → 逐页 page.extract_text() or ""，
         页间用 \\n\\n 分隔。返回原始文本，clean_text 由 parse_file 统一调用。

    注：实际交维材料无 pdf 样本，路径已实现但本轮无真实样本可测，验收时说明。
    """
    import pdfplumber

    parts = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or "")

    return "\n\n".join(parts)


@office_conversion_session()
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
        try:
            raw_text = parser(file_path)
        except Exception:
            if ext not in {".docx", ".xls", ".xlsx"}:
                raise
            raw_text = _parse_office_fallback_text(file_path, ext)
            if not _is_usable_text(raw_text, ext):
                raise
        else:
            if ext in {".docx", ".xls", ".xlsx"} and _needs_office_fallback(raw_text, ext):
                fallback_text = _parse_office_fallback_text(file_path, ext)
                if _is_usable_text(fallback_text, ext):
                    raw_text = fallback_text
        if ext in {".doc", ".docx", ".xls", ".xlsx"} and not _is_usable_text(raw_text, ext):
            return None
        return _document_record(file_path, clean_text(raw_text))
    except Exception as e:
        logger.warning(f"解析文件失败: {file_path} — {e}")
        return None


def _document_record(file_path: str, content: str) -> dict | None:
    if not content:
        return None
    times = extract_document_time_info(content)
    return {
        "file_name": os.path.basename(file_path),
        "path": file_path,
        "content": content,
        "file_time": _file_time_entry(file_path),
        "file_time_candidates": _file_time_candidates(file_path),
        "content_time": times["time"],
        "content_time_candidates": times["time_candidates"],
        "content_time_ai_review": times["time_ai_review"],
    }


@office_conversion_session()
def parse_directory(dir_path: str) -> list[dict]:
    """
    递归解析目录下所有支持的文件。

    流程：os.walk 遍历 → 双保险过滤 ~$ 开头的 Office 临时文件
         （archive_handler 解压时已滤过，此处防直接对未解压目录调用时混入）
         → 逐个 parse_file → 收集非 None 结果 → path 字段相对化为相对
         dir_path 的相对路径（统一正斜杠）→ 按 path 排序保证输出稳定可复现。

    Args:
        dir_path: 检查项目录路径（绝对路径）

    Returns:
        [{"file_name": "xxx", "path": "相对路径", "content": "解析后文本"}, ...]
        按 path 字典序升序排列。目录不存在或无可解析文件时返回空列表。
    """
    if not os.path.isdir(dir_path):
        logger.warning(f"目录不存在或非目录: {dir_path}")
        return []

    results = []
    for root, _dirs, files in os.walk(dir_path):
        for name in files:
            # 双保险：过滤 Office 临时文件（~$ 开头，如 ~$xxx.docx）
            if name.startswith("~$"):
                continue
            file_path = os.path.join(root, name)
            doc = parse_file(file_path)
            if doc is None:
                continue
            # path 相对化：相对检查项目录 dir_path，统一正斜杠（跨平台一致）
            doc["path"] = os.path.relpath(file_path, dir_path).replace("\\", "/")
            results.append(doc)

    # 按 path 排序，保证输出稳定可复现（同目录多次解析结果一致）
    results.sort(key=lambda d: d["path"])
    return results


@office_conversion_session()
def parse_structured_directory(dir_path: str) -> list[dict]:
    """Parse supported files into review evidence blocks with source locations.

    The flat-text contract of :func:`parse_directory` remains available for
    scoring and full-text retrieval fallback.
    """
    if not os.path.isdir(dir_path):
        logger.warning("目录不存在或非目录: %s", dir_path)
        return []

    blocks: list[dict] = []
    for root, _dirs, files in os.walk(dir_path):
        for name in files:
            if name.startswith("~$"):
                continue
            path = os.path.join(root, name)
            if os.path.splitext(name)[1].lower() not in SUPPORTED_EXTS:
                continue
            relative = os.path.relpath(path, dir_path).replace("\\", "/")
            try:
                blocks.extend(_parse_structured_file(path, relative))
            except Exception as exc:
                logger.warning("结构化解析失败: %s — %s", path, exc)
                blocks.append({
                    "file_name": name,
                    "path": relative,
                    "content": "",
                    "source_location": {},
                    "parse_error": str(exc),
                })

    return [
        block for block in sorted(
            blocks,
            key=lambda item: (
                str(item.get("path", "")),
                _location_sort_key(item.get("source_location")),
                str(item.get("block_id", "")),
            ),
        )
        if block.get("content") or block.get("parse_error")
    ]


@office_conversion_session()
def _parse_structured_file(file_path: str, relative_path: str) -> list[dict]:
    ext = os.path.splitext(file_path)[1].lower()
    try:
        if ext == ".xlsx":
            blocks = _structured_xlsx(file_path, relative_path)
        elif ext == ".xls":
            blocks = _structured_xls(file_path, relative_path)
        elif ext == ".docx":
            blocks = _structured_docx(file_path, relative_path)
        elif ext == ".pdf":
            return _structured_pdf(file_path, relative_path)
        elif ext == ".txt":
            return _structured_txt(file_path, relative_path)
        elif ext == ".doc":
            blocks = _structured_office_fallback(file_path, relative_path, "word")
            if not blocks:
                content = clean_text(_parse_doc_with_antiword(file_path))
                blocks = _line_blocks(relative_path, content, "antiword")
    except Exception as exc:
        if ext not in {".doc", ".docx", ".xls", ".xlsx"}:
            raise
        blocks = []
        parser_error = str(exc)
    else:
        parser_error = ""

    combined = "\n".join(str(block.get("content") or "") for block in blocks)
    if ext == ".doc":
        if _is_usable_text(combined, ext):
            return blocks
        raise RuntimeError("Word 与 antiword 均未能提取可读 DOC 内容")
    if not _needs_office_fallback(combined, ext):
        return blocks
    converted_blocks = _structured_office_fallback(file_path, relative_path, "word" if ext == ".docx" else "excel")
    if converted_blocks:
        return converted_blocks
    if _is_usable_text(combined, ext):
        return blocks
    fallback_error = ""
    if ext == ".docx":
        if _is_incomplete_docx_package(file_path):
            raise RuntimeError("DOCX 包缺少 word/document.xml 正文部件，Word 回退未成功")
        fallback_text, fallback_error = _convert_office_to_text(file_path)
        if _is_usable_text(fallback_text, ext):
            return _line_blocks(relative_path, clean_text(fallback_text), "libreoffice")
    detail = parser_error or "原格式解析器没有提取到可读文本"
    if fallback_error:
        detail += f"；LibreOffice 回退失败：{fallback_error}"
    raise RuntimeError(detail)


def _structured_office_fallback(file_path: str, relative_path: str, kind: str) -> list[dict]:
    converted = _convert_office_file(file_path, kind)
    if not converted:
        return []
    try:
        blocks = _structured_docx(converted, relative_path) if kind == "word" else _structured_xlsx(converted, relative_path)
        text = "\n".join(str(block.get("content") or "") for block in blocks)
        if _is_usable_text(text, Path(file_path).suffix.lower()):
            return blocks
    except Exception as exc:
        logger.warning("Office 转换后的结构化解析失败: %s — %s", file_path, type(exc).__name__)
    return []


def _is_incomplete_docx_package(file_path: str) -> bool:
    try:
        with open(file_path, "rb") as handle:
            if handle.read(4) != b"PK\x03\x04":
                return False
        with zipfile.ZipFile(file_path) as archive:
            names = set(archive.namelist())
            return "[Content_Types].xml" in names and "word/document.xml" not in names
    except (OSError, zipfile.BadZipFile):
        return False


def _convert_office_to_text(file_path: str) -> tuple[str, str]:
    tools = resolve_document_tools(fallback_timeout=12)
    executable = tools.libreoffice
    if not executable:
        return "", "未配置 LIBREOFFICE_PATH，且 PATH 中未找到 soffice/libreoffice"
    try:
        with tempfile.TemporaryDirectory(prefix="review-office-text-") as output_dir:
            profile_dir = os.path.join(output_dir, "profile")
            result = subprocess.run(
                [
                    executable,
                    "--headless",
                    "--nologo",
                    "--nodefault",
                    "--nolockcheck",
                    f"-env:UserInstallation={Path(profile_dir).as_uri()}",
                    "--convert-to",
                    "txt:Text",
                    "--outdir",
                    output_dir,
                    file_path,
                ],
                capture_output=True,
                timeout=tools.timeout,
                check=False,
            )
            output_path = os.path.join(output_dir, os.path.splitext(os.path.basename(file_path))[0] + ".txt")
            if result.returncode != 0:
                detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()[:300]
                return "", detail or f"soffice 返回码 {result.returncode}"
            if not os.path.isfile(output_path):
                detail = result.stderr.decode("utf-8", "replace").strip()[:300]
                return "", detail or "soffice 未生成文本文件"
            with open(output_path, "rb") as handle:
                text = handle.read().decode("utf-8-sig", "replace")
            return (text, "") if text.strip() else ("", "soffice 导出的文本为空")
    except subprocess.TimeoutExpired:
        return "", "soffice 转换超时"
    except Exception as exc:
        return "", str(exc)[:300]


def _structured_txt(file_path: str, relative_path: str) -> list[dict]:
    content = clean_text(_parse_txt(file_path))
    return _txt_blocks(content.splitlines(), relative_path)


def _txt_blocks(lines, relative_path: str) -> list[dict]:
    blocks = []
    header = None
    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line:
            header = None
            continue
        cells = line.split("\t")
        if len(cells) > 1 and _looks_like_structured_header(cells):
            header = cells
        elif len(cells) < 2:
            header = None
        location = {"line": line_number, "page": None, "sheet": None, "row": None}
        blocks.append(_structured_block(
            relative_path,
            line,
            location,
            f"line-{line_number}",
            _column_metadata(cells, header) if header and len(cells) > 1 else [],
            header if header and len(cells) > 1 else [],
        ))
    return blocks


def _remote_file_bundle(file_path: str, relative_path: str, values, deadline: float, ext: str) -> dict:
    from .document_service_adapter import adapt_document_response

    try:
        payload = document_service_client.parse_document(
            file_path, values=values, remaining_budget=deadline - time.monotonic() - 5,
        )
        return adapt_document_response(file_path, relative_path, payload, deadline)
    except document_service_client.DocumentServiceError as exc:
        result = {"doc": None, "blocks": []}
        # The distributed BM and S templates each include an optional, empty filing placeholder.
        source = PurePosixPath(relative_path)
        if (ext == ".txt" and (exc.status, exc.code) == (422, "DOCUMENT_NO_USABLE_CONTENT")
                and (source.parent.name, source.name) in {
                    ("6.安全加固服务", "6.3 定级备案材料、ICP备案材料（外网系统涉及）.txt"),
                    ("5.资产配置管理", "5.3 定级备案材料、ICP备案材料（外网系统涉及）.txt"),
                } and os.path.getsize(file_path) == 0):
            return result
        if exc.file_hint is None:
            return {**result, "service_error": {"code": exc.code, "status": exc.status, "request_id": exc.request_id}}
        hint = exc.file_hint
        if (exc.status, exc.code) == (415, "UNSUPPORTED_FORMAT"):
            legacy = ext if ext in {".doc", ".xls"} else _legacy_office_suffix(Path(file_path))
            if legacy:
                hint = f"文件实际为旧版 {legacy} 格式，请另存为 {legacy}x 后重新上传"
        result["blocks"].append(_material_error_block(relative_path, exc, hint))
        return result


def _legacy_office_suffix(source: Path) -> str | None:
    try:
        return _detect_source_suffix(source, "word") or _detect_source_suffix(source, "excel")
    except OSError:
        return None


def _material_error_block(path: str, error, hint: str) -> dict:
    return {
        "file_name": PurePosixPath(path).name, "path": path, "content": "", "source_location": {},
        "parse_error": error.code, "parse_error_status": error.status, "parse_error_hint": hint,
        **({"request_id": error.request_id} if error.request_id else {}),
    }


def material_parse_error_hint(block: dict) -> str:
    hint = block.get("parse_error_hint", "")
    if block.get("parse_error") == "DOCUMENT_PROCESSING_TIMEOUT" and block.get("request_id"):
        return f"{hint}，请求 ID {block['request_id']}"
    return hint


def _looks_like_structured_header(cells: list[str]) -> bool:
    accepted = {
        "host", "hostname", "主机", "主机名", "主机名称", "服务器", "服务器名", "节点名",
        "ip", "ip地址", "ipv4", "ipv6", "url", "接口地址", "用户名", "账号", "账户", "涉及主机",
        "system", "系统", "系统名称", "os", "操作系统", "environment", "环境", "运行环境",
        "method", "请求方法", "端口", "port", "服务", "服务名称", "角色", "权限", "用途", "访问控制台地址",
        "程序名称", "软件名称", "程序名", "软件名", "版本", "安装路径", "安装目录", "配置路径", "配置文件", "监听端口", "运行方式",
    }
    normalized = {re.sub(r"[\s:：()（）_\-]", "", str(cell or "").strip().lower()) for cell in cells}
    return len(normalized & accepted) >= 2


def _structured_docx(file_path: str, relative_path: str) -> list[dict]:
    from docx import Document
    from docx.oxml.ns import qn

    doc = _word_document(file_path)
    blocks: list[dict] = []
    section_title = ""
    section_by_node = {}
    paragraphs_by_node = {paragraph._p: paragraph for paragraph in doc.paragraphs}
    for node in doc.element.body.iterchildren():
        paragraph = paragraphs_by_node.get(node)
        if paragraph is not None and paragraph.style is not None:
            style_name = str(paragraph.style.name or "").lower()
            if style_name.startswith(("heading", "标题")):
                section_title = clean_text(paragraph.text or "")
        section_by_node[node] = section_title
    for index, paragraph in enumerate(doc.paragraphs, start=1):
        text = clean_text(paragraph.text or "")
        if text:
            blocks.append(_structured_block(relative_path, text, {
                "paragraph": index,
                "page": None,
                "sheet": None,
                "row": None,
                "line": None,
            }, f"paragraph-{index}"))
            blocks[-1]["section"] = section_by_node.get(paragraph._p, "")

    for table_index, table in enumerate(doc.tables, start=1):
        table_header = None
        for row_index, row in enumerate(_table_text_rows(table), start=1):
            cells = [clean_text(value) for value in row]
            if not any(cells):
                continue
            is_header = table_header is None and _looks_like_structured_header(cells)
            if is_header:
                table_header = cells
            text = "\t".join(cells)
            if table_header and not is_header:
                text = "表头：" + "\t".join(table_header) + "\n" + text
            blocks.append(_structured_block(relative_path, text, {
                "paragraph": None,
                "table": table_index,
                "row": row_index,
                "page": None,
                "sheet": None,
                "line": None,
            }, f"table-{table_index}-row-{row_index}", _column_metadata(cells, table_header) if table_header and not is_header else [], table_header if table_header and not is_header else []))
            blocks[-1]["section"] = section_by_node.get(table._tbl, "")

    # Headers, footers, and text-box text are not exposed consistently by the
    # high-level API, so collect their XML text only when it is not duplicated.
    seen = {str(block["content"]) for block in blocks}
    for section_index, section in enumerate(doc.sections, start=1):
        for kind, container in (("header", section.header), ("footer", section.footer)):
            parts = [p.text or "" for p in container.paragraphs]
            parts.extend("\t".join(row) for table in container.tables for row in _table_text_rows(table))
            text_box_parts = [
                node.text for node in container._element.iter(qn("w:t"))
                if node.text and node.getparent() is not None
                and any(parent.tag == qn("w:txbxContent") for parent in node.iterancestors())
            ]
            parts.extend(text_box_parts)
            text = clean_text("\n".join(parts))
            if text and text not in seen:
                blocks.append(_structured_block(relative_path, text, {
                    "section": section_index,
                    "part": kind,
                    "page": None,
                    "sheet": None,
                    "row": None,
                    "line": None,
                }, f"{kind}-{section_index}"))
                seen.add(text)

    text_box_text = clean_text(" ".join(
        node.text for node in doc.part.element.iter(qn("w:t"))
        if node.text and node.getparent() is not None
        and any(parent.tag == qn("w:txbxContent") for parent in node.iterancestors())
    ))
    if text_box_text and text_box_text not in seen:
        blocks.append(_structured_block(relative_path, text_box_text, {
            "part": "text_box",
            "page": None,
            "sheet": None,
            "row": None,
            "line": None,
        }, "text-box"))
    return blocks


def _structured_xlsx(file_path: str, relative_path: str) -> list[dict]:
    from openpyxl import load_workbook

    blocks: list[dict] = []
    wb = load_workbook(file_path, read_only=True, data_only=True)
    try:
        for sheet in wb.worksheets:
            if (sheet.max_row or 0) * (sheet.max_column or 0) > 500000:
                raise ValueError("工作表超出解析单元格限制")
            header = None
            cell_count = 0
            for row_number, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                cell_count += len(row)
                if cell_count > 500000:
                    raise ValueError("工作表超出解析单元格限制")
                cells = ["" if value is None else str(value).strip() for value in row]
                if not any(cells):
                    continue
                is_header = header is None and _looks_like_structured_header(cells)
                if is_header:
                    header = (row_number, cells)
                text = "\t".join(cells)
                if header and not is_header:
                    text = "表头：" + "\t".join(header[1]) + "\n" + text
                blocks.append(_structured_block(relative_path, text, {
                    "sheet": sheet.title,
                    "row": row_number,
                    "page": None,
                    "line": None,
                }, f"{sheet.title}-row-{row_number}", _column_metadata(cells, header[1] if header and not is_header else []), header[1] if header and not is_header else []))
    finally:
        wb.close()
    return blocks


def _structured_xls(file_path: str, relative_path: str) -> list[dict]:
    import xlrd

    blocks: list[dict] = []
    book = xlrd.open_workbook(file_path)
    for sheet in book.sheets():
        header = None
        for row_index in range(sheet.nrows):
            row_number = row_index + 1
            row = sheet.row_values(row_index)
            cells = ["" if value is None else str(value).strip() for value in row]
            if not any(cells):
                continue
            is_header = header is None and _looks_like_structured_header(cells)
            if is_header:
                header = (row_number, cells)
            text = "\t".join(cells)
            if header and not is_header:
                text = "表头：" + "\t".join(header[1]) + "\n" + text
            blocks.append(_structured_block(relative_path, text, {
                "sheet": sheet.name,
                "row": row_number,
                "page": None,
                "line": None,
            }, f"{sheet.name}-row-{row_number}", _column_metadata(cells, header[1] if header and not is_header else []), header[1] if header and not is_header else []))
    return blocks


def _structured_pdf(file_path: str, relative_path: str) -> list[dict]:
    import pdfplumber

    blocks: list[dict] = []
    with pdfplumber.open(file_path) as pdf:
        for page_number, page in enumerate(pdf.pages, start=1):
            started = time.monotonic()
            logger.info("pdf_page_started task_id=%s file=%s page=%s", os.environ.get("REVIEW_TASK_ID"), relative_path, page_number)
            text = clean_text(page.extract_text() or "")
            if text:
                blocks.append(_structured_block(relative_path, text, {
                    "page": page_number,
                    "sheet": None,
                    "row": None,
                    "line": None,
                }, f"page-{page_number}"))
            for table_index, table in enumerate(page.extract_tables() or [], start=1):
                header = next((row for row in table if row and any(str(cell or "").strip() for cell in row)), None)
                for row_index, row in enumerate(table, start=1):
                    cells = [clean_text(str(cell or "")) for cell in row]
                    if not any(cells):
                        continue
                    row_text = "\t".join(cells)
                    if header and row_index != 1:
                        row_text = "表头：" + "\t".join(clean_text(str(cell or "")) for cell in header) + "\n" + row_text
                    blocks.append(_structured_block(relative_path, row_text, {
                        "page": page_number,
                        "table": table_index,
                        "row": row_index,
                        "sheet": None,
                        "line": None,
                    }, f"page-{page_number}-table-{table_index}-row-{row_index}", _column_metadata(cells, header or []), header or []))
            logger.info("pdf_page_finished task_id=%s file=%s page=%s elapsed_ms=%s", os.environ.get("REVIEW_TASK_ID"), relative_path, page_number, round((time.monotonic() - started) * 1000))
            page.close()
    return blocks


def _line_blocks(relative_path: str, content: str, location_key: str) -> list[dict]:
    blocks = []
    for line_number, line in enumerate((content or "").splitlines(), start=1):
        line = line.strip()
        if line:
            location = {"line": line_number, "page": None, "sheet": None, "row": None}
            blocks.append(_structured_block(
                relative_path,
                line,
                location,
                f"{location_key}-{line_number}",
            ))
    return blocks


def _structured_block(path: str, content: str, location: dict, block_id: str, source_columns: list[dict] | None = None, source_headers: list[str] | None = None) -> dict:
    return {
        "file_name": os.path.basename(path),
        "path": path,
        "content": clean_text(content),
        "source_location": location,
        "source_columns": source_columns or [],
        "source_headers": source_headers or [],
        "block_id": block_id,
    }


def _column_metadata(cells: list[str], headers: list[str] | None = None) -> list[dict]:
    headers = headers or []
    return [
        {"column": index, "header": headers[index - 1] if index <= len(headers) else "", "value": value}
        for index, value in enumerate(cells, start=1)
        if value
    ]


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


@settings_scope()
@office_conversion_session()
def parse_file_bundle(file_path: str, relative_path: str, *, document_values=None,
                      document_deadline: float | None = None) -> dict:
    token = _bundle_cache.set({})
    started = time.monotonic()
    relative_path = relative_path.replace("\\", "/")
    try:
        logger.info("file_parse_started task_id=%s file=%s bytes=%s", os.environ.get("REVIEW_TASK_ID"), relative_path, os.path.getsize(file_path))
        ext = Path(file_path).suffix.lower()
        if document_values is None:
            document_values = {**settings_values(), **document_service_settings()}
        if document_service_client.enabled(document_values):
            deadline = started + document_values.get("REVIEW_FILE_TIMEOUT", REVIEW_FILE_TIMEOUT)
            if document_deadline is not None:
                deadline = min(deadline, document_deadline)
            result = _remote_file_bundle(file_path, relative_path, document_values, deadline, ext)
        else:
            result = _local_file_bundle(file_path, relative_path, ext)
        result = rebind_file_bundle(result, relative_path)
        doc, blocks = result["doc"], result["blocks"]
        logger.info("file_parse_finished task_id=%s file=%s elapsed_ms=%s blocks=%s characters=%s", os.environ.get("REVIEW_TASK_ID"), relative_path, round((time.monotonic() - started) * 1000), len(blocks), len(doc.get("content", "")) if doc else 0)
        return result
    finally:
        _bundle_cache.reset(token)


def rebind_file_bundle(bundle: dict, relative_path: str) -> dict:
    """Bind parsed content to the current archive member without mutating a cached bundle."""
    path = relative_path.replace("\\", "/")
    identity = {"file_name": PurePosixPath(path).name, "path": path}
    digest = hashlib.sha256(path.encode("utf-8")).hexdigest()[:24]
    doc = bundle["doc"]
    blocks = []
    for block in bundle["blocks"]:
        bound = {**block, **identity}
        block_id = block.get("block_id", "")
        if block_id.startswith("docsvc:"):
            bound["block_id"] = f"docsvc:{digest}:{block_id.split(':', 2)[-1]}"
        blocks.append(bound)
    return {**bundle, "doc": {**doc, **identity} if doc is not None else None, "blocks": blocks}


def _local_file_bundle(file_path: str, relative_path: str, ext: str) -> dict:
    try:
        blocks = _parse_structured_file(file_path, relative_path)
    except Exception as exc:
        blocks = [{"file_name": os.path.basename(file_path), "path": relative_path, "content": "", "source_location": {}, "parse_error": type(exc).__name__}]
    if ext in {".docx", ".txt"} or any(block.get("parse_error") for block in blocks):
        doc = parse_file(file_path)
    else:
        parts = []
        previous_sheet = None
        for block in blocks:
            sheet = block.get("source_location", {}).get("sheet")
            if sheet and sheet != previous_sheet:
                if previous_sheet is not None:
                    parts.append(f"=== {sheet} ===")
                previous_sheet = sheet
            if ext == ".pdf" and block.get("source_location", {}).get("table"):
                continue
            content = str(block.get("content") or "")
            if content.startswith("表头："):
                content = content.partition("\n")[2]
            parts.append(content)
        doc = _document_record(file_path, clean_text("\n".join(parts)))
    if doc is not None:
        doc["path"] = relative_path
    return {"doc": doc, "blocks": blocks}


@settings_scope()
def parse_material_directory(root_dir: str, paths=None, *, source_root=None) -> tuple[list[dict], list[dict]]:
    from services.parse_subprocess import parse_file_subprocess
    from services.review_observability import progress
    values = {**settings_values(), **document_service_settings()}
    timeout = values.get("REVIEW_FILE_TIMEOUT", REVIEW_FILE_TIMEOUT)
    task_deadline = float(os.environ.get("REVIEW_TASK_DEADLINE") or "inf")
    source_root = source_root or root_dir
    paths = sorted(paths if paths is not None else (path for path in Path(root_dir).rglob("*") if path.is_file() and path.suffix.lower() in SUPPORTED_EXTS and not path.name.startswith("~$")))
    docs, blocks = [], []
    for position, path in enumerate(paths):
        relative = path.relative_to(source_root).as_posix()
        progress("parsing", current_file=relative, completed_files=position, total_files=len(paths))
        deadline = min(time.monotonic() + timeout, task_deadline)
        if os.environ.get("REVIEW_TASK_ID"):
            result = parse_file_subprocess(path, relative, settings=values, deadline=deadline, operation="parse-review")
        else:
            result = parse_file_bundle(str(path), relative, document_values=values, document_deadline=deadline)
        if failure := result.get("service_error"):
            raise document_service_client.DocumentServiceError(**failure)
        if doc := result["doc"]:
            if content := doc.get("review_content", doc["content"]):
                docs.append({**doc, "content": content} if "review_content" in doc else doc)
        blocks.extend(block for block in result["blocks"] if not block.get("source_navigation"))
        progress(completed_files=position + 1)
    return docs, blocks


def _file_time_entry(file_path: str) -> dict:
    """
    Build file-level time metadata.

    Priority:
    1. ZIP original entry modified time recorded by archive_handler
    2. File system modified time
    3. Empty normalized time entry
    """
    zip_time = _zip_entry_time(file_path)
    if zip_time:
        return zip_time

    file_metadata_time = _file_metadata_time(file_path)
    if file_metadata_time.get("value"):
        return file_metadata_time

    return empty_time_entry()


def _file_time_candidates(file_path: str) -> list[dict]:
    candidates = []
    file_metadata_time = _file_metadata_time(file_path)
    if file_metadata_time.get("value"):
        candidates.append(file_metadata_time)

    zip_time = _zip_entry_time(file_path)
    if zip_time:
        candidates.append(zip_time)

    return candidates


def _file_metadata_time(file_path: str) -> dict:
    try:
        dt = datetime.fromtimestamp(os.path.getmtime(file_path))
    except OSError:
        return empty_time_entry()

    return make_time_entry(
        value=dt.strftime("%Y-%m-%d %H:%M:%S"),
        source="file_metadata",
        kind="updated_time",
        confidence="medium",
        evidence=f"文件系统修改时间: {os.path.basename(file_path)}",
    )


def _zip_entry_time(file_path: str) -> dict | None:
    current = os.path.abspath(os.path.dirname(file_path))
    while True:
        metadata_path = os.path.join(current, ZIP_METADATA_FILE)
        metadata = _load_zip_metadata(metadata_path)
        if metadata:
            rel_path = os.path.relpath(file_path, current).replace("\\", "/")
            entry = metadata.get(rel_path)
            if isinstance(entry, dict) and entry.get("modified_at"):
                return make_time_entry(
                    value=entry.get("modified_at"),
                    source="zip_entry",
                    kind="updated_time",
                    confidence="high",
                    evidence=f"ZIP条目修改时间: {rel_path}",
                )

        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent


@lru_cache(maxsize=128)
def _load_zip_metadata(metadata_path: str) -> dict:
    if not os.path.exists(metadata_path):
        return {}
    try:
        with open(metadata_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}
