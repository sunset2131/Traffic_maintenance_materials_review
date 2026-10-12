# Review Outcomes and Optional-Field Scoring

## Intent

Make review results reflect missing material and confidence accurately. Prevent optional omissions from having no cost, unrelated text or template examples from satisfying fields, and uncertain results from being counted as passed. Frontend and backend will be updated together, so the review-run status may directly add `needs_review` without a legacy mapping.

## Goals

- Missing optional fields have deterministic, explainable deductions and create warnings.
- Missing critical fields and blocking semantic issues continue to fail the check item.
- Uncertain parsing, evidence attribution, or conflicting decisions require review instead of automatic pass/fail.
- Partial rechecks preserve untouched item results without a visible inherited marker.
- A run with items needing review has no aggregate score and exposes clear status counts.
- Update the API inventory; do not modify the frontend in this implementation.
- Re-run the latest uploaded ZIP as a new run, preserving history.

## Non-goals

- Do not redesign extraction or standard workbook extraction endpoints.
- Do not change which rule fields are critical versus optional.
- Do not modify review screens or other frontend views.
- Do not rewrite historical review runs; new runs use the new behavior.

## Item Outcomes

- `failed`: any critical field is missing/invalid, a blocking semantic issue exists, or final score is below 80.
- `needs_review`: parsing is failed/incomplete, evidence cannot be attributed to a concrete source, rule checks conflict with semantic review, or AI decision is unavailable such that the system cannot decide reliably. This is neither pass nor fail.
- `warning`: critical fields are valid and there is no unresolved review issue, but one or more applicable optional fields are missing or a verified non-blocking semantic issue exists. The item can pass, and the report lists warnings and remediation.
- `passed`: critical fields are valid, no review issue or optional omission remains, and score is at least 80.

Retain boolean `pass`: true for `passed` and `warning`, false for `failed`, and null for `needs_review`. `review_status` uses the four outcomes above. Items needing review are excluded from failed remediation and included in a separate list.

Optional fields are applicable by default. Skip an optional field only when the material or template explicitly marks that field not applicable; otherwise an absent or empty value is a confirmed omission. Existing structured parsing failure warnings, missing evidence `source`/`evidence`, AI fallback state, and verified semantic findings for a field marked found are the operational signals for `needs_review`. Do not infer a conflict merely because semantic prose recommends improvement; it must explicitly identify the same configured field as empty, template-only, or unsupported.

## Scoring

- Keep the existing 100-point dimensions. Only configured `optional_fields` drive deterministic optional deductions; AI does not decide whether points are deducted.
- Deduct one point per confirmed missing applicable optional field, capped at 10 points per check item; subtract from the original aggregate and clamp at zero.
- A verified non-blocking semantic concern not represented by an optional field creates a warning but no duplicate deduction; include its remediation.
- `optional_missing_fields` is the deterministic deduction input. Warnings must list missing fields and deduction details.
- Critical checks override score: missing critical fields or blocking semantic findings always fail, even above 80.

## Run Aggregation

- Run status may be `passed`, `failed`, or `needs_review`.
- If any item needs review, run status is `needs_review` and run `average_score` is null. Return counts for passed, warning, failed, and needs-review items.
- Otherwise, any failed item makes the run `failed`; all items passed or warning makes the run `passed`.
- Warning items count as passed and are also counted separately; warnings alone do not block a passed run.
- After partial recheck, aggregate all merged items. Untouched items remain unchanged without a visible inherited marker.
- Items needing review must be selectable for a later recheck; selection cannot only include items where `pass=false`.

## API and Display Boundary

- Keep endpoint paths unchanged.
- Run `status` and system `latest_status` support `needs_review`.
- Add `warning`, `needs_review`, and `review_outcome` to report summary. If any item needs review, `average_score`, `min_score`, and `max_score` are null.
- Extend item `review_status` to `passed|warning|failed|needs_review`; item `pass` is null for `needs_review`.
- Add report `warning_items` and `needs_review_items`; retain `rectification_items` for definite failures.
- `warning_count` and `needs_review_count` are integer item counts; `review_outcome` is the run status enum `passed|failed|needs_review`.
- Update run, report, summary, and recheck response definitions in `docs/backend-api-inventory.md`.
- Frontend implementation is out of scope; the user will update it afterward to consume the new outcomes.

## Acceptance

- One missing optional field deducts one point; multiple omissions cap at ten; absent critical failures, item becomes warning.
- No missing optional fields means no optional deduction; the same field is never deducted twice for a semantic reminder.
- `needs_review` item has `pass=null`; any such item makes the run `needs_review` with no aggregate score.
- Partial recheck preserves untouched outcomes; items needing review can be selected for recheck.
- Re-running the latest materials saves a new run and itemizes omissions, deductions, warnings, and review-needed outcomes.
