# Plan

## Design

### Where photos come from

1. At authorization, the Flask app stores Strava's summary athlete in `tokens.json`,
   including `athlete.profile` (large, about 124 px) and `athlete.profile_medium`.
   Use `profile`: avatars render at up to 112 px.
2. Once per day per athlete, the batch calls `GET /api/v3/athlete` with that
   athlete's access token (summary representation; the existing `read` scope
   suffices) and takes `profile` from the response.

### Where refresh state lives

Photo refresh state goes in the Function-private `activities_cache.json`, under a
new reserved key `__photos__`:

```json
"__photos__": {"123": {"url": "https://…/large.jpg", "refreshed_at": "2026-09-30T14:00:00+00:00"}}
```

`tokens.json` is never written for photos. That keeps the credential store's
concurrency rules untouched, and a photo can never cause a token conflict.
`__photos__` is reserved like `__metadata__`: never treated as an athlete. Full
reconciliation keeps it, because it replaces only athlete keys and
`__metadata__`.

### Selection per athlete (`resolve_photo`)

- If `__photos__[id].refreshed_at` is less than 24 hours old, use the cached URL
  (no request).
- Otherwise fetch the current profile. On success, cache the URL and the time and
  mark the cache dirty. On `StravaRateLimitError`, re-raise (existing stop
  behavior). On any other error, log without response contents and fall back to
  the cached URL, else the authorization's `athlete.profile`; do not update
  `refreshed_at`, so the next run retries.
- `usable_photo_url(value)` returns the value only if it is a string starting
  with `https://` whose path does not end in `avatar/athlete/large.png` or
  `avatar/athlete/medium.png` (Strava's default placeholder). Otherwise `None`.
  The relative default value some records carry fails the `https://` rule anyway.

The photo request runs after the athlete's activity fetch, using the same access
token. Its failure never adds the athlete to `processing_errors` (FR-003).

### Publication

- Each leaderboard row gains `athlete_id` (string, already computed as the cache
  key) and `photo_url` (string or `null`).
- After `compute_monthly_leaders_for_all_unique`, each winner entry with an
  `athlete_id` gains `photo_url` from the same per-athlete map; entries without a
  winner keep their current shape.
- Existing fields, order, units and rounding are unchanged. The current Flask
  release ignores unknown fields, so the Function can deploy first.

### Saving the cache

Today the activity cache is saved when `cache_dirty` (incremental) or after a
successful full refresh. A photo refresh sets `cache_dirty`, so it is saved by the
existing paths. On an athlete failure the incremental save still happens before
the publication abort, as today; this persists photo refreshes and avoids
repeating their requests.

## Gates

- **Request volume:** at most one extra request per athlete per 24 hours (14/day
  today, against a read limit of 100 per 15 minutes and 1,000 per day). The first
  run after deploy refreshes all athletes at once (14 requests), which is within the
  15-minute limit.
- **Partial or misleading data:** photo failures publish the last known URL or
  `null`; they never block publication. A rate limit keeps its stop semantics.
- **Shared schema:** additive fields in `cached_data.json` (`athlete_id`,
  `photo_url` on rows; `photo_url` on winners), documented in both `AGENTS.md` §5.
  No unit, identity or time-zone change. `activities_cache.json` gains the reserved
  `__photos__` key (Function-private).
- **Reauthorization race:** none. `tokens.json` is only read for photos.
- **Incremental and full paths:** tests cover photo refresh in both modes and
  confirm full reconciliation keeps `__photos__`.
- **Recovery and rollback:** reverting stops publishing the new fields; the Flask
  app falls back to storage photos and initials. A leftover `__photos__` key is
  harmless to the previous release, which ignores non-athlete keys it never
  requests by ID.

T001 result (2026-09-30): `main_script.py` reads the activity cache only by
athlete ID (`activities_cache.get(athlete_id)`), writes athlete keys and
`__metadata__`, and never iterates its keys; the deployed release behaves the
same. `__photos__` therefore survives incremental runs, full reconciliation and a
rollback. `manual_full_refresh.py` deletes the whole blob, which only causes every
photo to be fetched again on the next run.

## Placeholder check (operator, optional)

To confirm what Strava's default photo looks like in real records without exposing
secrets, the operator can run a one-off script with the Function's settings. It
prints only counts of `athlete.profile` shapes (https URL, default-looking URL,
relative value, missing) and never prints values. `quickstart.md` gives the
script. The rules above are safe whatever the result.
