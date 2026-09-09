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
Milestone 6 (`P1 Foundation and pilot qualification`, due 2026-09-27): 34 issues, 8 closed (#149, #170, #150, #173, #151, #154, #155; #174 partially done, stays open for the human-only GCP/Google/Doppler steps). #152 and #158 dispatched in parallel on top of #154; only remaining overlap is one dependencies-list line in pyproject.toml, expected to need a manual merge fix on whichever PR lands second.

## Backlog
- [x] #149 chore(infra): monorepo scaffold with apps/api, apps/web, infra and Makefile — PR #295 merged (d432dc0), issue closed
- [x] #170 docs: customer intake checklist and tenant onboarding form — PR #296 merged, issue closed, unblocks #289
- [x] #150 feat(api): FastAPI app factory, settings and /healthz /readyz — PR #297 merged (3644666), issue closed
- [x] #173 docs: NDA, DPA templates, subprocessor register and security package skeleton — PR #298 merged, issue closed, unblocks #289
- [~] #174 ops: start Google OAuth app verification for Gmail scopes — docs-only scaffold merged in PR #299 (Refs #174, not Closes); GCP project, OAuth consent screen, Doppler secrets, screenshots and the actual Google submission remain human-only work, issue stays open
- [x] #151 chore(infra): docker compose dev stack — PR #300 merged (f050166), issue closed
- [x] #154 chore(infra): ruff, mypy strict, pre-commit and make check — PR #301 merged (321e2bb), issue closed
- [x] #155 chore(web): Vite React TypeScript Tailwind scaffold with TanStack Router and Query — PR #302 merged, issue closed, unblocks #156, #157, #169, #284
- [ ] #152 feat(api): SQLAlchemy async engine, session, Base model and Alembic bootstrap — dispatched to codex in parallel with #158, run 2026-09-09
- [ ] #158 feat(api): structured logging with request id, tenant id and Sentry integration — dispatched to codex in parallel with #152, run 2026-09-09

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
2026-09-09 | run: asked to do #173 and #174 together. Dispatched #173 (security package skeleton, docs-only) to codex via orchestration in a new top-level worktree; worker_done landed clean, coordinator re-ran all five Verify commands plus `make check` (all matched), pushed, opened PR #298 (Closes #173), CI green, squash-merged, issue auto-closed. For #174 (Gmail OAuth verification): the issue asks for real GCP projects, an actual Google verification submission, real Doppler secrets and live screenshots, none of which an agent can legitimately produce; asked the user how to handle it, they chose "scaffold docs only, no fake status." Dispatched a scoped-down task (docs/integrations/gmail.md with every field marked TBD and an empty status log, docs/legal/privacy-policy.md as unpublished source text) to a second codex worker in parallel; coordinator fixed one stale cross-reference (privacy policy linked docs/security/* as "once that documentation exists" after #173 had already merged and created them), pushed, opened PR #299 with "Refs #174" (not Closes), squash-merged, and left issue #174 open with a comment listing the remaining human-only steps.
2026-09-09 | run: #151 worker hit two real questions (boto3 not in pyproject.toml scope; docker compose 5.5.1 exit-1 quirk on the expected minio-init one-shot exit) — answered both, opened PR #300. worker_done claimed 4/4 tests passing, but its MinIO bucket test was a hand-rolled ~90-line AWS SigV4 signer avoiding a pyproject.toml edit, contradicting the boto3 answer given. Caught this in review of the diff (not just the claim), fixed directly in the worktree (added boto3 as a dev dep, replaced the signer with a 9-line boto3.client call), then dispatched a follow-up to the same worker (had docker access this shell lacks) to re-verify the full Verify block and push. It came back green (15/15 full API suite), pushed as fea3a9c, PR #300 updated. Worker released, worktree removed.
2026-09-09 | run: user squash-merged PR #300 (f050166), issue #151 auto-closed.
2026-09-09 | run: asked to run #152, #154, #158 in parallel; found #152/#154 share Makefile targets and #152/#158 both append to apps/api/pyproject.toml's dependencies list. User chose: land #154 first, then #152+#158 in parallel. Dispatched #154 to codex via orchestration (new top-level worktree), told it two more PRs will rebase on top of it.
2026-09-09 | run: #154 worker_done landed clean — removed two pre-existing type: ignore comments in config.py/health.py by fixing real types (asyncpg/boto3 Protocol boundaries) instead of suppressing, opened PR #301, CI green, 4/4 lint-config tests plus pre-commit all green. Worker released, worktree removed. Awaiting merge before dispatching #152 and #158 in parallel.
2026-09-09 | run: user squash-merged PR #301 (321e2bb), issue #154 auto-closed. Pulled main, dispatched #152 and #158 to two separate codex workers in parallel (separate top-level worktrees), each told about the other's expected pyproject.toml dependencies-list overlap and instructed not to try to coordinate directly.
2026-09-09 | run: asked to do #155 (real frontend code, not docs), unblocked by #149 alone. Dispatched to codex via orchestration (new top-level worktree); worker_done landed a full Vite/React/TS/Tailwind/TanStack Router+Query scaffold plus Vitest and Playwright tests, claiming all green. Did not just trust the claim: independently re-ran the whole Verify block myself (pnpm install, check, test, build, e2e with a real dev server) and additionally hand-tested that the em-dash ESLint rule actually rejects a violation before reverting it. While pushing, found #154's PR #301 had merged concurrently and also touched the root Makefile (added check-api/check-web/fmt) — rebased, the only real conflict was the shared .PHONY line, resolved by unioning both target lists; re-ran the full Verify block again post-rebase, including `make check` now genuinely wired end to end (api + web), force-pushed, CI green, squash-merged PR #302 (Closes #155), issue auto-closed.
