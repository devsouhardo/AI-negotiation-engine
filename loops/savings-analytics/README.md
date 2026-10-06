---
kind: domain
domain: savings-analytics
status: archived
goal: Ship every issue under Epic #142 (Savings, recommendation and adoption) from docs/roadmaps/sou-hardo.md and plan/issues.yaml, one PR per issue.
cadence: manual
---

# savings-analytics: Epic #142 issue runner

Consumes: open GitHub issues under Epic #142 that are unblocked per `docs/roadmaps/sou-hardo.md` layer ordering.
Produces: one merged PR per issue, title equal to the issue title, body ending `Closes #n`.

## Current focus
#266 (savings analytics API: four stages, by supplier, by item, by month), Layer 11's only issue for this epic, merged 2026-09-21 as PR #451 — dispatched to a codex worker via orchestration, in parallel with negotiation-copilot's #254, run `run_9e2709a386a8`, task `task_ab6d3495ba75`, dispatch `ctx_55b49b040d9c`, worktree `sou-hardo-266-savings-analytics`. A first dispatch attempt at 06:13Z (`ctx_ef3a0e0eb08b`) was interrupted before any code landed (terminal closed by operator, worktree trashed) — released and redispatched fresh.

Worker shipped `app/services/savings_analytics.py` (SQL-only funnel aggregation via `FILTER`, historical FX conversion through correlated subqueries against persisted `FxRate`/`FxOverride` rows at each stage's baseline date, cancelled events excluded from every stage, probable kept in a separate `identified_probable` field), `app/schemas/savings.py`, `app/routers/savings.py` (`GET /savings/summary`, `GET /savings/by?dimension=`, `GET /savings/events(.csv)`), 7 named tests. Two real gaps found and fixed coordinator-side before merge, not just trusted from the worker's own report: (1) the worker left `apps/web/src/api/types.ts` stale and self-reported the resulting CI `web` job failure as an acceptable "API-only" limitation — wrong, this repo's convention (hit repeatedly across other loops) requires regenerating it via `pnpm gen:api` whenever the OpenAPI schema changes; fixed and CI went green. (2) The worker wrote its own `LOG.md` entry inside the worktree, against this loop's own "coordinator-only" convention — stripped, replaced with this entry. The worker's self-reported "23 failed, 6 errors" full-suite run was also independently checked and confirmed to be test-isolation pollution from running concurrently with #254's worker against the same shared local Postgres, not a real defect: after rebasing onto post-#254 `main`, the full suite (835 tests) passed clean with zero failures. `make check` (ruff/mypy×2/tsc/eslint/RLS 43+1/boundaries) clean, real CI green on every required job. Squash-merged (commit `749cd10`), issue closed.

The worker's dispatch (`ctx_55b49b040d9c`, a codex agent) left `worker-release` in a persistent `release_unknown` state after three attempts (distinct request IDs each time, so not a stale replay) — the underlying task is durably proven `succeeded`/`completed` (PR merged, issue closed), this is purely the execution host being unable to confirm the codex process itself exited. Documented, not chased further; harmless.

Confirmed the cross-machine lesson this run reinforced: dispatching two parallel workers against one machine's single shared local Postgres/Doppler-`dev` stack (rather than isolated `crabbox` boxes per the loop rule "never run two loops that need the local stack at the same time... use crabbox-setup") causes real test-isolation collisions under load — didn't break either PR since both were independently re-verified sequentially after rebase, but the next genuinely-parallel dispatch on this loop should default to crabbox unless there's a specific reason not to.

## Backlog
- [x] #266 feat(api): savings analytics API (four stages, by supplier, by item, by month) — merged PR #451 (run_9e2709a386a8 / task_ab6d3495ba75 / ctx_55b49b040d9c, codex)
- [x] #269 (jabir02's, layer 12, merged as PR #454) unblocks now that #266 is closed — not this loop's issue, tracked here only as the downstream dependency

## Evidence & analysis

## Metrics

## Timeline
2026-09-21 | test run: scaffolded loop for Epic #142; dispatched #266 to a codex worker via orchestration, in parallel with negotiation-copilot's #254 (see Current focus for the redispatch note).
2026-09-21 | #266 merged as PR #451 after two coordinator-side fixes (stale web API types, worker's own LOG.md entry stripped) and independent re-verification that the worker's self-reported test failures were shared-stack pollution, not a real defect. Issue closed.
2026-10-06 | sync (dogfood loop): backlog checked against GitHub; #269 closed and Epic #142 closed; archived.
