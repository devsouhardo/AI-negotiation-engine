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
Milestone 6 (`P1 Foundation and pilot qualification`, due 2026-09-27): 34 issues, 3 closed (#149, #170, #150). #151 dispatched now that #150's config.py is on main. Note: another session is also driving this same loop concurrently (shipped #170) — expect to rebase loop README edits.

## Backlog
- [x] #149 chore(infra): monorepo scaffold with apps/api, apps/web, infra and Makefile — PR #295 merged (d432dc0), issue closed
- [x] #170 docs: customer intake checklist and tenant onboarding form — PR #296 merged, issue closed, unblocks #289
- [x] #150 feat(api): FastAPI app factory, settings and /healthz /readyz — PR #297 merged (3644666), issue closed
- [ ] #151 chore(infra): docker compose dev stack — dispatched to codex, run 2026-09-09
- [ ] #154 chore(infra): ruff, mypy strict, pre-commit and make check — blocked by #149 (merged)

## Evidence & analysis
(none yet)

## Metrics
`metrics/`: TBD — candidate: issues closed per run, worktrees leaked, /verify pass rate.

## Timeline
2026-09-09 | test run: dispatched #149 (monorepo scaffold) to a codex worker via Orca orchestration (supervised worker-start), new top-level worktree.
2026-09-09 | test run: worker implemented scaffold and reported worker_done but left it uncommitted; follow-up task reused the same terminal to commit, push and open PR #295 (title matches issue, Verify output pasted, Closes #149). Worker released.
2026-09-09 | test run: PR #295's CI failed (pnpm-workspace.yaml dropped e2e/, packageManager set to invalid "pnpm@10", starving the pnpm cache step); pushed a fix directly to the PR branch, CI went green. User merged PR #295 (d432dc0); issue #149 auto-closed. Note: the merge also reverted the repo's working Makefile to the issue's all-stub version — flagged, not fixed, since it matches the merged issue's own spec.
2026-09-09 | run: dispatched #170 (docs lane, unrelated to the infra dependency chain, ready to start immediately) to a codex worker via Orca orchestration (supervised worker-start, new top-level worktree). Worker wrote both onboarding docs and committed locally without pushing, per instructions. Coordinator verified content against the issue's five Verify commands (all matched exactly) plus `make check` (green, stub notice), rebase-checked against latest origin/main (already current), pushed, opened PR #296 (Closes #170), waited out CI (lint pass), and squash-merged. Worktree removed via `orca worktree rm`, remote branch auto-deleted, no strays left.
2026-09-09 | test run: asked to run #150 and #151 in parallel; found they share apps/api/app/config.py and apps/api/.env.example, and #151's spec assumes #150's config.py already exists (undocumented dependency the tracker doesn't show). User chose sequential. Dispatched #150 to codex via orchestration (new top-level worktree); worker_done landed PR #297, CI green, worktree removed. Holding #151 until #150 is merged.
2026-09-09 | run: user squash-merged PR #297 (3644666), issue #150 auto-closed. Pulled main, dispatched #151 to a fresh codex worker via orchestration (new top-level worktree), instructed to extend config.py in place rather than recreate it.
