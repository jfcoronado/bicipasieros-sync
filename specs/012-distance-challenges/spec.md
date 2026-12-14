# Distance challenges (Reto Navideño)

**Status:** Implemented
**Created:** 2026-11-23
**Sibling spec:** `strava-app/specs/009-christmas-challenge/spec.md`

## Intent

The operator wants a competition for the bicipasiero who rides the most
kilometres between two fixed dates, starting with the Reto Navideño: 1 to 31
December 2026, Panama time. The batch already holds every current-year outdoor
ride, so standings are a new projection of the same data, published in the
existing snapshot.

## User stories

### US1 — Publish challenge standings (P1)

As a community member, I want a ranking of distance ridden during the challenge so
that I can follow who is winning.

Acceptance scenarios:

1. Given a challenge running today (Panama date), when the batch publishes, then
   the snapshot's `challenges` list holds it with its id, name, theme, start and end
   dates and `standings`: one row per athlete with at least one counted ride, with
   rides, kilometres and elevation over the challenge days only, ranked with the
   annual tie rule (spec 007) and carrying the athlete's photo URL.
2. A ride counts when its local start date (`start_date_local`, else `start_date`)
   falls on a challenge day, both ends included.
3. The annual ranking, monthly winners and every other snapshot field are
   unchanged.

### US2 — Announce and keep results (P2)

1. Given a challenge starting within 30 days, then it is published with empty
   standings, so the web app can announce it.
2. Given a challenge that ended within the last 31 days, then it is still
   published. Its standings are those saved by the last complete run on or before
   its last day, and they never change afterwards; this keeps December's results
   after the 1 January cache rolls over to the new year.
3. After those 31 days the challenge is no longer published and its saved standings
   are removed.

## Edge cases

- A run with any athlete failure publishes nothing and saves no standings.
- An athlete who leaves during the challenge drops out of live standings; after
  the end, final standings keep them with a null photo.
- Rides uploaded to Strava after the last run of the final day (11 p.m. Panama) do
  not count.
- No athlete has a counted ride: standings are empty.

## Requirements

- **FR-001** Challenges are defined in code with an id, Spanish name, theme and
  inclusive Panama start/end dates within one calendar year.
- **FR-002** The snapshot MUST include `challenges` (a list, possibly empty).
- **FR-003** Standings rows MUST have `rank`, `athlete_id`, `name`, `activities`,
  `distance` (km, two decimals), `elevation` (m, two decimals) and `photo_url`.
- **FR-004** While a challenge runs, every complete run saves its standings (without
  photos) under the reserved `__challenges__` key of the activity cache.
- **FR-005** After the end date, saved standings MUST be published unchanged.
- **FR-006** The feature MUST NOT add Strava requests.

## Success criteria

- **SC-001** Every athlete with a counted ride appears exactly once in the standings.
- **SC-002** Final standings published in January equal those of the last
  complete December run.
