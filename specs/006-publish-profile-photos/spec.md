# Publish athlete profile photos

**Status:** Implemented
**Created:** 2026-09-30
**Primary spec:** `strava-app/specs/003-strava-profile-photos/spec.md`

## Intent

The Flask app wants to show each athlete's Strava profile picture. Only this
Function reads `tokens.json`, where the authorization payload stores the
athlete's `profile` and `profile_medium` URLs, so this Function must publish a
photo URL in `cached_data.json`. This is an additive contract change: new optional
fields that the current Flask release ignores.

## US1 — Publish a photo URL per athlete (P1)

As a community member, I want the ranking to include each athlete's photo.
Independent test: seed tokens with photo fields and run a mocked batch.

- Given an authorization with a usable `profile` URL, when the batch publishes,
  then that athlete's leaderboard row includes `athlete_id` and `photo_url`.
- Given no usable URL (missing, empty, not `https://`, or Strava's default
  placeholder), then `photo_url` is `null`.
- Given duplicate display names, then each row carries its own athlete's photo.
- Given a monthly winner (distance or elevation), then its entry carries the
  winner's `photo_url` (or `null`); entries without a winner are unchanged.

## US2 — Keep photos current (P2)

As an athlete, I want a changed Strava picture to appear within a day.

- Given an athlete whose photo was last refreshed more than a day ago (or never),
  when the batch runs, then it fetches the athlete's current profile once and
  publishes the current photo URL.
- Given a photo refreshed within the last day, then no extra request is made.
- Given a rate limit during a photo fetch, then the existing rate-limit behavior
  applies (the run stops without ordinary retries).
- Given any other photo-fetch failure, then the last known photo URL is published
  and the batch continues.

## Requirements

- FR-001: Leaderboard rows MUST gain `athlete_id` (string) and `photo_url`
  (string or `null`); all existing fields are unchanged.
- FR-002: Only absolute `https://` URLs other than Strava's default placeholder are
  published.
- FR-003: Photo problems MUST NOT fail athlete processing or publication; a Strava
  rate limit keeps its existing meaning (stop the run until the next schedule).
- FR-004: No token values or other token fields may be published.
- FR-005: `AGENTS.md` §5 MUST document the new fields identically to strava-app.
- FR-006: Each athlete's current profile MUST be fetched at most once per day.
- FR-007: Monthly winner entries (both categories) MUST carry `photo_url`.

## Success criteria

- SC-001: Every athlete with a usable photo in their authorization has a
  non-null `photo_url` in the next snapshot.
- SC-002: Photo refresh adds at most one Strava request per athlete per day.
- SC-003: Publication behavior is unchanged when every photo is missing.

## Edge cases

Legacy token records without photo fields, athletes whose photo changed after
authorization, revoked access, rate limits during a photo fetch, and snapshots
read by the previous Flask release.

## Clarification

Resolved by the operator on 2026-09-30 (full record in the primary spec): refresh
photos once per day; monthly winner entries carry photos too.
