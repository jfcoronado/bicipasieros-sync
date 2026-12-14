# Tasks

- [x] T001 Record drift, requirements and constitution analysis in specs/001-sync-correctness/spec.md and specs/001-sync-correctness/plan.md.
- [x] T002 [US1] Add full/incremental duplicate and pagination regression tests in test_main_script.py; verify failure before the fix.
- [x] T003 [US1] Update the merge ID set in main_script.py and verify cache, totals, awards and repeat-run behavior.
- [x] T004 [US2] Add rate-limit persistence and Function retry regression tests in test_main_script.py; verify failure before the fix.
- [x] T005 [US2] Preserve the rate-limit exception after failed token persistence in main_script.py and verify both persistence outcomes.
- [x] T006 Verify failure publication, adapter import failure and all existing tests in test_main_script.py; record convergence evidence here.

## Convergence evidence — 2026-09-07

- Before implementation, duplicate tests failed in both modes with 200 excess
  records, and the failed-save rate-limit regression observed two batch attempts.
- After implementation, all 20 tests pass using installed requirements in
  /tmp/bicipasieros-review-venv, with placeholder environment settings and mocked
  Strava/Azure operations. Local interpreter: Python 3.14; CI remains Python 3.11.
- FR-001/002, SC-001 and US1 scenarios: test_duplicates_across_pages_in_full_and_incremental_batches
  verifies pagination, overlap, deduplicated cache, annual/monthly totals and repeat runs;
  test_full_refresh_replaces_stale_cache_and_defaults_missing_metrics verifies full replacement.
- FR-003–006, SC-002 and US2 rate-limit scenarios:
  test_rate_limit_preserved_for_both_token_save_outcomes_and_fetch_modes verifies
  original exception identity, one attempt, zero sleeps, zero publication, and safe logs.
  The refresh-rate-limit tests verify no-save and earlier-rotation cases.
- SC-003 and US2 ordinary-failure scenario: test_function_exhausts_ordinary_retries
  and test_athlete_failure_never_publishes_partial_snapshot. Adapter import failure
  is also covered; existing reauthorization conflict test continues passing.
- git diff --check passed. Reviewed production diff: one ID-set update and a
  guarded best-effort token save; no shared schema or configuration changes.
- No in-scope gaps remain. The other review findings (metadata validation, token
  validation consistency and coherent calendar context) are outside this feature.
