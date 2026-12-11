"""
ZIP 解压与临时文件过滤
"""
import io
import json
import logging
import os
import shutil
import tempfile
import zipfile
from datetime import datetime
from io import BytesIO
from contextvars import ContextVar
from pathlib import PurePosixPath

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter

from config import IGNORE_FILE_PREFIXES, IGNORE_FILE_NAMES, IGNORE_FILE_SUFFIXES, ZIP_FILENAME_ENCODING, setting, settings_scope
from services.material_workbooks import account_filename, account_header, password_header
from services.asset_common import scrub

logger = logging.getLogger(__name__)
ZIP_METADATA_FILE = ".review_zip_metadata.json"
OS_ACCOUNT_WORKBOOK = "11.1 主机账号清单.xlsx"
material_workspace = ContextVar("material_workspace", default=None)


ACCOUNT_HEADERS = {"序号", "ip", "用户名", "路径目录", "环境变量", "用途", "备注"}
LEGACY_ACCOUNT_HEADERS = ACCOUNT_HEADERS | {
    "主机名", "账号类型", "责任合作方联系人", "责任合作方联系方式", "os维护组", "移动负责人", "移动负责人联系方式",
}
LEGACY_ACCOUNT_ALIASES = {
    "主机ip": "ip", "用途说明": "用途", "外包联系人": "责任合作方联系人", "外包联系人电话": "责任合作方联系方式",
    "os维保组": "os维护组", "移动负责人电话": "移动负责人联系方式",
}


def _account_layout(sheet, current):
    """Validate the entire sheet before copying any data from its allowed columns."""
    layout = None
    has_content = False
    for number, row in enumerate(sheet.iter_rows(), 1):
        if not any(cell.value is not None for cell in row):
            continue
        has_content = True
        labels = [(i, account_header(cell.value)) for i, cell in enumerate(row) if isinstance(cell.value, str)]
        names = {name for _, name in labels}
        if layout is not None:
            # A second table could place passwords in a previously safe column.
            if "用户名" in names or any(i in layout[1] and password_header(name) for i, name in labels):
                raise ValueError("Ambiguous OS account workbook layout")
            continue
        has_password = any(password_header(name) for name in names)
        if "用户名" not in names:
            if current or has_password:
                raise ValueError("Invalid OS account workbook headers")
            continue
        if current:
            allowed = [(i, name) for i, name in labels if name in ACCOUNT_HEADERS]
            if number != 1 or {name for _, name in allowed} != ACCOUNT_HEADERS:
                raise ValueError("Invalid OS account workbook headers")
        else:
            normalized = [(i, LEGACY_ACCOUNT_ALIASES.get(name, name)) for i, name in labels]
            allowed = [(i, name) for i, name in normalized if name in LEGACY_ACCOUNT_HEADERS]
            if len(allowed) < 2 and not has_password:
                raise ValueError("Invalid OS account workbook headers")
        if len({name for _, name in allowed}) != len(allowed):
            raise ValueError("Duplicate OS account workbook headers")
        layout = (number, [i for i, _ in allowed])
    if layout is None and (current or has_content):
        raise ValueError("Missing OS account workbook headers")
    return layout


def _copy_account_sheet(safe, sheet, header_row, columns):
    target = safe.create_sheet(sheet.title)
    # Give the PDF converter room for an address or username next to other values.
    for column in range(1, len(columns) + 1):
        target.column_dimensions[get_column_letter(column)].width = 22
    target.sheet_properties.pageSetUpPr.fitToPage = True
    target.page_setup.fitToWidth = 1
    target.page_setup.fitToHeight = 0
    target.page_setup.orientation = "landscape"
    wrap = Alignment(wrap_text=True)
    for _ in range(header_row - 1):
        target.append([])  # Keep original row numbers without copying preamble text.
    for row in sheet.iter_rows(min_row=header_row):
        values = []
        for index in columns:
            original = row[index]
            value = None if original.data_type == "f" else scrub(original.value)
            if isinstance(value, str):
                cell = WriteOnlyCell(target, value=value)
                cell.data_type = "s"
                cell.alignment = wrap
                value = cell
            values.append(value)
        target.append(values)


def sanitize_os_account_workbook_bytes(content: bytes, *, current=False) -> bytes:
    with zipfile.ZipFile(BytesIO(content)) as package:
        entries = package.infolist()
        if len(entries) > 5000 or any(entry.file_size > 30 * 1024 * 1024 for entry in entries) or sum(entry.file_size for entry in entries) > 100 * 1024 * 1024:
            raise ValueError("OS account workbook exceeds parsing limits")
    workbook = load_workbook(BytesIO(content), read_only=False, data_only=False, keep_links=False)
    try:
        if len(workbook.worksheets) > 40 or sum(sheet.max_row * sheet.max_column for sheet in workbook) > 500000:
            raise ValueError("OS account workbook exceeds cell limits")
        sheets = [workbook["后台账号"]] if current else workbook.worksheets
        layouts = [(sheet, layout) for sheet in sheets if (layout := _account_layout(sheet, current))]
        if not layouts:
            raise ValueError("Empty OS account workbook")
        safe = Workbook(write_only=True)
        for sheet, layout in layouts:
            _copy_account_sheet(safe, sheet, *layout)
        sanitized = BytesIO()
        safe.save(sanitized)
        return sanitized.getvalue()
    finally:
        workbook.close()


def sanitize_os_account_workbooks(extract_dir: str) -> None:
    """Remove OS account password columns before material indexing or AI review."""
    for root, _dirs, files in os.walk(extract_dir):
        for filename in files:
            if not account_filename(filename):
                continue
            path = os.path.join(root, filename)
            try:
                with open(path, "rb") as source:
                    sanitized = sanitize_os_account_workbook_bytes(source.read(), current="系统后台账号" in filename)
                with open(path, "wb") as target:
                    target.write(sanitized)
            except Exception:
                logger.warning("OS 账号清单密码列脱敏失败，已从审核材料索引排除: %s", filename)
                os.remove(path)


def is_legacy_office_file(filename: str) -> bool:
    # Windows strips trailing spaces and dots when it writes the extracted file.
    basename = PurePosixPath(filename.replace("\\", "/")).name.rstrip(" .")
    return PurePosixPath(basename).suffix.lower() in {".doc", ".xls"}


def _should_ignore(filename: str) -> bool:
    """
    判断文件是否应被过滤。

    过滤规则：
    - 文件名以指定前缀开头（如 ~$、.）
    - 文件名以指定后缀结尾（如 .tmp）
    - 文件名在系统文件黑名单中（如 Thumbs.db、.DS_Store）
    """
    basename = os.path.basename(filename)
    lower_basename = basename.lower()

    for prefix in IGNORE_FILE_PREFIXES:
        if basename.startswith(prefix):
            return True

    for suffix in IGNORE_FILE_SUFFIXES:
        if lower_basename.endswith(suffix.lower()):
            return True

    if basename in IGNORE_FILE_NAMES:
        return True

    return False


def _fix_filename(member: zipfile.ZipInfo) -> str:
    """
    修复 ZIP 文件名编码问题。

    ZIP 标准默认以 CP437 编码文件名，但中文 Windows 创建的 ZIP
    实际以 GBK 存储。通过反转编码过程恢复正确的中文文件名。

    如果 ZIP 的 UTF-8 标志位已设（bit 11），则直接返回原始文件名。
    """
    # UTF-8 标志位（bit 11），文件名本身就是正确的
    if member.flag_bits & 0x800:
        return member.filename

    # 尝试 CP437 → 目标编码 的反转
    try:
        return member.filename.encode("cp437").decode(setting("ZIP_FILENAME_ENCODING", ZIP_FILENAME_ENCODING))
    except (UnicodeDecodeError, UnicodeEncodeError, LookupError):
        # 恢复失败，返回原始文件名
        logger.debug(f"文件名编码恢复失败，使用原始名称: {member.filename}")
        return member.filename


@settings_scope()
def extract_and_filter(zip_bytes: bytes) -> str:
    """
    解压 ZIP 文件到临时目录，并过滤临时文件和系统文件。

    流程：
    1. 创建临时目录
    2. 逐文件修复编码后解压（避免中文乱码）
    3. 遍历删除应过滤的文件和空目录

    Args:
        zip_bytes: ZIP 文件的原始字节内容

    Returns:
        解压后的根目录路径（临时目录）
    """
    from services.review_observability import progress
    progress("extracting")
    extract_dir = tempfile.mkdtemp(prefix="review_", dir=material_workspace.get())
    logger.info(f"临时解压目录: {extract_dir}")

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        members = zf.infolist()
        if len(members) > 5000 or any(member.file_size > 100 * 1024 * 1024 for member in members) or sum(member.file_size for member in members) > 500 * 1024 * 1024:
            raise ValueError("压缩包解压数据超过限制")
        extracted = 0
        skipped = 0
        zip_metadata = {}

        for member in members:
            # 修复中文文件名编码
            filename = _fix_filename(member)

            # 过滤临时文件和系统文件
            if _should_ignore(filename.replace("\\", "/")) or (not member.is_dir() and is_legacy_office_file(filename)):
                logger.info(f"已过滤: {filename}")
                skipped += 1
                continue

            # 构建目标路径
            target_path = os.path.join(extract_dir, filename)
            if os.path.commonpath([os.path.abspath(extract_dir), os.path.abspath(target_path)]) != os.path.abspath(extract_dir):
                raise ValueError("压缩包包含越界路径")

            if member.is_dir():
                os.makedirs(target_path, exist_ok=True)
            else:
                # 确保父目录存在
                os.makedirs(os.path.dirname(target_path), exist_ok=True)
                # 写入文件内容
                with zf.open(member) as source, open(target_path, "wb") as target:
                    shutil.copyfileobj(source, target)
                zip_metadata[filename.replace("\\", "/")] = {
                    "modified_at": _zip_datetime(member),
                }
                extracted += 1

        _write_zip_metadata(extract_dir, zip_metadata)

    logger.info(f"解压完成: 提取 {extracted} 个文件, 过滤 {skipped} 个")

    # 清理空目录
    for root, dirs, files in os.walk(extract_dir, topdown=False):
        for name in dirs:
            dirpath = os.path.join(root, name)
            try:
                if not os.listdir(dirpath):
                    shutil.rmtree(dirpath)
                    logger.debug(f"已清理空目录: {dirpath}")
            except OSError:
                pass

    return extract_dir


def _zip_datetime(member: zipfile.ZipInfo) -> str | None:
    try:
        dt = datetime(*member.date_time)
    except (TypeError, ValueError):
        return None
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _write_zip_metadata(extract_dir: str, metadata: dict) -> None:
    if not metadata:
        return
    path = os.path.join(extract_dir, ZIP_METADATA_FILE)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, ensure_ascii=False, separators=(",", ":"))
    except OSError as e:
        logger.warning("ZIP 元数据写入失败: %s", e)
