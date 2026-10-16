"""Indexed domain selection and latest-run queries, including legacy rows."""
from sqlalchemy import case, func, or_, select

from db.models import ReviewRun
from services.domain_catalog import stored_review_domain


def run_domain_condition(review_domain):
    category = stored_review_domain(review_domain, None)
    legacy_values = {"B": ("B", "BM"), "S-OS": ("S-OS", "OS")}.get(category, (category,))
    return or_(
        ReviewRun.review_domain == category,
        ReviewRun.review_domain.is_(None) & ReviewRun.domain.in_(legacy_values),
    )


def latest_run_ids(system_id, review_domain=None):
    category = func.coalesce(ReviewRun.review_domain, ReviewRun.domain)
    canonical = case((category == "BM", "B"), (category == "OS", "S-OS"), else_=category)
    query = select(
        ReviewRun.id.label("run_id"),
        func.row_number().over(
            partition_by=canonical,
            order_by=(ReviewRun.run_no.desc(), ReviewRun.id.desc()),
        ).label("position"),
    ).where(ReviewRun.system_id == system_id)
    if review_domain:
        query = query.where(run_domain_condition(review_domain))
    ranked = query.subquery()
    return select(ranked.c.run_id).where(ranked.c.position == 1)
