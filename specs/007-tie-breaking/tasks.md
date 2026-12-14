# Tasks

- [x] T001 Add tests in test_main_script.py for `display_key` (half-up at 0.1 km and 1 m), `fold_name` and `id_key`; confirm they fail first.
- [x] T002 Implement `display_key`, `fold_name` and `id_key` in main_script.py.
- [x] T003 [US1] Add annual ranking tests in test_main_script.py: elevation breaks distance ties; full ties share a rank with the next skipped; three-way ties; all at 0; accent- and case-insensitive names; ID fallback; below-precision differences count as equal; every token permutation publishes the same `data` (FR-001, FR-002, SC-001, SC-002). Confirm they fail first.
- [x] T004 [US1] Replace the annual sort and rank assignment in `batch_process` in main_script.py.
- [x] T005 [US2] Add monthly tie tests in test_main_script.py: other category, then name, then ID; uniqueness first; order independence (FR-003). Confirm they fail first.
- [x] T006 [US2] Replace the `max()` selection in `compute_monthly_leaders_for_all_unique` in main_script.py.
- [x] T007 Update AGENTS.md §5 (the tie rule, identical to strava-app; `rank` may repeat) and §9 (remove the two tie items), and README.md behavior details (FR-004, FR-005).
- [x] T008 Run the full suite with placeholder settings and `git diff --check`, and record evidence below. Deploy only after strava-app spec 005 is live.

## Convergence evidence

- Test-first: T001's helper tests failed (10 errors) before T002; T003's ranking
  tests failed (8 failures, including 5 of 6 token orders publishing a different
  ranking) before T004; T005's monthly tests failed (4 failures) before T006. Two
  monthly tests first passed by coincidence, because raw metres favored the same
  athlete; they were rewritten so the rule is what decides.
- US1 / FR-001, FR-002 / SC-001, SC-002: a fixture covers elevation breaking a
  distance tie, differences below display precision (7.61 vs 7.64 km; 70.4 vs
  69.6 m), accents in names, all at 0, a three-way tie across the podium and equal
  names falling back to athlete ID. Ranks come out 1, 2, 3, 3, 5, 5, 7, 7; published
  precision is unchanged; reversed and five shuffled token orders publish identical
  data.
- US2 / FR-003: monthly ties are decided by the other category as shown, then name,
  then ID; uniqueness still applies first; the result is independent of input
  order.
- FR-004: only order, `rank` repetition and tied winners change; existing tests
  pass unchanged.
- FR-005: AGENTS.md §5 carries the tie paragraph identical to strava-app (checked
  with `diff`); both §9 tie items are removed; README updated. The completed-specs
  line, which had not been updated for spec 006, now lists 006 and 007.
- 75 tests pass with placeholder settings; `git diff --check` passes.
- Deploy only after strava-app spec 005 is live.
- Deployed (commit fa9c5cd, CI green, 03:12 UTC). 2026-09-30 13:39 UTC live check: the 8:00 a.m. Panama snapshot (published after the Function deploy at 03:12 UTC) renders 14 athletes ranked 1–14 in descending distance, all with photos; no real ties exist yet, so shared ranks are not visible live. `/athlete_of_the_month` renders the spec 004 structure with the category switch.
