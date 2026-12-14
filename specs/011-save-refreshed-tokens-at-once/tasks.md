# Tasks

- [x] T001 Tests: the refreshed token is saved before the activity fetch and survives a crash after the refresh; a failed save is an athlete failure with no fetch or publication; an unchanged token is not saved.
- [x] T002 Save inside `refresh()` in `batch_process`; remove the deferred saves.
- [x] T003 Update the rate-limit test (a failed save now stops before the fetch) and AGENTS.md §4.

## Convergence evidence

- Full suite: 110 tests pass (`python -m unittest test_main_script`).
