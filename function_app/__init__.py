import logging
import time
import sys
from datetime import datetime, timezone
import os
import azure.functions as func

# Add parent directory to sys.path to ensure main_script can be imported
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import_error = None
try:
    from main_script import StravaRateLimitError, batch_process, polling_due
except Exception as e:
    import_error = str(e)
    logging.critical(f"Failed to import main_script: {e}")
    batch_process = None
    StravaRateLimitError = None
    polling_due = None

try:
    from run_status import record_run
except Exception as e:  # monitoring must never stop the batch
    logging.error(f"Failed to import run_status: {e}")
    record_run = None

def main(myTimer: func.TimerRequest) -> None:
    if myTimer.past_due:
        logging.info('Timer is past due!')

    if batch_process is None:
        raise RuntimeError(
            f"Batch process cannot run because import failed: {import_error}"
        )

    # Decided once, so retries of a polling run still poll (spec 013): the
    # timer fires every 5 minutes and only some runs poll every athlete.
    started_at = datetime.now(timezone.utc)
    poll = polling_due(started_at)
    logging.info('Starting batch process (%s)...', 'polling' if poll else 'webhook events only')
    
    max_retries = 3
    for attempt in range(1, max_retries + 1):
        try:
            summary = batch_process(poll=poll)
            logging.info('Batch process completed successfully.')
            # Runs with nothing to do leave the status untouched (spec 014).
            if summary is not None and record_run:
                record_run(started_at, poll, summary=summary)
            return
        except Exception as e:
            logging.error(f"Batch process failed (Attempt {attempt}/{max_retries}): {str(e)}")
            final = attempt == max_retries or (
                StravaRateLimitError and isinstance(e, StravaRateLimitError))
            if final:
                if record_run:
                    record_run(started_at, poll, error=e)
                raise
            time.sleep(60)  # Wait 60 seconds before retrying
