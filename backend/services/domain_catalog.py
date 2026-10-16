"""Canonical business-domain and review-category mappings."""
from __future__ import annotations


REVIEW_DOMAINS = {"B", "M", "S", "S-OS"}
ALL_REVIEW_DOMAINS = "all"


class ReviewDomainError(ValueError):
    pass


def normalize_review_domain(value: str | None, *, allow_none: bool = False) -> str | None:
    if value is None and allow_none:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ReviewDomainError("审核类别必须为 B、M、S 或 S-OS。")
    normalized = value.strip().upper()
    normalized = {"BM": "B", "OS": "S-OS"}.get(normalized, normalized)
    if normalized not in REVIEW_DOMAINS:
        raise ReviewDomainError("审核类别必须为 B、M、S 或 S-OS。")
    return normalized


def canonical_review_domain(value: str | None) -> str:
    if value is None:
        return "未知"
    normalized = str(value).strip().upper()
    return {"BM": "B", "OS": "S-OS"}.get(normalized, normalized)


def stored_review_domain(review_domain: str | None, legacy_domain: str | None) -> str:
    """Resolve category for rows created before review_domain was persisted."""
    value = review_domain or legacy_domain
    return canonical_review_domain(value)


def business_domain(review_domain: str | None) -> str:
    review = canonical_review_domain(review_domain)
    return "S" if review == "S-OS" else review


def system_type(review_domain: str | None) -> str:
    return "OS纳管" if canonical_review_domain(review_domain) == "S-OS" else "应用系统"


def rule_family(review_domain: str | None) -> str:
    review = canonical_review_domain(review_domain)
    return {"B": "BM", "M": "BM", "S-OS": "OS"}.get(review, review)


def category_fields(review_domain: str | None) -> dict:
    review = canonical_review_domain(review_domain)
    return {
        "domain": business_domain(review),
        "system_type": system_type(review),
        "review_domain": review,
    }


def transition_fields(current: str | None, previous: str | None) -> dict:
    current_fields = category_fields(current)
    previous_fields = category_fields(previous) if previous else None
    return {
        **current_fields,
        "previous_domain": previous_fields["domain"] if previous_fields else None,
        "previous_system_type": previous_fields["system_type"] if previous_fields else None,
        "previous_review_domain": previous_fields["review_domain"] if previous_fields else None,
        "domain_changed": bool(previous_fields and previous_fields["domain"] != current_fields["domain"]),
        "review_domain_changed": bool(previous_fields and previous_fields["review_domain"] != current_fields["review_domain"]),
    }


def normalize_domain_filter(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip().upper()
    normalized = {"BM": "B"}.get(normalized, normalized)
    if normalized not in {"B", "M", "S"}:
        raise ReviewDomainError("业务域筛选必须为 B、M 或 S。")
    return normalized


def normalize_type_filter(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    if normalized not in {"应用系统", "OS纳管"}:
        raise ReviewDomainError("类型筛选必须为“应用系统”或“OS纳管”。")
    return normalized


def normalize_review_domain_filter(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip().upper()
    if normalized == ALL_REVIEW_DOMAINS.upper():
        return ALL_REVIEW_DOMAINS
    return normalize_review_domain(normalized)


def system_domain_fields(domains: list[str] | set[str] | tuple[str, ...]) -> dict:
    normalized = sorted({canonical_review_domain(domain) for domain in domains if domain})
    business_domains = sorted({business_domain(domain) for domain in normalized})
    types = sorted({system_type(domain) for domain in normalized})
    return {
        "review_domains": normalized,
        "business_domains": business_domains,
        "system_types": types,
        "domain_label": "/".join(business_domains) if business_domains else None,
        "system_type_label": "/".join(types) if types else None,
    }
