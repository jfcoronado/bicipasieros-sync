# Plan

## Detecting revocation

New exception `StravaAuthorizationRevoked(RuntimeError)`, raised only on a clear
signal (FR-002):

- `get_activities` and `fetch_athlete_profile`: HTTP 401.
- `refresh_access_token`: HTTP 401, or HTTP 400 whose JSON `errors` contain an entry
  with `resource == "RefreshToken"` and `code == "invalid"`. Strava's docs do not
  specify the refresh response for a revoked athlete; this is the documented shape of
  its invalid-refresh-token error. Any other 400 stays an ordinary failure.
- `resolve_photo` re-raises `StravaAuthorizationRevoked` like a rate limit, instead
  of keeping the last known photo.

In `batch_process`, `except StravaAuthorizationRevoked` comes before the generic
handler. It records `(athlete_id, refresh_token_used)` in `revoked`, logs "Athlete
{id} revoked access; removing their data" (no token values), and continues: the
athlete joins neither `processing_errors` nor the snapshot (FR-001, FR-003, FR-004).

## Safety rule (FR-010)

After the loop, if `len(revoked) >= 2` and `len(revoked) * 2 > len(tokens)`, raise
before any deletion or publication. The message names the count only. This covers a
rotated client secret or a Strava-side outage that answers 401 to everyone.
Refreshed tokens of other athletes are still saved first, as on a rate limit.

## Deleting a revoked athlete (FR-007)

- **Tokens:** new `remove_revoked_tokens(revoked)` using the same ETag loop as
  `save_tokens`. For each revoked ID, if the selected current record's
  `refresh_token` still equals the one used in this run, remove every record with
  that ID (duplicates included). Otherwise a reauthorization replaced it, so keep it
  and log that. Unrecognized records are preserved, as today.
- **Activity cache:** delete the athlete's key and their `__photos__` entry and mark
  the cache dirty. In a full refresh the cache is saved only on success, as today.
- **Orphans:** on every successful run, remove activity-cache and `__photos__`
  entries for athlete IDs that no longer have a token record. This makes deletion
  converge even if a run stops between the token and cache writes, and also cleans
  up athletes removed by hand.

Order: token removal (after the safety rule), then the cache save, then
publication. If publication is aborted by another athlete's transient failure, the
deletions still stand, because they don't depend on the snapshot.

## Final monthly winners (FR-008, FR-009, SC-005)

- New reserved activity-cache key `__winners__`:
  `{"2026-08": {"distance": {...}, "elevation": {...}}}`. Entries are stored
  without `photo_url`, in the published shape (`athlete_id`, `name`, value, or the
  existing no-winner shape).
- A month is final when `now_panama >= first day of the next month + 7 days`.
- `compute_monthly_leaders_for_all_unique` gains a `final` argument. It walks the
  union of final months and months with activity in chronological order. For a
  final month it uses the stored entries and adds their winners (including departed
  IDs) to the already-won sets. Other months are computed as today. It returns the
  newly final months so `batch_process` can store them and mark the cache dirty.
- Publication attaches `photo_url` from current athletes' photos, so a departed
  winner gets `null`.
- Only current-year months are kept in `__winners__`; earlier years are dropped at the
  first run of a new year.
- Backfill: the first run after deploy freezes every month that ended 7 or more
  days ago from today's computation, so published history does not change.
- `manual_full_refresh.py` deletes the whole activity cache and with it
  `__winners__`; the next run re-freezes from current data. This is documented as a
  known effect.

## Gates

- **Request volume:** unchanged.
- **Partial or misleading data:** only clear revocations are skipped; transient
  failures still block publication; mass revocation is refused.
- **Shared schema:** unchanged shape. The semantics (final winners, null photo for
  departed winners) are documented in both `AGENTS.md` §5. The web app needs no code
  change.
- **Races with reauthorization:** removal is conditional on the refresh token
  still matching, under an ETag.
- **Incremental and full paths:** both tested for revocation, deletion and
  `__winners__` preservation.
- **Rollback:** revert. The deleted athletes' data cannot be restored; they would
  reconnect. Leftover `__winners__` is ignored by the previous release, which never
  iterates cache keys (spec 006 T001).
