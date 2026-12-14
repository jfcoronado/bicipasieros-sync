# Plan: Distance challenges

## Design

- `CHALLENGES` in `main_script.py` holds the Reto Navideño (`navidad-2026`,
  2026-12-01 to 2026-12-31, theme `navidad`). Adding a future challenge is one entry.
- `visible_challenges(today)` keeps challenges from 30 days before their start to
  31 days after their end.
- In the athlete loop, `challenge_totals` sums the athlete's already-merged
  current-year rides on challenge days; athletes with at least one ride become rows.
- After the loop, each visible challenge is published from saved standings when it
  has ended and `__challenges__` holds them; otherwise from the live rows ranked by
  `rank_athletes` (spec 007). Running challenges are saved on complete runs only,
  the same guard as final monthly winners (spec 008). Photos are added at
  publication from this run's photos.

## Constitution gates

- **Strava volume:** none added; standings reuse cached and fetched rides.
- **Partial data:** a failed run neither publishes nor saves standings.
- **Shared contract:** adds the optional `challenges` field; the deployed web app
  ignores unknown fields, so either app can deploy first. Deploy the Function first
  so the page has data when it ships.
- **Reauthorization races:** none; tokens are untouched.
- **Incremental and full refresh:** both paths are tested.
- **Rollback:** revert the commit. `__challenges__` is ignored by older code.
  `manual_full_refresh.py` deletes saved standings; while the challenge runs the
  next run re-saves them, but after it ends they are lost.
