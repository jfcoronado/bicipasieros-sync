# Plan

## US1 design and gates

Move cached-activity retrieval/filtering exclusively into the incremental branch
in main_script.py. Full refresh starts with an empty collection and year-start fetch
bound. Keep publication and full-cache saving after the athlete failure gate.

- Request volume: restores the already-required full fetch for corrupted caches;
  existing pagination/rate-limit bounds remain.
- Partial publication: existing abort gate stays; tests cover ordinary fetch failure
  and rate limit against corrupt old caches.
- Shared schema/units/timezones: unchanged; no sibling migration required.
- Reauthorization: US1 does not touch tokens. US2 uses the same selection on every token CAS read.
- Incremental/full testing: existing overlap tests plus corrupt full-cache fixtures.
- Recovery/rollback: scheduled full refresh repairs records without manual deletion.
  Roll back the localized branch change if necessary; no schema migration.

## Analysis and US2 design

US1 FR-001–003 and SC-001/002 align with baseline reconciliation and no-partial-publication
requirements. US2 FR-004/005 and SC-003 implement the operator's latest-expiry rule.
A shared selection helper indexes valid records by string athlete ID, retains first
athlete position and chooses strictly greater finite numeric expires_at for conflicting
records. Exact duplicates collapse without extra validation. Unorderable conflicting
records raise a fixed ValueError; no raw credentials enter logs. Reuse selection in
load_tokens and on each save_tokens CAS read so a stale duplicate cannot veto a valid
refresh or displace a newer current authorization. Preserve malformed records as before.
No blob fields or stored ID types change, and no sibling schema migration is needed.

US2 reduces fetch volume to one sequence per athlete. Invalid conflicts fail before
fetching/publication. Existing refresh-token mismatch checks and ETag retries remain.
Test both duplicate orders, tied expiry, mixed ID types, invalid expiry, selected-token
refresh persistence, concurrent reauthorization and one batch row in both modes.
Rollback reverts selection along with the cache branch fix; no migration or live
cache deletion is required.
