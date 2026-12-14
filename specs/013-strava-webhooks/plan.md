# Plan

## Design

- `webhook.py` (framework-neutral, imports only config and the Blob SDK) and
  `strava_webhook/` (v1 HTTP trigger, anonymous, route `strava/webhook`). Events
  are blobs under `webhook-events/` in the existing container: no new Azure
  resource, binding or dependency.
- `main_script.batch_process(poll=True)`: loads events first and returns early
  when there is nothing to do; `plan_webhook_events` groups them by athlete;
  `apply_activity_events` re-reads each activity with `get_activity`
  (`GET /activities/{id}`) through the existing 401-retry wrapper; deauthorization
  uses `refresh(token, force=True)` so the spec 008 path decides. `polling_due` is
  clock-based (no stored state), so a failing poll is not repeated every 5 minutes.
- `function_app` decides `poll` once per invocation. Local scripts keep
  `poll=True`.

## Rate-limit impact

Non-polling runs: one request per distinct activity event, one refresh per
deauthorization, and the normal fetch for athletes new to the cache. Polling is
unchanged at the default. Bounded at 100 activity reads per run.

## Security

The endpoint is public and Strava does not sign events, so event content is never
used as data: activities are re-read and must belong to the event's owner, and a
deauthorization needs Strava to reject the refresh token. The verify token is
compared in constant time; the subscription ID filters other subscriptions.

## Rollout and rollback

Deploy, then set `STRAVA_WEBHOOK_VERIFY_TOKEN`, create the subscription with
`manage_webhook_subscription.py`, and set `STRAVA_WEBHOOK_SUBSCRIPTION_ID`.
Rollback: `manage_webhook_subscription.py delete <id>` stops events; reverting
restores the hourly-only timer. Leftover `webhook-events/` blobs are harmless.
