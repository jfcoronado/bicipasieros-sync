# Resilient validation and a coherent run calendar

## Intent and baseline drift

Malformed metadata currently crashes instead of causing reconciliation (baseline
FR-009). Token readers skip some invalid records that subsequently crash credential
persistence. Independent clock reads can disagree about the calendar of one batch,
contrary to the baseline calendar-boundary edge case. This feature resolves those
three review findings while retaining shared blob formats and concurrency rules.

## US1 — Recover from malformed cache metadata (P1)

As an operator, I want unusable derived cache metadata to cause a rebuild.
Independent test: load malformed cache roots/metadata and run a mocked batch.

- Given a valid JSON cache with a non-object root, when loaded, then it is treated
  as empty and a rebuild warning is emitted.
- Given missing or non-object metadata, or an invalid refresh timestamp, when the
  batch runs, then it performs full reconciliation and writes valid UTC metadata.
- Given an Azure download failure, when loading, then the error remains observable.

## US2 — Persist valid credentials alongside malformed entries (P1)

As an operator, I want malformed unrelated records not to block valid token updates.
Independent test: load and conditionally save a mixed token array with a mocked ETag conflict.

- Given mixed valid and malformed records, when loading, then only records with
  usable athlete identity are selected for processing.
- Given that same array, when saving a refreshed token, then unrelated malformed
  records are preserved and valid concurrent authorizations are retained.
- Given a concurrent reauthorization, when a conditional write retries, then its
  new refresh token is not replaced by the stale update.
- Given a root other than an array or legacy object, when loading or saving, then
  processing fails explicitly without overwriting the credential blob.

## US3 — Keep one calendar throughout a run (P1)

As a community member, I want a run spanning midnight to publish coherent rankings.
Independent test: advance a mocked clock across month/year boundaries during fetching.

- Given a run crossing a Panama month or year boundary, when it publishes, then
  fetch year, cached-year filtering, excluded month and publication timestamp all
  describe the calendar instant captured for that run.
- Given full reconciliation, when metadata is written, then its UTC instant matches
  that run context, while the display timestamp retains its Panama format.

## Clarifications and scope

Usable identity means an athlete object containing an integer (excluding booleans)
or nonblank string ID. IDs retain their existing type in token storage. Other
credential/profile validation remains in athlete processing: an identified athlete
with missing credentials must fail the batch, not silently disappear from rankings.
Malformed records are preserved in storage, not deleted; no retention policy is
introduced. Duplicate usable IDs retain the existing save merge behavior.
Legacy single objects remain accepted. Existing timezone-naive refresh timestamps
continue to be interpreted as UTC. The run timestamp represents its captured
calendar context; the displayed timezone, format and blob schema remain unchanged.

## Edge cases

Null/list/scalar roots and metadata, invalid timestamp types, exact refresh interval,
empty token arrays, legacy objects, null/list athlete fields, unhashable IDs, invalid
records mixed with concurrent new athletes, ordinary failed athletes, and rate limits.

## Functional requirements

- FR-001: Non-object activity-cache roots MUST rebuild with a warning.
- FR-002: Unusable refresh metadata MUST cause full reconciliation; storage failures MUST propagate.
- FR-003: Token load and save MUST use the same identity eligibility rules.
- FR-004: Saving MUST preserve unrelated malformed records and existing ETag/refresh-token conflict protections.
- FR-005: Invalid credential root types MUST fail without credential writes.
- FR-006: All batch calendar decisions and snapshot timestamps MUST derive from one captured instant.
- FR-007: No failed athlete batch MUST publish a partial snapshot; new validation logs MUST exclude record contents.

## Success criteria

- SC-001: Every malformed root/metadata fixture recovers through a successful full rebuild without live services.
- SC-002: Mixed-record updates succeed, preserve unrelated records, and never overwrite concurrent reauthorization in tests.
- SC-003: Month/year crossing tests in both modes produce the same calendar-dependent output as a run whose clock stays at the captured instant.
- SC-004: Existing rate-limit, duplicate, failure-publication and concurrency regression tests continue to pass.
