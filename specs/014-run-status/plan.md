# Plan

- `run_status.py`: `updated_status` (pure), `record_run` (read, update, write;
  logs and swallows errors), `load_status`, `error_category`.
- `batch_process` returns a count summary, or None when idle; `function_app`
  records the outcome once per invocation, after the final attempt.
- `function_status/`: anonymous HTTP GET `status`. Anonymous because the data is
  aggregate-only, so a daily check needs no secret.
- `config.py` sets the `azure` logger to WARNING.
- Rollout: deploy; the first polling run creates the blob. Rollback: revert;
  the leftover blob is harmless.
