# Bicipasieros Azure Function

> Public copy of a private repository (`bicipasieros-function`), published with a fresh history. The companion repository is [bicipasieros-web](https://github.com/jfcoronado/bicipasieros-web); older docs and specs refer to the two by their original names, `strava-app` and `bicipasieros-function`.

Timer-triggered Azure Function that refreshes Strava tokens, fetches current-year outdoor rides, calculates annual rankings and completed-month winners, and writes the shared leaderboard cache to Azure Blob Storage. The timer fires every 5 minutes (`function_app/function.json`): the first run of each hour polls every athlete, and the runs in between only apply Strava webhook events, so new, edited and deleted rides reach the leaderboard within minutes (spec 013). Incremental synchronization is supplemented by a periodic full reconciliation so deleted or edited Strava activities do not remain cached indefinitely.

The leaderboard is displayed by the separate Flask web app in the sibling `strava-app` repository. That app handles Strava authorization and writes new athlete tokens; this Function never serves web pages.

## Architecture

Both applications share one Azure Blob Storage container (default `tokens`):

| Blob | Written by | Read by | Contents |
| --- | --- | --- | --- |
| `tokens.json` | Web app (new authorizations) and Function (refreshed tokens) | Function | Strava OAuth tokens per athlete (secret) |
| `activities_cache.json` | Function | Function | Current-year outdoor rides per athlete, plus full-refresh metadata |
| `cached_data.json` | Function | Web app | Published annual ranking, monthly winners and challenge standings |

Each polling run (hourly by default):

1. Loads authorized athletes and refreshes expired access tokens.
2. Fetches new outdoor rides (`type == "Ride"`, not on a trainer) since each athlete's last cached activity, or the whole current year when a full refresh is due.
3. Totals activity count, distance (km), and elevation (m), ranks athletes by distance, and selects one unique winner per completed month for distance and for elevation.
4. Publishes `cached_data.json` only if every athlete was processed successfully.

Between polls, a run with pending webhook events re-reads only the activities named in the events and publishes; a run without events does nothing. See [Strava webhooks](#strava-webhooks).

The full data contracts are specified in `AGENTS.md` §5.

| File | Purpose |
| --- | --- |
| `main_script.py` | Batch engine: token refresh, Strava fetching, caching, ranking, publication |
| `function_app/` | Azure timer entry point (retries up to 3 times, except after a rate limit) and 5-minute schedule |
| `webhook.py`, `strava_webhook/` | Strava webhook receiver: validates each request and saves the event as a blob (spec 013) |
| `run_status.py`, `function_status/` | Run status for monitoring: `GET /api/status` (spec 014) |
| `manage_webhook_subscription.py` | Create, show or delete the Strava webhook subscription (run locally, not deployed) |
| `config.py` | Environment settings and validation |
| `run_local.py` | Run one batch locally |
| `manual_full_refresh.py` | Delete the activity cache and rebuild it (destructive, see below) |
| `test_main_script.py` | Unit tests with mocked Strava and Azure |
| `specs/` | Feature specifications (spec, plan, tasks) |

## Required Function App settings

Configure these under **Function App → Settings → Environment variables → App settings**:

| Setting | Purpose |
| --- | --- |
| `STRAVA_CLIENT_ID` | Strava API application client ID |
| `STRAVA_CLIENT_SECRET` | Strava API application client secret |
| `AZURE_STORAGE_CONNECTION_STRING` | Connection string for the shared Blob Storage account |

Optional container and blob-name settings are listed in `.env.example`. The same storage values must be configured in the Flask Web App so both applications use the same token and cache blobs.

`FULL_REFRESH_INTERVAL_DAYS` controls how often the activity cache is rebuilt from the current year's Strava data and defaults to `7`.

`POLL_INTERVAL_HOURS` (default `1`) sets how often every athlete is polled: on Panama hours divisible by it. With webhooks running, `24` polls once a day at midnight Panama time; a larger value also delays a published month or challenge change until that poll, unless an event arrives first.

`STRAVA_WEBHOOK_VERIFY_TOKEN` and `STRAVA_WEBHOOK_SUBSCRIPTION_ID` are needed for webhooks (see below). The Function runs without them, polling as before.

## Dependencies

Dependencies are locked with hashes in `requirements.txt`, generated from `requirements-direct.txt`. See `AGENTS.md` §8 for the update command and the monthly Dependabot pull requests.

## Running tests

The Function reads its settings at import, and the tests do not set defaults, so run them with placeholder values:

```bash
python -m pip install -r requirements.txt
STRAVA_CLIENT_ID=test STRAVA_CLIENT_SECRET=test \
AZURE_STORAGE_CONNECTION_STRING='DefaultEndpointsProtocol=https;AccountName=test;AccountKey=dGVzdA==;EndpointSuffix=core.windows.net' \
python -m unittest test_main_script -v
```

Strava and Azure are mocked; the tests never touch live data. CI and the Azure runtime use Python 3.11.

## Running locally

For local execution, export the settings from `.env.example` in the shell before running `python run_local.py`. The project does not automatically load `.env` files.

`run_local.py` uses real credentials: it calls Strava, may rotate tokens in `tokens.json`, and overwrites the published `cached_data.json`. Point it at a non-production storage account unless you intend to update the live leaderboard. It also writes `debug.log` in the working directory.

### Manual full refresh

`python manual_full_refresh.py` **deletes** the configured `activities_cache.json` and then runs a batch that re-fetches every athlete's whole year from Strava. If that fetch fails (for example, on a rate limit), the activity cache stays empty until a later run succeeds. Check the storage account, container, and blob name first. Scheduled runs already perform a full refresh every `FULL_REFRESH_INTERVAL_DAYS`, so this is rarely needed.

## Deployment

The GitHub Actions workflow `.github/workflows/main_bicipasieros-function.yml` runs on every push to `main`. It runs the tests, packages `host.json`, `requirements.txt`, `config.py`, `main_script.py`, `webhook.py`, `function_app/`, `strava_webhook/`, and the installed dependencies, and deploys to the `bicipasieros-function` Function App (Production slot). A push to `main` is a production release. New runtime modules must also be added to the workflow's zip step.

## Behavior details

Malformed activity-cache JSON or a non-object cache root triggers a rebuild;
unusable refresh metadata triggers full reconciliation. Storage download failures
remain errors. Token loading skips records without usable athlete IDs, while token
updates preserve those records in storage and retain concurrent authorizations.
An identified athlete with missing credentials still fails the batch and prevents
publication. Unsupported token root types fail without overwriting credentials.

Strava activity pages must be JSON arrays. A malformed page fails athlete processing
and prevents leaderboard publication, including when earlier pages were valid.
An empty array remains a valid response indicating no more activities.

A Strava rate limit (HTTP 429) stops the run immediately without the usual retries;
the next polling run continues from the cache; pending webhook events stay saved.

Full reconciliation discards old per-athlete activity records before reading them,
so malformed cached records cannot block a rebuild. Failed full reconciliation
preserves the existing activity cache and public snapshot.

Duplicate authorizations are processed once per athlete, selecting the record with
the latest numeric `expires_at`. Equal expirations retain the first record; conflicting
records with missing or invalid expirations fail explicitly. Token saving applies the
same selection while retaining ETag and refresh-token conflict protection.

Each batch captures one instant at entry for its ranking year, excluded current
month, full-refresh metadata, and displayed `last_updated` value. The display value
uses Panama time for that instant, even if processing finishes after midnight.

Each published leaderboard row and monthly winner carries the athlete's Strava
photo URL (`photo_url`, or `null`). The URL comes from the authorization and is
refreshed from Strava at most once per athlete per day, which adds about one request
per athlete per day. Refresh state lives in `activities_cache.json` under the
reserved `__photos__` key; `tokens.json` is never written for photos. A failed photo
refresh keeps the last known photo and never blocks publication; a rate limit stops
the run as usual.

Ties follow one rule, shared with the web app: totals are compared as the page
shows them (0.1 km, 1 m); equal distance is ordered by elevation, then name, then
athlete ID, and athletes equal on both totals share a `rank` (1, 2, 2, 4). A tied
monthly winner is chosen by the other category's total, then name, then ID.

An athlete who revokes the app in Strava is skipped on the next run, and their token
record, cached activities and photo are deleted; the ranking keeps publishing for
everyone else. If most athletes look revoked at once (for example after a client
secret change), the run stops without deleting or publishing anything.

A completed month's winners become final 7 days after the month ends and never
change afterwards, even if the winner leaves (they keep their name and total, without
a photo). Final winners are stored in `activities_cache.json` under `__winners__`;
`manual_full_refresh.py` clears them, and the next run re-freezes them from current
data.

Distance challenges (spec 012) rank the kilometres ridden between two fixed Panama
dates. The first is the Reto Navideño, 1 to 31 December 2026, defined in `CHALLENGES`
in `main_script.py`. A challenge is published in `challenges` from 30 days before it
starts until 31 days after it ends. Its standings are live while it runs and saved
in `activities_cache.json` under `__challenges__`; after its last day the saved
standings are final, so December's results survive the January cache rollover.
Rides uploaded after the last run of the final day do not count: with webhooks that is the last run with events before midnight Panama, otherwise the 11 p.m. poll.

Monthly winners exclude the current Panama month. An athlete can win each category
(distance, elevation) at most once per year; if every athlete active in a month has
already won that category, the month is published with a `null` name and a zero value.

## Strava webhooks

Strava notifies the receiver at `https://<function-app-host>/api/strava/webhook` when an athlete creates, edits or deletes an activity or revokes the app (spec 013). Strava requires an answer within 2 seconds, so the receiver only checks the request and saves the event as a blob under `webhook-events/` in the shared container. The 5-minute timer keeps the Consumption-plan app warm and applies the events:

- An activity event re-reads that activity from Strava with the athlete's token (one request, at most once per activity per run). It is kept only if Strava confirms an outdoor ride of that athlete in the current year; otherwise it is removed. Events are never trusted on their own, because the endpoint is public and Strava does not sign them.
- A deauthorization forces a token refresh. Only if Strava rejects it is the athlete removed, as for any revoked athlete (spec 008).
- Events from athletes without a token record, unreadable events and events older than 7 days are discarded. One run reads at most 100 activities; the rest wait for the next run.
- Events are deleted only after the leaderboard is published. If an athlete's events fail (for example, a Strava error), they are kept for the next run, the rest of the leaderboard is still published, and final monthly winners and challenge standings are not saved from that run.

The hourly poll stays as a safety net, because Strava does not guarantee delivery.

### One-time setup

1. Deploy (merge to `main`) and copy the Function App's default domain from the Azure portal.
2. Add the app setting `STRAVA_WEBHOOK_VERIFY_TOKEN` with a long random value you choose, and save.
3. On your computer, with `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET` and the same `STRAVA_WEBHOOK_VERIFY_TOKEN` exported, run:

   ```bash
   python manage_webhook_subscription.py create https://<function-app-host>/api/strava/webhook
   ```

   Strava checks the receiver immediately; a `201` reply means it worked.
4. Add the printed ID as the app setting `STRAVA_WEBHOOK_SUBSCRIPTION_ID`, so events for any other subscription are ignored.

`python manage_webhook_subscription.py show` lists the subscription and `delete <id>` removes it. Athletes do not need to reconnect. The Function logs `Saved Strava webhook event` for each saved event.

## Monitoring

After each run that does work, the timer records how it ended in `function_status.json` (same container), and `GET https://<function-app-host>/api/status` returns it with the server time (spec 014). It holds only timestamps, counts and error categories, never names, athlete IDs, tokens or error messages, so the endpoint is anonymous. Fields:

| Field | Meaning |
| --- | --- |
| `last_run` | `started_at`, `poll`, `ok`, `mode` (`full`, `incremental`, `events`), `athletes` published, `events_pending`, `events_applied`, `events_discarded`, `event_failures` (athletes whose events were kept), `revoked`, and `error` on failure |
| `last_success_at`, `last_poll_success_at` | Last successful run, and last successful hourly poll |
| `last_failure_at`, `last_error`, `consecutive_failures` | Failures after all retries; `last_error` is a category such as `strava_rate_limit`, `athlete_processing_failed`, `mass_revocation`, or an exception type |
| `last_event_applied_at`, `events_applied_total`, `last_event_failure_at` | Webhook activity |

Runs with nothing to do do not write it, so a healthy app shows `last_poll_success_at` under about an hour old. The Azure SDK's per-request INFO logs are silenced (`config.py`), so the log stream shows the Function's own messages.
