# Standard Workbook Extraction Implementation Plan

## Tasks

1. Add bounded deterministic ZIP/XLSX parsing and Sheet-level comparison.
2. Add per-run snapshot persistence and prior valid workbook inheritance.
3. Generate asset summaries through a retryable background queue.
4. Expose run-scoped extraction and summary-retry endpoints.
5. Update API documentation and run focused regression tests.

## Constraints

- Keep extraction independent of review scoring and frontend code.
- Never call AI within a review persistence transaction.
- Preserve duplicate rows and immutable historical snapshots.
- Do not push or commit implementation changes.
