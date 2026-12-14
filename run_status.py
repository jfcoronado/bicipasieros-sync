"""Run status for monitoring without Azure access (spec 014).

The timer records how each invocation that did work ended in one small blob,
and the anonymous `GET /api/status` endpoint returns it. The blob holds only
timestamps, counts and error categories: no names, athlete IDs, tokens or
error messages, so publishing it exposes nothing personal.
"""

import json
import logging

from azure.core.exceptions import ResourceNotFoundError
from azure.storage.blob import BlobServiceClient

from config import (
    AZURE_STORAGE_CONNECTION_STRING,
    AZURE_STORAGE_CONTAINER,
    STATUS_BLOB_NAME,
)

# Summary fields a run may report; anything else is dropped.
SUMMARY_FIELDS = ('mode', 'athletes', 'events_pending', 'events_applied',
                  'events_discarded', 'event_failures', 'revoked')

_blob_client = None


def blob_client():
    global _blob_client
    if _blob_client is None:
        _blob_client = BlobServiceClient.from_connection_string(
            AZURE_STORAGE_CONNECTION_STRING
        ).get_blob_client(container=AZURE_STORAGE_CONTAINER, blob=STATUS_BLOB_NAME)
    return _blob_client


def load_status():
    try:
        status = json.loads(blob_client().download_blob().readall())
    except ResourceNotFoundError:
        return {}
    except ValueError:
        logging.warning("Run status blob is unreadable; starting it again.")
        return {}
    return status if isinstance(status, dict) else {}


def error_category(error):
    """A fixed label for a failure; messages may name athletes, so none is kept."""
    if type(error).__name__ == 'StravaRateLimitError':
        return 'strava_rate_limit'
    message = str(error)
    if message.startswith('Leaderboard publication aborted'):
        return 'athlete_processing_failed'
    if 'appear revoked in one run' in message:
        return 'mass_revocation'
    return type(error).__name__


def updated_status(status, started_at, poll, summary=None, error=None):
    """The status after one run; `started_at` is a UTC datetime."""
    status = dict(status)
    at = started_at.isoformat()
    run = {'started_at': at, 'poll': poll, 'ok': error is None}
    run.update({key: summary[key] for key in SUMMARY_FIELDS if summary and key in summary})
    if error is not None:
        run['error'] = error_category(error)
    status['last_run'] = run
    if error is None:
        status['last_success_at'] = at
        status['consecutive_failures'] = 0
        if poll:
            status['last_poll_success_at'] = at
        applied = run.get('events_applied') or 0
        if applied:
            status['last_event_applied_at'] = at
            status['events_applied_total'] = status.get('events_applied_total', 0) + applied
        if run.get('event_failures'):
            status['last_event_failure_at'] = at
    else:
        status['consecutive_failures'] = status.get('consecutive_failures', 0) + 1
        status['last_failure_at'] = at
        status['last_error'] = run['error']
    return status


def record_run(started_at, poll, summary=None, error=None):
    """Save how a run ended. Never raises: monitoring must not break the run."""
    try:
        status = updated_status(load_status(), started_at, poll, summary, error)
        blob_client().upload_blob(json.dumps(status), overwrite=True)
    except Exception:
        logging.exception("Could not record the run status.")
