# Plan

## Design and constitution analysis

Add a list-type check immediately after response.json() in main_script.py:get_activities,
before the falsy-page check. Raise ValueError with a fixed message. Existing athlete
error collection and publication abort enforce the failure boundary. Keep ordinary
Function retry behavior and the distinct rate-limit error unchanged.

- Upstream volume: valid responses cause no extra work; malformed pages now enter
  the existing bounded ordinary retry policy rather than silently succeeding.
- Partial publication: reject before returning any fetched list; tests verify no
  public or activity-cache writes in a one-athlete failing batch in either mode.
  Existing persistence of other successful athletes' incremental caches remains.
- Shared contracts: no blob schema, units, identity or timezone changes; no sibling
  app changes or migration are required.
- Credential concurrency: token save and ETag conflict handling remain unchanged.
- Tests: first/later malformed pages in full/incremental batches; empty array full
  refresh; existing pagination, rate-limit and token preservation coverage.
- Recovery/rollback: next ordinary retry or scheduled run can succeed once upstream
  responses recover. No cache deletion is required. Revert the validation to roll
  back, recognizing that this restores silent acceptance of malformed responses.

## Preimplementation coverage

US1 maps to FR-001–004 and SC-001–003. This restores baseline correctness before
freshness and FR-011 without changing ranking, retries or shared contracts. No
unresolved policy decision is needed.

## Verification

Add tests in test_main_script.py using existing frozen batch fixtures and mocked
HTTP/Azure calls. Observe failures before the change, then run the whole unittest
suite using installed requirements in /tmp/bicipasieros-review-venv and placeholder
environment settings. Review git diff --check and document behavior in README.md.
