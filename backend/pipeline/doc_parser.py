"""
六种格式文档解析器（.docx / .doc / .xlsx / .xls / .pdf / .txt）
统一输出结构：{"file_name": str, "path": str, "content": str}
"""
import logging
import os
import re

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
    """解析 .doc 旧格式 Word 文档（纯标准库启发式，零依赖跨平台）。

    方案：.doc 正文以 UTF-16LE 存储，全文件 decode('utf-16-le', errors='ignore')
    后用正则提取连续 CJK+ASCII 段，过滤 Word 域代码行 / 开关行 / 书签 _Toc\\d+。
    有效文本 < 20 字符 → 返回 None（让 parse_directory 跳过 + warning）。
    零第三方包、零机器依赖，跨平台。
    """
    # 连续段：CJK汉字 + CJK标点 + 全角符号 + ASCII可见 + 换行
    SEGMENT_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef\u0020-\u007e\r\n]+")
    # 书签 _Toc123456
    BOOKMARK_RE = re.compile(r"_Toc\d+")
    # 域代码行：行首关键字 + 空白或行尾（$ 兜底单独成行的关键字残片）
    # 含文档属性/变量/日期域：DOCPROPERTY/DOCVARIABLE/PRINTDATE/SAVEDATE/CREATEDATE/MODDATE
    FIELD_RE = re.compile(
        r"^(TOC|HYPERLINK|PAGEREF|MERGEFIELD|EMBED|SYMBOL|INCLUDEPICTURE|"
        r"INCLUDETEXT|NOTEREF|STYLEREF|AUTOTEXT|BARCODE|REF|SET|ASK|XE|TA|"
        r"TC|RD|EQ|SEQ|LINK|IMPORT|PRIVATE|DOCPROPERTY|DOCVARIABLE|"
        r"PRINTDATE|SAVEDATE|CREATEDATE|MODDATE)(\s|$)"
    )
    # 域代码开关行：行首 \字母（如 \o \h \z \u \* \#）
    SWITCH_RE = re.compile(r"^\\[a-zA-Z*#]")

    with open(file_path, "rb") as f:
        raw = f.read()

    decoded = raw.decode("utf-16-le", errors="ignore")
    segments = SEGMENT_RE.findall(decoded)

    parts = []
    for seg in segments:
        if len(seg) <= 1:
            continue
        for line in seg.split("\n"):
            line = line.strip()
            if not line:
                continue
            # 去书签 _Toc\d+
            line = BOOKMARK_RE.sub("", line).strip()
            if not line:
                continue
            # 过滤域代码行
            if FIELD_RE.match(line):
                continue
            # 过滤开关行
            if SWITCH_RE.match(line):
                continue
            parts.append(line)

    text = "\n".join(parts)

    if len(text) < 20:
        logger.warning(f".doc 有效文本不足 20 字符，跳过: {file_path} (len={len(text)})")
        return None

    return text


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
