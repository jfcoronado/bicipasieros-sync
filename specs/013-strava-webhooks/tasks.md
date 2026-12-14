# Tasks

- [x] T001 Receiver: subscription check, event validation and saving; HTTP adapter (US3).
- [x] T002 Batch: early return, event planning, activity re-reads, deauthorization check, deletion after publication (US1, US2, FR-002–FR-004).
- [x] T003 Timer every 5 minutes; `polling_due` and the adapter's single decision (FR-001).
- [x] T004 New athletes fetched in event runs (FR-003).
- [x] T005 `manage_webhook_subscription.py`, settings in `config.py` and `.env.example`, workflow zip, `.funcignore`, README and AGENTS.md.
- [x] T006 Tests for each scenario and edge case above.

## Convergence evidence

- Full suite: 150 tests pass (`python -m unittest test_main_script`).
