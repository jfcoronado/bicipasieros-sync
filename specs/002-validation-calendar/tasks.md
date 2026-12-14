# Tasks

- [x] T001 Record specification, clarifications and constitution checks in specs/002-validation-calendar/spec.md and specs/002-validation-calendar/plan.md.
- [x] T002 [US1] Add malformed cache and refresh metadata regressions in test_main_script.py.
- [x] T003 [US1] Implement cache root/metadata validation in main_script.py and verify recovery.
- [x] T004 [US2] Add mixed credential, invalid root and CAS regressions in test_main_script.py.
- [x] T005 [US2] Share token validation and preserve unrelated records in main_script.py; verify concurrent authorizations.
- [x] T006 [US3] Add month/year crossing regressions in test_main_script.py.
- [x] T007 [US3] Capture and propagate one run calendar in main_script.py; verify both synchronization modes.
- [x] T008 Run all tests and diff checks, and record requirement evidence in specs/002-validation-calendar/tasks.md.
- [x] T009 Document validation and captured-run timestamp behavior in README.md.

## Verification evidence

New tests reproduced all three defects before their respective implementation:
non-object roots failed rebuild assertions; malformed metadata and mixed token rows
raised type errors; month/year crossings used a completion timestamp from the next period.

The full suite passes 32 tests on the temporary Python 3.14 environment with installed
requirements, placeholder settings, and mocked service calls. CI uses Python 3.11;
no live Strava/Azure operations or manual refresh were used.

| Requirement / scenario | Evidence in test_main_script.py |
| --- | --- |
| US1, FR-001, SC-001 cache roots | test_non_object_activity_cache_rebuilds |
| US1, FR-002, SC-001 metadata recovery | test_malformed_metadata_requires_refresh; test_malformed_metadata_batch_rebuilds_and_publishes |
| FR-002 download errors | test_activity_cache_download_errors_propagate |
| Interval and naive-UTC compatibility | test_refresh_interval_boundary_and_naive_utc_compatibility; test_recent_full_refresh_is_not_due |
| US2, FR-003/004, SC-002 mixed records | test_mixed_entries_load_and_save_without_losing_records |
| US2, FR-004, SC-002 concurrency | test_cas_retry_preserves_new_authorizations_and_malformed_entries; test_cas_retry_does_not_overwrite_reauthorized_token |
| US2, FR-005 invalid roots | test_invalid_credential_roots_fail_without_writes |
| Legacy/empty credential inputs | test_legacy_object_and_empty_array_still_load |
| US3, FR-006, SC-003 both modes and boundaries | test_calendar_stays_at_run_instant_across_month_and_year_boundaries; test_next_year_run_filters_previous_year_and_handles_empty_results |
| FR-007, SC-004 identified-athlete failures | test_identified_athlete_missing_credentials_aborts_publication; test_athlete_failure_never_publishes_partial_snapshot |
| SC-004 previous fixes | Existing duplicate, rate-limit, adapter retry and reauthorization tests all pass |

New warnings/errors use fixed messages without record contents. The sibling app.py
reads last_updated for display; no shared format, fields or timezone changed.
The README now describes the captured run instant explicitly. No in-scope remediation
gap remains after the full test pass.

Final production diff review and git diff --check passed. Changes are local and
have not been deployed.
