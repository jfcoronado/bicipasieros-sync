# Bicipasieros Azure Function — Agent Specification

## 1. Purpose and authority

This repository is the data-processing application for Ranking Bicipasieros. An Azure Function, fired every 5 minutes and polling Strava hourly, refreshes Strava tokens, synchronizes current-year outdoor rides, calculates rankings and completed-month winners, and publishes the cache consumed by the separate `strava-app` Flask application.

This file is the repository-level product and engineering specification for coding agents. It records the current system contract and the rules for evolving it with Spec-Driven Development (SDD). For a feature under active development, the feature's artifacts under `specs/` are the source of intent, this file supplies repository context and constraints, and the implementation must satisfy both. When code, tests, and a specification disagree, do not silently choose one: identify the drift and resolve it in the specification before changing behavior.

The normative words MUST, MUST NOT, SHOULD, SHOULD NOT, and MAY indicate requirement strength.

## 2. System boundary

### In scope

- Run the synchronization batch on the Azure timer or explicit local entry points.
- Read authorized athlete tokens and refresh expired access tokens.
- Fetch current-year Strava activities and retain outdoor `Ride` activities only.
- Maintain an incremental activity cache with periodic full reconciliation.
- Aggregate annual activity count, distance, and elevation.
- Select unique completed-month winners for distance and elevation.
- Rank fixed-date distance challenges such as the Reto Navideño (spec 012).
- Publish an atomic leaderboard snapshot for the Flask web app.
- Receive Strava webhook events and apply them between polls (spec 013).

### Out of scope

- Athlete-facing OAuth initiation and callback handling.
- Serving HTML, PWA assets, or public HTTP routes other than the Strava webhook receiver (spec 013) and the run status (spec 014).
- Client-side filtering, sorting, sharing, or image display.
- Persisting a partial leaderboard after an athlete fails processing.

Those web responsibilities belong to the sibling `strava-app`, checked out locally at `../strava-app` with its own `AGENTS.md`. A change to a shared blob contract MUST be specified and implemented in both repositories as one coordinated change.

## 3. Architecture and ownership

| Area | File | Responsibility |
| --- | --- | --- |
| Batch engine | `main_script.py` | Clients, token refresh, Strava pagination/filtering, cache reconciliation, aggregation, publication |
| Function adapter | `function_app/__init__.py` | Timer entry point and bounded retry policy |
| Timer binding | `function_app/function.json` | 5-minute schedule (`0 */5 * * * *`); polling hours come from `POLL_INTERVAL_HOURS` |
| Webhook receiver | `webhook.py`, `strava_webhook/` | Anonymous HTTP `GET`/`POST /api/strava/webhook`: subscription check and saving events as blobs under `webhook-events/` (spec 013) |
| Run status | `run_status.py`, `function_status/` | Timer records each run that did work in `function_status.json`; anonymous `GET /api/status` returns it (timestamps, counts and error categories only) (spec 014) |
| Webhook subscription | `manage_webhook_subscription.py` | Operator script to create, show or delete the Strava subscription (not deployed) |
| Host configuration | `host.json` | Azure Functions runtime and logging configuration |
| Environment configuration | `config.py` | Required settings, blob defaults, full-refresh interval validation |
| Local run | `run_local.py` | Invoke the ordinary batch process with console/file logging |
| Manual reconciliation | `manual_full_refresh.py` | Delete the activity-cache blob and rebuild it from Strava |
| Tests | `test_main_script.py` | Ranking, refresh, cache-error, rate-limit, and concurrency behavior |
| Deployment | `.github/workflows/main_bicipasieros-function.yml` | Test, package, and deploy to the production Function App on every push to `main` |
| Deployment exclusions | `.funcignore` | Keep tests, local/manual scripts, logs, and `.env*` out of the Function package |
| Feature specifications | `specs/NNN-short-name/` | SDD artifacts for completed and in-progress features (see §8) |

Runtime flow:

1. The timer fires every 5 minutes, decides once whether this run polls (the first window of a Panama hour divisible by `POLL_INTERVAL_HOURS`), and invokes `batch_process(poll=...)` with up to three attempts for ordinary failures. A run that does not poll returns at once without pending webhook events; with events it contacts Strava only for the athletes they name, plus athletes not yet in the activity cache, and otherwise follows the steps below with the cached rides (spec 013).
2. The batch initializes Azure and a CA-verified HTTP session, then reads tokens and the activity cache.
3. Each athlete's token is refreshed when it expires within 10 minutes, current-year outdoor rides are fetched, and activities are merged by Strava activity ID.
4. A due full refresh discards cached athlete activities and re-fetches from the start of the Panama calendar year; an incremental run starts just before the last cached activity timestamp.
5. After an athlete's activities, the batch resolves their photo: the cached URL if refreshed within 24 hours, else `GET /athlete` once (a rate limit stops the run; any other failure keeps the last known URL, falling back to the authorization's `athlete.profile`).
6. A 401 from the activity or profile endpoint forces one token refresh and a single retry; a second 401, or one reporting a missing permission, is an ordinary athlete failure (spec 010). An athlete whose refresh Strava rejects (401, or an invalid refresh token) is revoked: they are skipped, and their token records, cached activities and photo are deleted; if at least two and over half of the athletes look revoked, the run stops without deleting or publishing. Cache entries of athletes without a token record are pruned (spec 008).
7. The batch aggregates totals, selects monthly winners, ranks athletes by distance, ranks visible challenges (spec 012), persists caches/tokens as needed, and publishes one leaderboard snapshot with each athlete's photo URL.

## 4. Baseline product specification

This is the as-is brownfield baseline. New behavior belongs in a numbered feature specification rather than being added informally here.

### US1 — Keep athlete activity data current (P1)

As a leaderboard operator, I want automated incremental synchronization so that rankings stay current without repeatedly downloading the full year.

**Why this priority:** Fresh, bounded activity ingestion is the prerequisite for every published ranking and award.

**Independent test:** Seed tokens and a recent activity cache, fake paginated Strava responses, run one batch, and verify fetch bounds, filtering, deduplication, and token rotation.

Acceptance scenarios:

1. Given authorized athletes and a recent activity cache, when the hourly batch runs, then it fetches from one second before each athlete's latest cached activity through the start of the next Panama calendar year.
2. Given returned activities, then only `type == "Ride"` with `trainer == 0` are retained and duplicates are rejected by activity ID.
3. Given an expired token, then it is refreshed before fetching activities and the rotated token payload is saved at once, before any other request, merged without overwriting a newer concurrent authorization (spec 011).
4. Given a Strava HTTP 429, then the batch raises `StravaRateLimitError`, keeps the refreshed tokens already saved, skips ordinary retries, and waits for the next scheduled invocation.

### US2 — Reconcile edited and deleted activities (P1)

As a leaderboard operator, I want periodic full synchronization so that Strava edits and deletions do not remain in the leaderboard indefinitely.

**Why this priority:** Incremental-only ingestion cannot correct deleted or edited upstream activities, so eventual accuracy depends on reconciliation.

**Independent test:** Seed expired or absent refresh metadata and stale activities, run against a complete fake Strava year, and verify replacement plus new UTC metadata.

Acceptance scenarios:

1. Given no valid full-refresh metadata or an interval that has elapsed, when the batch runs, then it re-fetches every athlete from the start of the current Panama calendar year.
2. Given a successful full refresh, then the activity cache receives a UTC ISO-8601 `last_full_refresh` value.
3. Given malformed activity-cache JSON, then the batch logs that it will rebuild and treats the cache as empty; given an Azure download failure, the failure remains observable and the batch stops.

### US3 — Publish annual rankings (P1)

As a community member, I want accurate annual totals so that athletes can be ranked by outdoor cycling distance.

**Why this priority:** The public Flask app depends entirely on this snapshot for its primary experience.

**Independent test:** Process fixed multi-athlete activity fixtures and verify units, rounding, descending order, ranks, and no publication after one athlete fails.

Acceptance scenarios:

1. Given synchronized current-year rides, when aggregation completes, then each athlete has activity count, kilometres rounded to two decimals, and elevation metres rounded to two decimals.
2. Athletes are sorted by descending distance and assigned one-based sequential ranks.
3. Given any athlete processing error, then no new leaderboard snapshot is published; the run fails with the affected athlete IDs.

### US4 — Publish completed-month winners (P2)

As a community member, I want a different winner recognized for each completed month so that awards are distributed across participants.

**Why this priority:** Monthly awards are a secondary projection of already-synchronized activity data.

**Independent test:** Aggregate a fixed set spanning completed/current months and duplicate names, then verify chronological, per-category unique winners by athlete ID.

Acceptance scenarios:

1. Given monthly totals, then the current Panama month is excluded.
2. Completed months are evaluated chronologically.
3. An athlete MAY win distance once and elevation once per calendar year, but MUST NOT win the same category twice.
4. If all athletes with data in a month already won that category, the month is published with a null name and zero value.
5. Athlete identity for winner uniqueness is `athlete.id`, so equal display names remain separate athletes.

### Edge cases

- There may be no token blob, a legacy single-token object, invalid token entries, or zero valid athletes.
- Activity pages may be empty, exactly 200 records, contain duplicates, omit optional metrics, or return a rate limit mid-pagination.
- Cache metadata may be missing, malformed, timezone-naive, or exactly at the refresh interval.
- Athlete processing may fail after earlier tokens were refreshed but before a public snapshot can safely be published.
- A run can cross a Panama year or month boundary; calendar filtering and current-month exclusion must use one coherent run context.
- Two athletes may share a display name or equal totals.

### Functional requirements

- **FR-001** The process MUST fail during import when `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET`, or `AZURE_STORAGE_CONNECTION_STRING` is absent.
- **FR-002** `FULL_REFRESH_INTERVAL_DAYS` MUST be a positive integer and default to 7.
- **FR-003** Strava calls MUST use HTTPS, CA verification, bounded timeouts, and `raise_for_status()` semantics.
- **FR-004** Activity listing MUST request at most 200 items per page, continue until an empty or short page, and pace full pages by one second.
- **FR-005** Only current-year, outdoor `Ride` records MUST contribute to the cache or calculations.
- **FR-006** Activity identity MUST be the Strava activity `id`; athlete identity MUST be `athlete.id` converted to a string for cache keys.
- **FR-007** The retained activity projection MUST contain `id`, `start_date`, `start_date_local`, `distance`, and `total_elevation_gain`; missing local date falls back to `start_date` and missing numeric metrics fall back to zero.
- **FR-008** Incremental synchronization MUST overlap the last cached UTC start timestamp by one second and deduplicate the overlap.
- **FR-009** Full synchronization MUST be due for missing, malformed, or expired refresh metadata and MUST use `America/Panama` calendar-year boundaries.
- **FR-010** Token updates MUST use ETag compare-and-swap retries and MUST NOT replace a token whose refresh token changed through concurrent reauthorization.
- **FR-011** The batch MUST NOT publish a partial leaderboard if any athlete fails.
- **FR-012** A rate limit MUST stop the run immediately rather than trigger the Function adapter's normal retry loop.
- **FR-013** The published snapshot MUST include `last_updated`, `data`, `monthly_leaders`, `elevation_monthly_leaders`, and `challenges` (spec 012).
- **FR-014** `last_updated` MUST use `America/Panama` and format `YYYY-MM-DD hh:mm AM/PM`; full-refresh metadata MUST be timezone-aware UTC ISO-8601.
- **FR-015** Secrets and complete token payloads MUST NOT appear in logs, source, test fixtures, or published leaderboard data.
- **FR-016** Manual full refresh MUST remain an explicit operator action because it deletes the activity-cache blob before rebuilding.

### Key entities

- **Athlete authorization:** Mutable Strava credential record keyed by immutable `athlete.id`.
- **Ride activity:** Minimal retained outdoor activity projection keyed by Strava activity ID, with UTC/local timestamps and metre-based metrics.
- **Activity cache:** Per-athlete current-year ride collection plus reserved full-refresh metadata.
- **Annual leaderboard entry:** Public athlete aggregate with count, kilometres, elevation metres, and rank.
- **Monthly winner:** One athlete selected for one completed month and category, subject to yearly uniqueness.
- **Leaderboard snapshot:** Publication timestamp, annual entries, and distance/elevation monthly-winner maps written as one consumer-facing payload.

### Success criteria

- **SC-001** Every valid authorized athlete is represented exactly once in a successfully published annual snapshot.
- **SC-002** Two runs over identical upstream activities create no duplicate cached activities and produce the same ranking values.
- **SC-003** Any athlete processing failure results in zero new writes to the public leaderboard snapshot.
- **SC-004** After detecting a rate limit, the invocation performs zero delayed retry attempts and exits for the next schedule.
- **SC-005** Upstream activity edits and deletions are reflected no later than one configured full-refresh interval after Strava exposes them.
- **SC-006** Every published month excludes the current Panama month, and no athlete appears more than once in the same winner category for a calendar year.

### Assumptions and dependencies

- The Flask app owns initial athlete authorization and provides the required Strava token fields.
- Strava activity timestamps and pagination parameters retain their documented semantics.
- Azure Blob Storage provides conditional ETag writes for the shared token blob.
- Distances arrive from Strava in metres and are published in kilometres; elevation remains in metres.
- The Function runtime invokes only one timer entry point, although blob concurrency with the Flask app is expected.

## 5. Data model and shared storage contracts

Defaults use container `tokens`; all blob names are configurable. `TOKEN_BLOB_NAME` and `CACHE_BLOB_NAME` MUST match the Flask app.

### `tokens.json` (shared mutable credential store)

The root is a JSON array; a legacy single object is normalized on read.

```json
[
  {
    "athlete": {"id": 123, "firstname": "Ada", "lastname": "Rider"},
    "access_token": "secret",
    "refresh_token": "secret",
    "expires_at": 1700000000
  }
]
```

The Flask app adds/re-authorizes athletes; this Function rotates expired tokens. Updates MUST preserve both writers' concurrent changes.

Shared rules (strava-app spec 001, bicipasieros-function spec 005); both `AGENTS.md` files MUST keep this list identical:

- A usable athlete ID is an integer (not a boolean) or a non-blank string. Athletes are compared by the string form of the ID; stored ID types are never rewritten.
- Records without a usable athlete ID are opaque to both apps and preserved as equal JSON values on every write.
- A root that is neither an array nor an object, or invalid JSON, fails without a write.
- The web app replaces all of an authorizing athlete's records with the single new record at the first one's position, appends a new athlete at the end, and leaves every other record, including other athletes' duplicates, unchanged. It refuses a Strava payload without a usable athlete ID.
- The Function processes duplicate records for one athlete once, choosing the latest finite numeric `expires_at` (equal expiries keep the first record; conflicting records without comparable expiries fail the batch), and writes only the selected record for each athlete, after which unrecognized records follow the athlete records.
- Both writers use ETag-conditional writes with bounded retries. The Function skips a refreshed token when the stored refresh token changed through reauthorization.

### `activities_cache.json` (Function-private derived state)

```json
{
  "123": [
    {
      "id": 987,
      "start_date": "2026-01-15T12:00:00Z",
      "start_date_local": "2026-01-15T07:00:00Z",
      "distance": 42500.0,
      "total_elevation_gain": 650.0
    }
  ],
  "__metadata__": {"last_full_refresh": "2026-08-26T14:00:00+00:00"}
}
```

Distance is metres in this internal cache; elevation is metres. Athlete keys are string IDs. `__metadata__`, `__photos__`, `__winners__` and `__challenges__` are reserved and MUST NOT be treated as athletes. `__challenges__` maps each published challenge that has started to its standings without `photo_url` (spec 012). `__winners__` maps each final month of the current year to `{"distance": entry, "elevation": entry}` in the published shape without `photo_url` (spec 008). `__photos__` maps athlete IDs to `{"url": <usable URL or null>, "refreshed_at": <UTC ISO-8601>}`; each athlete's current Strava profile is fetched at most once per 24 hours (spec 006), and full reconciliation keeps this key.

### `webhook-events/` (Function-private event queue, spec 013)

One blob per saved Strava event, named `webhook-events/<event_time, 12 digits>-<random>.json` so names sort oldest first (prefix configurable with `WEBHOOK_EVENTS_PREFIX`). Bodies are `{"object_type": "activity", "object_id", "aspect_type": "create"|"update"|"delete", "owner_id", "event_time"}` or `{"object_type": "athlete", "aspect_type": "deauthorize", "owner_id", "event_time"}`. Event content is untrusted: the batch re-reads each activity and confirms deauthorization by a token refresh. Blobs are deleted after the run that applied them publishes, or when discarded.

### `cached_data.json` (Function writes, Flask app reads)

```json
{
  "last_updated": "2026-08-26 09:15 AM",
  "data": [
    {"rank": 1, "athlete_id": "123", "name": "Ada Rider", "activities": 42, "distance": 1234.56, "elevation": 9876.5, "photo_url": "https://example.test/ada.jpg"}
  ],
  "monthly_leaders": {
    "2026-01": {"athlete_id": "123", "name": "Ada Rider", "distance": 500.25, "photo_url": "https://example.test/ada.jpg"}
  },
  "elevation_monthly_leaders": {
    "2026-01": {"athlete_id": "123", "name": "Ada Rider", "elevation": 3500.0, "photo_url": null}
  },
  "challenges": [
    {"id": "navidad-2026", "name": "Reto Navideño", "theme": "navidad", "start": "2026-12-01", "end": "2026-12-31",
     "standings": [{"rank": 1, "athlete_id": "123", "name": "Ada Rider", "activities": 9, "distance": 412.3, "elevation": 3100.0, "photo_url": null}]}
  ]
}
```

When every athlete with data in a completed month has already won that category, the month is published without `athlete_id`, as `{"name": null, "distance": 0}` or `{"name": null, "elevation": 0}`. Months with no activity from any athlete are omitted.

Profile photos (strava-app spec 003, bicipasieros-function spec 006): each `data` row also carries `athlete_id` (string) and `photo_url` (an absolute `https://` URL or `null`), and each monthly winner entry that has an `athlete_id` (both categories) carries `photo_url`. Readers MUST treat these fields as optional, because snapshots published before these specs lack them, and MUST fall back to colored initials when a URL is missing or fails to load (strava-app spec 007 removed the community storage photos). `photo_url` is never Strava's default placeholder picture.

Tie-breaking (strava-app spec 005, bicipasieros-function spec 007); both `AGENTS.md` files MUST keep this paragraph identical: totals are compared as the page shows them, rounded half-up to 0.1 km and 1 m. The annual ranking orders athletes by distance, then elevation (both descending), then name ignoring accents and case, then athlete ID (numeric IDs in numeric order). Athletes with equal distance and elevation share a `rank`, and the next rank is skipped (1, 2, 2, 4), so `rank` may repeat. A monthly winner is chosen, after the one-win-per-category-per-year rule, by the category total, then the other category's total that month, then name, then athlete ID. The web Altimetría view applies the same rule with elevation first.

Final winners (bicipasieros-function spec 008); both `AGENTS.md` files MUST keep this paragraph identical: a completed month's distance and elevation winners become final 7 days after the month ends (Panama time) and never change afterwards, even if activities change or the winner leaves. Until then they are recalculated on every run. A final winner who has revoked access keeps `athlete_id`, name and value, with `photo_url` null, and still counts toward the one-win-per-category rule. Final months stay published even when no remaining athlete has activity in them.

Challenges (bicipasieros-function spec 012, strava-app spec 009); both `AGENTS.md` files MUST keep this paragraph identical: `challenges` is a list (possibly empty; absent in older snapshots) of fixed-date distance challenges, each `{"id", "name", "theme", "start", "end", "standings"}` with inclusive `YYYY-MM-DD` Panama dates inside one calendar year. A challenge is published from 30 days before its start until 31 days after its end. `standings` rows have `rank`, `athlete_id`, `name`, `activities`, `distance` (km), `elevation` (m) and `photo_url`, for athletes with at least one outdoor ride whose local start date is a challenge day, ranked by the annual tie rule. Standings are live while the challenge runs; after its last day they are those of the last complete run on or before that day and never change. The web app works out upcoming, running or finished from today's Panama date.

Published distance values are kilometres; elevation values are metres. Month keys are `YYYY-MM`. No consumer may infer credential or raw activity data from this snapshot.

## 6. Spec-Driven Development workflow

Use the spec-kit sequence for every behavioral change:

1. **Constitution** — treat the principles in this file as gates. If the repository later adds `.specify/memory/constitution.md`, it becomes the dedicated governing artifact and MUST remain consistent with this file.
2. **Specify** — create `specs/NNN-short-name/spec.md`. State user/operator value and observable behavior, not implementation. Include prioritized independently testable user stories, Given/When/Then acceptance scenarios, edge cases, numbered `FR-###` requirements, and measurable technology-neutral `SC-###` criteria.
3. **Clarify** — mark unknowns explicitly and resolve consequential ambiguity before planning. Do not guess ranking, tie-breaking, retries, data retention, credential concurrency, partial-publication, or cross-app policy.
4. **Plan** — create `plan.md` with technical context, constitution checks, repository touchpoints, testing strategy, rate-limit impact, migration/rollback, and operational recovery. Add `research.md`, `data-model.md`, `contracts/`, and `quickstart.md` only when needed.
5. **Tasks** — create `tasks.md`, ordered by user story. Use exact paths and strict entries such as `- [ ] T001 [P] [US1] Add pagination fixture in test_main_script.py`. Setup/foundational/polish tasks omit the story label; `[P]` means genuinely parallel work in separate files.
6. **Analyze** — check coverage and consistency among spec, plan, tasks, this baseline, and the sibling web contract before implementation.
7. **Implement** — work in task order, preserve independent story testability, and update task checkboxes only after verification.
8. **Converge** — compare the implemented state with requirements and acceptance criteria; append traceable remediation tasks for any gaps.

Never place detailed algorithms in `spec.md`. Put implementation decisions in `plan.md` or supporting design artifacts. Never use a README or an issue as a substitute for the feature spec.

## 7. Engineering principles and gates

- **Correctness before freshness:** Never replace the last good public snapshot with partial results.
- **Bounded upstream work:** Preserve pagination bounds, timeouts, pacing, explicit rate-limit exit, and scheduled retry behavior.
- **Reconciliation:** Incremental speed MUST be paired with periodic full refresh so edits/deletions eventually converge.
- **Credential safety:** Preserve TLS verification, secret hygiene, refresh-token conflict detection, and ETag concurrency control.
- **Stable contracts:** Shared blob schemas, units, identities, names, and timestamp semantics require coordinated specs.
- **Deterministic identities:** Deduplicate by immutable IDs, never display names.
- **Smallest viable design:** Prefer direct Python/Azure Functions changes over new infrastructure unless the plan records a demonstrated need.
- **Testable stories:** Changed behavior MUST have isolated tests without production Strava/Azure access.

Before implementation, the plan MUST answer:

- Can this run increase Strava request volume or approach rate limits?
- Can a failure publish partial or misleading data?
- Does it modify shared schema, units, identity, or time-zone semantics?
- Does it race with athlete reauthorization in the Flask app?
- How will incremental and full-refresh paths both be tested?
- What is the safe rollback or recovery procedure?

## 8. Local development and verification

Use Python 3.11 (the CI and Azure runtime version) with dependencies from `requirements.txt`. The project reads process environment variables and does not automatically load `.env` files.

`config.py` fails at import without the required settings, and `test_main_script.py` does not set defaults, so tests need placeholder values:

```bash
python -m pip install -r requirements.txt
STRAVA_CLIENT_ID=test STRAVA_CLIENT_SECRET=test \
AZURE_STORAGE_CONNECTION_STRING='DefaultEndpointsProtocol=https;AccountName=test;AccountKey=dGVzdA==;EndpointSuffix=core.windows.net' \
python -m unittest test_main_script -v
python run_local.py   # real settings; reads live Strava and writes live blobs
```

**Every push to `main` runs the tests and deploys to the production Function App.** Do not push to `main` until the change is complete; coordinated contract changes MUST be deployed in an order that keeps the currently deployed Flask app working.

Completed feature specifications: `001-sync-correctness`, `002-validation-calendar`, `003-activity-response-validation`, `004-cache-authorization-safety`, `005-token-merge-contract`, `006-publish-profile-photos`, `007-tie-breaking`, `008-revoked-athletes`, `009-pinned-dependencies`, `010-rejected-access-tokens`, `011-save-refreshed-tokens-at-once`, `012-distance-challenges`, `013-strava-webhooks`, `014-run-status`. Number new features from `015`.

Use placeholder values based on `.env.example`; never commit `.env` or real credentials. Unit tests MUST mock Strava and Azure and MUST NOT mutate live blobs.

`python manual_full_refresh.py` is operationally destructive to the configured activity cache, including the final monthly winners in `__winners__`, which the next run re-freezes from current data, and saved challenge standings in `__challenges__`, which are lost for a challenge that has already ended. Before running it, resolve and verify the exact storage account, container, and blob; obtain explicit operator intent; and understand that recovery requires a successful full Strava fetch. Do not use it as a routine test command.

For changes to the Function adapter, test retry exhaustion, rate-limit bypass, and import failure. For batch changes, test successful and failing athletes, cache writes, year rollover, empty datasets, malformed upstream payloads, and concurrent token updates as applicable.

### Dependencies

`requirements-direct.txt` lists the direct dependencies. `requirements.txt` is a generated lock that pins every installed package, including indirect ones, with SHA-256 hashes for the Function runtime (Python 3.11, Linux x86_64, binary wheels), so CI installs exactly the tested versions and pip rejects any package whose hash does not match (spec 009). Never edit the lock by hand. To change a dependency, edit `requirements-direct.txt` and regenerate:

```bash
uv pip compile requirements-direct.txt --python-version 3.11 --python-platform x86_64-manylinux2014 --generate-hashes -o requirements.txt
```

Dependabot (`.github/dependabot.yml`) opens one grouped pull request per month for Python packages and GitHub Actions, resolving for the Python in `.python-version` (3.11) and ignoring `azure-functions` major updates, whose 2.x line requires Python 3.13; pull requests run the tests without deploying, and merging to `main` deploys. If Dependabot cannot update the `uv`-generated lock, regenerate it with the command above, or switch the lock to `pip-compile`, which Dependabot supports.

## 9. Known policy questions

These are not permission to change behavior. Resolve them through `clarify` when a feature touches them:

- The batch retries most failures three times with 60-second waits, but errors inside the per-athlete loop are accumulated rather than retried individually.
- Publishing an otherwise valid snapshot with zero athletes is not separately governed.

Resolved: revoked athletes (spec 008). They are detected on the next run, skipped, and their data deleted; completed months' winners are final 7 days after the month ends.

## 10. Definition of done

A change is complete only when:

- every in-scope `FR-###`, `SC-###`, and acceptance scenario maps to completed tasks and evidence;
- relevant automated tests pass and no test accesses live Strava or Azure resources;
- incremental, full-refresh, rate-limit, and failure paths affected by the change are verified;
- shared contract changes are implemented and verified in both apps;
- configuration or schedule changes are reflected in `.env.example`, `README.md`, and Azure binding files as applicable;
- logs and diffs contain no secrets;
- spec, plan, tasks, code, and documentation describe the same behavior.
