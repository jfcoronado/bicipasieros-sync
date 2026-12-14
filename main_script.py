import logging
import requests
import json
import time
import math
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from azure.storage.blob import BlobServiceClient
import certifi
from azure.core import MatchConditions
from azure.core.exceptions import (
    ResourceExistsError,
    ResourceModifiedError,
    ResourceNotFoundError,
)
from config import (
    ACTIVITIES_BLOB_NAME,
    AZURE_STORAGE_CONNECTION_STRING,
    AZURE_STORAGE_CONTAINER,
    CACHE_BLOB_NAME,
    FULL_REFRESH_INTERVAL_DAYS,
    POLL_INTERVAL_HOURS,
    STRAVA_CLIENT_ID,
    STRAVA_CLIENT_SECRET,
    TOKEN_BLOB_NAME,
    WEBHOOK_EVENTS_PREFIX,
)

PANAMA_TZ = ZoneInfo('America/Panama')
CACHE_METADATA_KEY = '__metadata__'
PHOTOS_CACHE_KEY = '__photos__'
PHOTO_REFRESH_INTERVAL = timedelta(days=1)
# Refresh access tokens this long before they expire, so one never expires in
# the middle of an athlete's requests (spec 010).
TOKEN_REFRESH_MARGIN_SECONDS = 600
WINNERS_CACHE_KEY = '__winners__'
# Completed months become final this long after they end (spec 008).
WINNERS_FINAL_AFTER = timedelta(days=7)
CHALLENGES_CACHE_KEY = '__challenges__'
# Fixed-date distance challenges (spec 012). `start` and `end` are inclusive
# Panama calendar days inside one calendar year, because the activity cache
# only holds the current year.
CHALLENGES = (
    {'id': 'navidad-2026', 'name': 'Reto Navideño', 'theme': 'navidad',
     'start': '2026-12-01', 'end': '2026-12-31'},
)
# A challenge is published from this long before it starts until this long
# after it ends.
CHALLENGE_ANNOUNCED_BEFORE = timedelta(days=30)
CHALLENGE_SHOWN_AFTER = timedelta(days=31)
# Webhook events (spec 013). The timer runs every POLL_WINDOW; the run starting
# in the first window of a polling hour polls every athlete.
POLL_WINDOW = timedelta(minutes=5)
# Older events are dropped: the weekly full refresh has reconciled them.
EVENT_MAX_AGE = timedelta(days=7)
# Bounds the Strava requests one run spends on events; the rest wait.
MAX_EVENT_LOOKUPS_PER_RUN = 100
# Strava's placeholder for athletes without a picture.
DEFAULT_PHOTO_SUFFIXES = ('avatar/athlete/large.png', 'avatar/athlete/medium.png')


class StravaAuthorizationRevoked(RuntimeError):
    """Raised when Strava rejects an athlete's credentials as revoked (spec 008)."""


def _is_invalid_refresh_token(response):
    try:
        body = response.json()
    except ValueError:
        return False
    errors = body.get('errors') if isinstance(body, dict) else None
    return isinstance(errors, list) and any(
        isinstance(error, dict)
        and error.get('resource') == 'RefreshToken'
        and error.get('code') == 'invalid'
        for error in errors
    )


class StravaAccessTokenRejected(RuntimeError):
    """Raised on a 401 from an API endpoint (spec 010).

    A 401 alone does not prove revocation: Strava sends the same response for an
    access token that expired or was replaced. Only a rejected refresh does.
    `missing_permission` is set when Strava says the authorization lacks a scope.
    """

    def __init__(self, message, missing_permission=False):
        super().__init__(message)
        self.missing_permission = missing_permission


def _rejected_access_token(response):
    try:
        body = response.json()
    except ValueError:
        body = None
    errors = body.get('errors') if isinstance(body, dict) else None
    missing = isinstance(errors, list) and any(
        isinstance(error, dict) and error.get('code') == 'missing'
        and str(error.get('field', '')).endswith('_permission')
        for error in errors
    )
    return StravaAccessTokenRejected(
        "Strava rejected the access token.", missing_permission=missing
    )


class StravaRateLimitError(RuntimeError):
    """Raised when Strava asks the synchronization process to stop."""

# Initialize Azure Blob Service Client
blob_service_client = None
token_blob_client = None
cache_blob_client = None
activities_blob_client = None
events_container_client = None
session = None

def init_clients():
    global blob_service_client, token_blob_client, cache_blob_client, activities_blob_client
    global events_container_client, session
    if blob_service_client is None:
        blob_service_client = BlobServiceClient.from_connection_string(
            AZURE_STORAGE_CONNECTION_STRING
        )
        token_blob_client = blob_service_client.get_blob_client(
            container=AZURE_STORAGE_CONTAINER, blob=TOKEN_BLOB_NAME
        )
        cache_blob_client = blob_service_client.get_blob_client(
            container=AZURE_STORAGE_CONTAINER, blob=CACHE_BLOB_NAME
        )
        activities_blob_client = blob_service_client.get_blob_client(
            container=AZURE_STORAGE_CONTAINER, blob=ACTIVITIES_BLOB_NAME
        )
        events_container_client = blob_service_client.get_container_client(
            AZURE_STORAGE_CONTAINER
        )
    
    if session is None:
        session = requests.Session()
        session.verify = certifi.where()

# Refresh expired access token
def refresh_access_token(refresh_token):
    url = "https://www.strava.com/oauth/token"
    payload = {
        'client_id': STRAVA_CLIENT_ID,
        'client_secret': STRAVA_CLIENT_SECRET,
        'grant_type': 'refresh_token',
        'refresh_token': refresh_token
    }
    response = session.post(url, data=payload, timeout=(5, 20))
    if response.status_code == 429:
        raise StravaRateLimitError(
            "Strava API rate limit exceeded during token refresh."
        )
    if response.status_code == 401 or (
        response.status_code == 400 and _is_invalid_refresh_token(response)
    ):
        raise StravaAuthorizationRevoked("Strava rejected the refresh token.")
    response.raise_for_status()
    return response.json()

def parse_token_records(blob_data):
    """Normalize the legacy root without treating corrupt credentials as empty."""
    records = json.loads(blob_data)
    if isinstance(records, dict):
        return [records]
    if not isinstance(records, list):
        raise ValueError("Token blob must contain an array or legacy object.")
    return records


def has_athlete_identity(token):
    """Check identity structure; credential failures remain batch failures."""
    if not isinstance(token, dict) or not isinstance(token.get('athlete'), dict):
        return False
    athlete_id = token['athlete'].get('id')
    return (type(athlete_id) is int or
            isinstance(athlete_id, str) and bool(athlete_id.strip()))


def select_authorizations(tokens):
    """Select one authorization per cache identity, preferring the latest expiry."""
    selected = {}
    for token in tokens:
        if not has_athlete_identity(token):
            continue
        athlete_id = str(token['athlete']['id'])
        current = selected.get(athlete_id)
        if current is None:
            selected[athlete_id] = token
        elif token != current:
            expiries = (current.get('expires_at'), token.get('expires_at'))
            if any(type(expiry) not in (int, float) or not math.isfinite(expiry)
                   for expiry in expiries):
                raise ValueError(
                    "Conflicting authorizations require finite numeric expires_at."
                )
            if expiries[1] > expiries[0]:
                selected[athlete_id] = token
    return selected


# Save tokens to Azure Blob Storage
def save_tokens(token_updates):
    """Merge refreshed tokens without removing concurrent authorizations."""
    for _ in range(5):
        if token_blob_client.exists():
            downloader = token_blob_client.download_blob()
            current_tokens = parse_token_records(downloader.readall())
            athlete_ids = select_authorizations(current_tokens)
            # The Function does not own removal of malformed credential records.
            unrecognized_records = [
                token for token in current_tokens if not has_athlete_identity(token)
            ]
            changed = False
            for token, expected_refresh_token in token_updates:
                athlete_id = str(token['athlete']['id'])
                current = athlete_ids.get(athlete_id)
                if current and current.get('refresh_token') != expected_refresh_token:
                    logging.warning(
                        "Skipping refreshed token for athlete %s because a newer "
                        "authorization was saved concurrently.",
                        athlete_id,
                    )
                    continue
                athlete_ids[athlete_id] = token
                changed = True

            if not changed:
                return

            try:
                token_blob_client.upload_blob(
                    json.dumps(list(athlete_ids.values()) + unrecognized_records),
                    overwrite=True,
                    etag=downloader.properties.etag,
                    match_condition=MatchConditions.IfNotModified,
                )
                return
            except ResourceModifiedError:
                continue
        else:
            try:
                token_blob_client.upload_blob(
                    json.dumps([token for token, _ in token_updates]),
                    overwrite=False,
                )
                return
            except ResourceExistsError:
                continue

    raise RuntimeError("Token blob changed repeatedly; refreshed tokens were not saved.")

def remove_revoked_tokens(revoked):
    """Delete revoked athletes' records unless a newer authorization replaced them.

    `revoked` holds (athlete ID, refresh token in use when Strava rejected it).
    Other records, including unrecognized ones, keep their order (spec 008).
    """
    used = dict(revoked)
    for _ in range(5):
        if not token_blob_client.exists():
            return
        downloader = token_blob_client.download_blob()
        records = parse_token_records(downloader.readall())
        current = select_authorizations(records)
        removable = set()
        for athlete_id, refresh_token in used.items():
            selected = current.get(athlete_id)
            if selected is None:
                continue
            if selected.get('refresh_token') != refresh_token:
                logging.warning(
                    "Keeping athlete %s: a newer authorization was saved after the "
                    "revocation.", athlete_id,
                )
                continue
            removable.add(athlete_id)
        if not removable:
            return
        kept = [
            record for record in records
            if not (has_athlete_identity(record)
                    and str(record['athlete']['id']) in removable)
        ]
        try:
            token_blob_client.upload_blob(
                json.dumps(kept),
                overwrite=True,
                etag=downloader.properties.etag,
                match_condition=MatchConditions.IfNotModified,
            )
            return
        except ResourceModifiedError:
            continue
    raise RuntimeError("Token blob changed repeatedly; revoked athletes were not removed.")


# Load tokens from Azure Blob Storage
def load_tokens():
    if token_blob_client.exists():
        blob_data = token_blob_client.download_blob().readall()
        tokens = parse_token_records(blob_data)
        return list(select_authorizations(tokens).values())
    else:
        raise Exception("Token file not found. Run the authorization first.")

# Get valid access token
def get_valid_access_token(token_data, force=False):
    if force or time.time() > token_data['expires_at'] - TOKEN_REFRESH_MARGIN_SECONDS:
        refreshed_token_data = refresh_access_token(token_data['refresh_token'])
        token_data.update(refreshed_token_data)
        # batch_process saves the refreshed token at once (spec 011).
    return token_data['access_token']

# Get activities for a user (filtered by year)
def get_activities(access_token, start_date, end_date):
    url = "https://www.strava.com/api/v3/athlete/activities"
    headers = {'Authorization': f'Bearer {access_token}'}
    page = 1
    all_activities = []

    while True:
        params = {'page': page, 'per_page': 200, 'before': end_date, 'after': start_date}
        response = session.get(url, headers=headers, params=params, timeout=20)

        # Handle rate limits
        if response.status_code == 429:
            raise StravaRateLimitError(
                "Strava API rate limit exceeded; waiting for the next scheduled run."
            )
        if response.status_code == 401:
            raise _rejected_access_token(response)

        response.raise_for_status()
        activities = response.json()
        if not isinstance(activities, list):
            raise ValueError("Strava activity page must be a JSON array.")

        # Stop if no more activities
        if not activities:
            break

        # Filter only outdoor rides
        filtered_activities = [
            activity for activity in activities if is_outdoor_ride(activity)
        ]

        # Add filtered activities
        all_activities.extend(filtered_activities)

        # Optimization: If we received fewer items than per_page, we are on the last page.
        if len(activities) < 200:
            break

        page += 1
        time.sleep(1)  # Prevent hitting rate limits

    return all_activities

def is_outdoor_ride(activity):
    return activity.get('type') == 'Ride' and activity.get('trainer') == 0


def activity_record(activity):
    """The fields of a Strava activity kept in the activity cache."""
    return {
        'id': activity['id'],
        'start_date': activity['start_date'],
        'start_date_local': activity.get('start_date_local', activity['start_date']),
        'distance': activity.get('distance', 0),
        'total_elevation_gain': activity.get('total_elevation_gain', 0),
    }


def get_activity(access_token, activity_id):
    """One activity as the athlete sees it, or None if it is gone or not theirs."""
    url = f"https://www.strava.com/api/v3/activities/{activity_id}"
    headers = {'Authorization': f'Bearer {access_token}'}
    response = session.get(url, headers=headers, timeout=(5, 20))
    if response.status_code == 429:
        raise StravaRateLimitError(
            "Strava API rate limit exceeded while reading a webhook activity."
        )
    if response.status_code == 401:
        raise _rejected_access_token(response)
    if response.status_code in (403, 404):
        return None
    response.raise_for_status()
    activity = response.json()
    if not isinstance(activity, dict):
        raise ValueError("Strava activity must be a JSON object.")
    return activity


def display_key(value, places):
    """The value as the web page shows it: half-up to `places` decimals (spec 007)."""
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def fold_name(name):
    """Name for alphabetical tie-breaking, ignoring accents and case."""
    decomposed = unicodedata.normalize('NFD', name or '')
    return ''.join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def id_key(athlete_id):
    """Last-resort tie-breaker: numeric IDs in numeric order, others after."""
    text = str(athlete_id)
    return (0, int(text), '') if text.isdigit() else (1, 0, text)


def rank_athletes(rows):
    """Order rows and assign shared positions by the tie rule (spec 007).

    Distance (0.1 km) then elevation (1 m), both as the page shows them, then name
    ignoring accents and case, then athlete ID. Rows equal on both totals share a
    rank and the next rank is skipped (1, 2, 2, 4).
    """
    def totals(row):
        return display_key(row['distance'], 1), display_key(row['elevation'], 0)

    rows.sort(key=lambda row: (
        -totals(row)[0], -totals(row)[1], fold_name(row['name']), id_key(row['athlete_id'])
    ))
    for index, row in enumerate(rows):
        if index and totals(row) == totals(rows[index - 1]):
            row['rank'] = rows[index - 1]['rank']
        else:
            row['rank'] = index + 1


def usable_photo_url(value):
    """Return an absolute https photo URL, or None for anything else."""
    if not isinstance(value, str) or not value.startswith('https://'):
        return None
    if urlsplit(value).path.endswith(DEFAULT_PHOTO_SUFFIXES):
        return None
    return value


def fetch_athlete_profile(access_token):
    url = "https://www.strava.com/api/v3/athlete"
    headers = {'Authorization': f'Bearer {access_token}'}
    response = session.get(url, headers=headers, timeout=(5, 20))
    if response.status_code == 429:
        raise StravaRateLimitError(
            "Strava API rate limit exceeded during profile refresh."
        )
    if response.status_code == 401:
        raise _rejected_access_token(response)
    response.raise_for_status()
    profile = response.json()
    if not isinstance(profile, dict):
        raise ValueError("Strava athlete profile must be a JSON object.")
    return profile


def resolve_photo(token, athlete_id, photo_cache, now_utc):
    """Return (photo URL or None, whether photo_cache changed).

    The current profile is fetched at most once per PHOTO_REFRESH_INTERVAL. A
    failed fetch keeps the last known photo and is retried on the next run; only a
    rate limit propagates.
    """
    entry = photo_cache.get(athlete_id)
    entry = entry if isinstance(entry, dict) else {}
    refreshed_at = _parse_utc(entry.get('refreshed_at'))
    if refreshed_at and now_utc - refreshed_at < PHOTO_REFRESH_INTERVAL:
        return usable_photo_url(entry.get('url')), False
    try:
        profile = fetch_athlete_profile(token['access_token'])
    except (StravaRateLimitError, StravaAuthorizationRevoked, StravaAccessTokenRejected):
        raise
    except Exception:
        logging.warning(
            "Could not refresh the profile photo for athlete %s; using the last "
            "known photo.", athlete_id,
        )
        known = entry.get('url') if 'url' in entry else token['athlete'].get('profile')
        return usable_photo_url(known), False
    url = usable_photo_url(profile.get('profile'))
    photo_cache[athlete_id] = {'url': url, 'refreshed_at': now_utc.isoformat()}
    return url, True


def _parse_utc(value):
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def month_is_final(month_key, now):
    """True once the month ended at least WINNERS_FINAL_AFTER ago, in Panama time."""
    year, month = (int(part) for part in month_key.split('-'))
    next_month = datetime(year + month // 12, month % 12 + 1, 1, tzinfo=PANAMA_TZ)
    return now.astimezone(PANAMA_TZ) >= next_month + WINNERS_FINAL_AFTER


def compute_monthly_leaders_for_all_unique(athlete_stats_list, current_month=None, final=None):
    """
    athlete_stats_list: list of tuples (athlete_id, athlete_name, monthly_stats)
    monthly_stats is a dict: {'YYYY-MM': {'distance': X, 'elevation': Y}}
    Returns two dictionaries (one for distance, one for elevation) with keys as months (YYYY-MM)
    and values as: {'name': <leader's name>, 'distance'/'elevation': <total in km/m>}
    Note: The current month is skipped. Months in `final` ({'YYYY-MM':
    {'distance': entry, 'elevation': entry}}) are published as stored, and their
    winners still count toward the one-win-per-category rule (spec 008).
    """
    final = final or {}
    monthly_data = {}
    # Accumulate distances and elevation for each athlete per month.
    athlete_names = {}
    for athlete_id, athlete_name, stats in athlete_stats_list:
        athlete_names[athlete_id] = athlete_name
        for month, values in stats.items():
            if month not in monthly_data:
                monthly_data[month] = {}
            # Since stats are pre-aggregated per athlete, we can assign directly
            monthly_data[month][athlete_id] = values

    sorted_months = sorted(set(monthly_data) | set(final))
    distance_winners = set()
    elevation_winners = set()
    distance_leaders = {}
    elevation_leaders = {}
    if current_month is None:
        current_month = datetime.now(PANAMA_TZ).strftime('%Y-%m')

    for month in sorted_months:
        if month == current_month:
            continue

        if month in final:
            for category, winners, leaders in (
                ('distance', distance_winners, distance_leaders),
                ('elevation', elevation_winners, elevation_leaders),
            ):
                entry = dict(final[month][category])
                if entry.get('athlete_id') is not None:
                    winners.add(entry['athlete_id'])
                leaders[month] = entry
            continue

        # Distance leaders
        eligible_dist = {athlete: data['distance'] for athlete, data in monthly_data[month].items() if athlete not in distance_winners}
        if eligible_dist:
            leader_dist = _monthly_leader(eligible_dist, monthly_data[month], athlete_names, 'distance')
            distance_winners.add(leader_dist)
            distance_leaders[month] = {
                'athlete_id': leader_dist,
                'name': athlete_names[leader_dist],
                'distance': round(eligible_dist[leader_dist] / 1000, 2),
            }
        else:
            distance_leaders[month] = {'name': None, 'distance': 0}

        # Elevation leaders
        eligible_elev = {athlete: data['elevation'] for athlete, data in monthly_data[month].items() if athlete not in elevation_winners}
        if eligible_elev:
            leader_elev = _monthly_leader(eligible_elev, monthly_data[month], athlete_names, 'elevation')
            elevation_winners.add(leader_elev)
            elevation_leaders[month] = {
                'athlete_id': leader_elev,
                'name': athlete_names[leader_elev],
                'elevation': round(eligible_elev[leader_elev], 2),
            }
        else:
            elevation_leaders[month] = {'name': None, 'elevation': 0}

    return distance_leaders, elevation_leaders

def _monthly_leader(eligible, month_totals, athlete_names, category):
    """Pick one winner among eligible athletes by the tie rule (spec 007).

    Highest total in the category, then in the other category, both as the page
    shows them (0.1 km, 1 m), then name ignoring accents and case, then ID.
    """
    def shown(values, metric):
        if metric == 'distance':
            return display_key(round(values['distance'] / 1000, 2), 1)
        return display_key(round(values['elevation'], 2), 0)

    other = 'elevation' if category == 'distance' else 'distance'
    return min(eligible, key=lambda athlete: (
        -shown(month_totals[athlete], category),
        -shown(month_totals[athlete], other),
        fold_name(athlete_names[athlete]),
        id_key(athlete),
    ))


def visible_challenges(today, challenges=CHALLENGES):
    """Challenges to publish on Panama date `today`, in definition order."""
    visible = []
    for challenge in challenges:
        start = date.fromisoformat(challenge['start'])
        end = date.fromisoformat(challenge['end'])
        if start - CHALLENGE_ANNOUNCED_BEFORE <= today <= end + CHALLENGE_SHOWN_AFTER:
            visible.append(challenge)
    return visible


def challenge_totals(activities, challenge):
    """(rides, metres, elevation metres) of rides on the challenge's Panama days.

    `start_date_local` is the athlete's local wall-clock time, so a ride counts on
    the day it was ridden, as for monthly winners.
    """
    count = distance = elevation = 0
    for activity in activities:
        day = activity.get('start_date_local', activity['start_date'])[:10]
        if challenge['start'] <= day <= challenge['end']:
            count += 1
            distance += activity.get('distance', 0)
            elevation += activity.get('total_elevation_gain', 0)
    return count, distance, elevation


def challenge_standings(rows):
    """Rank challenge rows with the annual tie rule (spec 007)."""
    rows = [dict(row) for row in rows]
    rank_athletes(rows)
    return [{key: row[key] for key in
             ('rank', 'athlete_id', 'name', 'activities', 'distance', 'elevation')}
            for row in rows]


def _valid_standings(value):
    return isinstance(value, list) and all(
        isinstance(row, dict) and isinstance(row.get('name'), str) for row in value
    )


def load_activities_cache():
    if activities_blob_client.exists():
        try:
            blob_data = activities_blob_client.download_blob().readall()
            cache = json.loads(blob_data)
            if isinstance(cache, dict):
                return cache
            logging.warning("Activity cache root is not an object; rebuilding it.")
        except json.JSONDecodeError:
            logging.warning(
                "Activity cache contains invalid JSON; rebuilding it."
            )
    return {}

def save_activities_cache(data):
    activities_blob_client.upload_blob(json.dumps(data), overwrite=True)


def full_refresh_is_due(activities_cache, now_utc):
    metadata = activities_cache.get(CACHE_METADATA_KEY)
    if not isinstance(metadata, dict):
        return True
    last_refresh = metadata.get('last_full_refresh')
    if not last_refresh:
        return True
    try:
        last_refresh_time = datetime.fromisoformat(last_refresh)
    except (TypeError, ValueError):
        return True
    if last_refresh_time.tzinfo is None:
        last_refresh_time = last_refresh_time.replace(tzinfo=timezone.utc)
    return now_utc - last_refresh_time >= timedelta(
        days=FULL_REFRESH_INTERVAL_DAYS
    )

def polling_due(now_utc):
    """True for the run that starts in the first window of a polling hour."""
    now_panama = now_utc.astimezone(PANAMA_TZ)
    hour_start = now_panama.replace(minute=0, second=0, microsecond=0)
    return (now_panama.hour % POLL_INTERVAL_HOURS == 0
            and now_panama - hour_start < POLL_WINDOW)


def load_webhook_events():
    """Pending webhook events as (blob name, record or None), oldest first."""
    events = []
    for blob in events_container_client.list_blobs(name_starts_with=WEBHOOK_EVENTS_PREFIX):
        try:
            record = json.loads(events_container_client.download_blob(blob.name).readall())
        except ResourceNotFoundError:
            continue
        except (ValueError, UnicodeDecodeError):
            record = None
        events.append((blob.name, record))
    events.sort(key=lambda event: event[0])
    return events


def delete_webhook_events(names):
    for name in names:
        try:
            events_container_client.delete_blob(name)
        except ResourceNotFoundError:
            pass


def plan_webhook_events(events, known_ids, now_utc):
    """Group pending events by athlete (spec 013).

    Returns (activity IDs to re-read per athlete, athletes whose deauthorization
    must be confirmed, event names per athlete, names to discard). Events beyond
    MAX_EVENT_LOOKUPS_PER_RUN appear in none of them and wait for the next run.
    """
    lookups, deauthorized, names, discard = {}, set(), {}, []
    lookup_count = 0
    oldest = (now_utc - EVENT_MAX_AGE).timestamp()
    for name, record in events:
        if not isinstance(record, dict):
            logging.warning("Discarding unreadable webhook event %s.", name)
            discard.append(name)
            continue
        athlete_id = str(record.get('owner_id'))
        event_time = record.get('event_time')
        if athlete_id not in known_ids or not isinstance(event_time, int):
            discard.append(name)
            continue
        if event_time < oldest:
            logging.warning("Discarding webhook event %s older than %s.", name, EVENT_MAX_AGE)
            discard.append(name)
            continue
        if record.get('object_type') == 'athlete':
            deauthorized.add(athlete_id)
        elif type(record.get('object_id')) is int:
            ids = lookups.setdefault(athlete_id, [])
            if record['object_id'] not in ids:
                if lookup_count >= MAX_EVENT_LOOKUPS_PER_RUN:
                    continue
                ids.append(record['object_id'])
                lookup_count += 1
        else:
            discard.append(name)
            continue
        names.setdefault(athlete_id, []).append(name)
    return lookups, deauthorized, names, discard


def apply_activity_events(athlete_id, activity_ids, stored_activities, current_year, read):
    """Return the athlete's cached rides after re-reading each event's activity.

    `read(activity_id)` returns the activity from Strava or None. A ride is kept
    only if it is an outdoor ride of this athlete in the current year, so a forged
    event can never add or remove anything Strava does not confirm.
    """
    by_id = {activity['id']: activity for activity in stored_activities}
    for activity_id in activity_ids:
        activity = read(activity_id)
        by_id.pop(activity_id, None)
        if (isinstance(activity, dict) and activity.get('id') == activity_id
                and is_outdoor_ride(activity)
                and isinstance(activity.get('athlete'), dict)
                and str(activity['athlete'].get('id')) == athlete_id
                and isinstance(activity.get('start_date'), str)
                and activity.get('start_date_local', activity['start_date'])
                    .startswith(str(current_year))):
            by_id[activity_id] = activity_record(activity)
    return sorted(by_id.values(), key=lambda activity: activity['start_date'])


def cached_photo_url(token, athlete_id, photo_cache):
    """The last known photo, without asking Strava (runs that do not poll)."""
    entry = photo_cache.get(athlete_id)
    entry = entry if isinstance(entry, dict) else {}
    known = entry.get('url') if 'url' in entry else token['athlete'].get('profile')
    return usable_photo_url(known)


def batch_process(poll=True):
    """Synchronize, rank and publish.

    With `poll`, every athlete's new rides are fetched (and the year re-fetched
    when a full refresh is due). Without it, the run only applies pending webhook
    events and returns at once when there are none (spec 013).
    """
    now_utc = datetime.now(timezone.utc)
    now_panama = now_utc.astimezone(PANAMA_TZ)
    init_clients()
    events = load_webhook_events()
    if not poll and not events:
        logging.info("No webhook events pending and polling is not due.")
        return None
    tokens = load_tokens()
    cached_data = []
    activities_cache = load_activities_cache()
    athlete_stats_list = []
    processing_errors = []
    revoked = []  # (athlete ID, refresh token in use) for spec 008
    
    # Optimization: Track changes to avoid unnecessary blob writes
    cache_dirty = False
    
    # Compute start and end dates for the current year
    current_year = now_panama.year
    year_start_date = int(
        datetime(current_year, 1, 1, tzinfo=PANAMA_TZ).timestamp()
    )
    year_end_date = int(
        datetime(current_year + 1, 1, 1, tzinfo=PANAMA_TZ).timestamp()
    )
    full_refresh = poll and full_refresh_is_due(activities_cache, now_utc)
    known_ids = {str(token['athlete']['id']) for token in tokens}
    event_lookups, event_deauthorized, event_names, done_events = plan_webhook_events(
        events, known_ids, now_utc)
    # Athletes whose events could not be applied keep them for the next run, and
    # their possibly stale data must not shape final results.
    failed_event_athletes = set()
    # Copied so a failed run never changes the loaded cache; stored back only
    # when a photo was refreshed.
    photo_cache = activities_cache.get(PHOTOS_CACHE_KEY)
    photo_cache = dict(photo_cache) if isinstance(photo_cache, dict) else {}
    athlete_photos = {}
    challenges = visible_challenges(now_panama.date())
    challenge_rows = {challenge['id']: [] for challenge in challenges}
    logging.info(
        "Activity synchronization mode: %s; %s webhook events pending.",
        "full" if full_refresh else "incremental" if poll else "events only",
        len(events),
    )

    def refresh(token, force=False):
        # Saved at once (spec 011): Strava may invalidate the old refresh token,
        # so a run that crashes, times out or is retried later must never be
        # left holding only the old one, which would read as a revocation.
        old_access_token = token.get('access_token')
        old_refresh_token = token.get('refresh_token')
        token['access_token'] = get_valid_access_token(token, force=force)
        if token['access_token'] != old_access_token:
            save_tokens([(token.copy(), old_refresh_token)])

    def call_strava(token, request):
        """Run `request(access_token)`, retrying a 401 once with a forced refresh.

        Only a refresh Strava rejects raises StravaAuthorizationRevoked; any other
        401 is an ordinary failure, so an active athlete is never deleted (spec 010).
        """
        try:
            return request(token['access_token'])
        except StravaAccessTokenRejected as exc:
            if exc.missing_permission:
                raise RuntimeError(
                    "the authorization lacks permission to read activities; the "
                    "athlete must reconnect and allow it"
                ) from exc
            logging.warning(
                "Athlete %s: Strava rejected the access token; refreshing it and "
                "retrying once.", token['athlete']['id'],
            )
        refresh(token, force=True)
        try:
            return request(token['access_token'])
        except StravaAccessTokenRejected as exc:
            raise RuntimeError(
                "Strava rejected a freshly refreshed access token"
            ) from exc

    for token in tokens:
        try:
            athlete_id = str(token['athlete']['id'])
            activity_events = event_lookups.get(athlete_id, [])
            # Athletes new since the last poll are fetched at once.
            fetch = poll or athlete_id not in activities_cache
            contacts_strava = (fetch or bool(activity_events)
                               or athlete_id in event_deauthorized)
            if contacts_strava:
                # A deauthorization event is only believed once Strava rejects
                # the refresh token; then StravaAuthorizationRevoked handles it.
                refresh(token, force=athlete_id in event_deauthorized)

            # Get athlete info from token to save API calls
            athlete_name = f"{token['athlete']['firstname']} {token['athlete']['lastname']}"
            
            # Full reconciliation must not depend on the old derived records.
            stored_activities = []
            fetch_start = year_start_date
            if not full_refresh:
                stored_activities = [
                    activity for activity in activities_cache.get(athlete_id, [])
                    if activity.get('start_date_local', activity['start_date']).startswith(
                        str(current_year)
                    )
                ]
                logging.info(
                    "Athlete %s (%s): Found %s cached activities for %s.",
                    athlete_id, athlete_name, len(stored_activities), current_year,
                )
                if stored_activities:
                    last_activity_time = stored_activities[-1]['start_date']
                    # Overlap the last cached activity by one second.
                    fetch_start = int(
                        datetime.fromisoformat(
                            last_activity_time.replace('Z', '+00:00')
                        ).timestamp()
                    ) - 1

            logging.info(
                "Athlete %s: Fetching new activities since %s UTC.",
                athlete_id,
                datetime.fromtimestamp(fetch_start, timezone.utc).strftime(
                    '%Y-%m-%d %H:%M:%S'
                ),
            )

            # Fetch new activities
            new_activities = call_strava(
                token,
                lambda access_token: get_activities(access_token, fetch_start, year_end_date),
            ) if fetch else []
            logging.info(f"Athlete {athlete_id}: Fetched {len(new_activities)} new raw activities from Strava API.")
            
            # Merge new activities
            existing_ids = {a['id'] for a in stored_activities}
            newly_added_count = 0
            for activity in new_activities:
                if activity['id'] not in existing_ids:
                    stored_activities.append(activity_record(activity))
                    existing_ids.add(activity['id'])
                    newly_added_count += 1
            logging.info(f"Athlete {athlete_id}: Merged {newly_added_count} new unique activities.")
            
            if full_refresh or newly_added_count > 0 or athlete_id not in activities_cache:
                stored_activities.sort(key=lambda x: x['start_date'])
                activities_cache[athlete_id] = stored_activities
                cache_dirty = True
                logging.info(f"Athlete {athlete_id}: Total activities to be cached: {len(stored_activities)}.")

            if activity_events:
                try:
                    updated = apply_activity_events(
                        athlete_id, activity_events, stored_activities, current_year,
                        lambda activity_id: call_strava(
                            token, lambda access_token: get_activity(access_token, activity_id)),
                    )
                except (StravaRateLimitError, StravaAuthorizationRevoked):
                    raise
                except Exception as exc:
                    logging.error(
                        "Athlete %s: could not apply webhook events; keeping them "
                        "for the next run: %s", athlete_id, exc,
                    )
                    failed_event_athletes.add(athlete_id)
                else:
                    logging.info(
                        "Athlete %s: applied %s webhook activity events.",
                        athlete_id, len(activity_events),
                    )
                    if updated != stored_activities:
                        stored_activities = updated
                        activities_cache[athlete_id] = stored_activities
                        cache_dirty = True

            # Optimization: Calculate yearly totals AND monthly stats in a single pass
            total_distance = 0
            total_elevation_gain = 0
            total_activities = len(stored_activities)
            athlete_monthly_stats = {}

            for activity in stored_activities:
                dist = activity.get('distance', 0)
                elev = activity.get('total_elevation_gain', 0)
                
                # Yearly totals
                total_distance += dist
                total_elevation_gain += elev
                
                # Monthly aggregation
                month = activity.get(
                    'start_date_local', activity['start_date']
                )[:7]
                if month not in athlete_monthly_stats:
                    athlete_monthly_stats[month] = {'distance': 0, 'elevation': 0}
                athlete_monthly_stats[month]['distance'] += dist
                athlete_monthly_stats[month]['elevation'] += elev

            if contacts_strava:
                photo_url, photo_changed = call_strava(
                    token,
                    lambda _: resolve_photo(token, athlete_id, photo_cache, now_utc),
                )
            else:
                photo_url, photo_changed = cached_photo_url(token, athlete_id, photo_cache), False
            if photo_changed:
                activities_cache[PHOTOS_CACHE_KEY] = photo_cache
                cache_dirty = True
            athlete_photos[athlete_id] = photo_url

            # Append overall athlete data.
            cached_data.append({
                'athlete_id': athlete_id,
                'photo_url': photo_url,
                'name': athlete_name,
                'activities': total_activities,
                'distance': round(total_distance / 1000, 2),
                'elevation': round(total_elevation_gain, 2)
            })
            
            for challenge in challenges:
                rides, metres, climbed = challenge_totals(stored_activities, challenge)
                if rides:
                    challenge_rows[challenge['id']].append({
                        'athlete_id': athlete_id,
                        'name': athlete_name,
                        'activities': rides,
                        'distance': round(metres / 1000, 2),
                        'elevation': round(climbed, 2),
                    })

            # Collect activities for monthly leader computation.
            athlete_stats_list.append(
                (athlete_id, athlete_name, athlete_monthly_stats)
            )
            
        except StravaAuthorizationRevoked:
            athlete_id = str(token['athlete']['id'])
            logging.warning("Athlete %s revoked access; removing their data.", athlete_id)
            revoked.append((athlete_id, token.get('refresh_token')))
        except StravaRateLimitError:
            raise
        except Exception as e:
            logging.error(f"Error processing athlete {token.get('athlete', {}).get('id')}: {e}")
            processing_errors.append(token.get('athlete', {}).get('id'))
    
    # A mass "revocation" is far likelier to be a configuration problem (for
    # example a rotated client secret) than many athletes leaving at once.
    if len(revoked) >= 2 and len(revoked) * 2 > len(tokens):
        raise RuntimeError(
            f"{len(revoked)} of {len(tokens)} athletes appear revoked in one run; "
            "treating it as a configuration problem. Nothing was deleted or published."
        )

    # Final winners of this year's months (spec 008); anything else is ignored.
    stored_winners = activities_cache.get(WINNERS_CACHE_KEY)
    final_winners = {
        month: entries for month, entries in stored_winners.items()
        if month.startswith(f"{current_year}-") and isinstance(entries, dict)
        and isinstance(entries.get('distance'), dict)
        and isinstance(entries.get('elevation'), dict)
    } if isinstance(stored_winners, dict) else {}

    # Compute monthly leaders with unique winners for both distance and elevation.
    distance_monthly_leaders, elevation_monthly_leaders = compute_monthly_leaders_for_all_unique(
        athlete_stats_list, current_month=now_panama.strftime('%Y-%m'), final=final_winners
    )

    # Freeze months that just became final, but only from a complete run: an
    # athlete missing through a transient failure must not shape final results.
    complete = not processing_errors and not failed_event_athletes
    if complete:
        updated_winners = dict(final_winners)
        for month in distance_monthly_leaders:
            if month not in updated_winners and month_is_final(month, now_utc):
                updated_winners[month] = {
                    'distance': dict(distance_monthly_leaders[month]),
                    'elevation': dict(elevation_monthly_leaders[month]),
                }
        if updated_winners != stored_winners:
            activities_cache[WINNERS_CACHE_KEY] = updated_winners
            cache_dirty = True
    for leaders in (distance_monthly_leaders, elevation_monthly_leaders):
        for entry in leaders.values():
            if 'athlete_id' in entry:
                entry['photo_url'] = athlete_photos.get(entry['athlete_id'])

    # Challenge standings (spec 012). Live while the challenge runs; after its
    # last day the standings saved by the last complete run are final, because
    # the next year's cache no longer holds the challenge's rides.
    stored_challenges = activities_cache.get(CHALLENGES_CACHE_KEY)
    stored_challenges = stored_challenges if isinstance(stored_challenges, dict) else {}
    updated_challenges = {}
    published_challenges = []
    for challenge in challenges:
        ended = now_panama.date() > date.fromisoformat(challenge['end'])
        stored = stored_challenges.get(challenge['id'])
        if ended and _valid_standings(stored):
            standings = [dict(row) for row in stored]
            updated_challenges[challenge['id']] = stored
        else:
            standings = challenge_standings(challenge_rows[challenge['id']])
            if not ended and now_panama.date() >= date.fromisoformat(challenge['start']):
                updated_challenges[challenge['id']] = [dict(row) for row in standings]
        for row in standings:
            row['photo_url'] = athlete_photos.get(row.get('athlete_id'))
        published_challenges.append(dict(challenge, standings=standings))
    # Only a complete run may shape saved standings, as for final winners.
    if complete and updated_challenges != stored_challenges:
        if updated_challenges:
            activities_cache[CHALLENGES_CACHE_KEY] = updated_challenges
        else:
            activities_cache.pop(CHALLENGES_CACHE_KEY, None)
        cache_dirty = True
    
    rank_athletes(cached_data)

    if revoked:
        remove_revoked_tokens(revoked)

    # Drop cached data of athletes without a token record: revoked athletes
    # and any removed earlier (spec 008).
    known = {str(token['athlete']['id']) for token in tokens}
    known -= {athlete_id for athlete_id, _ in revoked}
    for key in [key for key in activities_cache
                if not key.startswith('__') and key not in known]:
        del activities_cache[key]
        cache_dirty = True
    cached_photos = activities_cache.get(PHOTOS_CACHE_KEY)
    if isinstance(cached_photos, dict):
        for key in [key for key in cached_photos if key not in known]:
            del cached_photos[key]
            cache_dirty = True

    if cache_dirty and not full_refresh:
        save_activities_cache(activities_cache)

    if processing_errors:
        raise RuntimeError(
            "Leaderboard publication aborted because athlete processing failed: "
            + ", ".join(str(athlete_id) for athlete_id in processing_errors)
        )

    if full_refresh:
        activities_cache[CACHE_METADATA_KEY] = {
            'last_full_refresh': now_utc.isoformat()
        }
        save_activities_cache(activities_cache)
    
    # Label the snapshot with the same calendar instant used for its rankings.
    last_updated = now_panama.strftime('%Y-%m-%d %I:%M %p')
    
    # Upload the cached data along with monthly leaders and timestamp.
    cache_blob_client.upload_blob(
        json.dumps({
            'last_updated': last_updated,
            'data': cached_data,
            'monthly_leaders': distance_monthly_leaders,
            'elevation_monthly_leaders': elevation_monthly_leaders,
            'challenges': published_challenges,
        }),
        overwrite=True
    )

    # Applied events are removed only after publication, so a failed run
    # applies them again (applying an event twice changes nothing).
    discarded_count = len(done_events)
    for athlete_id, names in event_names.items():
        if athlete_id not in failed_event_athletes:
            done_events.extend(names)
    delete_webhook_events(done_events)

    # Counts only, for the run status (spec 014).
    return {
        'mode': 'full' if full_refresh else 'incremental' if poll else 'events',
        'athletes': len(cached_data),
        'events_pending': len(events),
        'events_applied': len(done_events) - discarded_count,
        'events_discarded': discarded_count,
        'event_failures': len(failed_event_athletes),
        'revoked': len(revoked),
    }
