# Pinned dependencies

**Status:** Implemented — not deployed
**Created:** 2026-09-30
**Primary spec:** `strava-app/specs/008-pinned-dependencies/spec.md` (same policy)

## Intent

`requirements.txt` lists `azure-functions`, `requests`, `azure-storage-blob` and
`certifi` without versions, so each deploy installs whatever is newest. Apply the
strava-app 008 policy here: a full hashed lock, a separate direct list, and monthly
grouped Dependabot pull requests that run tests without deploying.

## Requirements

- FR-001: Every installed package MUST be pinned with hashes, including indirect ones.
- FR-002: The lock MUST install with the existing CI command (Python 3.11,
  `manylinux2014_x86_64`, binary wheels only, `--target .python_packages`).
- FR-003: `requirements-direct.txt` MUST list the direct dependencies; one documented
  command regenerates the lock.
- FR-004: Dependabot MUST propose monthly grouped updates (pip and GitHub Actions).
- FR-005: Pull requests MUST run the tests without deploying.
- FR-006: No behavior change; all 98 tests pass with the pinned versions.
- FR-007: README and `AGENTS.md` §8 MUST document it.

## Success criteria

- SC-001: The CI install from the lock is reproducible and hash-checked.
- SC-002: A Dependabot pull request runs the tests and does not deploy.

## Clarification

Resolved in the primary spec on 2026-09-30: full lock, hashes, monthly grouped
Dependabot. The Function targets Python 3.11 only (its CI and runtime version).
