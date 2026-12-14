# Cache recovery and unique athlete authorizations

## Intent and baseline drift

Full reconciliation currently reads cached athlete records before discarding them,
so corrupt derived records can prevent recovery. Duplicate authorization records
currently process and publish the same athlete more than once, violating baseline
SC-001. This feature restores cache recovery and one entry per athlete.

## US1 — Rebuild without reading corrupt athlete records (P1)

As an operator, I want full reconciliation to recover from corrupt athlete caches.
Independent test: seed unusable athlete collections and run a mocked full batch.

- Given full reconciliation is due and old athlete records are malformed, when the
  batch runs, then it fetches from the start of the Panama year and replaces them.
- Given the rebuild fetch fails or is rate limited, when the batch exits, then it
  does not replace the old activity cache or publish a new snapshot.
- Given recent refresh metadata, when incremental synchronization runs, then its
  existing filtering and overlap behavior remains.

## US2 — Process each authorized athlete once (P1)

As a community member, I want one leaderboard entry per athlete.
Independent test: load duplicate authorization fixtures and run a mocked batch.

- Given identical authorization records for one athlete, when loaded, then that
  athlete is fetched and published once.
- Given conflicting authorization records for one athlete, when loaded, then the
  record with the latest expires_at is selected regardless of array order.
- Given concurrent reauthorization during saving, then existing ETag and refresh-token
  checks protect the selected current authorization.

## Clarification

Resolved by the operator: use the record with the latest expires_at. Preserve the
first occurrence for equal expiry values and retain first-athlete order in rankings.
Compare identities as string IDs, as used by the activity cache, without changing
stored ID types. Exact duplicate records need no expiry comparison. Conflicting
records with missing, nonnumeric or nonfinite expiry cannot be ordered and fail
explicitly without token/public writes. Single-record validation remains unchanged.
Malformed-record preservation and shared token ETag concurrency rules remain.

## Requirements

- FR-001: Full synchronization MUST bypass old per-athlete cache records before fetching.
- FR-002: Failed full synchronization MUST NOT write activity caches or public snapshots.
- FR-003: Incremental synchronization MUST retain its existing overlap behavior.
- FR-004: Identical duplicate authorizations MUST produce one fetch sequence and one leaderboard row per athlete.
- FR-005: Conflicting duplicates MUST select the latest expires_at, consistently during loading and conditional saving.

## Success criteria

- SC-001: Null/scalar collections and malformed cached records are replaced successfully by full reconciliation in tests.
- SC-002: Fetch failures and rate limits during rebuild result in zero activity-cache/public writes.
- SC-003: Duplicate authorization fixtures produce one row per athlete under the clarified policy.

## Edge cases

Missing athlete cache, null/list/scalar collections, entries missing timestamps,
empty upstream year, repeated identical records, conflicting credentials, legacy
single-token roots and equivalent integer/string IDs. No credential removal or
raw activity repair is introduced.
