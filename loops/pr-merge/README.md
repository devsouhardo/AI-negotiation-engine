---
kind: domain
domain: pr-merge
status: active
goal: Take open PRs from the other loops to merged: CI green on the exact head commit, rebased on main, squash-merged one at a time, red CI fixed on the branch, never forward.
cadence: manual
---

# pr-merge: open PR to merged, green on the exact commit

Consumes: open PRs produced by `issue-runner`, `parallel-wave`, `security-adversarial` and ad hoc issue work, plus their GitHub Actions runs.
Produces: squash merges to `main` (title equals the issue title, `Closes #n` closes the issue), fix-up commits on red branches, a signal when a failure is a recurring cause.
Covers the gap `parallel-wave` leaves on purpose (it opens PRs, never merges). Merging is only done on a user request in the current session.

## Rules
- `main` has no branch protection, so this loop enforces the gate itself: every check on the PR's head SHA is `success` (`gh pr checks <n>`), none pending, none skipped that is normally required.
- One merge at a time. After each merge, the next PR is rebased on `main` (`gh pr update-branch <n> --rebase` or a local rebase plus force-push) and its CI runs again before merging.
- Merge order: PRs with migrations go last among siblings and get their `down_revision` re-pointed if another migration landed first; `LOG.md` conflicts keep both entries in date order.
- Red CI: read the failing job log (`gh run view <id> --log-failed`), fix on the branch, push, wait. Never merge red to fix forward. A flake gets one rerun (`gh run rerun <id> --failed`); a second failure is treated as real.
- Squash merge (`gh pr merge <n> --squash --delete-branch`), matching recent history.
- Merging to `main` does not deploy production; deploying is a `v*` tag, which is out of scope unless the user asks.

## Current focus
Idle: no open PRs after the 2026-10-04 run.

## Backlog
- [ ] PR titles: `check_pr_title.py` wants a lowercase subject, so an issue title like `fix(api): POST /...` cannot be copied verbatim; the issue templates or the lint should agree.
- [ ] Flaky `tests/api/test_retention.py::test_audit_row_per_purge`: zips unordered audit rows with documents (failed once on #571, passed on rerun). Filed #591.
- [ ] Consider branch protection on `main` with the `ci` job required, so the gate is not only this loop's discipline. Needs GitHub Pro on this private repo: #593 (needs-decision).

## Evidence & analysis
None yet.

## Timeline
2026-10-04 | test run: no open PRs yet (the three agents are still working), so a dry run. `main` CI green on 99596ef, in progress on 017c37d; no branch protection on `main` (API 404); squash, merge and rebase allowed, auto delete-branch off. Gate and merge order written into Rules.
2026-10-04 | run: merged #569 (#565), #571 (#564), #570 (#567), squash, each green on its exact head. #571 title failed the lowercase-subject lint (renamed) and hit the retention flake once; #571 and #570 each rebased after the previous merge (LOG.md conflicts only, single alembic head kept).
2026-10-06 | sync (dogfood loop): backlog checked against GitHub; flaky retention test filed as #591, branch protection as #593.
