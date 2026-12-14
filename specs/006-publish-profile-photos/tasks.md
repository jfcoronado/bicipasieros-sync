# Tasks

- [x] T001 Verify in main_script.py that non-athlete keys in the activity cache (`__metadata__`, a new `__photos__`) are never iterated as athletes and survive full reconciliation; record the result in specs/006-publish-profile-photos/plan.md.
- [x] T002 [US1] Add tests in test_main_script.py for `usable_photo_url` (https URL, relative default, default-looking https URL, empty, None, non-string, http).
- [x] T003 [US1] Add `usable_photo_url` in main_script.py and publish `athlete_id` and `photo_url` on every leaderboard row, from the authorization's `athlete.profile` (FR-001, FR-002, FR-004, SC-001).
- [x] T004 [US1] Add tests in test_main_script.py that winner entries in both categories carry the winner's `photo_url`, that entries without a winner are unchanged, that duplicate display names keep their own photos, and that all existing snapshot fields are unchanged (FR-007, SC-003).
- [x] T005 [US1] Add `photo_url` to monthly winner entries in main_script.py after winner selection.
- [x] T006 [US2] Add tests in test_main_script.py: fetch when never refreshed or older than 24 hours; no request within 24 hours; success updates `__photos__` and marks the cache dirty; other errors keep the last known URL without failing the athlete; a rate limit stops the run; `__photos__` survives full refresh; at most one request per athlete per day (FR-003, FR-006, SC-002).
- [x] T007 [US2] Implement `fetch_athlete_profile` and `resolve_photo` in main_script.py using the existing session, timeouts and 429 handling.
- [x] T008 Update AGENTS.md §5 (new `cached_data.json` fields and the reserved `__photos__` key, wording identical to strava-app for shared fields), §3 runtime flow, and README.md behavior details (FR-005).
- [x] T009 Write specs/006-publish-profile-photos/quickstart.md with the operator's count-only placeholder script and the deploy order (this Function first).
- [x] T010 Run the full suite with placeholder settings and `git diff --check`, confirm no secrets or response contents are logged, and record convergence evidence below.

## Convergence evidence

- T001: `__photos__` is safe with the current and the previously deployed code
  (the activity cache is only read by athlete ID); recorded in plan.md.
- US1 / FR-001, FR-002, FR-004, FR-007 / SC-001, SC-003: rows carry `athlete_id`
  and `photo_url`; winners in both categories carry the winner's photo; winnerless
  months keep `{"name": null, "distance": 0}`; duplicate display names keep their
  own photos; placeholder, relative, http, empty and non-string values publish
  `null`; no token values appear in the snapshot. Existing row-equality tests were
  updated only to add the two new fields.
- US2 / FR-003, FR-006 / SC-002: `resolve_photo` fetches when never refreshed, at
  24 hours, or with unusable metadata, and makes no request within 24 hours. Three
  batch runs in one day make one request per athlete; a fourth run 24 hours later
  makes one more each. Failures keep the last known photo, leave the cache
  unchanged and log no response contents. A rate limit stops the run with no
  publication. Refreshes are saved in incremental and full modes, and other
  athletes' `__photos__` entries are kept.
- Implementation preceded its tests in this feature. As a check, the 16 new tests
  were run against the previous main_script.py: all failed (24 errors), then passed
  with the new code.
- Existing activity-sync tests stub the photo request, so their Strava call counts
  and cache-unchanged assertions stay as before; the implementation copies the
  photo map so a failed run never changes the loaded cache.
- FR-005: the "Profile photos" paragraph in AGENTS.md §5 is identical in both
  repositories (checked with `diff`); README and runtime flow updated.
- 63 tests pass with placeholder settings (local Python 3.14; CI 3.11).
  `git diff --check` passes. The only new log line is a fixed-text warning with the
  athlete ID.
- Deployed first (commit 739b7a1, run 36654895939, 63 tests in CI). The next hourly
  run (02:00 UTC) published `photo_url` for all 14 athletes; every URL loads. The
  operator confirmed the photos on the live site.
