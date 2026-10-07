---
kind: domain
domain: sou-hardo-fleet
status: active
goal: Every open bug assigned to Sou-hardo shipped as its own merged PR, worked in parallel by T3 worktree threads, with progress, blockers and decisions reported every 10 minutes.
cadence: every 10 minutes (T3 scheduled task "Issue fleet progress check")
---

# sou-hardo-fleet: parallel T3 threads per issue cluster, merge without CI

Consumes: open issues assigned to Sou-hardo (`gh issue list --assignee Sou-hardo --state open`), epics excluded.
Produces: one squash-merged PR per issue, opened and merged by the worker thread; a progress report to the orchestrator thread every 10 minutes.
Differs from `parallel-wave` (workers push only, user merges) and `pr-merge` (green CI required): here workers merge their own PRs with CI cancelled, by user instruction 2026-10-07.

## Rules
- Issues sharing files go in one thread and run in order; clusters with disjoint footprints run in parallel. One T3 thread per cluster, each in its own worktree off fresh `origin/main` (`t3_thread_launch`, `workspaceStrategy: worktree`).
- Worker: tests first, `make check` and `make test` locally (the only gate, since CI is cancelled), `/verify` for screens (crabbox when the local stack is busy), rebase on `origin/main`, PR titled as the issue with `Closes #n`, cancel the PR's CI runs, `gh pr merge --squash --delete-branch`, then cancel the `main` push CI run the merge started. Never push a `v*` tag.
- Workers stop and report a product decision instead of guessing. The orchestrator relays it to the user.
- Branch protection is won't-do (#593, closed not planned): `main` has no required checks, which is what lets a PR merge with cancelled CI.
- `loops/`, `LOG.md` and `signals/` are written by the orchestrator only.

## Current focus
Wave 1 (2026-10-07): 14 bugs in 8 threads.

| Thread | Issues (in order) |
|---|---|
| `mcp:c11ad070` | #624, #623 |
| `mcp:c7452e26` | #632, #639 |
| `mcp:bc796792` | #588 |
| `mcp:33bf6d10` | #629, #640 |
| `mcp:64aa4a3a` | #620 |
| `mcp:df46fb67` | #610, #611 |
| `mcp:ec4b0ce0` | #647, #633, #634 |
| `mcp:f79282be` | #646 |

## Backlog
- [x] Test isolation is automatic per checkout (`docs/testing.md` "Parallel checkouts"); workers rebase to pick it up and stop setting `DATABASE_URL_TEST` by hand. No `make dev` from a worker; `/verify` on crabbox.
- [ ] After wave 1: one full `make check` and `make test` on `main`, since no CI ran on any merge.
- [ ] Epics #147 and #138 stay out of scope until a child issue is assigned.

## Evidence & analysis
Clusters follow file footprint: normalization and reconcile (#624, #623), comparison service (#632, #639), counter landing (#588), web compare (#629, #640), shared formatting across every screen (#620), savings (#610, #611), approvals and negotiations (#647, #633, #634), currency settings (#646).

## Timeline
2026-10-07 | test run: wave 1 dispatched, 8 T3 worktree threads for 14 bugs; 10-minute progress check scheduled; #593 (branch protection) already closed not planned.
2026-10-07 | parallel test collisions (cluster-wide probe roles, security suite migrating dev `apron`): per-checkout test database and roles landed; all threads told to rebase.
