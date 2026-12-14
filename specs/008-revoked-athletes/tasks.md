# Tasks

- [x] T001 [US1] Add tests in test_main_script.py for revocation signals: 401 from activities and profile, 401 and invalid-refresh-token 400 from the token endpoint raise `StravaAuthorizationRevoked`; other 400s and 5xx do not (FR-002). Confirm they fail.
- [x] T002 [US1] Implement `StravaAuthorizationRevoked` in main_script.py and raise it from `refresh_access_token`, `get_activities` and `fetch_athlete_profile`; re-raise in `resolve_photo`.
- [x] T003 [US1] Add batch tests in test_main_script.py: one revoked athlete is skipped and the snapshot publishes the rest in full and incremental modes; transient failures still abort; mass revocation (at least 2 and over half) aborts with no deletion or publication; logs contain no token values (FR-001, FR-003, FR-004, FR-010, SC-001–SC-003). Confirm they fail.
- [x] T004 [US1] Handle the exception and the safety rule in `batch_process` in main_script.py.
- [x] T005 [US2] Add tests in test_main_script.py for `remove_revoked_tokens` (removes all records for the ID, keeps a concurrent reauthorization, preserves unrecognized records, ETag retry) and for cache, photo and orphan deletion in both modes; a reauthorized athlete is processed again (FR-005, FR-007, SC-004). Confirm they fail.
- [x] T006 [US2] Implement token removal, cache and photo deletion and orphan pruning in main_script.py.
- [x] T007 [US3] Add tests in test_main_script.py for final winners: the 7-day boundary in Panama time, frozen months unchanged after data changes, a departed winner keeps name and value with a null photo, final winners count toward uniqueness, backfill matches today's output, `__winners__` survives full refresh, previous-year entries dropped (FR-008, FR-009, SC-005). Confirm they fail.
- [x] T008 [US3] Implement `__winners__` and the `final` handling in main_script.py.
- [x] T009 Update AGENTS.md (§3 runtime flow, §5 activity cache keys and final winners, §9 resolved) and README.md; update the identical §5 paragraph in ../strava-app/AGENTS.md (FR-006, FR-011).
- [x] T010 Run the full suite and `git diff --check`, record evidence below, deploy, and confirm the next run publishes normally.

## Convergence evidence

- Test-first throughout: each group of tests failed before its code (T001: 4
  errors; T003: 4 failures and 4 errors; T005: 8 errors; T007: 3 failures and 5
  errors), then passed.
- US1 / FR-001–FR-004, FR-010 / SC-001–SC-003: 401 on activities, profile or the
  token endpoint, and a 400 invalid-refresh-token response, raise
  `StravaAuthorizationRevoked`; other 400s, 403 and 5xx stay ordinary errors. A
  revoked athlete is skipped and the others publish in full and incremental modes;
  a transient failure still aborts publication; two or more revocations covering
  over half the athletes stop the run with no deletion or publication, while one
  of one and two of four are handled normally. Logs name the athlete ID only.
- US2 / FR-005, FR-007 / SC-004: `remove_revoked_tokens` removes every record for
  the athlete (duplicates and integer/string IDs), keeps other records in order,
  keeps a concurrent reauthorization, retries on an ETag conflict and writes
  nothing when already gone. The batch deletes the athlete's cached activities and
  photo in both modes, prunes cache entries of athletes without a token record, and
  a reconnected athlete is fetched from the start of the year.
- US3 / FR-008, FR-009 / SC-005: months become final at 00:00 Panama time 7 days
  after they end; stored final winners are published unchanged and count toward
  uniqueness; a final month with no remaining activity stays published; a departed
  winner keeps `athlete_id`, name and value with `photo_url` null; the first run
  backfills final months with identical published output; months in the grace
  period are recomputed; previous-year entries are dropped; `__winners__` survives
  full refresh. Added during implementation: a run with a transient athlete
  failure never freezes months, so a missing athlete cannot shape final results.
- A spec 006 test that kept a photo entry for an athlete without a token now gives
  that athlete a token, because spec 008 prunes orphaned photo entries.
- FR-006, FR-011: §9 question resolved; the "Final winners" paragraph is identical
  in both `AGENTS.md` files (diff); runtime flow, cache keys, manual-refresh note and
  README updated.
- 98 tests pass with placeholder settings (local Python 3.14; CI 3.11);
  `git diff --check` passes in both repositories.
- T010: commit 543c365 deployed (run 36740852507, 98 tests in CI) at 16:00:45 UTC;
  the web app's AGENTS.md paragraph deployed as dbef012 (148 tests). The first run
  on the new code (17:00 UTC, 12:00 p.m. Panama) published normally: 14 athletes
  ranked 1–14, all with photos. The live monthly page's winners (featured August
  and January–July, both categories) are identical to a snapshot taken before the
  deploy, so the backfill froze today's results unchanged. `__winners__` itself was
  not inspected, since that would need storage access; its effect is covered by the
  batch tests.
