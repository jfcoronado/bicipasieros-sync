"""Azure Function configuration loaded from application settings."""

import logging
import os


def required_setting(name):
    value = os.getenv(name)
    if not value:
        raise RuntimeError(
            f"Missing required environment variable: {name}. "
            "Configure it in the Function App environment variables."
        )
    return value


def positive_integer_setting(name, default):
    """Return a positive integer setting with a deployment-friendly error."""
    raw_value = os.getenv(name, str(default))
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a positive integer.") from exc
    if value < 1:
        raise RuntimeError(f"{name} must be a positive integer.")
    return value


STRAVA_CLIENT_ID = required_setting("STRAVA_CLIENT_ID")
STRAVA_CLIENT_SECRET = required_setting("STRAVA_CLIENT_SECRET")
AZURE_STORAGE_CONNECTION_STRING = required_setting(
    "AZURE_STORAGE_CONNECTION_STRING"
)

AZURE_STORAGE_CONTAINER = os.getenv("AZURE_STORAGE_CONTAINER", "tokens")
TOKEN_BLOB_NAME = os.getenv("TOKEN_BLOB_NAME", "tokens.json")
CACHE_BLOB_NAME = os.getenv("CACHE_BLOB_NAME", "cached_data.json")
ACTIVITIES_BLOB_NAME = os.getenv(
    "ACTIVITIES_BLOB_NAME", "activities_cache.json"
)
FULL_REFRESH_INTERVAL_DAYS = positive_integer_setting(
    "FULL_REFRESH_INTERVAL_DAYS", 7
)

# Strava webhooks (spec 013). Optional, so the timer keeps working before the
# subscription exists: without a verify token the receiver refuses validation.
STRAVA_WEBHOOK_VERIFY_TOKEN = os.getenv("STRAVA_WEBHOOK_VERIFY_TOKEN", "")
STRAVA_WEBHOOK_SUBSCRIPTION_ID = os.getenv(
    "STRAVA_WEBHOOK_SUBSCRIPTION_ID", ""
).strip()
WEBHOOK_EVENTS_PREFIX = os.getenv("WEBHOOK_EVENTS_PREFIX", "webhook-events/")
# Every athlete is polled on Panama hours divisible by this value; the runs in
# between only apply webhook events.
POLL_INTERVAL_HOURS = positive_integer_setting("POLL_INTERVAL_HOURS", 1)
STATUS_BLOB_NAME = os.getenv("STATUS_BLOB_NAME", "function_status.json")

# The Azure SDK logs every storage request and response at INFO, which buries
# the Function's own messages and fills Application Insights.
logging.getLogger("azure").setLevel(logging.WARNING)
