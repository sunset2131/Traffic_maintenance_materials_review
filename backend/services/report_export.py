"""Shared helpers for deterministic review report exports."""
from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo


PASS_THRESHOLD = 80
SYSTEM_NAME_LIMIT = 120
XLSX_CELL_TEXT_LIMIT = 32_000
LOCAL_TZ = ZoneInfo("Asia/Shanghai")
_INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]+')
_INVALID_XML_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class ReportExportLimitError(ValueError):
    """Raised when a report cannot fit within the XLSX format limits."""


def attr_or_item(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def system_display_name(system: Any, fallback: Any = None) -> str:
    value = attr_or_item(system, "system_alias") or attr_or_item(system, "system_name")
    if not value:
        value = attr_or_item(fallback, "system_alias") or attr_or_item(fallback, "system_name")
    return str(value or "").strip()


def sanitize_filename_component(value: Any, limit: int = SYSTEM_NAME_LIMIT) -> str:
    text = str(value or "").strip()
    text = _INVALID_FILENAME_RE.sub("_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text or text in {".", ".."}:
        return ""
    return text[:limit].rstrip(" .")


def build_report_filename(system: Any, run_id: int, extension: str, fallback: Any = None) -> str:
    extension = str(extension or "").lstrip(".").lower()
    if extension not in {"pdf", "xlsx"}:
        raise ValueError("不支持的报告文件格式")
    name = sanitize_filename_component(system_display_name(system, fallback))
    prefix = name or f"review-run-{run_id}"
    return f"{prefix}-{run_id}-report.{extension}" if name else f"{prefix}-report.{extension}"


def build_content_disposition(filename: str, run_id: int, extension: str) -> str:
    """Return a browser-compatible ASCII fallback plus UTF-8 filename."""
    extension = str(extension or "").lstrip(".").lower()
    fallback = f"review-run-{run_id}-report.{extension}"
    encoded = quote(filename, safe="")
    return f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{encoded}'


def report_response_headers(filename: str, run_id: int, extension: str) -> dict[str, str]:
    return {
        "Content-Disposition": build_content_disposition(filename, run_id, extension),
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }


def review_type_text(value: Any) -> str:
    if value == "recheck":
        return "复审"
    if value == "force_pass":
        return "强制确认通过"
    if value == "full":
        return "完整审核"
    return plain_text(value, "未知")


def status_text(value: Any) -> str:
    return {"passed": "通过", "failed": "未通过"}.get(value, plain_text(value, "未知"))


def pass_text(value: Any) -> str:
    if value is True:
        return "通过"
    if value is False:
        return "未通过"
    return "未知"


def priority_text(value: Any) -> str:
    return {
        "high": "高优先级",
        "medium": "中优先级",
        "low": "低优先级",
    }.get(value, "未分级")


def optional_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def format_datetime(value: Any) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M:%S")
    return plain_text(value, "-")


def ensure_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def plain_text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, dict):
        parts = [
            f"{plain_text(key)}：{plain_text(item)}"
            for key, item in value.items()
            if plain_text(item)
        ]
        return "；".join(parts) or default
    if isinstance(value, set):
        parts = sorted(plain_text(item) for item in value)
        return "；".join(item for item in parts if item) or default
    if isinstance(value, (list, tuple)):
        parts = [plain_text(item) for item in value]
        return "；".join(item for item in parts if item) or default
    text = str(value).strip()
    return text or default


def dedupe_text_list(value: Any) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in ensure_list(value):
        text = plain_text(item).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def list_text(value: Any, empty: str = "无") -> str:
    return "\n".join(dedupe_text_list(value)) or empty


def deductions_text(value: Any, empty: str = "无") -> str:
    lines: list[str] = []
    for item in ensure_list(value):
        if isinstance(item, dict):
            dimension = plain_text(item.get("dimension"))
            points = item.get("points")
            reason = plain_text(item.get("reason"), "未给出原因")
            prefix = " / ".join(
                part for part in [dimension, f"-{points}" if points is not None else ""] if part
            )
            lines.append(f"{prefix}：{reason}" if prefix else reason)
        else:
            text = plain_text(item)
            if text:
                lines.append(text)
    return "\n".join(lines) or empty


def field_evidence_text(fields: Any) -> str:
    if not isinstance(fields, dict):
        return ""
    lines: list[str] = []
    for field_name, raw_entry in fields.items():
        entry = raw_entry if isinstance(raw_entry, dict) else {"found": bool(raw_entry), "value": raw_entry}
        state = "已发现" if entry.get("found") is True else "未发现"
        parts = [f"{plain_text(field_name, '未命名字段')}｜{state}"]
        for label, key in (("值", "value"), ("来源", "source"), ("证据", "evidence")):
            text = plain_text(entry.get(key))
            if text:
                parts.append(f"{label}：{text}")
        lines.append("｜".join(parts))
    return "\n".join(lines)


def get_rectification_items(report: dict[str, Any]) -> list[dict[str, Any]]:
    existing = report.get("rectification_items")
    if isinstance(existing, list):
        return [item for item in existing if isinstance(item, dict)]
    return build_rectification_items(report.get("check_results") or [])


def build_rectification_items(check_results: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item in check_results if isinstance(check_results, list) else []:
        if not isinstance(item, dict):
            continue
        passed = item.get("pass", item.get("passed"))
        if passed is True:
            continue
        missing_fields = ensure_list(item.get("missing_fields"))
        score = optional_number(item.get("score"))
        items.append({
            "item_name": plain_text(item.get("item_name"), "未命名检查项"),
            "priority": _rectification_priority(score, missing_fields),
            "score": score,
            "missing_fields": missing_fields,
            "suggestions": dedupe_text_list(item.get("suggestions")),
            "deductions": ensure_list(item.get("deductions")),
            "reason": plain_text(item.get("reason")),
        })
    items.sort(key=_rectification_sort_key)
    return items


def _rectification_priority(score: float | None, missing_fields: list[Any]) -> str:
    if score is None or score < 60 or len(missing_fields) >= 3:
        return "high"
    if score < PASS_THRESHOLD or missing_fields:
        return "medium"
    return "low"


def _rectification_sort_key(item: dict[str, Any]) -> tuple[Any, ...]:
    priority_order = {"high": 0, "medium": 1, "low": 2}
    score = item.get("score")
    return (
        priority_order.get(item.get("priority"), 3),
        score if score is not None else -1,
        -len(item.get("missing_fields") or []),
        str(item.get("item_name") or ""),
    )


def safe_excel_text(value: Any, limit: int = XLSX_CELL_TEXT_LIMIT) -> str:
    """Normalize untrusted text before placing it in an XLSX cell."""
    text = plain_text(value)
    text = _INVALID_XML_CONTROL_RE.sub("", text)
    if len(text) > limit:
        suffix = "...（内容过长，已截断）"
        text = f"{text[: max(0, limit - len(suffix))]}{suffix}"
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return f"'{text}"
    return text
