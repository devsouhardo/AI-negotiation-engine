---
kind: domain
domain: issue-runner
status: active
goal: Take one `ready` milestone issue per run from worktree through tests-first implementation, `make check`, `/verify`, to an open PR.
cadence: manual
---

# issue-runner: ships one ready GitHub issue per run

Consumes: open issues labeled `ready` in the active milestone (currently milestone 6, "P1 Foundation and pilot qualification"), each already scoped with its own tests-first spec and Verify steps.
Produces: one PR per run (title = issue title, body ends `Closes #n`), or a signal when a run gets blocked.

## Current focus
Milestone 6 (`P1 Foundation and pilot qualification`, due 2026-09-27): 34 open issues, 0 closed. Working through the `ready`-labeled P0 issues in dependency order, starting with #149 (monorepo scaffold), which blocks #150, #151, #154, #155, #283, #290.

## Backlog
- [x] #149 chore(infra): monorepo scaffold with apps/api, apps/web, infra and Makefile — PR #295 merged (d432dc0), issue closed
- [x] #170 docs: customer intake checklist and tenant onboarding form — PR #296 merged, issue closed, unblocks #289
- [ ] #150 feat(api): FastAPI app factory, settings and /healthz /readyz — blocked by #149 (unblocks once #295 merges)
- [ ] #151 chore(infra): docker compose dev stack — blocked by #149
- [ ] #154 chore(infra): ruff, mypy strict, pre-commit and make check — blocked by #149

## Evidence & analysis
(none yet)

## Metrics
`metrics/`: TBD — candidate: issues closed per run, worktrees leaked, /verify pass rate.

## Timeline
2026-09-09 | test run: dispatched #149 (monorepo scaffold) to a codex worker via Orca orchestration (supervised worker-start), new top-level worktree.
2026-09-09 | test run: worker implemented scaffold and reported worker_done but left it uncommitted; follow-up task reused the same terminal to commit, push and open PR #295 (title matches issue, Verify output pasted, Closes #149). Worker released.
2026-09-09 | test run: PR #295's CI failed (pnpm-workspace.yaml dropped e2e/, packageManager set to invalid "pnpm@10", starving the pnpm cache step); pushed a fix directly to the PR branch, CI went green. User merged PR #295 (d432dc0); issue #149 auto-closed. Note: the merge also reverted the repo's working Makefile to the issue's all-stub version — flagged, not fixed, since it matches the merged issue's own spec.
2026-09-09 | run: dispatched #170 (docs lane, unrelated to the infra dependency chain, ready to start immediately) to a codex worker via Orca orchestration (supervised worker-start, new top-level worktree). Worker wrote both onboarding docs and committed locally without pushing, per instructions. Coordinator verified content against the issue's five Verify commands (all matched exactly) plus `make check` (green, stub notice), rebase-checked against latest origin/main (already current), pushed, opened PR #296 (Closes #170), waited out CI (lint pass), and squash-merged. Worktree removed via `orca worktree rm`, remote branch auto-deleted, no strays left.
