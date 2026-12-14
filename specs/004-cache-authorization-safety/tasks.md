# Tasks

- [x] T001 Specify cache recovery and record the duplicate-policy clarification in specs/004-cache-authorization-safety/spec.md and plan.md.
- [x] T002 [US1] Add corrupt-cache full-refresh and failed-fetch regressions in test_main_script.py.
- [x] T003 [US1] Bypass old cache records during full refresh in main_script.py and verify both modes.
- [x] T004 [US2] Resolve duplicate conflict policy and finish specs/004-cache-authorization-safety/spec.md and plan.md before implementation.
- [x] T005 [US2] Add duplicate authorization regressions in test_main_script.py and implement the clarified rule in main_script.py.
- [x] T006 Update README.md, run the full suite and record convergence evidence in specs/004-cache-authorization-safety/tasks.md.

## Convergence evidence

- US1 / FR-001–003 / SC-001/002: corrupt collection/record fixtures failed before
  the cache branch fix. test_full_refresh_bypasses_corrupt_athlete_records and
  test_failed_full_rebuild_preserves_corrupt_cache_and_snapshot now pass. Existing
  incremental overlap, pagination, empty year and rate-limit tests also pass.
- US2 / FR-004/005 / SC-003: duplicate-selection regressions failed before the helper
  was added. Tests now cover both input orders, identical records, tied expiry,
  mixed integer/string IDs, invalid expiry, selected-token persistence and newer
  concurrent authorization protection. The batch integration test uses the real
  token loader and verifies one fetch/row in full and incremental modes.
- All 43 tests pass with installed requirements, placeholder settings and mocked
  services on local Python 3.14. CI remains Python 3.11. No live service or manual
  refresh was used. git diff --check passes.
- README, spec, plan and implementation agree with the operator's latest-expiry
  choice. Existing ETag concurrency tests pass. No in-scope gaps remain.
- Changes remain local and have not been deployed.
