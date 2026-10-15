# Review Domain Selection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Support B/M/S/S-OS categories, explicit upload names and deliberate selection of existing systems, preserving immutable historical rounds.

**Architecture:** Persist the requested domain and the latest-round baseline on upload sessions and review tasks. Validate archive structure in the review worker before parsing/AI, pass the selected domain into review rules, and atomically save the full run and current system domain. Prevent workbook extraction and history backfill from crossing a contiguous domain boundary.

**Tech Stack:** Python, FastAPI, SQLAlchemy, SQLite, unittest, existing archive parser and review pipeline.

**Spec:** `docs/superpowers/specs/2026-10-15-business-domain-and-system-type-design.md`

## Global Constraints

- Preserve one system ID, system name, aliases, owners, and monotonically increasing run numbers across domain switches.
- A completed full review changes the current domain even when its review outcome is failed; task failure or archive mismatch does not.
- Recheck cannot switch domains; a switch requires a full archive review.
- Never inherit or compare workbook snapshots across contiguous domain intervals.
- Reject only positive evidence from exclusive template workbook paths; missing directories alone are not mismatch evidence.
- Keep the existing asynchronous upload, worker, SQLite WAL, and single-review-worker architecture.
- Update the frontend using its existing styles for category display, explicit system names and conflict selection.

## Current implementation checklist (2026-10-15)

- [x] Introduce canonical business-domain/category/type mappings and draft persistence changes.
- [x] Freeze explicit names in upload/task records; check conflicts and active name reservations.
- [x] Preserve selected identity through pipeline result persistence; prevent implicit merges.
- [x] Add frontend name input, candidate selection, category switching and recovery handling.
- [x] Update API inventory, frontend guide, README and extraction integration contract.
- [x] Verify migration, upload conflicts, history isolation, backend regression and frontend build.

### Verification results

- Backend full regression after the implementation audit: 293 tests, 291 passed. Two remaining failures concern the unchanged OS download ZIP missing an attachment and a 3-second model-worker timeout test that expires before its local mock server receives a request.
- Frontend production build passed. An isolated headless Chrome check with mocked APIs verified explicit M-domain new upload and alias-first existing-system selection switching S to S-OS, including the exact submitted system ID, baseline, category and contact payload.
- Python compilation and diff whitespace checks passed. Category-boundary reads exclude report JSON and fetch only the nearest usable workbook snapshot.
- No real review, database migration, historical regeneration, commit or push was performed.

### Implementation and congestion audit

- Name lookup uses indexed normalized registration names and aliases; startup backfills the alias column idempotently. Tests verify index usage with 1,000 unrelated systems.
- Detail/raw reports and timelines build JSON in the bounded heavy pool. These GETs allow up to four waiting callers per execution slot for at most one second; other heavy operations still reject immediately when full. Tests cover saturation, cancellation, slot release and unaffected lightweight queries.
- Upload database progress writes are throttled to at least 500 ms between updates plus the final update. K8S metadata queries defer workbook bodies/comparison data, and unavailable empty workbooks do not trigger legacy body fallbacks.
- Timeline responses include warning arrays; legacy recheck and force-pass reports expose the persisted category. Force-pass prepares reports and inherited snapshots outside the write lock, then rechecks the baseline and active uploads/tasks inside the transaction. Race tests verify rejection without partial records.
- Frontend history, reports and progress loads cancel obsolete requests and ignore stale responses. Busy GETs retry once according to Retry-After, including download JSON errors received as blobs; mutation calls never auto-retry. Isolated Vue/Axios checks and headless Chrome upload flows passed; styling is preserved.
- Isolated load check: two streamed uploads of 42,026,878-byte archives and ten concurrent query clients, with actual DOCX/XLSX/PDF parsing, XLSX export and simulated AI wait. All 677 queries succeeded, query P95 48.28 ms, both uploads returned 202. The ASGI test excludes production networking, proxy overhead and real AI/Office.
- Remaining capacity boundaries: SQLite still serializes writes, lists/history retain their existing full-list contract, and heavy requests can intentionally return 429 under sustained saturation. Do not increase API workers against the same database.

---

## Historical implementation breakdown

The tasks below preserve the original BM/S/OS implementation sequence for reference. The current B/M/S/S-OS scope and completion status are tracked in the checklist above.

### Task 1: Persist requested domain and review baseline

**Files:**
- Modify: `backend/db/models.py`
- Modify: `backend/db/init_db.py`
- Modify: `backend/services/review_upload_service.py`
- Modify: `backend/services/review_task_service.py`
- Modify: `backend/review_task_router.py`
- Test: `backend/tests/test_review_uploads.py`
- Test: `backend/tests/test_review_tasks.py`
- Test: `backend/tests/test_review_performance.py`

**Interfaces:** Upload create/service functions accept optional `domain: str | None`; explicit `existing_full` also accepts current `base_run_id`. Upload/task serializers expose `requested_domain`, `previous_domain`, `domain_changed`, and `base_run_id`.

- [ ] Add failing tests for domain normalization, invalid domain rejection, new system explicit domain, full-review baseline required for explicit-domain clients, legacy omitted-domain compatibility, and stale baseline rejection.
- [ ] Run the focused tests and confirm the new assertions fail.
- [ ] Add nullable `requested_domain` and `previous_domain` columns to upload/task models and idempotent SQLite additive migration; initialize old rows without rewriting past rounds.
- [ ] Thread domain and base run ID through the JSON upload API and legacy multipart routes without changing existing upload byte-stream or cancellation behavior.
- [ ] Validate task/domain combinations and freeze previous/requested domain and the latest run ID when creating an upload session; recheck must remain on the current domain.
- [ ] Serialize the frozen fields on upload and task resources, computing `domain_changed` from frozen values.
- [ ] Run upload/task and database migration tests.

### Task 2: Validate archive domain and select rules explicitly

**Files:**
- Modify: `backend/pipeline/domain_detector.py`
- Modify: `backend/pipeline/orchestrator.py`
- Modify: `backend/services/review_task_runner.py`
- Test: `backend/tests/test_domain_detector.py`
- Test: `backend/tests/test_review_task_runner.py`
- Test: `backend/tests/test_review_uploads.py`

**Interfaces:** Add a deterministic `validate_requested_domain(...)` helper which returns the inspected structure or raises a typed mismatch/ambiguous/invalid-structure error. Pipeline entry accepts optional `requested_domain` while retaining auto-detection when omitted.

- [ ] Add fixture-based tests for BM/S/OS exclusive workbook paths, matching archives, wrong-domain archives, mixed-domain archives, wrapper directory, numbering/space normalization, irrelevant nested attachments, and incomplete-but-readable archives.
- [ ] Run those tests and confirm the mismatch cases fail before the implementation exists.
- [ ] Define exclusive evidence from the packaged template paths: BM `8.1` system asset list, S `5.1` asset list and `2.4` interface list, OS `1.1` handover device list and `11.1` host account list; use normalized chapter prefix plus stable workbook title keywords.
- [ ] Ignore common section names, ZIP names, system names, and missing files as domain evidence; only conflicting positive exclusive evidence blocks the archive.
- [ ] Invoke validation in the child review worker immediately after extraction and before OS account sanitization, document parsing, or AI calls.
- [ ] When a domain was explicitly selected, use it for rules, path matching, and workbook extraction; preserve automatic detection for compatible legacy calls.
- [ ] Map mismatch, ambiguity, and unreadable/no-structure cases to stable task error codes and Chinese messages, and ensure they create no run.
- [ ] Run focused domain detector and worker tests.

### Task 3: Commit current domain with immutable system identity

**Files:**
- Modify: `backend/services/review_task_runner.py`
- Modify: `backend/services/review_store.py`
- Modify: `backend/services/review_upload_service.py`
- Modify: `backend/services/system_service.py`
- Test: `backend/tests/test_review_tasks.py`
- Test: `backend/tests/test_review_persistence_performance.py`
- Test: `backend/tests/test_review_store.py`

**Interfaces:** Extend the full-review staging path to accept the frozen target domain and expected baseline, then write a `ReviewRun` with that domain and update `System.domain` in the same transaction. System display identity comes from the existing target system for `existing_full`.

- [ ] Add persistence tests for BM round 5 switching to S round 6 while preserving system ID, name, alias, contacts, and all previous run payloads.
- [ ] Add a failed review outcome case proving that a successfully generated report still creates the round and switches current domain.
- [ ] Add failure/cancellation/mismatch/stale-baseline cases proving no domain change and no partial round.
- [ ] Prepare report identity from the persistent system before JSON serialization, milestone generation, or notification dispatch for existing systems.
- [ ] Validate frozen latest-run baseline at enqueue, execution, and inside result-write transaction; obsolete jobs cannot overwrite a later run.
- [ ] Atomically stage run, report, extraction status, current system domain/latest state, and task success using the existing persistence unit of work.
- [ ] Keep `system_key` stable across switches; prevent implicit new-system identity collision or silent merge when normalized name/domain lookup conflicts.
- [ ] Run focused persistence tests and existing performance/short-write tests.

### Task 4: Enforce domain boundaries in workbook history

**Files:**
- Modify: `backend/services/workbook_extraction_service.py`
- Modify: `backend/scripts/backfill_workbook_extractions.py`
- Test: `backend/tests/test_workbook_extraction_service.py`
- Test: `backend/tests/test_workbook_extraction_backfill.py`

**Interfaces:** Add a shared helper that resolves the latest prior run in the target run's contiguous domain interval; use it for missing/failed fallback, comparisons, and historical backfill.

- [ ] Add tests for BM → S isolation, BM → S → BM not reviving the old BM snapshot, same-domain fallback, and same-domain recheck inheritance.
- [ ] Run the new history-boundary tests and confirm they fail.
- [ ] Compute the interval boundary from ordered runs for a system and never read an extraction or comparison source earlier than the most recent domain transition.
- [ ] Keep new-domain baseline behavior, optional K8S omission, and same-domain missing/failed fallback unchanged.
- [ ] Apply the same interval logic in historical backfill; do not automatically rerun any historical data.
- [ ] Run focused extraction and backfill tests.

### Task 5: Update API contract and verify full behavior

**Files:**
- Modify: `README.md`
- Modify: `docs/backend-api-inventory.md`
- Modify: `docs/frontend-api-guide.md`
- Modify: external extraction integration docs, if they describe upload/run domains
- Test: backend domain/upload/task/extraction test modules

**Interfaces:** Document explicit `domain`, `existing_full.base_run_id`, returned domain transition fields, error codes, and the rule that upload acceptance is not domain validation success.

- [ ] Document first upload and same-system domain-switch JSON examples, review polling, mismatch failures, recheck restrictions, legacy omitted-domain behavior, and database deployment migration.
- [ ] Document run-level domain/history semantics and the non-impact on system identity and owners.
- [ ] Run the focused backend suite for upload, tasks, domain detection, persistence, extraction/backfill, and API serialization.
- [ ] Run the complete backend unittest suite and report any unrelated pre-existing failures separately.
- [ ] Review `git diff` and `git status`; stage only files for this feature and preserve any existing user changes.

## Self-Review

- The plan covers interface validation, asynchronous worker validation, identity-preserving persistence, extraction/backfill isolation, migration, and API contracts.
- The frontend uses the existing visual styles, requires a new-system name and category, and explicitly selects any matching existing system before sending its latest `base_run_id`.
- Existing user changes must not be included in feature commits.
