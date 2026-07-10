"""
PDF report generation for review runs.

The module keeps report generation deterministic: it formats the stored
merged_report_json without making any AI calls.
"""
from __future__ import annotations

from datetime import UTC, datetime
from html import escape
from io import BytesIO
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


PASS_THRESHOLD = 80
LOCAL_TZ = ZoneInfo("Asia/Shanghai")
FONT_CANDIDATES = [
    Path(r"C:\Windows\Fonts\simhei.ttf"),
    Path(r"C:\Windows\Fonts\NotoSansSC-VF.ttf"),
    Path(r"C:\Windows\Fonts\msyh.ttc"),
    Path(r"C:\Windows\Fonts\simsun.ttc"),
]
PDF_CELL_LIMIT = 320
PDF_FIELD_VALUE_LIMIT = 180
PDF_FIELD_EVIDENCE_LIMIT = 160


def build_review_pdf(run: Any, merged_report: dict) -> bytes:
    """Build a PDF report from a ReviewRun-like object and merged report dict."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import (
            KeepTogether,
            LongTable,
            PageBreak,
            Paragraph,
            SimpleDocTemplate,
            Spacer,
            Table,
            TableStyle,
        )
    except ImportError as exc:
        raise RuntimeError("reportlab is required to generate PDF reports") from exc

    font_name = _register_chinese_font()
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=_text(merged_report.get("system_name"), "交维材料审核报告"),
    )

    base_styles = getSampleStyleSheet()
    styles = {
        "title": ParagraphStyle(
            "ReportTitle",
            parent=base_styles["Title"],
            fontName=font_name,
            fontSize=20,
            leading=28,
            alignment=TA_CENTER,
            spaceAfter=12,
        ),
        "h1": ParagraphStyle(
            "SectionTitle",
            parent=base_styles["Heading1"],
            fontName=font_name,
            fontSize=14,
            leading=20,
            spaceBefore=10,
            spaceAfter=8,
        ),
        "h2": ParagraphStyle(
            "SubSectionTitle",
            parent=base_styles["Heading2"],
            fontName=font_name,
            fontSize=11,
            leading=16,
            spaceBefore=6,
            spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "Body",
            parent=base_styles["BodyText"],
            fontName=font_name,
            fontSize=9,
            leading=14,
            wordWrap="CJK",
        ),
        "small": ParagraphStyle(
            "Small",
            parent=base_styles["BodyText"],
            fontName=font_name,
            fontSize=8,
            leading=12,
            wordWrap="CJK",
        ),
    }

    story = []
    story.append(_paragraph("交维材料 AI 审核报告", styles["title"]))
    story.extend(_summary_section(run, merged_report, styles, LongTable, TableStyle, colors, Spacer))
    story.extend(_rectification_section(merged_report, styles, KeepTogether, LongTable, TableStyle, colors, Spacer))
    story.append(PageBreak())
    story.extend(_check_detail_section(merged_report, styles, KeepTogether, LongTable, TableStyle, colors, Spacer))
    story.extend(_coverage_section(merged_report, styles, LongTable, TableStyle, colors))

    doc.build(story, onFirstPage=_footer(font_name), onLaterPages=_footer(font_name))
    return buffer.getvalue()


def _summary_section(run, report, styles, LongTable, TableStyle, colors, Spacer) -> list:
    summary = report.get("summary") or {}
    rows = [
        ["系统名称", report.get("system_name"), "域类型", report.get("domain")],
        ["审核记录", f"第 {_attr(run, 'run_no', '-')} 次", "审核类型", _review_type_text(_attr(run, "review_type", ""))],
        ["审核时间", _format_datetime(_attr(run, "created_at", None)), "审核状态", _status_text(_attr(run, "status", ""))],
        ["总项数", summary.get("total", 0), "通过/未通过", f"{summary.get('passed', 0)} / {summary.get('failed', 0)}"],
        ["平均分", _format_score(summary.get("average_score")), "通过阈值", summary.get("threshold", PASS_THRESHOLD)],
        ["材料覆盖率", _format_percent(summary.get("coverage_rate")), "覆盖项", f"{summary.get('coverage_found', 0)} / {summary.get('coverage_total', 0)}"],
    ]
    story = [_paragraph("报告摘要", styles["h1"])]
    story.append(_table(rows, LongTable, TableStyle, colors, col_widths=[70, 150, 70, 150], styles=styles))
    story.append(Spacer(1, 8))
    return story


def _rectification_section(report, styles, KeepTogether, LongTable, TableStyle, colors, Spacer) -> list:
    items = _rectification_items(report)
    check_items_by_name = {
        _text(item.get("item_name"), "未命名检查项"): item
        for item in report.get("check_results") or []
        if isinstance(item, dict)
    }
    story = [_paragraph("整改项清单", styles["h1"])]
    if not items:
        story.append(_paragraph("当前报告暂无整改项。", styles["body"]))
        story.append(Spacer(1, 8))
        return story

    for index, item in enumerate(items, start=1):
        item_name = _text(item.get("item_name"), "未命名检查项")
        check_item = check_items_by_name.get(item_name) or item
        title = f"{index}. {item_name} - {_priority_text(item.get('priority'))} - 评分 {_format_score(item.get('score'))}"
        block = [
            _paragraph(title, styles["h2"]),
            _table(
                [
                    ["材料时间", _time_text(check_item.get("time"))],
                    ["缺失字段", _join_list(item.get("missing_fields"))],
                    ["整改建议", _join_list(item.get("suggestions"))],
                    ["扣分原因", _deductions_text(item.get("deductions"))],
                    ["审核说明", _short_text(item.get("reason"), PDF_CELL_LIMIT)],
                ],
                LongTable,
                TableStyle,
                colors,
                col_widths=[70, 370],
                styles=styles,
            ),
            Spacer(1, 6),
        ]
        field_table = _field_time_table(check_item, LongTable, TableStyle, colors, styles)
        if field_table is not None:
            block.extend([
                _paragraph("单项字段表", styles["h2"]),
                field_table,
                Spacer(1, 6),
            ])
            story.extend(block)
        else:
            story.append(KeepTogether(block))
    return story


def _check_detail_section(report, styles, KeepTogether, LongTable, TableStyle, colors, Spacer) -> list:
    results = report.get("check_results") or []
    story = [_paragraph("报告详情", styles["h1"])]
    if not results:
        story.append(_paragraph("暂无检查项详情。", styles["body"]))
        return story

    for index, item in enumerate(results, start=1):
        score_detail = item.get("score_detail") or {}
        title = (
            f"{index}. {_text(item.get('item_name'), '未命名检查项')} - "
            f"{_pass_text(item.get('pass', item.get('passed')))} - "
            f"评分 {_format_score(item.get('score'))}"
        )
        detail_rows = [
            ["评分明细", _score_detail_text(score_detail)],
            ["材料时间", _time_text(item.get("time"))],
            ["候选时间", _time_candidates_text(item.get("time_candidates"))],
            ["AI补充判断", _time_ai_review_text(item.get("time_ai_review"))],
            ["缺失字段", _join_list(item.get("missing_fields"))],
            ["整改建议", _join_list(item.get("suggestions"))],
            ["扣分原因", _deductions_text(item.get("deductions"))],
            ["审核说明", _short_text(item.get("reason"), PDF_CELL_LIMIT)],
        ]
        block = [
            _paragraph(title, styles["h2"]),
            _table(detail_rows, LongTable, TableStyle, colors, col_widths=[70, 370], styles=styles),
            Spacer(1, 6),
        ]
        field_table = _field_time_table(item, LongTable, TableStyle, colors, styles)
        if field_table is not None:
            block.extend([
                _paragraph("单项字段表", styles["h2"]),
                field_table,
                Spacer(1, 6),
            ])
            story.extend(block)
        else:
            story.append(KeepTogether(block))
    return story


def _coverage_section(report, styles, LongTable, TableStyle, colors) -> list:
    coverage = report.get("coverage") or {}
    story = [_paragraph("材料覆盖情况", styles["h1"])]
    if not coverage:
        story.append(_paragraph("暂无材料覆盖数据。", styles["body"]))
        return story

    rows = [["材料类别", "是否存在"]]
    rows.extend([[name, "是" if found else "否"] for name, found in coverage.items()])
    story.append(_table(rows, LongTable, TableStyle, colors, col_widths=[300, 80], styles=styles, has_header=True))
    return story


def _table(rows, LongTable, TableStyle, colors, col_widths, styles, has_header: bool = False):
    data = [
        [_paragraph(cell, styles["small"]) for cell in row]
        for row in rows
    ]
    table = LongTable(data, colWidths=col_widths, hAlign="LEFT", repeatRows=1 if has_header else 0)
    commands = [
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    if has_header:
        commands.extend([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F9")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
        ])
    else:
        commands.append(("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F8FAFC")))
    table.setStyle(TableStyle(commands))
    return table


def _field_time_table(item: dict, LongTable, TableStyle, colors, styles):
    fields = item.get("fields") if isinstance(item, dict) else None
    if not isinstance(fields, dict) or not fields:
        return None

    rows = [["字段", "状态", "值", "来源", "时间", "时间来源", "时间类型", "时间证据"]]
    for field_name, raw_entry in fields.items():
        entry = raw_entry if isinstance(raw_entry, dict) else {"found": bool(raw_entry), "value": raw_entry}
        time_info = _pick_time_entry(entry)
        rows.append([
            _short_text(field_name, 48, "未命名字段"),
            "已发现" if entry.get("found") is True else "未发现",
            _short_text(entry.get("value"), PDF_FIELD_VALUE_LIMIT, "-"),
            _short_text(entry.get("source"), 80, "-"),
            _text(time_info.get("value") if isinstance(time_info, dict) else None, "-"),
            _text(time_info.get("source") if isinstance(time_info, dict) else None, "-"),
            _text(time_info.get("kind") if isinstance(time_info, dict) else None, "-"),
            _short_text(time_info.get("evidence") if isinstance(time_info, dict) else None, PDF_FIELD_EVIDENCE_LIMIT, "-"),
        ])

    return _table(
        rows,
        LongTable,
        TableStyle,
        colors,
        col_widths=[58, 38, 82, 58, 70, 46, 46, 82],
        styles=styles,
        has_header=True,
    )


def _pick_time_entry(value) -> dict | None:
    if not isinstance(value, dict):
        return None
    time_info = value.get("time")
    if isinstance(time_info, dict) and time_info.get("value"):
        return time_info
    file_time = value.get("file_time")
    if isinstance(file_time, dict) and file_time.get("value"):
        return file_time
    if isinstance(time_info, dict):
        return time_info
    if isinstance(file_time, dict):
        return file_time
    return None


def _paragraph(value, style):
    from reportlab.platypus import Paragraph

    return Paragraph(_escape(_text(value)), style)


def _footer(font_name: str):
    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFont(font_name, 8)
        canvas.setFillColorRGB(0.45, 0.5, 0.58)
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 10 * 1.0, f"第 {doc.page} 页")
        canvas.restoreState()

    return draw


def _register_chinese_font() -> str:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    for path in FONT_CANDIDATES:
        if not path.exists():
            continue
        try:
            pdfmetrics.registerFont(TTFont("ReviewChinese", str(path)))
            return "ReviewChinese"
        except Exception:
            continue
    return "Helvetica"


def _rectification_items(report: dict) -> list[dict]:
    existing = report.get("rectification_items")
    if isinstance(existing, list):
        return existing
    return _build_rectification_items(report.get("check_results") or [])


def _build_rectification_items(check_results: list[dict]) -> list[dict]:
    items = []
    for item in check_results:
        if item.get("pass", item.get("passed")) is True:
            continue
        missing_fields = _ensure_list(item.get("missing_fields"))
        score = _optional_number(item.get("score"))
        items.append({
            "item_name": _text(item.get("item_name"), "未命名检查项"),
            "priority": _priority(score, missing_fields),
            "score": score,
            "missing_fields": missing_fields,
            "suggestions": _dedupe_text_list(_ensure_list(item.get("suggestions"))),
            "deductions": _ensure_list(item.get("deductions")),
            "reason": _text(item.get("reason")),
        })
    items.sort(key=_rectification_sort_key)
    return items


def _priority(score: float | None, missing_fields: list) -> str:
    if score is None or score < 60 or len(missing_fields) >= 3:
        return "high"
    if score < PASS_THRESHOLD or missing_fields:
        return "medium"
    return "low"


def _rectification_sort_key(item: dict) -> tuple:
    priority_order = {"high": 0, "medium": 1, "low": 2}
    score = item.get("score")
    return (
        priority_order.get(item.get("priority"), 3),
        score if score is not None else -1,
        -len(item.get("missing_fields") or []),
        str(item.get("item_name") or ""),
    )


def _score_detail_text(score_detail: dict) -> str:
    if not score_detail:
        return "暂无评分明细"
    labels = {
        "completeness": "完整性",
        "compliance": "合规性",
        "evidence_quality": "证据可信度",
        "defect_risk": "缺陷风险",
    }
    return "；".join(
        f"{labels.get(key, key)}：{value}"
        for key, value in score_detail.items()
    )


def _deductions_text(value) -> str:
    deductions = _ensure_list(value)
    if not deductions:
        return "暂无扣分项"
    parts = []
    for item in deductions:
        if isinstance(item, dict):
            reason = _text(item.get("reason"), "未给出原因")
            points = item.get("points")
            dimension = item.get("dimension")
            prefix = " / ".join(str(v) for v in [dimension, f"-{points}" if points is not None else None] if v)
            parts.append(f"{prefix}：{reason}" if prefix else reason)
        else:
            parts.append(_text(item))
    return _short_text("；".join(parts), PDF_CELL_LIMIT)


def _time_text(value) -> str:
    if not isinstance(value, dict) or not value.get("value"):
        return "无"
    parts = [
        _text(value.get("value")),
        _time_kind_text(value.get("kind")),
        f"来源:{_time_source_text(value.get('source'))}" if value.get("source") else "",
        f"置信度:{_text(value.get('confidence'))}" if value.get("confidence") else "",
    ]
    text = " / ".join(part for part in parts if part)
    evidence = _short_text(value.get("evidence"), 120)
    return f"{text}；证据：{evidence}" if evidence else text


def _time_candidates_text(value) -> str:
    candidates = []
    seen = set()
    for item in _ensure_list(value):
        if not isinstance(item, dict) or not item.get("value"):
            continue
        key = (
            item.get("value"),
            item.get("source"),
            item.get("kind"),
            item.get("evidence"),
        )
        if key in seen:
            continue
        seen.add(key)
        candidates.append(_time_text(item))
        if len(candidates) >= 3:
            break
    return _short_text("；".join(candidates), PDF_CELL_LIMIT) if candidates else "无"


def _time_source_text(value) -> str:
    mapping = {
        "document_content": "文档正文",
        "file_metadata": "文件元数据",
        "zip_entry": "ZIP 原始条目",
    }
    key = _text(value)
    return mapping.get(key, key)


def _time_kind_text(value) -> str:
    mapping = {
        "issued_time": "签发/发布/编制时间",
        "created_time": "创建/生成时间",
        "updated_time": "更新时间",
        "unknown": "未知类型",
    }
    key = _text(value)
    return mapping.get(key, key)


def _time_ai_review_text(value) -> str:
    if not isinstance(value, dict) or value.get("needed") is not True:
        return "不需要，规则已处理"
    reason = _text(value.get("reason"), "规则无法明确判断时间语义")
    return _short_text(f"建议 AI 补充判断：{reason}", PDF_CELL_LIMIT)


def _join_list(value) -> str:
    items = _dedupe_text_list(_ensure_list(value))
    return _short_text("；".join(items), PDF_CELL_LIMIT) if items else "无"


def _dedupe_text_list(values: list) -> list[str]:
    result = []
    seen = set()
    for value in values:
        text = _text(value).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def _ensure_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _optional_number(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _format_score(value) -> str:
    number = _optional_number(value)
    return "-" if number is None else f"{number:.1f}"


def _format_percent(value) -> str:
    number = _optional_number(value)
    return "-" if number is None else f"{number * 100:.0f}%"


def _format_datetime(value) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        value = value.astimezone(LOCAL_TZ)
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return _text(value, "-")


def _review_type_text(value) -> str:
    return "复审" if value == "recheck" else "完整审核"


def _status_text(value) -> str:
    if value == "passed":
        return "通过"
    if value == "failed":
        return "未通过"
    return _text(value, "未知")


def _priority_text(value) -> str:
    if value == "high":
        return "高优先级"
    if value == "medium":
        return "中优先级"
    if value == "low":
        return "低优先级"
    return "未分级"


def _pass_text(value) -> str:
    if value is True:
        return "通过"
    if value is False:
        return "未通过"
    return "未知"


def _attr(obj, name: str, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _text(value, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default


def _short_text(value, limit: int = PDF_CELL_LIMIT, default: str = "") -> str:
    text = _text(value, default)
    if not text or text == default:
        return text
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...（已截断）"


def _escape(value: str) -> str:
    return escape(value).replace("\n", "<br/>")
