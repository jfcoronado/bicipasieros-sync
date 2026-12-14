# Technical plan

## Constitution gates and design

Use direct helpers in main_script.py; add isolated unittest coverage in test_main_script.py.
Normalize the token root once using a shared parser, and share a structural athlete-ID
predicate between loading and saving. Partition malformed rows during save and include
them unchanged in the conditional payload, retaining the existing valid-ID merge.
Reject unsupported credential roots before writing. Never log raw records.

Validate the activity-cache root after JSON decoding. Validate metadata shape before
looking up last_full_refresh; retain timestamp parsing and naive-UTC compatibility.
Capture now_utc at batch entry; derive now_panama once and pass its month explicitly
to winner calculation. Use now_panama for last_updated and now_utc for refresh metadata.
Token expiration checks continue using real time because they are credential checks,
not ranking calendar decisions.

## Required risk answers

- Strava volume: corrupt metadata triggers the already-required full fetch; valid
  incremental runs keep their bounds. Pagination, pacing, timeouts and rate-limit exit remain.
- Partial/misleading publication: preserve identified-athlete failures and public abort;
  unsupported credential roots fail rather than becoming an empty successful run.
- Shared contract: array/legacy token forms and public fields, units, ID types, display
  format and timezone remain. The captured run context implements the baseline boundary
  requirement. No sibling schema migration or code change is needed.
- Reauthorization: re-read/partition on each CAS retry; retain newer refresh-token detection.
- Tests: malformed cache full recovery, normal incremental metadata, interval boundary,
  mixed tokens with ETag retries, failed athletes, and month/year crossing in both modes.
- Recovery/rollback: no destructive cache deletion. Scheduled rebuild replaces corrupt
  metadata only after success. Revert this feature to roll back; no blob migration.
  Malformed credential roots require operator repair and are never overwritten here.

## Preimplementation consistency analysis

US1 maps to FR-001/002 and SC-001; US2 maps to FR-003–005/007 and SC-002;
US3 maps to FR-006 and SC-003. SC-004 guards both this feature and 001-sync-correctness.
The baseline already requires malformed-metadata recovery, credential preservation,
coherent calendar context and no partial publication. Scope excludes raw-activity
schema repair, credential removal, ID type conversion, tie-breaking and new retry policies.

## Verification

Use /tmp/bicipasieros-review-venv/bin/python with placeholder settings and installed
requirements. Run python -m unittest test_main_script -v, first to observe new failures
and then to verify fixes. Use only mocked Strava/Azure operations and sleeping.
Review git diff --check and map final tests to all requirements in tasks.md.
