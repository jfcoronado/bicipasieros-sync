"""HTTP entry point for Strava webhooks (spec 013): see webhook.py."""

import json
import logging
import os
import sys

import azure.functions as func

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import webhook  # noqa: E402


def main(req: func.HttpRequest) -> func.HttpResponse:
    if req.method == 'GET':
        status, body = webhook.validate_subscription(req.params)
        return func.HttpResponse(
            json.dumps(body) if body else '', status_code=status,
            mimetype='application/json',
        )
    try:
        status = webhook.receive_event(req.get_body())
    except Exception:
        logging.exception("Could not save a Strava webhook event.")
        status = 500
    return func.HttpResponse(status_code=status)
