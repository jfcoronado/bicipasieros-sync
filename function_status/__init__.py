"""GET /api/status: the last runs' status for monitoring (spec 014); see run_status.py."""

import json
import logging
import os
import sys
from datetime import datetime, timezone

import azure.functions as func

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import run_status  # noqa: E402


def main(req: func.HttpRequest) -> func.HttpResponse:
    try:
        status = run_status.load_status()
    except Exception:
        logging.exception("Could not read the run status.")
        return func.HttpResponse(status_code=503)
    body = dict(status, now=datetime.now(timezone.utc).isoformat())
    return func.HttpResponse(json.dumps(body), mimetype='application/json',
                             headers={'Cache-Control': 'no-store'})
