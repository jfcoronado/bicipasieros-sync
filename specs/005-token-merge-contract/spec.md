# Shared tokens.json contract conformance

**Status:** Implemented
**Created:** 2026-09-29
**Primary spec:** `strava-app/specs/001-token-merge-contract/spec.md`

## Intent and baseline drift

The Flask app's authorization merge does not follow the `tokens.json` rules this
Function applies (specs 002 and 004): it fails on records without a usable athlete
ID, compares raw rather than string IDs, and leaves stale duplicates. The sibling
feature `strava-app` 001 changes the Flask app to follow those rules. This Function
needs no behavior change; this feature records the coordinated contract here and
adds tests proving the Function reads the Flask app's new output correctly.

## US1 — Use the credentials the web app just saved (P1)

As a community member who just authorized, I want the next synchronization run to
use my new credentials so that I appear in the ranking.
Independent test: seed token stores shaped like the Flask app's new writes and run
the mocked loader, save and batch paths.

- Given the Flask app replaced an athlete stored as `"123"` with a new record whose
  ID is `123`, when the batch loads tokens, then it processes that athlete once with
  the new credentials.
- Given the Flask app saved an authorization next to records without a usable
  athlete ID, when the batch loads and later saves tokens, then it skips those
  records for processing and preserves them unchanged.
- Given the Flask app left duplicates for another athlete untouched, when the batch
  runs, then it selects that athlete's record by the existing latest-`expires_at`
  rule, unchanged from spec 004.
- Given the Flask app reauthorizes an athlete between this Function's token read and
  its save, when the Function saves refreshed tokens, then the newer authorization is
  kept, unchanged from spec 004.

## Clarification

Resolved by the operator on 2026-09-29 (recorded in full in the primary spec): the
Flask app replaces all of the reauthorizing athlete's records with the single new
record at the first one's position, leaves other athletes' duplicates for this
Function to collapse, and refuses to write when the stored root is unusable. This
Function records the contract with conformance tests only.

## Requirements

- FR-001: The Function MUST continue to apply its existing usable-ID, string-identity,
  unrecognized-record preservation and duplicate-selection rules without change.
- FR-002: Tests MUST cover token stores in the shapes the Flask app now writes.
- FR-003: `AGENTS.md` §5 MUST describe the same `tokens.json` rules as the Flask app's
  `AGENTS.md` §5, and the cross-app drift note in §9 MUST be removed in the same
  change that implements strava-app spec 001.

## Success criteria

- SC-001: Every conformance fixture produces one processed record per athlete, using
  the credentials the Flask app wrote last.
- SC-002: Unrecognized records are byte-for-byte equivalent JSON values after a
  Function token save.
- SC-003: No Function source file other than tests and documentation changes.

## Edge cases

Integer and string IDs for one athlete, unrecognized records that are not objects,
a legacy single-object root rewritten as an array by the Flask app, and a concurrent
reauthorization during a Function token save. Deployment order is unconstrained
because the Function's behavior does not change.
