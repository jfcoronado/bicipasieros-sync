# Implementation plan

## Context and constitution checks

Direct Python changes in main_script.py and isolated unittest coverage in
test_main_script.py. The existing Function adapter remains the integration boundary.
The observed drift is resolved by restoring baseline behavior as specified in spec.md.

- Request volume: deduplication adds no requests; preserving rate-limit errors removes unintended retries.
- Partial publication: existing abort behavior remains; regression tests assert zero snapshot writes.
- Shared contracts: blob fields, units, identity and timestamp semantics remain unchanged; no sibling implementation is needed.
- Reauthorization: save_tokens and its ETag/refresh-token conflict checks remain unchanged.
- Incremental/full paths: test duplicate responses in both, overlap bounds, repeat runs and full replacement.
- Credential safety: log a fixed persistence failure message without exception text or token data.

## Design

Add each appended activity ID to the merge's existing_ids set. Preserve current
first-encounter behavior and periodic reconciliation of previously polluted caches.
Wrap only the rate-limit handler's best-effort save_tokens call in an exception
handler, log secondary failure, then re-raise the original rate-limit exception.

## Verification

Freeze time and mock Azure clients, Strava responses and sleeping. Use real installed
dependencies for imports. Exercise batch publication, duplicate IDs across pagination,
full/incremental fetch bounds, missing metrics, repeat runs, ordinary athlete failure,
rate limits at refresh/listing, adapter retry exhaustion and import failure.
Run python -m unittest test_main_script -v with placeholder environment settings.

## Migration, rollback and recovery

No schema or configuration migration. Deploy through the existing workflow. Existing
duplicate cached records disappear at the next successful scheduled full refresh;
do not run destructive manual refresh as verification. Rollback the two localized
code changes if required, recognizing that rollback restores the defects. Failed
token persistence remains logged for operator investigation; the next scheduled
invocation retries normal processing with stored authorization state.

## Preimplementation analysis

US1 maps to FR-001/002 and SC-001; US2 maps to FR-003–006 and SC-002/003.
Both stories align with baseline FR-006/008/010/011/012/015. No unresolved policy
decision is required, and no shared consumer contract changes.
