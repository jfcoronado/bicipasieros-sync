# Tasks

- [x] T001 Record drift and coverage analysis in specs/003-activity-response-validation/spec.md and specs/003-activity-response-validation/plan.md.
- [x] T002 [US1] Add malformed-page and valid-empty-page regression tests in test_main_script.py and observe failures.
- [x] T003 [US1] Validate each page in main_script.py and verify both synchronization modes.
- [x] T004 Document the failure behavior in README.md and record full-suite/diff verification in specs/003-activity-response-validation/tasks.md.

## Convergence evidence

Before implementation, the three new tests reported 25 failing subcases and four
erroring subcases: falsy non-arrays were accepted, while other non-arrays failed
without the required fixed validation error. After implementation, all 35 tests
pass with installed requirements in the temporary Python 3.14 environment,
placeholder credentials and mocked services. No live service calls were made.

- FR-001/002: test_activity_pages_reject_non_arrays_without_response_contents
  verifies all non-array JSON types and the fixed, payload-free error.
- FR-003 and SC-001: test_malformed_activity_pages_preserve_cache_and_snapshot
  covers nine payloads on first/later pages in both full/incremental modes,
  asserting zero public/cache writes, unchanged cache contents and no payload leakage.
- FR-004 and SC-002: test_empty_activity_array_allows_full_reconciliation verifies
  legitimate zero-ride publication. Existing pagination and rate-limit tests pass.
- SC-003: the complete suite passes, including duplicate activity, rate-limit,
  credential preservation and Function retry regressions.

README behavior matches the feature. Production diff is a two-line type check;
git diff --check passed. No in-scope gaps remain. Changes are local, not deployed.
