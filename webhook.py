"""Strava webhook receiver (spec 013).

Strava expects an answer within two seconds, so the receiver only validates the
request and saves the event as one small blob. The timer's batch applies it, and
never trusts its content: every activity is re-read from Strava with the
athlete's own token, and a deauthorization is confirmed by a token refresh.
"""

import hmac
import json
import logging
import uuid

from azure.storage.blob import BlobServiceClient

from config import (
    AZURE_STORAGE_CONNECTION_STRING,
    AZURE_STORAGE_CONTAINER,
    STRAVA_WEBHOOK_SUBSCRIPTION_ID,
    STRAVA_WEBHOOK_VERIFY_TOKEN,
    WEBHOOK_EVENTS_PREFIX,
)

ASPECTS = ('create', 'update', 'delete')

_container_client = None


def container_client():
    global _container_client
    if _container_client is None:
        _container_client = BlobServiceClient.from_connection_string(
            AZURE_STORAGE_CONNECTION_STRING
        ).get_container_client(AZURE_STORAGE_CONTAINER)
    return _container_client


def validate_subscription(params):
    """Answer Strava's subscription check: (status, JSON body or None)."""
    expected = STRAVA_WEBHOOK_VERIFY_TOKEN
    token = params.get('hub.verify_token') or ''
    challenge = params.get('hub.challenge')
    if (not expected or params.get('hub.mode') != 'subscribe' or not challenge
            or not hmac.compare_digest(token.encode(), expected.encode())):
        logging.warning("Rejected a Strava webhook subscription check.")
        return 403, None
    return 200, {'hub.challenge': challenge}


def _positive_int(value):
    return type(value) is int and value > 0


def event_record(payload):
    """The event to save, or None for one we ignore.

    Raises ValueError for a payload that is not a Strava event.
    """
    if not isinstance(payload, dict):
        raise ValueError("Webhook event must be a JSON object.")
    fields = ('object_id', 'owner_id', 'event_time', 'subscription_id')
    if (payload.get('object_type') not in ('activity', 'athlete')
            or payload.get('aspect_type') not in ASPECTS
            or not all(_positive_int(payload.get(field)) for field in fields)):
        raise ValueError("Webhook event is missing required fields.")
    if (STRAVA_WEBHOOK_SUBSCRIPTION_ID
            and str(payload['subscription_id']) != STRAVA_WEBHOOK_SUBSCRIPTION_ID):
        logging.warning("Ignoring a webhook event for another subscription.")
        return None
    if payload['object_type'] == 'athlete':
        updates = payload.get('updates')
        # Strava sends the string "false" when an athlete revokes access.
        if not (isinstance(updates, dict) and str(updates.get('authorized')).lower() == 'false'):
            return None
        return {'object_type': 'athlete', 'aspect_type': 'deauthorize',
                'owner_id': payload['owner_id'], 'event_time': payload['event_time']}
    return {key: payload[key] for key in
            ('object_type', 'object_id', 'aspect_type', 'owner_id', 'event_time')}


def save_event(record):
    # Names sort by event time, so the batch applies events oldest first.
    name = f"{WEBHOOK_EVENTS_PREFIX}{record['event_time']:012d}-{uuid.uuid4().hex}.json"
    container_client().upload_blob(name, json.dumps(record), overwrite=False)
    return name


def receive_event(body):
    """Handle one event POST: returns the HTTP status for Strava."""
    try:
        record = event_record(json.loads(body))
    except (ValueError, UnicodeDecodeError):
        logging.warning("Rejected a malformed Strava webhook event.")
        return 400
    if record is None:
        return 200
    # A storage failure answers 500, so Strava retries the event.
    save_event(record)
    logging.info("Saved Strava webhook event: %s %s for athlete %s.",
                 record['object_type'], record['aspect_type'], record['owner_id'])
    return 200
