"""Human-readable exports of saved extraction and monitor snapshots."""
from __future__ import annotations

import json
import re
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from services.report_export import ReportExportLimitError

MAX_ROWS = 1_048_576
MAX_COLUMNS = 16_384
MAX_CELL_TEXT = 32_767
ROW_HEIGHT = 24
CATEGORY_NAMES = {
    "host": "主机", "disk": "磁盘", "database": "数据库",
    "middleware_business": "中间件业务", "interface": "接口", "container": "容器",
}


def build_monitor_xlsx(payload: dict[str, Any], system_name: str) -> bytes:
    workbook = Workbook()
    overview = workbook.active
    overview.title = "导出概览"
    _append(overview, ["系统名称", system_name])
    _style(overview, 2)
    headers = [
        "IP列表", "监控服务名称", "适用范围", "检测命令（Bash）", "检测命令（PowerShell）",
        "检测间隔（分钟）", "告警级别", "预计业务影响", "目标",
    ]
    for category in payload.get("categories", []):
        key = category.get("key")
        sheet = workbook.create_sheet(_sheet_title(CATEGORY_NAMES.get(key, key or "监控")))
        _append(sheet, headers)
        for item in category.get("items", []):
            commands = item.get("commands", {})
            bash = commands.get("bash", {})
            powershell = commands.get("powershell", {})
            target = item.get("target", {})
            interval = item.get("check_interval_seconds")
            _append(sheet, [
                "\n".join(item.get("ip_list", [])), item.get("monitor_service_name"),
                bash.get("execution_label") or powershell.get("execution_label"),
                bash.get("command"), powershell.get("command"),
                interval / 60 if isinstance(interval, (int, float)) else None,
                item.get("alarm_level"), item.get("expected_business_impact"),
                _json_text(target),
            ])
        _style(sheet, len(headers), header=True)
        for column in ("D", "E", "H", "I"):
            sheet.column_dimensions[column].width = 56
    return _save(workbook)


def build_extractions_xlsx(payload: dict[str, Any], system_name: str) -> bytes:
    workbook = Workbook()
    overview = workbook.active
    overview.title = "导出概览"
    _append(overview, ["系统名称", system_name])
    used_titles = {overview.title}
    for workbook_key, entry in payload.get("workbooks", {}).items():
        summary = entry.get("summary") or {}
        if summary.get("text"):
            _append(overview, ["系统资产概述", summary["text"]])
        for source_sheet in entry.get("sheets", []):
            original_headers = source_sheet.get("headers", [])
            headers = original_headers
            row_count = len(source_sheet.get("rows", [])) + 1
            _check_capacity(row_count, len(headers))
            title = _unique_title(f"{_workbook_label(workbook_key)}_{source_sheet.get('name') or 'Sheet'}", used_titles)
            sheet = workbook.create_sheet(title)
            _append(sheet, headers)
            for record in source_sheet.get("rows", []):
                values = record.get("values", [])
                if len(values) > len(original_headers):
                    raise ValueError("快照行数据长度超过表头，无法无损导出")
                _append(sheet, values)
            _style(sheet, len(headers), header=True)
    if len(workbook.worksheets) == 1 and overview.max_row == 1:
        _append(overview, ["提取内容", "暂无可导出的提取内容"])
    _style(overview, 2)
    overview.column_dimensions["B"].width = 64
    return _save(workbook)


def _append(sheet, values):
    safe_values = [_excel_value(value) for value in values]
    sheet.append(safe_values)
    _check_capacity(sheet.max_row, len(values))
    for column_index, safe_value in enumerate(safe_values, 1):
        cell = sheet.cell(sheet.max_row, column_index)
        if isinstance(safe_value, str):
            cell.data_type = "s"


def _excel_value(value):
    if isinstance(value, dict):
        return _force_text(_json_text(value))
    if isinstance(value, str):
        return _force_text(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _force_text(str(value))


def _force_text(value):
    text = str(value)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    if len(text) > MAX_CELL_TEXT:
        raise ReportExportLimitError("XLSX_EXPORT_LIMIT_EXCEEDED: 单元格文本超过 Excel 限制")
    return text


def _json_text(value):
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _style(sheet, columns, header=False, header_row=1):
    sheet.freeze_panes = f"A{header_row + 1}" if header else "A1"
    sheet.sheet_view.showGridLines = False
    if header:
        for cell in sheet[header_row]:
            cell.font = Font(name="Microsoft YaHei", size=10, bold=True, color="172033")
            cell.fill = PatternFill("solid", fgColor="DCEBFA")
    border_side = Side(style="thin", color="CBD5E1")
    border = Border(left=border_side, right=border_side, top=border_side, bottom=border_side)
    sheet.sheet_format.defaultRowHeight = ROW_HEIGHT
    for row in sheet.iter_rows(max_col=columns):
        sheet.row_dimensions[row[0].row].height = ROW_HEIGHT
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = border
    if header:
        sheet.auto_filter.ref = f"A{header_row}:{get_column_letter(columns)}{sheet.max_row}"
    for index in range(1, columns + 1):
        sheet.column_dimensions[get_column_letter(index)].width = min(56, 22 if index <= 8 else 36)


def _sheet_title(value):
    title = re.sub(r"[\\/*?:\[\]]", "_", str(value or "Sheet")).strip("'") or "Sheet"
    return title[:31]


def _unique_title(value, used):
    base = _sheet_title(value)
    title, sequence = base, 2
    while title.casefold() in {item.casefold() for item in used}:
        suffix = f"_{sequence}"
        title = base[:31 - len(suffix)] + suffix
        sequence += 1
    used.add(title)
    return title


def _workbook_label(value):
    return {
        "assets": "资产", "interfaces": "接口", "k8s": "容器K8S",
        "devices": "设备", "accounts": "账号",
    }.get(value, str(value))


def _check_capacity(rows, columns):
    if rows > MAX_ROWS or columns > MAX_COLUMNS:
        raise ReportExportLimitError("XLSX_EXPORT_LIMIT_EXCEEDED: 数据超过 Excel 工作表行列限制")


def _save(workbook):
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
