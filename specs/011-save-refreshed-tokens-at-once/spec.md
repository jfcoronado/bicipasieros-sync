# Save refreshed tokens at once

**Status:** Implemented
**Created:** 2026-10-31

## Intent and baseline drift

Strava documents that once a refresh returns a new refresh token, the old one
stops working. The batch kept refreshed tokens in memory and saved them only near
the end of the run. Any exception after the athlete loop and before that save, a
host timeout, or a crash left `tokens.json` holding the old refresh token. The
next attempt (the Function retries in-process up to three times) or the next hourly
run then got "invalid refresh token", which spec 008 and spec 010 rightly treat as
revocation, and the athlete was deleted although they never left. The mass
revocation guard only helps when more than half of the athletes refreshed in that
run, which is rare because tokens expire at different times.

## Requirements

- FR-001: A token whose access token changed MUST be saved to `tokens.json`, with
  the same compare-and-swap merge as before, before any further Strava request for
  that athlete.
- FR-002: A failed save MUST be an ordinary athlete failure: no activity fetch for
  that athlete and no publication.
- FR-003: An unchanged token MUST NOT be written.
- FR-004: Rate-limit, mass-revocation and end-of-run paths no longer save tokens,
  since every refresh is already saved.
