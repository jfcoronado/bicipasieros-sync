# Strava webhooks

**Status:** Implemented
**Created:** 2026-11-29
**Sibling spec:** none (the web app and the published snapshot are unchanged)

## Intent

The leaderboard polls every athlete hourly and reconciles the year weekly. So a
deleted or edited ride keeps counting for up to 7 days (Strava's API policy 6.3
asks for deletions within 48 hours), a ride uploaded late with a start earlier
than the latest cached ride waits for the weekly rebuild, and new rides take up
to an hour. Strava webhooks push these changes. The operator chose the free
setup: the receiver runs in this Linux Consumption Function App, kept warm by a
5-minute timer (the web app is on the Free F1 plan, without Always On).

## User stories

### US1 — Rides reach the leaderboard within minutes (P1)

1. Given a webhook event for a created or updated activity of an authorized
   athlete, when the next run starts, then the activity is read from Strava with
   that athlete's token and the leaderboard is published with it included if it
   is an outdoor ride of that athlete in the current year, and excluded otherwise.
2. Given an event for a deleted activity, then Strava is asked for it and it is
   removed when Strava no longer returns it (404 or 403).
3. Rides of athletes without events are taken from the cache with no Strava
   request, no token refresh and no photo refresh.

### US2 — Revocations are applied within minutes (P1)

1. Given a deauthorization event, then the athlete's token is refreshed at once;
   if Strava rejects it, the athlete is removed as in spec 008; otherwise the
   event is ignored.

### US3 — The receiver answers Strava in time (P1)

1. A subscription check (`GET` with `hub.mode=subscribe`, `hub.challenge`,
   `hub.verify_token`) is answered with `{"hub.challenge": ...}` only when the
   verify token matches `STRAVA_WEBHOOK_VERIFY_TOKEN`; otherwise 403.
2. An event `POST` is validated and saved as one blob, with no Strava request.
   Malformed events get 400; ignored ones (other subscription, athlete updates
   other than a deauthorization) get 200 unsaved; a storage failure gets 500 so
   Strava retries.

## Edge cases

- Events from athletes without a token record, unreadable events and events older
  than 7 days are discarded. One run reads at most 100 activities; the rest wait.
- Repeated events for one activity are read once per run.
- A failed event is kept for the next run and does not stop publication, but that
  run saves no final winners or challenge standings.
- A rate limit stops the run; no events are deleted.
- A forged event cannot add another athlete's ride or remove a ride Strava still
  returns.

## Requirements

- **FR-001** The timer MUST fire every 5 minutes; the run starting in the first
  5 minutes of a Panama hour divisible by `POLL_INTERVAL_HOURS` (default 1) polls
  as before, including the due full refresh. Retries of a run keep its decision.
- **FR-002** A run that does not poll and has no pending events MUST NOT read
  tokens, contact Strava or write blobs.
- **FR-003** Athletes not yet in the activity cache are fetched in any run that
  proceeds, so new athletes are not published with zero rides.
- **FR-004** Events are deleted only after the snapshot is published.
- **FR-005** The webhook settings are optional: without them the Function polls
  as before.
- **FR-006** The published snapshot and the shared blob contracts are unchanged.

## Success criteria

- **SC-001** With 19 athletes, Strava requests fall from about 480 a day to about
  50 to 70 once `POLL_INTERVAL_HOURS` is raised to 24 (hourly polling is kept
  through the Reto Navideño).
