# Tasks

- [x] T001 [US1] Add conformance tests in test_main_script.py for a Flask-written store: integer ID replacing a stored string ID, unrecognized records, and another athlete's untouched duplicates, through `load_tokens`, `save_tokens` and the concurrent-reauthorization path (plan analysis items 1–3).
- [x] T002 [US1] Add a batch conformance test in test_main_script.py over the same store in full and incremental modes, asserting one fetch sequence and one row per athlete using the new access token (plan item 4). Run the full suite.
- [x] T003 Update AGENTS.md §5 `tokens.json` rules to match strava-app AGENTS.md §5 and remove the §9 cross-app drift note, together with strava-app spec 001 T011–T012.
- [x] T004 Confirm with `git diff --stat` that only test_main_script.py, AGENTS.md and specs/ changed (SC-003), run `git diff --check`, and record convergence evidence below.

## Convergence evidence

- US1 / FR-001, FR-002 / SC-001, SC-002: four conformance tests pass. A
  Flask-written store (integer ID where a string was, unrecognized records,
  another athlete's duplicate pair) loads one record per athlete with the web
  app's credentials; a refresh save keeps the web record and preserves the
  unrecognized records as equal values; a stale refresh keyed `"123"` is skipped
  after the web app wrote `123`; a batch in full and incremental modes fetches
  once per athlete with the new access token and publishes two rows.
- SC-003: `git diff --stat` shows only test_main_script.py, AGENTS.md and specs/.
  main_script.py is unchanged.
- FR-003: AGENTS.md §5 shared-rules list is identical to strava-app AGENTS.md §5
  (verified with `diff`); the §9 drift note is removed.
- All 47 tests pass with placeholder settings and mocked services on local
  Python 3.14; CI uses 3.11. `git diff --check` passes.
- Not yet deployed; no Function behavior changes, so deploy order is free.
