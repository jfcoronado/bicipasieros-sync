# Rejected access tokens are not revocations

**Status:** Implemented
**Created:** 2026-10-31

## Intent and baseline drift

Active athletes, including one on the annual podium, disappeared from the ranking.
Spec 008 treats every 401 from `GET /athlete/activities` or `GET /athlete` as a
revocation and deletes the athlete's token records, cached activities and photo.
That contradicts its own FR-002 ("only a clear revocation signal"): Strava answers
an access token that expired, was replaced, or lacks a scope with the same 401.
Two concrete paths deleted active athletes:

1. **Expiry during a run.** The token was refreshed only once it had already
   expired. A token that expired between that check and the requests (most likely
   during a full refresh, which pages with one-second pauses) got a 401 and the
   athlete was deleted.
2. **Missing permission.** The web app saved any authorization, even when the
   athlete unticked the activity permission on Strava's consent screen. The new
   token replaced the working one, every activity request returned 401 with
   `activity:read_permission` missing, and the athlete was deleted.

## Requirements

- FR-001: A 401 from an API endpoint MUST NOT by itself count as revocation. The
  batch MUST force one token refresh and retry the request once.
- FR-002: Only a refresh that Strava rejects (401, or 400 invalid refresh token)
  MUST count as revocation and trigger spec 008's deletion.
- FR-003: A second 401 with a freshly refreshed token, or a 401 that reports a
  missing permission, MUST be an ordinary athlete failure: nothing is deleted and
  the no-partial-publication rule applies. Logs MUST say the athlete must
  reconnect and allow the permission.
- FR-004: Access tokens MUST be refreshed 10 minutes before `expires_at`.
- FR-005: A token refreshed by the retry MUST be saved like any other refresh.
- FR-006 (strava-app): the web app MUST NOT save an authorization whose granted
  scope lacks `activity:read_all` or `activity:read`, so an existing working
  authorization is never replaced by one that cannot read activities.

## Recovery

Athletes already deleted must reconnect through the web app, allowing activity
access. The next run fetches their activities from the start of the year. Months
already final keep their stored winners (spec 008).
