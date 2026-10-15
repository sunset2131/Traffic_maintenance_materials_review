"""Human-readable XLSX export for persisted review reports."""
from __future__ import annotations

from copy import copy
from io import BytesIO
from typing import Any

from .report_export import (
    ReportExportLimitError,
    attr_or_item,
    deductions_text,
    field_evidence_text,
    format_datetime,
    get_rectification_items,
    list_text,
    optional_number,
    pass_text,
    plain_text,
    priority_text,
    review_type_text,
    safe_excel_text,
    status_text,
)


EXCEL_MAX_ROWS = 1_048_576
EXCEL_MAX_COLUMNS = 16_384


def build_review_xlsx(run: Any, report: dict[str, Any]) -> bytes:
    """Build a four-sheet XLSX report without making external calls."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise RuntimeError("openpyxl is required to generate XLSX reports") from exc

    if not isinstance(report, dict):
        raise ValueError("审核记录 JSON 格式异常")

    check_results = [item for item in (report.get("check_results") or []) if isinstance(item, dict)]
    rectification_items = get_rectification_items(report)
    coverage = report.get("coverage") if isinstance(report.get("coverage"), dict) else {}
    _check_capacity(len(check_results) + 1, 10)
    _check_capacity(len(rectification_items) + 1, 6)
    _check_capacity(len(coverage) + 4, 6)

    workbook = Workbook()
    overview = workbook.active
    overview.title = "审核概览"
    details = workbook.create_sheet("检查项明细")
    rectification = workbook.create_sheet("整改清单")
    coverage_sheet = workbook.create_sheet("材料覆盖率")

    palette = {
        "title": PatternFill("solid", fgColor="0F766E"),
        "header": PatternFill("solid", fgColor="D9F0EC"),
        "label": PatternFill("solid", fgColor="F1F5F9"),
        "passed": PatternFill("solid", fgColor="DCFCE7"),
        "failed": PatternFill("solid", fgColor="FEE2E2"),
        "warning": PatternFill("solid", fgColor="FEF3C7"),
    }
    border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )
    title_font = Font(name="Microsoft YaHei", size=14, bold=True, color="FFFFFF")
    header_font = Font(name="Microsoft YaHei", size=10, bold=True, color="0F172A")
    body_font = Font(name="Microsoft YaHei", size=10, color="172033")

    _build_overview(overview, run, report, palette, border, title_font, header_font, body_font)
    _build_details(details, report, check_results, palette, border, header_font, body_font)
    _build_rectification(rectification, rectification_items, palette, border, header_font, body_font)
    _build_coverage(coverage_sheet, report, coverage, palette, border, header_font, body_font)

    for sheet in workbook.worksheets:
        sheet.sheet_view.showGridLines = False
        for row in sheet.iter_rows():
            for cell in row:
                cell.border = border
                alignment = copy(cell.alignment)
                alignment.vertical = alignment.vertical or "top"
                alignment.wrap_text = True
                cell.alignment = alignment
        _set_fixed_widths(sheet, get_column_letter)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _build_overview(sheet, run, report, palette, border, title_font, header_font, body_font) -> None:
    sheet.merge_cells("A1:B1")
    sheet["A1"] = safe_excel_text("交维材料 AI 审核报告")
    sheet["A1"].font = title_font
    sheet["A1"].fill = palette["title"]
    title_alignment = copy(sheet["A1"].alignment)
    title_alignment.horizontal = "center"
    title_alignment.vertical = "center"
    sheet["A1"].alignment = title_alignment
    sheet.row_dimensions[1].height = 26

    sheet.append([])
    sheet.append([safe_excel_text("指标"), safe_excel_text("内容")])
    summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    coverage_found = _number_or_default(summary.get("coverage_found"), 0)
    coverage_total = _number_or_default(summary.get("coverage_total"), 0)
    rows = [
        ("系统名称", report.get("system_name") or attr_or_item(run, "system_name", "未知系统")),
        ("业务域 / 类型", f"{report.get('domain') or attr_or_item(run, 'domain', '未知')} / {report.get('system_type') or ('OS纳管' if getattr(run, 'review_domain', None) == 'S-OS' else '应用系统')}"),
        ("审核轮次", attr_or_item(run, "run_no", "-")),
        ("审核 ID", attr_or_item(run, "id", "-")),
        ("审核类型", review_type_text(attr_or_item(run, "review_type"))),
        ("审核时间", format_datetime(attr_or_item(run, "created_at"))),
        ("审核状态", status_text(attr_or_item(run, "status"))),
        ("总项数", _number_or_default(summary.get("total"), 0)),
        ("通过数", _number_or_default(summary.get("passed"), 0)),
        ("未通过数", _number_or_default(summary.get("failed"), 0)),
        ("通过率", _number_or_default(summary.get("pass_rate"), 0)),
        ("平均分", optional_number(summary.get("average_score"))),
        ("最低分", optional_number(summary.get("min_score"))),
        ("最高分", optional_number(summary.get("max_score"))),
        ("材料覆盖率", _number_or_default(summary.get("coverage_rate"), 0)),
        ("覆盖项", f"{coverage_found:g} / {coverage_total:g}"),
    ]
    for label, value in rows:
        sheet.append([safe_excel_text(label), value if isinstance(value, (int, float)) and not isinstance(value, bool) else safe_excel_text(value)])
    for cell in sheet[3]:
        cell.fill = palette["header"]
        cell.font = header_font
    for row in sheet.iter_rows(min_row=4, max_col=1):
        row[0].fill = palette["label"]
        row[0].font = body_font
    for row in sheet.iter_rows(min_row=4, max_col=2):
        for cell in row:
            cell.font = body_font
    sheet["B14"].number_format = "0.0%"
    sheet["B18"].number_format = "0.0%"
    sheet.freeze_panes = "A4"


def _build_details(sheet, report, items, palette, border, header_font, body_font) -> None:
    headers = ["检查项", "得分", "通过阈值", "是否通过", "评分等级", "评分原因", "缺失字段", "扣分项", "整改建议", "字段与证据摘要"]
    sheet.append([safe_excel_text(item) for item in headers])
    summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    default_threshold = _number_or_default(summary.get("threshold"), 80)
    for item in items:
        passed = item.get("pass", item.get("passed"))
        threshold = optional_number(item.get("pass_threshold"))
        if threshold is None:
            threshold = default_threshold
        row = [
            safe_excel_text(item.get("item_name"),),
            optional_number(item.get("score")),
            threshold,
            safe_excel_text(pass_text(passed)),
            safe_excel_text(plain_text(item.get("score_level"), "未知")),
            safe_excel_text(item.get("reason")),
            safe_excel_text(list_text(item.get("missing_fields"))),
            safe_excel_text(deductions_text(item.get("deductions"))),
            safe_excel_text(list_text(item.get("suggestions"))),
            safe_excel_text(field_evidence_text(item.get("fields"))),
        ]
        sheet.append(row)
        status_cell = sheet.cell(sheet.max_row, 4)
        status_cell.fill = palette["passed"] if passed is True else palette["failed"] if passed is False else palette["warning"]
    if not items:
        sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(headers))
        sheet.cell(2, 1).value = safe_excel_text("暂无检查项")
    _style_header(sheet, header_font, palette["header"])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:J{max(sheet.max_row, 1)}"
    for row in sheet.iter_rows():
        for cell in row:
            cell.font = body_font if cell.row > 1 else header_font


def _build_rectification(sheet, items, palette, border, header_font, body_font) -> None:
    headers = ["优先级", "检查项", "得分", "缺失字段", "问题原因", "整改建议"]
    sheet.append([safe_excel_text(item) for item in headers])
    for item in items:
        sheet.append([
            safe_excel_text(priority_text(item.get("priority"))),
            safe_excel_text(item.get("item_name")),
            optional_number(item.get("score")),
            safe_excel_text(list_text(item.get("missing_fields"))),
            safe_excel_text(item.get("reason")),
            safe_excel_text(list_text(item.get("suggestions"))),
        ])
        priority_cell = sheet.cell(sheet.max_row, 1)
        priority_cell.fill = palette["failed"] if item.get("priority") == "high" else palette["warning"]
    if not items:
        sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(headers))
        sheet.cell(2, 1).value = safe_excel_text("暂无整改项")
    _style_header(sheet, header_font, palette["header"])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:F{max(sheet.max_row, 1)}"
    for row in sheet.iter_rows():
        for cell in row:
            cell.font = body_font if cell.row > 1 else header_font


def _build_coverage(sheet, report, coverage, palette, border, header_font, body_font) -> None:
    summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    sheet.append([
        safe_excel_text("覆盖总数"),
        _number_or_default(summary.get("coverage_total"), len(coverage)),
        safe_excel_text("已覆盖"),
        _number_or_default(
            summary.get("coverage_found"),
            sum(1 for value in coverage.values() if value is True),
        ),
        safe_excel_text("覆盖率"),
        optional_number(summary.get("coverage_rate")) or 0,
    ])
    sheet.append([])
    sheet.append([safe_excel_text("材料类型"), safe_excel_text("是否发现")])
    for name, found in coverage.items():
        sheet.append([safe_excel_text(name), safe_excel_text("是" if found is True else "否")])
    if not coverage:
        sheet.merge_cells("A4:B4")
        sheet["A4"] = safe_excel_text("暂无材料覆盖数据")
    for cell in sheet[1]:
        cell.fill = palette["label"]
        cell.font = header_font
    _style_header(sheet, header_font, palette["header"], row=3)
    sheet["F1"].number_format = "0.0%"
    sheet.freeze_panes = "A4"
    sheet.auto_filter.ref = f"A3:B{max(sheet.max_row, 3)}"
    for row in sheet.iter_rows():
        for cell in row:
            if cell.row not in {1, 3}:
                cell.font = body_font


def _style_header(sheet, header_font, fill, row=1) -> None:
    for cell in sheet[row]:
        cell.fill = fill
        cell.font = header_font


def _set_fixed_widths(sheet, get_column_letter) -> None:
    widths = {
        "审核概览": {"A": 22, "B": 34},
        "检查项明细": {"A": 24, "B": 11, "C": 12, "D": 12, "E": 14, "F": 34, "G": 28, "H": 34, "I": 34, "J": 56},
        "整改清单": {"A": 14, "B": 24, "C": 11, "D": 30, "E": 40, "F": 40},
        "材料覆盖率": {"A": 30, "B": 14, "C": 14, "D": 14, "E": 14, "F": 14},
    }
    for column, width in widths.get(sheet.title, {}).items():
        sheet.column_dimensions[column].width = width
    for column_index in range(1, sheet.max_column + 1):
        letter = get_column_letter(column_index)
        sheet.column_dimensions[letter].width = min(sheet.column_dimensions[letter].width or 12, 80)


def _check_capacity(rows: int, columns: int) -> None:
    if rows > EXCEL_MAX_ROWS or columns > EXCEL_MAX_COLUMNS:
        raise ReportExportLimitError("报告数据超过 XLSX 导出限制")


def _number_or_default(value: Any, default: int | float) -> int | float:
    number = optional_number(value)
    return default if number is None else number
