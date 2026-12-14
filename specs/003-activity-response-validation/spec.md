# Reject malformed activity page responses

## Intent and baseline drift

The activity reader currently accepts falsy non-array JSON as an empty page. During
full reconciliation this can replace valid cached rides with an empty collection and
publish misleading totals. Restore the baseline correctness-before-freshness gate
and FR-011 by treating unexpected activity page shapes as processing errors.

## US1 — Preserve rankings when upstream responses are malformed (P1)

As an operator, I want malformed activity pages to fail synchronization so the last
good rankings remain available. Independent test: run mocked full and incremental
batches against non-array JSON on the first page and after a full page.

- Given null, an object, a string, a number or a boolean as a page response, when
  activities are fetched, then the athlete fails processing instead of returning
  an empty or partial activity list, and no public snapshot is published.
- Given a valid full page followed by malformed JSON structure, when pagination
  continues, then the partial fetch is rejected and no replacement is published.
- Given an empty array, when fetched, then pagination ends successfully, including
  a full reconciliation that legitimately contains zero rides.
- Given valid short/full arrays or HTTP 429, when fetching, then existing pagination,
  filtering, pacing and rate-limit behavior remains.

## Edge cases and scope

Falsy non-arrays include null, false, zero, an empty object and an empty string.
Nonempty non-arrays are also rejected. Validate every page before the empty-page
check. Raw activity field validation, corrupt cached athlete records and duplicate
authorizations are outside this feature. Invalid JSON syntax already raises an error.

## Functional requirements

- FR-001: Every activity page MUST be a JSON array before it is processed or accepted as pagination completion.
- FR-002: A non-array page MUST raise an ordinary processing error without including response contents in the error message.
- FR-003: A malformed page MUST NOT publish a leaderboard snapshot or save that athlete's partially fetched activities.
- FR-004: Empty arrays MUST remain successful pagination completion; valid pagination and rate-limit behavior MUST remain.

## Success criteria

- SC-001: All non-array fixture types fail in both synchronization modes, on the first and a later page, with zero public writes.
- SC-002: Valid empty-array reconciliation publishes zero activities successfully.
- SC-003: Existing pagination, duplicate, rate-limit and failure-publication regression tests pass.
