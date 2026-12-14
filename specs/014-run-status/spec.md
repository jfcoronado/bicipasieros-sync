# Run status

**Status:** Implemented
**Created:** 2026-11-30
**Sibling spec:** none

## Intent

The operator wants Claude to monitor the Function without Azure access: a daily
check that alerts only when something is wrong. The Function exposes how its runs
ended, without personal data, and stops logging every storage request.

## User stories

### US1 — Read the run status (P1)

1. Given a run that polled or applied events, when it ends (after retries), then
   `function_status.json` records its start, whether it polled, success, counts
   (mode, athletes published, events pending/applied/discarded, athletes whose
   events failed, revoked) and, on failure, an error category.
2. `GET /api/status` (anonymous) returns that status plus the server time; 503 if
   storage cannot be read.
3. A run with nothing to do writes nothing.

## Requirements

- **FR-001** The status MUST NOT hold names, athlete IDs, tokens or error
  messages; only timestamps, counts and fixed categories.
- **FR-002** Recording MUST never fail or slow a run beyond one blob read and write.
- **FR-003** `consecutive_failures` counts failed invocations since the last
  success; `last_poll_success_at` tracks polling runs only.
- **FR-004** The Azure SDK loggers log at WARNING and above.
