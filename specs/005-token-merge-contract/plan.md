# Plan

## Design and gates

No change to main_script.py. The Flask app (strava-app spec 001) will write
tokens.json using the rules already implemented here by `has_athlete_identity`,
`select_authorizations`, `parse_token_records` and `save_tokens`. This feature adds
conformance tests shaped like those writes and aligns AGENTS.md §5 with the Flask
app's wording.

- Request volume: unchanged; tests only.
- Partial publication: unchanged; no batch path is modified.
- Shared schema/units/identity/timezones: unchanged. The contract is written down
  in both repositories, not altered.
- Reauthorization races: covered by a new test where the Flask app has replaced a
  stored `"123"` record with an integer `123` record between this Function's read
  and save. The existing refresh-token mismatch check, keyed by string ID, must skip
  the stale refresh.
- Incremental/full testing: the batch-level conformance test runs in both modes
  through the existing TestBatchSafety fixtures.
- Recovery/rollback: nothing to roll back in production; revert the tests or
  documentation if needed.

## Analysis

Existing tests already cover invalid roots, mixed invalid entries, duplicate
selection and CAS retries (spec 004). The gaps are fixtures in the exact shapes the
Flask app now produces:

1. A store whose athlete record the Flask app has just replaced (integer ID where a
   string was before) sitting between unrecognized records and another athlete's
   untouched duplicate pair. `load_tokens` must return one record per athlete with
   the new credentials and the latest-expiry duplicate for the other athlete.
2. The same store through `save_tokens` after a refresh of the other athlete: every
   unrecognized record is preserved as an equal JSON value (moved to the end, as
   today) and the Flask app's new record is untouched.
3. The concurrent reauthorization case above.
4. One batch run over fixture 1 in full and incremental modes: one fetch sequence
   and one leaderboard row per athlete, using the new access token.

SC-003 is verified with `git diff --stat`: only test_main_script.py, AGENTS.md and
specs/ may change.
