# Revoked athletes

**Status:** Implemented
**Created:** 2026-09-30

## Intent and baseline drift

When an athlete revokes this app in Strava, every token the app holds for them stops
working: API requests return 401 Unauthorized (Strava docs, checked 2026-09-30). The
batch treats that like any other athlete failure: the athlete joins
`processing_errors`, and publication is aborted for everyone (baseline FR-011). One departing
athlete therefore freezes the public ranking until an operator edits `tokens.json`
by hand. `AGENTS.md` §9 lists this as an open policy question ("no explicit policy
for revoked athletes"). This feature makes revocation an expected event instead of a
failure.

Related fact: monthly winners are recomputed each run from the current athletes'
activities, so removing an athlete's data would also change past months' winners.

## US1 — The ranking keeps updating when an athlete leaves (P1)

As a community member, I want the ranking to keep updating when someone disconnects
from Strava.
Independent test: seed two athletes, make Strava reject one athlete's credentials,
run a mocked batch, and verify a snapshot is published.

- Given an athlete whose credentials Strava rejects as revoked, when the batch runs,
  then the snapshot is published without that athlete, and the run succeeds.
- Given a failure that is not a revocation (timeouts, 5xx, malformed data), then the
  existing no-partial-publication rule is unchanged.
- Given a Strava rate limit, then the existing stop behavior is unchanged.

## US2 — A revoked athlete's data is handled by policy (P1)

- Given a revoked athlete, then their stored credentials, cached activities and
  cached photo are deleted on the run that detects the revocation.
- Given a revocation that races with the athlete reconnecting in the web app, then
  the new authorization is kept.
- Given the athlete reconnects through the web app later, then they rejoin the
  ranking on the next run.

## US3 — Past monthly winners after an athlete leaves (P2)

- Given a completed month that ended at least 7 days ago, then its distance and
  elevation winners are final and never change, even if that athlete later leaves
  or activities change.
- Given a month that ended less than 7 days ago, then its winners are still
  recalculated as today, so late uploads and the weekly full refresh can correct
  them.
- Given a final month whose winner has since revoked access, then the month keeps
  their name and value but publishes no photo (initials on the web).
- Given the one-win-per-category-per-year rule, then final winners, including
  departed athletes, still count as having won.

## US4 — Detection speed (P3)

- Given a revocation, then it is detected on the next hourly run; no webhook is
  added (the web app is unchanged).

## Requirements

- FR-001: A revocation MUST NOT abort publication for other athletes.
- FR-002: Only a clear revocation signal from Strava MUST count as revocation;
  ambiguous or transient failures keep today's behavior.
- FR-003: The revoked athlete MUST NOT appear in the published annual ranking.
- FR-004: Logs MUST name the athlete ID and the event, never token values.
- FR-005: A reauthorized athlete MUST be processed normally again.
- FR-006: `AGENTS.md` §9's revoked-athlete question MUST be resolved.
- FR-007: A revoked athlete's token records, cached activities and cached photo MUST
  be deleted, unless a newer authorization replaced them concurrently.
- FR-008: Completed months MUST become final 7 days after they end (Panama time);
  final winners MUST NOT change afterwards.
- FR-009: A final winner who has left MUST keep name and value, with `photo_url`
  null.
- FR-010: If more than half of the athletes (and at least two) appear revoked in one
  run, the run MUST treat it as a system problem: no deletions and no publication.
- FR-011: The shared `cached_data.json` documentation in both `AGENTS.md` files MUST
  describe final winners identically.

## Success criteria

- SC-001: With one revoked athlete, every run still publishes a snapshot for the
  others.
- SC-002: Zero token values in logs.
- SC-003: Transient failures still produce zero public writes, as today.
- SC-004: After a revocation, zero token records or cached activities remain for
  that athlete.
- SC-005: A final month's published winners are identical on every later run.

## Edge cases

The refresh request fails for a revoked athlete (Strava's exact response is not
documented), or the access token is still unexpired but rejected with 401 on the
activity list or the photo request. Every athlete revoked at once. An athlete
revoked between the web app's reauthorization and the Function's run. A revoked
athlete who is also a duplicate record.

## Clarification

### Session 2026-09-30 (operator)

- **Q1** Detection? → On the next hourly run; no webhook.
- **Q2** Data? → Delete the revoked athlete's token records, cached activities and
  cached photo.
- **Q3** Past winners? → Freeze them: completed months keep their winners after the
  athlete leaves.
- **Q4** When final? → 7 days after the month ends, matching the full-refresh
  interval; until then winners are recalculated as today.
- **Q5** Departed winner's history? → Keep name and value, stop publishing the photo.
- Added safety rule (FR-010, planning default): a mass "revocation" in one run is
  treated as a configuration problem (for example a wrong client secret), never as
  many athletes leaving.
