# Tasks

- [x] T001 Tests: a 401 on activities or profile raises `StravaAccessTokenRejected`, with `missing_permission` set from Strava's error body.
- [x] T002 Tests: in a batch, a 401 forces one refresh and retry and the athlete is published and not removed; a rejected refresh after the 401 is a revocation; a second 401 or a missing permission is an ordinary failure with no deletion or publication; a profile 401 is retried too; the retried token is saved.
- [x] T003 Tests: tokens within 10 minutes of expiry are refreshed; `force` refreshes an unexpired token.
- [x] T004 Implement in main_script.py.
- [x] T005 Update AGENTS.md §3.
- [x] T006 strava-app: reject authorizations without activity permission (FR-006).

## Convergence evidence

- Full suite: 107 tests pass (`python -m unittest test_main_script`).
