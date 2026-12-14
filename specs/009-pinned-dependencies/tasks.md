# Tasks

Plan: `strava-app/specs/008-pinned-dependencies/plan.md` (lock command uses
`--python-version 3.11`).

- [x] T001 Add a test in test_main_script.py that every requirement in requirements.txt is pinned with `==` and has hashes, and that requirements-direct.txt lists the direct packages (FR-001, FR-003). Confirm it fails.
- [x] T002 Move today's list to requirements-direct.txt, generate requirements.txt with `uv pip compile requirements-direct.txt --python-version 3.11 --python-platform x86_64-manylinux2014 --generate-hashes -o requirements.txt` (exact runtime; see the primary plan), and verify the CI install command (`--platform manylinux2014_x86_64 --only-binary=:all:`) succeeds and the suite passes on the installed packages (FR-001, FR-002, FR-006).
- [x] T003 Add .github/dependabot.yml (pip and github-actions, monthly, grouped) and a `pull_request` trigger with deploy skipped on pull requests in .github/workflows/main_bicipasieros-function.yml (FR-004, FR-005).
- [x] T004 Document the lock and update flow in README.md and AGENTS.md §8 (FR-007).
- [ ] T005 Deploy, confirm the next hourly run publishes, and confirm a Dependabot pull request runs tests without deploying (SC-001, SC-002).

## Convergence evidence

- T001: the lock test failed on the unpinned file (4 failures, 1 error), then passed.
- T002 / FR-001–FR-003, FR-006: the lock pins 15 packages with hashes for Python 3.11
  on Linux x86_64. A universal lock was tried first but listed `azure-functions`
  twice (1.25.0 below 3.13, 2.3.0 from 3.13), so it resolves for the exact runtime
  instead (Python 3.11 gets 1.25.0 either way). The CI install command
  (`--target`, `manylinux2014_x86_64`, binary only) succeeds with hash checking, and
  the full suite passes on Python 3.11 using only the installed packages.
- T003 / FR-004, FR-005: Dependabot config and pull-request trigger added; the deploy
  job skips pull requests.
- T004 / FR-007: AGENTS.md §8 "Dependencies" and README updated.
- 99 tests pass. `git diff --check` reports only the carriage returns on the 5 added
  workflow lines, which match that file's existing CRLF line endings in those
  sections; the diff is otherwise clean.
- T005 (in progress): deployed as 2fb6b7e (run 36803728217). Dependabot's first
  check opened pull request #1 (azure-functions 1.25.0 → 2.3.0); its CI run
  36803843895 failed at install because 2.x requires Python 3.13, and the deploy job
  was skipped. This shows Dependabot can update the uv lock and that pull requests
  test without deploying (SC-002), and it exposed that Dependabot ignores the
  runtime Python. Fix: `.python-version` (3.11) and an ignore rule for
  azure-functions major updates; pull request #1 closed.
