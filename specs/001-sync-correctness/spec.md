# Synchronization correctness

## Intent and baseline drift

Restore baseline FR-006/FR-008 and SC-002: repeated IDs in fetched rides currently
inflate cached and published totals. Restore FR-012 and SC-004: token persistence
failure during rate-limit handling currently changes the exception and permits retries.
This feature covers these two priority review findings only.

## US1 — Count each fetched ride once (P1)

As a community member, I want repeated upstream records to leave rankings accurate.
Independent test: run mocked full and incremental batches with repeated ride IDs.

- Given repeated IDs within or across fetched pages, when synchronization finishes,
  then each newly fetched ride contributes once to cache, annual totals, and awards.
- Given a cached ride returned in the overlap, when an incremental batch finishes,
  then the cached ride is retained once and repeated new IDs contribute once.
- Given identical upstream data, when another batch runs, then counts and totals remain stable.

## US2 — Stop on rate limits despite persistence failure (P1)

As an operator, I want rate-limited invocations to stop even if saving rotated tokens fails.
Independent test: invoke the Function with mocked rate limiting and failed token storage.

- Given refreshed tokens and a later rate limit, when saving tokens succeeds or fails,
  then the original rate-limit error escapes and no public snapshot is written.
- Given a persistence failure during rate-limit handling, when the Function receives
  the error, then it makes no delayed retry and a credential-free error is logged.
- Given an ordinary batch failure, when the Function runs, then its existing three-attempt policy remains.

## Edge cases

Duplicates can occur on separate pages or during full reconciliation. Existing corrupt
caches with duplicate IDs are repaired by the next successful full reconciliation.
Token refresh itself or activity listing can be rate limited, including after an earlier
athlete rotated credentials. No refreshed tokens means no token-save attempt.

## Requirements

- FR-001: Newly fetched activity IDs MUST contribute at most once per athlete per batch.
- FR-002: Incremental overlap MUST retain existing cached records without duplication.
- FR-003: A rate limit MUST remain observable as the original StravaRateLimitError even if token saving fails.
- FR-004: Refreshed tokens MUST still be saved when possible using existing concurrency controls.
- FR-005: Rate-limited batches MUST NOT publish a snapshot or enter delayed Function retries.
- FR-006: Secondary persistence failure MUST be logged without credential payloads.

## Success criteria

- SC-001: Repeated fetched rides produce the same counts, distances, elevations and awards as unique inputs in both synchronization modes.
- SC-002: A rate-limited invocation makes one batch attempt and zero retry sleeps, with either token-save outcome.
- SC-003: Ordinary failures still exhaust at three attempts, and athlete failures produce zero public writes.

No shared contract, tie-breaking, retention, or credential concurrency policy changes.
