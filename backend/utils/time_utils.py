"""
Time field helpers for normalized extraction payloads.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timezone
from typing import Any


TIME_SOURCES = {"document_content", "file_metadata", "zip_entry"}
TIME_KINDS = {"issued_time", "created_time", "updated_time", "unknown"}
TIME_CONFIDENCE = {"high", "medium", "low"}
TIME_SELECTION_SOURCE_PRIORITY = {
    "document_content": 0,
    "file_metadata": 1,
    "zip_entry": 2,
}
TIME_SELECTION_KIND_PRIORITY = {
    "issued_time": 0,
    "created_time": 1,
    "updated_time": 2,
    "unknown": 3,
}
TIME_SELECTION_CONFIDENCE_PRIORITY = {
    "high": 0,
    "medium": 1,
    "low": 2,
}
IRREGULAR_DATE_PATTERN = re.compile(
    r"(\d{8}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{4}\s*年\s*\d{1,2}\s*(?!月))"
)
KEYWORD_WINDOW = 50
DATE_PATTERN = re.compile(
    r"(?P<year>\d{4})"
    r"(?:"
    r"(?P<sep>[-/.])(?P<month>\d{1,2})(?P=sep)(?P<day>\d{1,2})"
    r"|年(?P<cn_month>\d{1,2})月(?P<cn_day>\d{1,2})日"
    r")"
)

TIME_KEYWORDS = [
    ("编制时间", "issued_time"),
    ("编制日期", "issued_time"),
    ("签发时间", "issued_time"),
    ("签发日期", "issued_time"),
    ("发布日期", "issued_time"),
    ("发布时间", "issued_time"),
    ("更新时间", "updated_time"),
    ("更新日期", "updated_time"),
    ("生成时间", "created_time"),
    ("生成日期", "created_time"),
    ("创建时间", "created_time"),
    ("创建日期", "created_time"),
]


@dataclass
class _DateCandidate:
    value: str
    start: int
    end: int
    raw: str
    keyword: str | None
    kind: str
    keyword_before_date: bool
    distance: int | None
    evidence: str


def empty_time_entry() -> dict:
    return {
        "value": None,
        "source": None,
        "kind": "unknown",
        "confidence": "low",
        "evidence": None,
    }


def make_time_entry(
    value: Any,
    source: str | None,
    kind: str = "unknown",
    confidence: str = "low",
    evidence: str | None = None,
) -> dict:
    """Build a normalized time payload using the shared contract."""
    return normalize_time_entry({
        "value": value,
        "source": source,
        "kind": kind,
        "confidence": confidence,
        "evidence": evidence,
    })


def extract_document_time(text: str) -> dict:
    """
    Extract a likely document-content time from parsed text.

    Keyword-near dates win over plain dates. Supported date forms:
    2026-07-08, 2026/07/08, 2026.07.08, 2026年7月8日, 2026年07月08日.
    """
    return extract_document_time_info(text)["time"]


def extract_document_time_info(text: str) -> dict:
    """
    Extract document-content time by rules and flag whether AI review is useful.

    AI is not part of the main chain. It is only suggested when formats are too
    irregular for the rule parser, or when multiple plain dates are ambiguous.
    """
    if not text:
        return {
            "time": empty_time_entry(),
            "time_candidates": [],
            "time_ai_review": _time_ai_review(False),
        }

    candidates = []
    matched_spans = []
    for match in DATE_PATTERN.finditer(text):
        candidate = _build_date_candidate(text, match)
        if candidate is not None:
            candidates.append(candidate)
            matched_spans.append((match.start(), match.end()))

    ai_reasons = []
    if _has_irregular_date(text, matched_spans):
        ai_reasons.append("疑似存在规则未覆盖的非标准日期格式")

    if not candidates:
        return {
            "time": empty_time_entry(),
            "time_candidates": [],
            "time_ai_review": _time_ai_review(bool(ai_reasons), "；".join(ai_reasons)),
        }

    candidates.sort(key=_date_candidate_sort_key)
    best = candidates[0]
    candidate_entries = [_candidate_to_time_entry(candidate) for candidate in candidates]

    plain_candidates = [candidate for candidate in candidates if not candidate.keyword]
    if not best.keyword and len({candidate.value for candidate in plain_candidates}) > 1:
        ai_reasons.append("同一文档存在多个无明确语义关键词的日期")

    return {
        "time": candidate_entries[0],
        "time_candidates": candidate_entries[1:],
        "time_ai_review": _time_ai_review(bool(ai_reasons), "；".join(ai_reasons)),
    }


def select_check_item_time(docs: list[dict]) -> dict:
    """
    Select the main time for one check item and retain conflicting candidates.

    Priority:
    1. Explicit document-content time inside the current check item
    2. File-system metadata time inside the current check item
    3. ZIP original entry time
    4. Empty time
    """
    candidates = collect_time_candidates(docs)
    if not candidates:
        return {
            "time": empty_time_entry(),
            "time_candidates": [],
            "time_ai_review": _check_item_time_ai_review(docs, []),
        }

    candidates.sort(key=_time_selection_sort_key)
    main = candidates[0]
    return {
        "time": main,
        "time_candidates": candidates[1:],
        "time_ai_review": _check_item_time_ai_review(docs, candidates),
    }


def collect_time_candidates(docs: list[dict]) -> list[dict]:
    candidates = []
    seen = set()
    for doc in docs or []:
        for raw_time in _doc_time_candidates(doc):
            entry = normalize_time_entry(raw_time)
            if not entry.get("value"):
                continue
            key = (
                entry.get("value"),
                entry.get("source"),
                entry.get("kind"),
                entry.get("evidence"),
            )
            if key in seen:
                continue
            seen.add(key)
            candidates.append(entry)
    return candidates


def normalize_time_entry(value: Any) -> dict:
    """
    Normalize a time payload to the shared contract.
    Accepts dict-like values and fills missing fields with safe defaults.
    """
    if not isinstance(value, dict):
        return empty_time_entry()

    result = empty_time_entry()
    result["value"] = _normalize_time_value(value.get("value"))
    result["source"] = _normalize_choice(value.get("source"), TIME_SOURCES)
    result["kind"] = _normalize_choice(value.get("kind"), TIME_KINDS) or "unknown"
    result["confidence"] = _normalize_choice(value.get("confidence"), TIME_CONFIDENCE) or "low"
    result["evidence"] = _normalize_text(value.get("evidence"))
    return result


def _normalize_time_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        dt = dt.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    text = str(value).strip()
    return text or None


def _normalize_choice(value: Any, candidates: set[str]) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text in candidates else None


def _normalize_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _build_date_candidate(text: str, match: re.Match) -> _DateCandidate | None:
    year = int(match.group("year"))
    month = match.group("month") or match.group("cn_month")
    day = match.group("day") or match.group("cn_day")
    try:
        dt = datetime(year, int(month), int(day))
    except (TypeError, ValueError):
        return None

    keyword, kind, keyword_before_date, distance = _nearest_keyword(text, match.start(), match.end())
    evidence = _evidence_snippet(text, match.start(), match.end(), keyword)
    return _DateCandidate(
        value=dt.strftime("%Y-%m-%d 00:00:00"),
        start=match.start(),
        end=match.end(),
        raw=match.group(0),
        keyword=keyword,
        kind=kind,
        keyword_before_date=keyword_before_date,
        distance=distance,
        evidence=evidence,
    )


def _candidate_to_time_entry(candidate: _DateCandidate) -> dict:
    return make_time_entry(
        value=candidate.value,
        source="document_content",
        kind=candidate.kind,
        confidence="high" if candidate.keyword else "medium",
        evidence=candidate.evidence,
    )


def _nearest_keyword(text: str, start: int, end: int) -> tuple[str | None, str, bool, int | None]:
    window_start = max(0, start - KEYWORD_WINDOW)
    window_end = min(len(text), end + KEYWORD_WINDOW)
    window = text[window_start:window_end]

    best = None
    for priority, (keyword, kind) in enumerate(TIME_KEYWORDS):
        search_from = 0
        while True:
            idx = window.find(keyword, search_from)
            if idx < 0:
                break
            absolute_idx = window_start + idx
            if absolute_idx < start:
                distance = start - (absolute_idx + len(keyword))
                keyword_before_date = True
            else:
                distance = absolute_idx - end
                keyword_before_date = False
            distance = max(distance, 0)
            direction_priority = 0 if keyword_before_date else 1
            item = (direction_priority, distance, priority, keyword, kind, keyword_before_date)
            if best is None or item < best:
                best = item
            search_from = idx + len(keyword)

    if best is None:
        return None, "unknown", False, None
    _direction_priority, distance, _priority, keyword, kind, keyword_before_date = best
    return keyword, kind, keyword_before_date, distance


def _evidence_snippet(text: str, start: int, end: int, keyword: str | None) -> str:
    snippet_start = max(0, start - 24)
    snippet_end = min(len(text), end + 24)
    if keyword:
        keyword_index = text.rfind(keyword, 0, end)
        if keyword_index < 0:
            keyword_index = text.find(keyword, start)
        if keyword_index >= 0:
            snippet_start = max(0, min(snippet_start, keyword_index - 8))
            snippet_end = min(len(text), max(snippet_end, keyword_index + len(keyword) + 24))
    return re.sub(r"\s+", " ", text[snippet_start:snippet_end]).strip()


def _date_candidate_sort_key(candidate: _DateCandidate) -> tuple:
    keyword_priority = 0 if candidate.keyword else 1
    direction_priority = 0 if candidate.keyword_before_date else 1
    distance = candidate.distance if candidate.distance is not None else KEYWORD_WINDOW + 1
    return (keyword_priority, direction_priority, distance, candidate.start)


def _doc_time_candidates(doc: dict) -> list:
    if not isinstance(doc, dict):
        return []
    result = []
    result.append(doc.get("content_time"))
    content_candidates = doc.get("content_time_candidates")
    if isinstance(content_candidates, list):
        result.extend(content_candidates)
    file_candidates = doc.get("file_time_candidates")
    if isinstance(file_candidates, list):
        result.extend(file_candidates)
    else:
        result.append(doc.get("file_time"))
    return result


def _time_selection_sort_key(entry: dict) -> tuple:
    source = entry.get("source")
    kind = entry.get("kind")
    confidence = entry.get("confidence")
    value = entry.get("value") or ""
    return (
        TIME_SELECTION_SOURCE_PRIORITY.get(source, 99),
        TIME_SELECTION_KIND_PRIORITY.get(kind, 99),
        TIME_SELECTION_CONFIDENCE_PRIORITY.get(confidence, 99),
        value,
        entry.get("evidence") or "",
    )


def _has_irregular_date(text: str, matched_spans: list[tuple[int, int]]) -> bool:
    if not text:
        return False

    chars = list(text)
    for start, end in matched_spans:
        for idx in range(start, min(end, len(chars))):
            chars[idx] = " "
    return IRREGULAR_DATE_PATTERN.search("".join(chars)) is not None


def _time_ai_review(needed: bool, reason: str | None = None) -> dict:
    return {
        "needed": bool(needed),
        "reason": reason or "",
    }


def _check_item_time_ai_review(docs: list[dict], candidates: list[dict]) -> dict:
    reasons = []
    for doc in docs or []:
        review = doc.get("content_time_ai_review") if isinstance(doc, dict) else None
        if isinstance(review, dict) and review.get("needed"):
            reason = _normalize_text(review.get("reason"))
            if reason and reason not in reasons:
                reasons.append(reason)

    content_values = {
        candidate.get("value")
        for candidate in candidates
        if candidate.get("source") == "document_content" and candidate.get("kind") == "unknown"
    }
    if len(content_values) > 1:
        reason = "当前检查项存在多个正文日期且语义不清"
        if reason not in reasons:
            reasons.append(reason)

    return _time_ai_review(bool(reasons), "；".join(reasons))
