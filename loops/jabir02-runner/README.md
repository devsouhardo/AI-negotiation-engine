---
kind: domain
domain: jabir02-runner
status: active
goal: Ship every open issue assigned to jabir02, two at a time, merged to main.
cadence: manual
---

# jabir02-runner: drains the jabir02 issue queue in pairs

Consumes: `gh issue list --assignee jabir02 --state open`. Each pair runs as two Orca orchestration workers (claude, opus 5.5, low effort) in their own worktrees; local DB-backed tests are serialized through `flock /tmp/apron-localtest.lock` so the shared dev Postgres never sees both at once.
Produces: one PR per issue, merged to main by the coordinator. Per user instruction, GitHub CI runs on the PR and on main are cancelled; local `make check` and the worker's tests are the gate.

## Current focus
Idle: queue drained 2026-10-13 (run 3). E2E specs from this run are unproven; run `make e2e` on a clean stack.

## Backlog
- [ ] #762 follow-up: per-constraint contract validation (drop only the failing constraint) as its own issue
- [ ] Production Verify for #760 (Bayline quote extracts cleanly) after the next deploy
- [ ] Run make e2e on a fresh stack to prove the specs added in PRs #722 #724 #726 #731

## Evidence & analysis
[[parallel-worktrees-share-dev-postgres]]

## Timeline
2026-10-08 | run 1 (Orca run_4692235d5ee3, 14 opus-low workers, two in flight): all 14 jabir02 issues merged as PRs #721-#734 with GitHub CI cancelled per user instruction; gate was worker-local make check + named tests. E2E specs added by #649, #628, #642, #619 were not run locally (shared stack/cassette gaps) and have no CI proof.
2026-10-11 | run 2 (Orca run_c28722bc22d9, 3 opus-low workers in parallel, DB tests serialized via flock): #761 -> PR #764, #762 -> PR #765, #760 -> PR #766 (retitled: pr-title lint bans model-vendor names). Coordinator reran each PR's named tests before merge; PR and merge CI cancelled; full CI then run on main.
2026-10-13 | run 3 (Orca run_cbb4e0e2233d, 3 opus-low workers in parallel, DB tests under flock, coordinator lsof shim backed by ss): #786 -> PR #802 (most already shipped in 938aec0; last three <a href> became router Links), #782 -> PR #804 (done job now reports the run's own failed status plus error), #789 -> PR #803 (post_draft returned outbound[-1] on a created_at tie; now returns the new message). Coordinator reran named tests before each merge; PR and merge CI cancelled (one run needed force-cancel); full CI then rerun on main.
